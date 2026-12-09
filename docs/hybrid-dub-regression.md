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

## Что это НЕ доказывает

- Не native OS boot и не `!!!`: диспетчеризация консоли OS Dubna на этом
  стенде не проверяется (для неё — `docs/os-dubna-native-soc.md`, отдельный
  native-трек).
- Не media signoff: эталон — Icarus full-RTL (`docs/simulation-loops.md`).
- Не полный набор: здесь ограниченное подмножество (`hello`, `assem`), а не
  все 13 jobs; полный прогон — по правилам тяжёлых окон.
- Не заявления о fmax/bitstream/closure: P&R здесь не запускается.
