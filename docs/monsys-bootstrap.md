# MONSYS bootstrap

Эталон: `C:\projects\besm6.net\src\Besm6.Runtime\Loading\MonsysBootstrapper.cs`,
`TapeImage.cs`, `HostedStorageService.Transfers.cs`.

Ниже описана **hosted/diagnostic**-подготовка состояния из C#-эталона, а не
аппаратная загрузка и не доказанный native boot.

## Подготовка C#

1. Диск MONSYS монтируется на unit 24.
2. Drum 17 отображается на disk 24 (`MapDrumToDisk(17, 24)`).
3. В память пишутся 12 слов по адресам 1032..1043 (`0o2010..0o2023`).
4. Таблица пишется по адресам 1536..1544 (`0o3000..0o3010`).
5. `K = 1032`, левая половина.

Это программная подготовка памяти и устройств в hosted-стенде, не аппаратный
cold boot. Синтезируемый `besm6_boot_rom.sv` хранит те же 12 loader-слов и
9 table-слов и выдаёт reset vector `K=1032, H=0`; `besm6_boot_copy` копирует
21 слово через service bus в официальном `besm6_soc_complete_top`. Это
проверено directed-тестом, но не превращает hosted job-прогон в native boot.

## Слова загрузчика

| Адрес | Слово | Содержимое |
|---:|---|---|
| 1032 | `0x1A7FFB038602` | `vtm -5(1), *70 3002` |
| 1033 | `0x0080FF000608` | `xta 377, atx 3010` |
| 1034 | `0x0080F3000040` | `xta 363, atx 100` |
| 1035 | `0xFA5701090000` | `vtm 53401(17), utc` |
| 1036 | `0x138608090000` | `*70 3010(1), utc` |
| 1037 | `0x1F840C02200F` | `vlm 2014(1), ita 17` |
| 1038 | `0x0001CE0381CF` | `atx 716, *70 717` |
| 1039 | `0x00800F02000E` | `xta 17, ati 16` |
| 1040 | `0xE0000200B601` | `atx 2(16), arx 3001` |
| 1041 | `0x00000F008600` | `atx 17, xta 3000` |
| 1042 | `0xE00000DA03BB` | `atx (16), vtm 1673(15)` |
| 1043 | `0xFC0000090000` | `uj (17), utc` |

## Требования к RTL и текущий статус

- загрузить эти слова и таблицу — образ есть в `besm6_boot_rom.sv` и в
  C#-фикстуре; ROM copy wired в `besm6_soc_complete_top`;
- смонтировать `monsys.9` на unit 24 — в hosted-стенде через media-модель;
- промаршрутизировать `*70` physIo unit 17 на disk 24 — functional hosted path,
  не исторический контроллер;
- поддержать drum unit 14 как scratch-контроллер C# — функциональная dense-модель
  `besm6_media`;
- стартовать с `K=1032`, `H=0` — reset vector есть в ROM и в фикстуре;
- не подменять гостевые обработчики host-сервисами в native-профиле —
  требование остаётся; `besm6_supervisor` реализует native/hosted policy как
  отдельный блок. Native dispatch и guest supervisor return ABI реализованы и
  покрыты directed tests, но native MONSYS job упирается во внешний C# blocker:
  у native reference нет disk 24/drum 17/job-drum media path. Детали и точный
  список необходимых reference changes — `native-monsys-blocker.md`.

Текущий официальный top — `besm6_soc_complete_top`; inventory и статус —
[`soc-blocks.md`](soc-blocks.md). Полный suite на текущем дереве:
**348 ran, 346 OK, 2 skipped, 0 failures/errors**; оба skip — opt-in long
pipeline `.dub`, не missing fixtures.
Hosted MONSYS cold start с пустым барабаном: 76 174 retire-границы, память и
202 символа вывода совпали. Hosted MONSYS с реальным `examples/assem.dub`
job (drum 1 + MONSYS disk): **880 206 retire-границ**, память и 1302 символа
вывода совпали, включая `HELLO, WORLD!`. Это hosted job path, не native OS boot.

## Job на drum 1

`tools/monsys_retire_compare.py` умеет загрузить реальный job и передать RTL
тот же абсолютный drum-образ:

```powershell
python -u -X utf8 tools/monsys_retire_compare.py `
  --output "$env:TEMP\opencode\monsys-assem" `
  --job examples/assem.dub --count 900000 --max-cycles 8000000 --allow-stop
```

Job-режим читает все media из C# fixture: `Disk 24` → `+DISK`, до двух
дополнительных дисков → `+VOLUME1/2` с точными `_ID/_RW`, поддерживаемые
drums → `+DRUM0/1/14/16/17`. Больше двух дополнительных дисков, неизвестный
тип или неподдерживаемый drum unit — явная ошибка, без подмены. `+DRUM*`
пишется с абсолютной базой банка (`@008000` для drum 1), потому что
`$readmemh` трактует `@address` как абсолютный индекс массива.

Для `b-hello` этот режим прошёл первые **200 000** retire-границ с
`MEMORY_OK words=32768`; B-том (`Disk 31`) был подключён через catalog slot 1.
Каталог E57 проброшен через `besm6_soc_monsys_top` и testbench, иначе ASSIGN
B-тома трапал.

## Dhrystone (чистый hosted/diagnostic прогон)

Для `examples/dhrystone-num1-ftn.dub` C# проходит **7 001 020** инструкций
и выдаёт `ALL 18 CONTROL VALUES MATCH`. RTL проходит **7 001 021 retired**
(STOP, `K=0o430`, `H=0`, `A=0`, `R=06`, `C=0o1742`) за **28 631 843 такта**
и содержит ту же итоговую строку в GOST-потоке. Финальная память совпадает с
C#: 32768 слов, **0 отличий**.

Полный STOP подтверждён **без `+DEBUGCONT`**: реальные `*67` watchpoints
переводят выполнение на `K=0o11530`, как в C#. Это hosted/diagnostic fixture
boot, не аппаратная загрузка ОС и не доказательство native MONSYS boot.
`NUMBER=10` на текущем RTL также подтверждён: 7 018 051 retired, 0/32768
отличий памяти и 40 636/40 636 символов вывода. Полный native boot остаётся
следующим gate-ом.
