"""Generate straight-line C# source from an exported GateSim NAND netlist.

This is an experiment: every NAND is emitted as an explicit statement, split
into chunks so the JIT does not face one huge method.  The generated program
checks its own deterministic vector hash against the Python oracle before it
runs any benchmark ticks.  It is not a processor, does not execute guest code,
and claims no electrical timing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import gatesim_selfcheck as selfcheck  # noqa: E402


SCHEMA = "besm6-gatesim-csharp-generated-v1"
VECTORS = 4


def expected_hash(wires_count: int, gates, ports) -> str:
    """Same vector procedure as tools/gatesim_selfcheck.py."""
    state = [2] * wires_count
    for kind, wire, *_ in ports:
        if kind == 2:
            state[wire] = 0
        elif kind == 3:
            state[wire] = 1
    inputs = [row for row in ports if row[0] == 0]
    outputs = [row for row in ports if row[0] == 1]
    observed = bytearray()
    for vector in range(VECTORS):
        for index, (_, wire, _, _, _) in enumerate(inputs):
            state[wire] = (index + vector) % 2
        for a, b, y, *_ in gates:
            state[y] = selfcheck.nand(state[a], state[b])
        for _, wire, _, _, _ in outputs:
            observed.append(state[wire])
    return hashlib.sha256(observed).hexdigest()


def _nand_statement(a: int, b: int, y: int, style: str = "ternary",
                    state: str = "array") -> str:
    if state == "unsafe":
        def at(wire: int) -> str:
            return f"System.Runtime.CompilerServices.Unsafe.Add(ref root, {wire})"
        if style == "product":
            return (f"        {{ uint product = (uint){at(a)} * {at(b)}; "
                    f"{at(y)} = product == 0 ? (byte)1 : product == 1 ? (byte)0 : (byte)2; }}")
        if style == "locals":
            return (f"        {{ byte left = {at(a)}; byte right = {at(b)}; "
                    f"{at(y)} = left == 0 || right == 0 ? (byte)1 "
                    f": left == 1 && right == 1 ? (byte)0 : (byte)2; }}")
        if style != "ternary":
            raise ValueError(f"Unknown style: {style}")
        return (f"        {at(y)} = {at(a)} == 0 || {at(b)} == 0 ? (byte)1 "
                f": {at(a)} == 1 && {at(b)} == 1 ? (byte)0 : (byte)2;")
    if state != "array":
        raise ValueError(f"Unknown state access: {state}")
    if style == "locals":
        return (f"        {{ byte left = s[{a}]; byte right = s[{b}]; "
                f"s[{y}] = left == 0 || right == 0 ? (byte)1 "
                f": left == 1 && right == 1 ? (byte)0 : (byte)2; }}")
    if style == "product":
        return (f"        {{ uint product = (uint)s[{a}] * s[{b}]; "
                f"s[{y}] = product == 0 ? (byte)1 : product == 1 ? (byte)0 : (byte)2; }}")
    if style != "ternary":
        raise ValueError(f"Unknown style: {style}")
    return (f"        s[{y}] = s[{a}] == 0 || s[{b}] == 0 ? (byte)1 "
            f": s[{a}] == 1 && s[{b}] == 1 ? (byte)0 : (byte)2;")


def generate(netlist_dir: Path, output_dir: Path, chunk_size: int = 1000,
             style: str = "ternary", state: str = "array") -> dict:
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive")
    wires, gates, ports = selfcheck.load(netlist_dir)
    binary = (netlist_dir / "gatesim-netlist.bin").read_bytes()
    constants = [(wire, 0 if kind == 2 else 1) for kind, wire, *_ in ports if kind in (2, 3)]
    inputs = [wire for kind, wire, *_ in ports if kind == 0]
    outputs = [wire for kind, wire, *_ in ports if kind == 1]
    digest = expected_hash(wires, gates, ports)

    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError(f"Output directory already exists: {output_dir}")
    output_dir.mkdir(parents=True)

    lines = [
        "// Generated from the exported GateSim netlist. Do not edit.",
        "namespace GeneratedGateSim;",
        "public static class Generated",
        "{",
        f"    public const int WireCount = {wires};",
        f"    public const int GateCount = {len(gates)};",
        f"    public static readonly uint[] InputWires = {{ {', '.join(map(str, inputs))} }};",
        f"    public static readonly uint[] OutputWires = {{ {', '.join(map(str, outputs))} }};",
        "    public static void Init(byte[] s)",
        "    {",
        "        System.Array.Fill(s, (byte)2);",
    ]
    lines.extend(f"        s[{wire}] = {value};" for wire, value in constants)
    lines += ["    }", "    public static void Evaluate(byte[] s)", "    {"]
    for start in range(0, len(gates), chunk_size):
        lines.append(f"        EvaluateChunk{start // chunk_size}(s);")
    lines.append("    }")
    for start in range(0, len(gates), chunk_size):
        lines += [f"    private static void EvaluateChunk{start // chunk_size}(byte[] s)",
                  "    {"]
        if state == "unsafe":
            lines.append("        ref byte root = ref "
                         "System.Runtime.InteropServices.MemoryMarshal.GetArrayDataReference(s);")
        lines.extend(_nand_statement(*gate[:3], style=style, state=state)
                     for gate in gates[start:start + chunk_size])
        lines.append("    }")
    lines += [
        "    public static string SelfTest(byte[] s, int vectors)",
        "    {",
        "        var bytes = new List<byte>(vectors * OutputWires.Length);",
        "        for (int vector = 0; vector < vectors; vector++)",
        "        {",
        "            for (int index = 0; index < InputWires.Length; index++)",
        "                s[InputWires[index]] = (byte)((index + vector) % 2);",
        "            Evaluate(s);",
        "            foreach (uint wire in OutputWires) bytes.Add(s[wire]);",
        "        }",
        "        return System.Convert.ToHexString(",
        "            System.Security.Cryptography.SHA256.HashData(bytes.ToArray()))",
        "            .ToLowerInvariant();",
        "    }",
        "}",
    ]
    (output_dir / "Generated.cs").write_text("\n".join(lines) + "\n", encoding="utf-8")

    (output_dir / "GeneratedGateSim.csproj").write_text("""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net9.0</TargetFramework>
    <ImplicitUsings>enable</ImplicitUsings>
    <AssemblyName>GeneratedGateSim</AssemblyName>
  </PropertyGroup>
