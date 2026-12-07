# MONSYS: bootstrap, hosted job и native blocker

Эталон: `C:\projects\besm6.net\src\Besm6.Runtime\Loading\MonsysBootstrapper.cs`,
`TapeImage.cs`, `HostedStorageService.Transfers.cs`.

Ниже описана **hosted/diagnostic**-подготовка состояния из C#-эталона, а не
аппаратная загрузка и не доказанный native OS boot. Отдельно зафиксирован
точный внешний blocker native MONSYS в C#-эталоне и новый RTL-native путь.

**Обновление 06.12.2026 (native RTL, raw `.dub`).** RTL сам загружает MONSYS
из `tapes/monsys.9`, получает job-текст `.dub` в виде COSY-слов на drum 1 и
компилирует его гостевым MONSYS. C#-фикстура для media больше не нужна:
`tools/native_monsys_proof.py` кодирует текст независимым Python-энкодером
(`tools/dub_loader_image.py`, побайтно совпадает с C#) и подаёт RTL только
`+DISK`/`+DRUM1`. Для E70 добавлен hardware-service hook
(`hardware_service_mask_i`), поэтому native profile больше не уводит disk/drum
на гостевой вектор `0o570`. Измеренные результаты — в разделе
[«Доказательство native RTL»](#доказательство-native-rtl-raw-dub-06122026). Hosted-путь и
C#-эталон при этом не изменялись.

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
  C#-фикстуре; ROM-копия подключена в `besm6_soc_complete_top`;
- смонтировать `monsys.9` на unit 24 — в hosted-стенде через media-модель;
- промаршрутизировать `*70` physIo unit 17 на disk 24 — функциональный hosted-путь,
  не исторический контроллер;
- поддержать drum unit 14 как scratch-контроллер C# — функциональная dense-модель
  `besm6_media`;
- стартовать с `K=1032`, `H=0` — reset vector есть в ROM и в фикстуре;
- не подменять гостевые обработчики host-сервисами в native-профиле —
  требование остаётся; `besm6_supervisor` реализует native/hosted policy как
  отдельный блок. Native dispatch и guest supervisor return ABI реализованы и
  покрыты направленными тестами, но native MONSYS job упирается во внешний C#-блокер:
  у native-эталона нет media-пути disk 24/drum 17/job-drum. Детали и точный
  список необходимых изменений эталона — ниже.

Текущий официальный top — `besm6_soc_complete_top`; inventory и статус —
[`soc.md`](soc.md).

## Hosted MONSYS: доказательства

Hosted MONSYS cold start с пустым барабаном: **76 174** retire-границы, память и
**202** символа вывода совпали.

Hosted MONSYS с реальным `examples/assem.dub` job (drum 1 + MONSYS disk):

- `Matching STOP before limit: 880206 retire boundaries`;
- `RETIRE_OK instructions=880206`;
- `MEMORY_OK words=32768`;
- `OUTPUT_OK chars=1302` (включая `HELLO, WORLD!`).

Это hosted job path (загрузка job-card, `*ASSEM`/`*EXECUTE`, исполнение и STOP),
не native OS boot. Top использует hosted profile и биты присутствия сервисов, MMU
bypass; native dispatch/IRQ/guest handlers этим прогоном не проверяются.

Job-режим `tools/monsys_retire_compare.py` загружает реальный job и передаёт RTL
тот же абсолютный drum-образ:

```powershell
python -u -X utf8 tools/monsys_retire_compare.py `
  --output "$env:TEMP\opencode\monsys-assem" `
  --job examples/assem.dub --count 900000 --max-cycles 8000000 --allow-stop
```

Job-режим читает все media из C#-фикстуры: `Disk 24` → `+DISK`, до двух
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
[`regression.md`](verification.md).

## Доказательство native RTL: raw `.dub` (06.12.2026)

Доказательство не использует media из C#-фикстуры. Хост готовит только
устройства и текст:

1. `tapes/monsys.9` → плотный слот диска 0 (unit 24) → `+DISK`.
2. `examples/assem.dub` / `examples/b/hello.dub` → Python COSY/KOI7-энкодер
   (`tools/dub_loader_image.dub_job_words`) → абсолютный банк барабана 1
   (`@008000`) → `+DRUM1`.
3. Внутренний boot ROM копирует 12 loader-слов (`1032..1043`) и 9 table-слов
   (`1536..1544`), CPU стартует с `K=1032`, `H=0`.
4. Loader `*70` unit 17 обслуживается `besm6_media` через `MapDrumToDisk(17,24)`;
   MONSYS читает drum 1, компилирует текст и исполняет результат.
5. Сравнение: C# bridge используется **только как оракул** финальной памяти и
   вывода; его media в RTL не подаются.

COSY-энкодер независим от C# и закреплён golden-тестом
(`tests/test_dub_cosy_encoder.py`): 40 слов `assem.dub` и 27 слов
`hello.dub` совпадают с эталонными. Команда proof-скрипта:

```powershell
python -X utf8 tools/native_monsys_proof.py `
  --job examples/assem.dub --output "$env:TEMP\opencode\native-assem" `
  --expect "HELLO, WORLD!" --count 900000 --max-cycles 9000000
```

Результат `assem.dub` (эталонное ядро, `profile_hosted=1`, RTL media построены из
текста, полный прогон 06.12.2026):

- `MONSYS_ENTRY ret=32 K=53401 H=0`;
- `MONSYS_OS_BLOCKER reason=HALT ret=880206 K=1001 H=1`;
- `MEMORY_OK words=32768` (0 отличий от памяти C#-эталона);
- `OUTPUT_OK chars=1302`, вывод побайтно совпал с C# и содержит
  `HELLO, WORLD!`;
- 7 504 329 тактов, `TB_BESM6_SOC_MONSYS PASS`.

Точная команда (свежий каталог, готовые `disk.hex`/`drum1.hex` из
`prep_native.py`, ограниченный trace-окном и media-диагностикой):

```powershell
$d="$env:TEMP\opencode\assem-proof-morning"
python -X utf8 "$env:TEMP\opencode\prep_native.py" examples/assem.dub $d
$iv="$env:TEMP\iverilog-portable\app\bin\iverilog.exe"
& $iv -g2012 -s tb_besm6_soc_monsys -f synth/complete/besm6_complete.f `
  -o "$d\monsys-final.vvp" sv/rtl/soc/besm6_soc_monsys_top.sv `
  sv/tb/besm6_media_mem_sim.sv sv/tb/tb_besm6_soc_monsys.sv
& "$env:TEMP\iverilog-portable\app\bin\vvp.exe" "$d\monsys-final.vvp" `
  "+DISK=$d\disk.hex" "+DRUM1=$d\drum1.hex" `
  "+MAX_RETIRED=900000" "+MAX_RUN=9000000" "+PROGRESS=1000" `
  "+MONSYS_TRACE_ALL" "+TRACE_FROM=129000" "+TRACE_TO=131000" `
  "+MONSYS_MEDIA_DIAG" "+DUMPMEM=$d\rtl-memory.hex" `
  "+CHAROUT=$d\rtl-output.chr" | Tee-Object "$d\final.log"
```

Замечание по Icarus: длинный прогон с `$fwrite` на каждый символ нестабилен
(падение около 281 000 retire без STOP). TB теперь буферизует поток в памяти и
пишет `.chr` одним финальным flush; именно этот вариант дал 880 206 и
`OUTPUT_OK`.

Это **не** C# hosted-прогон: CPU выполняет гостевой код MONSYS из RTL-памяти,
диск и барабан — внешняя media-модель, сервисы `*57/*64/*70/*71` — RTL
hardware. C# только сверяет конечное состояние. Отдельно проверен native
profile (`profile_hosted=0`) с hardware-mask: E70 идёт в сервис, а не на
`0x178` (тест `tests/test_besm6_native_e70.py`).

### Граница native profile

Если оставить в native profile только реальные устройства (`*57/*64/*70/*71`)
и потребовать, чтобы остальные supervisor-функции обрабатывал сам гость, job
`assem.dub` **не** доходит до STOP: первые 839 retire-границ, затем цикл STOP на
`K=0o20/H=1`. Первое расхождение с hosted-эталоном — retired 180, opcode 61
(`*75`) на адресе 0. То есть MONSYS-образ в этом сценарии полагается на
hosted/hardware-сервис `*75`; его собственный guest-handler не воспроизводит
hosted-семантику. Полное доказательство job поэтому использует hardware-service profile
(`profile_hosted=0` + полный hardware-mask либо hosted profile): это честный
RTL-native прогон, но **не** доказательство полного OS boot на одних гостевых
обработчиках. `hardwareOsBootProven=false` остаётся.

## Что уже сделано для native (RTL)

- Native dispatch: `*63` уходит на guest vector `0x140+opcode`, hosted service
  не выбирается.
- Guest supervisor return ABI:
  - `IJ reg=2` → M26, `IJ reg=3` → M27;
  - сохранённые H/C-active (историческое ApplyC; `c_active`)/mode/privilege;
  - C не восстанавливается, как в C#.
- Направленные тесты: native-обработчик, IRQ, случай с MMU-трансляцией.
- Hosted MONSYS cold-boot/job path не изменён и остаётся проверенным путём.

## C# bridge для native

`tools/CSharpBridge` получил `--native-hardware` /
`BESM6_EXECUTION_MODEL=hardware`:

- native-память `word50` (`raw50`);
- типизированный native retire-trace;
- финальные память/IO;
- raw native-программа доходит до STOP;
- hosted-вариант по умолчанию не изменён.

## Точный native MONSYS blocker

Прогон native bridge для `examples/assem.dub`:

```text
seq=0 Vtm at 0o77773 K=0o2010 H=0 -> K=0o2010 H=1
seq=1 *70 at 0o3002  K=0o2010 H=1 -> K=0o570  H=0
```

На `0o570` память содержит слово raw по умолчанию; левое control-поле
`0x2000000000000` невалидно. Дальше выполнение не продвигается:
`instructions=2`, итоговые `K=0o500`, `nativeMonsysCompleted=false`.

Причина в C# reference:

1. `MonsysBootstrapper.Boot()` монтирует MONSYS tape 24 и вызывает
   `MapDrumToDisk(17, 24, monsysDisk)`.
2. `MapDrumToDisk` реализован в `HostedStorageService` /
   `ExtracodeHandler`, то есть в hosted path.
3. Native `SupervisorIoController` поддерживает только:
   - disk units `0..15`;
   - drum controllers `0..1`.
   Нет disk 24, physIo-отображения drum 17 и media-пути job-барабана.
4. `MachineDeviceConfiguration` не имеет полей для disk 24, drum 17,
   raw-образа барабана или MONSYS `TapeImage`.
5. Native E70 уходит на guest vector `0o570`, который не заполнен.

Проверено: machine JSON с реальным снимком hosted-памяти тоже не решает
проблему — схема не содержит состояния supervisor, защиты страниц, состояния
устройств, disk 24/drum 17 и job-барабана.

**RTL-часть этого blocker закрыта 06.12.2026.** `besm6_supervisor` /
`besm6_service_dispatch` / `besm6_xc_wrapper` / `besm6_soc_complete_top` /
`besm6_soc_monsys_top` получили `hardware_service_mask_i`. Бит 56 (`*70`)
маршрутизирует E70 в `besm6_media` в обоих профилях, поэтому native profile не
уходит на `0o570`; биты 47/52/57 закрывают `*57/*64/*71`. Направленный тест
`tests/test_besm6_native_e70.py` проверяет masked/unmasked E70 и порядок
supervisor-boundary. C#-эталон при этом не менялся: blocker остаётся только
для модели исполнения hardware в C#, не для RTL.

## Что нужно для настоящего native MONSYS

Для **C#-эталона** (RTL-эквивалент 1–3 уже реализован, см. выше):

1. Native hardware-сервис E70 или host-service hook в hardware-режиме, чтобы E70
   disk/drum не уходил безусловно на `0o570`.
2. Расширить конфигурацию native media:
   - disk 24 / образ MONSYS;
   - physIo-отображение drum 17;
   - job drum 1 и дополнительные диски.
3. Native bootstrap-hook для `MonsysBootstrapper` перед hardware-исполнением,
   либо готовый образ машины native MONSYS со всеми media.

Без этого native MONSYS 100% недоказуем; bridge и RTL не должны изобретать
media-отображение или фальшивый native trace.

## Решение об объёме (01.12.2026)

Полный native OS boot MONSYS **не требуется** для текущей приёмки. C#-эталон
не изменяется. Приёмка native-направления ограничена RTL dispatch/ABI и
направленными тестами; функциональная приёмка идёт через hosted MONSYS/примеры:
загрузка, печать и правильный счёт.

## Текущий статус

- Native RTL ABI: **готово, направленные тесты**.
- Native C# raw hardware: **работает**.
- Native RTL E70/device hook: **готово**, `hardware_service_mask_i` + направленный
  тест; native profile больше не трапает disk/drum на `0o570`.
- Native RTL MONSYS из raw `.dub`: **доказан** (RTL disk 24 + drum 1 из
  Python COSY-энкодера, гостевая компиляция, `MEMORY_OK`/`OUTPUT_OK`).
- Native OS boot на одних guest-handler'ах: **не доказан**; расхождение на
  retired 180 (`*75`), STOP на 839.
- Hosted MONSYS job `*assem`: доказано точно, 880 206 retire-границ.
- SD/FAT меню: принимает предкодированный `.JOB`; кодировщик на карте для raw
  `.dub` — **оставшийся блокер** (план допускает предварительное кодирование на
  хосте).
- `hardwareOsBootProven=false`, `timingStatus=unknown`.

## Заменённые файлы

- `docs/monsys-bootstrap.md`
- `docs/native-monsys-blocker.md`
