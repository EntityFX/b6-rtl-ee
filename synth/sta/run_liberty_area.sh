#!/usr/bin/env bash
# Liberty mapping + OpenSTA on Linux (OSS CAD Suite).
#
# Usage:
#   LIBERTY=~/sky130_fd_sc_hd__tt_025C_1v80.lib \
#     bash synth/sta/run_liberty_area.sh
#
# This does technology mapping (Yosys) and, if OpenSTA (`sta`) is present,
# static timing of the mapped netlist. It never invents fmax: every number is
# the tool output. Without `sta` it stops after mapping and prints a blocker.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

TOP="${TOP:-besm6_core_pipe}"
LIBERTY="${LIBERTY:-$HOME/sky130_fd_sc_hd__tt_025C_1v80.lib}"
WORK="${WORK:-$HOME/b6-sta}"

if [[ ! -f "$LIBERTY" ]]; then
  echo "BLOCKED: Liberty not found: $LIBERTY" >&2
  exit 127
fi
if ! command -v yosys >/dev/null 2>&1; then
  echo "BLOCKED: yosys not found (source OSS CAD Suite environment)" >&2
  exit 127
fi
mkdir -p "$WORK"

ABC="$WORK/legacy_map.abc"
cat > "$ABC" <<EOF
read_lib -w $LIBERTY
strash
map
EOF

YS="$WORK/run_$TOP.ys"
cat > "$YS" <<EOF
plugin -i slang
read_slang --single-unit -I sv/rtl --top $TOP sv/rtl/cpu/$TOP.sv
synth -noabc -noshare -top $TOP
dfflibmap -liberty $LIBERTY
abc -liberty $LIBERTY -script $ABC
opt_clean
stat -liberty $LIBERTY
write_verilog -noattr $WORK/$TOP.mapped.v
EOF

echo "Top     : $TOP"
echo "Liberty : $LIBERTY"
echo "Work    : $WORK"
yosys -l "$WORK/yosys_$TOP.log" -s "$YS"

if ! command -v sta >/dev/null 2>&1; then
  echo "BLOCKED: OpenSTA (sta) not found; mapping is done, timing is not." >&2
  exit 127
fi

LIBERTY="$LIBERTY" NETLIST="$WORK/$TOP.mapped.v" TOP="$TOP" \
  sta -no_init -exit "$ROOT/synth/sta/opensta.tcl" | tee "$WORK/opensta_$TOP.log"
