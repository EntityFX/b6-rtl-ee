# Попытка обобщённого синтеза: что OSS-инструменты могут и не могут дать

Статус: **отображённый синтез и STA остаются BLOCKED**. Был получен ограниченный *обобщённый*
gate-level netlist, и он чисто прочитан обратно. Это **не**
технологически отображённый netlist, и он не имеет смысла для тайминга, площади (um²) или fmax.

- Дата: 01.12.2026
- HEAD: `3c3fb19`
- Замороженный снимок: `git archive 3c3fb19`, извлечён в
  `%TEMP%\opencode\b6-synth-3c3fb19` (правки рабочего дерева не использовались)
- Область: эта попытка добавила только новые файлы в
  `archive/synth/synthesis-attempt/`; она не редактировала RTL/tests/docs/tools и
  не коммитила. (Правки рабочего дерева других агентов не использовались: снимок —
  `git archive 3c3fb19`.)

## Ответ на главный вопрос

Yosys может выдавать свои **внутренние обобщённые вентильные ячейки** (`$_AND_`, `$_OR_`,
`$_XOR_`, `$_MUX_`, `$_DFF_*`, ...) без какого-либо файла Liberty. Это
*обобщённый gate-level / структурный* netlist, **не технологическое отображение**:

- библиотека стандартных ячеек не выбрана;
- нет площади ячеек (µm²), нет fmax, нет slack, нет мощности;
- OpenSTA не может связать его без соответствующей библиотеки;
- `synth/complete/run_sta.ps1` отвергает его по замыслу (он содержит `$_AND_` и т.д.).

Поэтому честный результат: **обобщённый/структурный netlist, а не отображённый netlist.**

Что действительно сработало:

| Поток | Результат |
| --- | --- |
| Yosys + Slang, только CPU (`besm6_core`), облегчённый обобщённый поток | **PASS** (обобщённые ячейки, чистое обратное чтение) |
| Yosys + Slang, полный SoC, `synth -noabc` | **FAIL** — переполнение стека `0xC00000FD` в SAT `share` через ~2 ч 50 мин |
| Yosys + Slang, полный SoC, облегчённый поток | **FAIL** — exit 3 внутри `techmap` (понижение 192-битной математики) |
| То же, бинарник Yosys со стеком 64 MiB | **FAIL** — идентичный exit 3, значит дело не в глубине стека |
| sv2v → нативный Yosys, полный SoC, hosted-сервисы в чёрных ящиках | **PASS** (обобщённые ячейки, чистое обратное чтение) |

Yosys + Slang **сглаживает весь SoC в один модуль**, поэтому hosted-сервисы
нельзя превратить в чёрные ящики после элаборации. Поэтому ограниченный результат полного SoC
использует фронтенд `sv2v` (иерархия сохранена) и превращает в чёрные ящики
`besm6_math`, `besm6_print`, `besm6_media`.

## Инструментарий

| Инструмент | Версия / статус |
| --- | --- |
| Yosys | 0.71+140 (git 0aea618d4) |
| Плагин Yosys Slang | slang revision 12.1.0+42710c788 |
| sv2v | v0.0.13 |
| ABC (`yosys-abc`) | 1.01 (доступен, **не использовался**: нет входа Liberty) |
| OpenSTA (`sta.exe`) | **ОТСУТСТВУЕТ** |
| Liberty `.lib` / `.liberty` | **ОТСУТСТВУЕТ** (искали в repo, suite, `C:\tools`) |

## Воспроизведение

### 0. Замороженный снимок

```powershell
$dest = "$env:TEMP\opencode\b6-synth-3c3fb19"
New-Item -ItemType Directory -Force $dest | Out-Null
git archive 3c3fb19 | tar -x -C $dest
```

### 1. Обобщённый netlist Yosys + Slang только для CPU (PASS)

Запуск из корня снимка:

```powershell
yosys -Q -m slang -l cpu_generic_lean.log -p `
 "read_slang -j 1 --unroll-limit 16000 --single-unit -f archive/synth/cpu/besm6_cpu.f --top besm6_core; hierarchy -check -top besm6_core; proc; opt -full; memory_map; opt; techmap; opt; check; stat; stat -tech cmos; write_verilog -noexpr -noattr besm6_cpu_generic_gates.v"
