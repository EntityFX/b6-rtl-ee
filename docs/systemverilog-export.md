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
  CTL --> EXT["extracode trap/vector<br/>CPU-side only"]
```

Внешняя часть машины (не CPU):

```mermaid
flowchart LR
  CPU["besm6_core<br/>ext_req/opcode/ea/m14/a"] --> WRAP["besm6_xc_wrapper"]
  WRAP --> MATH["besm6_math<br/>*50..*56"]
  WRAP --> PRINT["besm6_print<br/>*64"]
  WRAP --> MEDIA["besm6_media<br/>*57/*70/*71"]
  WRAP --> SYS["system services<br/>*61/*63/*65/*67/*72/*73/*75/*76"]
  MATH --> MEM["external 32Kx48 RAM"]
  PRINT --> MEM
  MEDIA --> MEM
  PRINT --> CHAR["GOST char stream"]
  MEDIA --> CHAR
  MEDIA --> IMG["drum/disk hex images"]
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
| `besm6_core.sv` | CPU: выборка полуслова, W-защёлка, декодер, адресный узел, АЛУ, ветвление и публикация |
| `besm6_extracode.sv` | CPU-side boundary: M14, возврат, supervisor vector, halt/trap; без сервисов |
| `besm6_math.sv` | внешний `*50..*56`: BESM-6 floating core и трансцендентные функции |
| `besm6_print.sv` | внешний `*64`: GOST/ITM/Dubna, octal/hex/instruction/real formatters |
| `besm6_media.sv` | внешний `*57/*70/*71`: drum 0/1/16/17, disk 288×1024, MapDrumToDisk(17→24), terminal |
| `besm6_xc_wrapper.sv` | внешняя обёртка: выбор math/print/media, системные `*61/*63/*65/*67/*72/*73/*75/*76` |
| `besm6_machine.sv` | top-level: CPU + wrapper + внешняя память/char/media порты |
| `besm6_rtl.f` | полный порядок компиляции RTL; инструмент в репозитории не поставляется |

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
- extracode/privileged — CPU фиксирует `M14 = EA`, возврат K/H и supervisor,
  затем уходит на вектор `0x140 + opcode` (`0x170/0x171` для `*20/*21`) или
  выставляет `ext_req` внешней обёртке. В CPU нет math/print/media логики.

**Внешний сервисный слой:**

- `besm6_math` — `*50..*56` (BESM-6 floating, CORDIC/ряды, table dispatch);
- `besm6_print` — `*64`;
- `besm6_media` — `*57/*70/*71`, загрузка образов drum/disk;
- `besm6_xc_wrapper` — `*61/*63/*65/*67/*72/*73/*75/*76` и маршрутизация.

**CPU ISA, добавленный для ОС/Dhrystone:**

- `stx`, `xts`, `ita`, `its`, `sti` — стековые формы с двумя переходами
  памяти и predecrement M15;
- `a+x`, `a-x`, `x-a`, `amx`, `a*x`, `a/x`, `avx`, `arx`, `apx`, `aux`,
  `acx`, `anx` — FPU по формату БЭСМ-6;
- `e+x`, `e-x`, `e+n`, `e-n`, `asx`, `asn` — экспонента/сдвиг;
- `rte`, `yta` — mode-dependent публикация.

Неподдержанные/неизвестные коды — только `valid=0/unsupported=1`; ложного
успеха нет. Внешняя обёртка возвращает результаты через `ext_a_i/we`,
`ext_r_i/we`, `ext_halt_i`, `ext_trap_i`; CPU публикует их на RETIRE.
`extracode_result_i` — только legacy-совместимость smoke-стенда.

RTL использует канонический индекс opcode из `tools/besm6tape.py`: короткие
`half[17:12]` → 0..63, длинные `64 + half[18:15]` → 64..79. В замороженном v3
composite есть иное соглашение для длинных opcode-битов; поэтому сравнение RTL с
ним не заявлено.

## Границы, которые не реализованы в RTL

- нет guest OS handler; внешние сервисы не являются гостевыми обработчиками;
- media — упрощённая функциональная модель (288 зон, MapDrumToDisk), не
  исторический контроллер; seek/rotation/физическая геометрия не моделируются;
- нет реальной DRAM с RAS/CAS, refresh и arbitration — только `req/ready`;
- нет подтверждённой загрузки ОС; Dhrystone доходит до timeout без trap, но не до STOP;
- нет паспортной раскладки выводов, напряжения, таймингов и BOM;
- нет temp-задержек: `timingStatus=unknown`;
- часть мнемоник явно поднимает `trap`; это различие с v3 gate composite не
  скрывается.

