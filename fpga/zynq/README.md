# БЭСМ-6 на Zynq-7020 (`fpga/zynq`)

PL исполняет CPU/SoC БЭСМ-6 и основную память; PS (ARM) владеет SD/FAT,
хранилищем образов media, файловым каталогом и политикой подкачки страниц.  Этот
профиль построен на общем параметризуемом слое, слитом из main, и добавляет
только специфичные для Zynq части (окно основной памяти PS, AXI-Lite
control/catalog/mailbox и мост media-store).

## Статус и отсутствие заявок

- **Только статические проверки.**  Slang, Icarus и Yosys читают/выполняют
  elaboration PL-топа; функциональный smoke-прогон работает с AXI-моделью
  стороны PS.
- **Нет прогона Vivado/Petalinux, нет реализации, bitstream, закрытия тайминга,
  заявки на fmax/утилизацию.**  В этом репозитории нет платы Zynq или SD-карты.
- Код SD/FAT и swap в `ps/` — скелет, а не проверенный на железе сервис.
- Поведение по умолчанию 32K direct при `PAGED_MMU=0` — это значение по
  умолчанию общего SoC; общий RTL побайтно идентичен master.  Поэтому
  каноническая регрессия 13/13 hosted `.dub` не меняется этим каталогом (только
  добавляемые файлы и опциональные параметры).

## Профили памяти (три конфигурации)

| Профиль | `MEM_WORDS` | `PHYS_ADDR_W` | Backend | Примечания |
|---|---:|---:|---|---|
| 32K слов (по умолчанию) | 32768 | 15 | `besm6_mem_bsram` | массив 1.5 Mb; исторический direct-путь |
| 64K слов | 65536 | 16 | `besm6_mem_bsram` | массив 3.0 Mb; ~61% BRAM 7020 на бумаге |
| 128K слов | 131072 | 17 | `besm6_mem_extsram` | 6.29 Mb > 4.9 Mb BRAM; внешняя 48-битная SRAM |

У 7020 около **4.9 Mb** BRAM.  128K × 48 — это **6.29 Mb**, поэтому не может
быть on-chip; этот профиль задействует общий набор пинов внешней SRAM.
Альтернатива — backend на PS DDR (в общем слое есть также `besm6_mem_ddr3` для
платы Gowin; на Zynq PS мог бы обслуживать более широкое окно вместо внешней
SRAM).  Сборочные скрипты выбирают backend через `EXTERNAL_SRAM`.

Виртуальный адрес CPU остаётся 15-битным.  Карта страниц MMU составляет более
широкий физический адрес (`sys_addr`/`paddr`); при включённом bypass MMU
(значение по умолчанию после сброса) адресуется только нижнее окно 32K, что
сохраняет историческое поведение.

## Paging (опционально)

`PAGED_MMU=0` (по умолчанию) использует историческую пару `besm6_mmu`.
`PAGED_MMU=1` дважды выбирает `besm6_mmu_paged` с доступом к CSR PTE/RP/RZ со
стороны PS:

- PTE: 16 бит, 5-битный индекс виртуальной страницы; `{present, modified,
  referenced, supervisor, x, w, r, ppn[PPN_W-1:0]}`, `PPN_W = 5/6/7`.
- RP0..RP7: четыре номера физических страниц на группу (импорт RP записывает
  только PPN).
- RZ0..RZ3: восемь битов защиты операндов на группу.
- Причины fault: not-present, protection, supervisor, ROM-write, bad access.
- Общий топ OR-объединяет readback PTE fetch/data и защёлкивает причину/адрес
  fault; PS читает `SWAP_STATUS` и обслуживает swap.

Paging включается очисткой `MMU_CTRL[0]` (bypass) и установкой `PAGED_CTRL[0]`;
`assignment_blocked`/`protection_blocked` — биты 0/1 M17.  Значения после
сброса — direct/без paging.

Геометрия swap E70 (политика PS, `docs/paging-swap.md`):

- страница = 1024 слова = **12 SD-секторов** (6144 B);
- сектор = 256 слов = **3 SD-сектора** (1536 B);
- записывать обратно только когда установлен бит `modified` в PTE, затем
  очищать его;
- загрузить страницу, установить `present=1`, очистить doorbell swap.

## Файлы

```
fpga/zynq/
  besm6_zynq.f                 synthesizable file list (shared RTL + Zynq)
  run_slang_check.ps1          structural elaboration, per profile
  run_iverilog_elab.ps1        Icarus parse/elaboration, per profile
  run_yosys_check.ps1          Yosys read_slang + hierarchy (+ submodule check)
  run_smoke.ps1                functional smoke with PS AXI model
  zynq7020.xdc                 board-agnostic clock/reset constraints
  bd/zynq7020_bd.tcl           Vivado block-design recipe (not run here)
  rtl/besm6_zynq_top.sv        Zynq PL top
  rtl/besm6_zynq_mem.sv        PS/CPU arbiter over shared memory backend
  rtl/besm6_zynq_axil_ctrl.sv  PS control/catalog/mailbox/PTE/swap registers
  rtl/besm6_zynq_media_axi.sv  media store AXI4-Lite master to PS DDR
  sim/besm6_zynq_media_stub.sv PS-side AXI media model (simulation only)
  sim/tb_besm6_zynq_smoke.sv   directed smoke test
  ps/besm6_ps_media.c          ARM media/swap skeleton
  ps/README.md                 PS/PL contract, register map, SD/FAT layout
```

