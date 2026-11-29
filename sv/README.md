# sv/

Каталог `sv/` содержит source-controlled материалы, связанные с SystemVerilog
представлением gate-машины.

- Сгенерированный SV — **производный артефакт** из замороженного v3 gate-netlist.
- Традиционный путь вывода: `sv/generated/`; текущий срез —
  `sv/generated/composite/besm6_gate_machine.sv` и `.summary.json` от binary
  SHA-256 `acfbff82…150b29`.
- `sv/generated/` по умолчанию указан в `.gitignore` и трактуется как generated
  output. По явной просьбе пользователя текущий полный срез добавлен в git
  через `git add -f`; это исключение для одного замороженного артефакта.
- Обычно в source control держатся документация и инструменты экспорта, а не
  огромные сгенерированные RTL-файлы.

См. [`docs/systemverilog-export.md`](../docs/systemverilog-export.md) для границ,
семантики фаз/DFF, статуса и команд воспроизведения.