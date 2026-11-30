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
9 table-слов и выдаёт reset vector `K=1032, H=0`; на HEAD `0fbdab3` его
read-overlay подключён в первый SoC-срез `besm6_soc_top`. Copy loader при этом
не управляется и слова в SRAM не копирует, поэтому ROM-overlay не превращает
описанный прогон в cold/native boot.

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
  C#-фикстуре; read-overlay wired в `besm6_soc_top`, но copy/cold boot не
  доказан;
- смонтировать `monsys.9` на unit 24 — в hosted-стенде через media-модель;
- промаршрутизировать `*70` physIo unit 17 на disk 24 — functional hosted path,
  не исторический контроллер;
- поддержать drum unit 14 как scratch-контроллер C# — функциональная dense-модель
  `besm6_media`;
- стартовать с `K=1032`, `H=0` — reset vector есть в ROM и в фикстуре;
- не подменять гостевые обработчики host-сервисами в native-профиле —
  требование остаётся; `besm6_supervisor` реализует native/hosted policy как
  отдельный блок, но native-профиль не запущен и не проверен в SoC.

CPU+bus+memory controller+ROM overlay собраны в первый SoC-срез и проходят
короткие фикстуры; MMU, IRQ-controller, DRAM, UART/timer, bridge и hosted-тайлы
в него не включены. Остальные блоки проверены unit/directed-тестами; инвентарь
— в [`soc-blocks.md`](soc-blocks.md). Baseline HEAD `0fbdab3`: **80 tests OK,
2 skipped**; directed-тест native IRQ entry/return in progress и в baseline не
входит. Интегрированного MONSYS boot нет.

## Dhrystone (исторический hosted/diagnostic результат)

Для `examples/dhrystone-num1-ftn.dub` C# проходит **7 001 020** инструкций
и выдаёт `ALL 18 CONTROL VALUES MATCH`. RTL проходит **7 001 021 retired**
(STOP, `K=0o430`, `A=0`, `C=0o1742`) и содержит ту же итоговую строку в
GOST-потоке. Финальная память совпадает с C#: 32768 слов, 0 отличий.

Этот STOP исторически получен с диагностическим **`+DEBUGCONT`** в
`besm6_machine_tb.sv`: plusarg тестбенча, не RTL-логика и не normal/native boot.
Реальные `*67`/E67 watchpoints реализованы в `besm6_core` и `besm6_xc_wrapper`
и unit-тестированы. Полный 7M-прогон **без `+DEBUGCONT`** — pending/in progress;
поэтому цифры выше — функциональная проверка hosted/diagnostic-контура, а не
аппаратная загрузка ОС и не доказательство native MONSYS boot.