## Переиспользуемое и специфичное для Zynq

Переиспользуется из общего слоя (без дублирования):

- `besm6_soc_complete_top` с `MEM_WORDS`, `PHYS_ADDR_W`, `PAGED_MMU`;
- `besm6_mmu` (`PADDR_W`) и `besm6_mmu_paged` (fault'ы, RP/RZ, OR-объединение
  PTE, защёлка fault, `paging_enable_i`/`mmu_bypass_i`);
- `besm6_mem_controller` (`ADDR_W`) и однопортовые backend'ы памяти
  `besm6_mem_bsram` / `besm6_mem_extsram`;
- (доступны, не выбраны) `besm6_media_sd_store` и `besm6_sd_spi`: выбранное
  разделение передаёт владение SD/FAT ARM, поэтому PL-контроллер media
  использует окно PS DDR через `besm6_zynq_media_axi`.  Будущий сборочный
  переключатель сможет инстанцировать PL SD store и вывести пины SD ценой
  переноса политики FAT/кэша в PL.

Специфично для Zynq:

- второй word-порт/арбитр PS над общим backend'ом памяти;
- блок регистров AXI4-Lite control/catalog/mailbox/PTE/swap;
- AXI4-Lite master media-store с зарезервированной базой DDR;
- скелет C для PS и рецепт block-design/XDC.

## Интерфейс PS/PL

Управление: PS `M_AXI_GP0` → AXI4-Lite slave по `0x43C00000` (4 KiB).  Полная
карта полей — в `rtl/besm6_zynq_axil_ctrl.sv` и `ps/README.md`.  Основное:

- `SYS_CTRL`/`SYS_STATUS`, загрузочный страп, `RETIRED`/`CPU_KH`/`CPU_A`;
- выходной FIFO на 16 байт (`CHAR_DATA`/`CHAR_STATUS`);
- почтовый ящик `FILE_*` (media удерживает `file_req_o` до `file_ack_i`);
- слоты каталога томов 0..3 (`ID_LO/ID_HI/FLAGS/ZONES`);
- `MEDIA_CFG`/`TAPE_ID`/`APPLY`, окно `MEDIA_ADDR`/`DATA`;
- окно `MEM_ADDR`/`DATA` в основную память PL;
- `PAGED_CTRL`, PTE, RP/RZ, регистры `SWAP_*`.

Media: PL `m_axi_media` — AXI4-Lite, данные 64 бита, адрес 32 бита.  Одно
48-битное слово на beat: `byte = MEDIA_AXI_BASE + (word << 3)`, `wstrb=8'h3F`.
Block design использует конвертер AXI4-Lite→AXI3 в `S_AXI_HP0`; зарезервируйте
область DDR через `memmap=16M$0x1F000000` (Linux) или секцию линкера
bare-metal.  ARM должен использовать некэшируемое/когерентное отображение
(UIO/`dma_alloc_coherent` или явное обслуживание кэша).

## Карта адресов

| Область | Адрес | Размер | Владелец |
|---|---|---:|---|
| PL control/catalog/mailbox | `0x43C00000` | 4 KiB | PS AXI4-Lite master |
| Окно DDR образов media | `0x1F000000` | 16 MiB | PL `m_axi_media` ↔ PS DDR |
| основная память PL | внутренняя | 32/64/128K × 48 | PL |
| Карта слов media | слово `0..1 966 079` | 15.7 MiB в 8-байтных слотах | PL ↔ PS |

Карта слов media (совпадает с `besm6_media`): `unit*32768 + word` для барабанов
0..23; диски по `0xC0000 + slot*294912 + zone*1024 + word`; затем клон physIo.

## Раскладка SD/FAT (кратко)

- Образы SD: **6 байт/слово**, порядок слов big-endian.
- Окно DDR PL: **8 байт/слово** (один beat AXI, младшие 48 бит значимы).
- страница = 1024 слова = 6144 B = 12 SD-секторов;
- сектор = 256 слов = 1536 B = 3 SD-сектора;
- дисковый том = 288 зон × 1024 слова;
- барабаны = 24 × 32768 слов; диски = 3 слота каталога + клон physIo.
Раскладку каталогов и карту полей PTE см. в `ps/README.md`.

## Процесс загрузки

1. PL конфигурируется (загрузка bitstream — это процесс на плате; здесь его
   нет).
