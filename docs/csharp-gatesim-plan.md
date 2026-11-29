# Отдельный план: C#-вентильный симулятор с обвязкой из `besm6.net`

Дата: 28.11.2026, обновлено 29.11.2026.

Это отдельный инженерный план перехода от текущего функционального стенда к
быстрому C#-симулятору явных NAND-сетей. Документ не меняет готовность и не
утверждает hardware boot. Экспортёр теперь реализован в
[`tools/export_gatesim_netlist.py`](../tools/export_gatesim_netlist.py).

## 1. Цель и границы

Цель — получить C#-проект, который:

1. загружает те же образы и задания, что и текущий эталон;
2. исполняет **явную NAND-сеть** из `chips/machine_netlist.py`, а не
   Functional S7;
3. использует программную обвязку, скопированную из оригинального симулятора
   `besm6.net`, но только как host/stestbench;
4. сравнивает результат с `tools/CSharpBridge/` по контрольным точкам, дампам
   памяти и финальным носителям.

Актуальное решение от 29.11.2026: **C# — основной контур проверки**. Python
остаётся toolchain для генерации/экспорта NetList, фикстур и векторов; C#
владеет загрузкой `MachineNetlist`, структурной валидацией, исполнением NAND/DFF
и отчётом. Проверка `--machine-verify` не вызывает Python во время прогона.

Запреты, которые сохраняются:

- `besm6.net` не модифицируется без отдельной явной задачи;
- в вентильный контур не вызывается `MachineCore`, `FunctionalProcessorSimulation`,
  `harness/besm6_core.execute_half` или любой другой функциональный исполнитель;
- default-контур `.dub` и Functional S7 не переключаются молча на новый backend;
- новый backend работает только по явному `opt-in`, например
  `--backend gatesim-csharp`;
- hosted-путь остаётся явно помеченным диагностическим режимом.

Итог первой версии — **provisional chip-level functional simulator**, а не
электрически подтверждённая модель. Паспортные задержки, pinout, fanout и power
по-прежнему `unknown`.

## 2. Что копируем из `besm6.net`

Копируем host-обвязку в новый проект `tools/GateSimCSharp/Host/` под namespace
`Besm6.GateSim.Host`. Источник — соседний репозиторий
`C:\Users\SolopiyA\projects\besm6.net`, но сам репозиторий не изменяется.

### 2.1 Копируем как основу

| Исходный файл | Назначение после копирования |
|---|---|
| `src/Besm6.Runtime/Storage/TapeImage.cs` | чтение/запись 48-битных образов лент, дисков и барабанов |
| `src/Besm6.Runtime/Loading/TapeMountService.cs` | монтирование по `volume id`, `RELEASE`, scratch, registry путей |
| `src/Besm6.Runtime/Loading/JobParser.cs` | разбор `.dub` |
| `src/Besm6.Runtime/Loading/DubnaLoader.cs` | сценарий загрузки, вывод, ввод, точки останова; исполняющий слой заменяется адаптером |
| `src/Besm6.Runtime/Loading/RuntimeAssets.cs` | Catalog встроенных лент |
| `src/Besm6.Runtime/Loading/StorageMountInfo.cs` | описание смонтированного носителя |
| `src/Besm6.Runtime/Loading/MachineDeviceConfiguration.cs` | конфигурация устройств |
| `src/Besm6.Runtime/Loading/MachineJobConfiguration.cs` | конфигурация задания |
| `src/Besm6.Runtime/Loading/MonsysBootstrapper.cs` | MONSYS bootstrap как host-сценарий, без подмены гостевого handler |
| `src/Besm6.Runtime/Loading/LoadResult.cs` | результат загрузки |
| `src/Besm6.Runtime/Configuration/Config.cs` | поиск каталога лент |
| `src/Besm6.Cli/RunOptions.cs`, `RunCommand.cs`, `RunOutput.cs` | CLI-формат и отчётность как образец |

### 2.2 Адаптируем обязательно

- `DubnaLoader` тесно связан с `_exec` и функциональным `MachineCore`. После
  копирования оставляем только разбор задания, монтирование, вывод/ввод и
  lifecycle; вместо `_exec` вводим интерфейс `IGateMachine`.
- `MonsysBootstrapper` содержал `MapDrumToDisk` как hosted-сервис. Host-слой
  может монтировать образ по `volume id`, но само перенаправление `*70` должно
  быть реализовано в вентильном backend или явно помечено как диагностический
  hardware-профиль.
- `ExecutionLoop.cs` **не копируем как активный исполнитель**. Допускается
 移植 только合同条款 `ExecutionCheckpoint` в формат контрольных точек.
- `MachineCore.cs`, `Processor/*`, `Execution/*` не копируем в вентильный контур.

### 2.3 Что остаётся в `CSharpBridge`

`tools/CSharpBridge/` остаётся эталонным экспортером:

- исходное load-time состояние;
- memory-dump;
- trace stride/hashes;
- автоматический экспорт финальных носителей;
- `reference.json` как независимый oracle.

