# Hosted-гибрид: регрессия `.dub`

**Дата снимка: 2026-12-09.** Это отчёт по **hosted**-стенду
(полный RTL CPU/шина/MMU + C++-модель media в Verilator), а **не** native OS
Dubna и **не** media signoff. Icarus full-RTL остаётся эталоном.

## Что проверяется

`tools/dub_regression.py --hybrid-exe ...` прогоняет `.dub` через гибридный
исполняемый файл и сравнивает с C#-эталоном финальное состояние (K/H/A/Y/R/C),
все слова памяти и декодированный вывод. Статус `PASS` — только при точном
совпадении и `STOP`.

- **retired** — число команд, **cycles** — такты гибридного стенда.
- **CPI** здесь индикативный: DPI-сервис media функциональный, а не
  cycle-accurate, поэтому циклы гибрида не равны циклам Icarus.
- Прогоны **hosted**, не native OS: консоль/`!!!` OS Dubna этим не
  доказываются.

## Таблица (сгенерирована)

| Программа | Статус | retired | cycles | CPI | Источник |
|---|---|---:|---:|---:|---|
| `examples/b/hello.dub` | **PASS** | 5735543 | 18200853 | 3.173 | hello-094833 · 2026-12-09 09:52:05 · fp=f48729b228763503d1ab |
| `examples/assem.dub` | **PASS** | 880206 | 2642446 | 3.002 | run-20261207-132009-13024 · 2026-12-07 10:21:09 · fp=f48729b228763503d1ab |
| `examples/b/hello.dub` | **PASS** | 5735543 | 18199203 | 3.173 | run-20261203-144532-8724 · 2026-12-03 11:56:03 |

Примечания к происхождению:

- Строки с `fp=f48729b228763503d1ab` — prebuilt
  `%TEMP%\opencode\vlmachine\hybrid-D\build\Vbesm6_machine_tb.exe`
  (Verilator 5.055, `pipe=True`, fingerprint из `build/fingerprint.txt`).
  Бинарь собран **до** правок IJ/IRET/прайвилегий активного агента; это
  честно помечено как prebuilt functional exe, а не сборка из текущего HEAD.
- Историческая строка `hello` (2026-12-03) — другой prebuilt-бинар
  (`%TEMP%\opencode\vlmachine-divpack\build\...`), fingerprint не записан;
  поэтому колонка `fp` пуста. Числа оставлены как исторический факт.
- Совпадение `retired` для двух `hello` (5 735 543) ожидаемо: это одна и та же
  программа; различие ~1.6k циклов — разные сборки стенда.

## Воспроизведение

Рендер таблицы из готовых `summary.json` (без симуляции):

```powershell
python -X utf8 tools/hybrid_dub_subset.py `
  --summary "$env:TEMP\opencode\bg-hybrid-dub\hello-094833\summary.json" `
  --summary "$env:TEMP\opencode\dub-hybrid-D\run-20261207-132009-13024\summary.json" `
  --summary "$env:TEMP\opencode\dub-divpack-hybrid-smoke\run-20261203-144532-8724\summary.json"
```

Ограниченный повторный прогон (один job, с таймаутом; держите подмножество
маленьким — каждый hosted-job это минуты):

```powershell
python -X utf8 tools/hybrid_dub_subset.py --run `
  --hybrid-exe "$env:TEMP\opencode\vlmachine\hybrid-D\build\Vbesm6_machine_tb.exe" `
  --only examples/assem.dub --sim-timeout 900 `
  --out-root "$env:TEMP\opencode\bg-hybrid-dub"
```

Скрипт печатает таблицу, при `--markdown-out <path>` — пишет фрагмент в файл,
и возвращает ненулевой код, если хотя бы один job не `PASS`.

## Whetstone hosted baseline (2026-12-08, артефакты)

Whetstone — FP-нагрузка на том же **hosted**-гибриде (не native OS, не media
signoff). Строки различаются версией ядра (4-stage golden-core vs EX1/EX2 M3.1)
и, соответственно, исполняемым файлом.

| Прогон | exe | `--fp-tolerance` | Статус | retired | cycles | CPI | rtl s | Артефакт |
|---|---|---:|---|---:|---:|---:|---:|---|
| golden-core (4-stage) | `hybrid/dist` | нет | **BLOCKED**: STOP, но memory/output FP-mismatch | 4 429 759 | 12 735 682 | 2.875 | 153.9 | `whetstone-20261208-010237/run-20261208-010237-34944/summary.json` |
| M3.1 (EX1/EX2) | `hybrid-pipe-m31` | `1e-8` | **WITHIN_TOLERANCE** (max rel 1.63e-9) | 4 429 759 | 16 885 553 | 3.812 | 181.3 | `whet-m31-20261208-124445/run-20261208-124527-12064/summary.json` |

Как читать:

- `retired` одинаков (4 429 759) — это одна и та же программа; различаются
  только циклы/CPI.
- Строка golden-core — это **сохранившийся артефакт без допуска**: программа
  дошла до STOP, состояние точное, но память/вывод расходятся из-за
  FP-нормализации. В `docs/performance.md` golden-core помечен
  `WITHIN_TOLERANCE`; артефакта golden-core *с* допуском не сохранилось,
  поэтому здесь показан именно BLOCKED-без-допуска, чтобы не заявлять
  непроверенное. Для `WITHIN_TOLERANCE` нужен `--fp-tolerance 1e-8` (как в
  прогоне M3.1).
- CPI 2.875 → 3.812 (**+32.6 %**) — цена EX1/EX2 на FP-коде; это **hosted**
  числа, P&R/fmax здесь не измеряются.

Воспроизведение (длинный прогон, не для фонового окна; ~150–180 s RTL):

```powershell
python -X utf8 tools/dub_regression.py --out-root "$env:TEMP\opencode\bg-whet" `
  --only whetstone-baseline --fp-tolerance 1e-8 --sim-timeout 1200 `
  --hybrid-exe "$env:TEMP\opencode\vlmachine\hybrid-pipe-m31\build\Vbesm6_machine_tb.exe"
```

## C#-покрытие `.dub` (2026-12-08)

Агрегат прогона `tools/csharp_all_dubs.py` (референс — C#-хост, **не** машина
и **не** native OS):

| Лимит | OK | LIMIT | TOOL_ERROR | Время | Артефакт |
|---|---:|---:|---:|---:|---|
| 100 млн | **162** | **15** | **17** | 78.5 s | `%TEMP%\opencode\cs-batch-100m\summary.json` |

162/194 = 83.5 % примеров доходят до STOP в C#. `whetstone-baseline` входит в
OK (4 429 759 инструкций, STOP); `whetstone-longbottom*` — в LIMIT. Разбивка по
категориям и 17 TOOL_ERROR — [`csharp-coverage.md`](csharp-coverage.md).

Это **hosted**-данные: ни native OS/`!!!`, ни RTL-signoff, ни fmax.

## Что это НЕ доказывает

- Не native OS boot и не `!!!`: диспетчеризация консоли OS Dubna на этом
  стенде не проверяется (для неё — `docs/os-dubna-native-soc.md`, отдельный
  native-трек).
- Не media signoff: эталон — Icarus full-RTL (`docs/simulation-loops.md`).
- Не полный набор: здесь ограниченное подмножество (`hello`, `assem`), а не
  все 13 jobs; полный прогон — по правилам тяжёлых окон.
- Не заявления о fmax/bitstream/closure: P&R здесь не запускается.
