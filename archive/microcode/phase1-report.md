# Phase 1 (пилот): E64 finish/flush на микрокоде

Дата: 2026-12-02.

Пилот заменяет **только управляющую подцепочку** `_finishPrint()` в E64:
`S_FINAL -> S_FLUSH_SEP -> S_FLUSH_CH -> S_FLUSH_END -> S_FINAL2 ->
S_FINAL_NL -> S_DONE`. В SoC ничего не интегрировано, старый
`besm6_print.sv` не изменялся.

`besm6_print.sv` в снимке `34e52e2` побитово совпадает с версией
`2269567` (diff пуст), поэтому извлечение поведения сделано по тому же
исходнику, который указан в задании. Медиа-файлы и `synth/formal/*` других
агентов не трогались.

## 1. Новые файлы

| Файл | Назначение |
|---|---|
| `archive/microcode/programs/e64_finish.micro` | 33-микрокомандная программа finish/flush |
| `archive/microcode/programs/e64_finish.hex` | образ `$readmemh`, 33 строки по 16 hex-цифр |
| `archive/microcode/programs/e64_finish.json` | карта символов (`entry_pc=0`, 8 меток) |
| `archive/microcode/rtl/besm6_e64_finish_ref.sv` | hardwired эталон, извлечённый из `besm6_print.sv` |
| `archive/microcode/rtl/besm6_e64_finish_uc.sv` | `besm6_microsequencer` + адаптер + ROM |
| `archive/microcode/tb/besm6_e64_finish_ab_tb.sv` | self-checking A/B TB |
| `tests/test_microcode_e64_finish.py` | ассемблер + Icarus-прогон TB |

Артефакты собраны Phase 0-ассемблером:

```powershell
python -X utf8 archive/microcode/asm/microcode_asm.py `
  archive/microcode/programs/e64_finish.micro `
  -o archive/microcode/programs/e64_finish.hex `
  --symbols archive/microcode/programs/e64_finish.json
