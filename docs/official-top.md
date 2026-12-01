# Официальный SoC top

Дата: 30.11.2026. Коммит-база: `5c398e0`.

## Решение

Официальный (единственный) top-level для интеграции — **`besm6_soc_complete_top`**
(`sv/rtl/besm6_soc_complete_top.sv`). Только `besm6_soc_complete_top` является
official integration target: его source list, тестбенч
`sv/tb/tb_besm6_soc_complete.sv` и `tests/test_besm6_soc_complete.py` задают
контракт SoC.

`besm6_soc_complete_top` объединяет в одном топе:

- CPU (`besm6_cpu_top`/`besm6_core`) с fetch/data MMU;
- `besm6_bus` + `besm6_mem_controller` + SRAM;
- boot ROM (`besm6_boot_rom`), boot copy (`besm6_boot_copy`) и service arbiter;
- hosted wrapper (`besm6_xc_wrapper`) с math/print/media;
- IRQ controller и supervisor;
- peripheral bridge с реальными UART и timer.

Остальные SoC top-ы ниже — **validation/legacy slices**. Они сохраняются для
регрессии и изолированной отладки, но не являются официальной целью интеграции.
Новые работы по SoC ведутся в `besm6_soc_complete_top` и его листовых блоках;
slice-топы не должны получать новую функциональность «в обход» complete top.

## Validation/legacy slices

| Top | Тип | Назначение | Граница |
|---|---|---|---|
| `besm6_soc_top` | validation/legacy slice | Первый интеграционный срез: `besm6_cpu_top → besm6_bus → besm6_mem_controller → SRAM`, boot ROM read-overlay, IRQ/supervisor/MMU как статус/bypass. | Не содержит hosted-сервисов, реальной периферии и MMU в address path; не official target. |
| `besm6_soc_full_top` | validation/legacy slice | `besm6_soc_top` + `besm6_xc_wrapper` + внешняя media-memory: проверка hosted-сервисов через CPU xc-порт. | Нет boot copy, MMU path и реальной периферии; не official target. |
| `besm6_soc_boot_top` | validation/legacy slice | Cold-start plumbing: ROM → `besm6_boot_copy` → service bus → RAM → CPU start `K=1032/H=0`, 21 слово. | Доказывает только 21-словный bootstrap, не MONSYS OS boot; не official target. |
| `besm6_soc_mmu_top` | validation/legacy slice | MMU в реальном address path: две `besm6_mmu` (fetch/data) между CPU и bus, registered fault response, remap/protection. | Нет сервисов, периферии и boot copy; не official target. |
| `besm6_soc_periph_top` | validation/legacy slice | `besm6_soc_top` + bridge + реальные UART/timer + timer IRQ → CPU, vector `0x141`. | `sys_*`-доступ к CSR; нет hosted media/boot copy; не official target. |
| `besm6_soc_dram_top` | validation/legacy slice | `besm6_soc_top` + `besm6_dram_ctrl` + DRAM pins/CSR: functional DRAM integration, refresh, arbitration. | Не JEDEC-complete, без ECC/electrical signoff; не official target. |
| `besm6_soc_monsys_top` | validation wrapper | Оборачивает complete top и подключает конфигурацию MONSYS-диска для loader-теста. | Не отдельный official integration target и не доказательство полного OS boot. |

Все перечисленные top-ы — **validation/legacy slices**, а не альтернативные
официальные SoC-топы.

## Правила согласованности

- Если slice-топ и `besm6_soc_complete_top` расходятся, приоритет у complete top.
- Slice-топы не удаляются, пока их directed-тесты входят в baseline; их можно
  пометить legacy и вывести из активной интеграции позже.
- Документация не должна называть slice-топ «главным» или «официальным» SoC.
- Карта памяти, IRQ и DMA-контракт — в [`memory-map.md`](memory-map.md).
- Разделение synthesizable RTL, hosted-моделей и simulation-only конструкций —
  в [`model-vs-hardware.md`](model-vs-hardware.md).

## Provisional: service fabric

Guest MMIO и внешний DMA добавлены в `besm6_soc_complete_top` через
`besm6_service_arbiter.sv` и `besm6_guest_mmio.sv`, но этот ABI считается
**provisional**: source of truth — `sv/rtl/besm6_soc_complete_top.sv` (секции
Service/DMA и Peripheral bridge), `sv/rtl/besm6_service_arbiter.sv`,
`sv/rtl/besm6_guest_mmio.sv` и `sv/rtl/besm6_xc_wrapper.sv` (`*77`
MMIO_SET_ADDR/MMIO_WRITE/MMIO_READ). `tests/test_besm6_service_fabric.py`
проверяет directed-сценарии, но guest MMIO/DMA остаётся provisional, а не
полностью закрытым контрактом.

## Границы

`besm6_soc_complete_top` — функциональный RTL-топ, а не native MONSYS boot,
не синтезированный дизайн и не chip/board readiness. Флаги остаются:
`verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`. Нет
синтеза, STA/fmax, площади, pinout/BOM и электрической квалификации.
