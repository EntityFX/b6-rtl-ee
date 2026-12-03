# Microinstruction ISA / ISA микрокоманд

Phase 0: fixed 64-bit word, one micro-op per clock. The sequencer only
decodes control; the datapath is external and hardwired. / Phase 0:
фиксированное 64-битное слово, одна микрокоманда за такт. Секвенсор
декодирует только управление; datapath внешний и hardwired.

## Word layout / Формат слова

LSB is bit 0. The assembler packs the fields exactly as shown.

| Bits / Биты | Width | Field / Поле | Meaning / Смысл |
|---|---:|---|---|
| `[63:60]` | 4 | `op` | Opcode / код операции |
| `[59:57]` | 3 | `cond` | Condition / условие |
| `[56:45]` | 12 | `next` | Branch/call target; otherwise ignored / цель перехода/вызова, иначе игнорируется |
| `[44:41]` | 4 | `dst` | Destination register / регистр-приёмник |
| `[40:37]` | 4 | `src_a` | First source / первый источник |
| `[36:33]` | 4 | `src_b` | Second source / второй источник |
| `[32:17]` | 16 | `imm` | Immediate / непосредственный операнд |
| `[16:10]` | 7 | `service` | Service/extracode number / номер сервиса |
| `[9:0]` | 10 | `flags` | Reserved datapath flags / резерв флагов datapath |

Total: 4 + 3 + 12 + 4 + 4 + 4 + 16 + 7 + 10 = 64 bits.

Register fields are 4-bit (`r0..r15`, `M0 = 0` convention belongs to the
datapath, not the sequencer). / Поля регистров 4-битные; соглашение `M0 = 0`
относится к datapath, а не к секвенсору.

`flags[9:0]` is encoded but reserved in Phase 0: the assembler writes zero
and the sequencer only forwards the field. / `flags[9:0]` кодируется, но в
Phase 0 зарезервировано: ассемблер пишет 0, секвенсор только выдаёт поле.

## Opcodes / Коды операций

| Mnemonic | Code | RU | EN |
|---|---:|---|---|
| `NOP` | 0 | Ничего не делает, переход к следующей | No operation, advance |
| `MOVE` | 1 | `dst <- src_a` или `dst <- imm` | Copy register/immediate |
| `ALU` | 2 | `dst <- src_a op src_b/imm` (операция задаётся datapath) | ALU operation selected by datapath |
| `MEM_RD` | 3 | `dst <- mem[src_a + src_b/imm]` | Memory read |
| `MEM_WR` | 4 | `mem[src_a + imm] <- src_b` | Memory write (Phase 0 offset = immediate) |
| `SERVICE` | 5 | Вызов сервиса/экстракода `service` | Service/extracode call |
| `WAIT` | 6 | Ждать `cond`; при таймауте — fault | Wait for condition; timeout = fault |
| `BRANCH` | 7 | Переход на `next`, если `cond` | Conditional branch |
| `CALL` | 8 | Положить `PC+1` в стек и перейти на `next` при `cond` | Conditional call |
| `RET` | 9 | Вернуться по вершине стека | Return from call |
| `HALT` | 10 (`0xA`) | Штатное завершение level, импульс `done` | Normal completion |
| `TRAP` | 11 (`0xB`) | Явный trap, импульс `fault` | Explicit trap/fault |

Codes 12–15 are reserved and cause `ILLEGAL_OP` fault if fetched. /
Коды 12–15 зарезервированы; при выборке дают fault `ILLEGAL_OP`.

## Conditions / Условия

| Name | Code | RU | EN |
|---|---:|---|---|
| `ALWAYS` | 0 | Всегда истинно | Always true |
| `ZERO` | 1 | Вход `cond_zero_i` | Zero input |
| `NZERO` | 2 | Вход `cond_nzero_i` | Non-zero input |
| `CARRY` | 3 | Вход `cond_carry_i` | Carry input |
| `BUSY` | 4 | Вход `cond_busy_i` | Busy input |
| `DONE` | 5 | Вход `cond_done_i` | Done input |
| `ERROR` | 6 | Вход `cond_error_i` | Error input |

Code 7 is reserved; a fetched reserved condition evaluates false in Phase 0.
The assembler rejects unknown condition names. / Код 7 зарезервирован;
в Phase 0 резервное условие считается ложным. Ассемблер не принимает
неизвестные имена условий.

`cond` is meaningful for `WAIT`, `BRANCH`, and `CALL`. Other opcodes should
use `ALWAYS`; the sequencer ignores their condition field. /
`cond` имеет смысл для `WAIT`, `BRANCH`, `CALL`. Для остальных команд
секвенсор поле условия игнорирует.

## Sequencing / Порядок выполнения

- **Micro-PC**: 12 bits, addresses `0x000..0xFFF` (4096 words).
- **One micro-op per clock** with the Phase 0 combinational ROM interface:
  `rom_addr_o = PC`, `rom_data_i` must be valid in the same cycle.
- **Default successor**: `PC+1` for `NOP`, `MOVE`, `ALU`, `MEM_RD`,
  `MEM_WR`, `SERVICE`.
