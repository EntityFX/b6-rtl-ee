# Манифесты целей для первого этапа отображённого netlist

`target.example.json` намеренно неполон.  `run_sta.ps1` считает каждое
`null`/пустое обязательное поле блокером, поэтому копирование этого файла и запуск STA
без его заполнения даёт `RESULT: BLOCKED` и никогда — числа тайминга.

## Обязательные решения

### 1. Целевая технология

`kind` — это `asic` или `fpga`.  Для ASIC укажите id библиотеки стандартных ячеек,
угол (углы) liberty, `technology.voltageV` и `technology.temperatureC`.  Для
FPGA укажите `technology.device`, `technology.package`,
`technology.speedGrade`, инструмент синтеза и модель тайминга, фактически используемую
STA.  Отчёт тайминга вендорского place-and-route не взаимозаменяем с
прогоном OpenSTA; запишите, какой именно заявляется.

`technology.libertyFiles` должен перечислять каждый liberty-файл, необходимый для связывания
netlist.  Первый этап требует реального отображённого netlist; обобщённые ячейки Yosys
(`$_AND_`, `$_DFF_`) не принимаются, потому что OpenSTA не может рассчитать их тайминг
без соответствующей библиотеки.

### 2. Верхний уровень и netlist

`top` и `netlist.topModule` должны оба указывать `besm6_soc_complete_top`, если только
намеренно не введена обёртка.  `netlist.mapped` должен быть `true`.
`netlist.producer` и `netlist.producerVersion` идентифицируют инструмент, создавший
netlist (Yosys + `abc -liberty`, Vivado, Quartus, ...).

### 3. Такт, сброс и I/O

Текущий RTL имеет один такт (`clk`) и один вход асинхронного сброса (`rst`).
`clear_i` — вход синхронного управления, а не сброс.  Манифест
должен указывать фактический период, неопределённость, переход, задержки входа/выхода,
переход входа и нагрузку выхода.  `resetFalsePath` может быть `true`, только когда
сброс действительно асинхронный, и манифест фиксирует, существует ли синхронизатор
сброса.

### 4. Политика чёрных ящиков

`blackBoxPolicy.mode` — одно из:

- `synthesize-all` — без чёрных ящиков RTL.  Требуется для заявления, что
  hosted-логика math/print/media была рассчитана по таймингу.
- `hosted-services` — чёрные ящики `besm6_math`, `besm6_print` и `besm6_media`
  (путь экземпляра `u_xc.u_math`, `u_xc.u_print`, `u_xc.u_media`).  Первый этап
  может так поступить, чтобы ограничить время выполнения, но полученный отчёт тайминга исключает эти
  сервисные пути и должен это указывать.
- `explicit-module-list` — `modules` перечисляет каждый чёрный ящик с причиной в
  `justification`.

Чёрные ящики меняют смысл результата STA.  Никогда не описывайте прогон с чёрными ящиками
как timing closure полного проекта.

### 5. Отображение памяти

SoC выставляет основную SRAM и память образа media как порты верхнего уровня; загрузочный
ROM — это константная функция case, а не выведенный из файла ROM.  Манифест
должен указать, как обрабатывается каждый класс памяти:

- `sram` — обычно `external-top-ports` для этого верхнего уровня.
- `bootRom` — обычно `inferred-rom` или `constant-logic`.
- `mediaImage` — обычно `external-top-ports`.
- `scratchArrays` — `inferred-distributed-ram`, `inferred-block-ram` или
  `technology-macro`, с записанной выбранной политикой.

Если требуется вывод блочной RAM или технологический макрос, liberty/модель
и обёртка памяти являются частью входов этапа.

## Минимальный полный пример (только иллюстрация)

Не копируйте эти числа в реальный прогон; они не являются
спецификацией платы или библиотеки.

```json
{
  "targetName": "example-asic",
  "kind": "asic",
  "top": "besm6_soc_complete_top",
  "technology": { "libraryId": "example", "libertyFiles": ["path/to/example.lib"] },
  "netlist": { "path": "path/to/netlist.v", "producer": "yosys", "mapped": true, "topModule": "besm6_soc_complete_top" },
  "constraints": { "sdc": "path/to/generated.sdc", "clockPeriodNs": 10.0 },
  "blackBoxPolicy": { "mode": "synthesize-all" },
  "memoryPolicy": { "sram": "external-top-ports", "bootRom": "inferred-rom", "mediaImage": "external-top-ports", "scratchArrays": "inferred-distributed-ram" }
}
```

Этот пример структурно корректен, но всё ещё неполон для `run_sta.ps1`,
потому что необязательные, но требуемые этапом поля (угол, политика сброса, значения I/O,
путь OpenSTA) отсутствуют.  `run_sta.ps1` выводит точный список недостающих полей.
