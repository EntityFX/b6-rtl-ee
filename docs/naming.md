# Соглашение об именовании: `ApplyC` → `c_active`

## Решение

В RTL и внутренних инструментах флаг, который сейчас называется `apply_c`
(`ApplyC`), переименовывается в **`c_active`**.

Историческое имя `ApplyC` остаётся только там, где оно является внешним
контрактом:

- JSON-поле `applyC` от C#-эталона;
- исторические отчёты и цитаты;
- документация, где явно сказано «историческое ApplyC».

## Семантика

`C` (в оригинале — М16) — регистр изменения следующей команды. Если
`c_active = 1`, к адресному полю следующей инструкции прибавляется `C`:

```text
effective_address = ea_field + M[reg] + (c_active ? C : 0)
```

`c_active` — не «применить регистр C» как действие, а **состояние**: C
участвует в формировании адреса следующей инструкции. Флаг потребляется
следующей инструкцией и обновляется только на commit:

```text
c_active_next = write_c
```

Поэтому имя `c_active` точнее, чем глагольное `ApplyC`.

## Таблица переименования

| Было | Стало |
|---|---|
| `apply_c_i` / `apply_c_o` | `c_active_i` / `c_active_o` |
| `apply_c_q` | `c_active_q` |
| `dbg_hold_apply_c_i` | `dbg_hold_c_active_i` |
| `sup_irq_apply_c` | `sup_irq_c_active` |
| `id_apply_c` | `id_c_active` |
| `arch_apply_c` | `arch_c_active` |
| `dbg_hold_apply_c` | `dbg_hold_c_active` |
| Python `apply_c` в snapshot | `c_active` |
| JSON `applyC` (C#) | **не меняется**, остаётся внешним alias |

## Почему `c_active`

1. Это термин микропрограммной модели БЭСМ-6: в MESM-6 соответствующий
   управляющий бит называется `c_active`.
2. `ApplyC` читается как команда «применить C», хотя это флаг состояния.
3. `c_active` однозначно говорит, что C участвует в адресе следующей
   инструкции.
4. Короткое имя удобно для портов, регистров и trace-полей.

## План миграции

1. RTL: `besm6_address_unit.sv`, `besm6_arch_regs.sv`, `besm6_core.sv`,
   `besm6_core_pipe.sv`, `besm6_cpu_top*.sv`.
2. TB/tests/tools: `sv/tb/*`, `tests/*`, `tools/pipeline_lockstep_compare.py`,
   `tools/rtl_retire_compare.py`, `tools/export_rtl_fixture.py`.
3. Docs/paper: заменить `ApplyC` на `c_active` с пометкой «историческое
   ApplyC» при первом упоминании.
4. Внешний JSON `applyC` и C#-мост **не трогать**; в инструментах оставить
   явный mapping `applyC → c_active`.
5. После переименования — полный suite, 13 `.dub`, lint/Slang.

## Когда делать

Переименование механическое, но затрагивает `besm6_core_pipe.sv`, поэтому
его нужно делать **после** слияния ветки FPU (`fpu-pipeline`) и после
закрытия 13/13 pipeline-прогона. Иначе получим конфликты в одном и том же
файле.

До этого момента в новых текстах используется формулировка
**«C-active (историческое ApplyC)»**.
