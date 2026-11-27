#!/usr/bin/env python3
"""Сборщик (кросс-компилятор) транспортной задачи для К584.

Проект «Симуляция БЭСМ-6 на К584». Модуль специализирует исходник
``dubs/transport_tape-source.dub`` (транспортная задача на Фортране) в сырые
48-битные слова, исполняемые на модели К584 (ChipCPU).

Что делает скомпилированная программа целиком на К584:
  1. читает экземпляр (n, m, a, b, c) с ленты через *70 (Unit 24, страница 16);
  2. строит остаточную сеть источник→поставщики→потребители→сток в ОЗУ;
  3. решает min-cost flow: Беллман–Форд по остаточной сети + дополнение пути;
  4. извлекает матрицу перевозок x(i,j) = 1e6 − ecap(fwd(i,j));
  5. пишет результат в эмулируемую ленту/диск (Unit 30) через *70-запись;
  6. перематывает, читает обратно через *70-чтение, сверяет;
  7. печатает на АЦПУ через *64 (E64, GOST): десятичные числа собираются
     вычитанием степеней 10 и OR-константами (E64 не умеет I5/I10).

Инженерные допущения проекта (не из сканов):
  * экземпляр фиксирован: n=3, m=4 (как в *execute исходника);
  * арифметика — плавающая БЭСМ-6 в A (целые значения точны до 2^40),
    индексы/счётчики — в M-регистрах и «сырых» словах;
  * поля печати — как у I5/I10 (правое выравнивание).

Семантика *70/E64 сверена с C#-реализацией besm6.net
(HostedStorageService.Transfers.cs, HostedPrintService.Print.cs).

Запуск:
  python transport_compile.py            # собрать .dub и образ ленты
  python transport_compile.py --run      # собрать и прогнать на ChipCPU
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "harness"))

import harness as H  # noqa: E402

MASK48 = (1 << 48) - 1
SIGN_MASK = 1 << 40

BASE = 0o1000
INPUT_PAGE = 16
INPUT_BASE = INPUT_PAGE << 10
RESULT_PAGE = 17
RESULT_BASE = RESULT_PAGE << 10
READBACK_PAGE = 18
READBACK_BASE = READBACK_PAGE << 10

INPUT_UNIT = 24        # octal 030
SCRATCH_UNIT = 30      # octal 036
INPUT_TAPE = "transport.24"

N, M = 3, 4
NODES = N + M + 2      # 9, внутренние узлы 0..8
SRC, SNK = 0, NODES - 1
E = 2 * N + 2 * N * M + 2 * M   # 38

# границы рёбер (0-based)
FWD_S = [2 * i for i in range(N)]
REV_S = [2 * i + 1 for i in range(N)]
FWD_IJ = [[6 + 2 * (i * M + j) for j in range(M)] for i in range(N)]
REV_IJ = [[7 + 2 * (i * M + j) for j in range(M)] for i in range(N)]
FWD_C = [30 + 2 * j for j in range(M)]
REV_C = [31 + 2 * j for j in range(M)]

# регистры
R_ONE = 1
R_K = 2
R_KC = 3
R_ITER = 4
R_V = 5
R_U = 6
R_TMP = 7

# подпрограмма EXTRACT использует M3..M6
R_RET, R_DIG, R_VW, R_P = 3, 4, 5, 6


def fconst(v: float) -> int:
    return H.double_to_besm6(v)


def gost(text: str) -> list[int]:
    import dubna as D
    return D.gost_bytes(text)


# ── Двухпроходный ассемблер (метка = адрес слова) ───────────────────────────
class Prog:
    def __init__(self, base: int = BASE):
        self.base = base
        self.words: list[tuple] = []
        self._pending = None
        self.labels: dict[str, int] = {}

    def _align(self) -> None:
        if self._pending is not None:
            self.words.append(("h", self._pending))
            self._pending = None

    def label(self, name: str) -> None:
        self._align()
        self.labels[name] = self.base + len(self.words)

    def emit(self, name, addr=0, reg=0) -> None:
        hw = (name, addr, reg)
        if self._pending is None:
            self._pending = hw
        else:
            self.words.append(("hh", self._pending, hw))
            self._pending = None

    # читаемые псевдонимы
    def xta(self, a, r=0): self.emit("xta", a, r)
    def atx(self, a, r=0): self.emit("atx", a, r)
    def a_x(self, a, r=0): self.emit("a-x", a, r)
    def aplus(self, a, r=0): self.emit("a+x", a, r)
    def astar(self, a, r=0): self.emit("a*x", a, r)
    def aax(self, a, r=0): self.emit("aax", a, r)
    def aox(self, a, r=0): self.emit("aox", a, r)
    def aex(self, a, r=0): self.emit("aex", a, r)
    def ita(self, r): self.emit("ita", r, 0)      # A = M[r]
    def ati(self, r): self.emit("ati", r, 0)      # M[r] = A (поле адреса = номер M)
    def vtm(self, a, r): self.emit("vtm", a, r)
    def utm(self, a, r): self.emit("utm", a, r)
    def jm(self, k, r): self.emit("j+m", k, r)
    def mtj(self, k, r): self.emit("mtj", k, r)
    def uza(self, a, r=0): self.emit("uza", a, r)
    def u1a(self, a, r=0): self.emit("u1a", a, r)
    def uj(self, a, r=0): self.emit("uj", a, r)
    def vzm(self, a, r): self.emit("vzm", a, r)
    def v1m(self, a, r): self.emit("v1m", a, r)
    def stop(self): self.emit("stop")
    def ext(self, code, a=0, r=0): self.emit("*" + code, a, r)

    def data(self, name: str | None, word: int) -> None:
        self._align()
        if name:
            self.labels[name] = self.base + len(self.words)
        self.words.append(("d", word & MASK48))

    def data_block(self, name: str, words: list[int]) -> None:
        self._align()
        self.labels[name] = self.base + len(self.words)
        for w in words:
            self.words.append(("d", w & MASK48))

    def _addr(self, a) -> int:
        if isinstance(a, int):
            return a & 0x7FFF
        if "+" in a:
            nm, off = a.split("+", 1)
            return (self.labels[nm] + int(off)) & 0x7FFF
        if "-" in a and not a.startswith("-"):
            nm, off = a.split("-", 1)
            return (self.labels[nm] - int(off)) & 0x7FFF
        return self.labels[a] & 0x7FFF

    def _enc(self, hw) -> int:
        name, a, reg = hw
        return H.encode_half(name, self._addr(a), reg & 0xF)

    def assemble(self) -> list[int]:
        out = []
        for item in self.words:
            if item[0] == "d":
                out.append(item[1])
            elif item[0] == "h":
                out.append(self._enc(item[1]) << 24)
            else:
                out.append((self._enc(item[1]) << 24) | self._enc(item[2]))
        if self._pending is not None:
            out.append(self._enc(self._pending) << 24)
        return out


# ── Построение программы ────────────────────────────────────────────────────
def build() -> tuple[Prog, list[int], str]:
    p = Prog()
    seq = 0

    def newlab(tag):
        nonlocal seq
        seq += 1
        return f"{tag}_{seq}"

    # Сброс в начале: M1=1 (единица для j+m)
    p.vtm(1, R_ONE)

    # ── Фаза 1. Чтение экземпляра с ленты через *70 в страницу 16 ───────────
    p.ext("70", "CTRLIN")          # read unit24 -> page16, zone0

    # Копируем a,b,c из страницы 16 в низкие массивы (страница 16 недоступна
    # короткой адресацией, поэтому работаем через индексный указатель).
    p.vtm(INPUT_BASE, R_TMP)       # M[TMP] = 16384
    for i in range(N):
        p.xta(2 + i, R_TMP); p.atx(f"AARR+{i}")
    for j in range(M):
        p.xta(5 + j, R_TMP); p.atx(f"BARR+{j}")
    for k in range(N * M):
        p.xta(9 + k, R_TMP); p.atx(f"CARR+{k}")

    # ── Фаза 2. Остаточная сеть ──────────────────────────────────────────────
    # eu/ev/ecap/ecost инициализированы статически (данные). Заполняем то,
    # что зависит от экземпляра.
    for i in range(N):                       # ecap(src->sup_i) = a[i]
        p.xta(f"AARR+{i}"); p.atx(f"ECAP+{FWD_S[i]}")
    for j in range(M):                       # ecap(cons_j->snk) = b[j]
        p.xta(f"BARR+{j}"); p.atx(f"ECAP+{FWD_C[j]}")
    for i in range(N):
        for j in range(M):
            idx = i * M + j
            p.xta(f"CARR+{idx}"); p.atx(f"ECOST+{FWD_IJ[i][j]}")
            # обратное ребро: cost = -c
            p.xta(f"CARR+{idx}"); p.a_x("ZERO"); p.atx(f"ECOST+{REV_IJ[i][j]}")

    # ── Фаза 3. min-cost flow (Беллман–Форд + дополнение) ────────────────────
    p.xta("ZERO"); p.atx("TOTAL")

    p.label("RESTART")
    # dist[v]=INF, pedge[v]=0 для всех v; dist[src]=0
    for v in range(NODES):
        p.xta("INF"); p.atx(f"DIST+{v}")
        p.xta("RAW0"); p.atx(f"PEDGE+{v}")
    p.xta("ZERO"); p.atx(f"DIST+{SRC}")

    p.vtm(NODES, R_ITER)
    p.label("ITER_BODY")
    p.xta("RAW1"); p.atx("DONE")             # done=1
    p.vtm(0, R_K)
    p.vtm(E, R_KC)
    p.label("K_BODY")
    p.xta("ECAP", R_K); p.uza("K_NEXT")      # ecap[k]==0 -> skip (ecap>=0)
    p.xta("EU", R_K); p.ati(R_U)             # u=eu[k]
    p.xta("EV", R_K); p.ati(R_V)             # v=ev[k]
    p.xta("DIST", R_U); p.a_x("INF"); p.uza("K_NEXT")   # dist[u]==INF
    p.xta("DIST", R_U); p.aplus("ECOST", R_K); p.atx("ND")   # nd=dist[u]+ecost[k]
    p.xta("ND"); p.a_x("DIST", R_V); p.aax("SIGN"); p.uza("K_NEXT")  # nd>=dist[v]
    p.xta("ND"); p.atx("DIST", R_V)          # dist[v]=nd
    p.ita(R_K); p.atx("PEDGE", R_V)          # pedge[v]=k
    p.xta("RAW0"); p.atx("DONE")             # done=0
    p.label("K_NEXT")
    p.jm(R_K, R_ONE)
    p.utm(0o77777, R_KC)
    p.v1m("K_BODY", R_KC)
    p.xta("DONE"); p.aex("RAW1"); p.uza("BF_DONE")   # done==1 -> конец
    p.utm(0o77777, R_ITER)
    p.v1m("ITER_BODY", R_ITER)

    p.label("BF_DONE")
    p.xta(f"DIST+{SNK}"); p.a_x("INF"); p.uza("NO_PATH")   # нет пути

    # ── Поиск узкого места вдоль пути (v=snk .. src) ─────────────────────────
    p.xta("INF"); p.atx("MINF")
    p.vtm(SNK, R_V)
    p.label("BOTTL")
    p.vzm("BOTTL_DONE", R_V)                  # v==src(0)
    p.xta("PEDGE", R_V); p.ati(R_K)
    p.xta("ECAP", R_K); p.a_x("MINF"); p.aax("SIGN"); p.u1a("BOTTL_SET")
    p.uj("BOTTL_CONT")
    p.label("BOTTL_SET")
    p.xta("ECAP", R_K); p.atx("MINF")
    p.label("BOTTL_CONT")
    p.xta("EU", R_K); p.ati(R_V)
    p.uj("BOTTL")
    p.label("BOTTL_DONE")

    # ── Дополнение потока вдоль пути ─────────────────────────────────────────
    p.vtm(SNK, R_V)
    p.label("AUG")
    p.vzm("AUG_END", R_V)
    p.xta("PEDGE", R_V); p.ati(R_K)
    p.xta("ECAP", R_K); p.a_x("MINF"); p.atx("ECAP", R_K)
    p.ita(R_K); p.aax("RAW1"); p.uza("AUG_EVEN")   # k чётное -> k+1
    p.mtj(R_TMP, R_K); p.utm(0o77777, R_TMP)        # k-1
    p.xta("ECAP", R_TMP); p.aplus("MINF"); p.atx("ECAP", R_TMP)
    p.uj("AUG_NEXT")
    p.label("AUG_EVEN")
    p.mtj(R_TMP, R_K); p.jm(R_TMP, R_ONE)           # k+1
    p.xta("ECAP", R_TMP); p.aplus("MINF"); p.atx("ECAP", R_TMP)
    p.label("AUG_NEXT")
    p.xta("EU", R_K); p.ati(R_V)
    p.uj("AUG")
    p.label("AUG_END")
    p.xta("MINF"); p.astar(f"DIST+{SNK}"); p.aplus("TOTAL"); p.atx("TOTAL")
    p.uj("RESTART")

    # ── Фаза 4. Матрица перевозок x(i,j)=1e6-ecap(fwd) ──────────────────────
    p.label("NO_PATH")
    for i in range(N):
        for j in range(M):
            p.xta("INF"); p.a_x(f"ECAP+{FWD_IJ[i][j]}"); p.atx(f"XARR+{i * M + j}")

    # ── Фаза 5. Запись результата на ленту, чтение обратно, сверка ───────────
    p.vtm(RESULT_BASE, R_TMP)
    p.xta("N_F");   p.atx(0, R_TMP)
    p.xta("M_F");   p.atx(1, R_TMP)
    p.xta("TOTAL"); p.atx(2, R_TMP)
    for k in range(N * M):
        p.xta(f"XARR+{k}"); p.atx(3 + k, R_TMP)
    p.ext("70", "CTRLW")           # запись страницы 17 на устройство 30
    p.ext("70", "CTRLR")           # чтение обратно в страницу 18

    p.vtm(READBACK_BASE, R_TMP)    # R_TMP = база прочитанного
    p.xta("RAW1"); p.atx("IOK")
    p.xta(2, R_TMP); p.a_x("TOTAL"); p.u1a("VFAIL")
    for k in range(N * M):
        p.xta(3 + k, R_TMP); p.a_x(f"XARR+{k}"); p.u1a("VFAIL")
    p.uj("VOK")
    p.label("VFAIL")
    p.xta("RAW0"); p.atx("IOK")
    p.label("VOK")

    # ── Фаза 6. Текст для АЦПУ ───────────────────────────────────────────────
    p.xta("IOK"); p.uza("MISMATCH")

    # раскладка символов
    layout: list[tuple] = []

    def add_fix(s):
        for b in gost(s):
            layout.append(("fix", b & 0xFF))

    def add_num(fid, width):
        for k in range(width):
            layout.append(("num", fid, width - 1 - k))

    add_fix("FROM TAPE: COST = ")
    add_num(0, 10)
    layout.append(("fix", 0x8C))
    for i in range(N):
        for j in range(M):
            add_num(1 + i * M + j, 5)
        layout.append(("fix", 0x8C))
    add_fix("TAPE READBACK OK")
    layout.append(("fix", 0x8C))
    add_fix("DONE")
    layout.append(("fix", 0x8C))
    while len(layout) % 6:
        layout.append(("fix", 0x0F))

    nwords = len(layout) // 6
    # источники значений полей для V0/VWORK (из прочитанного с ленты)
    p.vtm(READBACK_BASE, R_TMP)
    for fid in range(1 + N * M):
        src_off = 2 if fid == 0 else 3 + (fid - 1)
        p.xta(src_off, R_TMP)
        p.atx(f"V0+{fid}")
        p.atx(f"VWORK+{fid}")

    # базовые слова и заполнение цифр
    for wi in range(nwords):
        chunk = layout[wi * 6:(wi + 1) * 6]
        base = 0
        for b, cell in enumerate(chunk):
            if cell[0] == "fix":
                base |= cell[1] << (40 - 8 * b)
        p.xta(f"BW_{wi}"); p.atx("ACC")
        for b, cell in enumerate(chunk):
            if cell[0] != "num":
                continue
            _, fid, pw = cell
            pconst = f"PW{pw}"
            tbl = f"TABLE{b}"
            if pw > 0:
                sp = newlab("SP")
                dn = newlab("DN")
                rt = newlab("RT")
                p.xta(f"V0+{fid}"); p.a_x(pconst); p.aax("SIGN"); p.u1a(sp)
                p.vtm(f"VWORK+{fid}", R_VW); p.vtm(pconst, R_P); p.vtm(rt, R_RET)
                p.uj("EXTRACT")
                p.label(rt)
                p.xta(tbl, R_DIG); p.aox("ACC"); p.atx("ACC")
                p.uj(dn)
                p.label(sp)
                p.vtm(0o17, R_DIG)                                # пробел = 0x0F
                p.xta(tbl, R_DIG); p.aox("ACC"); p.atx("ACC")
                p.label(dn)
            else:
                rt = newlab("RT")
                p.vtm(f"VWORK+{fid}", R_VW); p.vtm(pconst, R_P); p.vtm(rt, R_RET)
                p.uj("EXTRACT")
                p.label(rt)
                p.xta(tbl, R_DIG); p.aox("ACC"); p.atx("ACC")
        p.xta("ACC"); p.atx(f"TEXT+{wi}")

    p.ext("64", "LP")
    p.stop()

    # ── Ветка несовпадения ───────────────────────────────────────────────────
    p.label("MISMATCH")
    p.ext("64", "BADCARD")
    p.stop()

    # ── Подпрограмма EXTRACT: VWORK -= digit*P; M[R_DIG]=digit ───────────────
    p.label("EXTRACT")
    p.vtm(0, R_DIG)
    p.label("EX_LOOP")
    p.xta(0, R_VW); p.a_x(0, R_P); p.aax("SIGN"); p.u1a("EX_DONE")
    p.xta(0, R_VW); p.a_x(0, R_P); p.atx(0, R_VW)
    p.jm(R_DIG, R_ONE)
    p.uj("EX_LOOP")
    p.label("EX_DONE")
    p.uj(0, R_RET)

    # ── Данные ───────────────────────────────────────────────────────────────
    # константы
    p.data("ZERO", 0)
    p.data("ONE_F", fconst(1.0))
    p.data("N_F", fconst(float(N)))
    p.data("M_F", fconst(float(M)))
    p.data("THREE_F", fconst(3.0))
    p.data("FOUR_F", fconst(4.0))
    p.data("INF", fconst(1000000.0))
    p.data("SIGN", SIGN_MASK)
    p.data("RAW0", 0)
    p.data("RAW1", 1)
    for pw in range(10):
        p.data(f"PW{pw}", fconst(float(10 ** pw)))

    # входные массивы и рабочие
    p.data_block("AARR", [0] * N)
    p.data_block("BARR", [0] * M)
    p.data_block("CARR", [0] * (N * M))
    # eu/ev/ecap/ecost — статическая инициализация
    eu = [0] * E
    ev = [0] * E
    ecap = [0] * E
    ecost = [0] * E
    for i in range(N):
        eu[FWD_S[i]] = SRC; ev[FWD_S[i]] = i + 1
        eu[REV_S[i]] = i + 1; ev[REV_S[i]] = SRC
    for i in range(N):
        for j in range(M):
            eu[FWD_IJ[i][j]] = i + 1; ev[FWD_IJ[i][j]] = N + 1 + j
            eu[REV_IJ[i][j]] = N + 1 + j; ev[REV_IJ[i][j]] = i + 1
            ecap[FWD_IJ[i][j]] = fconst(1000000.0)
    for j in range(M):
        eu[FWD_C[j]] = N + 1 + j; ev[FWD_C[j]] = SNK
        eu[REV_C[j]] = SNK; ev[REV_C[j]] = N + 1 + j
    p.data_block("EU", eu)
    p.data_block("EV", ev)
    p.data_block("ECAP", ecap)
    p.data_block("ECOST", ecost)
    p.data_block("DIST", [0] * NODES)
    p.data_block("PEDGE", [0] * NODES)
    p.data_block("XARR", [0] * (N * M))
    p.data_block("V0", [0] * (1 + N * M))
    p.data_block("VWORK", [0] * (1 + N * M))
    p.data("ND", 0)
    p.data("TOTAL", 0)
    p.data("MINF", 0)
    p.data("DONE", 0)
    p.data("IOK", 0)
    p.data("ACC", 0)

    # слова управления *70
    ctrl_in = (1 << 39) | (INPUT_UNIT << 12) | (INPUT_PAGE << 30)
    ctrl_w = (SCRATCH_UNIT << 12) | (RESULT_PAGE << 30)
    ctrl_r = (1 << 39) | (SCRATCH_UNIT << 12) | (READBACK_PAGE << 30)
    p.data("CTRLIN", ctrl_in)
    p.data("CTRLW", ctrl_w)
    p.data("CTRLR", ctrl_r)

    # OR-таблицы: TABLE_b[v] = v << (40-8b)
    for b in range(6):
        shift = 40 - 8 * b
        p.data_block(f"TABLE{b}", [v << shift for v in range(16)])

    # текстовые базовые слова, сам текст, терминатор и дескриптор E64
    for wi in range(nwords):
        chunk = layout[wi * 6:(wi + 1) * 6]
        base = 0
        for b, cell in enumerate(chunk):
            if cell[0] == "fix":
                base |= cell[1] << (40 - 8 * b)
        p.data(f"BW_{wi}", base)
    p.data_block("TEXT", [0] * nwords)
    p.data("TERM", 0x99 << 40)
    # дескриптор печати: LP -> (start=TEXT,end=0); далее info finish GOST
    p.label("LP")
    p.words.append(("d", 0))          # указатель, патчится ниже на (TEXT<<24)
    p.words.append(("d", (1 << 23)))  # INFO: format=0 (GOST), finish=1
    # BADCARD: короткий текст несовпадения
    p.data_block("BADTXT", _pack_gost("TAPE READBACK MISMATCH\nDONE\n", term=True))
    p.label("BADCARD")
    p.words.append(("d", 0))
    p.words.append(("d", (1 << 23)))

    _patch_lp(p, "LP", "TEXT")
    _patch_lp(p, "BADCARD", "BADTXT")

    return p, _make_tape(), _expected_output()


def _pack_gost(text: str, term: bool) -> list[int]:
    """Упаковать GOST-байты в слова по 6; 0x8C в тексте — перевод строки."""
    bytes_ = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\n":
            bytes_.append(0x8C)
            i += 1
        else:
            bytes_.extend(gost(ch))
            i += 1
    while len(bytes_) % 6:
        bytes_.append(0x0F)
    words = []
    for k in range(0, len(bytes_), 6):
        chunk = bytes_[k:k + 6]
        w = 0
        for b, byte in enumerate(chunk):
            w |= (byte & 0xFF) << (40 - 8 * b)
        words.append(w)
    if term:
        words.append(0x99 << 40)
    return words


def _patch_lp(p: Prog, ptr_lbl: str, text_lbl: str) -> None:
    """Присвоить слову-указателю ptr_lbl значение (адрес text_lbl << 24)."""
    # находим индекс слова, где лежит метка ptr_lbl
    target = p.labels[ptr_lbl]
    idx = target - p.base
    # слово хранится как ('d', value) возможно в составе ('h'/'hh')? Нет, data -> ('d',)
    item = p.words[idx]
    assert item[0] == "d", f"{ptr_lbl}: ожидалось слово данных"
    p.words[idx] = ("d", (p.labels[text_lbl] & 0x7FFF) << 24)


def _make_tape() -> list[int]:
    """Образ ленты transport.24: зона 0 = [n,m,a,b,c] как float-слова."""
    words = [0] * 1024
    words[0] = fconst(float(N))
    words[1] = fconst(float(M))
    a = [30, 40, 20]
    b = [20, 30, 30, 10]
    c = [[2, 3, 2, 4], [3, 2, 5, 1], [4, 3, 2, 6]]
    for i in range(N):
        words[2 + i] = fconst(float(a[i]))
    for j in range(M):
        words[5 + j] = fconst(float(b[j]))
    for i in range(N):
        for j in range(M):
            words[9 + i * M + j] = fconst(float(c[i][j]))
    return words


def _expected_output() -> str:
    total, mat = _reference()
    lines = [f"FROM TAPE: COST = {total:10d}"]
    for row in mat:
        lines.append("".join(f"{v:5d}" for v in row))
    lines.append("TAPE READBACK OK")
    lines.append("DONE")
    return "\n".join(lines)


def _reference():
    """Эталон: min-cost flow так же, как в исходнике (для теста)."""
    n, m = N, M
    a = [30, 40, 20]
    b = [20, 30, 30, 10]
    c = [[2, 3, 2, 4], [3, 2, 5, 1], [4, 3, 2, 6]]
    nodes = n + m + 2
    src, snk = 1, nodes
    Ee = 0
    eu = [0]; ev = [0]; cap = [0]; cost = [0]
    fwd = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        Ee += 1; eu.append(src); ev.append(i + 1); cap.append(a[i - 1]); cost.append(0)
        Ee += 1; eu.append(i + 1); ev.append(src); cap.append(0); cost.append(0)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            Ee += 1; fwd[i][j] = Ee
            eu.append(i + 1); ev.append(n + 1 + j); cap.append(1000000); cost.append(c[i - 1][j - 1])
            Ee += 1; eu.append(n + 1 + j); ev.append(i + 1); cap.append(0); cost.append(-c[i - 1][j - 1])
    for j in range(1, m + 1):
        Ee += 1; eu.append(n + 1 + j); ev.append(snk); cap.append(b[j - 1]); cost.append(0)
        Ee += 1; eu.append(snk); ev.append(n + 1 + j); cap.append(0); cost.append(0)
    total = 0
    inf = 1000000
    while True:
        dist = [inf] * (nodes + 1); pe = [0] * (nodes + 1); dist[src] = 0
        for _ in range(nodes):
            done = 1
            for k in range(1, Ee + 1):
                if cap[k] <= 0: continue
                u, v = eu[k], ev[k]
                if dist[u] >= inf: continue
                nd = dist[u] + cost[k]
                if nd >= dist[v]: continue
                dist[v] = nd; pe[v] = k; done = 0
            if done: break
        if dist[snk] >= inf: break
        minf = inf; v = snk
        while v != src:
            k = pe[v]
            if cap[k] < minf: minf = cap[k]
            v = eu[k]
        v = snk
        while v != src:
            k = pe[v]; cap[k] -= minf
            if k % 2 == 1: cap[k + 1] += minf
            else: cap[k - 1] += minf
            v = eu[k]
        total += minf * dist[snk]
    mat = [[1000000 - cap[fwd[i][j]] for j in range(1, m + 1)] for i in range(1, n + 1)]
    return total, mat


# ── Запись .dub и образа ленты ──────────────────────────────────────────────
def write_outputs(p: Prog, tape_words: list[int]) -> Path:
    words = p.assemble()
    lines = ["*name transport_tape (K584 compiled)", f"*trans-main:{BASE:o}",
             f"*tape:{INPUT_UNIT:o}/{INPUT_TAPE}"]
    for w in words:
        lines.append("`" + format(w & MASK48, "016o"))
    lines += ["*execute", "*end file", ""]
    dub = ROOT / "dubs" / "transport_tape.dub"
    dub.write_text("\n".join(lines), encoding="utf-8")
    tp = ROOT / "tapes" / INPUT_TAPE
    tp.write_bytes(b"".join((w & MASK48).to_bytes(6, "big") for w in tape_words))
    return dub


def main() -> None:
    ap = argparse.ArgumentParser(description="Сборка транспортной задачи для К584")
    ap.add_argument("--run", action="store_true", help="прогнать после сборки")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    p, tape_words, expected = build()
    dub = write_outputs(p, tape_words)
    words = p.assemble()
    print(f"собрано: {len(words)} слов, .dub={dub.name}, лента={INPUT_TAPE}, "
          f"base={BASE:o}")
    print("ожидаемый вывод:")
    print(expected.replace("\x8c", ""))  # (для справки)

    if args.run:
        import dubna as D
        res = D.run_dub(dub, max_halves=3_000_000, verbose=args.verbose)
        print("--- вывод АЦПУ ---")
        print(res.output)
        print(f"[run] A={res.a}, полуслов={res.halves}, halt={res.halted}, "
              f"unhandled={res.cpu.io.unhandled}")


if __name__ == "__main__":
    main()
