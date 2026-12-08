# Клавиатурный ввод для быстрого hybrid-стенда БЭСМ-6: анализ и план

Статус: **анализ + source-level план**, без полной сборки Verilator и без
place-and-route.  Ветка `opt/hybridkbd`, база `c0257ac`.

Что уже сделано в ветке `opt/job2048` (карта/меню/вывод, без клавиатурного
пути): `examples/games/*.dub` скопированы в репозиторий, `2048.JOB` — первая
запись карты `make_card.py` (board-top меню), а АЦПУ/hybrid-рендер умеет
`--decode koi7|gost|auto` (`tools/koi7_decode.py`).  Клавиатурный ввод в E71
(этот документ) остаётся отдельной in-flight задачей.

Цель: дать быстрому hybrid-исполняемому файлу
(`verilator/hybrid/build_hybrid_machine.ps1`, top `besm6_machine_tb`,
`sv/tb/besm6_machine_tb.sv`) окно Win32, клавиатуру и живой текст, чтобы
интерактивно играть в `2048.dub`, не подключая полный видео-SoC.

---

## 0. Краткий ответ

1. **Ввод гостя для `readc` — это не видео-frontend и не UART, а экстракод
   `*71` (E71), `flags = 6`.**  `read(54, ...)` в `2048.dub` — это логическое
   устройство (LUN) 54, которое монитор/FORTRAN-runtime разрешает в
   терминальный ввод.  На уровне машины это E71 с управляющим словом в памяти;
   `flags = 6` означает «ввести строку с терминала», `flags = 4` — «вывести
   строку на терминал».
2. **Точка подключения уже есть внутри `besm6_machine`:**
   `besm6_machine_tb.dut.u_wrapper.g_media.u_media` — в hybrid это
   `besm6_media_dpi`, в RTL-эталоне — `besm6_media`.  Нужно лишь научить
   E71-путь принимать строку от хоста; новые порты `besm6_machine` для этого
   не обязательны.
3. **Полный видео-SoC не нужен.**  `besm6_input_frontend` /
   `besm6_tang_input` / `besm6_uart_key` обслуживают видео-страницу
   «Терминал», debug-память и меню, но **не** гостевое E71-устройство.
   Подключать их к hybrid-машине не требуется.
4. **Сейчас путь заблокирован в двух местах:** RTL `besm6_media` и C++-модель
   `hybrid/vendor/media_model.cpp` явно отказывают для E71 `flags = 1/6`
   (`besm6_media.sv:157-177`, `besm6_media_e71_fsm.svh:16-20`,
   `media_model.cpp:953`).  Кроме того, `CSharpBridge` запрещает интерактивный
   ввод (`tools/CSharpBridge/Program.cs:95`), поэтому 2048 нельзя прогнать
   через обычный `dub_regression` с reference-прогоном.
5. **Вердикт: реализуемо без видео-SoC.**  Минимальный путь — очередь строк в
   C++-модели media + ожидание готовности в `besm6_media_dpi.sv` + Win32-окно
   и DPI-вывод символов в testbench.  Оценка: 6 ключевых правок кода,
   2–3 необязательных для RTL-паритета плюс тесты.

---

## 1. Что именно делает `readc` в 2048

`C:\projects\besm6.net\examples\games\2048.dub` — line-oriented FORTRAN:

```fortran
      write (54, 130)
      call readc(cmd)
...
      subroutine readc(cmd)
      character cmd
   10 continue
      cmd = ' '
      rewind 54
      read (54, 100) cmd
  100 format (a1)
      if (cmd .eq. ' ') goto 10
      end
```

Строки 20–47 и 100–108 исходника.  `54` — не номер канала и не регистр
процессора, а **логический номер устройства (LUN)** в терминах FORTRAN.
`write(54, ...)` выводит на терминал, `read(54, ...)` вводит строку с
терминала, `rewind 54` перематывает/сбрасывает логическую единицу (для
терминала это, вероятно, no-op; см. риск R1).

### 1.1 Экстракод и управляющее слово

В BESM-6 терминальный ввод-вывод — это `*71` / E71 / octal `071`
(`docs/isa.md:794`, `Extracode.cs:26`).  C#-оракул
`HostedTerminalService.Operations.cs:63-134` описывает точный контракт:

| Поле управляющего слова | Биты | Смысл |
|---|---:|---|
| `start_reg` | `[47:44]` | номер индекс-регистра для начала |
| `flags` | `[43:39]` | `0` — no-op, `1` — перфоратор, `4` — вывод на терминал, `6` — **ввод с терминала** |
| `start_off` | `[38:24]` | смещение начала |
| `end_reg` | `[23:20]` | номер индекс-регистра для конца |
| `end_off` | `[14:0]` | смещение конца |

Адреса:

```text
start = (start_off + M[start_reg]) & 0x7FFF
end   = (end_off   + M[end_reg])   & 0x7FFF
```

C# берёт **адрес управляющего слова из регистра 14**:
`ctlAddr = GetM(14) & 0x7FFF` (в C#-тестах это называют `M[16]`, но
константа `M16 = 14`; в RTL это `m14_i`/M14).  RTL `besm6_media` читает
управляющее слово по `ea_q` (`besm6_media.sv:1165,1573-1577`), а C# E71
вообще игнорирует переданный EA и читает `M[14]`.  Для 2048 оба должны
указывать на одно и то же слово, потому что runtime формирует EA из M14.
Это первое, что надо подтвердить трассой первого E71 (риск R1).

### 1.2 `flags = 6`: что должен сделать сервис

C#-код (`HostedTerminalService.Operations.cs:113-129`):

