# Загрузка .dub-заданий: статус с явным `verified`

Дата: 28.11.2026. Отчёт о функциональной машине `harness/machine.py`
(`ChipCPU` + `besm6_core` + hosted Dubna-сервисы) и блок-машине
`chips/machine_core.py`. Это **не** полная микросхемная машина и не загрузка
гостевой ОС. Базовый gate `unittest discover`: **1490 OK за 594.084 с**,
в этой задаче не перезапускался; здесь выполнялся только target-тест
`tests/test_dub_verified_matrix.py`.

## Единая точка запуска

```powershell
# инвентаризация/исполнение; состояния остаются раздельными
python -X utf8 tools/dub_suite.py dubs --run --json reports/new-local-dubs-run.json

# аддитивная классификация; legacy-ключи JSON сохраняются
python -X utf8 tools/dub_suite.py dubs --run --verify --replay 2 `
  --manifest reports/csharp-hello/manifest.json --json reports/new-verified-dubs.json

python -X utf8 tools/block_suite.py dubs --verify --replay 2 `
  --json reports/new-verified-block-dubs.json

# строго: любой не-verified в выбранном наборе даёт ненулевой код
python -X utf8 tools/dub_suite.py dubs --run --verify --fail-unverified
```

`--manifest` необязателен: без него используется встроенный manifest только для
`dubs/hello.dub` и файлы `reports/csharp-hello/{reference,fixture}.json`.
`--replay` по умолчанию равен 2; расхождение повторов даёт `unverified`.

## Разделение состояний

| Состояние | Значение |
|---|---|
| `accepted` | файл прочитан и разобран как job-скрипт |
| `loaded`/`prepared` | получены реальные 48-битные слова для CPU |
| `executed` | программа дошла до STOP (или исчерпала лимит — `halted=false`) |
| `verified` | STOP + независимый oracle + вывод + состояние на границе + replay |

Инвариант: `verified ≤ executed`. Ключ `verification` добавляется в JSON,
legacy-ключи (`accepted`, `loaded`, `executed`, `halted`, `output`, `files`, …)
не удаляются. При `--verify`=false `verification.status = "not_requested"`.
Старый наивный `verified` по `block_suite.GOLDEN` удалён: строка
`"\nHI\n"` для `hello.dub` — устаревшая регрессионная база, не truth.

## Граница и критерии

Единственная граница: `stop_after_output_flush_v1`. Требуются одновременно:

1. `halted=true`, `halves>0`, `error=null`; STOP сам по себе не доказательство.
2. `source_sha256` и `words_sha256` совпадают с manifest/fixture.
3. Вывод байт-в-байт совпадает с независимым C# reference.
4. Memory digest `word48-be6` (32768 слов) совпадает с reference.
5. Media digest состояния носителей совпадает с manifest; для `hello` записей нет.
6. `unhandled=[]`; `*70`, `*50`, неподдержанные команды и прерывания дают диагноз.
7. A/Y/R/C/ApplyC/M/K/H либо comparables, либо явно помечены как unmapped.
8. Replay (по умолчанию 2 прогона) даёт одинаковые digest’ы.

Scopes: `functional_csharp_equivalence`, `functional_golden_regression`,
`sibling_execution_only`, `unverified_executed`, `timeout`. Только первый
имеет право выставить `verified`.

### Отображение состояний

| Executor | K/H | R/ApplyC | Статус |
|---|---|---|---|
| `block_suite` (`BlockMachine`) | прямое: `fetch.k`, `fetch.half` ↔ C# `k`, `rightHalf` | реальные клетки `R`, `ApplyC` | полный вектор A/Y/R/C/ApplyC/M/K/H сравнивается с C# |
| `dub_suite` (`ChipCPU`) | K прямое; `C# rightHalf == (ChipCPU.half == 0)` на STOP | в `ChipCPU` нет клеток R/ApplyC | `r`, `applyC` помечены `unmapped_fields`, не выдумываются |

