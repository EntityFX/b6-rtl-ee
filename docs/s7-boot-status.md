# S7: функциональная загрузка MONSYS/Fortran, locked на C#

Дата: 27.11.2026. Источники:
[`reports/csharp-fortran/`](../reports/csharp-fortran/),
[`reports/csharp-fortran-reference/`](../reports/csharp-fortran-reference/),
[`tests/test_s7_boot.py`](../tests/test_s7_boot.py).

## Что запускалось

- 12 слов bootstrap из C#-фикстуры; `monsys.9` смонтирован на unit 24;
  staged job — в drum 1; `K=0o2010`, остальные регистры из фикстуры.
- Исполнение идёт на `BlockMachine` с внутренним `BlockIo` и интегрированными
  блоками (`hardware_blocks=True` по умолчанию): общий `RegisterBank`, ROM
  `cu.decode`, `cu.supervisor`, БАК/БРЗ и observe-only `cu.microcode`.
  Лимит `3_000_000` полуслов, без supervisor-профиля C#.
- Сравнение: внешний C#-эталон, а не вызов C# внутри целевой машины.
- `tools/compare_boot.py` удалён при агрессивной чистке 29.11.2026. Точное
  сравнение с C#-эталоном сохраняется в `tests/test_s7_boot.py`; воспроизводимый
  зонд — `tools/boot_probe.py`:

```powershell
python -X utf8 tools/boot_probe.py `
  --fixture reports/csharp-fortran `
  --max-steps 3000000 --no-loop-detect
```

## Результат полного сравнения

```text
step=1365277 halted=True unhandled=()
CPU: K, A, Y, R, C, ApplyC, M0–M15 — все поля равны C#
memory_diffs=0                      # все 32768 слов
output: PY 2502 CS 2502 equal=True
PY tail: ... 03754                CBOБOДHO   05207\n≠\nHELLO, WORLD!\n
```

Прогон выполнен после интеграции: каждую команду выдал ROM `cu.decode`,
R хранился в клетке `cu.supervisor`, записи проходили через БРЗ и публиковались
на STOP и перед hosted-экстракодами; `cu.microcode` зафиксировал последний
опкод `*74` в `UCOMMAND`, оставаясь в IDLE. Legacy-режим
`hardware_blocks=False` используется только старыми регрессиями, не этим
эталоном.

`reference.json`: `instructions=1365276`, `k=280` (`0o430`);
Python `step=1365277` отличается на единицу, потому что C#-счётчик инструкций
не учитывает финальный STOP. `hardwareOsBootProven: false`: это
функциональная эквивалентность гостевого кода, а не аппаратная загрузка ОС.

## Что исправлено по пути

1. `*70`: `_RamShim` в `chips/block_io.py` работает с сырой памятью
   `IMemory.Read/Write`; нулевой адрес page-0 больше не теряется.
2. Порядки `e+n`, `e-n`, `e+x`, `e-x` используют bias 64, как C#
   (`AddExponent((eff & 0x7F) - 64)` и т. д.). Первое расхождение памяти
   было найдено на шаге 452302 именно здесь.
3. `E64` в `harness/dubna.py` начинает `_e64SkipLines` с `0`, как C#;
   убрана лишняя ведущая новая строка. `io.finish()` вызывается на STOP
   в `tests/test_s7_boot.py` (и исторически в `tools/boot_probe.py`).
4. STOP сдвигает `K/H` перед исполнением; `*74` дополнительно потребляет
   второе полуслово, поэтому финальный `K=0o430`, а не `0o427`.
5. При интеграции БРЗ принятые записи перестали немедленно попадать в MRAM:
   `*70`/hosted-сервисы читают сырую память, поэтому перед границей экстракода
   вызывается явный `flush_buffered_writes()`. Без барьера расхождение
   появлялось уже на шаге 1483 (15954 слов); с барьером точное совпадение
   восстановлено. Это host-барьер модели, не найденный сигнал оригинала.

## Что доказано

- гостевой код MONSYS/Fortran исполняется интегрированной блок-машиной до STOP;
- `*64`, `*70` и все встречающиеся экстракоды не дают `unhandled`;
- регистры, вся память и весь вывод побайтово совпадают с внешним C#;
- инвариант закреплён в `tests/test_s7_boot.py` (5 тестов): отдельно проверяется
  общий реестр, владение R, последняя команда `*74` в PR и `UCOMMAND`,
  наблюдение тех же `*70`/`*74` блоком `io.interrupt`, публикация БРЗ на STOP.
