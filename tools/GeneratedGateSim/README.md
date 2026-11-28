# GeneratedGateSim — эксперимент с транслированным netlist

`Generated.cs` — не рукописный код: он сгенерирован из
`reports/gatesim-netlist-20261128/gatesim-netlist.bin` через
`tools/generate_gatesim_csharp.py`. Каждый NAND выпущен отдельным C#-выражением,
по 1000 вентилей в методе. Прямая генерация всех вентилей в одном методе
приводит к `Stack overflow` на этапе JIT.

Состав:

| Файл | Назначение |
|---|---|
| `Generated.cs` | 47 953 NAND, 52 298 проводов, 48 методов по 1000 вентилей |
| `Program.cs` | сверка векторного хэша, затем замер тактов |
| `GeneratedGateSim.csproj` | отдельный net9.0-проект, не входит в `GateSimCSharp` |
| `generation.json` | хэш netlist, параметры генерации, хэш самотеста |

Воспроизведение (генератор не перезаписывает существующие каталоги):

```powershell
python -X utf8 tools/generate_gatesim_csharp.py `
  --netlist-dir reports/gatesim-netlist-20261128 `
  --output-dir <новый каталог>
dotnet build <новый каталог>/GeneratedGateSim.csproj -c Release
dotnet <новый каталог>/bin/Release/net9.0/GeneratedGateSim.dll 5000
```

Проверено 29.11.2026 на 5000 тактах:

- хэш сгенерированного C# совпал с `tools/gatesim_selfcheck.py`:
  `015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808`;
- сгенерированный код в конфигурации репозитория: два прогона на 5000 тактов
  дали `354.8` и `436.9 тактов/с` (`17.0` и `21.0 млн gate-evaluations/с`);
  разброс связан с нагрузкой системы;
- плоский `GateEvaluator` на том же netlist: `6210 тактов/с`,
  `297.8 млн gate-evaluations/с`.

Сравнение вариантов генерации на тех же 5000 тактах (все дали тот же хэш):

| Вариант | тактов/с | млн gate-evaluations/с |
|---|---:|---:|
| `ternary`, chunk 1000 (в репозитории) | 354.8–436.9 | 17.0–21.0 |
| `ternary`, chunk 100 | 457.2 | 21.9 |
| `locals`, chunk 100 | 455.1 | 21.8 |
| `product`, chunk 100 | 587.2 | 28.2 |
| плоский `GateEvaluator` | 6210.1 | 297.8 |

Даже лучший сгенерированный вариант примерно в 10 раз медленнее плоского
вычислителя; конфигурация репозитория — примерно в 14–17 раз. Это не
production-путь и не ускорение машины.

Границы:

- guest-код не исполняется;
- последовательные элементы, сигналы управления и паспортные задержки отсутствуют;
- `timing_status=unknown`, `verified=false` в `generation.json`;
- проект не заменяет `tools/GateSimCSharp` и не сравнивается с C# reference
  как полноценная машина.
