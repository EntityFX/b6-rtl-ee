# Shared helpers for the optional FAST/DEV Verilator path.
#
# This file is dot-sourced by the build scripts; it never runs a build on its
# own.  The signoff path must not depend on anything here: scripts only call
# these helpers when -Fast (or an equivalent opt-in) is given.
#
# Design rules:
#   * signoff defaults stay byte-for-byte identical to the pre-FAST scripts;
#   * dev output goes to its own stable --Mdir so a signoff build directory is
#     never invalidated by an experiment;
#   * job count is capped by both CPU count and currently free RAM, because
#     Verilator's largest translation units can need 1.5-4 GB per cc1plus.

# Verilator output-split thresholds used by FAST mode.  Splitting a giant
# generated function into several TUs lets make/--build-jobs use more cores.
# 1000 source lines / 100 functions keeps individual TUs modest without
# producing thousands of tiny objects.
$Besm6DevSplitLines = 1000
$Besm6DevSplitCfuncs = 100

function Get-Besm6DevJobs {
    param(
        [int]$Requested = 0,
        # Rough peak RSS per compiler process.  The core and hybrid models are
        # small (~0.5-1.5 GB); the hierarchical top is much larger (~3.5 GB).
        [double]$GBPerJob = 1.5,
        # Leave this much RAM for the OS, the editor and the active P&R job.
        [double]$ReserveGB = 2.0
    )
    if ($Requested -gt 0) { return $Requested }

    $byCpu = [Math]::Min(8, [Math]::Max(1, [Environment]::ProcessorCount))
    $byRam = $byCpu
    try {
        $freeGB = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
        $byRam = [Math]::Floor(($freeGB - $ReserveGB) / $GBPerJob)
    } catch {
        # If CIM is unavailable keep the CPU-based value.
    }
    $jobs = [Math]::Min($byCpu, [Math]::Max(1, [int]$byRam))
    return [int]$jobs
}

function Get-Besm6DevSplitArgs {
    param(
        [int]$Lines = 1000,
        [int]$Cfuncs = 100
    )
    return @("--output-split", "$Lines", "--output-split-cfuncs", "$Cfuncs")
}

function Write-Besm6HeavyLockNotice {
    # Advisory only: a small core model can still be a reasonable use of the
    # host while P&R runs.  The full/hier/video builds are the ones that should
    # wait for %TEMP%\opencode\heavy-job.lock to clear.
    $lock = Join-Path $env:TEMP "opencode\heavy-job.lock"
    if (Test-Path -LiteralPath $lock) {
        Write-Warning ("heavy-job.lock is held ($lock); a dev build may contend " +
                       "with the active P&R job. Prefer lint/command generation, " +
                       "or lower -Jobs.")
    }
}