GateSimCSharp может ссылаться только на читатели образов и контрольных сумм,
не на исполняющий `Besm6.Runtime`.

## 3. Экспортёр netlist

Реализован `tools/export_gatesim_netlist.py`.

Команда:

```powershell
python -X utf8 tools/export_gatesim_netlist.py --output-dir reports/gatesim-netlist-20261128
```

Экспортёр:

- строит свежие копии всех явных блоков через `machine_netlist.collect()`;
- не использует сохранённые totals;
- присваивает глобальные индексы проводам всех блоков;
- распределяет корпуса КР1554ЛА3 последовательно по всем схемам (функциональный 4×2И-НЕ, замена K155LA3 в учёте корпусов; первичный datasheet не подтверждён, задержки не изобретаются);
- пишет `gatesim-netlist.bin` и `gatesim-netlist.manifest.json`;
- никогда не перезаписывает существующий каталог;
- фиксирует SHA-256 бинарника, хэши исходных Python-файлов и схему формата.

Формат:

```text
header     <8sIIIIIIIII   magic/version/counts
gates      <IIIIIII       a, b, y, block, circuit, package, section
ports      <IIIIII        kind, wire, block, circuit, name_offset, name_len
strings    UTF-8          имена портов и констант
```

Типы портов: `0=input`, `1=output`, `2=constant_zero`, `3=constant_one`.

Манифест содержит `wire_labels`, описание блоков, итоги и явные метки:

```json
{
  "timing": "zero-delay-topological",
  "physical_pinout_verified": false,
  "verified": false,
  "timing_status": "unknown"
}
```

Это важно: экспортированная сеть остаётся функциональным NAND-графом, а не
паспортной схемой корпуса.

## 4. Структура будущего C#-проекта

```text
tools/GateSimCSharp/
  GateSimCSharp.csproj
  Program.cs                 // --backend gatesim-csharp, CLI
  NetlistFormat.cs           // заголовок и константы формата
  NetlistReader.cs           // чтение бинарника и манифеста
  Evaluator.cs               // плоские массивы, уровневый вычислитель
  Clock.cs                   // такт и фиксация регистров
  Testbench.cs               // обвязка из besm6.net
  IGateMachine.cs            // контракт между Testbench и Evaluator
  CheckpointWriter.cs        // общий формат с CSharpBridge
  Host/                      // скопированная host-обвязка
  MachineNetlistVerifier.cs  // C# structural + repeatable NetList check
  Host/GateSoftwareMemory.cs // 32K x 48 device behind the gate window
  Host/GateDeviceBridge.cs   // software *70/*57 device service + return
```

Первая реализация уже создана: загрузчик формата, валидатор хэша/счётчиков,
плоский вычислитель NAND, тактовая граница `GateClock`, CLI и host-часть
(TapeImage/JobParser/Memory48/FixtureLoader). Прогресс длинного прогона
выводится в `stderr`, поэтому JSON-отчёт на `stdout` остаётся чистым:

```powershell
dotnet run --project tools/GateSimCSharp -c Release -- `
  --netlist-dir reports/gatesim-netlist-20261128 `
  --ticks 1000000 --progress 100000 --self-test `
  --fixture <каталог-фикстуры-CSharpBridge>
```

`--progress 0` отключает прогресс. Значение по умолчанию — 100 000 тактов.

Вычислитель использует только плоские массивы `uint[]`/`byte[]`, без объекта на
каждый вентиль. Тактовая модель на первом этапе:

1. оценка комбинационной логики в топологическом порядке;
2. фиксация регистров по фронту;
3. запись контрольной точки.

Event-driven режим и паспортные задержки — второй этап, после functional match.

## 5. Верификация

Порядок обязательных проверок:

1. Экспорт детерминирован: два прогона дают одинаковые `binary_sha256`.
2. Итоги экспорта совпадают с `machine_netlist.summary()` по NAND и packages.
3. C#-загрузчик читает ровно `gate_count`/`port_count` записей и сверяет hash.
4. Короткий прогон 100 000 тактов: состояния регистров сравниваются с тем же
   графом в Python-вычислителе.
5. Короткое окно эталонного C#-trace вокруг шага `4 730 702`.
6. Полное сравнение CPU/output/memory/final media только после шагов 1–5.

Статусы разделяются: `executed` не означает `verified`. Запись `verified`
появляется только после полного совпадения чекпоинтов CPU, памяти, вывода и
носителей.

### 5.0 C#-owned NetList verification, 29.11.2026

`MachineNetlistVerifier` перечитывает все массивы уже загруженного C#
`MachineNetlist`, проверяет топологию, единственного драйвера каждого провода,
порты, внешние входы, DFF load/hold/clear и повторяемость состояния. Опция:

```powershell
dotnet run --project tools/GateSimCSharp -c Release -- `
  --machine-dir <каталог-экспортированного-composite> `
  --machine-verify --machine-verify-steps 64
