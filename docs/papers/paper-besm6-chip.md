# Разработка RTL-реализации ЭВМ БЭСМ-6: архитектура, дифференциальная верификация и инженерные результаты

**Препринт, проект b6-rtl-ee**

Дата: 3 декабря 2026 г. Черновик 4. Базовая точка: `18bf77c` (реструктуризация репозитория); formal-контур — 36 задач на `c4da371`; pipeline-прогон 13/13 — смешанный: 10 примеров до retimed FPU, 3 Dhrystone на дереве с retimed FPU (`c8d90fc`); FPGA-профили — A200T/Zynq-7020/Tang 138K; ECP5-85F post-route — 7,65/18,37/21,65 МГц; Sky130 HD area — 0,507 мм². Препринт не проходил рецензирования.

> **Связь с новым препринтом.** FPGA-ветвь вынесена в самостоятельную каноническую работу [`paper-fpga-besm6.md`](paper-fpga-besm6.md): RTL-архитектура, три профиля, paged MMU, SD, верификация, ECP5/Sky130, CPI/IPS и сравнение с оригиналом. Настоящий документ остаётся общим RTL/verification companion; для FPGA-чисел и их границ приоритет имеет новый препринт. В частности, 21,65 МГц — измеренная ветка `fpu-pipeline` (`3e2cd4c`), на которой подтверждены 13/13 hosted `.dub`; 13/13 pipeline относится к pre-FPU-split baseline.

## 1. Аннотация

Описывается рукописная RTL-модель БЭСМ-6 на SystemVerilog: 48-битное слово, 15-битная адресация, полуслова, регистры A/Y/R/C/M, экстракоды и виртуальная память. Работа ограничена функциональным RTL и hosted/diagnostic-проверками: это не кристалл, не FPGA и не доказательство загрузки ОС. Основной метод — дифференциальное сравнение с независимым C#-эталоном по конечному состоянию, всем 32 768 словам памяти и выводу. Golden дал 13/13 точных `.dub`-совпадений на двух снимках; hosted MONSYS `*assem` — 880 206 retire-границ и 1302 символа, BEMSH — 1 043 000 инструкций и 2138/2138 символов. Для 13 примеров измерены 48 575 982 инструкции и 203 522 738 тактов (CPI 4,110–4,373). Конвейер прошёл lockstep на 80/80 кодах декодера (64 коротких + 16 длинных; архитектурный набор — 50 команд); **13 из 13** pipeline `.dub` доказаны точно на pre-FPU-split baseline (CPI 2,504–3,172; агрегат 2,776), 10 примеров сняты до retimed FPU, последние 3 Dhrystone — после; на ветке 21,65 МГц подтверждены 13/13 (см. новый препринт). Hybrid Verilator с C++ media через DPI (вариант D: pipeline core + O2) даёт на `assem` exact state/32768 memory/output SHA за 24,4 с против 220,3 с у Icarus (~9,0×) и все 13/13 hosted `.dub` exact за 1284,5 с против 11 717,2 с (~9,1×; сборка ~54–73 с, ~2,0–2,1 ГБ), но не является full-RTL media signoff и не cycle-accurate; это быстрый pre-screen. Формальный контур: 36 задач — 26 PASS, 2 UNKNOWN и 8 ожидаемых FAIL. Generic-оценки: 180 831 ячейка/1 238 FF для CPU, 218 153/5 640 для SoC, 106 915/2 986 для конвейера с retimed FPU; это не LUT, µm² или fmax. Отрицательный результат E64: +31,7 % ячеек и +59,1 % FF.

**FPGA-расширение (черновик 4).** Добавлены paged MMU (1024-словные страницы, PTE `present/modified/referenced`, RP/RZ, page-fault; opt-in), FPGA-профили A200T/Zynq-7020/Tang 138K (32/64/128K, SD media) и физические измерения: ECP5-85F post-route — 7,65 → 18,37 → 21,65 МГц; Sky130 HD mapped area — 88 609 ячеек, 2 960 FF, 0,507 мм² (без timing). 25/33 МГц не закрыты; после 2-stage FPU критический путь — fetch FIFO, после index-order FIFO — EX hazard/flush/redirect-конус. На ветке 21,65 МГц подтверждены 13/13 hosted `.dub`. Задержки инструкций сопоставлены с оригинальной БЭСМ-6 по данным `besm6.net` (`Besm6Timing.cs`, 100 нс/такт; историческая таблица — 110 нс, УУ/АУ min/avg/max). Fit, bitstream и board-level fmax не заявляются.

**Ключевые слова:** БЭСМ-6, SystemVerilog, RTL, дифференциальная верификация, MONSYS, Dhrystone, конвейер, экстракоды, формальная верификация, FPGA, ECP5, Sky130, paged MMU, воспроизводимость.

## 2. Введение

БЭСМ-6 — одна из наиболее значимых советских ЭВМ второго поколения (1968–1987) [1, 2]. Её 48-битное слово, две 24-битные команды, 15-битная адресация, экстракоды, супервизор и виртуальная память образуют необычный набор компромиссов. Перенос в RTL — инженерная реконструкция, а не механическая транскрипция.

Цель — функциональная RTL-модель, пригодная для воспроизводимого дифференциального тестирования. Границы: это RTL и симуляция; FPGA-профили добавлены как RTL, но fit/bitstream/платы нет; STA частично (ECP5 post-route timing, Sky130 HD area), ASIC timing нет; сценарии hosted/diagnostic, где C#-эталон готовит память и медиа; native MONSYS OS boot не доказан из-за блокера в эталоне [15]; часть периферии — hosted-модели, а не исторические контроллеры [13].

Вклад: (1) RTL-прототип — ядро, MMU, шина, контроллер памяти, boot ROM/copy, IRQ/супервизор, debug, hosted-сервисы и SoC-топ; (2) дифференциальная проверка с C# по retire, памяти 32K×48 и выводу; (3) измерения на 13 примерах, MONSYS и BEMSH, а также hybrid Verilator путь с C++ media; (4) конвейер с lockstep 80/80 кодов декодера, 13/13 pipeline `.dub` и formal-контур 36 задач, включая fetch-FIFO/hazard; (5) отрицательный результат E64; (6) paged MMU с PTE/RP/RZ и page-fault; (7) FPGA-профили A200T/Zynq/Tang с общим memory/SD/paging-слоем; (8) измеренные ECP5 timing и Sky130 area; (9) сравнение задержек инструкций с оригинальной БЭСМ-6.

Работа не утверждает, что БЭСМ-6 «повторена полностью». Утверждается проверяемое: на согласованном наборе сценариев RTL совпадает с эталоном по наблюдаемым границам, а расхождения, блокеры и непроверенные области перечислены явно. Разделение «измерено — оценено — заблокировано» — главное методологическое требование ниже.

### 2.1. Смежные работы и аналоги

Ближайший архитектурный аналог — MESM-6, BESM-6-совместимый процессор на SystemVerilog [29–31]. Проект ориентирован на user-mode (компилятор Паскаля, платы Basys 3/DE10-Lite, MIT) [29–31]. Это FPGA-first работа: её цель — переносимая soft-модель для платы. b6-rtl-ee — полная машина (супервизор, MMU, экстракоды, IRQ/debug), дифференциальное сравнение с C# на `.dub` и formal safety. b6-rtl-ee не является FPGA-first и не заявляет hardware readiness; generic-синтез в нём — только структурный first gate.

Программная линия также важна. SIMH-эмулятор БЭСМ-6 [32] и C#-эмулятор `besm6.net` [33] задают независимую семантическую базу; в прогонах использован локальный снимок C#-версии [27] как oracle для памяти, retire-трассы и вывода. В отличие от эмуляторов, предмет данной работы — RTL, а не программная модель; в отличие от MESM-6, проверяется не только user-mode, но и supervisor/MMU/IRQ/экстракодный шов, а корректность формулируется как точное совпадение с эталоном плюс formal-свойства с negative controls.

Прямых публикаций с формальной верификацией БЭСМ-6 или дифференциальным сравнением RTL с независимым эмулятором авторам неизвестно. Поэтому ниже явно разделены инженерная реконструкция, дифференциальная проверка и формальные safety-доказательства; ни один из результатов не выдаётся за сертификацию или hardware sign-off.

## 3. Архитектура БЭСМ-6 и границы реализации

### 3.1. Исторический контекст

Исторические описания дают 48-битное слово, 15-битную адресацию, до 32K слов и виртуальную память [1, 2, 4]; контекст — [3, 5–7]. Машина имела раздельные конвейеры управления/арифметики и кэш 16×48; частота ≈9 МГц [1]. Это контекст, не результат: RTL не синтезировался, fmax неизвестен.

Архитектурный набор — 50 24-битных команд в шести группах [1]. RTL-декодер перечисляет 80 канонических кодов: 64 короткоформатных (6-битное поле) и 16 длинноформатных (4-битное поле), включая неиспользуемые/резервные/extracode/trap. Это не 80 различных команд: функциональное подмножество — архитектурные 50; «80 кодов декодера» ниже — покрытие sweep-тестом, а не число реальных инструкций.

### 3.2. Слово, адресация и полуслова

Архитектурное ядро реализует следующие параметры:

- слово — 48 бит, две половины по 24 бита; `H=0` выбирает левую, `H=1` — правую половину;
- адрес команды и данных — 15-битный словный адрес (`[14:0]`), то есть 32 768 слов;
- основная память — 32K × 48; адрес 0 читается как нуль, запись по нему подавляется;
- программный счётчик K — 15 бит, H — один бит; переход всегда сбрасывает H в 0;
- левый экстракод потребляет всё слово: после него K увеличивается на 1, H=0, правая половина пропускается.

