#requires -Version 7.0
<#
.SYNOPSIS
    EXPERIMENTAL: run one BESM-6 Gowin GW5A synthesis-flow variant on a
    block-level netlist and record mapped cells, runtime and peak RAM.

.DESCRIPTION
    This is an experiment driver, not a product flow.  It reproduces the
    current board-build "no-share / abc -lut 4" prefix and lets a caller
    substitute:

      * the `share` variant (none/full/fast/pattern-limit/limit/per-module),
      * the LUT mapper (`abc -lut 4` or the official `abc9 -maxlut 8 -W 500`),
      * whether the design is flattened before `share`.

    It runs exactly ONE Yosys job (one process, one ABC child at a time), at
    below-normal priority, with a free-RAM guard and a hard timeout.  It never
    runs the full SoC or the full Tang top.

    Mapped cell counts come from `stat -json` after the Gowin cell mapping, so
    they are Yosys cell counts, not nextpnr fit numbers.  `LUT1..LUT4` each
    occupy one LUT4 site before wide-LUT packing; `MUX2_LUT5..8` are the wide
    mux cells made by ABC9.  See docs/flow-optimization.md for how these map to
    the recorded nextpnr LUT4 baseline.

.PARAMETER Block
    fpu       -> besm6_fpu_unit                 (small)
    core_pipe -> besm6_core_pipe                (medium, no OOC harness)
    core_ooc  -> besm6_core_pipe_ooc            (medium; 24,967-LUT4 P&R baseline)
    print     -> besm6_print                    (hosted *64 service block)
    print_noreal -> besm6_print with BESM6_PRINT_NO_REAL (192-bit real
                   formatter removed; formats 3/11 trap)
    media     -> besm6_media                    (hosted *57/*70/*71 service block)
    wrapper_print -> besm6_print_wrapper_ooc    (small SoC-facing print-only wrapper)
    wrapper_print_noreal -> print-only wrapper with BESM6_PRINT_NO_REAL
    wrapper_media -> besm6_media_wrapper_ooc    (small SoC-facing media-only wrapper)
    full      -> besm6_tang138k_full_top        (full 138K board wrapper; heavy)

.PARAMETER Share
    none      no share pass (current board flow)
    full      share
    fast      share -fast
    pattern   share -pattern-limit <n>
    limit     share -limit <n>
    module    share <ShareModule>/*  (wildcard module pattern, e.g.
              besm6_fpu_unit*; implies read_slang --keep-hierarchy and no
              early flatten; flatten happens after share unless -NoFlatten)

.PARAMETER Mapper
    abc   legacy `abc -lut 4` (current board flow)
    abc9  official `synth_gowin` map_luts: abc9 -maxlut 8 -W 500

.PARAMETER Coarse
    current   current board prefix (flatten first, share omitted, alumacc)
    official  synth_gowin coarse order (same passes; kept separate so the
              result is labelled as the official sequence)

.EXAMPLE
    pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
      -Block core_ooc -Share none -Mapper abc

.EXAMPLE
    pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
      -Block core_ooc -Share fast -Mapper abc9

.EXAMPLE
    pwsh -NoProfile -File synth/experimental/flow_opt.ps1 `
      -Block core_ooc -Share module -ShareModule besm6_fpu_unit -Mapper abc
#>
[CmdletBinding()]
param(
  [ValidateSet('fpu', 'core_pipe', 'core_ooc', 'print', 'print_noreal',
               'media', 'wrapper_print', 'wrapper_print_noreal',
               'wrapper_media', 'full')]
  [string]$Block = 'core_ooc',

  [ValidateSet('current', 'official')]
  [string]$Coarse = 'current',

  [ValidateSet('none', 'full', 'fast', 'pattern', 'limit', 'module')]
  [string]$Share = 'none',

  [int]$ShareLimit = 0,
  [int]$SharePatternLimit = 1000,
  [string]$ShareModule = '',

  [ValidateSet('abc', 'abc9')]
  [string]$Mapper = 'abc',

  [switch]$NoFlatten,
  [switch]$EmitJson,

  [string]$OutDir = '',
  [int]$TimeoutSec = 1800,
  [int]$MinFreeGB = 6,
  [double]$SafetyFreeGB = 1.5,
  [int]$WaitFreeSec = 120,

  [ValidateSet('BelowNormal', 'Normal', 'Idle')]
  [string]$Priority = 'BelowNormal',

  [string]$Suite = 'C:\tools\b6-toolchain\oss-cad-suite'
)

$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $repo

$yosys = Join-Path $Suite 'bin\yosys.exe'
if (-not (Test-Path -LiteralPath $yosys -PathType Leaf)) {
  throw "yosys not found at $yosys (pass -Suite)"
}
$env:YOSYSHQ_ROOT = $Suite
$env:PATH = "$Suite\bin;$Suite\lib;$env:PATH"

# ---------------------------------------------------------------------------
# Block input
# ---------------------------------------------------------------------------
switch ($Block) {
  'fpu' {
    $top = 'besm6_fpu_unit'
    $read = @('read_slang -I sv/rtl --top besm6_fpu_unit sv/rtl/cpu/besm6_fpu_unit.sv')
    if (-not $ShareModule) { $ShareModule = 'besm6_fpu_unit' }
  }
  'core_pipe' {
    $top = 'besm6_core_pipe'
    $read = @('read_slang -I sv/rtl --top besm6_core_pipe sv/rtl/cpu/besm6_core_pipe.sv')
    if (-not $ShareModule) { $ShareModule = 'besm6_fpu_unit*' }
  }
  'core_ooc' {
    $top = 'besm6_core_pipe_ooc'
    $read = @(
      'read_slang -I sv/rtl --top besm6_core_pipe_ooc synth/ecp5/besm6_core_pipe_ooc.sv sv/rtl/cpu/besm6_core_pipe.sv'
    )
    if (-not $ShareModule) { $ShareModule = 'besm6_fpu_unit*' }
  }
  'print' {
    # Hosted *64 print/formatting service, module level.  This is the block
    # that carries the 192-bit decimal real formatter.
    $top = 'besm6_print'
    $read = @('read_slang --unroll-limit 16000 -I sv/rtl --top besm6_print sv/rtl/services/besm6_print.sv')
    if (-not $ShareModule) { $ShareModule = 'besm6_print*' }
  }
  'print_noreal' {
    # Print service with the 192-bit decimal real formatter removed.  Formats
    # 3/11 trap; the rest of *64 is unchanged.  This isolates the formatter as
    # the module-level synthesis blocker.
    $top = 'besm6_print'
    $read = @('read_slang --unroll-limit 16000 -DBESM6_PRINT_NO_REAL -I sv/rtl --top besm6_print sv/rtl/services/besm6_print.sv')
    if (-not $ShareModule) { $ShareModule = 'besm6_print*' }
  }
  'media' {
    # Hosted *57/*70/*71 media/terminal service, module level (no storage
    # arrays: the drum/disk image is external).
    $top = 'besm6_media'
    $read = @('read_slang --unroll-limit 16000 -I sv/rtl --top besm6_media sv/rtl/services/besm6_media.sv')
    if (-not $ShareModule) { $ShareModule = 'besm6_media*' }
  }
  'wrapper_print' {
    # SoC-facing *64-only wrapper: dispatch + wrapper FSM + besm6_print, with
    # math/media tied off.  Exercises the BESM6_PRINT_ONLY build option.
    $top = 'besm6_print_wrapper_ooc'
    $read = @(
      'read_slang --unroll-limit 16000 -DBESM6_PRINT_ONLY -I sv/rtl --top besm6_print_wrapper_ooc sv/rtl/common/besm6_pkg.sv synth/experimental/besm6_print_wrapper_ooc.sv sv/rtl/services/besm6_xc_wrapper.sv sv/rtl/services/besm6_print.sv'
    )
    if (-not $ShareModule) { $ShareModule = 'besm6_print*' }
  }
  'wrapper_print_noreal' {
    # SoC-facing print-only wrapper with the 192-bit real formatter removed.
    # This is the reduced print-only build candidate (formats 3/11 trap).
    $top = 'besm6_print_wrapper_ooc'
    $read = @(
      'read_slang --unroll-limit 16000 -DBESM6_PRINT_ONLY -DBESM6_PRINT_NO_REAL -I sv/rtl --top besm6_print_wrapper_ooc sv/rtl/common/besm6_pkg.sv synth/experimental/besm6_print_wrapper_ooc.sv sv/rtl/services/besm6_xc_wrapper.sv sv/rtl/services/besm6_print.sv'
    )
    if (-not $ShareModule) { $ShareModule = 'besm6_print*' }
  }
  'wrapper_media' {
    $top = 'besm6_media_wrapper_ooc'
    $read = @(
      'read_slang --unroll-limit 16000 -DBESM6_MEDIA_ONLY -I sv/rtl --top besm6_media_wrapper_ooc sv/rtl/common/besm6_pkg.sv synth/experimental/besm6_media_wrapper_ooc.sv sv/rtl/services/besm6_xc_wrapper.sv sv/rtl/services/besm6_media.sv'
    )
    if (-not $ShareModule) { $ShareModule = 'besm6_media*' }
  }
  'full' {
    # Full 138K board wrapper: 64K main, SD menu, full math/print/media,
    # selectable video.  This is a full-SoC run, not a block; use it only when
    # the host has the RAM/time budget.  It is not a P&R/fit claim.
    $top = 'besm6_tang138k_full_top'
    $fullSources = Get-Content -LiteralPath 'fpga/tang138k/besm6_tang138k.f' |
      ForEach-Object { $_.Trim() } |
      Where-Object {
        $_ -and -not $_.StartsWith('//') -and -not $_.StartsWith('#') -and
        -not $_.StartsWith('+incdir+') -and
        # Included by besm6_service_dispatch.sv (no include guard).
        $_ -ne 'sv/rtl/soc/besm6_supervisor.sv'
      }
    $read = @(
      ('read_slang --single-unit --unroll-limit 16000 -I sv/rtl --top besm6_tang138k_full_top ' +
       ($fullSources -join ' '))
    )
    if (-not $ShareModule) { $ShareModule = 'besm6_print*' }
  }
}

# read_slang flattens by default.  A per-module share needs the hierarchy kept;
# this is the frontend's experimental --keep-hierarchy path.  The block alone
# (fpu) is already one module, so it does not need the flag.
if ($Share -eq 'module' -and $Block -ne 'fpu') {
  $read = $read | ForEach-Object { $_ -replace '^read_slang ', 'read_slang --keep-hierarchy ' }
}

# ---------------------------------------------------------------------------
# Output directory
# ---------------------------------------------------------------------------
if (-not $OutDir) {
  $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
  $tag = "$Block-$Coarse-$($Share)$(if ($ShareLimit) { "-l$ShareLimit" })$(if ($Share -eq 'pattern') { "-p$SharePatternLimit" })-$Mapper"
  if ($NoFlatten) { $tag += '-noflat' }
  $OutDir = Join-Path $env:TEMP "opencode\flow-opt\$stamp-$tag"
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path

$ysFile = Join-Path $OutDir 'flow.ys'
$logFile = Join-Path $OutDir 'yosys.log'
$statFile = Join-Path $OutDir 'stat.json'
$preStatFile = Join-Path $OutDir 'stat-pre-share.json'
$resultFile = Join-Path $OutDir 'result.json'
$jsonFile = Join-Path $OutDir "$top.json"

# ---------------------------------------------------------------------------
# Build the Yosys script
# ---------------------------------------------------------------------------
$ys = [System.Collections.Generic.List[string]]::new()
function Add-Lines([string[]]$Lines) { foreach ($l in $Lines) { $ys.Add($l) } }

$ys.Add("# generated by synth/experimental/flow_opt.ps1")
$ys.Add("# block=$Block coarse=$Coarse share=$Share mapper=$Mapper noflatten=$($NoFlatten.IsPresent)")
Add-Lines $read
$ys.Add('read_verilog -specify -DTIMING=1 -lib +/gowin/cells_sim.v')
$ys.Add('read_verilog -specify -DTIMING=1 -lib +/gowin/cells_xtra_gw5a.v')
$ys.Add("hierarchy -check -top $top")

# Early flatten is the current-flow behaviour.  `module` share needs the
# hierarchy to stay intact until after the selected-module share pass.
$earlyFlatten = (-not $NoFlatten.IsPresent) -and ($Share -ne 'module')
$ys.Add('proc')
$ys.Add('check')
if ($earlyFlatten) { $ys.Add('flatten') }
$ys.Add('tribuf -logic')
$ys.Add('deminout')
$ys.Add('opt_expr')
$ys.Add('check')
$ys.Add('opt_clean')
$ys.Add('opt -nodffe -nosdff')
$ys.Add('fsm')
$ys.Add('opt')
$ys.Add('wreduce')
$ys.Add('peepopt')
$ys.Add('opt_clean')

# Capture the pre-share cell population.  Cheap, and it shows what share had
# to work with even if the later mapper is what we compare.
$ys.Add(('tee -q -o "{0}" stat -json' -f $preStatFile.Replace('\', '/')))

switch ($Share) {
  'none'    { $ys.Add('# share deliberately omitted (current board flow)') }
  'full'    { $ys.Add('share') }
  'fast'    { $ys.Add('share -fast') }
  'pattern' {
    if ($SharePatternLimit -le 0) { throw '-SharePatternLimit must be > 0' }
    $ys.Add("share -pattern-limit $SharePatternLimit")
  }
  'limit' {
    if ($ShareLimit -le 0) { throw '-ShareLimit must be > 0' }
    $ys.Add("share -limit $ShareLimit")
  }
  'module' {
    # <mod_pattern>/<obj_pattern>: every object inside the matching modules.
    # With --keep-hierarchy the FPU's specialised module name is e.g.
    # besm6_fpu_unit$<top>.<path>, so the pattern normally ends in '*'.
    $ys.Add("share $ShareModule/*")
  }
}

if ($Share -eq 'module' -and -not $NoFlatten.IsPresent) {
  $ys.Add('flatten')
}

# ---------------------------------------------------------------------------
# Remaining Gowin mapping.  This is the current board prefix, which is also
# the synth_gowin coarse/map order for family gw5a (no mul2dsp/dsp_map there).
# The only flow-level substitution is the mapper below.
# ---------------------------------------------------------------------------
$ys.Add('alumacc')
$ys.Add('opt')
$ys.Add('memory -nomap')
$ys.Add('opt_clean')
$ys.Add('memory_libmap -lib +/gowin/lutrams.txt -lib +/gowin/brams.txt')
$ys.Add('techmap -map +/gowin/lutrams_map.v -map +/gowin/brams_map.v')
$ys.Add('opt -fast -mux_undef -undriven -fine')
$ys.Add('memory_map')
$ys.Add('opt -undriven -fine')
$ys.Add('techmap -map +/techmap.v -map +/gowin/arith_map.v')
$ys.Add('opt -fast')
$ys.Add('iopadmap -bits -inpad IBUF O:I -outpad OBUF I:O -toutpad TBUF ~OEN:I:O -tinoutpad IOBUF ~OEN:O:I:IO A:top')
$ys.Add('opt_clean')

# `synth_gowin -family gw5a` legalizes only DFFCE/DFFPE/DFFRE/DFFSE
# (-strict-gw5a-dffs).  The generic dfflegalize set also permits
# $_DFF_?P?_ / $_SDFF_?P?_, which map to DFFR/DFFS and change what ABC9 sees.
# Keep both so the current board flow and the official gw5a sequence can be
# compared without conflating the FF legalization with the LUT mapper.
if ($Coarse -eq 'official') {
  $ys.Add('dfflegalize -cell $_DFF_?_ 0 -cell $_DFFE_?P_ 0 -cell $_SDFFE_?P?P_ r -cell $_DFFE_?P?P_ r -cell $_DLATCH_?_ x -cell $_DLATCH_?P?_ x')
} else {
  $ys.Add('dfflegalize -cell $_DFF_?_ 0 -cell $_DFFE_?P_ 0 -cell $_SDFF_?P?_ r -cell $_SDFFE_?P?P_ r -cell $_DFF_?P?_ r -cell $_DFFE_?P?P_ r -cell $_DLATCH_?_ x -cell $_DLATCH_?P?_ x')
}

$ys.Add('techmap -map +/gowin/cells_map.v')
$ys.Add('techmap -map +/gowin/cells_latch.v')
$ys.Add('opt_expr -mux_undef')
$ys.Add('simplemap')
$ys.Add('sort')

if ($Mapper -eq 'abc9') {
  $ys.Add('read_verilog -icells -lib -specify -DTIMING=1 +/abc9_model.v')
  $ys.Add('abc9 -maxlut 8 -W 500')
} else {
  $ys.Add('abc -lut 4')
}

$ys.Add('clean')
$ys.Add('techmap -map +/gowin/cells_map.v')
$ys.Add('opt_lut_ins -tech gowin')
$ys.Add('hilomap -singleton -hicell VCC V -locell GND G')
$ys.Add('clean')
$ys.Add('autoname')
$ys.Add('hierarchy -check')
$ys.Add('check -noinit')
$ys.Add('blackbox =A:whitebox')
$ys.Add(('tee -o "{0}" stat -json' -f $statFile.Replace('\', '/')))
if ($EmitJson) {
  $ys.Add(('write_json "{0}"' -f $jsonFile.Replace('\', '/')))
}

Set-Content -LiteralPath $ysFile -Encoding ascii -Value ($ys -join "`n")

# ---------------------------------------------------------------------------
# RAM guard and process-tree monitor
# ---------------------------------------------------------------------------
function Get-FreeGB {
  $os = Get-CimInstance Win32_OperatingSystem
  return [math]::Round($os.FreePhysicalMemory / 1MB, 2)
}

$free = Get-FreeGB
if ($free -lt $MinFreeGB) {
  Write-Host "Free RAM ${free} GB < MinFreeGB ${MinFreeGB}; waiting up to ${WaitFreeSec}s ..."
  $deadline = (Get-Date).AddSeconds($WaitFreeSec)
  while ((Get-Date) -lt $deadline -and (Get-FreeGB) -lt $MinFreeGB) {
    Start-Sleep -Seconds 5
  }
  $free = Get-FreeGB
  if ($free -lt $MinFreeGB) {
    throw "Not enough free RAM: ${free} GB < ${MinFreeGB} GB. Not starting Yosys."
  }
}

Write-Host "=== flow_opt: $Block / coarse=$Coarse / share=$Share / mapper=$Mapper"
Write-Host "    out=$OutDir"
Write-Host "    free=${free}GB timeout=${TimeoutSec}s"
Write-Host "    yosys -s $ysFile"

$sw = [Diagnostics.Stopwatch]::StartNew()
$proc = Start-Process -FilePath $yosys `
  -ArgumentList @('-q', '-l', $logFile, '-s', $ysFile) `
  -PassThru -NoNewWindow `
  -RedirectStandardOutput (Join-Path $OutDir 'stdout.txt') `
  -RedirectStandardError (Join-Path $OutDir 'stderr.txt')

try { $proc.PriorityClass = [Diagnostics.ProcessPriorityClass]::$Priority } catch { }

$peakBytes = 0L
$timedOut = $false
$oomKilled = $false
$sample = 0

function Get-ProcessTreeIds([int]$RootId) {
  $all = Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId
  $ids = [System.Collections.Generic.List[int]]::new()
  $ids.Add($RootId)
  for ($i = 0; $i -lt 8; $i++) {
    $added = $false
    foreach ($p in $all) {
      $pidValue = [int]$p.ProcessId
      $ppid = [int]$p.ParentProcessId
      if ($ids.Contains($ppid) -and -not $ids.Contains($pidValue)) {
        $ids.Add($pidValue)
        $added = $true
      }
    }
    if (-not $added) { break }
  }
  return $ids
}

while (-not $proc.HasExited) {
  $sample++
  $ids = Get-ProcessTreeIds -RootId $proc.Id
  $ws = 0L
  foreach ($id in $ids) {
    $p = Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($p) { $ws += $p.WorkingSet64 }
  }
  if ($ws -gt $peakBytes) { $peakBytes = $ws }

  if ($sw.Elapsed.TotalSeconds -gt $TimeoutSec) {
    $timedOut = $true
    break
  }
  # Protect the host and the concurrent P&R job.
  if (($sample % 3) -eq 0 -and (Get-FreeGB) -lt $SafetyFreeGB) {
    $oomKilled = $true
    break
  }
  Start-Sleep -Milliseconds 1000
}

if ($timedOut -or $oomKilled) {
  # Kill the whole tree: yosys and any yosys-abc child.
  $ids = Get-ProcessTreeIds -RootId $proc.Id
  foreach ($id in ($ids | Sort-Object -Descending)) {
    Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
  }
  $proc.WaitForExit(10000) | Out-Null
}
$sw.Stop()

$exitCode = $null
try { $exitCode = $proc.ExitCode } catch { }
# PeakWorkingSet64 is still readable on the retained Process object on Windows.
try {
  if ($proc.PeakWorkingSet64 -and $proc.PeakWorkingSet64 -gt $peakBytes) {
    $peakBytes = $proc.PeakWorkingSet64
  }
} catch { }

# ---------------------------------------------------------------------------
# Parse mapped cell counts
# ---------------------------------------------------------------------------
$cells = $null
if (Test-Path -LiteralPath $statFile) {
  try {
    $cells = (Get-Content -LiteralPath $statFile -Raw | ConvertFrom-Json).design.num_cells_by_type
  } catch {
    $cells = $null
  }
}

$types = @{}
if ($cells) {
  foreach ($p in $cells.PSObject.Properties) { $types[$p.Name] = [int]$p.Value }
}
function CellCount([string]$Name) { if ($types.ContainsKey($Name)) { return $types[$Name] } else { return 0 } }

$lut1 = CellCount 'LUT1'
$lut2 = CellCount 'LUT2'
$lut3 = CellCount 'LUT3'
$lut4 = CellCount 'LUT4'
$alu = CellCount 'ALU'
$mux2 = 0
foreach ($n in 5..8) { $mux2 += CellCount "MUX2_LUT$n" }
$dff = 0
foreach ($k in $types.Keys) { if ($k -like 'DFF*') { $dff += $types[$k] } }
$lutTotal = $lut1 + $lut2 + $lut3 + $lut4

$shareCrash = ($exitCode -eq -1073741571) -or ($exitCode -eq 3221225725) -or ($exitCode -eq -1073741819)
$status = if ($timedOut) { 'TIMEOUT' }
          elseif ($oomKilled) { 'OOM_KILLED' }
          elseif ($shareCrash) { 'STACK_OVERFLOW_0xC00000FD' }
          elseif ($exitCode -ne 0) { "FAIL_EXIT_$exitCode" }
          else { 'OK' }

$result = [ordered]@{
  block              = $Block
  top                = $top
  coarse             = $Coarse
  share              = $Share
  share_limit        = $ShareLimit
  share_pattern_limit = $SharePatternLimit
  share_module       = if ($Share -eq 'module') { $ShareModule } else { '' }
  mapper             = $Mapper
  no_flatten         = $NoFlatten.IsPresent
  status             = $status
  exit_code          = $exitCode
  wall_s             = [math]::Round($sw.Elapsed.TotalSeconds, 1)
  peak_ram_mb        = [math]::Round($peakBytes / 1MB, 1)
  free_gb_before     = $free
  lut1               = $lut1
  lut2               = $lut2
  lut3               = $lut3
  lut4               = $lut4
  lut_total          = $lutTotal
  alu                = $alu
  mux2_lut5_8        = $mux2
  dff                = $dff
  total_cells        = if ($cells) { ($types.Values | Measure-Object -Sum).Sum } else { $null }
  stat_json          = $statFile
  log                = $logFile
  ys                 = $ysFile
  json_netlist       = if ($EmitJson -and (Test-Path -LiteralPath $jsonFile)) { $jsonFile } else { '' }
}
$result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $resultFile -Encoding utf8
$result | ConvertTo-Json -Depth 4
