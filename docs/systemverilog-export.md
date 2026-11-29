# SystemVerilog RTL

## Назначение

Каталог `sv/rtl/` содержит **рукописный RTL** БЭСМ-6: регистры, декодер,
адресный узел, 52-битное АЛУ, интерфейс памяти, четырёхфазный контроль и
верхний уровень с явными интерфейсами между блоками. Это не плоский дамп
NAND-сетей и не сгенерированная таблица соединений.

Источником истины для проверяемого поведения остаются Python/C# gate-контур и
замороженный v3 netlist в `tools/export_gate_machine.py`. RTL — отдельное
описание архитектуры, а не замена этому эталону. Эквивалентность RTL и v3 gate
композита **не доказана**: локально нет `verilator`, `iverilog` или `yosys`.

## Логическая схема блоков

```mermaid
flowchart LR
  MEMIN["fetch_data_i<br/>48-bit word"] --> HALF["K/H half selector"]
  KH["K/H<br/>15+1"] --> HALF
  HALF --> W["W latch<br/>24-bit"]
  W --> DEC["decoder<br/>80 opcodes"]
  DEC --> CTL["control FSM<br/>RPK/PVR/SPOP/IZOP/RETIRE"]
  W --> AU["address unit<br/>M0..M15, C/M16, ApplyC"]
  AU --> EA["effective address<br/>15-bit wrap"]
  CTL --> MEM["memory interface<br/>req/ready + 8x50 BRZ"]
  EA --> MEM
  MEM --> OP["operand latch<br/>48-bit"]
  OP --> ALU["ALU<br/>52-bit + flags"]
  RF["arch regs<br/>A/Y/R/K/H/C/ApplyC/M"] --> ALU
  ALU --> RF
  AU --> RF
  CTL --> RF
  RF --> KH
  DEC --> RF
  CTL --> EXT["extracode request<br/>explicit boundary"]
```

`C/M16` не имеет второго хранения: `besm6_address_unit.sv` получает один 15-битный
вход `c_i`. `M0` не имеет DFF: в адресном узле он жёстко равен нулю, в
`besm6_core.sv` есть отдельное read-представление `m_read[0] = 0`, а запись в
`m[0]` подавляется в `besm6_arch_regs.sv`.

## Состав RTL

| Файл | Содержание |
|---|---|
| `besm6_pkg.sv` | типы, 80 кодов команд, коды АЛУ, режимы R, поля управления |
| `besm6_decoder.sv` | декодер всех 80 проектных мнемоник; явный `valid` / `unsupported` / `trap` / `extracode` |
| `besm6_alu.sv` | 52-битное комбинационное АЛУ: PASS_A/B, ADD, SUB, REVSUB, AND, OR, XOR и флаги |
| `besm6_address_unit.sv` | M0 = константа ноль, C/M16 = один регистр, ApplyC, 15-битное сложение адреса |
| `besm6_arch_regs.sv` | владелец A/Y/R/K/H/C/ApplyC/M1..M15; PVR фиксирует W, RETIRE публикует результаты и ветвление |
| `besm6_memory_if.sv` | handshake `req/ready`, 8×50 store buffer BRZ, внешний порт памяти |
| `besm6_control.sv` | фазы RPK → PVR → SPOP → IZOP → RETIRE, ожидание `ready`, hold/clear и счётчик retired |
| `besm6_core.sv` | верхний уровень: выборка полуслова, W-защёлка, декодер, адресный узел, АЛУ, ветвление и публикация |
| `besm6_rtl.f` | порядок компиляции файлов; сам инструмент в репозитории не поставляется |

## Фазовый контракт

Один командный цикл разделён на четыре явные фазы:

1. **RPK / IDLE** — выборка полуслова по K/H и декодирование живого слова;
2. **PVR / PREPARED-вход** — фиксация W, последовательное продвижение K/H и
   захват адресных полей;
3. **SPOP / PREPARED** — адрес операнда, `req`, ожидание `ready` и фиксация слова;
4. **IZOP / ACTIVE** — комбинационное АЛУ, запись в store buffer, ожидание
   `ready` для store и запрос extracode;
5. **RETIRE / COMPLETE** — публикация A/Y/R/C/M, ветвление K/H и инкремент
   `retired`.

После PVR выборка уже указывает на следующее полуслово, поэтому все последующие
фазы декодируют защёлкнутое `W`, а не `fetch_data_i`. Ветвление не меняет K/H при
выборке: оно применяется на RETIRE и перекрывает последовательное продвижение.

Приоритет next-state: `clear > retire > pvr > spop > izop > stay`. SPOP и IZOP
ждут `mem_ready_i`; store стоит одного чтения операнда и одной записи. Поведение
`clear`/`hold` повторяет порядок C# `ResolveNext` и `gate_microsequence.py`, но
само RTL не использует 4-состояние `X/Z` разрешение v3 netlist: это синхронный
двухзначный логический контур.

## Что реально подключено к опкодам

RTL не выдаёт весь набор команд за реализованный. Ниже — явная граница.

**Подключено к тракту:**