```

Результат: exit 0; `check` сообщил 0 проблем.

- Обобщённые ячейки: **180,831**
  (`$_AND_` 47,820, `$_MUX_` 72,523, `$_OR_` 28,409, `$_XOR_` 22,536,
  `$_NOT_` 8,305, `$_DFFE_PP0P_` 1,202, `$_DFF_PP0_` 36)
- Оценка `stat -tech cmos`: **1,614,692 транзистора** (не включает макросы
  памяти; не µm²)
- Netlist: `artifacts/besm6_cpu_generic_gates.v`, 19,985,896 байт,
  SHA256 `CE9EFA457E7E51846BF1A20CEA33063EB70822A9B1A007F9C315E95FA7BEDDAF`
- Обратное чтение с `share/yosys/simcells.v`: 0 проблем
  (`logs/verify_cpu_netlist_readback.log`)

### 2. Полный SoC Yosys + Slang, обобщённый поток по умолчанию (BLOCKED)

```powershell
yosys -Q -m slang -l full_generic_final.log -p `
 "read_slang -j 1 --unroll-limit 16000 --single-unit -f synth/complete/besm6_complete.f --top besm6_soc_complete_top; hierarchy -check -top besm6_soc_complete_top; synth -top besm6_soc_complete_top -noabc; stat; check; stat -tech cmos; write_verilog -noexpr -noattr besm6_soc_complete_generic_gates.v"
```

- Выход: `-1073741571` (`0xC00000FD`, переполнение стека Windows)
- Последний проход: `3.13 SHARE` (SAT-разделение ресурсов)
- Netlist не записан; полный лог был 20,516,081 байт
- Выдержка: `logs/default_synth_share_crash_excerpt.log`

Облегчённый поток (пропускает `fsm`/`share`/`alumacc`):

```powershell
yosys -Q -m slang -l full_generic_lean.log -p `
 "read_slang ...; hierarchy -check -top besm6_soc_complete_top; proc; opt -full; memory_map; opt; techmap; opt; check; stat; stat -tech cmos; write_verilog -noexpr -noattr besm6_soc_complete_generic_gates.v"
```

- Выход: `3` (процесс прерван внутри `TECHMAP`, без строки `ERROR:`, без netlist)
- Точка сбоя: понижение 192-битной арифметики `$mul`/`$div` из
  `besm6_math` (`pow10_192` и родственные)
- Бинарник со стеком 64 MiB воспроизводит идентичный exit 3
- Выдержки: `logs/full_slang_techmap_abort_excerpt.log`,
  `logs/full_slang_techmap_abort_stack64_excerpt.log`

Почему в этом потоке нет обходного пути с чёрными ящиками: `read_slang` создал ровно
**один модуль** (`besm6_soc_complete_top`), поэтому `blackbox besm6_math` не имеет
модуля, к которому применить (`logs/slang_module_list.log`).

### 3. Полный SoC, sv2v → нативный Yosys, hosted-сервисы в чёрных ящиках (PASS, ограниченно)

```powershell
# From the snapshot root:
$files = Get-Content synth/complete/besm6_complete.f |
  ForEach-Object { $_.Trim() } |
  Where-Object { $_ -match '^sv/.*\.sv$' }
sv2v -I sv/rtl @files > all_sv2v.v

yosys -Q -l generic_bb_sv2v.log -p `
 "read_verilog -sv all_sv2v.v; hierarchy -check -top besm6_soc_complete_top; blackbox besm6_math; blackbox besm6_print; blackbox besm6_media; proc; opt -full; memory_map; opt; techmap; opt; check; stat -hierarchy; stat -tech cmos; write_verilog -noexpr -noattr besm6_soc_complete_generic_bb_sv2v.v"
```

Результат: exit 0; `check` сообщил 0 проблем; netlist прочитан обратно с
`simcells.v` + сгенерированными заглушками чёрных ящиков: 0 проблем.

- Обобщённые ячейки с подмодулями: **218,153**
  (218,150 обобщённых ячеек + 3 экземпляра сервисов в чёрных ящиках)
  - `$_AND_` 59,287
  - `$_MUX_` 79,857
  - `$_OR_` 40,371
  - `$_XOR_` 23,223
  - `$_NOT_` 9,772
  - `$_DFFE_PP0P_` 5,002
  - `$_DFF_PP0_` 377
  - `$_DFFE_PP1P_` 97
  - `$_ALDFFE_PPP_` 162
  - `$_DFF_PP1_` 2