Полуслова — источник ошибок: команда занимает половину слова, левый экстракод «съедает» правую. В конвейере это `ext_skip_half`, очистка fetch-очереди и redirect на `K+1/H=0`. Golden сдвигает K/H на PVR, конвейер — на RETIRE; для векторов/IRQ добавлен pre-advance такт [20]. Обычный RISC-конвейер здесь неприменим без учёта полуслов.

### 3.3. Регистры и форматы

Регистры: A (48 бит), Y (48), R (6 бит режима), C/M16 (15) и M0–M15 (по 15). M0 — константа нуль, не пишется и не форвардится; M1–M15 — индексы, M15 также в стековых формах. `STI` пишет два M-регистра за commit, отсюда основной и вторичный M-порты. Флаг C-active (историческое ApplyC; в RTL — `c_active`) потребляется следующей инструкцией и финален только на commit, не в EX; это проверяет hazard-логика.

FPU: 7-битная экспонента `[47:41]`, 41-битная знаковая мантисса `[40:0]`; `fpu_exec` упакован как `[96]=overflow`, `[95:48]=Y`, `[47:0]=A` [23]. Реализованы все 20 FPU-опкодов. Трансцендентных sin/cos/log/exp/sqrt в CPU FPU нет: `ANX` — нормализация, `YTA` — экспонента, `RTE` — упаковка [23].

### 3.4. Экстракоды, супервизор и виртуальная память

Экстракоды — ключевая часть. RTL реализует границу CPU ↔ сервис: `ext_req`/`ext_done`, `opcode/EA/A/R`, `M14=EA`, `ext_skip_half`, векторный переход и halt/trap. Hosted-сервисы E50–E56, E57/E70, E64, E71, E75, E67 и `*77` подключены через wrapper. Native dispatch `*63` идёт на guest-вектор `0x140+opcode`; `*20/*21` и supervisor — на `0x170/0x171`. Native OS boot не доказан: блокер в C#-эталоне [15].

Виртуальная память — page map с защитой: `{vpage[4:0], offset[9:0]}` → `{ppn[8:0], offset[9:0]}` (19 бит), запись 13 бит `{supervisor, execute, write, read, ppn[8:0]}`. Хранятся 64 записи, но `vaddr[14:10]` выбирает 0..31; lookup комбинационный, без TLB/page walk. Две MMU (fetch/data) получают одну CSR-запись. Fault-коды: unmapped, supervisor, ROM-write, read/write/execute, bad access [11].

Не переоценивая: page map и 19-битный физический адрес работают, но контроллер обслуживает 32K слов, а память больше 32K, page walk и историческая 128K-конфигурация не моделируются. MMU — механизм трансляции/защиты в выбранном срезе, не доказательство полной виртуальной памяти.

### 3.5. Что именно реализовано

| Компонент | Реализация | Статус |
|---|---|---|
| Ядро | 80 кодов декодера (64+16), 50 архитектурных команд, RPK→PVR→SPOP→IZOP→RETIRE, A/Y/R/C/M | функциональный RTL |
| FPU | 20 опкодов; golden `fpu_exec` комбинационный, pipeline `besm6_fpu_unit` — fast path + multi-cycle DIV/PACK | функциональный RTL |
| MMU | 32 достижимые записи из 64, защита, fetch+data, без TLB/page walk | функциональный RTL |
| Шина и память | arbiter, 32K×48, 8-записный store queue, forwarding | функциональный RTL |
| Boot ROM/copy | 12 loader-слов + 9 table-слов, reset `K=1032/H=0` | функциональный RTL |
| IRQ/супервизор | 8 level-источников, mask/pending/priority/vector/ack, M23/M26/M27 | функциональный RTL |
| Media E57/E70 | внешняя media-память, 3 слота каталога, physIo-копия, lazy mount | hosted-модель |
| Print/math E50–E56, E64 | line buffering, deferred finish, hosted-арифметика | hosted-модель |
| Конвейер | IF/ID/EX/MEM-WB, 80/80 кодов декодера lockstep, IRQ/debug/fault/STOP, 13/13 pipeline `.dub` | экспериментальный RTL |

Слово «функциональный» здесь означает «проходит симуляцию и directed/differential-проверки», а не «синтезирован и работает в железе» [12, 13].

## 4. Методология

### 4.1. Три категории утверждений

Во всей работе используется явная шкала:

- **Измерено** — прогон инструмента на зафиксированном снимке: retire, такты, символы, generic-ячейки, статус formal-задачи, lint-предупреждения.
- **Оценено** — модель или структурная экстраполяция: CPI-прогнозы, рост fmax в сценариях FPU, доли площади, трудоёмкость.
- **Заблокировано** — нужен внешний ресурс: Xilinx/Tang fit/bitstream, ASIC STA/power, board-level hardware boot, native OS boot. ECP5 timing и Sky130 area уже измерены (раздел 7.7).

Generic-ячейки Yosys легко спутать с площадью, а такты симулятора — с производительностью кристалла.

### 4.2. Golden differential против C#-эталона

Независимый эталон — C#-реализация `besm6.net` [27]. Мост `tools/CSharpBridge` экспортирует загрузочную фикстуру, типизированную retire-трассу, финальную память и вывод. RTL-прогон получает тот же образ памяти и медиа; сравнение выполняют `tools/rtl_retire_compare.py` и `tools/dub_regression.py` [26].

Для длинных сценариев сравнение идёт по retire-границам: K/H/A/Y/R/C/`c_active`/M0..M15 и полуслово; отдельно — 32 768 слов и вывод. Для 13 `.dub` runner требует STOP, совпадения K/H/A/R/C, памяти и точного вывода; M1..M15 только предупреждают [26]. Это не пошаговая эквивалентность всех M-регистров.

### 4.3. Hosted MONSYS

MONSYS загружается не «нативно». C#-загрузчик монтирует диск MONSYS на unit 24, отображает drum 17 на disk 24, пишет 12 loader-слов по адресам 1032..1043 и 9 table-слов по 1536..1544, устанавливает `K=1032/H=0` [14]. RTL воспроизводит тот же образ через `besm6_boot_rom`/`besm6_boot_copy` и media-модель. Это проверяет загрузочную проводку и исполнение, но не является аппаратным cold boot.

Формулировки «hosted job path» и «diagnostic» фиксируют, что память и устройства подготовлены программно, а не реальным ПЗУ/контроллером.

### 4.4. Media-модель

`besm6_media` — упрощённая dense-модель, не исторический контроллер. Внешняя память: 21-битный адрес, 24 drum × 32 768 слов, три catalog-слота по 288×1024 и writable physIo; итого 1 966 080 слов [11]. Точный `tape_id` обязателен; отсутствие тома или запись на read-only — trap. E70 делает C#-подобный lazy mount. Три слота — граница; файловая система и аппаратный seek не реализованы [11, 14].

### 4.5. Formal, lint и generic synthesis

Formal-контур `synth/formal/` на снимке `c4da371` содержит 36 задач: 26 PASS, 2 UNKNOWN (SMT induction) и 8 ожидаемых FAIL (negative controls). Он включает BMC, unbounded PDR, cover и negative controls для шины, арбитра, boot copy, dispatch, памяти, fetch-FIFO и hazard/forwarding [17]. Очередь памяти доказана композиционно: инварианты refinement, затем полный набор с ними как леммами. Для fetch-FIFO unbounded доказаны control/order/slots, но invalidation — только bounded BMC. Свойства — clocked immediate assertions в formal-копиях, потому что SVA не принимается frontend'ами. PDR доказывает safety после reset; liveness/fair progress не доказываются.

Lint — Verilator; структура — Yosys+Slang. Generic synthesis — Yosys `synth` без Liberty, ячейки `$_AND_`, `$_MUX_`, `$_DFF_*`; не LUT, не µm², не fmax [16, 18].

### 4.6. Ограничения метода

Главная угроза — общий источник истины: C# и RTL могли унаследовать одну ошибку; formal, directed и negative controls снижают, но не устраняют риск. Вторая — выборочность: 13 `.dub` и MONSYS/BEMSH не покрывают все программы и углы E57/E67. Третья — детерминированный TB: заглушка фиксирует A/R, память immediate-ready, media упрощена.

### 4.7. Методология разработки и роль ИИ

RTL и стенды разрабатывались ИИ-агентами под управлением человека: агенты предлагали изменения, человек задавал ограничения, проверял диффы и принимал решения. Это ускоряет рутину, но не является аргументом корректности; вопрос «откуда известно, что это правильно» — вопрос о методе проверки.

Ответ — пять опор. (1) Golden differential: RTL против независимого C#-эмулятора по конечному состоянию, 32 768 словам и выводу; для длинных сценариев — по retire-границам. (2) Lockstep: golden-ядро и конвейер по retired-индексу, регистрам, store-трассе и памяти. (3) Directed и seeded-random тесты, включая negative controls, которые должны падать. (4) Формальные свойства с PDR/BMC и negative controls; PASS без контроля не считается доказательством. (5) Lint/Slang и чистый checkout. Ни один уровень не полон: differential наследует риск общей ошибки, formal покрывает блоки, не весь SoC.

Границы: нет mapped synthesis/STA, FPGA/платы, native OS boot; это заблокированные результаты. ИИ не решал, что считать доказанным; это фиксировалось по логам и статусам задач.

## 5. RTL-архитектура

![Рис. 1. Общая архитектура SoC: CPU, MMU, шина, память, boot, сервисы и периферия.](../diagrams/01-general-soc.png)

*Рис. 1. Общая архитектура SoC. Исходник: `diagrams/01-general-soc.svg`.*

### 5.1. Ядро

