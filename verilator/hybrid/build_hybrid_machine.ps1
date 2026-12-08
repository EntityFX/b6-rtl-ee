# Build the hybrid machine harness: full RTL CPU/bus/MMU/print/math with
# besm6_media replaced by the DPI-C model in hybrid/media_dpi.cpp.
#
#   powershell -NoProfile -ExecutionPolicy Bypass `
#     -File verilator/hybrid/build_hybrid_machine.ps1
#
# This is a speed harness, NOT full-RTL media signoff.  The RTL besm6_media
# path on Icarus remains the reference.
#
# The build uses Verilator --binary --timing.  On Windows the generated make
# recipes need a `make` on PATH and a POSIX sh; we provide both here.
#
# FAST/DEV mode (opt-in; default/signoff behaviour unchanged):
#
#   powershell ... -Fast
#
# uses -Opt 1, C++ -O1 (only when -CxxOpt was not given), memory-aware
# --build-jobs, --output-split 1000/100, a separate stable build root
# (%TEMP%\opencode\vlmachine\hybrid_fast\build) and no --trace.  The shared
# fingerprint cache still applies, so an unchanged tree reuses the executable.
# -Trace enables a Verilator tracing model only when explicitly requested.
#
# Builds are content-addressed.  A SHA-256 over every RTL/TB/C++ input, the
# filelist, the defines, the build flags and the tool versions decides whether
# the existing executable can be reused, whether a copy can be taken from the
# shared cache, or whether a clean rebuild is needed.  A worktree that changes
# any input therefore cannot silently run an executable built from other RTL.

param(
    [string]$BuildRoot = "$env:TEMP\opencode\vlmachine\hybrid",
    [int]$Jobs = 4,
    [string]$Opt = "1",
    # C++ optimization for the hot/slow/global Verilator objects.  Empty keeps
    # the Verilator defaults (OPT_FAST=-Os, OPT_SLOW/OPT_GLOBAL empty).
    [string]$CxxOpt = "",
    # Select the four-stage pipeline core instead of the golden core.
    [switch]$PipeCore,
    # Compile the R0 math-off profile (same define as the Icarus probe).
    [switch]$NoHostedMath,
    [switch]$Force,
    # Trust an existing executable without validating its fingerprint.
    # Intended only for a caller that has just built this exact tree.
    [switch]$SkipBuild,
    # Shared cache of finished executables.  Defaults to a sibling of the
    # parent of BuildRoot so the hybrid-A/B/C/D variants share one cache.
    [string]$CacheRoot = "",
    [switch]$NoCache,
    # Compute and print the input fingerprint, then exit without building.
    [switch]$PrintFingerprint,
    # FAST/DEV mode: lower C++ opt, output splitting, auto jobs, separate
    # stable build root.  Does not affect the default/signoff invocation.
    [switch]$Fast,
    # Opt-in Verilator --trace model.  Never enabled by -Fast.
    [switch]$Trace,
    # Build the Win32 keyboard front-end (sim_hybrid_main.cpp).  This is a
    # separate custom-main build; the default --binary --main path is unchanged.
    # -Interactive is an alias for convenience.
    [Alias("Interactive")]
    [switch]$Keyboard
)

$ErrorActionPreference = "Stop"

# Environment fallbacks, so the same variants can be driven from a shell:
#   $env:BESM6_OPT_LEVEL = "2"
#   $env:BESM6_CXX_OPT   = "-O2"
#   $env:BESM6_PIPE_CORE = "1"
if (-not $PSBoundParameters.ContainsKey("Opt") -and $env:BESM6_OPT_LEVEL) {
    $Opt = $env:BESM6_OPT_LEVEL
}
if (-not $PSBoundParameters.ContainsKey("CxxOpt") -and $env:BESM6_CXX_OPT) {
    $CxxOpt = $env:BESM6_CXX_OPT
}
$Pipe = $PipeCore -or ($env:BESM6_PIPE_CORE -in @("1", "true", "yes", "on"))

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent (Split-Path -Parent $Here)
. (Join-Path $Here "..\dev_mode.ps1")

