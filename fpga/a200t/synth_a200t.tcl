# synth_a200t.tcl - Vivado batch script for the BESM-6 A200T profile.
#
# NOT RUN IN THIS REPOSITORY.  No Vivado installation, board definition,
# timing library result, utilization or bitstream is claimed.
#
# Usage (from the repository root):
#   vivado -mode batch -source fpga/a200t/synth_a200t.tcl
#   vivado -mode batch -source fpga/a200t/synth_a200t.tcl -tclargs 65536 16
#   vivado -mode batch -source fpga/a200t/synth_a200t.tcl -tclargs 131072 17
#   vivado -mode batch -source fpga/a200t/synth_a200t.tcl -tclargs 32768 15 0
#     (the optional third argument selects PAGED_MMU; default 0)
#
# Or set BESM6_MEM_WORDS / BESM6_PHYS_ADDR_W in the environment.  The two
# values must agree:
#   32768/15 = 32K x 48 (default, 1.57 Mb)
#   65536/16 = 64K x 48 (3.15 Mb)
#   131072/17 = 128K x 48 (6.29 Mb)
# All three fit the XC7A200T's 13.1 Mb of block RAM; that is a capacity
# statement, not a placed-and-routed result.

set script_dir [file dirname [file normalize [info script]]]
set repo_root  [file normalize [file join $script_dir .. ..]]
cd $repo_root

set mem_words   32768
set phys_addr_w 15
set paged_mmu   0
if {[info exists ::env(BESM6_MEM_WORDS)]} {
    set mem_words $::env(BESM6_MEM_WORDS)
}
if {[info exists ::env(BESM6_PHYS_ADDR_W)]} {
    set phys_addr_w $::env(BESM6_PHYS_ADDR_W)
}
if {[info exists ::env(BESM6_PAGED_MMU)]} {
    set paged_mmu $::env(BESM6_PAGED_MMU)
}
if {[llength $argv] >= 2} {
    lassign $argv mem_words phys_addr_w
}
if {[llength $argv] >= 3} {
    set paged_mmu [lindex $argv 2]
}
if {$mem_words != (1 << $phys_addr_w)} {
    error "MEM_WORDS ($mem_words) must equal 1 << PHYS_ADDR_W ($phys_addr_w)"
}
if {$phys_addr_w < 15 || $phys_addr_w > 17} {
    error "PHYS_ADDR_W must be 15, 16 or 17 (got $phys_addr_w)"
}
if {$paged_mmu != 0 && $paged_mmu != 1} {
    error "PAGED_MMU must be 0 or 1 (got $paged_mmu)"
}

set part xc7a200tfbg676-2
set top  besm6_a200t_top

puts "BESM6 A200T: top=$top part=$part MEM_WORDS=$mem_words PHYS_ADDR_W=$phys_addr_w PAGED_MMU=$paged_mmu"
puts "BESM6 A200T: XDC pins are placeholders; verify board pinout first."

# Read the source list (paths relative to the repository root).
set sv_files {}
set incdir_args {}
set fh [open [file join $script_dir besm6_a200t.f] r]
while {[gets $fh line] >= 0} {
    set line [string trim $line]
    if {$line eq "" || [string match "//*" $line]} { continue }
    if {[string match "+incdir+*" $line]} {
        lappend incdir_args -I [string range $line 8 end]
    } else {
        lappend sv_files $line
    }
}
close $fh

read_verilog -sv {*}$incdir_args {*}$sv_files
read_xdc [file join $script_dir besm6_a200t_top.xdc]

# Parameter values are passed as generics.  If the installed Vivado does not
# accept these -generic options, edit the defaults in
# fpga/a200t/besm6_a200t_top.sv instead; the RTL values must still agree.
synth_design -top $top -part $part \
    -generic MEM_WORDS=$mem_words -generic PHYS_ADDR_W=$phys_addr_w \
    -generic PAGED_MMU=$paged_mmu

write_checkpoint -force [file join $script_dir post_synth.dcp]
report_utilization -file [file join $script_dir post_synth_utilization.rpt]
report_timing_summary -file [file join $script_dir post_synth_timing.rpt] \
    -delay_type max

# Optional implementation stages.  They are deliberately behind an explicit
# switch because this repository cannot run or verify them.
if {[info exists ::env(BESM6_IMPL)] && $::env(BESM6_IMPL) ne "0"} {
    puts "BESM6 A200T: running opt/place/route at user request (unverified)."
    opt_design
    place_design
    route_design
    report_utilization -file [file join $script_dir post_route_utilization.rpt]
    report_timing_summary -file [file join $script_dir post_route_timing.rpt]
    write_checkpoint -force [file join $script_dir post_route.dcp]
    if {[info exists ::env(BESM6_BITSTREAM)] && $::env(BESM6_BITSTREAM) ne "0"} {
        write_bitstream -force [file join $script_dir besm6_a200t.bit]
    }
}

puts "BESM6 A200T: script complete. Reports are generated artifacts; no"
puts "BESM6 A200T: fit, fmax or hardware-boot claim is made by this repository."