Базовое ядро `besm6_core` — явная четырёхфазная машина `RPK → PVR → SPOP → IZOP → RETIRE`. RPK выбирает половину слова и выдаёт fetch, PVR захватывает W и сдвигает K/H, SPOP читает операнд, IZOP выполняет ALU/FPU/стековую форму/экстракод, RETIRE публикует A/Y/R/C/M/K/H и инкрементирует `retired_o`. Минимум — один такт на фазу, поэтому даже register-only инструкция стоит около четырёх тактов; отсюда измеренный CPI 4,11–4,37 [19].

Такое управление прозрачно и упрощает differential-отладку, но ограничивает производительность; резерв — в самой четырёхфазной модели, а не в «редких stall» (раздел 5.9).

### 5.2. MMU и paged MMU

MMU встроена в fetch/data официального SoC-топа: page remap, read/write/execute-защита, supervisor-бит, ROM-write fault. Lookup комбинационный; при fault `paddr_o`/`sys_addr_o` = 0. Две MMU получают одну CSR-запись. В `besm6_soc_complete_top` MMU в реальном address path; directed проверяет remap/protection [12].

`besm6_mmu_paged` — opt-in расширение для FPGA-профилей. Страница — **1024 слова** (C#/media-совместимо), PTE `{present, modified, referenced, supervisor, x, w, r, ppn}`, `ppn` 5/6/7 бит для 32/64/128K; page-fault с cause/address; RP0..RP7 и RZ0..RZ3 import; `assignment_blocked`/`protection_blocked` — M17-биты. Две копии fetch/data получают общие PTE/RP/RZ записи, чтения PTE OR-merge (`referenced` и `modified` видны вместе). Default остаётся `PAGED_MMU=0` (direct/identity); проверка — 147 checks в TB плюс directed smoke в A200T/Zynq/Tang.

Page walk и TLB отсутствуют; физическая память — 32K слов в default, 32/64/128K в FPGA-профилях. Это осознанный срез, не побитовая реконструкция исторической виртуальной памяти.

![Рис. 2. Тракт виртуального адреса и paging: PTE, page-fault, direct/identity.](../diagrams/02-address-paging.png)

*Рис. 2. Тракт адреса и paging. Исходник: `diagrams/02-address-paging.svg`.*

### 5.3. Шина, арбитр и контроллер памяти

`besm6_bus` арбитрирует fetch, data, service, refresh. `besm6_mem_controller` — 32K×48, один SRAM-порт, 8-записный posted-write queue, store-to-load forwarding. Приоритеты: refresh, fetch в idle, data-read/drain; starvation promotion. Один outstanding transaction; payload стабилен до `ready`; после completion `req` снимается минимум на такт — защита от double completion [11].

`besm6_service_arbiter` владеет единственным service-портом: boot copy (эксклюзивно), hosted wrapper, внешний DMA; starvation escape после `STARVE_LIMIT=8`. `besm6_guest_mmio` арбитрирует guest path и внешний `sys_*` master [11].

### 5.4. Boot ROM и copy

`besm6_boot_rom`: 12 loader-слов (1032..1043) и 9 table-слов (1536..1544); reset vector `K=1032/H=0`. `besm6_boot_copy` копирует 21 слово через service bus; overlay активен только в bootstrap и отключается до первого fetch из SRAM. Directed проверяет 21-словный cold-start; formal доказывает `done_o` = ровно 21 слово; negative control ловится на шаге 11 [17].

### 5.5. Media E57/E70

Media: E57 ASSIGN с `tape_id`, три catalog-слота, read-only/writable, physIo-копия, E57 `EA=0`, register-relative E71, lazy E70 mount. Нет тома/запись read-only — trap. Среда готовит обе области памяти; RTL образ не копирует [11, 13].

Граница: модель проверяет семантику операций, но не электрику/тайминги лент и не файловую систему; в `besm6_soc_complete_top` media вынесена на порты `media_mem_*`.

### 5.6. Print E64 и math E50–E56

`besm6_print` реализует line buffering, deferred finish и выдачу `*64`/`*71`; `besm6_math` — hosted-арифметику E50–E56. Оба блока — functional/hosted-модели, а не исторические контроллеры [13]. E64 имеет режим `+PRINT_DEFERRED=1`, который завершает вывод при STOP; это позволило получить посимвольное совпадение 40 636/40 636 символов на Dhrystone `NUMBER=10` [10].

### 5.7. Супервизор, IRQ, debug и native dispatch

`besm6_irq_ctrl` — 8 level-источников с mask/pending/priority/vector. Vector `0x141`; handler `K=0x141/H=0`, возврат `IJ reg=3`. `besm6_supervisor` хранит native/hosted profile, service bitmap, privilege, fault log; M23/M26/M27 — по правилам C# [11, 20].

E67 watchpoints: arm, fetch/memory hit, abort redirect без retire, `PreviousDebugAbort`, `dbg_hold_apply_c`. `*63` — guest-вектор; hosted-сервис только при бите bitmap, иначе trap. Native ABI проверяется без подмены обработчиков [15].

### 5.8. Service fabric и `*77`

Guest MMIO использует `*77` ABI: `EA[3:0]=0` — адрес в регистр, 1 — записать A, 2 — прочитать слово в A, 3..15 — trap/unsupported. Неполные доступы не предусмотрены (`be=6'h3F`, `size=0`). Это hosted-сервис через dispatcher, не 24-битный load/store CPU и не исторический ABI. Guest MMIO и внешний DMA ABI provisional; source of truth — `besm6_soc_complete_top.sv`, `besm6_service_arbiter.sv`, `besm6_guest_mmio.sv`, `besm6_xc_wrapper.sv` [11].

### 5.9. Четырёхстадийный конвейер

`besm6_core_pipe` — IF/ID/EX/MEM-WB с commit в MEM-WB. Состояние пишет только MEM-WB; IF/ID/EX не меняют A/Y/R/C/M/K/H/`c_active` и память. Спекулятивны fetch, decode, EA, чтение регистров, ALU/FPU, load; store — только на commit. Есть fetch-FIFO 4, hazard/forwarding, 8-слотовый operand store buffer, exact fault/debug/IRQ и pre-advance для векторов/IRQ [19–21].

Конвейер не подключён по умолчанию: `besm6_machine` собирается с golden `besm6_core`, pipeline-ветка — `-DBESM6_PIPE_CORE`. Это сохраняет golden-поведение и 13/13-базу. На `assem` CPI 2,916 против 4,246, после stale-prefetch fix `b/hello` — 3,025 против 4,315; точно доказаны 13 из 13 pipeline `.dub` — 10 примеров до retimed FPU и три Dhrystone после (раздел 7.2).

![Рис. 3. Структура процессора: I/A/D-шины, M[1..15], ALU и FPU.](../diagrams/06-processor.png)

*Рис. 3. Структура процессора: fetch/decode, address unit, индексные регистры, ALU, FPU, extracode. Исходник: `diagrams/06-processor.svg`.*

## 6. Верификация

### 6.1. 13/13 `.dub`: два независимых прогона

Финальная таблица 13 примеров получена на двух снимках: `b8b964d` и `97f8a70` [10]. Оба прогона — `+EXPECT=3`, без `+DEBUGCONT`, с явными лимитами тактов; оба дали **13/13 PASS**, 0 TIMEOUT / UNSUPPORTED / TOOL_ERROR. У всех примеров зафиксированы STOP, совпадение K/H/A/Y/R/C и памяти, точный вывод [10].

Это не пошаговая эквивалентность и не native boot. Это точное совпадение финальных архитектурных границ, всех 32 768 слов и вывода на согласованном наборе hosted-сценариев. Для 13 примеров суммарно измерено 48 575 982 retired и 203 522 738 тактов; агрегатный CPI = 4,190 (производное число). Тот же набор пройден на pipeline-ядре: **13/13 PASS exact** (раздел 7.2).

### 6.2. MONSYS и BEMSH

Hosted MONSYS с пустым барабаном: 76 174 retire до STOP, память 32 768, 202 символа [10]. С `examples/assem.dub`: 880 206 retire, `MEMORY_OK words=32768`, `OUTPUT_OK chars=1302`, включая `HELLO, WORLD!` [10, 14]. Это hosted job path (job-card, `*ASSEM`/`*EXECUTE`, STOP), не native OS boot: top использует hosted profile, service bits и MMU bypass.

BEMSH с томом `tapes/bemsh.739`: STOP, `trap=0`, `unsupported=0`; 1 043 000 retired, 4 560 559 тактов; `K=0o430/H=0`, `A=0x09817BEA0000`, `R=06`, `C=0o1000`; M0..M15 и 0/32768 памяти совпали; 2138/2138 символов [10]. C# — 1 042 999 инструкций; разница на STOP.

Dhrystone `NUMBER=10`: STOP, 7 018 051 retired, 28 843 429 тактов, все регистры/M и 0/32768 совпали, 40 636/40 636 символов [10, 25]. C# reference — 7 018 050 инструкций. `NUMBER=1` (7 001 021 retired) получен на другой ревизии/режиме печати, поэтому для DMIPS не вычитается [25].

### 6.3. Directed-тесты и инвентарь

Directed: bus **119**, DRAM **60**, boot ROM **271**, peripherals **24**, bridge **78**, MMU **40**, IRQ/supervisor **18**; print TB — **58** [8, 12]. `besm6_soc_complete_top`: cold boot 21 словом, hello `2D 42 FE`, MMU remap, IRQ `ack=1 vector=0x141` (10 тестов). Это directed, не OS boot и не coverage.

Полный набор в рабочем дереве — **348 ran, 346 OK, 2 skipped, 0 failures/errors**; оба skip — opt-in long pipeline `.dub`, не missing fixtures. Clean checkout — **345 ran, 337 OK, 8 skipped, 0 failures**; fast CI — **24 ran, 0 skipped**. Число тестов не равно покрытию: functional coverage bins не закрывались.

### 6.4. Formal: 36 задач (ранее 26)

Formal-контур в [17] на снимке `c4da371` содержит 36 задач: 26 PASS, 2 UNKNOWN (SMT induction) и 8 ожидаемых FAIL (negative controls). Это расширение 26-задачного контура на `4df9292`: добавлены 10 задач для fetch-FIFO и hazard/forwarding конвейера — `pipe_fifo_control_pdr`, `pipe_fifo_order_pdr`, `pipe_fifo_slots_pdr`, `pipe_hazard_prove_pdr` (unbounded PASS), `pipe_fifo_bmc` (depth 20), `pipe_fifo_cover`, `pipe_hazard_bmc`, `pipe_hazard_cover`, а также negative controls `pipe_fifo_inv_bug` (step 10) и `pipe_hazard_ex_load_bug` (step 8).

| Группа | Задачи | Результат |
|---|---|---|
| Bus/arbiter BMC | 2 | PASS, depth 40 |
| Bus/arbiter PDR | 2 | PASS (unbounded) |
| Bus/arbiter cover | 2 | PASS, 11/11 и 12/12 bins |
| SMT induction | 2 | **UNKNOWN** (basecase PASS, induction FAIL) |
| Negative controls bus | 2 | FAIL as expected |
| Boot copy BMC/PDR/cover | 3 | PASS; 21 слово |
| Boot address negative control | 1 | FAIL as expected |
| Dispatch BMC/PDR/cover | 3 | PASS |
| Memory queue BMC/cover | 2 | PASS (BMC depth 16; cover 13/13) |
| Memory queue unbounded PDR | 2 | PASS: инварианты 1,76 с; full set 13,46 с |
| Memory queue negative controls | 3 | FAIL expected: step 10 / frame 10 / step 16 |
| Memory data BMC/cover | 2 | PASS (directed) |
| Pipeline FIFO BMC/cover | 2 | PASS (depth 20; cover 10/10) |
| Pipeline FIFO unbounded PDR | 3 | PASS (0,08 / 0,87 / 0,47 с) |
| Pipeline FIFO negative control | 1 | FAIL expected: step 10 |
| Pipeline hazard BMC/cover | 2 | PASS (depth 12; cover 10/10) |
| Pipeline hazard unbounded PDR | 1 | PASS (0,03 с; 37 outputs) |
| Pipeline hazard negative control | 1 | FAIL expected: step 8 |

Итого: **26 PASS, 2 UNKNOWN, 8 ожидаемых FAIL**. В `mem_queue_inv_pdr` доказаны refinement-инварианты (shadow head/count, 8 слотов `q_addr`/`q_be`); `mem_queue_prove_pdr` использует их как леммы. Это assertions, не assumptions — assume-guarantee не циркулярен. BMC depth 16 и cover 13/13 — bounded evidence; negative controls ловят order bug на step 10/frame 10 и occupancy на step 16.

Для fetch-FIFO unbounded доказаны occupancy/flags/count, head/push/pop order и cleared-slot/empty-head; hazard/forwarding — PDR из 37 outputs. Полный набор с invalidation — только bounded BMC depth 20; `pipe_fifo_inv_bug` падает на шаге 10, `pipe_hazard_ex_load_bug` — на шаге 8. Инвалидация FIFO не заявлена как unbounded.

Прямой монолитный PDR остаётся **UNKNOWN**: 20/22 outputs, frame 17, ~2516 clauses, ~147 с, без counterexample. Это ограничение поиска, а не PASS. 36 задач — safety-доказательства, **не coverage closure**; liveness, starvation escape timing и полный SoC/wrapper/DRAM не покрыты.

### 6.5. Lint, Slang и generic synthesis

На текущем дереве Verilator даёт **0 предупреждений, 0 ошибок**. Исторически было 180 (125 `WIDTHEXPAND`, 55 `WIDTHTRUNC`), затем 204 — базы разные, числа не сопоставимы [16]. Yosys+Slang `check -assert`: 0 errors, 1 warning (asynchronous load `p_attach.i` в `besm6_media.sv:1121`), 0 problems; CPU-only — 0/0; word-level проверка, не synthesis/STA.

Generic synthesis: CPU `besm6_core` — **180 831 ячейка, 1 238 FF**, CMOS proxy ≈1 614 692 (не µm²). SoC с black-box math/print/media — **218 153 ячейки** (218 150 generic + 3 black-box), **5 640 FF**, proxy ≈1 854 452 [18]. Default full-SoC flow падает (SAT stack; lean — exit 3 на 192-битной арифметике), поэтому SoC получен через sv2v с black-box; это first gate, не площадь.

### 6.6. Чистый checkout и честность регрессии

В чистом worktree на `75864fb` — исторические **130 OK, 3 skipped** [10]. Сейчас clean checkout — **345 ran, 337 OK, 8 skipped, 0 failures**; рабочее дерево — **348 ran, 346 OK, 2 skipped, 0 failures/errors**. Два skip — opt-in long pipeline `.dub`. Fast CI — **24 ran, 0 skipped**.

### 6.7. Верификация конвейера

Lockstep сравнивает golden `besm6_core` и `besm6_core_pipe` по retired-индексу: K/H/A/Y/R/C/`c_active`/M1..M15, trap/unsupported/halted, store-трассу и память. Directed 1–40 покрывают ALU, load-use, store, H-half, ветвления, стек (`STX/XTS/ITS/STI`), `UTC/WTC`, self-modifying code, FPU, extracode, vector, halt/trap, fault, supervisor, IRQ и E67; программа 40 — repro stale-prefetch (`0o7404`/S70), падает до fix и проходит после. Seeded-random: 100×64 retire для обычного набора, IRQ и E67/IRQ, плюс 100×64 с ready-jitter [19–21].

Канонический sweep: **80/80 кодов декодера** lockstep (64 коротких + 16 длинных, включая reserved/trap/extracode; архитектурный набор — 50 команд), включая E67 (opcode 55); ранее было 79/80 с исключённым E67 [19]. Sweep — по одному образу на код, не 80 инструкций; random дополняет, но не заменяет coverage. Все **30** pipeline-тестов проходят. На pipeline-ядре точно доказаны **13 из 13** `.dub`: 10 примеров до retimed FPU (включая `dhrystone-baseline-ftn`) и три Dhrystone после [10, 28].

## 7. Результаты

### 7.1. Измеренные CPI на 13 примерах

Числа ниже — такты симулятора Icarus, не такты кристалла. CPI = cycles / retired; значения округлены до трёх знаков.

| Пример | retired | cycles | CPI |
|---|---:|---:|---:|
| algol | 787 666 | 3 409 143 | 4,328 |
| assem | 880 206 | 3 737 457 | 4,246 |
| b/fibonacci | 7 887 113 | 33 639 812 | 4,265 |
| b/hello | 5 735 543 | 24 747 285 | 4,315 |
| bemsh | 1 043 000 | 4 560 559 | 4,373 |
| dhrystone-baseline-ftn | 6 998 824 | 28 765 512 | 4,110 |
| dhrystone-baseline | 5 623 553 | 23 128 638 | 4,113 |
| dhrystone-num1-ftn | 7 001 021 | 28 774 371 | 4,110 |
| dhrystone-num10-ftn | 7 018 051 | 28 843 429 | 4,110 |
| forex | 1 326 148 | 5 672 280 | 4,277 |
| fortran | 1 365 277 | 5 823 447 | 4,265 |
| ftn | 1 309 483 | 5 553 184 | 4,241 |
| pascal | 1 600 097 | 6 867 621 | 4,292 |

Диапазон 4,110–4,373; агрегат 4,190. Разброс — доля memory/stack/extracode и ожиданий памяти; Dhrystone-варианты близки, BEMSH выше из-за I/O/extracode.

### 7.2. Конвейер: 80/80 кодов декодера, 13/13 exact, CPI 2,504–3,172 и wall-clock

На `examples/assem.dub` pipeline-ядро PASS: 880 206 retired, 2 566 819 тактов, CPI 2,916 против golden 4,246; K/H/A/Y/R/C/M1..M15, все 32 768 слов и 1302/1302 символа совпали с C#. Ранний прогон: 2 566 302 такта; +517 (+0,02 %) — заморозка fetch на extracode [28].

На `examples/b/hello.dub` pipeline PASS: 5 735 543 retired, 17 348 234 такта, CPI 3,025 против golden 4,315 (примерно на 30 % меньше тактов); 0/32768, вывод EXACT (2386/2386). Прежний trap на retired 5 143 120 — stale-prefetch: S70 в правой половине переписывает следующие слова, pipeline выбирал stale `STI` и портил M5/M15/C. M4b2c (`765cebe`) делает redirect/flush fetch для любого extracode; directed-программа 40 ловит это до fix. Итого доказаны 13 из 13 pipeline `.dub` — объединение трёх прогонов: main 6 PASS, small 5 PASS (`bemsh` дублирует main), remaining Dhrystone 3 PASS; 10 примеров (девять не-Dhrystone и `dhrystone-baseline-ftn`) до retimed FPU, три Dhrystone — после [10, 28].

| Пример | retired | cycles | CPI | FPU |
|---|---:|---:|---:|---|
| algol | 787 666 | 2 407 585 | 3,057 | до retimed |
| assem | 880 206 | 2 566 819 | 2,916 | до retimed |
| b/fibonacci | 7 887 113 | 22 842 539 | 2,896 | до retimed |
| b/hello | 5 735 543 | 17 348 234 | 3,025 | до retimed |
| bemsh | 1 043 000 | 3 308 079 | 3,172 | до retimed |
| dhrystone-baseline-ftn | 6 998 824 | 17 526 573 | 2,504 | до retimed |
| dhrystone-baseline | 5 623 553 | 15 699 599 | 2,792 | retimed |
| dhrystone-num1-ftn | 7 001 021 | 18 378 756 | 2,625 | retimed |
| dhrystone-num10-ftn | 7 018 051 | 18 422 964 | 2,625 | retimed |
| forex | 1 326 148 | 3 911 154 | 2,949 | до retimed |
| fortran | 1 365 277 | 4 073 469 | 2,984 | до retimed |
| ftn | 1 309 483 | 3 785 981 | 2,891 | до retimed |
| pascal | 1 600 097 | 4 593 925 | 2,871 | до retimed |
| **Итого** | **48 575 982** | **134 865 677** | **2,776** | смешанный |

Диапазон по 13 — 2,504–3,172; по девяти не-Dhrystone — 2,871–3,172; агрегат 134 865 677 / 48 575 982 = 2,776 (производное число). Десять примеров (девять не-Dhrystone и `dhrystone-baseline-ftn`) — до retimed FPU; `dhrystone-baseline`, `num1-ftn`, `num10-ftn` — после. Это смешанный снимок, не чистый retimed-результат. Retimed `assem` отдельно: 2 631 970 тактов, CPI 2,990 (+2,5 %); wall-clock не перемерялся.

**Вторичный измеренный результат: wall-clock симуляции.** Он снят на раннем `assem`-прогоне до M4b2c (2 566 302 такта, Icarus 12, без `+TRACE`, логи ~1 КБ): golden 276,22 с, pipeline 651,89 с. Тактов было на 31,3 % меньше (в 1,46 раза), но wall-clock вырос на 136 % (в 2,36 раза); на такт simulation time примерно в 3,4 раза дороже. После M4b2c `assem` даёт 2 566 819 тактов, после retimed FPU — 2 631 970; wall-clock для этих ревизий не перемерялся.

| Режим `assem` (ранний прогон) | cycles | retired | vvp wall-clock, с |
|---|---:|---:|---:|
| golden `besm6_machine` | 3 737 457 | 880 206 | 276,22 |
| pipeline `BESM6_PIPE_CORE` | 2 566 302 | 880 206 | 651,89 |
| Δ | −31,3 % | 0 | +136 % |

Причины (по отдельности не измерены): больше состояния (2 351 против 1 238 FF; retimed FPU — 2 986 FF), hazard/store-buffer/backpressure и комбинационный FPU в MEM-WB (ранний прогон, до retimed). Вывод: конвейер улучшает CPI, но **не ускоряет event-driven RTL-симуляцию**; нужен Verilator или перестройка FPU.

### 7.3. Generic-ячейки и FF

| Конфигурация | Generic cells | FF | Что это |
|---|---:|---:|---|
| CPU `besm6_core` | 180 831 | 1 238 | Yosys generic, CPU-only |
| SoC `besm6_soc_complete_top` | 218 153 | 5 640 | generic + 3 black-box сервиса |
| Pipeline `besm6_core_pipe` (retimed FPU) | 106 915 | 2 986 | текущий pipeline, generic pre-ABC |
| Pipeline `besm6_core_pipe` (M4a, исторический) | 190 925 | 2 351 | до retimed FPU |
| Pipeline wrapper `besm6_cpu_top_pipe` (M4a) | 190 696 | 2 351 | без неподключённых наблюдательных выходов |

Это структурные числа, не площадь: не LUT, µm², вентили или fmax. Переход M4a → retimed FPU: **−84 010 ячеек / +635 FF** — длинные DIV/PACK-циклы перестали быть комбинационной логикой, добавилось состояние FSM/результата [34]. 190 925 → 190 696 — удаление неподключённых наблюдательных выходов [18, 21]. Рост относительно M3a (11 736/1 369) — комбинационный FPU, extracode и pre-ABC mapping [19].

Динамика (M1 1 964/405 → M2 8 102/1 277 → M3a 11 736/1 369 → M3b1 190 365/1 625 → M3b2b 188 484/1 789 → M4a 190 925/2 351) показывает: скачок даёт FPU/extracode, не управление [19–21].

### 7.4. Отрицательный результат микрокода E64

Пилот заменял `_finishPrint()` в E64: 33 слова (17 SERVICE + 11 BRANCH + 4 WAIT + 1 HALT), ROM 33×64 = 2112 бит; hardwired-эталон — `besm6_print.sv` [24].

| Модуль | Generic cells | FF | Transistor proxy |
|---|---:|---:|---:|
| `besm6_e64_finish_ref` | 1 472 | 115 | 11 176+ |
| `besm6_e64_finish_uc` | 1 939 | 183 | 13 824+ |
| Δ (uc − ref) | **+467 (+31,7 %)** | **+68 (+59,1 %)** | **+2 648 (≈ +23,7 %)** |

Функционально всё сошлось: 46 кейсов (15 directed, 1 timeout, 30 seeded-random), 0 расхождений; задержка +5 тактов базы и +4..+5 на символ, при backpressure до +73/+76. Секвенсор — 849 ячеек/87 FF; ROM в 143 ячейки не компенсирует [24].

Вывод: **NO-GO для этой подцепочки**. Для маленькой FSM секвенсор+ROM дороже hardwired; условный GO возможен для крупного control-пути, но это отдельная гипотеза.

### 7.5. Verilator: hybrid media и full-RTL hierarchical

**Hybrid** собирает CPU, шину, MMU, print и math из RTL, а `besm6_media` заменяет C++-моделью через DPI. Быстрый вариант **D (pipeline core + O2)** на `assem` — exact state, 32768/32768 слов и output SHA; **24,4 с против 220,3 с у Icarus (~9,0×)**; все **13/13** hosted `.dub` exact через `--hybrid-exe`, суммарно **1284,5 с против 11 717,2 с (~9,1×)**; сборка ~54–73 с / ~2,0–2,1 ГБ, exe 3,97 МБ [35]. `smoke`/`hello` также exact; golden-вариант A остаётся ~99 с на `assem`. Границы: **не full-RTL media signoff** (RTL `besm6_media` на Icarus — референс) и **не cycle-accurate**, поэтому такты и латентность сервисов не сравниваются; hybrid — быстрый pre-screen.

**Full-RTL hierarchical** сохраняет `besm6_media.sv`, изолируя её как hierarchical-модуль; exact на `smoke`/`hello`/`assem`, но O0-сборка ~7,5 мин / 14,2 ГБ, а `assem` — 333 с против 243 с у Icarus [36].

### 7.6. Сводка: измерено, оценено, заблокировано

| Утверждение | Категория | Значение / статус |
|---|---|---|
| 13/13 `.dub` exact на двух снимках | измерено | PASS, 0 TIMEOUT/UNSUPPORTED |
| MONSYS `*assem` job | измерено | 880 206 retired, 32768 слов, 1302 символа |
| BEMSH | измерено | 1 043 000 retired, 2138/2138 символов |
| Dhrystone `NUMBER=10` | измерено | 7 018 051 retired, 40 636/40 636 символов |
| CPI 13 примеров | измерено | 4,110–4,373; агрегат 4,190 |
| Pipeline `assem` / `b/hello` | измерено | 2 566 819 / 17 348 234 cycles; CPI 2,916 / 3,025; 0/32768, output EXACT |
| Pipeline CPI 13 примеров | измерено | 2,504–3,172; агрегат 2,776 (смешанный снимок FPU) |
| Pipeline `.dub` exact | измерено | **13/13** PASS exact; 10 примеров до retimed FPU, 3 Dhrystone после |
| vvp wall-clock `assem` (ранний прогон) | измерено (вторичное) | 276,22 → 651,89 с; +136 % при −31,3 % cycles |
| Generic CPU/SoC/pipeline | измерено (generic) | 180 831/1 238; 218 153/5 640; 106 915/2 986 (retimed); 190 925/2 351 (M4a) |
| Hybrid Verilator `assem` / 13 `.dub` | измерено | вариант D: exact state/32768 memory/output SHA; 24,4 с против 220,3 с Icarus (~9,0×); 13/13 exact, суммарно 1284,5 с против 11 717,2 с (~9,1×); не full-RTL signoff, не cycle-accurate |
| Full-RTL hierarchical Verilator | измерено | exact `smoke`/`hello`/`assem`; O0 333 с против 243 с Icarus; сборка ~7,5 мин / 14,2 ГБ |
| Microcode E64 | измерено (generic) | +31,7 % cells, +59,1 % FF; NO-GO |
| Formal 36 задач | измерено | 26 PASS, 2 UNKNOWN, 8 expected FAIL; `mem_queue` + pipeline FIFO/hazard unbounded PDR; FIFO invalidation bounded BMC |
| Verilator lint | измерено | **0 warning, 0 error** (текущее дерево; исторически 180/204) |
| ECP5-85F fmax | измерено | 7,65/18,37/21,65 МГц; WNS −15,9 нс vs 33 МГц |
| Sky130 HD area | измерено | 88 609 cells / 2 960 FF / 0,507 мм²; без timing |
| Xilinx/Tang fmax, ASIC STA, power | заблокировано | нет Vivado/Gowin/OpenSTA |
| FPGA fit/bitstream/board boot | заблокировано | RTL-профили и smoke; нет bitstream/платы |
| Native MONSYS OS boot | заблокировано | внешний C# media/bootstrap blocker |
| Pipeline CPI 1,45–2,63 | оценено моделью | не gate и не измерение |
| FPU fmax +1,15–1,95× | оценено (сценарий) | только при условии STA; не МГц |
| DMIPS | не заявляется | нет сопоставимой пары cycles/частота |

### 7.7. FPGA-профили, ECP5 timing и Sky130 area

**Профили.** A200T (XC7A200T) — 32/64/128K×48 в B-SRAM, SD SPI, paged MMU opt-in. Zynq-7020 — 32/64K BRAM, 128K external SRAM; PS/ARM владеет SD/FAT и политикой swap. Tang 138K — 32/64K B-SRAM, 128K external SRAM или DDR3 seam (placeholder); AE350 описан, но не инстанцирован. Общий слой: `besm6_mem_bsram`/`besm6_mem_extsram`/`besm6_mem_ddr3`, `besm6_sd_spi`, `besm6_media_sd_store` (6 байт/слово, page = 12 секторов), параметры `MEM_WORDS`/`PHYS_ADDR_W`/`PAGED_MMU`. Default везде — 32K direct/identity. Проверены Slang/Icarus elaboration, directed paging smoke и boot; **fit, bitstream и board-level fmax не заявляются** — нет Vivado/Gowin EDA.

![Рис. 4. A200T: board-обвязка, SoC, 32/64/128K B-SRAM, SD media.](../diagrams/03-a200t.png)

*Рис. 4. A200T. Исходник: `diagrams/03-a200t.svg`.*

![Рис. 5. Zynq-7020: PS (ARM) + PL, AXI-Lite, PS DDR и external SRAM.](../diagrams/04-zynq7020.png)

*Рис. 5. Zynq-7020. Исходник: `diagrams/04-zynq7020.svg`.*

![Рис. 6. Tang 138K: B-SRAM 32/64K, external SRAM / DDR3 seam для 128K.](../diagrams/05-tang138k.png)

*Рис. 6. Tang 138K. Исходник: `diagrams/05-tang138k.svg`.*

**ECP5-85F post-route.** Block-level OOC harness, `nextpnr-ecp5` 0.11.1, legacy ABC без ECP5 delay model; измерение — core-internal reg-to-reg, не board I/O.

| Конфигурация | fmax | WNS vs 33 МГц | Критический путь |
|---|---:|---:|---|
| baseline FPU (1-stage) | **7,65 МГц** | −100,3 нс | FPU (`ex_wb_opcode_q` → `u_fpu.result_q`) |
| 2-stage FPU fast path | **18,37 МГц** | −24,1 нс | fetch FIFO compaction |
| + index-order fetch FIFO | **21,65 МГц** | −15,9 нс | EX hazard/flush/redirect → FIFO push/pop |
| 3-stage FPU (cross-check) | 17,92 МГц | −25,5 нс | fetch FIFO; не оставлен |

Логика влезает с запасом: 13 647 LUT4 + 1 523 CCU2C, 4 541 FF с harness, 14 DSP, 0 BRAM; `TRELLIS_COMB` 17 141/83 640 (20,5 %). Рост 7,65 → 21,65 МГц — **2,83×**. Ни 25, ни 33 МГц не закрыты: после FPU-сплита лимитер — EX hazard/flush/redirect-конус, а не FPU и не компакция. Index-order retime — timing-only: не добавляет тактов и не меняет retired/state/memory/output. 2-stage FPU добавляет +1 такт на fast FPU-операцию; на FPU-heavy примерах CPI растёт на 0,059–0,081 (агрегат подмножества 3,004 → 3,072).

**Sky130 HD mapped area.** `besm6_core_pipe`: **88 609 ячеек, 2 960 FF, 507 197,69 µm² = 0,507 мм²**; sequential 74 093,56 µm² (14,6 %). Это только area: без timing, slack, placement, wire loads и CTS; ABC без area recovery — консервативный mapping, не PPA.

**IPS.** При CPI 2,776 (до FPU-сплита; после — ≈2,8) и 21,65 МГц: **≈7,7 MIPS**; 18,37 МГц — ≈6,6; 7,65 МГц — ≈2,8; 33 МГц — ≈11,8. Golden при CPI 4,190 и 21,65 МГц — ≈5,2 MIPS (частота golden на ECP5 не измерялась). Ориентир оригинала — ≈1 MIPS.

### 7.8. Сравнение задержек с оригинальной БЭСМ-6

В `besm6.net` есть два набора задержек [37]. **Модель симулятора** `src/Besm6.Runtime/Profiling/Besm6Timing.cs`: такт **100 нс**, один счётчик на опкод (DIV 12, MUL 7, PACK 2, COUNT 4, ANX 4, branch 2). **Историческая таблица** `docs/articles/besm6-performance/real-article.md`: такт **110 нс**, отдельно УУ и АУ с min/avg/max (ADD 5/11/280, MUL 15/18/162, DIV 47/50/174, PACK 53, COUNT 54/56/78, ANX 7/32/78). Это разные модели: первая — детерминированная стоимость для профайлера, вторая — источник по учебнику.

| Операция | `Besm6Timing`, циклов | История avg, циклов | Наши циклы | Наше время @21,65 МГц | vs модель | vs история |
|---|---:|---:|---:|---:|---:|---:|
| Load/store | 2 | 2,5 | ~2 | 92 нс | 2,2× | 3,0× |
| ADD/SUB | 2 | 11 | 2 | 92 нс | 2,2× | **13×** |
| MUL | 7 | 18 | 2 | 92 нс | **7,6×** | **21×** |
| DIV | 12 | 50 | 42 | 1940 нс | 0,62× | **2,8×** |
| Exponent | 4 | 5 | 2 | 92 нс | 4,3× | 5,4× |
| Logic | 1 | 4 | 1 | 46 нс | 2,2× | 8,7× |
| PACK/UNPACK | 2 | 53 | 50 | 2310 нс | 0,087× | **2,5×** |
| COUNT | 4 | 56 | 50 | 2310 нс | 0,17× | **2,7×** |
| ANX | 4 | 32 | 50 | 2310 нс | 0,17× | 1,5× |
| Index | 1 | 3 | 1 | 46 нс | 2,2× | 6,5× |
| Branch | 2 | 15 | 1 penalty | 46 нс | 4,3× | **~36×** |

Вывод: современный pipelined ALU/умножитель резко быстрее итеративной нормализации оригинала — ADD/MUL выигрывают 13–21× по исторической таблице. Итеративные DIV/PACK/COUNT остаются дорогими (42/50 тактов), но по исторической таблице всё равно быстрее в 2,5–2,8×; по упрощённой модели `Besm6Timing` они выглядят медленнее, потому что модель использует 2–12 тактов вместо реальных 50–56. ANX — единственный случай, где мы близки к историческому avg (1,5×) и хуже исторического min. Общий throughput — ≈7,7 MIPS против ≈1 MIPS, то есть ≈7,7×, но это разные нагрузки: наши CPI и задержки — RTL-модель, исторические — документированные оценки.

Оговорки: `Besm6Timing` — модель профайлера, не полная историческая таблица; наши 42/50 — RTL/FSM-оценки, не STA; 21,65 МГц — ветка `fpu-pipeline` на ECP5-85F; golden fmax не измерялся; 1 MIPS — ориентир, не общий benchmark.

## 8. Обсуждение

### 8.1. fmax и площадь: что измерено, а что нет

Теперь измерены две точки. **ECP5-85F**: post-route 7,65 МГц (baseline FPU), 18,37 МГц (2-stage FPU) и 21,65 МГц (index-order fetch FIFO); это block-level OOC harness, core-internal reg-to-reg, не board I/O. **Sky130 HD**: 88 609 ячеек, 2 960 FF, 0,507 мм² — только area, без timing, placement и CTS. Обе цифры — вывод инструмента, не оценка [38, 39].

По-прежнему **нет**: Xilinx/Tang fmax (нет Vivado/Gowin EDA), ASIC timing/slack/power (нет OpenSTA/OpenLane), board-level fmax и bitstream. `run_sta.ps1` остаётся fail-closed для ASIC-потока: без Liberty/SDC/mapped netlist он не выдаёт число. Generic-ячейки — не LUT и не площадь.

### 8.2. FPU-лимитер: гипотеза подтверждена и снята

Структурный анализ `besm6_fpu_pkg` предсказывал, что комбинационный fast path FPU — главный fmax-лимитер: 40-итерационное деление, 48-итерационные pack/unpack, умножение и общий хвост [23]. ECP5-85F это подтвердил: baseline 7,65 МГц, критический путь `ex_wb_opcode_q → u_fpu.result_q`. После 2-stage FPU fast path (S1 prologue → S2 `fpu_norm`) fmax вырос до 18,37 МГц, а лимитер сместился на fetch FIFO; index-order переделка FIFO дала 21,65 МГц, после чего лимитером стал EX hazard/flush/redirect-конус. Третья стадия FPU не помогла (17,92 МГц) и не оставлена.

Итог: **FPU больше не fmax-лимитер**, но 25 и 33 МГц не закрыты. Следующий шаг к 25–33 — регистровая стадия branch/flush/fetch-control (+1 такт на taken branch/redirect), то есть уже CPI-трейд-офф. 77 МГц на ECP5-85F не реалистичны для этой микроархитектуры. Все числа — ECP5-85F, block-level, legacy ABC; не Xilinx/Tang и не ASIC.

### 8.3. Один порт памяти, store queue и цена «простого» решения

Контроллер: один SRAM-порт, 8-записный posted-write queue и forwarding — дешёвое решение со структурным пределом. Модель сравнивает 1/2 порта: structural floor почти не меняется, выигрыш dual-port 1–2 % для Dhrystone/register/BEMSH и ~6,5 % для memory-heavy [19]; это оценка.

В pipeline — 8-слотовый operand store buffer (shadow committed stores, не очередь контроллера). Queue-full stall, drain ordering, ack и согласованность с DMA не реализованы (M4b hook) [21]. Store-queue semantics не доказана end-to-end; в golden очередь проверена directed, BMC depth 16 и композиционным PDR [17].

### 8.4. Media как внешняя граница

Media вынесена на порты; RTL не копирует bootstrap-диск в physIo. В FPGA-профилях её внешняя память заменена SD-backend: `besm6_sd_spi` (CMD0/8/55+ACMD41/58/16/17/24) и `besm6_media_sd_store` (6 байт/слово, page = 1024 слова = 12 SD-секторов, E70 sector = 3 сектора, dirty write-back). Это RTL и симуляция: реальная SD-карта, электрика, hot-plug и файловая система не проверены. «Media работает» = модель при подготовленном образе, не контроллер; три слота — граница [11, 40].

### 8.5. Что на самом деле означает CPI 2,916

CPI 2,916 на `assem` — такты TB / retired одной программы; не учитывает fill/drain, SRAM/DRAM, queue-full и не масштабируется на BEMSH/FPU-heavy. Модель плана: 1,45 Dhrystone-like и 2,63 BEMSH-like при одном порте и FIFO 4; это оценка [19]. Поэтому результат — «13 из 13 pipeline `.dub` (10 до retimed FPU, 3 Dhrystone после; агрегат 2,776)», не «ускорение в 1,5 раза».

## 9. Ограничения и угрозы валидности

1. **Mapped synthesis/STA — частично.** ECP5-85F post-route timing и Sky130 HD mapped area измерены; ASIC timing/slack/power, Xilinx/Tang fmax и timing closure — нет. Generic-ячейки и CMOS proxy не заменяют площадь.
2. **FPGA — RTL-профили, не hardware.** Для A200T/Zynq/Tang есть top, filelist, constraints и directed smoke; fit, bitstream, платы, electrical qualification, pinout/BOM отсутствуют. `verified=false`, `hardwareOsBootProven=false`; для ECP5/Sky130 есть измеренные числа, для Xilinx/Tang/ASIC `timingStatus=unknown`.
3. **Native MONSYS OS boot вне scope.** Причина — C# reference: native `SupervisorIoController` поддерживает disk 0..15 и drum 0..1, а MONSYS требует disk 24/drum 17; native E70 уходит на guest vector `0o570`, не заполненный. Bridge run для `assem` — `instructions=2`, `K=0o500`, `nativeMonsysCompleted=false` [15]. Это внешний блокер, не RTL-баг; dispatch/ABI покрыт directed.
4. **Media-модель — не контроллер.** Нет электрики/таймингов, ФС и seek; три слота; physIo готовит среда. E57 `EA=0` и E71 реализованы, но не все file-операции.
5. **E57/E67 edge cases.** E67 при уже armed watch исключён; memory watch на extracode operand read покрыт логикой, но не directed; stack watch на второй транзакции не directed; supervisor `VTM/UTM reg=0` — реальный gap, не PASS [20]. Неподдержанные E57 должны трапать.
6. **Детерминированные TB.** Заглушка фиксирует A/R, E70 trap, E71 halt; память immediate-ready, DRAM timing не моделируется. PASS — эквивалентность на выбранной модели, не устойчивость к задержкам.
7. **Coverage и общий эталон.** Directed/random не заменяют coverage; formal не покрывает весь SoC/wrapper/DRAM. C# и RTL могли унаследовать ошибку; negative controls снижают риск.
8. **Числа на разных снимках.** Golden 13/13 — `b8b964d`/`97f8a70`; текущий повторный gate 03.12.2026 на слитом main (`3f7c59d`) дал 13/13 и агрегат 203 522 738 cycles / CPI 4,190; HEAD документации — `18bf77c`. ECP5-измерения — ветка `fpu-pipeline` (`f5f96c7`), не main. Pipeline — 13/13, но смешанный снимок: 10 примеров до retimed FPU, 3 Dhrystone после; агрегат 2,776 не является чистым retimed-результатом. Hybrid — вариант D прошёл все 13/13 hosted `.dub` exact через `--hybrid-exe` (быстрый pre-screen, не media signoff). `NUMBER=1` и `NUMBER=10` — разные ревизии/режимы, не вычитаются. BEMSH: 4 560 559 vs 4 560 561 в отчёте — не влияет на сравнение, но показывает ценность run roots.
9. **DMIPS не заявляется.** Нет пары cycles/instruction и fmax [25].

## 10. Воспроизводимость

### 10.1. Окружение и версии

- Python 3 и .NET 8;
- Icarus Verilog **12.0 (devel)** — базовый; в OSS CAD Suite также 14.0; тесты используют 12.0 [16];
- Yosys **0.71+140** (git `0aea618d4`), Slang **12.1.0+42710c788**, SBY **v0.71-7-gb21f778**, Verilator **5.055 devel** (`v5.054-449-g0697660a6`), sv2v **0.0.13** [16, 17];
- `nextpnr-ecp5` **0.11.1-134** — ECP5-85F post-route; Sky130 HD Liberty `sky130_fd_sc_hd__tt_025C_1v80.lib` (SHA-256 `EC0E1067…D0D9`) — mapped area;
- OpenSTA/ASIC timing и Xilinx/Tang EDA **отсутствуют**; ASIC STA не выполнена, ECP5/Sky130 измерены.

Пути инструментов локальны; нужны те же версии и `IVERILOG_BIN`/`PATH`.

### 10.2. Основные команды

Из корня репозитория (PowerShell):

```powershell
$env:IVERILOG_BIN = "$env:TEMP\iverilog-portable\app\bin"

# все 13 .dub (fresh out-root; long)
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\b6-all13-repro"

# pipeline-ядро на assem
python -X utf8 tools/dub_regression.py `
  --out-root "$env:TEMP\opencode\b6-pipe-repro" `
  --pattern "examples/assem.dub" --pipe-core `
  --instr-limit 2000000 --maxc 10000000

# hosted MONSYS job
python -X utf8 tools/monsys_retire_compare.py `
  --output "$env:TEMP\opencode\monsys-assem-repro" `
  --job examples/assem.dub --count 900000 --max-cycles 8000000 --allow-stop

# directed pipeline/full tests
python -X utf8 -m unittest -v `
  tests.test_besm6_pipeline_units `
  tests.test_besm6_core_pipe_lockstep `
  tests.test_besm6_core_pipe_random `
  tests.test_besm6_core_pipe_isa_sweep `
  tests.test_pipeline_lockstep_compare

# formal (36 задач)
pwsh -NoProfile -File synth/formal/run_formal.ps1

# Sky130 HD mapped area (Yosys + Liberty)
pwsh -NoProfile -File synth/sta/run_liberty_area.ps1

# FPGA directed smoke
pwsh -NoProfile -File fpga/zynq/run_smoke.ps1
pwsh -NoProfile -File fpga/tang138k/run_checks.ps1
python -X utf8 -m unittest tests.test_besm6_a200t -v

# ECP5-85F post-route: точные команды — synth/ecp5/README.md
```

`dub_regression.py` требует свежий `--out-root`, собранный `CSharpBridge`/`dotnet`, C#-репозиторий с `tapes/` и Icarus [26]. `monsys_retire_compare.py` ищет эталон в `C:/projects/besm6.net`; каталог вывода — новый.

### 10.3. Точные run roots

- 13 `.dub`, снимок `b8b964d`: `%TEMP%\opencode\b6-all13-final-20261201\run-20261201-235534-10252`;
- 13 `.dub`, снимок `97f8a70`: `%TEMP%\opencode\b6-all13-head-20261202\run-20261202-033525-33284`;
- pipeline 13/13, union трёх прогонов. main (6 PASS: algol, assem, b/fibonacci, b/hello, bemsh, dhrystone-baseline-ftn): `%TEMP%\opencode\b6-all13-pipe-20261202\run-20261202-110758-11400`;
- pipeline small (5 PASS: bemsh, forex, fortran, ftn, pascal; `bemsh` дублирует main): `%TEMP%\opencode\b6-small-pipe-20261202b\run-20261202-123334-80592`;
- pipeline remaining Dhrystone (3 PASS, retimed FPU): `%TEMP%\opencode\b6-dhry-remaining-20261202\run-20261202-152153-25252`;
- retimed `assem` (CPI 2,990): `%TEMP%\opencode\b6-fpu-retimed\assem-retimed`;
- pipeline `assem` (ранний, до M4b2c, для wall-clock): out-root `%TEMP%\opencode\b6-m4b2b`, run-id `assem-pipe-1`;
- pipeline `b/hello` (M4b2c): out-root `%TEMP%\opencode\b6-m4b2c-run`, run-id `hello-pipe-2` [28];
- hybrid `assem`: `%TEMP%\opencode\assem-hybrid\run1` [35];
- MONSYS `*assem`: `%TEMP%\opencode\monsys-assem` (timestamp-каталог не сохранён);
- microcode E64: `ref_stat.log`/`uc_stat.log`, ROM-probe — `rom_probe.log` [24];
- formal: снимок `c4da371`, `synth/formal/logs/` [17];
- ECP5-85F: baseline `%TEMP%\opencode\ecp5\report_33.json`; 2-stage FPU `%TEMP%\opencode\ecp5-fastpipe\report_33.json`; index-order FIFO `%TEMP%\opencode\ecp5-fetch3\report_33.json` [38];
- Sky130 HD: `synth/sta/results.txt`; полный лог `%TEMP%\opencode\sta\work\liberty_area_*.log` [39];
- текущий gate 13/13 (03.12.2026): `%TEMP%\dub-gate-a`, `-b`, `-c`; paged MMU — `TB_BESM6_MMU_PAGED PASS checks=147` [41].

### 10.4. Что нельзя воспроизвести из чистого checkout

- Регрессия: main — **359 ran, OK, 6 skipped** (03.12.2026, `unittest discover`, 417 с); fast CI — **PASS**. Два исторических skip — opt-in long pipeline `.dub`; clean checkout — **345 / 337 / 8**. Исторические 130/3 на `75864fb` [10]. Текущий golden-gate 13/13 — 03.12.2026 на слитом main (`3f7c59d`); последний исторический all-13 до этого — `97f8a70`. Pipeline — 13/13, но смешанный снимок (10 до retimed FPU, 3 Dhrystone после). Hybrid — вариант D: 13/13 hosted `.dub` exact через `--hybrid-exe`; это быстрый pre-screen, не media signoff.
- MONSYS/BEMSH требуют C#-эталон и `tapes/`.
- ECP5/Sky130 воспроизводятся `synth/ecp5` и `synth/sta` (nextpnr, Yosys+Liberty); ASIC timing/Xilinx/Tang — нет. Formal `mem_queue` — unbounded композиционный PDR и bounded BMC depth 16, прямой PDR — UNKNOWN. Для fetch-FIFO unbounded PDR покрывает control/order/slots, invalidation — только bounded BMC depth 20.

## 11. Заключение

БЭСМ-6 доведена до функциональной RTL-модели с воспроизводимой дифференциальной проверкой: 13/13 `.dub` (включая повторный gate 03.12.2026), hosted MONSYS/BEMSH и Dhrystone exact. Это hosted/diagnostic, не native OS boot и не hardware sign-off; FPGA-профили и ECP5/Sky130-измерения добавлены отдельно.

Измеренная цена базового ядра — CPI 4,110–4,373. Конвейер подтвердил гипотезу о резерве: 80/80 кодов декодера lockstep (64 коротких + 16 длинных; архитектурный набор — 50 команд) и CPI 2,916 на `assem` против 4,246; после исправления stale-prefetch `b/hello` прошёл точно с CPI 3,025 против 4,315. Доказаны **13 из 13** pipeline `.dub` — 10 примеров до retimed FPU и три Dhrystone после; агрегатный CPI 2,776 (смешанный снимок). При этом wall-clock `vvp` на `assem` вырос на 136 %: архитектурный CPI и скорость event-driven симуляции — разные метрики.

Hybrid с C++ media через DPI (вариант D: pipeline core + O2) даёт exact `assem` (state, 32768 слов, output SHA) за 24,4 с против 220,3 с у Icarus (~9,0×) и все 13/13 hosted `.dub` exact за 1284,5 с против 11 717,2 с (~9,1×), но не является full-RTL media signoff и не cycle-accurate; это быстрый pre-screen. Full-RTL hierarchical Verilator exact, но на O0 медленнее Icarus (333 против 243 с) при сборке ~7,5 мин / 14,2 ГБ.

Формальный контур из 36 задач дал 26 PASS, 2 UNKNOWN и 8 ожидаемых FAIL; очередь памяти доказана unbounded композиционным PDR, fetch-FIFO control/order/slots и hazard/forwarding — unbounded PDR, но инвалидация FIFO — только bounded BMC. Это safety-результат, а не coverage closure.

Отрицательный результат E64: секвенсор+ROM вместо hardwired-FSM дал +31,7 % generic-ячеек, +59,1 % FF и +4..+5 тактов на символ; для этой подцепочки hardwired лучше.

**FPGA-часть.** Paged MMU (1024-словные страницы, 147 checks) интегрирован в три профиля. A200T/Zynq-7020/Tang 138K — RTL + directed smoke, 32/64/128K, SD, paged MMU opt-in; fit/bitstream нет. ECP5-85F post-route: 7,65 → 18,37 → 21,65 МГц (2,83×); Sky130 HD area — 88 609 ячеек / 0,507 мм². 25/33 МГц не закрыты: после FPU-сплита лимитер — EX hazard/flush/redirect-конус, а не FPU. Сравнение задержек с оригиналом: ADD/MUL быстрее исторического avg в 13–21×, DIV/PACK/COUNT — в 2,5–2,8×, ANX — в 1,5×; throughput ≈7,7 MIPS против ≈1 MIPS, но это разные нагрузки.

Остающиеся блокеры: fit/bitstream/board-level fmax для A200T/Zynq/Tang (нет Vivado/Gowin EDA); ASIC timing (нет OpenSTA/OpenLane); реальная SD-карта и электрика; native MONSYS OS boot. Итог: **функциональный RTL с сильной differential-базой, paged MMU и FPGA-профилями; физическая реализация закрыта частично — ECP5 timing и Sky130 area измерены, но fit/bitstream/ASIC timing не доказаны.** Флаги: `verified=false`, `hardwareOsBootProven=false`; `timingStatus`: ECP5/Sky130 — measured, Xilinx/Tang/ASIC — unknown.

### Примечание

Работа выполнена в проекте b6-rtl-ee. Внешний C#-эталон `besm6.net` использовался как oracle и источник образов; в него не вносились изменения. Соавторы/организации не указаны: препринт описывает артефакты репозитория.

## 12. Литература

Полные BibTeX-записи — в [`paper-besm6-chip.bib`](../paper-besm6-chip.bib). Внутренние источники — относительные пути репозитория; они не являются рецензированными публикациями.

1. Russian Virtual Computer Museum. BESM-6 Computer. URL: <http://www.computer-museum.ru/english/besm6.htm> (обращение 02.12.2026).
2. Malinovsky B. N. Pioneers of Soviet Computing. SIGCIS, 2010. URL: <https://sigcis.org/wp-content/uploads/2026/05/SIGCISMC2010_001.pdf>.
3. Иванников В. П., Королёв Л. Н., Любимский Э. З., Томилин А. Н. Разработки Московской школы операционных систем ЭВМ. Виртуальный компьютерный музей. URL: <http://www.computer-museum.ru/books/7.htm>.
4. Развитие архитектуры ЭВМ от БЭСМ-6 до суперкомпьютеров. Виртуальный компьютерный музей. URL: <http://www.computer-museum.ru/histussr/archirektura.htm>.
5. Бурцев В. С. Параллелизм вычислительных процессов и развитие архитектуры суперЭВМ. 2006. Каталожная запись Open Library OL11870764W (издательство в записи не указано).
6. Всеволод Бурцев и суперЭВМ // Открытые системы. СУБД. 2007. № 9. URL: <https://www.osp.ru/os/2007/09/4570045>.
7. Wolcott P., Goodman S. E. High-Speed Computers of the Soviet Union // Computer. 1988. Vol. 21, no. 9. P. 32–41.
8. [`README.md`](../../README.md) — обзор проекта.
9. [`roadmap.md`](../roadmap.md) — план до 100 % RTL.
10. [`regression.md`](../verification.md) — таблица 13 `.dub`.
11. [`soc.md`](../soc.md) — память, IRQ, DMA.
12. [`soc.md`](../soc.md) — инвентарь SoC-блоков.
13. [`rtl-status.md`](../verification.md) — RTL/hosted/simulation.
14. [`monsys.md`](../monsys.md) — hosted MONSYS bootstrap.
15. [`monsys.md`](../monsys.md) — внешний native blocker.
16. [`rtl-status.md`](../verification.md) — готовность к STA.
17. [`../synth/formal/README.md`](../../synth/formal/README.md) — formal-контур.
18. [`../archive/synth/synthesis-attempt/README.md`](../../archive/synth/synthesis-attempt/README.md) — generic synthesis.
19. [`pipeline.md`](../microarchitecture.md) — план конвейера.
20. [`pipeline.md`](../microarchitecture.md) — IRQ/debug/commit priority.
21. [`pipeline.md`](../microarchitecture.md) — memory-interface semantics.
22. [`pipeline.md`](../microarchitecture.md) — `.dub` на pipeline-машине.
23. [`pipeline.md`](../microarchitecture.md) — план FPU pipelining и retimed FPU.
24. [`../archive/microcode/phase1-report.md`](../../archive/microcode/phase1-report.md) — E64 на микрокоде.
25. [`regression.md`](../verification.md) — Dhrystone/DMIPS.
26. [`regression.md`](../verification.md) — runner всех `.dub`.
27. `C:\projects\besm6.net` — локальный снимок C#-эталона [33], использованный как oracle; в b6-rtl-ee не входит.
28. [`pipeline.md`](../microarchitecture.md) — stale-prefetch fix, снимок `765cebe`.
29. Реплика БЭСМ-6 на ПЛИС // Хабр. 2019. URL: <https://habr.com/ru/post/450502>.
30. Posch M. Add A Bit Of Soviet-Era Super-Computing To Your FPGA // Hackaday. 2019. URL: <https://hackaday.com/2019/05/03/add-a-bit-of-soviet-era-super-computing-to-your-fpga>.
31. MESM-6: BESM-6-compatible processor in SystemVerilog. GitHub. URL: <https://github.com/besm6/mesm6>.
32. BESM-6 simulator in SIMH. GitHub. URL: <https://github.com/besm6/simh>.
33. EntityFX. besm6.net: BESM6 .NET implementation + Dubna OS support. GitHub. URL: <https://github.com/EntityFX/besm6.net>.
34. [`pipeline.md`](../microarchitecture.md) — retimed FPU: multi-cycle DIV/PACK и generic area/FF.
35. [`hybrid-media-dpi.md`](../verification.md) — hybrid Verilator: RTL + C++ media через DPI.
36. [`verilator.md`](../verification.md) — full-RTL hierarchical Verilator и его цена.
37. `besm6.net`: `src/Besm6.Runtime/Profiling/Besm6Timing.cs` (100 нс/такт, per-opcode) и `docs/articles/besm6-performance/real-article.md` (110 нс, УУ/АУ min/avg/max). URL: <https://github.com/EntityFX/besm6.net> (обращение 03.12.2026).
38. [`../synth/ecp5/README.md`](../../synth/ecp5/README.md) — ECP5-85F post-route timing.
39. [`../synth/sta/README.md`](../../synth/sta/README.md) — Sky130 HD mapped area.
40. [`fpga-profiles.md`](../boards.md) — A200T/Zynq-7020/Tang 138K, 32/64/128K, SD, paging.
41. [`status.md`](../verification.md) — матрица verified/measured/estimate/not claimed.
42. [`architecture-diagrams.md`](../architecture.md) — схемы SoC, процессора и плат.
