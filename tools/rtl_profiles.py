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
        "required": ["fpga/tang138k/run_138k_full.ps1",
                     "fpga/tang138k/tang138k_8m33.sdc",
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


def _expect_int_parameter(source: str, name: str, expected: int, target: str) -> None:
    match = re.search(rf"\bparameter\s+int\s+{name}\s*=\s*([0-9_]+)\b", source)
    if match is None or int(match.group(1).replace("_", "")) != expected:
        raise ProfileError(f"{target}: {name} default changed; update profile")


def _expect_bit_connection(source: str, name: str, value: int, target: str) -> None:
    if not re.search(rf"\.{name}\s*\(\s*1'b{value}\s*\)", source):
        raise ProfileError(f"{target}: {name} connection changed; update profile")


def _expect_enabled_parameter(source: str, name: str, target: str) -> None:
    if not re.search(rf"\bparameter\s+bit\s+{name}\s*=\s*1'b1\b", source):
        raise ProfileError(f"{target}: {name} default changed; update profile")


def _expect_parameter_forward(source: str, name: str, target: str) -> None:
    if not re.search(rf"\.{name}\s*\(\s*{name}\s*\)", source):
        raise ProfileError(f"{target}: {name} propagation changed; update profile")


def _validate_binding(target: str, binding: dict[str, Any]) -> None:
    for path in binding["required"]:
        _source(path)
    if "recipe" not in binding:
        tb = _source("sv/tb/besm6_core_pipe_lockstep_tb.sv")
        if not re.search(r"\bmodule\s+besm6_core_pipe_lockstep_tb\b", tb):
            raise ProfileError("core lockstep testbench top is missing")
        core = _source("sv/rtl/cpu/besm6_core_pipe.sv")
        if not re.search(r"\bbesm6_fpu_unit\s+u_fpu\b", core):
            raise ProfileError("core pipeline FPU boundary changed")
        return

    recipe = _active_lines(_source(binding["recipe"]))
    _source(binding["filelist"])
    if f'-f {binding["filelist"]}' not in recipe:
        raise ProfileError(f"{target}: recipe filelist differs from binding")
    if f'--top {binding["top"]}' not in recipe:
        raise ProfileError(f"{target}: recipe top differs from binding")
    # The bindings below describe wrapper defaults.  Any parameter override
    # must be explicitly incorporated into the binding before it is accepted.
    if re.search(r"(?m)^\s*chparam\b|(?<!\S)-G(?:\s|[A-Za-z_])", recipe):
        raise ProfileError(f"{target}: recipe overrides parameters; update binding")
    math_off = bool(re.search(r"-D\s+BESM6_NO_HOSTED_MATH(?:=1)?\b", recipe))
    if math_off != binding["math_off"]:
        raise ProfileError(f"{target}: hosted math define differs from binding")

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
    boundary = _source(binding["boundary"])
    for signal in ("ps2_clk_i", "ps2_data_i"):
        if not re.search(rf"\.{signal}\s*\(\s*1'b1\s*\)", boundary):
            raise ProfileError(f"{target}: {signal} boundary changed; update profile")
    _expect_int_parameter(boundary, "MEM_PROFILE", 1, target)
    _expect_int_parameter(boundary, "CLK_HZ", binding["clock_hz"]["soc_nominal"], target)
    _expect_int_parameter(boundary, "SOC_CLK_DIV", 6 if binding["math_off"] else 2, target)
    _expect_int_parameter(boundary, "PLL_IMPL", 0, target)
    _expect_bit_connection(boundary, "VIDEO_ENABLE", 1, target)
    _expect_bit_connection(boundary, "VIDEO_WIDE128", 1, target)

    machine = (boundary if target == "tang138k-full-measurement" else
               _source("fpga/tang138k/besm6_tang138k_full_top.sv"))
    for name in ("PIPE_CORE", "DRUM_ON_SD", "SD_MENU"):
        _expect_bit_connection(machine, name, 1, target)
    shared = _source("sv/rtl/platform/besm6_tang138k_top.sv")
    _expect_int_parameter(shared, "BOARD_CLK_HZ", binding["clock_hz"]["board"], target)
    clock = _source("sv/rtl/platform/besm6_tang_clock.sv")
    if not re.search(r"pix_clk_q\s*<=\s*~pix_clk_q", clock):
        raise ProfileError(f"{target}: pixel divider changed; update profile")
    if not re.search(r"\.PAGED_MMU\s*\(\s*1'b1\s*\)", shared):
        raise ProfileError(f"{target}: paged-MMU build setting changed")
    if not re.search(r"paging_enable_i\s*=\s*1'b0", shared):
        raise ProfileError(f"{target}: paging default changed")
    if not re.search(r"mmu_bypass_i\s*=\s*1'b1", shared):
        raise ProfileError(f"{target}: default MMU bypass changed")
    soc = _source("sv/rtl/soc/besm6_soc_complete_top.sv")
    wrapper = _source("sv/rtl/services/besm6_xc_wrapper.sv")
    for name in ("ENABLE_MATH", "ENABLE_PRINT", "ENABLE_MEDIA"):
        for source in (boundary, machine, shared, soc, wrapper):
            _expect_enabled_parameter(source, name, target)
        for source in (boundary, machine, shared, soc):
            _expect_parameter_forward(source, name, target)
    for legacy in ("BESM6_EXTERNAL_SERVICES", "BESM6_PRINT_ONLY", "BESM6_MEDIA_ONLY"):
        if re.search(rf"-D\s+{legacy}\b", recipe):
            raise ProfileError(f"{target}: unexpected legacy service define {legacy}")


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
