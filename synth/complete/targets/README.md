# Target manifests for the first mapped-netlist gate

`target.example.json` is deliberately incomplete.  `run_sta.ps1` treats every
`null`/empty required field as a blocker, so copying this file and running STA
without filling it produces `RESULT: BLOCKED`, never timing numbers.

## Required decisions

### 1. Target technology

`kind` is `asic` or `fpga`.  For ASIC, provide the standard-cell library id,
liberty corner(s), `technology.voltageV` and `technology.temperatureC`.  For
FPGA, provide `technology.device`, `technology.package`,
`technology.speedGrade`, the synthesis tool and the timing model actually used
by STA.  A vendor place-and-route timing report is not interchangeable with an
OpenSTA run; record which one is being claimed.

`technology.libertyFiles` must list every liberty file needed to link the
netlist.  The first gate requires a real mapped netlist; generic Yosys cells
(`$_AND_`, `$_DFF_`) are not accepted because OpenSTA cannot time them
without a matching library.

### 2. Top and netlist

`top` and `netlist.topModule` must both name `besm6_soc_complete_top` unless a
wrapper is deliberately introduced.  `netlist.mapped` must be `true`.
`netlist.producer` and `netlist.producerVersion` identify the tool that made
the netlist (Yosys + `abc -liberty`, Vivado, Quartus, ...).

### 3. Clock, reset and I/O

The current RTL has one clock (`clk`) and one asynchronous reset input (`rst`).
`clear_i` is a synchronous control input and is not a reset.  The manifest
must supply an actual period, uncertainty, transition, input/output delays,
input transition and output load.  `resetFalsePath` may be `true` only when
the reset is genuinely asynchronous and the manifest records whether a reset
synchronizer exists.

### 4. Black-box policy

`blackBoxPolicy.mode` is one of:

- `synthesize-all` — no RTL black boxes.  Required for a claim that the
  hosted math/print/media logic was timed.
- `hosted-services` — black-box `besm6_math`, `besm6_print` and `besm6_media`
  (instance path `u_xc.u_math`, `u_xc.u_print`, `u_xc.u_media`).  A first gate
  may do this to bound runtime, but the resulting timing report excludes those
  service paths and must say so.
- `explicit-module-list` — `modules` lists every black box, with a reason in
  `justification`.

Black boxes change what the STA result means.  Never describe a black-boxed
run as full-design timing closure.

### 5. Memory mapping

The SoC exposes its main SRAM and media image memory as top-level ports; the
boot ROM is a constant case function, not an inferred file-loaded ROM.  The
manifest must say how each memory class is handled:

- `sram` — normally `external-top-ports` for this top.
- `bootRom` — normally `inferred-rom` or `constant-logic`.
- `mediaImage` — normally `external-top-ports`.
- `scratchArrays` — `inferred-distributed-ram`, `inferred-block-ram` or
  `technology-macro`, with the chosen policy recorded.

If block RAM inference or a technology macro is required, the liberty/model
and the memory wrapper are part of the gate inputs.

## Minimal complete example (illustrative only)

Do not copy these numbers into a real run; they are not a board or library
specification.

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

That example is structurally valid but still incomplete for `run_sta.ps1`
because optional-but-gate-required fields (corner, reset policy, I/O values,
OpenSTA path) are absent.  `run_sta.ps1` prints the exact missing field list.
