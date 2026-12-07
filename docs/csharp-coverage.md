# C#-референс: покрытие примеров `.dub`

**Дата прогона:** 2026-12-08.

Документ фиксирует, какие примеры из `C:\projects\besm6.net\examples` (и вложенных
каталогов) **вообще исполняются** C#-референсом (`tools/CSharpBridge`). Это
**не** hardware-evidence и **не** signoff машины: C#-эталон — обычный
функциональный хост, а не MONSYS-загрузка.

> **Статус:** `verified=false`, `hardwareOsBootProven=false`. Результаты ниже —
> **measured** для конкретного бинарника моста и лимита инструкций.

## Инструмент

```powershell
python -X utf8 tools/csharp_all_dubs.py `
  --workers 6 --limit 100000000 --timeout 600 `
  --out "$env:TEMP\opencode\cs-batch-100m"
```

- Обход: рекурсивно все `*.dub` под `examples/` (194 файла).
- Классификация по `reference.json`:
  - **OK** — `result.success && result.stopped` (дошёл до STOP);
  - **LIMIT** — `limitExceeded` (упёрся в лимит инструкций);
  - **ERROR** — `result.errorMessage` (исключение/illegal op);
  - **TOOL_ERROR** — мост упал, `reference.json` не создан;
  - **TIMEOUT** — не уложился в отведённое время.

Два прогона для сравнения:

| Лимит | OK | LIMIT | TOOL_ERROR | Время |
|---|---:|---:|---:|---:|
| 20 млн | 138 | 40 | 16 | 49 с |
| **100 млн** | **162** | **15** | **17** | 79 с |

Итог 100M: **162/194 = 83,5 %** примеров валидны в C#.

## Разбивка по каталогам (лимит 100M)

| каталог | OK | LIMIT | TOOL_ERROR |
|---|---:|---:|---:|
| `.` (корень `examples/`) | 60 | 7 | 4 |
| `ai` | 49 | 3 | 0 |
| `b` | 6 | 1 | 0 |
| `games` | 0 | 0 | **9** |
| `grafor` | 13 | 1 | 0 |
| `learning-madlen` | 5 | 0 | 0 |
| `libraries` | 10 | 2 | 0 |
| `overlay` | 5 | 0 | 3 |
| `presentation-madlen` | 8 | 0 | 0 |
| `quine` | 3 | 1 | 1 |
| `tests` | 3 | 0 | 0 |

## 17 TOOL_ERROR: причины

### A. Интерактивный ввод E71 — 10 заданий

`2048, adventure1, delmar, guess, hamurabi, oregon, quinio, startrek, wumpus,
ch54, juggle` (с `oregon`, который на 20M был LIMIT, а на 100M дошёл до ввода).

```
System.InvalidOperationException:
  Interactive host input is not allowed in a reference fixture.
  at Besm6.Runtime.Extracodes.HostedTerminalService.E71()
```

Это **политика C#-референса**, а не дефект машины: игры читают клавиши через
E71, а мост по умолчанию запрещает интерактивный ввод, чтобы референс был
детерминированным. Для игр нужен opt-in scripted input (задача `opt/cskeys`).

### B. Неподдерживаемые инструкции/загрузка — 7 заданий

| Задание | Ошибка C# |
|---|---|
| `topc`, `exfor`, `overlay/hello-assem`, `overlay/hello-madlen` | `Illegal instruction 320 выпр/iret` |
| `quine/pascal` | `Illegal instruction 002 рег/mod` |
| `overlay/hello-bemsh` | `Jump to zero` (overlay base) |

Это ограничения C#-ядра (нет `0320` и части `002`-режимов, overlay-base),
а не RTL. RTL эти задания исполняет (входят в 13 golden).

## 15 LIMIT (100M)

- `ai/scaled/genetic-l3`, `kmeans-l3`, `qlearning-l3` — тяжёлые AI-масштабы;
- `b/e-2`, `e-2` — длинные вычисления;
- `dipol`, `grafor/roses` — графика/численные циклы;
- `libraries/library1`, `library2` — библиотечные прогоны;
- `quine/forex`, `spigot6`, `tracy`, `traxy` — долгие/интерактивные;
- `whetstone-longbottom`, `whetstone-longbottom-forex` — длинные Whetstone.

Часть из них — заведомо интерактивные (`tracy`/`traxy`), часть просто требует
лимита больше 100M. Для regression-корпуса они не нужны.

## Практические выводы

1. **162 задания** дают готовый C#-референс для RTL-сравнения (включая
   Whetstone: 4,43 млн инструкций, STOP).
2. **Игры** сравнивать с C# можно только после scripted input; до этого —
   hybrid-only путь (`+KEYS`).
3. `0320/002` и overlay-base в C# — отдельная задача на полное покрытие;
   сейчас это осознанно **не** заявляется.
4. `ch54`/`juggle` — не CPU-баг C#-ядра, а тот же запрет E71.