2. PS записывает каталог томов и `MEDIA_CFG`, при необходимости предзагружает
   образы media с SD в окно DDR.
3. PS выбирает direct- или paged-режим:
   - direct (по умолчанию): `MMU_CTRL[0]=1`, `PAGED_CTRL[0]=0`;
   - paged: запрограммировать PTE/RP/RZ, затем очистить `MMU_CTRL[0]` и
     установить `PAGED_CTRL[0]=1`.
4. PS освобождает CPU (`BOOT_K`/`BOOT_H`/`BOOT_LOAD`) или даёт отработать
   cold-boot ROM в PL.
5. PS опрашивает `SYS_STATUS`/`pl_irq`, вычитывает символы, обслуживает
   doorbell'ы `FILE_*` и `SWAP_*` и следит за `RETIRED`/halt.

## Команды сборки / проверки

Скрипты подключают `C:\tools\b6-toolchain\env.ps1`, если он есть.

```powershell
# Structural elaboration (all three memory profiles; add -Paged for paging)
pwsh -NoProfile -File fpga/zynq/run_slang_check.ps1 -Profile 32k
pwsh -NoProfile -File fpga/zynq/run_slang_check.ps1 -Profile 64k  -Paged
pwsh -NoProfile -File fpga/zynq/run_slang_check.ps1 -Profile 128k -Paged

# Icarus parse/elaboration
pwsh -NoProfile -File fpga/zynq/run_iverilog_elab.ps1 -Profile 32k

# Yosys read_slang + hierarchy (+ submodule check -assert)
pwsh -NoProfile -File fpga/zynq/run_yosys_check.ps1 -Profile 32k

# Functional smoke (32K BRAM, 64K BRAM, 128K external-SRAM model)
pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 32k
pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 64k
pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 128k
pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 32k -Paged
```

Эквивалентные ручные переключатели параметров:

- Slang/Yosys: `-G MEM_WORDS=... -G PHYS_ADDR_W=... -G EXTERNAL_SRAM=... -G PAGED_MMU=...`
- Топ Icarus: `-Pbesm6_zynq_top.MEM_WORDS=...` и т.д.
- Макросы smoke-теста: `-DBESM6_SMOKE_64K`, `-DBESM6_SMOKE_128K`,
  `-DBESM6_SMOKE_PAGED`.

## Свидетельства проверки (это дерево)

Команды выполнялись с локальным тулчейном (Yosys 0.71/slang 12.1, Icarus 14).

- Slang: `besm6_zynq_top` 0 ошибок / 0 предупреждений для 32K direct, 32K
  paged, 64K paged, 128K paged external.
- Icarus: `besm6_zynq_top` парсится/выполняет elaboration для 32K, 64K, 128K
  (и paged).
- Yosys: `read_slang` + `hierarchy -check` PASS для 32K direct, 64K paged,
  128K paged; `check -assert` PASS на `besm6_zynq_axil_ctrl` и
  `besm6_zynq_media_axi`.  Предупреждения — существовавшие ранее замечания об
  асинхронной загрузке в `besm6_media`/`besm6_mem_bsram`, а не новые ошибки.
- Smoke: PASS для 32K, 64K, 128K (модель внешней SRAM) и для 32K/128K paged.
  Каждый direct-прогон предзагружает hello.mem через окно памяти PS,
  загружается напрямую при K=0o1000, проверяет выходной поток `2D 42 FE`,
  K=0o1001/H=1, retired=2, A=0, круговой обмен словом media и readback
  каталога.  Затем paged-прогон очищает CPU, отображает виртуальную страницу 0
  на физическую 2, предзагружает hello по транслированному физическому адресу
  0xA00, загружается по виртуальному K=0o1000 и требует того же состояния
  вывода/retire плюс установленных `present`/`referenced` в PTE.  Это упражняет
  общий `besm6_mmu_paged` в топе Zynq, а не только автономный тест MMU.

Локальные unit-тесты пути по умолчанию, выполненные на этом дереве:

```text
python -m unittest tests.test_besm6_mmu_paged tests.test_besm6_soc_complete \
                   tests.test_besm6_bus tests.test_besm6_a200t
Ran 24 tests ... OK
python -m unittest tests.test_besm6_rtl
Ran 12 tests ... OK
```

Полный прогон hosted golden `.dub` 13/13 в этом рабочем дереве не повторяется:
ему нужны C#-мост и долгие симуляции.  Общий RTL в `sv/rtl/` **побайтно
идентичен master** (`git diff master -- sv/rtl` пуст); этот профиль добавляет
только файлы `fpga/zynq/` и опциональные параметры, поэтому путь 32K direct по
умолчанию не меняется.  Ограниченная попытка одного job'а `hello.dub` упёрлась в
наложенный лимит 2M тактов (а не в расхождение состояния/вывода) и не
используется как свидетельство регрессии.

Mapped-синтез, тайминг, pinout, bitstream или аппаратная загрузка не заявляются.
