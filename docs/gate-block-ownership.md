# Владельцы вентилей в gate composite

Дата: 29.11.2026. Документ фиксирует, где физически лежат NAND-вентили
композита и где проходит граница с device-слоем. Это логическая раскладка
_netlist_, а не проверенная раскладка по платам/корпусам.

## Как учитываются вентили

`tools/export_gate_machine.py` пишет в манифест таблицу `blocks[]`: для каждой
именованной схемы — `index`, `name`, `wires`, `gates`, `packages`,
`package_first`, `max_logic_depth`. Каждая запись gate/port/link/DFF в бинарнике
содержит тот же `block_id`. Тест `tests/test_gate_machine_integration.py`
проверяет, что сумма `gates` и `packages` по `blocks[]` равна итогам манифеста.
Таким образом вентили разных блоков не сливаются в одну безымянную кучу и не
считаются дважды.

## Соответствие блоков

| Проектный/исторический блок | Владельцы в composite | Что уже учтено | Ограничение |
|---|---|---|---|
| БРУС/БРС/БАК: регистры и адрес | `rf_`, `arch_`, `fd_`, `mem_` | A/Y/R/C/ApplyC/M0..M15, K/H, EA, page map, 8-словное окно, stack M15 | Полного 32K×50 gate-массива нет: software memory остаётся host-обвязкой |
| УУ | `us_`, `decoder`, `extracode_control`, `retire`, `execution_halt`, `execution_branch`, `execution_m_write` | microsequence, 80/80 NAND-минтермов, decode/write/branch/halt/trap, M14=EA и вектор 0x140+opcode / 0x170/0x171 для `*20/*21`, gate `extracode_request`/`halt`/`trap` outputs | С 30.11.2026 `GatePhaseContract` проходит на fixture: `ok=true`, `samples=12`, `errors=[]`, `retired=3`; `--machine-seed-first` остаётся диагностикой. CPU не исполняет гостевой handler и не вычисляет host-математику |
| АУ | `alu_operand`, `alu_alu`, `alu_control`, `alu_arith`, `alu_exp`, `alu_muldiv`, `execution_source` | 52-битный ALU, сдвиг `asn`, arith/exp-опкоды, correctness-first `a*x`/`a/x` в отдельном `alu_muldiv`; результаты идут в writeback через `early`-связи | `execution_source` остаётся владельцем A/Y/R writeback; `alu_muldiv` — комбинаторный reference, не финальный timing/hardware; последовательная оптимизация не сделана |
| УВУ | `GateSoftwareMemory`, `GateDeviceBridge`, `guest_io` (вне CPU NetList) | `*70/*57` как диагностический device-слой; data-only gate slice guest I/O | Нет gate-контроллера каналов, ready/ack, IRQ acknowledge и гостевого handler; в состав процессора не входит |

## Как разнесены ALU-сети и контроль экстракодов

Вычислитель (`chips/cpu_internal_netlist._evaluate_linked`) теперь применяет
`pre`-связи до оценки первого сегмента front-блоков, `early` — после
`alu_arith`/`alu_exp`/`alu_muldiv` и до `execution_source`, `mid` — после всех
front-блоков, `post` — после остальных. `execution_source` остаётся
front-блоком, потому что его `w_a/w_y/w_r/load_*` через `mid` попадают в
`arch_io`; ALU-сети больше не строятся внутри него. `alu_muldiv` вынесен как
отдельная front-схема (correctness-first reference, не финальный timing).
`extracode_control` — отдельная front-схема: формирует M14=EA, вектор
0x140+opcode для коротких экстракодов и 0x170/0x171 для `*20/*21`, а также gate
`extracode_request`/`halt`/`trap` outputs; CPU не исполняет гостевой handler и
не вычисляет host-математику.

Формат v3 добавил `early`-связи и `early_blocks`, а C#-раннер и Python-эталон
применяют их в одном порядке. Это уже не переименование, а явная граница блоков.

## Статус

Учтено: посемейный и поканальный учёт вентилей, разделение register/control/ALU
владельцев, `alu_arith`/`alu_exp`/`alu_muldiv` как отдельные схемы с
`early`-связями, `extracode_control` как отдельная схема границы
экстракодов/supervisor-запросов, явное исключение УВУ из processor netlist.
CPU-only composite: 43 схемы, 2103 DFF, 219099 NAND, 8336 links, 54788 корпуса
КР1554ЛА3 (функциональный 4×2И-НЕ, замена K155LA3 в учёте корпусов),
`front_blocks=18`, `early_blocks=13`; binary SHA-256
`acfbff8240252f2d4d8bb0f7c391977299e9e394d4fbd5092b0093403a150b29`, 20-step
state SHA-256
`5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e`.

Переход элементной базы: целевая серия — КР1554 (КМОП, 2–6 В, нормирование 3.3 В
±0.3 В и 5 В ±10 %, −45..+85 °C, DIP 14/16/20, V+ на старшем выводе, GND на
выводе с номером половины корпуса; КР1554ЛА3 = 4×2И-НЕ; также в номенклатуре
КР1554ТЛ2, КР1554КП2, КР1554ИР40/ИР41). КР1554ЛА3 считается функциональным
четырёх-NAND корпусом, заменяющим K155LA3 в подсчётах пакетов. Первичный
datasheet не подтверждён; задержки распространения не изобретаются;
`timingStatus="unknown"`.

Не учтено как verified: физическая раскладка по историческим стойкам/платам,
pins/fanout/задержки, последовательная оптимизация `alu_muldiv` и полный
hardware boot. `timingStatus="unknown"`, `hardwareOsBootProven=false`.
