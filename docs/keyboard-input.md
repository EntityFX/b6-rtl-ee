# Keyboard and terminal input for the BESM-6 video UI

Status: **RTL and simulation only**.  No real PS/2 adapter, USB host, board
pinout, bitstream or on-board keyboard input is claimed.

This document defines the keyboard/input subsystem used by a future video UI
and terminal:

- a PS/2 device-to-host receiver for a PS/2 keyboard on a PMOD/2x20P header;
- three debounced Dock user keys that cycle the video page;
- a UART terminal key mapper for the onboard USB-JTAG/UART.

The blocks are now wired into the Tang board tops by
[`tang-video-ui.md`](tang-video-ui.md): `besm6_input_frontend` instantiates
`besm6_ps2_rx`, `besm6_ui_keys`, `besm6_uart_key` and `besm6_tang_input`, which
combines their page/terminal events; `besm6_tang_video_ui` instantiates the
frontend with its `ENABLE_INPUT` parameter.  The board tops expose `key_i`, the
PS/2 pair and the snooped UART receiver.  See that document for the CDC and
clock policy; the blocks themselves are unchanged.

## 1. Board reality on the Tang Mega 60K/138K Dock

The 60K and 138K Dock share the same dockboard (`TANG MEGA NEO`).  It has:

- **no PS/2 connector** and **no USB host port**;
- an onboard **USB-JTAG/UART** bridge, which appears as a PC COM port;
- **PMOD / 2x20P** expansion headers;
- **three user keys** plus a reconfiguration button;
- HDMI/DVI TX pins, plus the merged text video/UI core (RTL/simulation only).

Practical input paths, in order of effort:

1. **UART terminal on a PC** through the onboard USB-JTAG/UART.  This is the
   only path that needs no extra hardware, a cable and a terminal program
   (`115200 8N1`, no flow control).
2. **PS/2 keyboard through a PMOD/2x20P adapter**.  A PS/2 breakout, a 3.3 V
   level shifter (PS/2 is commonly 5 V open-collector), or a USB-to-PS/2
   adapter can be used.  The FPGA side is 3.3 V; do not feed 5 V into a
   non-tolerant bank.
3. **Three Dock user keys** for page switching without any keyboard.

The three user-key locations are now real in
[`fpga/tang60k/tang60k_dock.cst`](../fpga/tang60k/tang60k_dock.cst) and
[`fpga/tang138k/tang138k_dock.cst`](../fpga/tang138k/tang138k_dock.cst)
(AB13/Y12/AA13) and are listed in
[`docs/tangconsole-138k-pinout.md`](tangconsole-138k-pinout.md).  The keys are active-low, so the
active-high `rst_btn_i` needs an inverter in the board wrapper.  The legacy
[`fpga/tang60k/tang60k_keyboard_placeholder.cst`](../fpga/tang60k/tang60k_keyboard_placeholder.cst)
still uses **fake pin numbers** for the optional PS/2 pair and reset key; the
PMOD/2x20P header map is not in Sipeed's all-pin CST and must be taken from
the dockboard schematic before use.

## 2. RTL blocks

### 2.1 `besm6_ps2_rx` - PS/2 receiver

File: [`sv/rtl/input/besm6_ps2_rx.sv`](../sv/rtl/input/besm6_ps2_rx.sv)

Receives only the device-to-host direction.  It never drives PS/2 clock or
data and never sends host commands (no reset, no scan-code-set selection, no
LED commands).

```
clk, rst
ps2_clk_i, ps2_data_i       open-drain bus, idle high

key_valid_o                 one-cycle key event
key_code_o[7:0]             set-2 make/break code
key_ext_o                   0xE0 extended-key prefix was present
key_release_o               0xF0 break prefix was present
frame_error_o               one-cycle bad start/stop/parity
```

Protocol details:

- PS/2 clock and data pass through two-flop synchronizers.
- The synchronized clock is filtered for `FILTER_CYCLES` (default 2) `clk`
  cycles; a falling edge after that filter samples the synchronized data line.
- 11-bit frame: start `0`, eight data bits LSB first, odd parity, stop `1`.
  The parity check is `(^data) ^ parity == 1`.
- Start, stop or parity failure sets `frame_error_o` for one cycle, emits no
  key, and clears pending prefix state.
- Set 2 prefixes: `0xE0` marks an extended key, `0xF0` marks a release.  Thus
  `E0 75` is an extended make and `E0 F0 75` an extended release.
- Protocol bytes `FA` (ACK), `AA` (BAT), `FC` (resend), `FD`, `FE` and `EE`
  (echo) are filtered and never reported as keys.
- `E1` (Pause/Break prefix) is consumed, but its multi-byte sequence is
  **not decoded**.  Do not rely on Pause/Break.
- There is no typematic repeat suppression: the keyboard decides repeats and
  the receiver reports every make/break event it sees.

`FILTER_CYCLES=1` disables the glitch filter.  At 33 MHz the filter is only a
few tens of nanoseconds and does not replace the keyboard's own timing.

### 2.2 `besm6_ui_keys` - three Dock keys