Для `hello.dub` доказательство C#:

- `source_sha256 = 4342c9a0c42bc4ccdfa33e532171399275e4c4f4d44f29eb0b231f59815d3fa5`;
- `words_sha256 = 62c0286643d31ddd21d0ec23868563d5294f53981ba1c6600877c628f9afce8c`;
- вывод `HI\n` (без ведущей новой строки);
- memory digest `789df3fb641236d6d9ce21ce08df8a1794f5569277b06bcd0bdeec730606a653`;
- C# `k=513,a=0,y=0,r=4,c=0,applyC=false,rightHalf=true,m[14]=514`;
- block-машина даёт тот же вектор; `ChipCPU` даёт `pc=513,half=0,m[14]=514`,
  что отображается в C# `rightHalf=true` по правилу выше.

## Матрица 208 файлов

`sim/dubs` (14) + `sim/examples` (194, локальная копия примеров C#):

| Показатель | Значение |
|---|---:|
| принято/разобрано | **208** |
| подготовлено текущими загрузчиками | **37** |
| выполнено до STOP при прогоне | **32** |
| timeout при 200000 полушагов | **5** |
| требуют компилятора/гостевой ОС | **171** |

Из 32 `executed` в `verified` переводится **только `dubs/hello.dub`**.
Остальные остаются `executed`/`regression`/`sibling`/`timeout`:

| Группа | Кол‑во | Scope / причина |
|---|---:|---|
| `dubs/hello.dub` | 1 | `functional_csharp_equivalence`, verified |
| `dubs/io.dub` | 1 | `unverified_executed`: `unhandled = "*70 drum unit 0"` при STOP |
| `dubs/transport_tape.dub`, `dubs/transport_tape-source.dub` | 2 | `unverified_executed`: запись на disk unit 30, нет независимого media oracle |
| `hello-fortran-source`, `loops-source`, `math-source`, `overflow-source` | 4 | `sibling_execution_only`: паритет с скомпилированным сиблингом |
| `dubs/hello-fortran`, `loops`, `math`, `overflow`, `sum10`, `dubs/assem` | 6 | `functional_golden_regression`: локальный golden, не независимый oracle |
| `examples/*`, `overlay/*`, `presentation-madlen/*`, `examples/tests/overflow.dub` | 18 | `functional_golden_regression` / `unverified_executed`: независимый reference отсутствует |
| `bemsh.dub`, `overlay/hello-bemsh.dub`, `07-functions.dub`, `elem_func.dub`, `topc.dub` | 5 | `timeout`: лимит полуслов, не успех |

`csharp-fortran-reference` относится к MONSYS/Fortran и **не** является
эталоном для локального упрощённого Fortran-подмножества; его нельзя
использовать для повышения этих 31 файла.

## Blocker полной приёмки

1. Гостевая ОС/MONSYS и её компиляторы Fortran/Algol/Pascal/B — 171 файл.
2. Независимые C# reference + media digest для 31 исполненного файла;
   доступен только `reports/csharp-hello`.
3. Аппаратный `*70` (drum/tape/disk) без host-подстановки; `io.dub` даёт явный
   диагноз и не должен молча считаться успешным.
4. Полный конвейерный микросхемный тракт: текущий `verified` — функциональный
   ориентир, не доказательство сборки в железе; `hardwareOsBootProven=false`.
5. Рассинхрон документации: `docs/block-machine.md` говорит «1 verified», а
   исторический `reports/block-dubs-hosted-final.json` — `verified=13`;
   старый счётчик снимается, молча править другие документы в этой задаче нельзя.

Пересчёт готовности по `docs/effort-forecast.md`: **38.4% → 38.4%**,
дата **28.11.2026**. Новых verified-результатов, меняющих человеко-дневную
оценку, нет: один функциональный vector с независимым C#-ориентиром не закрывает
аппаратную сборку; итог передаётся интегратору.