if ($Fast) {
    Write-Besm6HeavyLockNotice
    if (-not $PSBoundParameters.ContainsKey("BuildRoot")) {
        $BuildRoot = Join-Path $env:TEMP "opencode\vlmachine\hybrid_fast"
    }
    if (-not $PSBoundParameters.ContainsKey("Jobs") -or $Jobs -le 0) {
        $Jobs = Get-Besm6DevJobs -GBPerJob 1.5
    }
    # -O1 is both a faster build and (per the core A/B table) slightly faster
    # at run time than Verilator's default OPT_FAST=-Os.  An explicit -CxxOpt
    # or BESM6_CXX_OPT always wins.
    if (-not $CxxOpt) { $CxxOpt = "-O1" }
}

$Suite = if ($env:OSS_CAD_SUITE) { $env:OSS_CAD_SUITE } else {
    Join-Path $env:TEMP "opencode\oss-cad\oss-cad-suite"
}
$Verilator = Join-Path $Suite "bin\verilator_bin.exe"
$MingwBin = if ($env:MINGW_BIN) { $env:MINGW_BIN } else { "C:\mingw64\bin" }
$Cxx = Join-Path $MingwBin "g++.exe"
$Make = Join-Path $MingwBin "mingw32-make.exe"
$Sh = @(
    "C:\Program Files\Git\usr\bin\sh.exe",
    "C:\Program Files\Git\bin\sh.exe",
    "C:\msys64\usr\bin\sh.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not (Test-Path $Verilator)) { throw "verilator_bin.exe not found under $Suite" }
if (-not (Test-Path $Cxx)) { throw "$Cxx not found (set MINGW_BIN)" }
if (-not (Test-Path $Make)) { throw "$Make not found (set MINGW_BIN)" }
if (-not $Sh) { throw "POSIX sh.exe not found (Git for Windows or MSYS2)" }

# Verilator --binary invokes the literal command `make`.  Use a private copy of
# mingw32-make so we do not depend on a globally installed make.
$Tools = Join-Path $BuildRoot "tools"
New-Item -ItemType Directory -Force $Tools | Out-Null
$MakeWrap = Join-Path $Tools "make.exe"
Copy-Item $Make $MakeWrap -Force

$env:PATH = "$Tools;$MingwBin;$(Split-Path -Parent $Sh);$Suite\bin;$Suite\lib;$Suite\libexec;$env:PATH"
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

$Out = Join-Path $BuildRoot "build"
$OutFwd = $Out.Replace('\', '/')
$RepoFwd = $Repo.Replace('\', '/')
$Exe = Join-Path $Out "Vbesm6_machine_tb.exe"
$FingerprintFile = Join-Path $Out "fingerprint.txt"
$BuildInfoFile = Join-Path $Out "build-info.txt"

if (-not $CacheRoot) {
    $CacheRoot = Join-Path (Split-Path -Parent $BuildRoot) "hybrid-cache"
}

# ---------------------------------------------------------------------------
# Input collection and content fingerprint
# ---------------------------------------------------------------------------

function Get-RelativeNormalized([string]$Base, [string]$Path) {
    $baseFull = [IO.Path]::GetFullPath($Base).TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    $pathFull = [IO.Path]::GetFullPath($Path)
    if ($pathFull.StartsWith($baseFull, [StringComparison]::OrdinalIgnoreCase)) {
        $relative = $pathFull.Substring($baseFull.Length)
    } else {
        $relative = $pathFull
    }
    return $relative.Replace('\', '/')
}

function Get-FileSha256([string]$Path) {
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}

# Resolve Verilog `include and C/C++ #include "..." closure from the files
# actually compiled. Hash every existing candidate, since Verilator and C++
# can search source and include directories in different orders. This also
# captures the include closure of the compiled sources. Missing includes
# are ignored: Verilator will report them if they matter.
function Add-IncludeClosure {
    param(
        [System.Collections.Generic.List[string]]$Files,
        [System.Collections.Generic.HashSet[string]]$Seen,
        [string[]]$SearchDirs
    )
    $queue = New-Object System.Collections.Generic.Queue[string]
    foreach ($file in $Files) { $queue.Enqueue($file) }
    while ($queue.Count -gt 0) {
        $file = $queue.Dequeue()
        if (-not (Test-Path -LiteralPath $file)) { continue }
        $text = Get-Content -LiteralPath $file -Raw -ErrorAction SilentlyContinue
        if ($null -eq $text) { continue }
        foreach ($match in [regex]::Matches($text, '`include\s+"([^"]+)"')) {
            $name = $match.Groups[1].Value
            $candidates = @((Join-Path (Split-Path -Parent $file) $name))
            foreach ($dir in $SearchDirs) { $candidates += (Join-Path $dir $name) }
            foreach ($candidate in $candidates) {
                if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                    $full = [IO.Path]::GetFullPath($candidate)
                    if (-not $Seen.Contains($full)) {
                        $Seen.Add($full) | Out-Null
                        $Files.Add($full)
                        $queue.Enqueue($full)
                    }
                }
            }
        }
        foreach ($match in [regex]::Matches($text, '(?m)^\s*#\s*include\s+"([^"]+)"')) {
            $name = $match.Groups[1].Value
            $candidates = @((Join-Path (Split-Path -Parent $file) $name))
            foreach ($dir in $SearchDirs) { $candidates += (Join-Path $dir $name) }
            foreach ($candidate in $candidates) {
                if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                    $full = [IO.Path]::GetFullPath($candidate)
                    if (-not $Seen.Contains($full)) {
                        $Seen.Add($full) | Out-Null
                        $Files.Add($full)
                        $queue.Enqueue($full)
                    }
                }
            }
        }
    }
}

# RTL from the canonical filelist; entries are relative to sv/rtl, not cwd.
$rtl = Get-Content (Join-Path $Repo "sv\rtl\besm6_rtl.f") |
    Where-Object { $_.Trim() -and -not $_.Trim().StartsWith("//") } |
    ForEach-Object { [IO.Path]::GetFullPath((Join-Path $Repo ("sv\rtl\" + $_.Trim()))) }
# Replace the RTL media block with the DPI shim, keeping compile order so
# the shim's BESM6_MEDIA_PRINT_FLUSH macro is visible to the wrapper.
$mediaRtl = [IO.Path]::GetFullPath((Join-Path $Repo "sv\rtl\services\besm6_media.sv"))
$mediaDpi = Join-Path $Repo "sv\rtl\services\besm6_media_dpi.sv"
if (@($rtl | Where-Object { $_ -eq $mediaRtl }).Count -ne 1) {
    throw "expected exactly one canonical media source in besm6_rtl.f"
}
$rtl = $rtl | ForEach-Object {
    if ($_ -eq $mediaRtl) {
        $mediaDpi
    } else {
        $_
    }
}
$tb = @("besm6_ram.sv", "besm6_machine_tb.sv") |
    ForEach-Object { Join-Path $Repo ("sv\tb\" + $_) }
# Forward slashes: the generated makefile is driven by a POSIX sh, which treats
# backslashes as escapes and mangles C:\... paths into C:projects....
$cpp = @(
    "hybrid/media_dpi.cpp",
    "hybrid/vendor/media_model.cpp",
    "hybrid/vendor/media_capi.cpp"
) | ForEach-Object { "$RepoFwd/$_" }
if ($Keyboard) {
    $cpp += "$RepoFwd/verilator/hybrid/sim_hybrid_main.cpp"
}

$defines = @("-DBESM6_HYBRID_MEDIA", "-DBESM6_TB_NO_MEDIA_PROBES")
if ($Pipe) { $defines += "-DBESM6_PIPE_CORE" }
if ($NoHostedMath) { $defines += "-DBESM6_NO_HOSTED_MATH" }
if ($Keyboard) { $defines += "-DBESM6_HYBRID_KEYBOARD" }

# DEV-only code-generation levers.  Empty on the default/signoff path, so the
# Verilator command line and the fingerprint are unchanged there.
$splitArgs = if ($Fast) { Get-Besm6DevSplitArgs } else { @() }
$traceArgs = if ($Trace) { @("--trace") } else { @() }

$allFiles = New-Object System.Collections.Generic.List[string]
$seenFiles = New-Object System.Collections.Generic.HashSet[string]
foreach ($file in @($rtl) + @($tb) + @($cpp)) {
    $full = [IO.Path]::GetFullPath($file)
    if ($seenFiles.Add($full)) { $allFiles.Add($full) }
}
$filelist = Join-Path $Repo "sv\rtl\besm6_rtl.f"
if ($seenFiles.Add([IO.Path]::GetFullPath($filelist))) { $allFiles.Add($filelist) }
# The build recipe is an input too: changing flags must not silently reuse a
# binary produced by the old recipe.
if ($MyInvocation.MyCommand.Path) {
    $scriptPath = [IO.Path]::GetFullPath($MyInvocation.MyCommand.Path)
    if ($seenFiles.Add($scriptPath)) { $allFiles.Add($scriptPath) }
}
Add-IncludeClosure $allFiles $seenFiles @(
    $Repo,
    (Join-Path $Repo "sv\rtl"),
    (Join-Path $Repo "sv\tb"),
    (Join-Path $Repo "hybrid"),
    (Join-Path $Repo "hybrid\vendor")
)

$fileLines = foreach ($file in $allFiles) {
    if (Test-Path -LiteralPath $file) {
        "$(Get-RelativeNormalized $Repo $file) $(Get-FileSha256 $file)"
    }
}
$fileLines = @($fileLines | Sort-Object)

$verilatorVersion = (& $Verilator --version 2>&1 | Out-String).Trim()
$cxxVersion = (& $Cxx --version 2>&1 | Select-Object -First 1)
$makeVersion = (& $Make --version 2>&1 | Select-Object -First 1)

$devFlags = ""
if ($Fast) { $devFlags += " devsplit=1000/100" }
if ($Trace) { $devFlags += " trace=1" }
$keyboardConfig = if ($Keyboard) { " keyboard=1" } else { "" }
$configLine = "pipe=$Pipe$keyboardConfig verilator=-O$Opt cxx=$(if ($CxxOpt) { $CxxOpt } else { 'default' }) " +
    "defines=$($defines -join ',') " +
    "cflags=-D_GLIBCXX_USE_CXX11_ABI=0 ldflags=-static$devFlags"
$buildInfo = @(
    "source fingerprint inputs",
    "config:    $configLine",
    "verilator: $verilatorVersion",
    "g++:       $cxxVersion",
    "make:      $makeVersion",
    "files:     $($fileLines.Count)",
    ""
) + $fileLines
$buildInfoText = ($buildInfo -join "`n") + "`n"
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $fingerprintBytes = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($buildInfoText))
} finally {
    $sha.Dispose()
}
$Fingerprint = ([BitConverter]::ToString($fingerprintBytes) -replace '-', '').ToLowerInvariant()
$Fingerprint = $Fingerprint.Substring(0, 20)

if ($PrintFingerprint) {
    "source:      fingerprint=$Fingerprint"
    "cache dir:   $(Join-Path $CacheRoot $Fingerprint)"
    "files:       $($fileLines.Count)"
    "verilator:   $verilatorVersion"
    "g++:         $cxxVersion"
    "config:      $configLine"
    return
}

# ---------------------------------------------------------------------------
# Scoped watchdog
# ---------------------------------------------------------------------------

function Get-ProcessTreeSnapshot {
    param([int]$RootId, [System.Collections.Generic.HashSet[int]]$Known)
    $procs = Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,WorkingSetSize `
        -ErrorAction SilentlyContinue
    if ($null -eq $procs) { return $null }
    $byParent = @{}
    $workingSet = @{}
    foreach ($p in $procs) {
        $id = [int]$p.ProcessId
        $parent = [int]$p.ParentProcessId
        $workingSet[$id] = [uint64]$p.WorkingSetSize
        if (-not $byParent.ContainsKey($parent)) {
            $byParent[$parent] = New-Object System.Collections.Generic.List[int]
        }
        $byParent[$parent].Add($id) | Out-Null
    }
    $tree = New-Object System.Collections.Generic.HashSet[int]
    $stack = New-Object System.Collections.Generic.Stack[int]
    $stack.Push($RootId)
    while ($stack.Count -gt 0) {
        $id = $stack.Pop()
        if (-not $tree.Add($id)) { continue }
        if ($byParent.ContainsKey($id)) {
            foreach ($child in $byParent[$id]) { $stack.Push($child) }
        }
    }
    # Keep tracking descendants whose parent already exited (Windows keeps the
    # original ParentProcessId, so a later poll can no longer walk to them).
    foreach ($id in @($Known)) {
        if ($workingSet.ContainsKey($id)) { $tree.Add($id) | Out-Null }
    }
    foreach ($id in $tree) { $Known.Add($id) | Out-Null }
    $sum = [uint64]0
    foreach ($id in $tree) {
        if ($workingSet.ContainsKey($id)) { $sum += $workingSet[$id] }
    }
    return [pscustomobject]@{
        Ids   = @($tree)
        Bytes = $sum
    }
}

function Invoke-Watched {
    param(
        [string]$Exe,
        [string[]]$Arguments,
        [string]$Log,
        [int]$LimitMB = 8000
    )
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $proc = Start-Process -FilePath $Exe -ArgumentList $Arguments -NoNewWindow -PassThru `
        -WorkingDirectory $Repo -RedirectStandardOutput $Log `
        -RedirectStandardError "$Log.err"
    $peak = [uint64]0
    $known = New-Object System.Collections.Generic.HashSet[int]
    $known.Add($proc.Id) | Out-Null
    $killed = $false
    while (-not $proc.HasExited) {
        # Poll the process tree rooted at this build only.  Scanning globally
        # could charge (and kill) an unrelated compiler or a concurrent build.
        $snapshot = Get-ProcessTreeSnapshot -RootId $proc.Id -Known $known
        if ($null -ne $snapshot) {
            if ($snapshot.Bytes -gt $peak) { $peak = $snapshot.Bytes }
            if ($peak / 1MB -gt $LimitMB) {
                foreach ($id in $snapshot.Ids) {
                    Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
                }
                $proc | Stop-Process -Force -ErrorAction SilentlyContinue
                $killed = $true
                break
            }
        }
        Start-Sleep -Milliseconds 400
    }
    if (-not $killed) { $proc.WaitForExit(); $proc.Refresh() }
    $sw.Stop()
    $code = $proc.ExitCode
    return [pscustomobject]@{
        Exit   = if ($killed) { "KILLED" } else { $code }
        Sec    = [math]::Round($sw.Elapsed.TotalSeconds, 1)
        PeakMB = [math]::Round($peak / 1MB, 0)
    }
}

# ---------------------------------------------------------------------------
# Cache decision
# ---------------------------------------------------------------------------

$buildNeeded = $true
$cacheState = "miss"
$cacheDir = Join-Path $CacheRoot $Fingerprint

if ($SkipBuild -and (Test-Path $Exe)) {
    $buildNeeded = $false
    $cacheState = "skipped (explicit -SkipBuild)"
} elseif (-not $Force -and (Test-Path $Exe) -and (Test-Path $FingerprintFile) -and
          ((Get-Content -LiteralPath $FingerprintFile -Raw).Trim() -eq $Fingerprint)) {
    $buildNeeded = $false
    $cacheState = "hit (existing build)"
} elseif (-not $Force -and -not $NoCache -and
          (Test-Path (Join-Path $cacheDir "Vbesm6_machine_tb.exe")) -and
          ((Get-Item (Join-Path $cacheDir "Vbesm6_machine_tb.exe")).Length -gt 0)) {
    if (Test-Path $Out) { Remove-Item -Recurse -Force $Out }
    New-Item -ItemType Directory -Force $Out | Out-Null
    Copy-Item -LiteralPath (Join-Path $cacheDir "Vbesm6_machine_tb.exe") -Destination $Exe -Force
    $Fingerprint | Set-Content -LiteralPath $FingerprintFile -Encoding ascii
    foreach ($name in @("build.log", "build.log.err", "make.log", "make.log.err", "build-info.txt")) {
        $cached = Join-Path $cacheDir $name
        if (Test-Path -LiteralPath $cached) {
            Copy-Item -LiteralPath $cached -Destination (Join-Path $Out $name) -Force
        }
    }
    $buildNeeded = $false
    $cacheState = "hit (shared cache)"
}

if (-not $buildNeeded) {
    "source:      fingerprint=$Fingerprint"
    "cache:       $cacheState"
    "cache dir:   $cacheDir"
} else {
    "source:      fingerprint=$Fingerprint"
    "cache:       miss -> clean build"
    "cache dir:   $cacheDir"
    if (Test-Path $Out) { Remove-Item -Recurse -Force $Out }
    New-Item -ItemType Directory -Force $Out | Out-Null
    $buildInfoText | Set-Content -LiteralPath $BuildInfoFile -Encoding utf8
    "config:     $configLine"

    $buildStart = [Diagnostics.Stopwatch]::StartNew()
    if ($Keyboard -or $CxxOpt) {
        # A custom main (Keyboard) cannot use --main, and Verilator's generated
        # makefile hard-assigns OPT_FAST/OPT_SLOW/OPT_GLOBAL, so generate only
        # and drive make ourselves.  The default --binary --main path below is
        # untouched.
        $manualHead = if ($Keyboard) {
            @("--cc", "--exe", "--timing")
        } else {
            @("--cc", "--exe", "--main", "--timing")
        }
        $genArgs = $manualHead + @(
            "-Wno-fatal", "-I$RepoFwd/sv/rtl",
            "-CFLAGS", "-D_GLIBCXX_USE_CXX11_ABI=0",
            "-LDFLAGS", "-static"
        )
        if ($Keyboard) {
            # sim_hybrid_main.cpp uses GDI/user32 for the Win32 window.
            $genArgs += @("-LDFLAGS", "-lgdi32", "-LDFLAGS", "-luser32")
        }
        $genArgs += $defines + $splitArgs + $traceArgs + @(
            "-O$Opt", "--top-module", "besm6_machine_tb", "--Mdir", $OutFwd
        ) + $rtl + $tb + $cpp
        $r = Invoke-Watched $Verilator $genArgs (Join-Path $Out "build.log")
        "generate:   exit=$($r.Exit) sec=$($r.Sec) peakMB=$($r.PeakMB)"
        if ($r.Exit -eq "KILLED" -or ($null -ne $r.Exit -and $r.Exit -ne 0)) {
            throw "hybrid generation failed; see $Out\build.log"
        }
        $mkArgs = @("-C", $Out, "-f", "Vbesm6_machine_tb.mk",
            "-j", "$Jobs")
        if ($CxxOpt) {
            $mkArgs += @("OPT_FAST=$CxxOpt", "OPT_SLOW=$CxxOpt",
                         "OPT_GLOBAL=$CxxOpt")
        }
        $m = Invoke-Watched $Make $mkArgs (Join-Path $Out "make.log")
        "make:       exit=$($m.Exit) sec=$($m.Sec) peakMB=$($m.PeakMB)"
        $r = [pscustomobject]@{
            Exit   = $m.Exit
            Sec    = [math]::Round($r.Sec + $m.Sec, 1)
            PeakMB = [math]::Max($r.PeakMB, $m.PeakMB)
        }
    } else {
        $genArgs = @(
            "--binary", "--timing", "--build-jobs", "$Jobs",
            "-Wno-fatal", "-I$RepoFwd/sv/rtl",
            "-CFLAGS", "-D_GLIBCXX_USE_CXX11_ABI=0",
            "-LDFLAGS", "-static"
        ) + $defines + $splitArgs + $traceArgs + @(
            "-O$Opt", "--top-module", "besm6_machine_tb", "--Mdir", $OutFwd
        ) + $rtl + $tb + $cpp
        $r = Invoke-Watched $Verilator $genArgs (Join-Path $Out "build.log")
    }
    $buildStart.Stop()
    $exitText = if ($null -eq $r.Exit) { "n/a" } else { $r.Exit }
    "build:      exit=$exitText sec=$($r.Sec) peakMB=$($r.PeakMB)"
    "build total: sec=$([math]::Round($buildStart.Elapsed.TotalSeconds, 1))"
    $errLog = if (Test-Path "$Out\build.log.err") {
        Get-Content "$Out\build.log.err" -Raw
    } else { "" }
    $outLog = if (Test-Path "$Out\build.log") {
        Get-Content "$Out\build.log" -Raw
    } else { "" }
    $makeErr = if (Test-Path "$Out\make.log.err") {
        Get-Content "$Out\make.log.err" -Raw
    } else { "" }
    if ($r.Exit -eq "KILLED" -or
        ($null -ne $r.Exit -and $r.Exit -ne 0) -or
        $errLog -match '%Error' -or $outLog -match '%Error' -or
        $makeErr -match 'error') {
        throw "hybrid build failed; see $Out\build.log (and make.log)"
    }
    if (-not (Test-Path $Exe)) {
        throw "expected executable missing: $Exe (see $Out\build.log)"
    }
    $Fingerprint | Set-Content -LiteralPath $FingerprintFile -Encoding ascii
    if ($buildInfoText -and -not (Test-Path $BuildInfoFile)) {
        $buildInfoText | Set-Content -LiteralPath $BuildInfoFile -Encoding utf8
    }

    if (-not $NoCache) {
        New-Item -ItemType Directory -Force $CacheRoot | Out-Null
        $tmp = Join-Path $CacheRoot (".tmp-$Fingerprint-$PID")
        if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
        New-Item -ItemType Directory -Force $tmp | Out-Null
        Copy-Item -LiteralPath $Exe -Destination (Join-Path $tmp "Vbesm6_machine_tb.exe") -Force
        $Fingerprint | Set-Content -LiteralPath (Join-Path $tmp "fingerprint.txt") -Encoding ascii
        $buildInfoText | Set-Content -LiteralPath (Join-Path $tmp "build-info.txt") -Encoding utf8
        foreach ($name in @("build.log", "build.log.err", "make.log", "make.log.err")) {
            $source = Join-Path $Out $name
            if (Test-Path -LiteralPath $source) {
                Copy-Item -LiteralPath $source -Destination (Join-Path $tmp $name) -Force
            }
        }
        if (Test-Path $cacheDir) {
            Remove-Item -Recurse -Force $tmp
        } else {
            Move-Item -LiteralPath $tmp -Destination $cacheDir
        }
        "cache store: $cacheDir"
    }
}

$cppGenerated = @(Get-ChildItem $Out -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Extension -in ".cpp", ".h" })
if ($cppGenerated.Count -gt 0) {
    $largest = $cppGenerated | Sort-Object Length -Descending | Select-Object -First 1
    "generated C++: $([math]::Round(($cppGenerated | Measure-Object Length -Sum).Sum / 1MB, 2)) MB " +
        "in $($cppGenerated.Count) files"
    if ($largest) {
        "largest TU:    $($largest.Name) = $([math]::Round($largest.Length / 1MB, 2)) MB"
    }
}
"executable:    $Exe ($([math]::Round((Get-Item $Exe).Length / 1MB, 2)) MB)"