- Оценка `stat -tech cmos` для верхнего уровня: **1,854,452 транзистора**
  (не включает `besm6_math`/`besm6_print`/`besm6_media`; не µm²)
- Netlist: `artifacts/besm6_soc_complete_generic_bb_gates.v`, 35,370,833 байт,
  SHA256 `8610931432B975D39AF106EC204E4D2082FFC3C5AA4CDC2577F7424B2BBA0B7B`
- Заглушки чёрных ящиков: `artifacts/blackbox_stubs.v`
- Логи: `logs/generic_bb_sv2v.log`,
  `logs/verify_netlist_readback.log`

Оговорки, которые относятся к этим числам:

- Логика hosted `math`, `print`, `media` **не синтезирована**; это
  чёрный ящик, соответствующий политике `hosted-services`, описанной в
  `synth/complete/targets/README.md`. Это ограниченный первый этап, а не
  closure полного проекта.
- Netlist содержит внутренние ячейки Yosys; для его чтения требуется
  `share/yosys/simcells.v` (или поток, понимающий Yosys). Это не автономный
  Verilog netlist для OpenSTA.
- Предупреждения синтеза: 17 (память выведена как регистры, два неконстантных
  значения асинхронного сброса). `sv2v` один раз предупредил об усечении
  48-битного литерала в `besm6_core.sv:926`. Эта попытка их не разрешает.
- Число транзисторов — встроенная оценка CMOS Yosys, а не площадь
  библиотеки и не модель wire-load/частоты.

## Строгий этап всё ещё заблокирован

```powershell
pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Strict
# exit 127
# OpenSTA: MISSING
# Liberty: MISSING
# Mapped netlist: MISSING
# Target SDC: MISSING (only placeholder)
# mappedGateReady: false
```

Обобщённый netlist явно отвергается этапом STA:

```powershell
pwsh -NoProfile -File synth/complete/run_sta.ps1 -AllowUnrecordedPolicy `
  -PreflightOnly -NoLog `
  -Netlist archive/synth/synthesis-attempt/artifacts/besm6_soc_complete_generic_bb_gates.v
# RESULT: BLOCKED; exit 127
# MISSING: OpenSTA (sta.exe)
# MISSING: timing liberty file (-Liberty <cells.lib>)
# MISSING: mapped netlist (contains generic Yosys $_DFF_ cells; run abc -liberty first)
# MISSING: target SDC (-Sdc <target.sdc>); the old placeholder SDC is not accepted
# timingStatus=unknown; no timing/area/fmax numbers produced.
```

## Наименьшие недостающие внешние входы для реального отображённого синтеза + STA

1. **Liberty целевой технологии** (`.lib`/`.liberty`, все требуемые углы) и
   модели макросов памяти, плюс записанное в заполненном манифесте решение о целевой
   технологии. Это наименьший единственный недостающий вход для отображения.
2. **OpenSTA `sta.exe`** для Windows. Его нет в установленном OSS CAD Suite.
3. **Отображённый netlist**, созданный с `abc -liberty` (или другим мэппером) на
   эту библиотеку. На текущем полном плоском netlist Slang `techmap` прерывается
   до ABC на 192-битной математике; это требует исправления иерархии/чёрных ящиков
   на уровне исходников или потока, который отображает эту арифметику иначе.
4. **SDC без заглушек и заполненный манифест цели** (реальный такт, I/O,
   политика сброса, политика памяти, политика чёрных ящиков). Текущий
   `besm6_complete.sdc` — заглушка и отвергается.

Только тогда `synth/complete/run_sta.ps1` сможет связать проект и сообщить slack.
Ничто здесь не является заявлением о тайминге, площади или signoff.

## Файлы

- `run_generic_synth.ps1` — обобщённый поток Yosys + Slang (полный верхний уровень падает, как
  задокументировано; только CPU использует аналогичный список исходников CPU).
- `generic_synth.ys` — командный файл для этого потока.
- `run_bounded_sv2v_synth.ps1` — воспроизводит успешный ограниченный
  прогон sv2v → нативный Yosys, включая заглушки чёрных ящиков и обратное чтение.
- `artifacts/` — сгенерированные обобщённые netlist, вывод sv2v, заглушки чёрных ящиков.
- `logs/` — точные логи и выдержки для каждого успеха/сбоя выше.