## Проверка и статус

Текстовый контроль и симуляция на Icarus Verilog 12:

```powershell
$PY = "C:\Users\SolopiyA\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
& $PY -X utf8 -m unittest discover -s tests -p "test_*.py" -v
& $PY -X utf8 tools/rtl_sim.py --top besm6_machine --mem sv/tb/fixtures/hello.mem --expect 1
& $PY -X utf8 tools/rtl_sim.py --top besm6_machine --mem sv/tb/fixtures/smoke.mem --expect 2
& $PY -X utf8 tools/rtl_sim.py --top besm6_machine --mem <dhrystone-memory.hex> --expect 3 --plusarg +BOOTK=1032
```

`tools/rtl_sim.py` находит `iverilog`/`vvp` в `PATH`, `IVERILOG_BIN` или
портативном каталоге; при отсутствии симулятора тест `skipped`, а скрипт даёт
явную ошибку. `tests/` содержит только RTL-наборы (CPU, math/print, media,
machine wrapper); остальные старые Python-тесты удалены по указанию пользователя.

Проверено на Icarus Verilog 12:

- `besm6_rtl.f` компилирует CPU, extracode, math, print, media, wrapper и
  machine;
- smoke-образ `xta 0 / atx 1 / stop`: `A=0x123456789abc`, память `M[1]`
  получает то же слово, остановка через `retired=3`;
- `hello.mem` через CPU + внешний wrapper: GOST-поток `2d 42 fe` (`HI` + EOL),
  `K=0o1001`, `H=1`, `retired=2`, `M14=0o1002`, без trap/unsupported.
- `besm6_math` проверен bit-exact против Python/C# oracle на floating и
  трансцендентных векторах; `besm6_print` — на GOST/ITM/Dubna/octal/hex/real;
  `besm6_media` — на drum/disk/terminal транзакциях;
- Icarus 12 предупреждает о part-select/`unique` внутри `always_*`; это не
  синтез и не временная проверка.

## Дифференциальный срез RTL ↔ C#

`tools/rtl_retire_compare.py` сравнивает retired-трассу RTL (`+TRACE=1`) с
типизированной трассой C# (`BESM6_TYPED_TRACE`) и дамп памяти 32K×48.
Текущий короткий срез: **2000 инструкций**, **32768 слов**, `RETIRE_OK`,
`MEMORY_OK`, 0 расхождений. Это проверка префикса загрузки/задачи, не STOP
Dhrystone и не загрузка ОС.

Исправленные по трассе дефекты RTL:

- `C/ApplyC` применяется к адресным полям ветвлений и индексных записей
  (`vlm/vzm/v1m/vjm/vtm/…`), как C# `ModifiedInstructionAddress`;
- `vjm` сохраняет `K + (H ? 1 : 0)`;
- левый экстракод потребляет всё слово (`K+1, H=0`), как C#
  `ExtracodeInstructionExecutor`;
- экстракоды завершаются в логическом режиме, сохраняя флаги R;
- адрес 0 — нулевой операнд: чтение 0, запись игнорируется.

Dhrystone-fixture после реализации `MapDrumToDisk(17→24)` и полного
disk 288×1024 на 500000 тактов даёт:

```text
DHRYSTONE_TIMEOUT cycles=500000 retired=122552 K=3 H=1
trap=0 unsupported=0 xc_unsupported=0
DHRYSTONE_RESULT timeout-no-pass-claim
```

Media-блокер `*70 unit17 physIo/sectIo` снят. На 2 000 000 тактов:
`retired=497552`, `trap=0`, `unsupported=0`; на 500 000 — `retired=122552`.
Машина проходит bootstrap и сотни тысяч инструкций без явного trap, но
уходит в timeout, а не в STOP. Остаётся разобрать ветвление/память/поток
MONSYS на длинном прогоне и получить STOP + сравнение с reference.
Симулятор **не** доказывает загрузку `.dub` или ОС.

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

RTL теперь компилируется и симулируется, но готовность не повышается до
`verified`: нет синтеза, таймингов, дифференциальной эквивалентности с v3,
аппаратной загрузки ОС и прохождения Dhrystone. `verified=false`,
`hardwareOsBootProven=false`, `timingStatus=unknown`.