```

В `.json` поле `source` сохранено в переносимом виде
`archive/microcode/programs/e64_finish.micro` (без обратных слэшей Windows).

## 2. Что именно извлечено из `besm6_print.sv`

Извлечение — по состояниям и присваиваниям, без догадок:

* `S_FINAL`: если `line_dirty`, идти в `S_FLUSH_SEP` с
  `flush_resume=S_FINAL2`, `flush_keep=0`; иначе сразу `S_FINAL2`.
* `S_FLUSH_SEP`: `skip_lines > 0` — выдать `0xFE`, уменьшить на 1 и остаться;
  `skip_lines < 0` — выдать один `0xFD` и обнулить; `skip_lines == 0` —
  перейти к выдаче строки.
* `S_FLUSH_CH`: выдать `lbuf[0 .. line_limit-1]`, где `line_limit()` —
  последняя не-пробельная ячейка + 1 (`0x0F` — пробел).
* `S_FLUSH_END`: `skip_lines <= 1`; `line_count++` **только если**
  `line_limit != 0`; `line_dirty <= 0`; переход в `flush_resume`.
* `S_FINAL2`: если `line_count > 0` — выдать `0xFE`, `line_count <= 0`,
  `skip_lines <= finish_resume ? 1 : 0`, затем `S_FINAL_NL`.
  Если `line_count == 0` — `skip_lines <= 1` **только при**
  `finish_resume`; без resume `skip_lines` **сохраняется как есть**.
  Это несимметричное поведение есть в `besm6_print.sv` и воспроизведено.
* `S_FINAL_NL`: один пустой такт; `S_DONE`: импульсы `finished_o` и `done_o`.
* `skip_field` (эффект `S_FIN_SKIP`): при ненулевом поле долг
  `skip_lines = skip_field + 1`. В пилоте это применяется на входе
  подцепочки; при отсутствии pending-строки `S_FINAL2` всё равно
  перезаписывает долг, что и проверяет TB. Для достижимых входов `S_FINAL`
  это эквивалентно: если строка уже сброшена в `S_AFTER` (`position != 0`),
  сюда приходит `line_dirty=0`; если `line_dirty=1`, это путь
  `position == 0`, где `S_FIN_SKIP` действительно выполняется до `S_FINAL`.
* `clear_i` — аборт без `done`/`finished`.

Вне управляющей подцепочки оставлен жёстко заданный тракт данных, одинаковый для
обеих сторон A/B:

* 128-байтный буфер строки и его мультиплексор чтения (наружу выдан уже выбранный
  `lbuf_byte_i`, индекс — `fl_idx_o`);
* `line_limit()` (скан 128 ячеек) — вход `line_limit_i`;
* `position`, `overprint`, обход дескриптора `*64`.

Сток символов смоделирован как `valid/ready` с одним выходным регистром.
В `besm6_print` `char_we_o` регистровый и backpressure нет; здесь
добавлен ожидающий сток и ограниченный таймаут `WAIT_LIMIT` (по умолчанию
64). Это единственное сознательное расширение интерфейса, оно одинаково
для ref и uc.

## 3. Интерфейс (одинаковый у ref и uc)

| Порт | Направление | Смысл |
|---|---|---|
| `clk`, `rst`, `clear_i`, `start_i` | in | запуск/аборт подцепочки |
| `finish_resume_i` | in | E71 mid-run resume (`fn_resume_q`) |
| `line_dirty_i`, `line_limit_i[7:0]` | in | контекст `S_FINAL` |
| `lbuf_byte_i[7:0]` | in | `lbuf[fl_idx]` (datapath снаружи) |
| `skip_lines_i[31:0]`, `line_count_i[31:0]` | in | начальные `int`-счётчики |
| `skip_field_i[2:0]` | in | долг `S_FIN_SKIP` |
| `char_ready_i` | in | готовность стока |
| `char_o[7:0]`, `char_valid_o` | out | символ; валиден при `valid && ready` |
| `fl_idx_o[7:0]` | out | индекс для внешнего мультиплексора буфера строки |
| `skip_lines_o[31:0]`, `line_count_o[31:0]`, `line_dirty_o` | out | финальное состояние |
| `busy_o`, `done_o`, `finished_o` | out | тайминг |
| `fault_o`, `fault_code_o[3:0]` | out | `WAIT_TIMEOUT` = код 1 |

`busy_o = (state != IDLE)` у ref; у uc — `busy_o` секвенсора. `done_o` и
`finished_o` — однотактовые импульсы; `done_o` выставляется после того, как
последний символ принят стоком.

## 4. Микропрограмма

33 слова: **17 `SERVICE` + 11 `BRANCH` + 4 `WAIT` + 1 `HALT`**.
Коды сервисов 1..16; код 5 (`EMIT_FE`) используется дважды (долг и
финальный перевод строки). Метки: `start=0`, `flush_sep=3`,
`flush_chars=15`, `flush_end=20`, `no_flush=21`, `debt=27`, `final=31`.

Логика:

1. `TEST_DIRTY`; если строка не грязная — сразу к финалу.
2. Иначе `CLEAR_FL` и цикл `flush_sep`: `TEST_SKIP`, знак долга,
   `EMIT_FE`/`EMIT_FD` + `WAIT done`, `SKIP_DEC`/`SKIP_ZERO`.
3. `flush_chars`: `TEST_FLDONE` (индекс >= лимита), `EMIT_LBUF` +
   `WAIT done`, инкремент индекса — до лимита.
4. `FLUSH_END`: `skip=1`, `line_count++` при непустой строке, сброс dirty.
5. `TEST_LC`; если `line_count>0` — `EMIT_FE` + `WAIT done`,
   `LC_CLR_SETSKIP` (`lc=0`, `skip=resume?1:0`).
6. Иначе `TEST_RESUME`; при resume — `SKIP_SET1`, без resume долг не
   трогается.
7. `FINISH` + `HALT`.

Каждая выдача — два такта (`SERVICE EMIT_*`, затем `WAIT done`); при
`ready=1` это 2 такта на символ, плюс тест/ветвление/ветвление цикла.
`WAIT done` при неготовом стоке держит `char_valid_o` и символ, пока не
сработает приём или `WAIT_TIMEOUT`.

ROM: **33 используемых слова × 64 бита = 2112 бит**. В RTL массив
объявлен как 64 слова (4096 бит, адрес 6 бит); слова 33..63 не
инициализированы и не имеют значения (don't-care) — программа туда не переходит.
Для симуляции TB переопределяет `ROM_DEPTH=33`, чтобы `$readmemh` прочитал
файл без предупреждения.

## 5. Покрытие TB

`archive/microcode/tb/besm6_e64_finish_ab_tb.sv` содержит независимую golden-модель
и сравнивает `ref == golden`, `uc == golden` (следовательно `ref == uc`) по
потоку символов, финальным `skip_lines`/`line_count`/`line_dirty`,
наличию `done`/`finished` и фатальному таймауту.

46 кейсов:

* 15 направленных: с ожидающей строкой/без неё; `finish_resume` 0/1; пустая/непустая
  строка; долг `skip_lines` 0/+2/−1; `skip_field` применён/перезаписан;
  сохранение долга при `line_count==0`; пустая грязная строка; период
  период обратного давления; случайное обратное давление;
* 1 timeout: `ready=0` навсегда, оба обязаны дать `WAIT_TIMEOUT`;
* 30 случайных с seed (LFSR, seed `0x12345678`): dirty, resume, skip −3..+4,
  line_count 0..3, skip_field 0..3, длина строки 0..15, режим готовности 0..2.

Итог прогона:

```
E64_FINISH_AB_TB PASS
```

0 функциональных расхождений. Во время отладки TB нашёл две ошибки именно
в новом адаптере (не в эталоне): `EMIT_LBUF` не инкрементировал `fl_idx`
(бесконечный повтор первого символа) и `out_valid` не сбрасывался при
fault (символ утекал в следующий кейс). Обе исправлены; финальный прогон
чистый.

Направленные задержки (в тактах TB, от первого negedge после `start` до
`done`/`fault`):

| Кейс | ref | uc | delta |
|---|---:|---:|---:|
| pending_basic | 8 | 25 | +17 |
| pending_resume | 8 | 25 | +17 |
| idle_empty | 2 | 7 | +5 |
| empty_dirty_line | 5 | 13 | +8 |
| count_only | 3 | 9 | +6 |
| count_only_resume | 3 | 9 | +6 |
| debt_positive | 10 | 41 | +31 |
| debt_negative | 9 | 33 | +24 |
| skip_field_pending | 11 | 49 | +38 |
| skip_field_overwritten | 3 | 9 | +6 |
| debt_preserved | 2 | 7 | +5 |
| debt_empty_line | 7 | 29 | +22 |
| resume_overrides_debt | 2 | 9 | +7 |
| backpressure_periodic | 27 | 100 | +73 |
| backpressure_random | 23 | 99 | +76 |
| sink_timeout | 68 | 72 | +4 |

Смещение не единая константа: примерно +5 тактов базы и +4..+5 тактов на
каждый выданный символ; при обратном давлении разрыв растёт, потому что более
медленный uc дольше находится под тем же `ready=0`. Это честно измеренный
тайминг, а не скрытая задержка: поток символов и финальные счётчики
совпадают.

## 6. Синтез: точные команды

Использован OSS CAD Suite Yosys 0.71+140 (git sha1 0aea618d4). Запуск из
корня репозитория:

```powershell
$root = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
$env:PATH = "$root\bin;$root\lib;$env:PATH"

