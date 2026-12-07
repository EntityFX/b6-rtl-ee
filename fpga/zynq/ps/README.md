# Media-сервис PS (ARM) — профиль Zynq-7020 БЭСМ-6

ARM владеет SD/FAT, хранилищем образов media, файловым каталогом и политикой
подкачки страниц.  PL выводит блок регистров AXI4-Lite control/catalog/mailbox
(`besm6_zynq_axil_ctrl.sv`) и AXI4-Lite master media-store
(`besm6_zynq_media_axi.sv`).  Этот каталог содержит скелет стороны PS:

- `besm6_ps_media.c` — скелет демона bring-up (`/dev/mem` mmap, каталог,
  файловый почтовый ящик, помощники swap страниц/секторов, placeholders
  файлового ввода-вывода SD/FAT);
- эта заметка — контракт, раскладка SD и отсутствие заявок.

C-файл намеренно не является production-демоном.  В нём нет библиотеки FAT или
аллокатора когерентного DMA; это зависимости платы/BSP.

## Интерфейс PS/PL

### Плоскость управления (master PS → slave AXI4-Lite PL)

Базовый адрес из block design: `0x43C00000`, 4 KiB.

| Смещение | Имя | Доступ | Значение |
|---|---|---|---|
| 0x000 | SYS_CTRL | RW | [0] clear, [1] boot_enable, [2] privileged |
| 0x008 | SYS_STATUS | RO | boot/halt/trap, file-pending, doorbell команд, состояние символьного FIFO, heartbeat |
| 0x010 | IRQ_MASK | RW | 8-битная маска IRQ SoC |
| 0x018 | IRQ_STATUS | RO | pending/index/valid |
| 0x020 | RETIRED | RO | счётчик retired-инструкций |
| 0x028 | CPU_KH | RO | `{H, K[14:0]}` |
| 0x030 | CPU_A | RO | аккумулятор |
| 0x038/0x040/0x048 | BOOT_K / BOOT_H / BOOT_LOAD | RW/W1P | страп загрузки с прямым входом |
| 0x050 | CHAR_DATA | RO | голова выходного FIFO на 16 байт; чтение выталкивает |
| 0x058 | CHAR_STATUS | RO | count[4:0], empty, full, overflow |
| 0x068 | CMD_DOORBELL | W1C | [0] clear, [1] test; выставляется на E57/E70/E71 |
| 0x070 | CMD_STATUS | RO | последний `{vector,service,opcode,ea}` |
| 0x0A0 | MMU_CTRL | RW | [0] bypass, [1] supervisor, [2] rom_en, окно страниц ROM |
| 0x0A8/0x0B0/0x0B8 | MEDIA_CFG / TAPE_ID / APPLY | RW | конфигурация media E57 |
| 0x0C0/0x0C8/0x0D0 | MEDIA_ADDR / DATA / AUTOINC | RW | окно PS в media DDR |
| 0x0D8/0x0E0/0x0E8 | MEM_ADDR / DATA / AUTOINC | RW | окно PS в основную память PL |
| 0x0F0..0x118 | FILE_* | mixed | почтовый ящик файлового каталога E57 |
| 0x140 | PAGED_CTRL | RW | paging_enable / assignment_blocked / protection_blocked |
| 0x148..0x158 | PTE_ADDR / PTE_DATA / PTE_APPLY | RW | 16-битный CSR PTE |
| 0x160..0x170 | RP_GROUP / RP_DATA / RP_APPLY | RW | импорт RP0..RP7 (4 PPN на группу) |
| 0x178..0x188 | RZ_GROUP / RZ_DATA / RZ_APPLY | RW | импорт RZ0..RZ3 (8 битов защиты/группу) |
| 0x190 | SWAP_DOORBELL | W1C | doorbell fault/swap |
| 0x198 | SWAP_STATUS | RO | причина/vaddr fault, статус PTE, doorbell |
| 0x1A0..0x1A8 | SWAP_CMD / SWAP_PAGE | RW | снимок команды swap, принадлежащий PS |
| 0x200 + 0x20×slot | VOL_* | RW | ID/present/writable/zones каталога (слот 0..3) |

Полная карта на уровне полей — в комментарии заголовка
`../rtl/besm6_zynq_axil_ctrl.sv`.

### Плоскость media (master PL → DDR PS)

`m_axi_media` — AXI4-Lite master, данные 64 бита, адрес 32 бита.  Каждое
48-битное слово media — один 64-битный beat:

```
byte address = MEDIA_AXI_BASE + (word_addr << 3)
wstrb        = 8'h3F
```

`MEDIA_AXI_BASE` — параметр топа и должен совпадать с зарезервированной
областью DDR (например, `0x1F000000`, 16 MiB).  Block design вставляет
конвертер протокола AXI4-Lite→AXI3 в `S_AXI_HP0`; см. `../bd/zynq7020_bd.tcl`.

PL-контроллер media (`besm6_media`) сохраняет семантику E57/E70/E71; PS
поставляет слова-подложку и каталог.  PS также может предзагружать/выгружать
store через `MEDIA_ADDR`/`MEDIA_DATA`.