- **BRANCH**: if `cond` true then `PC <- next`, else `PC <- PC+1`.
- **CALL**: if `cond` true then push `PC+1`, `PC <- next`; else `PC+1`.
- **RET**: pop the 12-bit return address into `PC`.
- **WAIT**: if `cond` true then `PC <- PC+1`; otherwise stay on the same
  micro-PC and re-evaluate `cond` every clock until true or timeout.
- **HALT**: `done_o` pulses for one clock, `busy_o` drops, state -> idle.
- **TRAP**: `fault_o` pulses for one clock with code `TRAP`, `busy_o` drops.
- `next` is ignored by non-branch/call opcodes (the assembler still fills
  `PC+1` so the word is deterministic).

## Entry, reset, start / Вход, сброс, запуск

- `rst` (asynchronous in RTL) clears PC, stack pointer, wait counter and
  state; PC becomes 0.
- `entry_i` is loaded on the clock edge that accepts `start_i`.
- `start_i` is level-sensitive. It is accepted only in idle and ignored
  while busy; holding it high after completion can start a new level.
- `clear_i` is a synchronous abort: it returns to idle, clears the stack,
  wait counter and busy, and produces no `done`/`fault`.
- `clear_i` has priority over `start_i` on the same edge.

## CALL stack / Стек вызовов

- Depth: **4** entries of 12 bits.
- `CALL` pushes `PC+1`. A fifth nested call faults with `CALL_OVERFLOW`.
- `RET` with an empty stack faults with `RET_UNDERFLOW`.
- The stack is cleared by reset, `clear_i`, and on a new `start_i`.
- There is no stack output in Phase 0; depth is observable through fault
  tests only.

## WAIT and timeout / WAIT и таймаут

- The first evaluation of a `WAIT` with `cond` false starts the wait counter
  at 1 and enters the wait state.
- Each further clock increments the counter; the condition is checked before
  the timeout check, so a condition that becomes true on the limit cycle
  succeeds.
- Limit: `wait_limit_i` when non-zero, otherwise parameter `WAIT_LIMIT`
  (default 1024). Zero input selects the parameter; a zero parameter is not
  useful and should be avoided.
- Reaching the limit without `cond` raises `WAIT_TIMEOUT` (`fault_o` pulse,
  code 1) and returns to idle. A `WAIT` can never hang the sequencer.

## Fault codes / Коды ошибок

| Code | Name | RU |
|---:|---|---|
| 0 | `NONE` | Нет ошибки |
| 1 | `WAIT_TIMEOUT` | Истёк лимит WAIT |
| 2 | `CALL_OVERFLOW` | Переполнение стека вызовов |
| 3 | `RET_UNDERFLOW` | RET при пустом стеке |
| 4 | `TRAP` | Явная команда TRAP |
| 5 | `ILLEGAL_OP` | Зарезервированный opcode |

`fault_code_o` keeps the last fault until reset, clear, or the next start.

## Assembler syntax / Синтаксис ассемблера

One micro-op per line. `#` at line start or followed by whitespace begins a
comment; `#123`, `#0x1f`, `#0o17` are immediates. Labels end with `:` and
may share a line with an op. Mnemonics and condition names are
case-insensitive; labels are case-sensitive. / Одна микрокоманда на строку.
`#` в начале строки или перед пробелом — комментарий; `#123`, `#0x1f`,
`#0o17` — непосредственные операнды. Метка заканчивается `:` и может
стоять в одной строке с командой. Мнемоники и условия регистронезависимы;
метки регистрозависимы.

```
        .entry  start
        .org    0x10          # optional; forward only, pads with zero words

start:
        BRANCH  nzero, flush  # cond, target
        CALL    always, sub
        WAIT    done
        RET
        HALT
        TRAP
```

Operands by opcode:

| Opcode | Operands | Encoding notes |
|---|---|---|
| `NOP` | — | — |
| `MOVE` | `dst, src` | `src` = `rN` or immediate |
| `ALU` | `dst, src_a, src_b` | `src_b` = `rN` or immediate |
| `MEM_RD` | `dst, base, offset` | `offset` = `rN` or immediate |
| `MEM_WR` | `base, data, offset` | `offset` must be immediate in Phase 0 |
| `SERVICE` | `service, dst, src_a, src_b` | `service` = decimal/`0x`/`0o` |
| `WAIT` | `cond` | condition name |
| `BRANCH` | `cond, target` | target = label or 12-bit address |
| `CALL` | `cond, target` | target = label or 12-bit address |
| `RET` | — | — |
| `HALT` | — | — |
| `TRAP` | — | — |

Immediates are unsigned 16-bit (`0..65535`). Registers are `r0..r15`.
Service numbers are `0..127`. Branch/call targets are labels or absolute
addresses `0..4095`.

The assembler fills `next = PC+1` by default and the branch/call target
otherwise. `flags = 0` in Phase 0.

Output: one 16-hex-digit word per line, `$readmemh`-compatible, plus an
optional JSON symbol map (`entry`, `entry_pc`, `words`, `symbols`).