# ref
& "$root\bin\yosys.exe" -Q -l ref_stat.log -p `
 "read_verilog -sv archive/microcode/rtl/besm6_e64_finish_ref.sv; hierarchy -check -top besm6_e64_finish_ref; proc; opt -full; memory_map; opt; techmap; opt; check; stat; stat -tech cmos"

# uc (ROM как $readmemh-массив)
& "$root\bin\yosys.exe" -Q -l uc_stat.log -p `
 "read_verilog -sv archive/microcode/rtl/besm6_microsequencer.sv archive/microcode/rtl/besm6_e64_finish_uc.sv; hierarchy -check -top besm6_e64_finish_uc; proc; opt -full; memory_map; opt; techmap; opt; check; stat; stat -tech cmos"
```

Обе команды завершились с `check: 0 problems`. Это generic-структуры, **не**
area/fmax и не отображённый netlist.

## 7. Результаты A/B

| Модуль | ячейки | FF | транзисторный прокси (`stat -tech cmos`) |
|---|---:|---:|---:|
| `besm6_e64_finish_ref` | 1472 | 115 | 11176+ |
| `besm6_e64_finish_uc` (sequencer + adapter + ROM) | 1939 | 183 | 13824+ |
| **delta (uc − ref)** | **+467 (+31.7 %)** | **+68 (+59.1 %)** | **+2648 (≈ +23.7 %)** |

Разложение uc:

| Компонент | cells | FF | Примечание |
|---|---:|---:|---|
| экземпляр `besm6_microsequencer` | 849 | 87 | в иерархии uc; отдельный `WAIT_LIMIT=64` даёт 853/87/5570+, как Phase 0 |
| верхний уровень uc (адаптер + ROM-логика) | 1090 | 95 | локально, без субмодулей |
| ROM отдельным probe-модулем (64 слова, 33 используются) | 143 | 0 | Yosys свернул разреженные константы в логику; 1666 транзисторов |

ROM-probe (временный модуль, не входит в поставки; повторяет массив и
`$readmemh` из uc):

```verilog
module e64_finish_rom_probe #(
    parameter ROM_DEPTH = 64,
    parameter ROM_FILE  = "archive/microcode/programs/e64_finish.hex"
) (input [11:0] a, output [63:0] d);
    logic [63:0] rom [0:ROM_DEPTH-1];
    initial $readmemh(ROM_FILE, rom);
    always_comb begin
        d = 64'hA000_0000_0000_0000;
        if (a < 12'(ROM_DEPTH)) d = rom[a];
    end
endmodule
```

```powershell
& "$root\bin\yosys.exe" -Q -l rom_probe.log -p `
 "read_verilog -sv e64_finish_rom_probe.sv; hierarchy -check -top e64_finish_rom_probe; proc; opt -full; memory_map; opt; techmap; opt; check; stat; stat -tech cmos"
```

Важно: **ROM в этом потоке — не макрос**. 64-битные слова разрежены
(`imm/dst/src/flags` почти везде нули, `next` — в основном `PC+1`),
поэтому Yosys после `memory_map/opt/techmap` свернул 33 слова в 143
generic-ячейки. В реальном ROM-макросе стоимость была бы ~2112 бит +
декодер, и её generic-транзисторный proxy не отражает. Главный
generic-вклад даёт не ROM, а секвенсор: 849 ячеек / 87 FF, то есть 43.8 %
ячеек и 47.5 % FF всего uc.

Вывод по площади для этой подцепочки: **микрокод больше**. Даже при
щедром для микрокода представлении ROM (свёрнутом в 143 ячейки) uc
занимает на 31.7 % больше generic-ячеек, на 59.1 % больше FF и примерно на
24 % больше транзисторного прокси, чем у жёстко заданного ref. Если считать ROM как
макрос на 2112 бит, разрыв по площади будет ещё больше.

## 8. Функциональные расхождения

В финальной версии — **нет**. Все 46 кейсов совпали по:

* последовательности и количеству символов (включая `0xFE`/`0xFD`);
* финальным `skip_lines`, `line_count`, `line_dirty`;
* `done`/`finished` для нормальных кейсов;
* `WAIT_TIMEOUT` для мёртвого стока.

Проверены неочевидные места: сохранение `skip_lines=5` при
`line_count==0` без resume; пустая грязная строка (`skip=1`, ни одного
`0xFE`, потому что `line_count` не инкрементируется при `line_limit==0`);
один `0xFD` при отрицательном долге; перезапись `skip_field` в `S_FINAL2`
при отсутствии ожидающей строки.

## 9. Тесты

```powershell
python -X utf8 -m unittest tests.test_microcode_e64_finish -v
python -X utf8 -m unittest tests.test_microcode_asm tests.test_microcode_sequencer -v
```

Результат: новый тест — 2/2 OK (ассемблерные артефакты + Icarus A/B),
Phase 0 — 15/15 OK. Полный набор тестов репозитория не запускался
(медиа в работе у других агентов).

## 10. Рекомендация для Phase 1B

**NO-GO для интеграции именно этой E64 finish/flush подцепочки в SoC.**

Причины:

1. Площадь: +31.7 % generic-ячеек, +59.1 % FF, ≈ +24 % транзисторного прокси.
   Для маленькой управляющей подцепочки generic-секвенсор (849/87) дороже
   самой заменяемой FSM; ROM в 2112 бит это не компенсирует.
2. Латентность: +5 тактов базы и +4..+5 тактов на каждый символ; на
   длинной строке (до 128 байт) это сотни тактов. Для печати это заметно.
3. Микрокод не убирает datapath: `skip_lines`, `line_count`, `fl_idx`,
   `line_dirty` и выходной регистр всё равно остаются в адаптере; перенесено
   только управление.

**Условный GO** имеет смысл не для этой подцепочки, а для более крупного
контрольного пути (обход дескриптора E64 + E57/E70), где один секвенсор
обслуживает много FSM. Для этого нужно:

* уменьшить секвенсор (убрать 4-уровневый стек и/или 16-битный WAIT-счётчик,
  если они не нужны выбранному классу сервисов) либо разделить его между
  сервисами;
* использовать реальный ROM-макрос и мерить его отдельно;
* убрать 5-тактовый цикл на символ (например, совместить тест+ветвление или
  разрешить emit за один такт при `ready=1`);
* повторить A/B на полном наборе векторов `tests/test_besm6_e71_print_flush.py`
  и `tests/test_besm6_deferred_print.py` после стабилизации медиа.

Пока эти условия не выполнены, для E64 finish/flush старый жёстко заданный путь
остаётся лучше по площади и латентности.