```csharp
case 6: // Ввод с терминала (строка -> KOI-7 в память).
    int endOrMax = end != 0 ? end : 0x7FFF;
    int buflen = (endOrMax - start + 1) * 6;
    _finishPrint();             // сбросить отложенную строку *64
    _output("-\r");             // стандартный промпт
    string inp = _input("");    // одна строка хоста, без перевода строки
    string koi7 = CosyCodec.Utf8ToKoi7(inp, buflen);
    if (koi7.Length < buflen) koi7 += '\0';
    // записать koi7 побайтно в память от start,
    // остаток последнего слова добить нулями
```

Ключевые свойства:

- ввод **строчный**, а не посимвольный;
- строка переводится в KOI-7 (для ASCII-букв `W/A/S/D/Q` это фактически
  identity; таблица — `Koi7Codec.cs` / `EncodingTables.Koi7ToUnicodeTable`);
- в память пишется KOI-7 + завершающий `NUL`, остаток слова — нули;
- `readc` затем читает первый символ (`a1`); пустая строка (просто Enter)
  оставляет `cmd = ' '` и программа повторяет ввод;
- C# печатает промпт `-\r`; в 2048 свой промпт `Move (W/A/S/D/Q): ` уже
  выводится через `write(54,130)`, поэтому для интерактивной игры промпт
  `-\r` можно не печатать (но для точного паритета с C# его надо добавить).

### 1.3 `flags = 4`: вывод, который уже работает

C# E71 `flags = 4` (`HostedTerminalService.Operations.cs:88-111`) читает
KOI-7 из памяти до `NUL`/`end`, переводит в Unicode и добавляет `\n`.
RTL `besm6_media` уже реализует этот путь:
`besm6_media.sv:157-177`, `besm6_media_e71_fsm.svh`; hybrid-модель — тот же
путь в `media_model.cpp:940-978`.  Поэтому `write(54, ...)` в 2048 уже
печатает текст, и для живой игры нужен только приём строки.

### 1.4 Почему это не «канал 54» и не UART

- В BESM-6 нет отдельного регистра «канал 54»: 54 — это LUN в FORTRAN,
  разрешаемый монитором.  В `monsys.9` есть строки `*TERM`, `READ`,
  `ERROR IN IN/OUTPUT (LUN=000)`, что подтверждает наличие IN/OUTPUT-
  диспетчера по LUN, но не даёт отдельного аппаратного регистра.
- Дизассемблер репозитория подтверждает реальное использование E71:
  `python -X utf8 tools/besm6tape.py dis tapes/monsys.9 --count 294912`
  даёт **180** инструкций `*71` (например, `0o4013: *71 20(11)`,
  `0o4035: *71 10(11)`, `0o25751: *71,utc`); в `librar.12` — 137,
  в `librar.37` — 56.  Это не доказывает конкретную ветку LUN 54, но
  показывает, что IN/OUTPUT-путь монитора/библиотек действительно построен
  на E71.  Точную ветку LUN 54 надо снять трассой `K/H/opcode` первого
  `readc` (риск R1).
- `besm6_soc_periph_top` действительно имеет UART-CSR (`uart_rx_data`,
  `uart_status_csr`, `besm6_soc_periph_top.sv:294-455`), но это гостевой
  MMIO через `*77`, а не путь `read(54)`.  Для 2048 он не используется.
- `besm6_uart_key` — это приёмник UART с терминальной раскладкой для
  видео-страницы/меню; он не подключён к E71.
- Косвенное подтверждение пути: интеграционный C#-тест
  `CernLibFixture.cs:53-54` выставляет `_loader.Input = _ => ""` с
  комментарием «E71 case 6 — защита от зависания».  То есть гостевая
  программа, ждущая консольный ввод, действительно приходит в E71 `flags=6`;
  иначе этот хук был бы не нужен.

---

## 2. Где сейчас находится (и не находится) input-seam

### 2.1 `besm6_machine` не имеет входа

`sv/tb/system/besm6_machine.sv:15-136` содержит только:

- bootstrap/CPU-порты;
- внешний memory-порт;
- **выход** `char_o` / `char_we_o` (GOST/KOI-7 поток от `*64`/`*71`);
- media-конфигурацию, каталоги, media-memory и наблюдаемое состояние.

Портов `key`, `uart_rx`, `ps2` или «terminal input» у `besm6_machine` нет.
`besm6_machine_tb` тоже не имеет входного порта: он создаёт только `clk/rst`,
`boot_*`, memory и media-порты (`besm6_machine_tb.sv:371-458`).

### 2.2 Видео-input frontend — это не гостевая точка

`besm6_input_frontend` (`sv/rtl/input/besm6_input_frontend.sv`) объединяет:

- три кнопки Dock (`besm6_ui_keys`);
- PS/2 (`besm6_ps2_rx`);
- UART-терминал (`besm6_uart_key`);
- общий `besm6_tang_input`.

Выходы:

- `page_sel_o` — страница видео;
- `term_char_o` / `term_we_o` — символы терминальной **страницы видео**;
- `mem_key_o` / `mem_key_valid_o` — команды debug-памяти;
- `menu_*` — события файлового меню;
- `nav_*` — навигация.

Подключение (`sv/rtl/video/besm6_tang_video_ui.sv:185-204,611-655`):

```text
besm6_input_frontend.term_char_o/term_we_o
    -> besm6_video_text.term_char_i/term_we_i   (только отображение)
besm6_input_frontend.mem_key_o/mem_key_valid_o
    -> debug memory                              (только debug)
```

Ни один из этих сигналов не идёт в `besm6_machine` и не попадает в E71.
`besm6_tang_input` — это комбинатор событий для UI, а не гостевой контроллер
терминала.

### 2.3 Точный seam для гибрида

Внутри `besm6_machine`:

```text
besm6_machine.u_wrapper            (besm6_xc_wrapper)
  └─ g_media.u_media               (besm6_media или besm6_media_dpi)
       ├─ E71 flags = 4  -> char_o/char_we_o   (уже работает)
       └─ E71 flags = 6  -> guest memory       (сейчас отказ)
```

Для hybrid (`BESM6_HYBRID_MEDIA`) это `besm6_media_dpi u_media`
(`besm6_xc_wrapper.sv:491-498`).  Путь:

```text
besm6_machine_tb.dut.u_wrapper.g_media.u_media
  -> besm6_media_dpi.S_FLUSH_CHECK (op_q == 57)
  -> besm6_media_dpi.S_SERVICE
  -> hybrid/media_dpi.cpp::besm6_media_dpi_service
  -> hybrid/vendor/media_model.cpp::MediaModel::do_e71
```

Именно `S_FLUSH_CHECK` — место, где уже различаются `flags = 4` и остальные
режимы (`besm6_media_dpi.sv:456-466`).  Здесь и должен появиться новый
`S_IN_WAIT` для `flags = 6`.

---

## 3. Вердикт по выполнимости

**Да, hybrid-машина может принимать ввод без полного видео-SoC.**

Почему:

1. E71 — это сервис media, а не видео-контроллер.  Hybrid уже компилирует
   полный RTL CPU/шины/print/math и заменяет только `besm6_media` на
   C++-модель (`build_hybrid_machine.ps1:219-225`).
2. `besm6_media_dpi` уже владеет гостевым memory-портом (`mem_*`) и умеет
   скачивать изменённые слова (`S_DOWNLOAD`, dirty-list).  Запись строки в
   память гостя — это ещё одна операция того же сервиса.
3. Для интерактивности не нужен UART bit-banging: окно может собирать строку
   и класть её прямо в очередь C++-модели.  DPI-вызовы из `eval()` уже
   используются в `sim_fpga_like_main.cpp` (`sim_key_poll`), ограничений
   Verilator на это нет.
4. Полный `besm6_tang138k_full_top`, VGA, SD, PS/2, `uart_rx_i`, `uart_send`
   и `besm6_input_frontend` не нужны.

Что именно блокирует сегодня:

- `sv/rtl/services/media/besm6_media_e71_fsm.svh:16-20` — `flags 1/6` уходят
  в `ST_FAIL` / `unsupported`;
- `hybrid/vendor/media_model.cpp:953` — `if (flags != 4) return fail(...)`;
- `sv/rtl/services/besm6_media_dpi.sv:456-466` — специально обрабатывается
  только `flags == 4`, всё остальное идёт в `S_SERVICE`, где модель и
  отказывает;
- `tools/CSharpBridge/Program.cs:95` — reference-прогон запрещает
  интерактивный ввод, поэтому 2048 нельзя использовать как обычный
  `dub_regression`-job с reference-выходом.

Это **не** концептуальный блокер: все четыре пункта — локальные расширения
существующего контракта.  Если же первый directed trace покажет, что
`readc` до E71 делает ещё и `E57/E70` по LUN 54 (`rewind 54`), то это
дополнительный, но всё равно локальный media-блокер (см. R1).

---

## 4. Минимальный набор изменений (P0)

### 4.1 Схема данных

```text
Win32 WM_CHAR/WM_KEYDOWN
  -> C++ line assembler (строка до Enter)
  -> besm6_media_dpi_push_line()
  -> MediaModel::terminal_input_ (очередь строк)
  -> E71 flags = 6 в MediaModel::do_e71
  -> KOI-7 + NUL в гостевую память
  -> FORTRAN readc() возвращает cmd
  -> гость считает ход и печатает *71 flags = 4
  -> char_o/char_we_o
  -> DPI sim_char_out()
  -> Win32 text render
```

Ключевой принцип: **DPI не блокируется**.  Если строки нет, сервис ждёт в
`S_IN_WAIT` и продолжает `eval()`; главный цикл C++ успевает качать сообщения
окна.  Нельзя вызывать `GetMessage`/`ReadConsole` из DPI.

### 4.2 Обязательные файлы

| # | Файл | Что изменить | Зачем |
|---:|---|---|---|
| 1 | `hybrid/vendor/media_model.h` | очередь `std::deque<std::string> terminal_input_`; `push_terminal_line()`, `terminal_input_ready()` | хранение строк хоста |
| 2 | `hybrid/vendor/media_model.cpp` | `do_e71`: `flags == 6` — взять строку, KOI-7, NUL, запись в память | собственно ввод |
| 3 | `hybrid/media_dpi.h/.cpp` | `besm6_media_dpi_push_line()`, `_input_ready()`, `_input_enabled()`, `_input_taken()` | C++ API для окна и SV-шима |
| 4 | `sv/rtl/services/besm6_media_dpi.sv` | импорт DPI, состояние `S_IN_WAIT`, маршрут `flags == 6` | не вызывать модель, пока строки нет |
| 5 | `sv/tb/besm6_machine_tb.sv` | `sim_char_out` на `char_we`; `+INTERACTIVE`; `+MAXC=0`; не ломать `+EXPECT`/`+CHAROUT` | живой вывод и длительный прогон |
| 6 | `verilator/hybrid/sim_hybrid_main.cpp` | Win32-окно, сборка строки, рендер, цикл `eval()` | GUI |
| 7 | `verilator/hybrid/build_hybrid_machine.ps1` | режим `-Keyboard` / `-Interactive`: custom main + define | собрать GUI-вариант |
| 8 | `verilator/hybrid/README.md` | описать режим и ограничения | документация |

Необязательно (P1, для паритета RTL-эталона):

| # | Файл | Что |
|---:|---|---|
| 9 | `sv/rtl/services/besm6_media.sv` + `services/media/besm6_media_e71_fsm.svh` | реализовать `flags = 6` с портом `e71_in_valid/data/ready` |
| 10 | `sv/rtl/services/besm6_xc_wrapper.sv`, `sv/tb/system/besm6_machine.sv` | провести input-порт до media и наружу |
| 11 | `sv/tb/tb_besm6_media_e71_input.sv` | directed Icarus-тест |

P1 не нужен для hybrid (там компилируется `besm6_media_dpi`, а не
`besm6_media.sv`), но без него RTL-эталон и hybrid разойдутся по семантике
`flags = 6`.  Рекомендуется сделать P1 сразу после P0.

### 4.3 Эскиз C++-модели

`hybrid/vendor/media_model.h`:

```cpp
#include <deque>
#include <string>

void push_terminal_line(const std::string& line);
bool terminal_input_ready() const;
std::size_t terminal_input_pending() const;

private:
std::deque<std::string> terminal_input_;
```

`hybrid/vendor/media_model.cpp` (рядом с существующим `if (flags != 4)`):

```cpp
if (flags == 6) {
  if (terminal_input_.empty())
    return fail("E71: no terminal input queued", false);
  std::string line = terminal_input_.front();
  terminal_input_.pop_front();

  const int end_or_max = (end != 0) ? end : 0x7FFF;
  int buflen = (end_or_max - start + 1) * 6;
  if (buflen < 0) buflen = 0;

  std::string koi7 = utf8_to_koi7(line, buflen);
  if (static_cast<int>(koi7.size()) < buflen) koi7.push_back('\0');

  int addr = start;
  std::size_t i = 0;
  while (i < koi7.size()) {
    uint64_t word = 0;
    for (int b = 0; b < 6 && i < koi7.size(); ++b, ++i)
      word |= static_cast<uint64_t>(
                  static_cast<unsigned char>(koi7[i])) << (40 - b * 8);
    write_word(static_cast<uint32_t>(addr), word);
    addr = (addr + 1) & 0x7FFF;
  }
  return ok(0, false);
}
```

`utf8_to_koi7` для 2048 можно сделать ASCII-identity:

```cpp
// Для W/A/S/D/Q и цифр/пунктуации 0x20..0x7E KOI-7 совпадает с ASCII.
// Кириллицу/спецсимволы позже портировать из
// besm6.net/src/Besm6.Runtime/Encoding/Koi7Codec.cs.
```

Замечание: `write_word` уже есть в модели (`media_model.cpp:90-92`).
Dirty-скан адаптера (`media_dpi.cpp:216-227`) сам найдёт изменённые слова и
скачает их в гость; отдельный механизм не нужен.

### 4.4 Эскиз DPI-адаптера

`hybrid/media_dpi.h/.cpp`:

```cpp
void besm6_media_dpi_push_line(const char* utf8);
int  besm6_media_dpi_input_ready(void);
int  besm6_media_dpi_input_enabled(void);
void besm6_media_dpi_set_input_enabled(int on);
int  besm6_media_dpi_input_taken(void);   // sticky, читает и сбрасывает
```

`input_taken` удобен для измерения задержки в главном цикле: адаптер
замечает, что очередь уменьшилась после `besm6_media_dpi_service`, и
выставляет флаг.  Главный цикл читает `ctx.time()`.

### 4.5 Эскиз SV-шима

`sv/rtl/services/besm6_media_dpi.sv`:

```systemverilog
import "DPI-C" function int besm6_media_dpi_input_enabled();
import "DPI-C" function int besm6_media_dpi_input_ready();

localparam logic [3:0] S_IN_WAIT = 4'd11;

// ...
S_FLUSH_CHECK: begin
  if (op_q == 7'd57) begin
    if (besm6_media_dpi_e71_flags(int'(ea_q)) == 4) begin
      flush_timeout_q <= 16'd0;
      state_q <= S_FLUSH;
    end else if (besm6_media_dpi_e71_flags(int'(ea_q)) == 6 &&
                 besm6_media_dpi_input_enabled() != 0) begin
      if (besm6_media_dpi_input_ready() != 0)
        state_q <= S_SERVICE;
      else
        state_q <= S_IN_WAIT;
    end else begin
      state_q <= S_SERVICE;   // batch: старое поведение/отказ
    end
  end else begin
    state_q <= S_SERVICE;
  end
end

S_IN_WAIT: begin
  if (besm6_media_dpi_input_ready() != 0)
    state_q <= S_SERVICE;
end
```

`S_SERVICE` не меняется: он вызывает
`besm6_media_dpi_service(op_q, ea_q, ...)`, а модель для `flags == 6`
пишет строку в `memory_`; `S_DOWNLOAD` скачает dirty-слова.

Важно: при `input_enabled == 0` (обычный batch) `flags = 6` по-прежнему
уходит в `S_SERVICE` и получает прежний отказ.  Это сохраняет поведение
существующих тестов.

Тонкость паритета: C# вызывает `_finishPrint()` и для `flags = 6`
(`HostedTerminalService.Operations.cs:117`), а комментарий в
`besm6_media.sv:176` утверждает, что `flags 6` не flush-ит.  Для 2048 это
не важно, если весь вывод идёт через E71 (тогда отложенной строки `*64`
нет), но для общего случая «E64-печать + терминальный ввод» надо провести
`flags = 6` через тот же flush-handshake, что и `flags = 4`, и только
потом ждать строку (`S_FLUSH -> S_IN_WAIT`).  Это добавит ещё одно
состояние, но снимет расхождение с C#.

### 4.6 Эскиз testbench

`sv/tb/besm6_machine_tb.sv`:

```systemverilog
`ifdef BESM6_HYBRID_KEYBOARD
  import "DPI-C" function void sim_char_out(input int ch);
`endif

// в always_ff, где уже пишется +CHAROUT:
if (!rst && char_we) begin
  if (nchars < 256) chars[nchars] <= char_o;
  nchars <= nchars + 1;
  if (char_fd != 0) $fwrite(char_fd, "%c", char_o);
`ifdef BESM6_HYBRID_KEYBOARD
  sim_char_out(int'(char_o));
`endif
end
```

`+INTERACTIVE` и `+MAXC=0`:

```systemverilog
integer interactive_arg;
integer maxc_given;
// ...
interactive_arg = 0;
void'($value$plusargs("INTERACTIVE=%d", interactive_arg));
maxc_given = $value$plusargs("MAXC=%d", boot_max);
if (interactive_arg != 0 && maxc_given == 0)
  boot_max = 2_000_000_000;   // «бесконечно» для игры
// ...
while (!halted && !trap && !unsupported &&
       (boot_max == 0 || cycles < boot_max) &&
       (maxret_arg == 0 || retired < maxret_arg)) begin
  @(posedge clk);
  cycles = cycles + 1;
end
```

`+CHAROUT`, `+EXPECT`, `+DUMPMEM`, `+PRINT_DEFERRED` не меняются.  В
batch-сборке `sim_char_out` вообще не вызывается (define не задан).

### 4.7 Эскиз Win32-main

Новый `verilator/hybrid/sim_hybrid_main.cpp` — упрощённый
`sim_fpga_like_main.cpp` без VGA:

```cpp
#include <windows.h>
#include "verilated.h"
#include "Vbesm6_machine_tb.h"

extern "C" {
void besm6_media_dpi_push_line(const char*);
void besm6_media_dpi_set_input_enabled(int);
int  besm6_media_dpi_input_taken(void);
}

static std::string g_line;      // текущая строка
static std::string g_text;      // живой текст
static bool g_quit = false;

extern "C" void sim_char_out(int ch) {
  // 2048: KOI-7. 0x0A — перевод строки; 0xFE — маркер *64.
  if (ch == 0x0A || ch == 0xFE) g_text.push_back('\n');
  else if (ch == 0x0D || ch == 0xFD) { /* CR/FF */ }
  else g_text.push_back(koi7_to_utf8(ch));
  InvalidateRect(g_hwnd, nullptr, FALSE);
}

LRESULT CALLBACK WndProc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
  switch (msg) {
  case WM_CHAR:
    if (wp == '\r' || wp == '\n') {
      besm6_media_dpi_push_line(g_line.c_str());
      g_line.clear();
    } else if (wp == '\b') {
      if (!g_line.empty()) g_line.pop_back();
    } else if (wp >= 0x20 && wp < 0x7F) {
      g_line.push_back(static_cast<char>(wp));
    }
    return 0;
  case WM_PAINT: /* TextOutA(g_text) */ return 0;
  case WM_CLOSE: g_quit = true; DestroyWindow(h); return 0;
  }
  return DefWindowProc(h, msg, wp, lp);
}

int main(int argc, char** argv) {
  VerilatedContext ctx;
  ctx.commandArgs(argc, argv);
  Vtb_besm6_machine_tb top{&ctx, ""};
  // +KEYS=W,A,S,D,Q  -> заранее положить строки в очередь
  // +HEADLESS=1      -> без окна, для CI
  besm6_media_dpi_set_input_enabled(1);

  while (!ctx.gotFinish() && !g_quit) {
    top.eval();
    if ((iter++ & 0x3FF) == 0) pump_messages();
    if (besm6_media_dpi_input_taken()) t_input = ctx.time();
    if (!top.eventsPending()) break;
    ctx.time(top.nextTimeSlot());
  }
  top.final();
  ...
}
```

`WM_CHAR` выбран вместо `WM_KEYDOWN`, потому что он уже даёт ASCII после
раскладки/Shift.  Если нужен именно `WM_KEYDOWN`, в нём надо вызвать
`ToUnicode`/`MapVirtualKey`; для 2048 достаточно `WM_CHAR`.

`+KEYS` (headless-тест) разбирает строку вида `W,A,S,D,Q` и заранее делает
`push_line("W")`, `push_line("A")`, …; каждая строка будет взята
следующим E71 `flags = 6`.

### 4.8 Сборка

`build_hybrid_machine.ps1` сейчас использует `--binary --main`
(`build_hybrid_machine.ps1:465-472`).  Для GUI нужен собственный `main`,
поэтому:

- добавить `[switch]$Keyboard` (или `-Interactive`);
- в режиме `-Keyboard` добавить `-DBESM6_HYBRID_KEYBOARD`;
- добавить `verilator/hybrid/sim_hybrid_main.cpp` в `$cpp`;
- генерировать через существующий путь `--cc --exe` **без** `--main`
  (как в ветке `-CxxOpt`, но с custom main), затем запускать make;
- включить новый main/define в fingerprint (сейчас `$cpp` и `$defines` уже
  входят в `buildInfoText`, см. `build_hybrid_machine.ps1:267-290`).

Default/signoff-путь (`--binary --main`, без define) не трогать.  Это
гарантирует, что batch-регрессия и кэш обычного hybrid не изменятся.

---

## 5. План запуска 2048

### 5.1 Почему не обычный `dub_regression`

`tools/dub_regression.py` требует reference-прогон C#:
`CSharpBridge` вызывается с instruction limit > 0, а `CSharpBridge` на
любой ввод бросает
`InvalidOperationException("Interactive host input is not allowed...")`
(`tools/CSharpBridge/Program.cs:95`).  2048 обязательно дойдёт до
`read(54)` и упадёт в reference-прогоне.  Кроме того, `dub_regression`
сравнивает финальную память с C# и ждёт `stopped`; для интерактивной игры
это не подходит.

Поэтому для 2048 нужен отдельный **fixture-only** путь.

### 5.2 Prebuild fixture

1. Экспорт load-time fixture без исполнения:

```powershell
$repo = "C:\projects\besm6.net"
$job  = "$repo\examples\games\2048.dub"
$out  = "$env:TEMP\opencode\hybrid-2048"
$cs   = "$out\csharp-fixture"
$rtl  = "$out\rtl-fixture"

dotnet run --project tools/CSharpBridge -c Release `
  --property:Besm6Root=$repo -- `
  $repo $job $cs 0
```

`steps = 0` — это документированный режим «только fixture»:
`CSharpBridge` пишет `fixture.json`, `initial-memory.bin` и media, но не
запускает reference (`Program.cs:45,217`).  `reference.json` при этом нет —
это ожидаемо.

2. Экспорт в RTL-образы:

```powershell
python -X utf8 tools/export_rtl_fixture.py `
  --fixture $cs --out $rtl
```

3. Media plusargs.  Удобно переиспользовать
`tools/dub_regression.build_media_plan()`: он уже умеет
`+DISK`/`+TAPE_ID`/`+DRUM*` и переписывает drum-образы в абсолютные адреса
(`dub_regression.py:819-1015`).  Для 2048 ожидаются как минимум
`Disk 24` (MONSYS) и `Drum 1` (job).  Пример:

```text
+DISK=$rtl\disk-24.hex
+TAPE_ID=B6FBB3E73009
+DISK_RW=0
+DRUM1=$rtl\drum-1.hex
```

(точные имена файлов и id берутся из `fixture-rtl.json`).

### 5.3 Запуск

```powershell
$exe = "$env:TEMP\opencode\vlmachine\hybrid_kbd\build\Vbesm6_machine_tb.exe"

& $exe `
  "+MEM=$rtl\memory.hex" `
  "+BOOTK=1032" `
  "+MAXC=200000000" `
  "+PRINT_DEFERRED=1" `
  "+CHAROUT=$out\rtl-output.chr" `
  "+DISK=$rtl\disk-24.hex" "+TAPE_ID=B6FBB3E73009" "+DISK_RW=0" `
  "+DRUM1=$rtl\drum-1.hex" `
  "+INTERACTIVE=1" `
  "+KEYS=W,A,S,D,Q" `
  "+LATENCY=1" `
  "+DECODE=koi7"
```

`+BOOTK` брать из `fixture-rtl.json` (`cpu.k`), а не хардкодить 1032 —
для MONSYS обычно 1032, но fixture — источник истины.

Для окна: убрать `+KEYS` (или оставить как стартовый сценарий), набирать
`W/A/S/D/Q` и Enter.  Для CI: `+HEADLESS=1`, без окна.

### 5.4 Клавиши и текст

- `W/A/S/D` — ход, `Q` — выход, Enter — подтверждение строки.
- 2048 принимает и строчные, и заглавные (`domove` проверяет оба регистра).
- Вывод 2048 идёт через `write(54, ...)` → E71 `flags = 4`, то есть
  **KOI-7**, а не GOST.  Для оконного рендера использовать таблицу
  `Koi7ToUnicodeTable` (`besm6.net/src/Besm6.Runtime/Encoding/EncodingTables.cs:15-32`);
  для ASCII-букв это identity.  `0x0A` — перевод строки.
- Если в будущем в том же окне будут job'ы с `*64` (GOST), добавить
  `+DECODE=gost|koi7|auto`; смешанный поток `char_o` не имеет тега
  источника, поэтому `auto` — эвристика (наличие `0xFE`/`0xFD`).
- `+CHAROUT` остаётся сырым потоком для batch-сравнений; оконный декодер
  его не меняет.

### 5.5 Измерение задержки на ход

В C++ main:

- `t_input = ctx.time()` в момент, когда `besm6_media_dpi_input_taken()`
  сообщил, что модель забрала строку;
- `t_char = ctx.time()` на первом `sim_char_out` после `t_input`;
- `cycles = (t_char - t_input) / 10` (такт TB — 10 нс, `always #5`);
- печать `MOVE_LATENCY line=W cycles=... host_ms=...`.

Дополнительно:

- `t_next_input` — момент следующего `input_taken`; это полная «цена хода»
  включая печать доски;
- в конце `MACHINE_HALT cycles=...` и wall time дают `cycles/s`;
- `% real` считать от 8.333 МГц (профиль `menu_gui.py:37-45`) или от
  выбранного профиля.

Сценарий: `W,A,S,D,Q`.  Собрать таблицу `line / cycles / host_ms` и
медиану.  Порог приёмки вводить после первого измерения; цель — не
«быстрее реальной машины», а отсутствие trap/hang и предсказуемая задержка.

### 5.6 Критерии приёмки 2048

- В `rtl-output.chr`/окне есть `2048 for BESM-6`, `Score:`, `Move (W/A/S/D/Q):`;
- каждый ход `W/A/S/D` печатает новую доску, счёт/ходы меняются;
- `Q` приводит к `Final score:` и STOP/halt;
- нет `unsupported`, `trap`, `TIMEOUT`;
- `MOVE_LATENCY` есть для каждого хода, числа конечны;
- batch-тесты (`+EXPECT`, `+CHAROUT`, `+DUMPMEM`) не изменились.

---

## 6. План тестов

### 6.1 Существующие тесты (регрессия)

Запускать после P0 (кроме полной сборки Verilator — её в этом задании не
делаем):

```powershell
python -X utf8 -m pytest tests/test_besm6_keyboard.py -v
python -X utf8 -m pytest tests/test_besm6_media.py -v
python -X utf8 -m pytest tests/test_besm6_media_router.py -v
python -X utf8 -m pytest tests/test_besm6_media_scan.py -v
python -X utf8 -m pytest tests/test_besm6_print_tb.py -v
python -X utf8 -m pytest tests/test_besm6_e71_print_flush.py -v
python -X utf8 -m pytest tests/test_besm6_machine_pipe.py -v
python -X utf8 -m pytest tests/test_besm6_machine_pipe_dub.py -v
python -X utf8 -m pytest tests/test_dub_regression_runtime_tapes.py -v
python -X utf8 -m pytest tests/test_besm6_soc_monsys.py -v
python -X utf8 -m pytest tests/test_besm6_native_e70.py -v
```

Почему:

- `test_besm6_keyboard.py` — frontend PS/2/UART/Dock не должен измениться;
- `test_besm6_media*` — E71 `flags = 4`, `*70`, `*57` не должны регрессировать;
- `test_besm6_e71_print_flush` / `test_besm6_print_tb` — порядок E64/E71;
- `test_besm6_machine_pipe*` / `test_dub_regression_runtime_tapes` — batch
  `+EXPECT`/`+CHAROUT`/media;
- `test_besm6_soc_monsys` / `test_besm6_native_e70` — native/hosted media.

### 6.2 Новый directed C++-тест media input

Файл: `tests/test_hybrid_media_input.py` + маленький
`tests/hybrid_media_input_main.cpp` (или `verilator/hybrid/test_media_input.cpp`).

Собрать **без Verilator**, обычным g++:

```text
g++ -std=c++17 -I hybrid/vendor \
  tests/hybrid_media_input_main.cpp \
  hybrid/vendor/media_model.cpp hybrid/vendor/media_capi.cpp \
  -o %TEMP%\hybrid_media_input.exe
```

Проверки:

1. `ctrl` с `flags = 6`, `start = 100`, `end = 110`, `M0 = 0`;
2. `push_line("W")` → service E71 → слово 100: `0x57` в старшем байте,
   следующие байты `0`, остаток слова `0`;
3. пустая строка → первое слово `0` (NUL), остаток `0`;
4. нет строки → `fail/unsupported`, не молчаливый успех;
5. `flags = 4` не изменился (старый output-тест);
6. две строки подряд → две последовательные записи, порядок FIFO.

Этот тест быстрый, не требует Verilator и напрямую закрывает
`do_e71 flags = 6`.

### 6.3 Новый source-guard тест

Файл: `tests/test_hybrid_keyboard_source.py`.

Проверить по исходникам:

- `besm6_media_dpi.sv` содержит `S_IN_WAIT`, `besm6_media_dpi_input_ready`,
  `besm6_media_dpi_input_enabled`;
- `media_model.cpp` содержит ветку `flags == 6` и очередь;
- `besm6_machine_tb.sv` содержит `sim_char_out` под
  `BESM6_HYBRID_KEYBOARD`;
- `build_hybrid_machine.ps1` содержит `-Keyboard`/`-Interactive` и custom
  main, но default-путь `--binary --main` не изменён;
- `+CHAROUT` и `+EXPECT` остались в TB.

Это дешёвый контрактный тест, который не требует сборки.

### 6.4 Directed RTL-тест (P1, опционально)

Файл: `sv/tb/tb_besm6_media_e71_input.sv` +
`tests/test_besm6_media_e71_input.py`.

Инстанцировать `besm6_media` (Icarus), подать E71 `flags = 6`, на порт
`e71_in_valid/data` — байты `W`, `\0`; проверить, что слово в памяти
содержит `W` + нули, `done_o` выставлен, `unsupported_o = 0`.  Этот тест
нужен только если делать P1 (RTL-паритет).

### 6.5 Интеграционный тест 2048 (opt-in)

Файл: `tests/test_hybrid_2048.py`.

Условия: есть `Vbesm6_machine_tb.exe` (из `-Keyboard`) и `dotnet`; иначе
`pytest.skip`.

Шаги:

1. fixture-only `CSharpBridge ... 0`;
2. `export_rtl_fixture.py`;
3. `build_media_plan`;
4. запуск с `+INTERACTIVE=1 +KEYS=W,A,S,D,Q +LATENCY=1 +HEADLESS=1`;
5. проверки из §5.6; парсинг `MOVE_LATENCY`.

Тест не должен запускаться в обычном CI без exe; пометить
`@pytest.mark.skipif`/переменной `BESM6_HYBRID_EXE`.

---

## 7. Риски и открытые вопросы

| # | Риск | Почему важно | Смягчение |
|---:|---|---|---|
| R1 | `rewind 54` / LUN 54 может уходить не в E71, а в E57/E70 или другой media-путь | тогда первый `readc` трапит до ввода | первый directed trace: логировать `opcode_o`, `ea_o`, `K/H` вокруг `read`; если E57/E70 — добавить no-op/terminal-reset для LUN 54 или явно обработать |
| R2 | Точная семантика E71 `flags = 6` (buflen, NUL, пустая строка, `-\r`, `_finishPrint`) | ошибка испортит буфер гостя или `readc` зациклится | golden C++ unit по `E65E71Tests.cs:130-147`; сравнить с C#-прогоном с `Input = _ => "W"` |
| R3 | KOI-7 vs GOST в одном `char_o` | 2048 — KOI-7, другие job'ы — GOST; окно покажет мусор | `+DECODE=koi7|gost|auto`; для 2048 явно `koi7`; в будущем — тег источника |
| R4 | DPI блокируется в ожидании клавиши | окно зависнет, `eval()` не вернётся | только non-blocking `input_ready` + `S_IN_WAIT`; никогда не вызывать `GetMessage`/`ReadConsole` из DPI |
| R5 | Сборка GUI ломает default batch | `--binary --main` конфликтует с custom main | отдельный `-Keyboard`-путь (`--cc --exe` без `--main`), default не трогать; fingerprint уже учитывает `$cpp`/`$defines` |
| R6 | Batch-совместимость | `+EXPECT`/`+CHAROUT` — основа регрессии | input включён только `+INTERACTIVE`/`+KEYS`; при `input_enabled=0` flags6 идёт в старый `S_SERVICE`/отказ |
| R7 | Нет reference-прогона для 2048 | нельзя автоматически сравнить финал с C# | fixture-only (`steps=0`); проверять инварианты (заголовок, доска, score, STOP) и, при желании, отдельный C#-прогон с `Input` |
| R8 | RTL и hybrid разойдутся | P0 меняет только C++-модель | P1: `flags = 6` в `besm6_media.sv` + directed Icarus-тест |
| R9 | Измерение задержки по первому символу ловит старый prompt | цифры будут завышены | сбрасывать `t0` в `input_taken`; мерить также до следующего `input_taken` |
| R10 | Длинная строка/`buflen` | переполнение буфера гостя | строго `buflen = (end_or_max - start + 1) * 6`, обрезать, NUL, zero-fill; directed-тест на границу |

Открытые вопросы, которые надо закрыть первым прогоном:

1. Какой именно `opcode_o`/`ea_o` у первого `readc` (E71 или ещё что-то)?
2. Совпадает ли адрес управляющего слова в RTL (`ea_q`) с `M[14]` в C#?
3. Печатает ли 2048 через E71 `flags=4` (KOI-7) или через E64 (GOST)?
4. Нужен ли промпт `-\r` для точного паритета с C# или мешает 2048?
5. Сколько циклов занимает первый ход (для выбора `+MAXC` и порога latency)?

---

## 8. Итоговый список файлов

Обязательные:

- `docs/hybrid-keyboard-plan.md` — этот документ;
- `hybrid/vendor/media_model.h`, `hybrid/vendor/media_model.cpp`;
- `hybrid/media_dpi.h`, `hybrid/media_dpi.cpp`;
- `sv/rtl/services/besm6_media_dpi.sv`;
- `sv/tb/besm6_machine_tb.sv`;
- `verilator/hybrid/sim_hybrid_main.cpp` (новый);
- `verilator/hybrid/build_hybrid_machine.ps1`;
- `verilator/hybrid/README.md`;
- `tests/test_hybrid_media_input.py`, `tests/hybrid_media_input_main.cpp`
  (новые);
- `tests/test_hybrid_keyboard_source.py` (новый);
- `tests/test_hybrid_2048.py` (новый, opt-in).

Опционально (P1, RTL-паритет):

- `sv/rtl/services/besm6_media.sv`;
- `sv/rtl/services/media/besm6_media_e71_fsm.svh`;
- `sv/rtl/services/besm6_xc_wrapper.sv`;
- `sv/tb/system/besm6_machine.sv`;
- `sv/tb/tb_besm6_media_e71_input.sv` (новый);
- `tests/test_besm6_media_e71_input.py` (новый).

---

## 9. Что НЕ делалось в этом анализе

- Полная сборка Verilator (`build_hybrid_machine.ps1`) не запускалась.
- Place-and-route, синтез, Icarus-компиляция не запускались.
- Изменения в `C:\projects\b6-rtl-ee` и другие worktree не вносились.
- Commit/push не выполнялись.

Всё выше — source-level план; эскизы кода помечены как эскизы и требуют
компиляции/направленных тестов перед включением в default-путь.

---

## 10. Статус скриптованного ввода (2026-12-08)

Пункт 4 из §0 закрыт: интерактивные игры можно прогонять **детерминированно**,
без ручного ввода, и в C#-референсе, и в hybrid.

Инструменты:

- `tools/CSharpBridge --keys <csv>` — очередь строк для E71 (по умолчанию
  поведение прежнее: интерактивный ввод запрещён). Есть `--keys-file` и
  `--keys-eof throw|eof`; `reference.json` получает `scriptedInput`.
- `dub_regression.py --keys <csv>` — тот же сценарий уходит в C#
  (`--keys`) и в keyboard-hybrid (`+KEYS=`); `--plusarg` добавляет
  произвольный plusarg (например, `+HEADLESS=1`).
- `verilator/hybrid/sim_hybrid_main.cpp` — `+KEYS=W,A,S,D,Q`,
  `+HEADLESS=1`, `+TEXT_OUT=<file>` (дамп экрана в UTF-8 после STOP).
  Исправлен устаревший Verilator-префикс (`Vbesm6_machine_tb`).

Команды:

```powershell
# 1. C#-референс для 2048 (STOP, 10 088 621 инструкций, SCORE 8 / MOVES 4)
tools\CSharpBridge\bin\Release\net8.0\CSharpBridge.exe `
  C:\projects\besm6.net C:\projects\besm6.net\examples\games\2048.dub `
  $env:TEMP\opencode\cskeys-2048 30000000 --keys "W,A,S,D,Q"

# 2. Сборка keyboard-hybrid
pwsh -File verilator/hybrid/build_hybrid_machine.ps1 -Keyboard -Opt 2 -CxxOpt -O2

# 3. Тот же сценарий на RTL, сравнение штатное
python -X utf8 tools\dub_regression.py --out-root $env:TEMP\opencode\2048-kb `
  --hybrid-exe $env:TEMP\opencode\vlmachine\hybrid-kb\build\Vbesm6_machine_tb.exe `
  --only games/2048 --keys "W,A,S,D,Q" --plusarg +HEADLESS=1 `
  --instr-limit 30000000 --maxc 80000000
```

Ограничения (не «баги машины»):

- E71 линейный: пустая строка — не EOF; 2048 завершается только `Q`.
- `--keys` работает для hosted-референса; `--native-hardware` путь к очереди
  не подключён.
- Клавиши не валидируются: неверная/исчерпанная последовательность при
  `--keys-eof throw` падает так же, как обычный интерактив.
- **E57 ASSIGN неизвестного тома.** C# (`TapeMountService.MountTape`)
  создаёт пустой том, если образа с таким id нет. Hybrid-media это повторяет
  (пустой слот, `present=1`). **RTL `besm6_media` пока трапует**
  (`ST_E57_LOOK` → `ST_FAIL`), т.к. каталог только читается. 2048 в hybrid
  доходит до STOP; на плате после нескольких ходов — trap, пока RTL-путь не
  портирован. Это осознанное ограничение, а не «доказанный успех».
- **2048 hybrid: STOP достигнут, но игра не стартует.** Прогон с
  `W,A,S,D,Q,Q,Q` дошёл до STOP (40.8M циклов, 9.83M retired), однако монитор
  печатает `ИCПOPЧEH KATAЛOГ БИБЛИOTEKИ - 01`: в fixture смонтирован только
  диск 24, а FOREX/2048 обращается к библиотечному тому. Это **пробел
  media-фикстуры**, а не CPU; для полноценной игры нужен экспорт библиотечных
  томов.