</Project>
""", encoding="utf-8")

    (output_dir / "Program.cs").write_text(r"""using System.Diagnostics;
using System.Globalization;
using GeneratedGateSim;

CultureInfo.DefaultThreadCurrentCulture = CultureInfo.InvariantCulture;
int ticks = args.Length > 0 ? int.Parse(args[0], CultureInfo.InvariantCulture) : 100;
byte[] state = new byte[Generated.WireCount];
Generated.Init(state);
string hash = Generated.SelfTest(state, 4);
const string expected = "__EXPECTED_HASH__";
if (hash != expected)
{
    Console.Error.WriteLine($"self-test mismatch: {hash} != {expected}");
    return 1;
}
var watch = Stopwatch.StartNew();
for (int i = 0; i < ticks; i++) Generated.Evaluate(state);
watch.Stop();
Console.WriteLine($"{{\"ticks\":{ticks},\"gates\":{Generated.GateCount},\"selfTest\":\"{hash}\",\"seconds\":{watch.Elapsed.TotalSeconds:F3},\"ticks_per_second\":{ticks / watch.Elapsed.TotalSeconds:F1},\"gate_evaluations_per_second\":{(double)ticks * Generated.GateCount / watch.Elapsed.TotalSeconds:F1}}}");
return 0;
""".replace("__EXPECTED_HASH__", digest), encoding="utf-8")

    summary = {
        "schema": SCHEMA,
        "netlist_dir": str(netlist_dir),
        "netlist_sha256": hashlib.sha256(binary).hexdigest(),
        "output_dir": str(output_dir),
        "wires": wires,
        "gates": len(gates),
        "inputs": len(inputs),
        "outputs": len(outputs),
        "constants": len(constants),
        "chunk_size": chunk_size,
        "chunks": (len(gates) + chunk_size - 1) // chunk_size,
        "style": style,
        "vectors": VECTORS,
        "self_test_sha256": digest,
        "guest_execution": "none",
        "timing_status": "unknown",
    }
    (output_dir / "generation.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--netlist-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--chunk-size", type=int, default=1000)
    parser.add_argument("--style", choices=("ternary", "locals", "product"),
                        default="ternary")
    args = parser.parse_args()
    print(json.dumps(generate(args.netlist_dir, args.output_dir,
                              args.chunk_size, args.style),
                     ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
