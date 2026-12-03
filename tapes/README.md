# Tapes и media-образы

`manifest.json` — SHA-256 и размеры внешних образов (`monsys.9`, `librar.*`,
`bemsh.739` и др.).

`local/` — локальные `*.bin` (gitignored, не входят в репозиторий).

Проверка целостности:

```powershell
python -X utf8 tools/verify_tapes.py tapes
```

Инструмент read-only: сверяет `bytes` и `sha256` из `manifest.json` и печатает
JSON-отчёт; при несовпадении возвращает ненулевой код.
