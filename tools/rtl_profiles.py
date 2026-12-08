#!/usr/bin/env python3
"""List, validate and run the project's supported RTL build profiles.

The manifest describes existing build targets; it is not an arbitrary RTL
configuration generator.  Commands are generated from a fixed allowlist, and
feature/clock metadata must match the actual target before a command runs.
Listing, showing and validating never start a simulator or an FPGA build.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "config" / "rtl_profiles.json"
LAYERS = {
    "common": "sv/rtl/common", "cpu": "sv/rtl/cpu", "soc": "sv/rtl/soc",
    "services": "sv/rtl/services", "storage": "sv/rtl/storage",
    "video": "sv/rtl/video", "input": "sv/rtl/input",
    "platform": "sv/rtl/platform", "simulation": "sv/tb/system",
}

_CORE_FEATURES = {
    "cpu": "pipeline", "fpu": True, "memory_words": None,
    "paged_mmu_built": False, "paging_enabled_at_reset": False,
    "hosted_math": False, "print": False, "media": False,
    "sd": False, "sd_menu": False, "video": "none", "keyboard": "none",
}
_BOARD_FEATURES = {
    "cpu": "pipeline", "fpu": True, "memory_words": 65536,
    "paged_mmu_built": True, "paging_enabled_at_reset": False,
    "hosted_math": False, "print": True, "media": True,
    "sd": True, "sd_menu": True, "video": "wide128", "keyboard": "uart",
}

# Supported targets map only to existing recipes, not invented combinations.
# Keep their descriptions here so that changed manifest metadata cannot make
# an existing synthesis recipe silently build a different feature set.
#
# The FPGA harness also exposes runner-only profiles that are NOT manifest
# targets: 8m33_32k, 16m67, 6m25 and 5m.  Their recipes override measurement-top
# parameters (8m33_32k via `chparam MEM_PROFILE`, 16m67 via slang
# `-G SOC_CLK_DIV/CLK_HZ`) or are low-clock fallbacks.  _validate_binding
# rejects free parameter overrides by design, so they run via
# `run_138k_full.ps1 -Profile <name>` and are documented in build-profiles.md
# without claiming the stricter manifest guarantees.
TARGETS = {
    "core-pipe-lockstep": {
        "features": _CORE_FEATURES,
        "clock_hz": None,
        "top": "besm6_core_pipe_lockstep_tb",
        "scope": "Icarus directed lockstep; includes golden and pipeline cores",
        "required": ["tests/test_besm6_core_pipe_lockstep.py",
                     "sv/tb/besm6_core_pipe_lockstep_tb.sv",
                     "tools/run_unittest_no_skip.py"],
    },
    "tang138k-vga-8m33": {
        "features": _BOARD_FEATURES,
        "clock_hz": {"board": 50_000_000, "soc_nominal": 8_333_333,
                     "pixel": 25_000_000},
        "top": "besm6_tang138k_vga_board_top",
        "scope": "Tang RGB666 board-wrapper candidate; no physical board claim",
        "recipe": "fpga/tang138k/besm6_tang138k_vga_board_8m33.ys",
        "filelist": "fpga/tang138k/besm6_tang138k.f",
        "runner_profile": "8m33_vga",
        "math_off": True,
        "boundary": "fpga/tang138k/besm6_tang138k_vga_board_top.sv",
        "read_slang_defines": ["BESM6_GOWIN_BUFG=1"],
        "read_slang_sources": ["fpga/tang138k/gowin_clkdiv_blackbox.sv"],
        "required": ["fpga/tang138k/run_138k_full.ps1",
                     "fpga/tang138k/tang138k_8m33_vga.sdc",
                     "fpga/tang138k/tang138k_dock_vga_rgb666.cst"],
    },
    "tang138k-full-measurement": {
        "features": {**_BOARD_FEATURES, "hosted_math": True},
        "clock_hz": {"board": 50_000_000, "soc_nominal": 25_000_000,
                     "pixel": 25_000_000},
        "top": "besm6_tang138k_full_meas_top",
        "scope": "Math-on measurement wrapper; placeholder VGA pins, not board-ready",
        "recipe": "fpga/tang138k/besm6_tang138k_full_meas.ys",
        "filelist": "fpga/tang138k/besm6_tang138k_full_meas.f",
        "runner_profile": "full",
        "math_off": False,
        "boundary": "fpga/tang138k/besm6_tang138k_full_meas_top.sv",
        "required": ["fpga/tang138k/run_138k_full.ps1",
                     "fpga/tang138k/tang138k_25m.sdc",
                     "fpga/tang138k/tang138k_full_meas_vga.cst"],
    },
}


class ProfileError(ValueError):
    """Invalid or stale profile metadata."""


def _exact_mapping(actual: Any, expected: dict[str, Any], label: str) -> None:
    if not isinstance(actual, dict) or set(actual) != set(expected):
        raise ProfileError(f"{label}: expected keys {sorted(expected)}")
    for key, value in expected.items():
        # bool is a subclass of int: compare types too, not only values.
        if type(actual[key]) is not type(value) or actual[key] != value:
            raise ProfileError(f"{label}.{key}: expected {value!r}, got {actual[key]!r}")


def _source(relative: str) -> str:
    path = ROOT / relative
    if not path.is_file():
        raise ProfileError(f"required file not found: {relative}")
    return path.read_text(encoding="utf-8")


def _active_lines(text: str) -> str:
    return "\n".join(line for line in text.splitlines()
                     if not line.lstrip().startswith(("#", "//")))


def _sv_code(text: str) -> str:
    return re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)


def _parenthesized(text: str, opening: int, target: str) -> str:
    depth = 0
    for index in range(opening, len(text)):
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return text[opening + 1:index]
    raise ProfileError(f"{target}: unbalanced parameter list")


def _module_parameters(source: str, module: str, target: str) -> str:
    code = _sv_code(source)
    matches = list(re.finditer(rf"\bmodule\s+{re.escape(module)}\s*#\s*\(", code))
    if len(matches) != 1:
        raise ProfileError(f"{target}: expected one {module} parameter list")
    return _parenthesized(code, matches[0].end() - 1, target)


def _instance_parameters(source: str, module: str, target: str) -> str:
    code = _sv_code(source)
    matches = list(re.finditer(rf"\b{re.escape(module)}\s*#\s*\(", code))
    if len(matches) != 1:
        raise ProfileError(f"{target}: expected one {module} instance")
    return _parenthesized(code, matches[0].end() - 1, target)


def _expect_int_parameter(source: str, name: str, expected: int, target: str) -> None:
    matches = re.findall(rf"\bparameter\s+int\s+{name}\s*=\s*([^,\n]+)", source)
    if len(matches) != 1 or not re.fullmatch(r"[0-9_]+", matches[0].strip()) or int(matches[0].strip().replace("_", "")) != expected:
        raise ProfileError(f"{target}: {name} default changed; update profile")


def _expect_bit_parameter(source: str, name: str, expected: str, target: str) -> None:
    matches = re.findall(rf"\bparameter\s+bit\s+{name}\s*=\s*([^,\n]+)", source)
    if len(matches) != 1 or matches[0].strip() != expected:
        raise ProfileError(f"{target}: {name} default changed; update profile")


def _expect_bit_connection(source: str, name: str, value: int, target: str) -> None:
    matches = re.findall(rf"\.{name}\s*\(([^()]*)\)", source)
    if len(matches) != 1 or matches[0].strip() != f"1'b{value}":
        raise ProfileError(f"{target}: {name} connection changed; update profile")


def _expect_bit_connection_or_parameter(
    source: str, name: str, value: int, parameters: str, target: str
) -> None:
    """Accept the literal value or a same-named bit parameter with that default."""
    matches = re.findall(rf"\.{name}\s*\(([^()]*)\)", source)
    if len(matches) != 1:
        raise ProfileError(f"{target}: {name} connection changed; update profile")
    actual = matches[0].strip()
    if actual == f"1'b{value}":
        return
    if actual != name:
        raise ProfileError(f"{target}: {name} connection changed; update profile")
    _expect_bit_parameter(parameters, name, f"1'b{value}", target)


def _expect_enabled_parameter(source: str, name: str, target: str) -> None:
    _expect_bit_parameter(source, name, "1'b1", target)


def _expect_parameter_forward(source: str, name: str, target: str) -> None:
    matches = re.findall(rf"\.{name}\s*\(([^()]*)\)", source)
    if len(matches) != 1 or matches[0].strip() != name:
        raise ProfileError(f"{target}: {name} propagation changed; update profile")


def _validate_legacy_precedence(wrapper: str, target: str) -> None:
    # Fail closed if compatibility precedence changes; parameters are ANDed
    # with these legacy restrictions at the actual service generate blocks.
    code = _sv_code(wrapper)
    expected = """`ifdef BESM6_EXTERNAL_SERVICES
localparam bit LEGACY_MATH_ENABLED = 1'b0;
localparam bit LEGACY_PRINT_ENABLED = 1'b0;
localparam bit LEGACY_MEDIA_ENABLED = 1'b0;
`else
`ifdef BESM6_NO_HOSTED_MATH
localparam bit LEGACY_MATH_ENABLED = 1'b0;
`elsif BESM6_PRINT_ONLY
localparam bit LEGACY_MATH_ENABLED = 1'b0;
`elsif BESM6_MEDIA_ONLY
localparam bit LEGACY_MATH_ENABLED = 1'b0;
`else
localparam bit LEGACY_MATH_ENABLED = 1'b1;
`endif
`ifdef BESM6_MEDIA_ONLY
localparam bit LEGACY_PRINT_ENABLED = 1'b0;
`else
localparam bit LEGACY_PRINT_ENABLED = 1'b1;
`endif
`ifdef BESM6_PRINT_ONLY
localparam bit LEGACY_MEDIA_ENABLED = 1'b0;
`else
localparam bit LEGACY_MEDIA_ENABLED = 1'b1;
`endif
`endif"""
    normalize = lambda text: re.sub(r"\s+", "", text)
    if normalize(expected) not in normalize(code):
        raise ProfileError(f"{target}: legacy service precedence changed")
    for service in ("MATH", "PRINT", "MEDIA"):
        if not re.search(rf"\bif\s*\(\s*ENABLE_{service}\s*&&\s*LEGACY_{service}_ENABLED\s*\)\s*begin\s*:\s*g_{service.lower()}\b", code):
            raise ProfileError(f"{target}: {service} legacy service gate changed")


def _validate_binding(target: str, binding: dict[str, Any]) -> None:
    for path in binding["required"]:
        _source(path)
    if "recipe" not in binding:
        tb = _source("sv/tb/besm6_core_pipe_lockstep_tb.sv")
        if not re.search(r"\bmodule\s+besm6_core_pipe_lockstep_tb\b", tb):
            raise ProfileError("core lockstep testbench top is missing")
        core = _source("sv/rtl/cpu/besm6_core_pipe.sv")
        core += "\n" + "\n".join(
            _source(path.relative_to(ROOT).as_posix())
            for path in sorted((ROOT / "sv/rtl/cpu").glob("besm6_core_pipe_*.svh"))
        )
        if not re.search(r"\bbesm6_fpu_unit\s+u_fpu\b", core):
            raise ProfileError("core pipeline FPU boundary changed")
        return

    recipe = _active_lines(_source(binding["recipe"]))
    # The bindings below describe wrapper defaults.  Any parameter override
    # must be explicitly incorporated into the binding before it is accepted.
    if re.search(r"(?m)^\s*(?:chparam|script)\b|(?<!\S)-G(?:\s|[A-Za-z_])", recipe):
        raise ProfileError(f"{target}: recipe overrides parameters; update binding")
    lines = recipe.replace("\\\n", " ").splitlines()
    reads = [line.split() for line in lines if re.match(r"\s*read_slang\b", line)]
    expected_read = ["read_slang", "--single-unit", "--unroll-limit", "16000"]
    if binding["math_off"]:
        expected_read += ["-D", "BESM6_NO_HOSTED_MATH=1"]
    for define in binding.get("read_slang_defines", []):
        expected_read += ["-D", define]
    expected_read += ["-f", binding["filelist"]]
    expected_read += binding.get("read_slang_sources", [])
    expected_read += ["--top", binding["top"]]
    if reads != [expected_read]:
        raise ProfileError(f"{target}: recipe read_slang/hosted math options differ from binding")

    entries = _active_lines(_source(binding["filelist"])).splitlines()
    entries = [line.strip() for line in entries if line.strip()]
    if any(entry.startswith(("-", "+")) and entry != "+incdir+sv/rtl" for entry in entries):
        raise ProfileError(f"{target}: unsupported filelist option")
    required_sources = [binding["boundary"], "sv/rtl/platform/besm6_tang138k_top.sv",
                        "sv/rtl/soc/besm6_soc_complete_top.sv", "sv/rtl/services/besm6_xc_wrapper.sv"]
    if target == "tang138k-vga-8m33":
        required_sources.append("fpga/tang138k/besm6_tang138k_full_top.sv")
    for path in required_sources:
        if entries.count(path) != 1:
            raise ProfileError(f"{target}: filelist missing or duplicates {path}")
        if not (ROOT / path).is_file():
            raise ProfileError(f"{target}: missing layered source {path}")
    if list((ROOT / "sv" / "rtl").glob("*.sv")):
        raise ProfileError(f"{target}: root RTL implementations/facades are not allowed")
    legacy_define = r"`(?:define|undef)\s+BESM6_(?:EXTERNAL_SERVICES|NO_HOSTED_MATH|PRINT_ONLY|MEDIA_ONLY|PRINT_NO_REAL)\b"
    for path in (entry for entry in entries if not entry.startswith("+")):
        if re.search(legacy_define, _sv_code(_source(path))):
            raise ProfileError(f"{target}: source overrides legacy service defines: {path}")

    harness = _source("fpga/tang138k/run_138k_full.ps1")
    validate = re.search(r"\[ValidateSet\(([^\n]+)\)\]\s*\[string\]\$Profile", harness)
    if validate is None or binding["runner_profile"] not in re.findall(r"'([^']+)'", validate.group(1)):
        raise ProfileError(f"{target}: runner no longer accepts selected profile")
    profile = binding["runner_profile"]
    if profile == "full":
        section = harness.split("switch ($Profile)", 1)[0]
    else:
        match = re.search(rf"(?ms)^  '{re.escape(profile)}' \{{\s*\n(.*?)^  \}}", harness)
        if match is None:
            raise ProfileError(f"{target}: runner profile branch missing")
        section = match.group(1)
    if Path(binding["recipe"]).name not in section:
        raise ProfileError(f"{target}: runner profile selects a different recipe")

    # PS/2 is connected in the shared RTL but not at either selected boundary.
    boundary = _sv_code(_source(binding["boundary"]))
    for signal in ("ps2_clk_i", "ps2_data_i"):
        if not re.search(rf"\.{signal}\s*\(\s*1'b1\s*\)", boundary):
            raise ProfileError(f"{target}: {signal} boundary changed; update profile")
    boundary_params = _module_parameters(boundary, binding["top"], target)
    _expect_int_parameter(boundary_params, "MEM_PROFILE", 1, target)
    _expect_int_parameter(boundary_params, "CLK_HZ", binding["clock_hz"]["soc_nominal"], target)
    _expect_int_parameter(boundary_params, "SOC_CLK_DIV", 6 if binding["math_off"] else 2, target)
    _expect_int_parameter(boundary_params, "PLL_IMPL", 0, target)
    child = "besm6_tang138k_full_top" if target == "tang138k-vga-8m33" else "besm6_tang138k_top"
    boundary_instance = _instance_parameters(boundary, child, target)
    # The video group may be literal (fixed board/compact wrappers) or a
    # forward of a same-named parameter whose default preserves the profile.
    for name, value in (("VIDEO_ENABLE", 1), ("VIDEO_COMPACT", 0),
                        ("VIDEO_WIDE128", 1)):
        _expect_bit_connection_or_parameter(
            boundary_instance, name, value, boundary_params, target
        )

    machine = (boundary if target == "tang138k-full-measurement" else
               _source("fpga/tang138k/besm6_tang138k_full_top.sv"))
    machine_instance = _instance_parameters(machine, "besm6_tang138k_top", target)
    machine_params = (_module_parameters(machine, "besm6_tang138k_full_top", target)
                      if machine is not boundary else "")
    for name in ("PIPE_CORE", "DRUM_ON_SD", "SD_MENU"):
        _expect_bit_connection(machine_instance, name, 1, target)
    if machine is not boundary:
        for name, value in (("VIDEO_ENABLE", 1), ("VIDEO_COMPACT", 0),
                            ("VIDEO_WIDE128", 1)):
            _expect_bit_parameter(machine_params, name, f"1'b{value}", target)
            _expect_parameter_forward(machine_instance, name, target)
    for name in ("MEM_PROFILE", "CLK_HZ", "SOC_CLK_DIV", "PLL_IMPL"):
        _expect_parameter_forward(boundary_instance, name, target)
        if machine is not boundary:
            _expect_parameter_forward(machine_instance, name, target)
    shared = _sv_code(_source("sv/rtl/platform/besm6_tang138k_top.sv"))
    shared += "\n" + "\n".join(
        _sv_code(_source(path.relative_to(ROOT).as_posix()))
        for path in sorted((ROOT / "sv/rtl/platform").glob("besm6_tang138k_*.svh"))
    )
    # The board wrappers must expose the block switches and pass them down;
    # the shared top keeps their existing enabled defaults.
    for name in ("ENABLE_INPUT", "ENABLE_HDMI", "ENABLE_SD"):
        _expect_enabled_parameter(boundary_params, name, target)
        _expect_parameter_forward(boundary_instance, name, target)
        if machine is not boundary:
            _expect_enabled_parameter(machine_params, name, target)
            _expect_parameter_forward(machine_instance, name, target)
        _expect_enabled_parameter(
            _module_parameters(shared, "besm6_tang138k_top", target), name, target
        )
    _expect_int_parameter(_module_parameters(shared, "besm6_tang138k_top", target), "BOARD_CLK_HZ", binding["clock_hz"]["board"], target)
    clock = _sv_code(_source("sv/rtl/platform/besm6_tang_clock.sv"))
    if not re.search(r"pix_clk_q\s*<=\s*~pix_clk_q", clock):
        raise ProfileError(f"{target}: pixel divider changed; update profile")
    if not re.search(r"\.PAGED_MMU\s*\(\s*1'b1\s*\)", shared):
        raise ProfileError(f"{target}: paged-MMU build setting changed")
    if not re.search(r"paging_enable_i\s*=\s*1'b0", shared):
        raise ProfileError(f"{target}: paging default changed")
    if not re.search(r"mmu_bypass_i\s*=\s*1'b1", shared):
        raise ProfileError(f"{target}: default MMU bypass changed")
    soc = _sv_code(_source("sv/rtl/soc/besm6_soc_complete_top.sv"))
    soc += "\n" + "\n".join(
        _sv_code(_source(path.relative_to(ROOT).as_posix()))
        for path in sorted((ROOT / "sv/rtl/soc").glob("*.svh"))
    )
    wrapper = _sv_code(_source("sv/rtl/services/besm6_xc_wrapper.sv"))
    wrapper += "\n" + "\n".join(
        _sv_code(_source(path.relative_to(ROOT).as_posix()))
        for path in sorted((ROOT / "sv/rtl/services").glob("besm6_xc_*.svh"))
    )
    modules = [(boundary, binding["top"])]
    instances = [boundary_instance]
    if target == "tang138k-vga-8m33":
        modules.append((machine, "besm6_tang138k_full_top"))
        instances.append(machine_instance)
    modules.extend([(shared, "besm6_tang138k_top"),
                    (soc, "besm6_soc_complete_top"), (wrapper, "besm6_xc_wrapper")])
    instances.extend([_instance_parameters(shared, "besm6_soc_complete_top", target),
                      _instance_parameters(soc, "besm6_xc_wrapper", target)])
    for name in ("ENABLE_MATH", "ENABLE_PRINT", "ENABLE_MEDIA"):
        for source, module in modules:
            _expect_enabled_parameter(_module_parameters(source, module, target), name, target)
        for source in instances:
            _expect_parameter_forward(source, name, target)
    _validate_legacy_precedence(wrapper, target)


def load_manifest(path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ProfileError(f"cannot read profile manifest {path}: {exc}") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "layers", "profiles"}:
        raise ProfileError("manifest must contain schema_version, layers and profiles")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ProfileError("unsupported schema_version")
    _exact_mapping(data["layers"], LAYERS, "layers")
    for layer, path in LAYERS.items():
        if not (ROOT / path).is_dir():
            raise ProfileError(f"layer {layer} does not exist: {path}")
    if not isinstance(data["profiles"], list) or not data["profiles"]:
        raise ProfileError("profiles must be a non-empty list")
    names: set[str] = set()
    for profile in data["profiles"]:
        if not isinstance(profile, dict) or set(profile) != {
            "name", "target", "description", "features", "clock_hz", "limits"
        }:
            raise ProfileError("invalid profile fields")
        name = profile["name"]
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
            raise ProfileError(f"invalid profile name: {name!r}")
        if name in names:
            raise ProfileError(f"duplicate profile name: {name}")
        names.add(name)
        target = profile["target"]
        if not isinstance(target, str) or target not in TARGETS:
            raise ProfileError(f"{name}: unsupported target {target!r}")
        if not isinstance(profile["description"], str) or not profile["description"].strip():
            raise ProfileError(f"{name}: missing description")
        if (not isinstance(profile["limits"], list) or not profile["limits"] or
                any(not isinstance(item, str) or not item.strip() for item in profile["limits"])):
            raise ProfileError(f"{name}: limits must be a non-empty string list")
        binding = TARGETS[target]
        _exact_mapping(profile["features"], binding["features"], f"{name}.features")
        clocks = binding["clock_hz"]
        if clocks is None:
            if profile["clock_hz"] is not None:
                raise ProfileError(f"{name}: simulation clock must be null")
        else:
            _exact_mapping(profile["clock_hz"], clocks, f"{name}.clock_hz")
        _validate_binding(target, binding)
    return data


def command_for(profile: dict[str, Any]) -> list[str]:
    binding = TARGETS[profile["target"]]
    if profile["target"] == "core-pipe-lockstep":
        return [sys.executable, "-X", "utf8", "tools/run_unittest_no_skip.py",
                "tests.test_besm6_core_pipe_lockstep", "-v"]
    return ["pwsh", "-NoProfile", "-File", "fpga/tang138k/run_138k_full.ps1",
            "-Profile", binding["runner_profile"], "-Stage", "All",
            "-RequireTimingGate"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="list profiles")
    commands.add_parser("validate", help="validate all profiles; no build")
    for action in ("show", "run"):
        sub = commands.add_parser(action, help=f"{action} a profile")
        sub.add_argument("name")
    args = parser.parse_args(argv)
    try:
        data = load_manifest(args.manifest)
        profiles = {profile["name"]: profile for profile in data["profiles"]}
        if args.action == "validate":
            print(f"VALID profiles={len(profiles)} layers={len(data['layers'])}; no build performed")
        elif args.action == "list":
            for profile in data["profiles"]:
                print(f"{profile['name']}: {profile['description']}")
        else:
            if args.name not in profiles:
                raise ProfileError(f"unknown profile: {args.name}")
            profile = profiles[args.name]
            binding = TARGETS[profile["target"]]
            if args.action == "show":
                print(json.dumps({**profile, "top": binding["top"],
                                  "scope": binding["scope"],
                                  "recipe": binding.get("recipe"),
                                  "filelist": binding.get("filelist"),
                                  "defines": (["BESM6_NO_HOSTED_MATH=1"]
                                              if binding.get("math_off") else []),
                                  "command": command_for(profile)}, ensure_ascii=False, indent=2))
            else:
                cmd = command_for(profile)
                print(f"RUN {profile['name']}: {subprocess.list2cmdline(cmd)}", flush=True)
                try:
                    return subprocess.run(cmd, cwd=ROOT, check=False).returncode
                except OSError as exc:
                    raise ProfileError(f"cannot start {cmd[0]}: {exc}") from exc
    except ProfileError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