- `xta` — чтение памяти в A, режим R_LOG;
- `atx` — запись A в память; M[reg] инкрементируется только для формы
  `addr=0, reg=15`;
- `aax`, `aex`, `aox` — логические операции АЛУ, Y = 0 / старое A / 0;
- `ati`, `mtj`, `j+m`, `vtm`, `utm` — адресные/индексные записи M;
- `uj`, `vzm`, `v1m`, `*36`, `vjm`, `vlm` — переходы; `vlm` инкрементирует M
  только при взятом переходе;
- `uza`, `u1a` — переходы с условием по режиму R (additive/multiplicative/logical);
- `utc`, `wtc` — установка C/ApplyC; нулевое значение не затирает C;
- `xtr`, `ntr` — запись R из памяти или адресного поля;
- `stop` — halt после RETIRE;
- extracode/privileged — явный `extracode_req_o`, без гостевого обработчика.

**Явный trap вместо ложной поддержки:**

- `stx`, `xts`, `ita`, `its`, `sti` — требуют второго перехода памяти/стека;
- `a+x`, `a-x`, `x-a`, `amx`, `a*x`, `a/x`, `avx`, `arx`, `apx`, `aux`,
  `acx`, `anx` — нужен полный 48-битный формат БЭСМ-6 и floating-АЛУ;
- `e+x`, `e-x`, `e+n`, `e-n`, `asx`, `asn` — экспонента/сдвиг;
- `rte`, `yta` — mode-dependent публикация, не входит в текущий тракт.

АЛУ содержит операции ADD/SUB/REVSUB и флаги, но это **не** выдаётся за
реализованное floating-сложение БЭСМ-6: соответствующие опкоды намеренно
поднимают `trap`. Также `extracode_result_i` пока не публикуется в A
автоматически — внешняя граница должна удерживать `completion_held_i` и
использовать собственный явный интерфейс возврата.

RTL использует канонический индекс opcode из `tools/besm6tape.py`: короткие
`half[17:12]` → 0..63, длинные `64 + half[18:15]` → 64..79. В замороженном v3
composite есть иное соглашение для длинных opcode-битов; поэтому сравнение RTL с
ним не заявлено.

## Границы, которые не реализованы в RTL

- нет guest OS handler и guest arithmetic service;
- нет device controller; extracode заканчивается явным `extracode_req_o`;
- нет реальной DRAM с RAS/CAS, refresh и arbitration — только `req/ready`;
- нет подтверждённой загрузки ОС, Dhrystone или verified output;
- нет паспортной раскладки выводов, напряжения, таймингов и BOM;
- нет temp-задержек: `timingStatus=unknown`;
- часть мнемоник явно поднимает `trap`; это различие с v3 gate composite не
  скрывается.

## Проверка и статус

Текстовый контроль и минимальный симуляционный smoke:

```powershell
$PY = "C:\Users\SolopiyA\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
& $PY -X utf8 -m unittest tests.test_besm6_rtl -v
& $PY -X utf8 tools/rtl_sim.py --mem sv/tb/fixtures/smoke.mem
& $PY -X utf8 tools/rtl_sim.py --mem sv/tb/fixtures/hello.mem
```

`tools/rtl_sim.py` находит `iverilog`/`vvp` в `PATH`, `IVERILOG_BIN` или
портативном каталоге; при отсутствии симулятора тест `skipped`, а скрипт даёт
явную ошибку. Это единственный оставшийся Python-тест в `tests/`; остальные
удалены по явному указанию пользователя.

Проверено на Icarus Verilog 12:

- RTL компилируется `-g2012`;
- smoke-образ `xta 0 / atx 1 / stop`: `A=0x123456789abc`, память `M[1]`
  получает то же слово, остановка через `retired=3`;
- `hello.mem` (5 слов `dubs/hello.dub`) доходит до `stop`, `K=0o1001`, `H=1`,
  без trap/unsupported;
- Icarus 12 предупреждает о part-select/`unique` внутри `always_*`; результаты
  smoke проверены отдельно. Это не синтез и не временная проверка.

Ограничение smoke: `*64` и `ij` остаются границей extracode. Для `hello.dub`
RTL не печатает `HI` и даёт `R=0`, тогда как C# hosted-путь даёт `R=4`;
это ожидаемое различие, пока нет гостевого обработчика. Симулятор **не**
доказывает загрузку `.dub` или ОС.

Плоский SV-артефакт `sv/generated/composite/besm6_gate_machine.sv`, exporter
`tools/export_gate_machine_sv.py` и их тесты удалены как superseded: они
представляли собой дамп 219099 NAND-вентилей, а не нормальный RTL. Замороженный
v3 binary netlist и его SHA-256 остаются эталонной точкой в
`tools/export_gate_machine.py`.

```text
verified=false
hardwareOsBootProven=false
timingStatus=unknown
readiness 38.4% → 38.4%
date 30.11.2026
```

Новый RTL не повышает готовность: нет симуляции, синтеза, таймингов,
дифференциальной эквивалентности с v3 и аппаратной загрузки ОС.
