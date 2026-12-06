# BESM-6 Reference Manual — Volume 1: Basic Architecture

Version 1.0 · 03.12.2026

This volume describes the BESM-6 instruction set as implemented by the RTL in
this repository. It follows the structure of a typical ISA reference manual:
numbered chapters, instruction formats, operation pseudocode, exceptions and
an encoding appendix.

## Table of Contents

- [About this manual](#about-this-manual)
- [1. Introduction](#1-introduction)
  - [1.1. Overview of the BESM-6 ISA](#11-overview-of-the-besm-6-isa)
  - [1.2. Instruction formats](#12-instruction-formats)
  - [1.3. Assembly instruction formats](#13-assembly-instruction-formats)
  - [1.4. Conventions used in this manual](#14-conventions-used-in-this-manual)
- [2. Basic instructions](#2-basic-instructions)
  - [2.1. Programming model](#21-programming-model)
  - [2.2. Instruction overview](#22-instruction-overview)
  - [2.3. Data transfer and stack instructions](#23-data-transfer-and-stack-instructions)
  - [2.4. Arithmetic and logical instructions](#24-arithmetic-and-logical-instructions)
  - [2.5. Exponent, shift and mode instructions](#25-exponent-shift-and-mode-instructions)
  - [2.6. Index-register instructions](#26-index-register-instructions)
  - [2.7. Control-transfer instructions](#27-control-transfer-instructions)
  - [2.8. Extracodes and supervisor boundary](#28-extracodes-and-supervisor-boundary)
  - [2.9. I/O instruction](#29-io-instruction)
- [3. Exceptions and interrupts](#3-exceptions-and-interrupts)
- [4. Supervisor and extracode model](#4-supervisor-and-extracode-model)
- [Appendix A: Instruction encoding](#appendix-a-instruction-encoding)
- [Appendix B: Opcode summary](#appendix-b-opcode-summary)
- [Appendix C: Sources and verification](#appendix-c-sources-and-verification)

## About this manual

This manual covers the **architectural** behaviour of the BESM-6 CPU: which
registers and memory words change, and which exceptions are possible. It does
not describe cycle timing, pipeline hazards, electrical timing or physical
implementation.

Sources:

- RTL: `sv/rtl/common/besm6_pkg.sv`, `besm6_decoder.sv`, `besm6_core.sv`,
  `besm6_core_pipe.sv`, `besm6_fpu.sv`, `besm6_extracode.sv`;
- C# reference oracle: `C:\projects\besm6.net\src\Besm6.Architecture\Isa\Opcode.cs`,
  `InstructionCodec.cs`, `RFlags.cs`, `Besm6.Processor\Execution\*`;
- project notes: [`microarchitecture.md`](microarchitecture.md),
  [`soc.md`](soc.md), [`verification.md`](verification.md).

> **Scope.** Hosted/diagnostic RTL. `verified=false`,
> `hardwareOsBootProven=false`, `timingStatus=unknown`. This is not a
> silicon/timing sign-off.

## 1. Introduction

### 1.1. Overview of the BESM-6 ISA

BESM-6 is a 48-bit word machine with 15-bit addressing (32 768 words). It has:

- 48-bit accumulator `A`, 48-bit auxiliary/remainder `Y`;
- 6-bit mode register `R` (РАУ);
- 15-bit base register `C` with `c_active` (historical `ApplyC`);
- 15-bit instruction counter `K`, half-word selector `H`;
- 16 index/modifier registers `I[0..15]`, `I[0]≡0`, `I[15]` — stack pointer;
- supervisor state for interrupts, extracodes and protection.

Instructions are 24-bit half-words; a 48-bit word contains two instructions.
The ISA is **not** a load-store RISC: arithmetic and logical instructions read
one memory operand and update `A`/`Y`/`R`.

### 1.2. Instruction formats

#### 1.2.1. Short format

```text
 23      20 19 18 17      12 11               0
+----------+--+--+----------+-----------------+
|    r     | 0| E|  opcode  |   addr[11:0]    |
+----------+--+--+----------+-----------------+
```

| Field | Bits | Meaning |
|---|---|---|
| `r` | 23:20 | index register 0..15 |
| long | 19 | `0` for short format |
| `E` | 18 | address page select |
| `opcode` | 17:12 | 6-bit code `000..077` |
| `addr` | 11:0 | 12-bit address field |

Short address is either `000000..007777` (`E=0`) or `070000..077777`
(`E=1`).

#### 1.2.2. Long format

```text
 23      20 19 18   15 14               0
+----------+--+-------+-----------------+
|    r     | 1| opidx |    addr[14:0]   |
+----------+--+-------+-----------------+
```

| Field | Bits | Meaning |
|---|---|---|
| `r` | 23:20 | index register 0..15 |
| long | 19 | `1` for long format |
| `opidx` | 18:15 | long opcode index `0..15` |
| `addr` | 14:0 | full 15-bit address |

Long opcode = `0200 + 010*opidx` (`0200, 0210, …, 0370`).

#### 1.2.3. Effective address

```text
base = (addr_field + (c_active ? C : 0)) mod 2^15
EA   = (base + I[r]) mod 2^15
```

Special stack behaviour: if `addr_field == 0` and `r == 15`, loads use
`I[15]-1` (pop), stores use `I[15]+1` (push). Exact micro-order is in the RTL
and C# reference.

### 1.3. Assembly instruction formats

The project uses two equivalent spellings:

```text
RU:   СЛ   m, r          ; mnemonic, memory operand, index register
EN:   ADD  r, addr       ; mnemonic, index register, address field
```

Examples:

```text
СЛ   0100, 1            ; A = A + Mem[(0100 + I[1]) & 0x7FFF]
УИА  0240, 2            ; I[2] = 0240
ПБ   0300, 0            ; K = 0300
```

The canonical octal code is the primary key in this manual; the RU/EN
mnemonics are aliases.

### 1.4. Conventions used in this manual

| Notation | Meaning |
|---|---|
| `Mem[x]` | 48-bit memory word at 15-bit address `x` |
| `I[r]` | index register `r`; `I[0]=0` |
| `A`, `Y` | accumulators/registers |
| `R.Mode` | `Log`, `Mult` or `Add` |
| `K`, `H` | instruction counter and half selector |
| `Advance` | go to the next half-word (`H`/`K`) |
| `EA` | effective address (1.2.3) |
| `Operation` | pseudocode block |
| `Exceptions` | architecturally visible faults/traps |

Pseudocode uses `=` for assignment and `==` for comparison. All addresses are
reduced modulo `2^15`; all words are 48-bit.

## 2. Basic instructions

### 2.1. Programming model

#### 2.1.1. Data types

| Type | Width | Notes |
|---|---:|---|
| Word | 48 | main memory/register unit |
| Half-word | 24 | instruction |
| Address | 15 | 32 768 words |
| Floating-point | 48 | sign `[40]`, exponent `[47:41]`, mantissa `[39:0]` |

Floating-point exponent is biased by 64; mantissa is 40 bits with a possible
duplicated sign bit. Exact normalization/rounding is in `besm6_fpu.sv` and
`besm6_fpu_unit.sv`.

#### 2.1.2. Registers

| Register | Width | Description |
|---|---:|---|
| `A` | 48 | accumulator |
| `Y` | 48 | low product / remainder / old A |
| `R` | 6 | mode and flags (2.1.3) |
| `C` | 15 | base for `c_active` |
| `c_active` | 1 | add `C` to the address field |
| `K` | 15 | instruction counter |
| `H` | 1 | 0 = left half, 1 = right half |
| `I[0..15]` | 16×15 | index/modifier; `I[0]=0`, `I[15]` = stack |
| `I[14]` | 15 | extracode exchange (`I[14] = EA`) |

#### 2.1.3. Register R (РАУ)

| Bit (oct) | Name | Meaning |
|---:|---|---|
| `001` | `NormDisable` | disable normalization |
| `002` | `RoundDisable` | disable rounding |
| `004` | `Log` | logical mode |
| `010` | `Mult` | multiplicative mode |
| `020` | `Add` | additive mode |
| `040` | `OvfDisable` | disable overflow interrupt |

Mode selection:

- additive: `(R & 020) != 0`;
- multiplicative: `(R & 030) == 010`;
- logical: `(R & 034) == 004`.

Instructions that change the mode preserve `NormDisable`, `RoundDisable` and
`OvfDisable`.

#### 2.1.4. Memory and addressing

- 32 768 × 48-bit words.
- `EA` per 1.2.3.
- `I[0]` is always 0; writes to `I[0]` are dropped/normalized.
- `I[15]` is the stack pointer.

### 2.2. Instruction overview

| Group | Codes | Examples |
|---|---|---|
| Data transfer / stack | `000–003` | `ATX`, `STX`, `XTS` |
| Arithmetic / logical | `004–017`, `020–023` | `ADD`, `SUB`, `MUL`, `DIV`, `AND`, `OR` |
| Exponent / shift / mode | `024–037` | `E+X`, `ASX`, `XTR`, `RTE`, `YTA` |
| Index registers | `040–047` | `ATI`, `STI`, `ITA`, `ITS`, `MTJ` |
| Extracodes | `050–077` | `E50..E77` |
| Long control | `0200–0370` | `UTC`, `WTC`, `VTM`, `UZA`, `UJ` |
| Supervisor / I/O | `002`, `032`, `033`, `0320` | `MOD`, `EXT`, `I/O`, `IJ` |

### 2.3. Data transfer and stack instructions

##### 2.3.1. `ATX` / `ЗП` — `000`

Instruction formats:

```text
ATX   r, addr
ЗП    addr, r
```

The `ATX` instruction stores `A` at `EA`. If the encoded form is
`addr_field == 0 && r == 15`, the data stack pointer is incremented after the
store.

```text
ATX:
    EA = (addr + (c_active ? C : 0) + I[r]) & 0x7FFF
    Mem[EA] = A
    if (addr == 0 && r == 15)
        I[15] = (I[15] + 1) & 0x7FFF
```

Exceptions: memory write/protection fault.

##### 2.3.2. `STX` / `ЗПМ` — `001`

Instruction formats:

```text
STX   r, addr
ЗПМ   addr, r
```

Stores `A` at `EA`, pops the data stack and loads the popped word into `A`.

```text
STX:
    EA = (addr + (c_active ? C : 0) + I[r]) & 0x7FFF
    Mem[EA] = A
    I[15] = (I[15] - 1) & 0x7FFF
    A = Mem[I[15]]
    R.Mode = Log
```

Exceptions: memory write/read/protection fault.

##### 2.3.3. `XTS` / `СЧМ` — `003`

Instruction formats:

```text
XTS   r, addr
СЧМ   addr, r
```

Pushes `A` onto the data stack, then loads the operand.

```text
XTS:
    Mem[I[15]] = A
    I[15] = (I[15] + 1) & 0x7FFF
    EA = (addr + (c_active ? C : 0) + I[r]) & 0x7FFF
    A = Mem[EA]
    R.Mode = Log
```

Exceptions: memory write/read/protection fault.

##### 2.3.4. `XTA` / `СЧ` — `010`

Instruction formats:

```text
XTA   r, addr
СЧ    addr, r
```

```text
XTA:
    EA = (addr + (c_active ? C : 0) + I[r]) & 0x7FFF
    A = Mem[EA]
    R.Mode = Log
```

Stack form (`addr=0, r=15`) reads from `I[15]-1`. Exceptions: memory read
fault.

### 2.4. Arithmetic and logical instructions

All arithmetic instructions read `Mem[EA]` and update `A`, `Y` and the mode of
`R`. Exact FPU normalization/rounding is in the FPU implementation.

##### 2.4.1. `ADD`, `SUB`, `REVSUB`, `AMX` — `004`, `005`, `006`, `007`

Instruction formats:

```text
ADD      r, addr      ; СЛ
SUB      r, addr      ; ВЧ
REVSUB   r, addr      ; ВЧОБ
AMX      r, addr      ; ВЧАБ
```

```text
ADD:
    EA = ...; A = A + Mem[EA]; R.Mode = Add

SUB:
    EA = ...; A = A - Mem[EA]; R.Mode = Add

REVSUB:
    EA = ...; A = Mem[EA] - A; R.Mode = Add

AMX:
    EA = ...; A = |A| - |Mem[EA]| (BESM-6 absolute-difference rule)
    R.Mode = Add
```

`Y` receives the rounding/remainder information. Exceptions: overflow,
denormal/zero where applicable.

##### 2.4.2. `AND`, `OR`, `XOR` — `011`, `015`, `012`

Instruction formats:

```text
AND   r, addr      ; И
OR    r, addr      ; ИЛИ
XOR   r, addr      ; НТЖ
```

```text
AND:  EA = ...; A = A & Mem[EA]; R.Mode = Log
OR:   EA = ...; A = A | Mem[EA]; R.Mode = Log
XOR:  EA = ...; Y = A; A = A ^ Mem[EA]; R.Mode = Log
```

##### 2.4.3. `ARX` / `СЛЦ` — `013`

```text
ARX:
    EA = ...
    tmp = (A + Mem[EA]) & 0x1FFFFFFFFFFFF
    A = (tmp & (1 << 48)) ? ((tmp + 1) & 0xFFFFFFFFFFFF) : tmp
    Y = 0
    R.Mode = Mult
```

Cyclic (end-around carry) addition.

##### 2.4.4. `CHSIGN` / `ЗНАК` — `014`

```text
CHSIGN:
    EA = ...
    if (Mem[EA][40]) A = -A
    R.Mode = Add
```

##### 2.4.5. `MUL` / `УМН` — `017`

```text
MUL:
    EA = ...
    (A, Y) = A * Mem[EA]          ; 48x48 split result
    R.Mode = Mult
```

##### 2.4.6. `DIV` / `ДЕЛ` — `016`

```text
DIV:
    EA = ...
    A = A / Mem[EA]
    Y = remainder
    R.Mode = Mult
```

Exceptions: division by zero/denormal — trap/overflow per FPU.

##### 2.4.7. `PACK`, `UNPACK`, `COUNT`, `ANX` — `020`–`023`

Instruction formats:

```text
PACK    r, addr     ; СБР
UNPACK  r, addr     ; РЗБ
COUNT   r, addr     ; ЧЕД
ANX     r, addr     ; НЕД
```

```text
PACK:    A = pack(A, Mem[EA]);       R.Mode = Log
UNPACK:  A = unpack(A, Mem[EA]);     R.Mode = Log
COUNT:   A = cyclic_add(count_ones(A), Mem[EA]); R.Mode = Log
ANX:     A = cyclic_add(highest_bit(A), Mem[EA]); R.Mode = Log
```

### 2.5. Exponent, shift and mode instructions

##### 2.5.1. `E+X`, `E−X`, `E+N`, `E−N` — `024`, `025`, `034`, `035`

```text
E+X:  A = A with exponent += Mem[EA][47:41] - 64
E-X:  A = A with exponent -= Mem[EA][47:41] - 64
E+N:  A = A with exponent += EA[6:0] - 64
E-N:  A = A with exponent -= EA[6:0] - 64
R.Mode = Mult
```

##### 2.5.2. `ASX`, `ASN` — `026`, `036`

```text
ASX:  A/Y = shift(A/Y, signed(Mem[EA][47:41]) - 64); R.Mode = Log
ASN:  A/Y = shift(A/Y, signed(EA[6:0]) - 64);       R.Mode = Log
```

##### 2.5.3. `XTR`, `NTR` — `027`, `037`

```text
XTR:  R = Mem[EA][46:41]
NTR:  R = EA[5:0]
```

##### 2.5.4. `RTE` / `СЧРЖ` — `030`

```text
RTE:
    A = (R & EA[6:0]) << 41
    R.Mode = Log
```

##### 2.5.5. `YTA` / `СЧМР` — `031`

```text
YTA:
    if (R.Mode == Log) A = Y
    else {
        A = (A & ~0x1FFFFFFFFFF) | (Y & 0xFFFFFFFFFF)
        A = add_exponent(A, EA[6:0] - 64)
        Y unchanged
    }
```

### 2.6. Index-register instructions

##### 2.6.1. `ATI`, `ITA` — `040`, `042`

```text
ATI:  I[EA & 15] = A[14:0]; I[0] = 0
ITA:  A = I[EA & 15]; R.Mode = Log
```

##### 2.6.2. `STI`, `ITS` — `041`, `043`

```text
ITS:
    Mem[I[15]] = A
    I[15] = (I[15] + 1) & 0x7FFF
    A = I[EA & 15]
    R.Mode = Log

STI:
    target = EA & 15
    I[target] = A[14:0]
    load_addr = (target == 15) ? A : ((I[15] - 1) & 0x7FFF)
    if (target != 15) I[15] = load_addr
    A = Mem[load_addr]
    publish target register
    R.Mode = Log
```

Supervisor form may address 32 modifier registers; user form uses 16.

##### 2.6.3. `MTJ`, `J+M` — `044`, `045`

```text
MTJ:  I[addr & 15] = I[r]; I[0] = 0
J+M:  I[addr & 15] = (I[addr & 15] + I[r]) & 0x7FFF; I[0] = 0
```

### 2.7. Control-transfer instructions

##### 2.7.1. `UTC`, `WTC` — `0220`, `0230`

```text
UTC:  C = EA; c_active = 1

WTC:  C = Mem[EA] & 0x7FFF
      if (C != 0) c_active = 1
```

##### 2.7.2. `VTM`, `UTM` — `0240`, `0250`

```text
VTM:  I[r] = addr_field; I[0] = 0
UTM:  I[r] = EA;          I[0] = 0
```

##### 2.7.3. `UZA`, `U1A` — `0260`, `0270`

```text
UZA:
    Y = A
    if (Add  && A[40] == 0) branch(EA)
    if (Mult && A[47] != 0) branch(EA)
    if (Log  && A == 0)     branch(EA)

U1A:
    Y = A
    if (Add  && A[40] != 0) branch(EA)
    if (Mult && A[47] == 0) branch(EA)
    if (Log  && A != 0)     branch(EA)
```

`branch(target)`: `K = target; H = 0`.

##### 2.7.4. `UJ` — `0300`

```text
UJ:  K = EA; H = 0
```

##### 2.7.5. `VJM` — `0310`

```text
VJM:
    I[r] = (K + (H ? 1 : 0)) & 0x7FFF
    I[0] = 0
    K = addr_field
    H = 0
```

##### 2.7.6. `VZM`, `V1M`, `S36` — `0340`, `0350`, `0360`

```text
VZM: if (I[r] == 0) { K = addr; H = 0 }
V1M: if (I[r] != 0) { K = addr; H = 0 }
S36: same as VZM
```

##### 2.7.7. `VLM` / `ЦИКЛ` — `0370`

```text
VLM:
    if (I[r] != 0) {
        I[r] = (I[r] + 1) & 0x7FFF
        K = addr
        H = 0
    }
```

##### 2.7.8. `STOP` — `0330`

```text
STOP: halted = true
```

Architectural state is preserved.

### 2.8. Extracodes and supervisor boundary

Extracodes `050..077` and long `0200/0210` do not contain service semantics in
the CPU. They form a supervisor trap/vector boundary.

Instruction formats:

```text
E50..E77  r, addr
S20/S21   r, addr
```

Operation:

```text
EXTRACODE:
    EA = (addr + I[r]) & 0x7FFF
    I[14] = EA
    save K/H and supervisor state
    enter supervisor
    vector = 0x140 + opcode      ; 050..077
    vector = 0x170 / 0x171       ; 0200 / 0210
```

Service mapping in the hosted profile:

| Code | Service |
|---|---|
| `050..056` | math (`besm6_math`) |
| `057` | tape/file assignment and transfer |
| `064` | print/formatting (`besm6_print`) |
| `070`,`071` | drum/disk/terminal (`besm6_media`) |
| `074` | halt/ABI |
| `060`,`062`,`066` | explicit trap |
| `077` | guest MMIO |

After a successful extracode the CPU performs `SetLogical()`: the mode bits of
`R` become `Log`; `NormDisable`, `RoundDisable` and `OvfDisable` are preserved.
If no service is present, the result is a trap/unsupported, never a fabricated
`done`.

See [`soc.md`](soc.md) for the full CPU↔service contract.

### 2.9. I/O instruction

##### 2.9.1. `I/O` / `СЧП` / `увв` — `033`

Instruction format:

```text
I/O   r, addr
```

```text
I/O:
    EA = (addr + (c_active ? C : 0) + I[r]) & 0x7FFF
    if (!supervisor) trap
    dispatch to device/controller by EA
    A may be updated by the device
```

In the machine wrapper this is the media/print dispatch path; in the CPU-only
model it is a privileged boundary. Unknown device addresses trap, not a silent
success.

## 3. Exceptions and interrupts

| Situation | Behaviour |
|---|---|
| Unknown/reserved opcode | `unsupported`/trap, not NOP |
| Privileged instruction in user mode | trap/vector |
| Division by zero/denormal | FPU trap/overflow |
| Overflow | FPU overflow; interrupt if `OvfDisable=0` |
| Fetch/operand memory fault | precise fault; instruction does not commit |
| Extracode without service | trap/unsupported, no fake `done` |
| Write to `I[0]` | ignored/normalized to 0 |
| Stack underflow/overflow | modulo-`2^15` pointer, no hardware guard |

Interrupt entry and supervisor return are described in
[`soc.md`](soc.md) and [`microarchitecture.md`](microarchitecture.md) §7.

## 4. Supervisor and extracode model

The CPU publishes a clean extracode bus:

```text
xc_req, xc_opcode, xc_ea, xc_m14, xc_a, xc_r,
xc_return_k/h, xc_supervisor, xc_privileged
```

The service side returns `done/a/a_we/r/r_we/halt/trap/unsupported`. The CPU
owns only the transfer decision; it never invents a service result. This is the
same split used by SIMH, where extracodes vector to a guest handler.

## Appendix A: Instruction encoding

### A.1. Short format

| Bits | Field |
|---|---|
| 23:20 | `r` |
| 19 | `0` (short) |
| 18 | `E` |
| 17:12 | `opcode[5:0]` |
| 11:0 | `addr[11:0]` |

### A.2. Long format

| Bits | Field |
|---|---|
| 23:20 | `r` |
| 19 | `1` (long) |
| 18:15 | `opidx[3:0]` |
| 14:0 | `addr[14:0]` |

### A.3. Worked example

`СЛ 0100, 1` — `ADD`, `r=1`, `addr=0100` (octal 100 = 64):

```text
raw24 = (1 << 20) | (004 << 12) | 0100
      = 0x100000 | 0x4000 | 0x40
      = 0x104040
```

### A.4. Half-word selection

```text
H=0 -> instruction = word[47:24]   (left half)
H=1 -> instruction = word[23:0]    (right half)
```

## Appendix B: Opcode summary

### B.1. Short codes `000..037`

| Code | RU | EN | Group |
|---:|---|---|---|
| `000` | ЗП | ATX | data |
| `001` | ЗПМ | STX | data/stack |
| `002` | РЕГ | MOD | supervisor |
| `003` | СЧМ | XTS | data/stack |
| `004` | СЛ | ADD | arithmetic |
| `005` | ВЧ | SUB | arithmetic |
| `006` | ВЧОБ | REVSUB | arithmetic |
| `007` | ВЧАБ | AMX | arithmetic |
| `010` | СЧ | XTA | data |
| `011` | И | AND | logical |
| `012` | НТЖ | XOR | logical |
| `013` | СЛЦ | ARX | arithmetic |
| `014` | ЗНАК | CHSIGN | arithmetic |
| `015` | ИЛИ | OR | logical |
| `016` | ДЕЛ | DIV | arithmetic |
| `017` | УМН | MUL | arithmetic |
| `020` | СБР | PACK | bit |
| `021` | РЗБ | UNPACK | bit |
| `022` | ЧЕД | COUNT | bit |
| `023` | НЕД | ANX | bit |
| `024` | СЛП | E+X | exponent |
| `025` | ВЧП | E−X | exponent |
| `026` | СД | ASX | shift |
| `027` | РЖ | XTR | mode |
| `030` | СЧРЖ | RTE | mode |
| `031` | СЧМР | YTA | mode |
| `032` | ЗПП | EXT | I/O |
| `033` | СЧП | I/O | I/O |
| `034` | СЛПА | E+N | exponent |
| `035` | ВЧПА | E−N | exponent |
| `036` | СДА | ASN | shift |
| `037` | РЖА | NTR | mode |

### B.2. Index codes `040..047`

| Code | RU | EN | Group |
|---:|---|---|---|
| `040` | УИ | ATI | index |
| `041` | УИМ | STI | index/stack |
| `042` | СЧИ | ITA | index |
| `043` | СЧИМ | ITS | index/stack |
| `044` | УИИ | MTJ | index |
| `045` | СЛИ | J+M | index |
| `046` | СОП | — | reserved |
| `047` | Э47 | — | reserved |

### B.3. Extracodes `050..077`

| Code | RU | EN | Service |
|---:|---|---|---|
| `050..056` | Э50..Э56 | E50..E56 | math |
| `057` | Э57 | E57 | tape/file |
| `060` | Э60 | E60 | trap |
| `061` | Э61 | E61 | system/guest |
| `062` | Э62 | E62 | trap |
| `063` | Э63 | E63 | native dispatch |
| `064` | Э64 | E64 | print |
| `065` | Э65 | E65 | tables |
| `066` | Э66 | E66 | trap |
| `067` | Э67 | E67 | debug/watch |
| `070` | Э70 | E70 | drum/disk |
| `071` | Э71 | E71 | terminal |
| `072` | Э72 | E72 | system/guest |
| `073` | Э73 | E73 | system/guest |
| `074` | Э74 | E74 | halt/ABI |
| `075` | Э75 | E75 | intercept |
| `076` | Э76 | E76 | system/guest |
| `077` | Э77 | E77 | guest MMIO |

### B.4. Long codes `0200..0370`

| Code | RU | EN | Group |
|---:|---|---|---|
| `0200` | Э20 | S20 | extracode |
| `0210` | Э21 | S21 | extracode |
| `0220` | МОДА | UTC | control |
| `0230` | МОД | WTC | control |
| `0240` | УИА | VTM | index |
| `0250` | СЛИА | UTM | index |
| `0260` | ПО | UZA | branch |
| `0270` | ПЕ | U1A | branch |
| `0300` | ПБ | UJ | branch |
| `0310` | ПВ | VJM | branch |
| `0320` | ВЫПР | IJ | supervisor |
| `0330` | СТОП | STOP | control |
| `0340` | ПИО | VZM | branch |
| `0350` | ПИНО | V1M | branch |
| `0360` | Э36 | S36 | branch |
| `0370` | ЦИКЛ | VLM | branch |

## Appendix C: Sources and verification

- RTL: `sv/rtl/common/besm6_pkg.sv`, `besm6_decoder.sv`, `besm6_core.sv`,
  `besm6_core_pipe.sv`, `besm6_fpu.sv`, `besm6_fpu_unit.sv`.
- C# oracle: `Opcode.cs`, `InstructionCodec.cs`, `RFlags.cs`,
  `Besm6.Processor\Execution\*`.
- Tests: `tests/test_besm6_rtl.py`, `test_besm6_core_pipe_lockstep.py`,
  `test_besm6_core_pipe_isa_sweep.py`, `test_besm6_machine_pipe_dub.py`.
- End-to-end: 13/13 golden/pipeline exact - see [`verification.md`](verification.md).

**Non-claims.** This manual is architectural documentation, not a timing
sign-off, not a silicon proof and not a native-OS-boot proof.
`verified=false`, `hardwareOsBootProven=false`, `timingStatus=unknown` remain in
force.