File: [`sv/rtl/input/besm6_ui_keys.sv`](../sv/rtl/input/besm6_ui_keys.sv)

```
clk, rst
key_i[2:0]                  raw active-low user keys
reset_key_i                 optional reset key, tie inactive

page_sel_o[1:0]             0=АЦПУ, 1=Терминал, 2=Debug
key_pressed_o[2:0]          one-cycle debounced press per key
reset_req_o                 one-cycle optional reset pulse
```

Default key mapping:

| Key | Action |
|---|---|
| `key_i[0]` | next: `0 -> 1 -> 2 -> 0` |
| `key_i[1]` | previous: `0 -> 2 -> 1 -> 0` |
| `key_i[2]` | home: `-> 0` |

`reset_key_i` only emits `reset_req_o`; it does not move the page.  For the
default active-low wiring, tie it to `1'b1` when unused.

Debounce: the synchronized pin must differ from the stable state for
`DEBOUNCE_CYCLES` consecutive `clk` cycles.  The default `330_000` is about
10 ms at 33 MHz.  A press event is emitted once per idle-to-pressed
transition; holding a key does not repeat.  A bounce restarts the counter.

### 2.3 `besm6_uart_key` - UART terminal keys

File: [`sv/rtl/input/besm6_uart_key.sv`](../sv/rtl/input/besm6_uart_key.sv)

This block wraps the existing [`besm6_uart`](../sv/rtl/soc/besm6_uart.sv) receiver
and adds terminal mapping.  The divider is `CLK_HZ / BAUD`; with the board
clock and `BAUD=115200` this is 286, about +0.16 % from the ideal baud rate.
`DIV_W=16` matches the existing UART divider port.

```
clk, rst
uart_rx_i

page_sel_o[1:0]             direct page from F1/F2/F3
char_o[7:0]                 last printable byte (0x20..0x7E)
char_valid_o                one-cycle printable-byte pulse
special_o[2:0]              one-cycle special event (see below)
special_valid_o             qualifier for special_o
raw_o[7:0], raw_valid_o     raw received byte for menus/diagnostics
frame_error_o               one-cycle bad stop bit
```

Special event encoding (`special_o`):

| Value | Event |
|---:|---|
| 0 | none |
| 1 | Enter (CR `0x0D` or LF `0x0A`) |
| 2 | Backspace (BS `0x08` or DEL `0x7F`) |
| 3 | ESC (bare escape followed by an unrecognized byte) |
| 4 | Tab (`0x09`) |
| 5 | F1 |
| 6 | F2 |
| 7 | F3 |

F1/F2/F3 select a page directly and also emit the matching special event:

| Key | Page | Primary sequence | Alternate sequence |
|---|---|---|---|
| F1 | 0 (АЦПУ) | `ESC O P` | `ESC [ 1 1 ~` |
| F2 | 1 (Терминал) | `ESC O Q` | `ESC [ 1 2 ~` |
| F3 | 2 (Debug) | `ESC O R` | `ESC [ 1 3 ~` |

The first form is the xterm SS3 form; the second is the Linux-console CSI
form.  Both are accepted on purpose.  Other CSI sequences (arrows, Home/End,
F4+, modifier forms) are consumed and ignored.  A bare ESC followed by an
unrecognized byte emits special `ESC` and drops that byte.  There is no escape
timeout: after an ESC byte the parser waits for the next byte.  Other control
bytes below `0x20` are ignored.  A UART byte with a bad stop bit raises
`frame_error_o`, is visible on `raw_o`, and never becomes a character or
special event.

## 3. Unified consumer interface

The clean system-level interface is:

```
page_sel_o[1:0]     video page, level
char_o[7:0]         printable terminal byte
char_valid_o        one-cycle char_o valid
special_o[2:0]      one-cycle special event
special_valid_o     special_o valid
```

Recommended consumer policy:

- Treat `page_sel_o` as the current video page; it changes on a UI key press
  or an F1/F2/F3 terminal sequence.
- On `char_valid_o`, append `char_o` to the terminal input FIFO/stream.
- On `special_valid_o`, act on Enter/Backspace/Tab/F1-F3.  F1-F3 also change
  `page_sel_o`, so a consumer may ignore the special event or use it to
  acknowledge the page switch.
- PS/2 events are scancodes, not ASCII.  A PS/2-to-ASCII table is intentionally
  out of scope here.  Use the UART terminal for text input until such a table
  and layout handling are added.

For a design that accepts both PS/2 and UART F-keys, the PS/2 set-2 make codes
are `F1=0x05`, `F2=0x06`, `F3=0x04`.  The following small glue gives the same
direct-page policy as `besm6_uart_key`; ignore release events and extended
codes:

```systemverilog
always_ff @(posedge clk or posedge rst) begin
  if (rst) begin
    page_sel_q <= 2'd0;
  end else if (ps2_key_valid && !ps2_key_release && !ps2_key_ext) begin
    case (ps2_key_code)
      8'h05: page_sel_q <= 2'd0;  // F1
      8'h06: page_sel_q <= 2'd1;  // F2
      8'h04: page_sel_q <= 2'd2;  // F3
      default: ;
    endcase
  end else if (ui_key_pressed[0]) begin
    page_sel_q <= (page_sel_q == 2'd2) ? 2'd0 : page_sel_q + 2'd1;
  end else if (ui_key_pressed[1]) begin
    page_sel_q <= (page_sel_q == 2'd0) ? 2'd2 : page_sel_q - 2'd1;
  end else if (ui_key_pressed[2]) begin
    page_sel_q <= 2'd0;
  end
end
```

If the UART F-key path is also used, give it priority over the PS/2 glue and
drive the same `page_sel_q`.  Add a one-entry terminal RX FIFO before the
consumer if the terminal can burst faster than the video/terminal logic.

## 4. Board integration notes

- The Tang tops now expose `ps2_clk_i`, `ps2_data_i`, `key_i[2:0]`, the
  active-low `dock_rst_n_i` and the 50 MHz `clk_50m_i`.  `besm6_tang_video_ui`
  instantiates `besm6_ps2_rx`, `besm6_ui_keys` and `besm6_uart_key`;
  `besm6_tang_input` combines their page/terminal events.  See
  [`tang-video-ui.md`](tang-video-ui.md).
- Instantiate the keyboard blocks with the board SoC clock
  (`CLK_HZ=33_000_000` with a 33 MHz PLL, or the 25 MHz divide-by-2 stub) and
  `BAUD=115200`.  The UART receiver shares the same physical `uart_rx_i` as the
  existing console UART; this branch uses two parallel receivers, each with the
  same divider.
- PS/2 is open-drain and idle high.  Enable pull-ups on the FPGA pins or fit
  external pull-ups; use a level shifter if the keyboard/adapter drives 5 V.
- The three user keys are on the Dock and are normally active-low.  Confirm
  the polarity and pin numbers from the schematic; set `ACTIVE_LOW=0` if the
  carrier inverts them.
- Update the CST from the actual Dock schematic.  The active key pins are in
  `fpga/tang60k/tang60k_dock.cst` / `fpga/tang138k/tang138k_dock.cst`; the
  optional PS/2 pins are still unassigned because the PMOD/2x20P header map
  is not in Sipeed's all-pin CST.

## 5. Verification

Directed Icarus testbenches:

- [`sv/tb/tb_besm6_ps2_rx.sv`](../sv/tb/tb_besm6_ps2_rx.sv): F1 make
  (`0x05`), `A` make (`0x1C`), `A` release (`F0 1C`), extended make/break
  (`E0 75`, `E0 F0 75`), protocol-byte filtering, parity error, bad stop and
  prefix recovery after an error;
- [`sv/tb/tb_besm6_ui_keys.sv`](../sv/tb/tb_besm6_ui_keys.sv): next/previous/
  home page policy, bounce rejection, long-hold single press, optional reset
  key;
- [`sv/tb/tb_besm6_uart_key.sv`](../sv/tb/tb_besm6_uart_key.sv): printable
  bytes, Enter/Backspace/Tab, F1/F2/F3 in both escape forms, page selection,
  ignored CSI/control bytes and a bad-stop frame.

Run:

```powershell
python -X utf8 -m pytest tests/test_besm6_keyboard.py -v
```

Result on this branch: **10 passed** (7 source checks, 3 Icarus simulations).
These are simulation tests only; they do not prove a real PS/2 adapter, a
USB host, a pinout, timing closure or board-level keyboard input.

## 6. Resource estimate

Yosys `synth_gowin -family gw5a` mapping of each block (not a fit, not a
place-and-route, not an fmax claim):

| Block | FF | LUT1..LUT4 primitives | MUX2_LUT5..8 | Notes |
|---|---:|---:|---:|---|
| `besm6_ps2_rx` | 35 | 56 | 27 | synchronizers, filter, 11-bit FSM, set-2 prefixes |
| `besm6_ui_keys` | 94 | 99 | 9 | four debounce counters (default 19-bit) |
| `besm6_uart_key` | 71 | 137 | 11 | existing 8N1 receiver + terminal FSM |
| **total** | **200** | **292** | **47** | order-of-magnitude estimate |

The debounce counters dominate `besm6_ui_keys`; reducing `DEBOUNCE_CYCLES`
below 2^17 would save a few dozen FFs.  The UART numbers include the existing
receiver.  The real Gowin fit may pack LUTs differently.

## 7. Known limitations / blockers

- No PS/2 adapter, no PS/2 keyboard, no real board: all PS/2 tests are
  simulation-only.
- No USB host on the Dock; a USB keyboard needs a USB-to-PS/2 adapter (or a
  separate host controller, which this design does not provide).
- Pin numbers in the CST fragment are placeholders.  The Dock
  schematic/pinout must be confirmed by the user.
- PS/2 is receive-only; there are no host commands (reset, scan-code-set
  selection, LEDs), no Pause/Break decode and no ASCII translation for PS/2
  scancodes.
- The text video/UI core and keyboard blocks are integrated into
  `besm6_tang138k_top` / `besm6_tang60k_top`, but there is no board bitstream,
  timing closure, monitor test or PS/2 hardware test.
