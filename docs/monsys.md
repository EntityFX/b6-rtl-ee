# MONSYS: bootstrap, hosted job и native blocker

Эталон: `C:\projects\besm6.net\src\Besm6.Runtime\Loading\MonsysBootstrapper.cs`,
`TapeImage.cs`, `HostedStorageService.Transfers.cs`.

Ниже описана **hosted/diagnostic**-подготовка состояния из C#-эталона, а не
аппаратная загрузка и не доказанный native boot. Отдельно зафиксирован точный
внешний blocker native MONSYS — это ограничение C# reference, а не недоказанный
RTL-баг. Общий статус: hosted job path proven, native OS boot не доказан.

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
  список необходимых reference changes — ниже.

Текущий официальный top — `besm6_soc_complete_top`; inventory и статус —
[`soc.md`](soc.md).

## Hosted MONSYS evidence

Hosted MONSYS cold start с пустым барабаном: **76 174** retire-границы, память и
**202** символа вывода совпали.

Hosted MONSYS с реальным `examples/assem.dub` job (drum 1 + MONSYS disk):

- `Matching STOP before limit: 880206 retire boundaries`;
- `RETIRE_OK instructions=880206`;
- `MEMORY_OK words=32768`;
- `OUTPUT_OK chars=1302` (включая `HELLO, WORLD!`).

Это hosted job path (загрузка job-card, `*ASSEM`/`*EXECUTE`, исполнение и STOP),
не native OS boot. Top использует hosted profile и service-present bits, MMU
bypass; native dispatch/IRQ/guest handlers этим прогоном не проверяются.

Job-режим `tools/monsys_retire_compare.py` загружает реальный job и передаёт RTL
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

Dhrystone-результаты, ранее входившие в bootstrap-документ, сведены в
[`regression.md`](regression.md).

## Что уже сделано для native (RTL)

- Native dispatch: `*63` уходит на guest vector `0x140+opcode`, hosted service
  не выбирается.
- Guest supervisor return ABI:
  - `IJ reg=2` → M26, `IJ reg=3` → M27;
  - saved H/C-active (историческое ApplyC; `c_active`)/mode/privilege;
  - C не восстанавливается, как в C#.
- Directed tests: native handler, IRQ, MMU-translated case.
- Hosted MONSYS cold-boot/job path не изменён и остаётся proven path.

## C# bridge для native

`tools/CSharpBridge` получил `--native-hardware` /
`BESM6_EXECUTION_MODEL=hardware`:

- native `word50` memory (`raw50`);
- typed native retire trace;
- final memory/IO;
- raw native program доходит до STOP;
- hosted default не изменён.

## Точный native MONSYS blocker

Native bridge run для `examples/assem.dub`:

```text
seq=0 Vtm at 0o77773 K=0o2010 H=0 -> K=0o2010 H=1
seq=1 *70 at 0o3002  K=0o2010 H=1 -> K=0o570  H=0
```

На `0o570` память содержит default raw word; левое control-поле
`0x2000000000000` невалидно. Дальше выполнение не продвигается:
`instructions=2`, final `K=0o500`, `nativeMonsysCompleted=false`.

Причина в C# reference:

1. `MonsysBootstrapper.Boot()` монтирует MONSYS tape 24 и вызывает
   `MapDrumToDisk(17, 24, monsysDisk)`.
2. `MapDrumToDisk` реализован в `HostedStorageService` /
   `ExtracodeHandler`, то есть в hosted path.
3. Native `SupervisorIoController` поддерживает только:
   - disk units `0..15`;
   - drum controllers `0..1`.
   Нет disk 24, drum 17 physIo mapping и job-drum media path.
4. `MachineDeviceConfiguration` не имеет полей для disk 24, drum 17,
   raw drum image или MONSYS `TapeImage`.
5. Native E70 уходит на guest vector `0o570`, который не заполнен.

Проверено: machine JSON с реальной hosted-memory snapshot тоже не решает
проблему — схема не содержит supervisor state, page protection, device state,
disk 24/drum 17 и job-drum.

## Что нужно для настоящего native MONSYS

Это изменения **C# reference**, не RTL:

1. Native hardware E70 service или hardware-mode host-service hook, чтобы E70
   disk/drum не уходил безусловно на `0o570`.
2. Расширить native media config:
   - disk 24 / MONSYS image;
   - drum 17 physIo mapping;
   - job drum 1 и дополнительные диски.
3. Native bootstrap hook для `MonsysBootstrapper` перед hardware execution,
   либо готовый native MONSYS machine image со всеми media.

Без этого native MONSYS 100% недоказуем; bridge и RTL не должны изобретать
media mapping или фальшивый native trace.

## Scope decision (01.12.2026)

Full native MONSYS OS boot **не требуется** для текущей приёмки. C# reference
не изменяется. Acceptance native-направления ограничен RTL dispatch/ABI и
directed tests; functional acceptance идёт через hosted MONSYS/примеры:
загрузка, печать и правильный счёт.

## Текущий статус

- Native RTL ABI: **done, directed tests**.
- Native C# raw hardware: **works**.
- Native MONSYS job: **blocked at reference media/bootstrap path**.
- Native OS boot: **not proven**.
- Hosted MONSYS `*assem` job: proven exact, 880 206 retire boundaries.
- `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Заменённые файлы

- `docs/monsys-bootstrap.md`
- `docs/native-monsys-blocker.md`
