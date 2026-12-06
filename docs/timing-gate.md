# Tang 138K timing gate and per-domain constraints

## 1. Expected domains / periods per profile

| Profile | `clk_50m` | `clk_pix` | `clk_soc` | Shared? |
|---|---:|---:|---:|---|
| `8m33` | 20 ns (50 MHz) | 40 ns (25 MHz) | 120 ns (8.333 MHz) | no |
| `6m25` | 20 ns | 40 ns | 160 ns (6.25 MHz) | no |
| `5m` | 20 ns | 40 ns | 200 ns (5 MHz) | no |
| `25m` | 20 ns | 40 ns (25 MHz) | = `clk_pix` | yes |

## 2. What nextpnr-himbaechel actually consumes

The installed parser (`common/kernel/sdc.cc` in the matching source tree)
implements only:

- `get_ports` / `get_nets` / `get_pins` (exact names, no wildcards);
- `create_clock -name <n> -period <ns> [get_ports|get_pins ...]`;
- `set_false_path` — parsed but **does nothing** (explicit warning).

It rejects `create_generated_clock`, `set_clock_groups`, `set_max_delay`,
`multiply_by`, `divide_by`. `create_generated_clock` in an SDC aborts the run.

Consequences:

- each divided clock is declared as an **independent primary clock** on the
  divider register's Q pin (practical workaround, not a model of the physical
  phase relation);
- the three clocks have **no declared relationship**; intra-domain paths are
  timed with their own period, inter-domain phase is not modeled;
- I/O paths are timed with no board input/output delay budget (no support).

The profile SDCs are `fpga/tang138k/tang138k_{8m33,6m25,5m,25m}.sdc`. The
cell/pin names are **snapshot-specific**; `tools/check_sdc_pins.py` must pass
for the exact synth JSON before P&R and is fatal, not a fallback to `--freq`.

## 3. Gate rules (FAIL / NOT CHECKED / PASS)

- **PASS** only when the domain is present exactly once, the applied
  constraint matches the profile period, and routed slack ≥ 0.
- **FAIL** when routed slack < 0 against the correct profile period.
- **NOT CHECKED** when a required domain is absent/ambiguous, the applied
  constraint is the `--freq` fallback rather than the profile period, or no
  routed fmax is reported.
- A global “PASS at 8.33 MHz” is **rejected** for the gate: it does not
  constrain the 25 MHz pixel domain.
- `tools/check_timing_domains.py --report ... --log ... --profile 8m33
  --freq 8.333` enforces these rules and prints intra-domain and
  inter-domain/extra clocks separately.

## 4. CDC

See [`cdc-register.md`](cdc-register.md). The gate is “zero unexplained
unconstrained paths in the supported STA scope” plus the CDC/unchecked-path
register; it is not a claim that metastability or the bundled-data window was
statically proven.

## 5. Reproducibility manifest

Every accepted evidence run records: commit SHA, dirty diff (or clean tree),
all parameters/defines, seed, thread count, chipdb/packer version, input JSON
SHA-256, CST SHA-256, and the exact command. `.fs` byte-identical output is the
strict reproducibility criterion and must be shown by two builds; a mismatch is
an open deviation, not a weakened gate. Route completion and `.fs` production
are reported separately.