## Раскладка SD/FAT

Геометрия, совместимая с C#/media (см. `docs/paging-swap.md`):

| Единица | Размер | Байты |
|---|---|---|
| слово | 48 бит | 6 B упаковано на SD |
| сектор E70 | 256 слов | 1536 B = 3 × 512-B SD-сектора |
| страница | 1024 слова | 6144 B = 12 × 512-B SD-секторов |
| дисковая зона | 1024 слова | одна страница |
| дисковый том | 288 зон | 288 страниц = 1 769 472 B |

- Образы SD/FAT — **6 байт/слово**, порядок слов big-endian (функции скелета
  `sd_read_words`/`sd_write_words` показывают преобразование).
- Окно DDR PL использует **8 байт/слово** (один beat AXI) и little-endian
  хранение в 64-битном слоте; младшие 48 бит — слово БЭСМ-6.
- Барабаны: 24 × 32768 слов.  Диски: 3 слота каталога + один клон physIo,
  каждый 288 × 1024 слова.
- Карта слов media (совпадает с `besm6_media`):
  `drum_unit*32768 + word` для юнитов 0..23; затем
  `0xC0000 + slot*294912 + zone*1024 + word`; затем клон physIo.

Предлагаемая раскладка каталогов FAT (скелет C оставляет имена в таблице):

```
/besm6/
  catalog.txt          slot, tape-id, present, writable, zones
  drum000.bin .. drum023.bin
  disk000.bin .. disk003.bin   (slot 0..2 + physIo)
  swap/pageNNNN.bin           (optional swap file)
```

## Подкачка страниц (E70)

- страница = 1024 слова = **12 SD-секторов**; сектор = 256 слов =
  **3 SD-сектора**.
- При page fault (`SWAP_STATUS[0]`, причина 1 = not-present, 2 = protection,
  3 = supervisor, 4 = ROM write) PS:
  1. читает PTE (present/modified/referenced);
  2. если `modified` и политика write-back это предписывает, записывает
     страницу на SD и очищает `modified` (запись PTE);
  3. загружает нужную страницу с SD и устанавливает `present=1`;
  4. очищает `SWAP_DOORBELL`.
- PL никогда не выдумывает страницу: отсутствующая страница остаётся fault'ом,
  пока PS не обновит PTE.
- `SWAP_CMD`/`SWAP_PAGE` — *снимок команды* для будущего PL-движка swap и для
  логирования; текущая политика полностью принадлежит PS.

## Раскладка PTE

```
PTE[15:0] = { present, modified, referenced, supervisor, x, w, r,
              ppn[PPN_W-1:0] }
PPN_W = 5/6/7 for PHYS_PAGES = 32/64/128 (PHYS_ADDR_W = 15/16/17)
```

Позиции битов: `ppn` в [PPN_W-1:0], r/w/x в PPN_W..PPN_W+2, supervisor в
PPN_W+3, referenced в PPN_W+4, modified в PPN_W+5, present в PPN_W+6.  PL
paged MMU OR-объединяет копии `referenced`/`modified` fetch/data при readback
PTE, поэтому ПО видит оба статусных бита.

## Процесс загрузки (со стороны PS)

1. PS конфигурирует PL (загрузка bitstream — процесс на плате, здесь не
   предоставлен).
2. PS записывает записи каталога томов и `MEDIA_CFG`/`MEDIA_APPLY`.
3. PS при необходимости загружает образы барабанов/дисков с SD в окно media
   DDR.
4. PS выбирает paging:
   - direct: оставить `PAGED_CTRL[0]=0`, `MMU_CTRL[0]=1` (значения после
     сброса);
   - paged: запрограммировать PTE/RP/RZ, затем очистить `MMU_CTRL[0]`,
     установить `PAGED_CTRL[0]=1`.
5. PS освобождает CPU PL через `BOOT_K`/`BOOT_H`/`BOOT_LOAD` или даёт отработать
   cold-boot ROM PL (`SYS_CTRL[1]=1`).
6. PS опрашивает `SYS_STATUS`/`pl_irq`, вычитывает `CHAR_DATA`, обслуживает
   файловые запросы и doorbell'ы swap.

## Оговорка о кэше/когерентности

На реальном Zynq PL пишет в DDR PS через `S_AXI_HP0`.  Отображение на ARM
должно быть некэшируемым/когерентным (UIO + `dma_alloc_coherent` либо область
`memmap`, помеченная как некэшируемая), или драйвер должен выполнять явное
обслуживание кэша вокруг каждой передачи через окно.  mmap `/dev/mem` +
`O_SYNC` в скелете C — placeholder; это не доказательство когерентности.

## Отсутствие заявок

- Не запускалось на железе; нет сборки Petalinux/Vivado, нет bitstream, нет
  SD-карты.
- Нет библиотеки FAT, когерентного аллокатора кэша или production-обработки
  ошибок.
- Нет заявок на тайминг/fmax/утилизацию.
