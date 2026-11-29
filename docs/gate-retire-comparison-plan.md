# План сравнения gate CPU и C#-эталона на retire-границах (P2)

Дата: 29.11.2026. Готовность: **38.4% → 38.4%**, `hardwareOsBootProven=false`,
`timingStatus="unknown"`. Документ и прототип comparer не добавляют
gate-level или OS-boot доказательств.

## Что уже подготовлено

- `tools/GateSimCSharp/GateRetireComparer.cs` — независимый C#-API. Принимает
  `RetireTrace` (gate и oracle), возвращает `RetireComparison`: Status,
  по-граничные DimensionResult и структурированные `RetireMismatch`.
  Сравниваются A/Y/R/C/ApplyC/M/K/H, 50-битное слово с битами 48/49 и обе
  половины, логический/физический адрес и bank/page/offset, перенос
  `carryIn/carryOut` с slice/clock, self-modification/IRQ/preemption, а также
  упорядоченная последовательность RPK/PVR/SPOP/IZOP/RETIRE, trap/halt,
  branch capture, memory write.
- `tools/gate_retire_compare.py` — wrapper/CLI: нормализует JSON-трассы,
  собирает opt-in C# CLI из того же исходника, печатает отчёт и пишет verdict
  (`besm6-gate-retire-verdict-v1`). Хэши `stateSha256`/`stateTrace` и
  command-boundary seed не являются границами и в сравнение не попадают.
- `tests/test_gate_retire_comparer.py` — 9 synthetic-тестов: pass, 12 точечных
  mismatches, IRQ/preemption/trap/halt, hash-only, отсутствие evidence,
  непарные границы, нормализация существующих экспортов без ложного
  `verified`, CLI-вывод.

## Как подключить после P1

1. Дождаться `GatePhaseContract.ok=true` без seed-подстановок. P1 всё ещё может
   быть в работе; до этого comparer остаётся библиотекой/прототипом.
2. В C#-експортере gate (владелец Program.cs/GateFixtureBridge) на каждой
   retire-границе записать нативный `besm6-retire-trace-v1`:
   `id` и `retireIndex` согласованы с oracle; `registers` из `ReadCpu`, включая
   C/ApplyC/M; `word.value50` из 50 DFF `mem_dout`, включая биты 48/49;
   `memory` из `gate_mem_addr`, `mem_phys`, RP/страничной карты и bank/page;
   `carry` из DFF переноса/среза; `hazards` из DFF самомодификации,
   interruption и preemption; `events` в порядке появления стробов.
3. В C#-эталоне (CSharpBridge) экспортировать те же семантические поля на
   согласованных retire-границах. Сейчас функциональный trace даёт только
   A/Y/R/C/ApplyC/M/K/H и 48-битное слово: этого недостаточно для `verified`.
4. Вызвать `python -X utf8 tools/gate_retire_compare.py gate.json oracle.json
   --verdict-out verdict.json`, добавить вызов в инструмент прогона только
   после шагов 2–3. Парение — по `id`, запасной ключ — `retireIndex`; по
   номеру такта/инструкции не парсить.
5. Зафиксировать в отчёте пройденные границы, structured mismatches и
   unknown dimensions. Ни один `executed` не превращается в `verified`.

## Что требуется для метки `verified`

- Обе трассы содержат реальные границы, а не только хэши/seed; множества
  `id` совпадают, непарных границ нет.
- Для каждой границы все обязательные размерности имеют evidence с обеих
  сторон и совпадают: регистры, обе половины и биты 48/49 50-битного слова,
  физический адрес/bank/page, carry через срез/такт, порядок аппаратных
  событий. Self-modification/IRQ сравниваются, если данные есть; при наличии
  данных только с одной стороны граница остаётся `unknown`.
- Overall `verified` ставится только если все сравненные границы `verified`.
  Любой mismatch — `mismatch`; частичная evidence — `executed`; пустое
  сравнение или hash-only — `unknown`.
- Метка означает лишь совпадение на retire-границах выбранного сегмента. Она
  не означает загрузку ОС, проверку вывода, электрическое timing closure или
  рост готовности. `hardwareOsBootProven` и `timingStatus` не меняются.

## Оставшиеся блокеры

- P1: `GatePhaseContract.ok=true` и настоящий непрерывный fetch/decode/EA/
  operand/execute/writeback без seed.
- Нет gate-экспорта C/ApplyC/M, control bits 48/49, полного физического адреса,
  carry-chain и упорядоченных стробов на retire-границе.
- Нет oracle-экспорта стробов, физической адресации и control bits;
  функциональный дамп 48 бит не содержит биты 48/49.
- Нет gate-level boot и проверенного вывода гостевой ОС.

## Команды проверки прототипа

```powershell
dotnet build tools/GateSimCSharp -c Release --nologo
& 'C:\Users\SolopiyA\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe' -X utf8 -m unittest tests.test_gate_retire_comparer -v
```

Пересчёт готовности: **38.4% → 38.4%** (29.11.2026). Новых верифицированных
gate/OS-boot результатов нет: прогон synthetic-трасс не является доказательством
процессора.