- волны 5–8 добавили двадцать два явных reference-NAND-графа как `separate`
  наблюдатели без подключения к `BlockMachine`; S7-результат не изменился.
  Финальные ворота после закрытия B-logical: полный `discover` —
  **1348 тестов OK**; точный S7-компаратор
  `step=1365277 halted=True unhandled=()`, `memory_diffs=0`,
  `PY 2502 CS 2502 equal=True`. `hardwareOsBootProven` остаётся `false`.

## Что не доказано

- аппаратная загрузка ОС: `BlockIo` остаётся hosted-моделью экстракодов,
  а не контроллером УВУ и не гостевым обработчиком;
- выполнение экстракодов гостевой ОС вместо host-сервиса; `io.interrupt`
  декодирует `*70` и арбитрирует прерывания, но не транспортирует слова;
- работа с реальными/passport-контроллерами ленты, АЦПУ, портами и каналами;
- пригодность остальных 171 неподготовленного `.dub`.

## Статус

**S7 на уровне функционального C#-эталона закрыт:** STOP, Fortran-вывод,
полное совпадение регистров/памяти/вывода, без host-подстановки самого
гостевого кода. `cu.decode`, `cu.supervisor`, БАК/БРЗ и observe-only
`cu.microcode`/`io.interrupt` уже встроены в этот прогон, но это не делает
экстракоды аппаратными. **D4 (холодная загрузка ОС на целевой аппаратной
машине) не закрыт** — для него нужны реальный обмен, каналы и данные устройств
УВУ плюс гостевые обработчики экстракодов. Карта портов и регистров `SupervisorIoController` уже
разобрана, а `chips/uvu_transfer.py` переносит сервисные/данные-слова по
каналам; следующий срез — подключить его к машине с сохранением observe-only
границы и C#-эталона до доказательства эквивалентности. Opt-in isolated
D4.1/D4.2 ABI harness slices (`0x140`/M27/`ij 3`, extracode M26/`ij 2`,
`0x141` refusal без remap в `0x140`) и D4.3 contract-test slices
(interrupt/extracode dispatch boundaries, hardware I/O profile/path boundaries,
groundwork boundary contracts; see `tests/test_d4_*contract*.py`) зафиксированы
как контрактные границы; это не boot proof, не guest handler wiring, и
`hardwareOsBootProven` остаётся `false`.

Обновление 28.11.2026: после изменений native device-портов полный
`unittest discover` — **1620 OK** (`667.035s`), а этот же S7-компаратор
повторён в основном процессе с прежним результатом
(`step=1365277 halted=True unhandled=()`, `memory_diffs=0`,
`PY 2502 CS 2502 equal=True`). Отдельный синтетический differential `tools/native_device_differential.py`
(удалён при чистке 29.11.2026 как экспериментальный инструмент) исторически
показал 0 расхождений на 24 границах host-free маршрута
`*57 → *70 → EXT/DMA → 0x141 → IJ2/IJ3`, но он не использовал реальные слова
МОНСЫС и не меняет статус S7/D4: холодная загрузка ОС и аппаратный
guest-обработчик по-прежнему не доказаны.

Обновление 28.11.2026 (hosted E57/E50): MONSYS-hosted путь расширен до
C#-эквивалентных `*57` FIND/ASSIGN/RELEASE и файловых подкоманд и полного `*50`
по `HostedMathService`, включая DATE/CTIME/STIME с явным guest-time callback.
Это снимает функциональные остановы Dhrystone на `*57` и `*50 70200`, но не
меняет S7/D4: сервисы остаются host-обвязкой с opt-in `hosted_e57`, реальный
гостевой обработчик, native I/O и холодная загрузка ОС не доказаны.
Targeted-тесты E57/E50 зелёные (`3 OK` + `14 OK`); полный `discover` после
изменений — **1640 OK** (`885.873s`). Финальный Dhrystone-прогон завершился
ошибкой инфраструктуры `Shell.NotFoundError` и не объявляется завершённым.
`hardwareOsBootProven=false`.
