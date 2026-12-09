# Статус (сгенерировано)

> **Не редактировать вручную.** Файл собирает `tools/docs_status.py` из
> [`status.json`](status.json). Правка: изменить JSON, затем
> `python -X utf8 tools/docs_status.py --write`. CI проверяет
> соответствие через `python -X utf8 tools/docs_status.py --check`.

**Снимок:** 2026-12-09.
`verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown`.

Метки уровней: verified / measured / estimate / projection / not claimed.

## Функциональный гейт

| Проверка | Результат | Уровень | Источник |
|---|---:|---|---|
| hosted `.dub` (13 примеров) | **13/13 PASS exact** (2026-12-03) | verified | `docs/verification.md §0.1` |
| Pipeline `.dub` | **13/13** (pre-FPU-split, 21,65 МГц, `fpu-div-pack`); CPI 2.776 / 2.9194 | verified | `docs/microarchitecture.md §13` |
| Paged MMU | **147** проверок + **6** pytest | verified | `docs/soc.md §5` |

## Тесты

| Прогон | Результат | Дата | Источник |
|---|---:|---|---|
| Полный `unittest discover` | **359 ran, OK, 6 skipped**, 0 failures, 417 с | 2026-12-03 | `docs/verification.md` §0.1 |
| Fast CI | **43 ran, 0 skipped** | 2026-12-09 | `tools/ci_run.py --mode fast (включая tests.test_docs_status)` |

> Полный прогон — датированный документированный снимок; fast CI —
> измеренный локальный прогон `tools/ci_run.py --mode fast`.
> Исторические прогоны (348/345 ran, старый fast CI 24 ran) сохраняются
> в документах как датированные снимки и не являются текущим статусом.

## Частота (ECP5-85F, block-level OOC)

| Конфигурация | fmax | Уровень |
|---|---:|---|
| baseline FPU | **7,65 МГц** | measured |
| 2-stage FPU fast path | **18,37 МГц** | measured |
| + index-order fetch FIFO | **21,65 МГц** | measured |
| + grouped slow FPU (`fpu-div-pack`, seeds 1–3) | **22,77 МГц** (20,71–22,77) | measured |

33 МГц и 77 МГц — **цели**, не результаты. Board fmax не измерен.

## OOC fit ядра

| Scope | LUT4 | FF | fmax | Уровень |
|---|---:|---:|---:|---|
| GW5AST-138C `besm6_core_pipe_ooc` | 24 967 | 4 484 | **20,31 МГц** | measured (core-only, OOC P&R) |
| GW5AT-60B `besm6_core_pipe_ooc` | 24 967 | 4 484 | **21,37 МГц** | measured (core-only, OOC P&R) |

## Площадь и формальные проверки

| Метрика | Значение | Уровень |
|---|---|---|
| Sky130 HD `besm6_core_pipe` | **0,507 мм²**, 88 609 cells | measured (area, no timing) |
| Formal | 36 задач: 26 PASS, 2 UNKNOWN, 8 ожидаемых FAIL | verified (safety) |
| Verilator lint | **0** предупреждений | measured |

## Что не заявляется

- Native MONSYS OS boot (Dubna L1): **в процессе** — диспетчеризация консоли достигнута, `!!!` ещё нет; не доказан.
- Fit/bitstream/fmax полного дизайна A200T / Zynq-7020 / Tang 138K / Tang 60K: **не измерены**.
- Board-level fmax, PLL/HDMI PHY, реальная SD-карта и клавиатура: **не проверены**.
- Full-SoC LUT/BSRAM/fmax: **не измерены**.
- ASIC timing: **нет**.

Полные границы и evidence — [`verification.md`](verification.md) §0 и
[`README.md`](../README.md).