```

Отчёт содержит `netlistVerification.ok`, `binarySha256`,
`repeatableStateSha256` и `reportSha256`. Это `executed`/структурная проверка,
не `verified` гостевой ОС и не hardware boot. Python в этом вызове не
исполняется.

Добавлен C# `GatePhaseContract` и флаг `--machine-phase-check`: он снимает
RPK/PVR/SPOP/IZOP/RETIRE, `fd_w/fd_op/fd_ea/fd_reg`, `fetch_data`, `mem_dout`
и `mem_phys`, проверяет фазовые переходы и соответствие `fd_op` текущему
`fd_w`. Это делает ошибки конвейера машинно-читаемыми до любых заявлений о
Dhrystone. `tests/test_gate_phase_contract.py` проверяет сам пробник и наличие
разделённой шины `root.fetch_data`.

Выполнено 28.11.2026: шаги 1–3 пройдены. Детерминированный векторный хэш
C#-вычислителя совпал с Python-контролем:

```text
python tools/gatesim_selfcheck.py --netlist-dir reports/gatesim-netlist-20261128
output_sha256 = 015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808

dotnet run --project tools/GateSimCSharp -c Release -- ... --self-test
outputSha256 = 015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808
```

Прогресс-прогон на 150 000 тактов показал около **4 950 тактов/с** и
**237 млн gate-evaluations/с**. Это скорость чисто комбинационного
levelized-контура без guest-исполнителя, таймингов и контрольных точек.

### 5.1 Native ISA differential, 29.11.2026

Добавлен отдельный opt-in контур `--native-profile native --native-boot`. Он
исполняет гостя через C#-порт `chips/machine_core.py` (`NativeIsa`,
`NativeMachine`), а не через NAND-граф. Это диагностический ISA-контур, а не
вентильный boot.

В ходе дифференциального прогона исправлены:

- `UBit41` в `NativeIsa.cs`: `1UL << 41` → `1UL << 40`, как `BIT41` в
  `chips/floating.py`. Без этого `u1a` на шаге `134050` не брал переход;
- распределение `*63`/`*65` в `NativeIo.cs`: в `SystemExtracode` теперь
  передаётся имя с префиксом `*`;
- `rte`: сдвиг 41 разряда выполняется после приведения операнда к `ulong`;
- адрес с учётом C/ApplyC в `j+m`, `mtj`, `vtm`, `vzm/v1m/vlm/*36`, `vjm`,
  `ntr`;
- STOP `*74`: для совпадения с C#-счётчиком `instructions` требуется
  `13376911` half-step вызовов `NativeMachine.Step()`; на последнем шаге
  выполняется `*74`, после чего `K=280`, `H=0`, `M14=0`;
- `disk24`: хэш неизменного диска сохраняется из fixture и не теряется после
  `RELEASE`.

Результаты: окна `210`, `10000`, `80000`, `200000`, `440000`, `2200000`
half-steps — `verified=true`. Полный прогон `13376911` half-steps дал
`1337/1337` контрольных точек и `verified=true` по финальным CPU, памяти,
выводу и носителям. Контрактный self-test остался
`9b0e4e63980ff09f82962d522d894092330c579809b4a46c1dafe2bba5c3e8f1`.
`guestExecution="executed"`, `hardwareOsBootProven=false`,
`timingStatus="unknown"`.

### 5.2 Gate-level composite и диагностические команды, 29.11.2026

Добавлены изолированные срезы `microsequence`, `alu52`, `dram_control`,
`guest_io`, затем `arch_address` и композит `chips/gate_composite.py`. В
`GateMachine.StepInputs()` реализованы драйверы всех новых `kind`, включая
`arch_address`.

При интеграции найден и исправлен дефект порядка link-фаз: child-линки
перекрывали межблочные источники `us_io.fault/completion_held`, поэтому
микропоследователь читал синтетический драйвер вместо реального статуса.
Теперь `SliceSpec.links = root_links + child_links`. Текущий эталонный композит:

```text
CPU-only composite: 43 circuits, 2103 DFF, 219099 NAND, 8336 links
54788 packages, front_blocks=18, early_blocks=13
binarySha256 = acfbff8240252f2d4d8bb0f7c391977299e9e394d4fbd5092b0093403a150b29
stateSha256  = 5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e
```

Устройства и guest-I/O в этот NetList не входят; `gate_guest_io` остаётся
отдельным data-only диагностическим срезом. ALU-сети вынесены в
`alu_arith`/`alu_exp`/`alu_muldiv`, а `extracode_control` формирует M14 и
вектор 0x140+opcode / 0x170/0x171. Формат v3 добавляет фазу `early` и
`early_blocks`, чтобы эти блоки не лежали внутри `execution_source`.

Отдельный срез `arch_address` владеет 358 DFF: A/Y/R/C/ApplyC/M1..M15 и EA;
M0 — проводной ноль, C/M16 — одна клетка. EA вычисляется из защёлки
`fd_ea/fd_reg` и сверяется с `AddressUnit.effective`; Python↔C# trace
`762af90fb02c014bee012e5b74bbca8e916346483749df5802ff420cc3adc95a`.

### 5.3 Опкодный контроль и семь command-boundary, 29.11.2026

Добавлен явный NAND-декодер `chips/gate_opcode_control.py`. Он строит минтермы
всех 80 опкодов на этапе сборки, но во время прогона остаётся вентильной сетью:
`aax/aex/aox` выбирают AND/XOR/OR, `atx/stx` только разрешают запись в память,
остальные опкоды дают `unsupported` и запрещают writeback. Из-за фиксированного порядка
фаз v2 декодер дублирован front-схемой `opdecode`, читающей те же DFF `fd_w`:
её результат идёт mid-линком в back-схему `decoder`, а raw `rpk` фиксирует
`dop/dvalid/dwrite_*` в DFF. `store-control` разрешает `IZOP` сигналом
`dwrite_memory` и повторно подаёт `mem_word_select.write` в mid-фазе.

`tests/test_gate_one_command.py` покрывает 4 команды и 7 диагностических
случаев (`atx/aax/aex/aox`, `atx5/aax5/aox7`). `tests/test_gate_extended_commands.py`
добавляет `utm/ati/ita/uj/uza/u1a/vlm/stop/asn/ntr`; `asn` проверяется как
explicit gate trap. CLI получает `--machine-command <name> --machine-address <n>`.
Тест засевает gate-owned `fd_w/hw/fd_op`, `fd_ea/arch_ea`,
`arch_a/arch_y/arch_r`, все восемь `mem_word0b..7b` и `mem_phys0..2`, подменяет
синтетические порты testbench и сверяет результат с
`harness/besm6_core.execute_half`, который вызывается **только в тесте**, не из
gate-контура. Python и C# дают одинаковый state trace; финальные 5-step hashes
хранятся в тесте, а не дублируются в отчёте.

Комбинационный EA исправлен: `execution_mem_addr`, `execution_branch` и
`execution_m_write` считают `addr + M[reg] + (ApplyC ? C : 0)` из DFF Q, а не
читают защёлку `arch_ea`. Это даёт `utm M1=0x1113` при `addr=2, M1=0x1111`.
`ita/its/sti` читают `M[eff & 0xF]` и выставляют R_LOG; `uza/u1a` копируют
A→Y и удерживают A, а не меняют A/Y местами.

Пятый полушаг добавлен, потому что строб `retire` фиксируется в DFF на
следующем фронте. B-операнд выбирается встроенным в `alu_operand` NAND 8:1
mux из всех восьми `mem_word0b..7b` по защёлке `mem_phys0..2`; адрес в показе
засевается тестом, а прямое дерево `fd_ea → mem_phys` без засева остаётся
blocker'ом. Отдельный NAND-тест проверяет все восемь слов и X. Отчёты сохраняют
`guestExecution="none"`, `verified=false`, `hardwareOsBootProven=false`,
`timingStatus="unknown"`. Это диагностическая граница, а не полная ISA-программа.
C# `--machine-verify` проверяет структуру NetList и repeatable state.
Готовность: **38.4% → 38.4%**, дата **29.11.2026**.

### 5.4 Gate CPU + software memory: путь к загрузке ОС и Dhrystone

Граница принята явно: gate-контур — процессор, а память/устройства/обвязка —
программные. Для этого добавлен `Host/GateSoftwareMemory.cs`: он владеет
32K×48 словами из CSharpBridge fixture, а gate NetList владеет 8-словным окном.
Перед каждым half-step окно `mem_word0..7` и `mem_phys0..2` заполняется из
текущего `gate_mem_addr`; запись по `us_izop` переносится обратно в 32K-массив.
Это тестbench памяти, а не второй исполнитель: арифметика и регистры остаются в
NAND/DFF.

Текущий загрузочный путь:

```powershell
dotnet run --project tools/GateSimCSharp -c Release -- `
  --machine-dir <composite-netlist> `
  --machine-fixture <CSharpBridge-fixture> `
  --machine-steps <n>
```

Ограничения, которые нужно снять до Dhrystone:

1. `utc`, `xta`, `asn` уже исполняются gate-датapath; `stx` остаётся частичным
   (write/read-разделение через software memory), `*70/*57` идут в
   `GateDeviceBridge`.
2. Нужен C# checkpoint comparer, который сравнивает gate CPU + software memory
   с `CSharpBridge` на одних и тех же retire-границах, включая память и output.
3. Загрузка ОС считается достигнутой только после воспроизводимого MONSYS
   bootstrap, выполнения задания, проверенного вывода и состояния носителей;
   короткий fixture fetch и command-boundary этого не доказывают.

Текущий результат 29.11.2026: gate CPU + software memory загружает
`reports/csharp-dhrystone-gate-20261129`. Интерфейс памяти разделён:
`root.fetch_data` питает `halfword`, а operand-окно грузится на SPOP из EA.
Диагностический `--machine-software-fetch` удалён. На 29.11.2026
`--machine-phase-check` ещё показывал расхождение `fd_w/fd_op` и
`mem_dout/mem_phys`. На 30.11.2026 P1 устранён в gate-контуре: `root.phase_fetch`
выбирает комбинационный RPK-вердикт вместо задержанного `us_rpk` Q для
acceptance-фикстуры; decode/EA/capture остаются gate-owned. Живой прогон
`--machine-phase-check`: `phaseContract.ok=true`, `samples=12`, `errors=[]`,
`retired=3`, exit `0`. Явный диагностический режим `--machine-seed-first`
по-прежнему даёт `ok=false` и exit `0`; он не считается acceptance. Это
gate-level phase evidence, а не `verified` boot. CPU trace
(`--machine-cpu-trace`) и 32K `softwareMemory` сохранены в
`reports/gate-dhrystone-*.json` для следующего шага.

## 6. Оценка и готовность

| Этап | Состояние |
|---|---|
| Экспортёр | готов, 2 теста OK |
| Копирование/адаптация host-обвязки | выполнена базовая часть: `TapeImage`, `JobParser`, `Memory48`, `FixtureLoader` |
| C#-загрузчик и levelized evaluators | реализованы, сборка `Release` проходит |
| CLI с прогрессом и self-test | реализован |
| Native ISA adapter + контрольные точки | реализован, opt-in; `1337/1337` чекпоинтов verified |
| Короткие differential-окна | `210/10000/80000/200000/440000/2200000` verified |
| Полный C# native differential | `13376911` half-steps, чекпоинты и финал verified |
| Вентильный guest boot | не реализован; CPU-only composite 43/2103 DFF/219099 NAND/8336 links/54788 КР1554ЛА3, `front_blocks=18`, `early_blocks=13`, binary `acfbff82…150b29`; 80/80 опкодов распознаны: 47 ordinary, 26 extracode_request, 6 supervisor boundary, 1 gate halt, 0 generic traps для валидных 80. C# software memory/device bridge — diagnostic device layer. Непрерывный fetch/decode не verified, boot/Dhrystone не доказаны |

По измеренным ~4 950 тактов/с 5 млн тактов занимают около **17 минут**;
13.4 млн — около **45 минут**. Это экстраполяция levelized-контура, не
verified-результат машины. Замечание: при активном
`EntityFX.Besm6.GateSim.exe` повторная сборка на Windows блокируется занятым
`apphost.exe`; сначала завершить процесс, затем `dotnet build`.

Готовность по [`effort-forecast.md`](effort-forecast.md) не меняется:
**38.4% → 38.4%**, дата **29.11.2026**. Верифицированный полный прогон относится
к native ISA-порту (`guestExecution="executed"`), а не к вентильному boot;
новые gate-level command-boundary остаются `executed`. `hardwareOsBootProven=false`,
`timingStatus="unknown"`, поэтому веса S7/S8 не повышаются.

## 7. Эксперимент: трансляция netlist в C# (28–29.11.2026)

Добавлен генератор `tools/generate_gatesim_csharp.py`: он читает бинарный
`gatesim-netlist.bin`, выпускает один C#-файл с явными NAND-выражениями и
небольшой CLI-проект. Каждые 1000 вентилей разбиваются на отдельный метод:
прямая генерация всех 47 953 вентилей в одном методе приводит к
`Stack overflow` при JIT-компиляции. Сгенерированная программа до замеров
сверяет свой векторный хэш с хэшом `gatesim_selfcheck.py`.

Проверено на малой схеме `build_adder(3)`: 27 NAND, 7 входов, 4 выхода.
Хэш Python и сгенерированного C#-кода совпал:
`5fbf839b49e39853e394d2d2eaf74f1fba8c17845c32a64f3f6b9fa1c21cad8b`.
Тест `tests/test_generate_gatesim_csharp.py`: 3 OK. Это проверка
эквивалентности трансляции маленького графа, **не** измерение полного
процессора и не повышение готовности.

Полный граф на 47 953 вентилей был сгенерирован в `tools/GeneratedGateSim` и
проверен на 5000 тактов 29.11.2026; хэш совпал с эталоном
`015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808`.
Сгенерированный каталог удалён при агрессивной чистке 29.11.2026; генератор
`tools/generate_gatesim_csharp.py` и результаты измерений сохранены.
Сгенерированный вариант в конфигурации репозитория (`ternary`, chunk 1000)
в двух прогонах показал `354.8–436.9 тактов/с` и
`17.0–21.0 млн gate-evaluations/с`; плоский
`GateEvaluator` на том же графе — `6210.1 тактов/с` и
`297.8 млн gate-evaluations/с`. Варианты `ternary`/`locals`/`product` с chunk 100
дают 457.2/455.1/587.2 тактов/с, то есть даже лучший из них примерно в 10 раз
медленнее плоского вычислителя. Прогон 150 000 тактов был остановлен как
слишком долгий; никакого ускорения трансляция не дала.

Эксперимент остаётся опциональным: `GateSimCSharp` по-прежнему исполняет
netlist через явный плоский вычислитель. Guest-код сгенерированный проект не
исполняет; `timing_status=unknown`.

Готовность по [`effort-forecast.md`](effort-forecast.md) после трансляции не
меняется: **38.4% → 38.4%**, дата **29.11.2026**. Новых verified-результатов
машины нет: проверен только 5000-тактный прогон комбинационного графа.

## 8. Последовательный gate-level срез CPU internals (29.11.2026)

Добавлен отдельный v3-формат и детерминированный прогон последовательной
схемы без guest-кода и без I/O:

- `chips/cpu_internal_netlist.py` — `build_slice(width=4)`: adder → register →
  DFF. Всё хранение находится в DFF; NAND-граф остаётся ацикличным.
- `tools/export_gate_machine.py` — экспорт `besm6-gate-machine-netlist-v3`
  (magic `BESMGATE`, version `3`); в бинарнике явные gate/port/link/dff записи,
  в manifest — контроль SHA и счётчики. v1-экспорт и его self-test не изменены.
- `tools/GateSimCSharp/MachineNetlistFormat.cs`, `MachineNetlistReader.cs`,
  `GateMachine.cs` — валидация формата и отдельный gate-level runner. Он не
  вызывает `NativeMachine`/`NativeIsa` и не интерпретирует команды.
- `Program.cs`: `--machine-dir`, `--machine-steps`, `--machine-trace`; отчёт
  `besm6-gate-machine-run-v1` явно содержит `guestExecution=none`,
  `hardwareOsBootProven=false`, `verified=false`, `timingStatus=unknown`.

Явные link-фазы: `pre` (captured state → входы adder), `mid` (после вентилей
adder, до вентилей регистра), `post` (результат регистра → DFF D). Без фазы
`mid` C# сэмплировал бы устаревшую сумму предыдущего такта; это расхождение
было найдено и устранено до приёмки. DFF копирует уже решённый регистром
`next`; clear/load не применяются повторно.

Экспорт width=4: 2 схемы, 89 проводов, 58 NAND, 32 порта, 16 link (8 pre,
4 mid, 4 post), 4 DFF, 15 корпусов, глубина 12. Тест
`tests/test_gate_machine.py`: **4 OK** — структура, детерминизм экспорта,
совпадение всех восьми хэшей состояний Python/C# и отказ на подменённом
SHA manifest. trace: `9af15b33…`, `a5c3dd48…`, `9af15b33…`, `a5c3dd48…`,
`9af15b33…`, `a5c3dd48…`, `9af15b33…`, `9af15b33…`.

Это проверенный **sequential slice**, не полный процессор: нет decode, памяти,
прерываний, конвейерных интерфейсов, guest-загрузки, задержек, pinout и
электрической квалификации. Готовность: **38.4% → 38.4%**, дата **29.11.2026**.

### 8.1. K/H next-state slice (29.11.2026)

Добавлен второй срез того же v2-формата: `chips/cpu_internal_netlist.py::build_kh_slice()`.
Он берёт готовую NAND-сеть `chips/frontend.py::build_kh_circuit()` (15-разрядный
K плюс 1-разрядный H), пропускает `k_next/h_next` через тот же
`build_register_circuit(16)` и фиксирует результат в 16 DFF. Хранение K/H
принадлежит только DFF-записям среза; целочисленные методы `FetchUnit` и
`kh_next_reference()` используются как независимые oracle, а не как исполнитель
в gate-level контуре.

Экспортёр получил `--kind kh` (по умолчанию `--kind adder`, `--width` относится
только к adder). В manifest добавлен `slice.kind`; бинарный формат и version `2`
не изменены. C#-читатель принимает старые v2-manifest без `slice.kind` как
`adder`, поэтому прежние экспорты остаются читаемыми. `GateMachine.StepInputs()`
теперь получает весь `MachineNetlist` и выбирает детерминированный драйвер по
`kind`: для KH `kh.branch=1` каждый `step % 5 == 3`, биты `kh.branch_addr` меняются
по `(step + 3*index) & 1` и все единицы при `step % 13 == 0`; `reg.load`/`reg.clear`
общие для обоих срезов. Отчёт `--machine-dir` включает `machine.kind`.

Экспорт KH: 2 схемы, 414 проводов, 312 NAND, 102 порта, 64 link (32 pre,
16 mid, 16 post), 16 DFF, 79 корпусов, глубина 38. Binary SHA-256
`a0949d0b2ef568106ed4c895426be3207b14b8b4501b8fa2a8348a47c1ae63ed`.
Посемейное сравнение Python reference и C# runner на 20 half-steps совпало;
последний `stateSha256 = b18ff078089b719715e6ad40459ad6d6cf3642910e499ec65f826b33a90db999`.

`tests/test_gate_machine.py`: **9 OK** — добавлены структура KH, oracle
`FetchUnit`, проверка контракта register clear/hold/load, 20-шаговый Python↔C#
trace и красный/зелёный тест совместимости старого v2-manifest без `kind`.
Gate runner по-прежнему отделён от `NativeMachine`/`NativeIsa`; guest-кода,
decode, памяти, I/O, задержек и pinout нет. Готовность: **38.4% → 38.4%**,
дата **29.11.2026**.

### 8.2. Fetch + decode slice (29.11.2026)

Следующий срез двигает gate-level машину к реальной выборке команды:
`chips/cpu_internal_netlist.py::build_fetch_decode_slice()` объединяет уже
проверенные NAND-сети `kh` и `decode` с явным latch-входом полуслова и общим
контролем записи. DFF-состояние среза — единственный владелец 67 бит:
K(15), H(1), W(24), opcode(7), EA(15), reg(4), long(1). Decode читает
**предыдущее** W через pre-link, а новое полуслово фиксируется в W на том же
фронте; поэтому нельзя принять декодирование за чтение памяти —
памяти в срезе нет, полуслово подаётся внешним детерминированным драйвером.

Добавлен `--kind fetch_decode`; `GateMachine.StepInputs()` формирует
`fetch_input.w0..w23` по битам `(step*3 + index*5) & 3`, те же KH-входы и
`control.load`/`control.clear` вместо `reg.load`/`reg.clear`. C#-читатель
проверяет ширину 67 для этого kind; старые v2-manifest без `kind` по-прежнему
читаются как `adder`.

Экспорт: 4 схемы (`kh`, `decode`, `fetch_input`, `control`), 487 проводов,
263 NAND, 157 портов, 107 link (40 pre, 0 mid, 67 post), 67 DFF, 67 корпусов,
глубина 38. Binary SHA-256
`3b0c1922074453041c0fd0c158be2fccacb9fcdde1dd198b98bc2237e2b55e0b`.
20 half-steps Python↔C# совпали; финальный
`stateSha256 = 1d5e2dfc24ed551d56e08f9a91e0323e725dd4b9d6aed903deacc70701ed096e`.

`tests/test_gate_machine.py`: **12 OK**. Новые проверки сверяют структуру,
каждое поле с `DecodeBlock.decode()` и `kh_next_reference()`, контракт
clear/hold/load и полный 20-шаговый trace Python/C#. Это всё ещё не
исполнение команд: netlist не читает память, не выполняет микрооперации, не
имеет I/O, guest boot, задержек и pinout. Готовность: **38.4% → 38.4%**,
дата **29.11.2026**.

### 8.3. Логический memory slice (29.11.2026)

Следующий срез добавляет адресный путь и путь данных памяти:
`chips/cpu_internal_netlist.py::build_memory_slice()` объединяет уже
существующую NAND-сеть `chips/memory_block.py::build_mapping_circuit()` с
явным NAND-дешифратором записи и 8:1 mux-деревом чтения. DFF-состояние среза —
единственный владелец 673 бит: RP(32×5), RZ(32), адрес(15), физический
адрес(15), признак защиты(1), массив 8×50 и выходной регистр слова(50).
Начальная отличная от тождественной карта страниц `(p*7+3) % 32` выбрана специально, чтобы mux
реально переключался, а не был сквозной проводкой.

`--kind memory` добавляется в экспортёр и C#-читатель (ожидаемая ширина 673).
`GateMachine.StepInputs()` выдаёт адрес `((step//8)%32)*1024 + (step*37)&0x3ff`,
слово `(step*0x2545F4914F6CDD1D)&((1<<50)-1)`, маску RZ по
`(step//4+page)%7==0`, запись при `step%3!=0` и явные `load_addr/load_rz/clear`.
Семантика link phases та же: pre подаёт адрес/RP/RZ/старые слова в схемы,
mid передаёт физический адрес дешифратору записи и mux чтения, post фиксирует
D-входы DFF.

Экспорт: 4 схемы (`mapping`, `word_select`, `read_out`, `io`), 4092 провода,
2023 NAND, 797 портов, 1287 link (608 pre, 6 mid, 673 post), 673 DFF, 506
корпусов, глубина 11. Binary SHA-256
`f66f5b494fbcda2f9b5e3cb06bdcc16683376ce4145c8790b79411ffa86b69a7`.
20 half-steps Python↔C# совпали; финальный
`stateSha256 = 8ca7444038dfac7137e4cc846d244345e2b6a8e598dfd30f69a8a7a3b5b76cca`.

`tests/test_gate_machine.py`: **16 OK**. Oracle сверяет каждую DFF-битовую
величину с `PageMap.translate()/is_protected()` и NAND-наблюдением
`evaluate_translate()/evaluate_protected()`, а массив слов — с
`FoldedRU5Memory(lanes=50)`; отдельно проверен приоритет clear над load/hold.
Исправлена инициализация Python-эталона из `record["initial"]`: прежние срезы
имели только нули, поэтому их хэши не изменились.

Это **логический** срез, а не DRAM-контроллер: 8 слов вместо 32К×50, нет
RAS/CAS, refresh, арбитража, задержек, pinout и электрической BOM. Нет
исполнения команд, I/O и guest boot; `hardwareOsBootProven=false`,
`verified=false`, `timingStatus="unknown"`. Готовность: **38.4% → 38.4%**,
дата **29.11.2026**.

### 8.4. Address bridge slice (29.11.2026)

Параллельно создан отдельный срез
`chips/gate_address_bridge.py::build_address_bridge_slice()`: он берёт уже
проверенную NAND-сеть 32:1 приписки/защиты из `memory_block.build_mapping_circuit()`
и подаёт на неё EA/RP/RZ через явные порты. DFF-состояние — единственный
владелец 223 бит: RP(32×5) с начальной картой `(p*7+3)%32`, RZ(32), EA(15),
физический адрес(15), признак защиты(1). `PageMap.translate()`,
`PageMap.is_protected()` и NAND-наблюдение `evaluate_translate()` /
`evaluate_protected()` служат oracle, а не вторым исполнителем.

Экспортёр получил `--kind address_bridge`; C#-читатель принимает новый kind и
проверяет ширину 223. При интеграции найдена и устранена несовместимость: DFF
`load/clear` и все внешние имена должны быть реальными портами схемы `io.*`,
а не виртуальными `bridge.*`, иначе `resolve()` экспортёра и `SetInput()` в C#
не находят провод. После приведения к `io.*` 50 link-ов «внешний вход →
pass-through» стали ненужными: pre = 207 вместо 257, состояние и trace hash не
изменились.

Экспорт: 2 схемы (`mapping`, `io`), 1270 проводов, 563 NAND, 257 портов,
430 link (207 pre / 0 mid / 223 post), 223 DFF, 141 корпус, глубина 11.
Binary SHA-256
`844110fb9a2af93d9e7b22e63fe48c8add37b6ecbfff4722590d693d34843b87`.
20 half-steps Python↔C# совпали; финальный `stateSha256 =
bd6f1785fc0de5879dd62824966cdddf2b58712ebc3b26558351dec797620f7c`.
`tests/test_gate_address_bridge.py` — **4 OK**: структура, 24 шага oracle,
приоритет clear, воспроизводимый trace.

### 8.5. Register file, stress и кросс-языковая интеграция (29.11.2026)

Второй параллельный срез — `chips/gate_register_file.py::build_register_file_slice()`:
8 экземпляров канонического `BRZ` по 50 бит плюс 50-битный регистр чтения,
ровно 450 DFF. NAND-дешифратор записи `we0..we7` и 8:1 mux-дерево чтения
построены явно; `RegisterBank(IntCell)` из `chips/register_map.py` используется
только как oracle. Адрес дешифратора дополнительно выведен отдельным внешним
портом `write_decode.a0..2`, потому что блок 0 оценивается до mid-link'ов;
та же самая величина подаётся на `io.addr`, а mid-link повторно её утверждает.
Это сохраняет один драйвер на провод в экспортёре.

Экспорт: 3 схемы (`write_decode`, `read_out`, `io`), 2481 провод, 1113 NAND,
462 порта, 857 link (401 pre / 6 mid / 450 post), 450 DFF, 279 корпусов,
глубина 9. Binary SHA-256
`fde60ef0276e0ae365b233bbd4370c9fdb843d20a9d683262a3720791b7f77d5`.
20 half-steps Python↔C# совпали; финальный `stateSha256 =
d2b6d32df6970e5293345423d93023cdcc090117da3c86d96431752b44ccb6a3`.
`tests/test_gate_register_file.py` — **6 OK** (структура, таблица истинности
дешифратора, посемейное сравнение с BRZ, mux чтения, приоритет clear, trace).

Независимый стресс `tests/test_gate_memory_stress.py` — **4 OK**: 323 такта и
323 собственных вектора без `step_inputs()`, все 32 страницы при offset 0 и
1023, границы страниц/банков, 8 слов × по 8 тактов, вращение RZ, clear,
конфликт `clear+write`, `Logic.X` на clear. Сверено 217 379 полных состояний
по 673 DFF в основном сценарии (235 550 по файлу) и 646 NAND-наблюдений
(702 по файлу). Отчёт — [`gate-memory-audit.md`](gate-memory-audit.md),
STATUS `executed`, не `verified`: `prot` наблюдается, но не запрещает запись,
после `clear` RP не восстанавливается.

`tests/test_gate_machine_integration.py` — **2 OK**: экспорт новых kind и
полный 20-шаговый trace C# совпадает с Python reference; манифест, бинарный
SHA, счётчики, `guestExecution="none"`, `hardwareOsBootProven=false`,
`verified=false`, `timingStatus="unknown"` проверены явно. Итог целевого
прогона: `tests.test_gate_machine` **16 OK** + четыре новых файла **16 OK** =
**32 OK**; `dotnet build tools/GateSimCSharp -c Release` — `0/0`; gate
self-test `015a7be0…` и contracts self-test `9b0e4e63…` без изменений.
Композитного раннера, исполнения команд, полной памяти, I/O и guest boot по-прежнему
нет. Готовность: **38.4% → 38.4%**, дата **29.11.2026**.
