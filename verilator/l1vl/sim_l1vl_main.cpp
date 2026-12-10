// sim_l1vl_main.cpp -- fast Verilator harness for the OS Dubna L1 native boot.
//
// This is the Verilator counterpart of sv/tb/tb_besm6_os_boot.sv.  It
// instantiates the real `besm6_native_soc_top` (CPU + MMU + 128K sim memory +
// native I/O + pult + bus) and drives it from C++ with a raw eval() clock loop.
// The drum/disk media backend is modelled in C++ (same semantics and bank/zone
// layout as sv/tb/besm6_os_media.sv); no SV testbench or --timing scheduler is
// used, which is what makes the 100M+ cycle L1 run practical.
//
// The boot sequence (clear page 0, restore boot switches, pult-9 sequencer,
// checksum patch, start DD at 1000) mirrors tb_besm6_os_boot.sv.
//
// Build with verilator/l1vl/build_l1vl.ps1; run with run_l1vl.ps1.

#include "Vbesm6_native_soc_top.h"
#include "Vbesm6_native_soc_top___024root.h"
#include "verilated.h"

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

// ---------------------------------------------------------------------------
// Constants copied from tb_besm6_os_boot.sv (no RTL changes).
// ---------------------------------------------------------------------------
static const uint64_t MASK48 = 0x0000FFFFFFFFFFFFULL;

static const uint64_t CLEAR_W1 = 0x0080001A03FFULL;
static const uint64_t CLEAR_W2 = 0x1000001AFFFFULL;
static const uint64_t CLEAR_W3 = 0x1E80020D8000ULL;

static const uint64_t TR1_BOOT = 0x4000008000F4ULL;
static const uint64_t TR2_BOOT = 0x1D8000000001ULL;
static const uint64_t TR3_BOOT = 0x000000000000ULL;
static const uint64_t TR4_BOOT = 0x000000FFFFFFULL;
static const uint64_t TR5_BOOT = 0x000001000000ULL;
static const uint64_t TR6_BOOT = 0x00F0FFFF000070ULL;
// BUILD/boot_dubna-25.b6, switch register 7: 0000 0300 0140 1200.
// The 0300 group (bits 35:24) is the machine/task configuration; dropping it
// (the previous 0x000000060280 value) leaves the OS configuring a different
// machine and scheduling the user overlay 0o71073 instead of the monitor.
static const uint64_t TR7_BOOT = 0x0000C0060280ULL;  // 0o0000030001401200

static const int DD_ZONE = 0240;   // drum 25 in dubdrum2.bin (octal 240)
static const int MS21_ZONE = 4;    // disk9 physical zones 4..35
static const int MS22_ZONE = 36;   // disk9 physical zones 36..67

static const int MEDIA_ZONES = 256;
static const int ZONE_WORDS = 1032;
static const int BANK_WORDS = MEDIA_ZONES * ZONE_WORDS;
static const int TOTAL_WORDS = 4 * BANK_WORDS;

// ---------------------------------------------------------------------------
// Options.
// ---------------------------------------------------------------------------
struct Options {
    std::string dd_hex;
    std::string ms21_hex;
    std::string ms22_hex;
    std::string drum1_bin;
    std::string drum2_bin;
    std::string trace_path;
    std::string dump_mem;
    uint64_t max_cycles = 150000000ULL;
    uint64_t clear_max = 40000ULL;
    uint64_t pult_max = 8000000ULL;
    uint64_t dd_max = 0;  // 0 -> max_cycles
    uint64_t timer_period = 0;
    // SIMH CLK_DELAY: one GRP_TIMER tick every 4000 guest instructions
    // (250 Hz at the simulator's nominal 1 MIPS).  This is the default L1
    // timer model; a non-zero --timer-period selects the cycle-based model.
    uint64_t timer_instr_period = 4000;
    // Extra retired-instruction offset applied once, to the first tick.  SIMH
    // schedules fast_clk from a calibrated real-time clock, so the first tick
    // after reset is not necessarily exactly CLK_DELAY instructions after the
    // retired count starts.  The default 0 keeps the documented CLK_DELAY
    // model; the L1 comparison can calibrate the phase to the SIMH trace.
    int64_t timer_instr_phase = 0;
    uint64_t dma_log_limit = 512;
    uint64_t grp_log_limit = 256;
    uint64_t tty_drain_cycles = 0;  // 0: stop on first decoded line-serial char
    // Continue for N cycles after the first parallel Consul character (instead
    // of stopping at the first newline / "!!!").  Used to capture the complete
    // OS Dubna operator banner.
    uint64_t console_drain_cycles = 0;
    // Scripted operator input on Consul 0, mirroring SIMH's `send "..."` on
    // tty25 (see docs/traces/os-dubna/simh-trace.ini).  One character is
    // delivered through console_rx_valid_i/data_i at a time, gated on the OS
    // arming the Consul-1 input interrupt (MPRP bit 11) and on the guest
    // having read the previous character.  Escapes (\r \n \t \\ \xNN) are
    // decoded at startup.
    std::string console_in;
    // Optional explicit arm cycle.  0 = arm when MPRP bit 11 is set.
    uint64_t console_in_start_cyc = 0;
    uint64_t progress_every = 5000000ULL;
    bool irq_trace = false;
    bool quiet_dma = false;
    // Focused diagnostic for the CHAN3/GRP completion path: log GRP/MGRP/irq
    // and the core IRQ latch at the dispatch and channel-service PCs.
    bool chan3_trace = false;
    // Per-instruction context trace for a cycle window.  Diagnostic only; it
    // does not change RTL behavior.  Used for the OS-Dubna task/context diff
    // against the SIMH trace around 0o1205..0o1465.
    uint64_t pctrace_cyc_lo = 0;
    uint64_t pctrace_cyc_hi = 0;
    uint64_t pctrace_limit = 40000;
};

static bool file_exists(const std::string& path) {
    std::ifstream f(path, std::ios::binary);
    return f.good();
}

static uint64_t parse_u64(const std::string& s) {
    if (s.empty()) return 0;
    int base = 10;
    size_t start = 0;
    if (s.size() > 2 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
        base = 16;
        start = 2;
    }
    return std::strtoull(s.c_str() + start, nullptr, base);
}

static bool starts_with(const std::string& s, const char* p) {
    return s.rfind(p, 0) == 0;
}

// Decode the small escape set accepted by --console-in.  A literal backslash
// before anything else is kept.  This mirrors what a shell/`send` string would
// carry without requiring the user to embed raw control bytes in argv.
static std::vector<uint8_t> decode_escapes(const std::string& s) {
    std::vector<uint8_t> out;
    out.reserve(s.size());
    auto hexval = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    };
    for (size_t i = 0; i < s.size(); ++i) {
        char c = s[i];
        if (c != '\\' || i + 1 >= s.size()) { out.push_back(static_cast<uint8_t>(c)); continue; }
        char n = s[++i];
        switch (n) {
            case 'r': out.push_back(0x0D); break;
            case 'n': out.push_back(0x0A); break;
            case 't': out.push_back(0x09); break;
            case 'e': out.push_back(0x1B); break;
            case '0': out.push_back(0x00); break;
            case '\\': out.push_back('\\'); break;
            case 'x': {
                int h = (i + 1 < s.size()) ? hexval(s[i + 1]) : -1;
                int l = (i + 2 < s.size()) ? hexval(s[i + 2]) : -1;
                if (h >= 0 && l >= 0) { out.push_back(static_cast<uint8_t>((h << 4) | l)); i += 2; }
                else out.push_back('x');
                break;
            }
            default: out.push_back(static_cast<uint8_t>(n)); break;
        }
    }
    return out;
}

// Consul/Videoton operator input encoding.  This mirrors SIMH's VT340 path
// (vt_fix + even parity in bit 7), which is what the OS Dubna operator console
// actually receives:
//   CR/LF -> 0x03 (ETX = Enter), DEL -> 0x08, else the ASCII byte;
//   bit 7 is set when the low 7 bits have an odd number of ones so the 8-bit
//   code carries even parity.
// The raw SIMH trace values confirm this: '0'->0x30, '4'->0xB4, 'T'->0xD4,
// 'A'->0x41, '1'->0xB1, 'P'->0x50, Enter->0x03.
static uint8_t consul_encode(uint8_t c) {
    if (c == '\r' || c == '\n') c = 0x03;
    else if (c == 0x7F) c = 0x08;
    unsigned ones = 0;
    for (int i = 0; i < 8; ++i) ones += (c >> i) & 1u;
    if (ones & 1u) c |= 0x80;
    return c;
}

static Options parse_options(int argc, char** argv) {
    Options o;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        std::string key, val;
        bool has_val = false;
        size_t eq = a.find('=');
        if (eq != std::string::npos) {
            key = a.substr(0, eq);
            val = a.substr(eq + 1);
            has_val = true;
        } else {
            key = a;
        }
        auto need_val = [&]() -> std::string {
            if (has_val) return val;
            if (i + 1 < argc) return std::string(argv[++i]);
            std::fprintf(stderr, "L1VL_ERROR missing value for %s\n", key.c_str());
            std::exit(2);
        };
        if (starts_with(key, "+")) key = key.substr(1);
        if (key == "--dd-hex" || key == "DD_HEX") o.dd_hex = need_val();
        else if (key == "--ms21-hex" || key == "MS21_HEX") o.ms21_hex = need_val();
        else if (key == "--ms22-hex" || key == "MS22_HEX") o.ms22_hex = need_val();
        else if (key == "--drum1-bin" || key == "DRUM1_BIN") o.drum1_bin = need_val();
        else if (key == "--drum2-bin" || key == "DRUM2_BIN") o.drum2_bin = need_val();
        else if (key == "--trace" || key == "TRACE") o.trace_path = need_val();
        else if (key == "--dump-mem" || key == "DUMP_MEM") o.dump_mem = need_val();
        else if (key == "--max-cycles" || key == "MAX_CYCLES") o.max_cycles = parse_u64(need_val());
        else if (key == "--clear-max" || key == "CLEAR_MAX") o.clear_max = parse_u64(need_val());
        else if (key == "--pult-max" || key == "PULT_MAX") o.pult_max = parse_u64(need_val());
        else if (key == "--dd-max" || key == "DD_MAX") o.dd_max = parse_u64(need_val());
        else if (key == "--timer-period" || key == "TIMER_PERIOD") o.timer_period = parse_u64(need_val());
        else if (key == "--timer-instr-period" || key == "TIMER_INSTR_PERIOD") o.timer_instr_period = parse_u64(need_val());
        else if (key == "--timer-instr-phase" || key == "TIMER_INSTR_PHASE") o.timer_instr_phase = static_cast<int64_t>(std::strtoll(need_val().c_str(), nullptr, 10));
        else if (key == "--dma-log-limit") o.dma_log_limit = parse_u64(need_val());
        else if (key == "--grp-log-limit") o.grp_log_limit = parse_u64(need_val());
        else if (key == "--tty-drain-cycles" || key == "TTY_DRAIN_CYCLES") o.tty_drain_cycles = parse_u64(need_val());
        else if (key == "--console-drain-cycles" || key == "CONSOLE_DRAIN_CYCLES") o.console_drain_cycles = parse_u64(need_val());
        else if (key == "--console-in" || key == "CONSOLE_IN") o.console_in = need_val();
        else if (key == "--console-in-start-cyc" || key == "CONSOLE_IN_START_CYC") o.console_in_start_cyc = parse_u64(need_val());
        else if (key == "--progress-every") o.progress_every = parse_u64(need_val());
        else if (key == "--irq-trace" || key == "IRQ_TRACE") o.irq_trace = true;
        else if (key == "--chan3-trace" || key == "CHAN3_TRACE") o.chan3_trace = true;
        else if (key == "--pctrace-cyc-lo") o.pctrace_cyc_lo = parse_u64(need_val());
        else if (key == "--pctrace-cyc-hi") o.pctrace_cyc_hi = parse_u64(need_val());
        else if (key == "--pctrace-limit") o.pctrace_limit = parse_u64(need_val());
        else if (key == "--quiet-dma") o.quiet_dma = true;
        else if (key == "--help" || key == "-h") {
            std::printf(
                "usage: Vbesm6_native_soc_top [options]\n"
                "  --dd-hex PATH --ms21-hex PATH --ms22-hex PATH\n"
                "  --drum1-bin PATH --drum2-bin PATH\n"
                "  --max-cycles N (default 150000000)\n"
                "  --clear-max N --pult-max N --dd-max N\n"
                "  --timer-period N (cycle model, default 0 = off)\n"
                "  --timer-instr-period N (instruction model, default 4000;\n"
                "                          used when --timer-period=0, 0 = off)\n"
                "  --timer-instr-phase N (extra retired-instruction offset on the\n"
                "                          first tick; default 0)\n"
                "  --progress-every N\n"
                "  --irq-trace (log IRQ catch-point state and interrupt-entry\n"
                "               instructions 0o1414..0o1420; default off)\n"
                "  --dma-log-limit N --grp-log-limit N --quiet-dma --trace PATH\n"
                "  --tty-drain-cycles N (after the first decoded 0140 character;\n"
                "                        default 0 stops immediately)\n"
                "  --console-drain-cycles N (after the first Consul 0174/0175\n"
                "                        character; default 0 stops at !!! or EOL)\n"
                "  --console-in STR (scripted Consul-0 operator input; escapes\n"
                "                    \\r \\n \\t \\\\ \\xNN; delivered one char at a\n"
                "                    time once MPRP bit 11 is armed)\n"
                "  --console-in-start-cyc N (arm scripted input at cycle N;\n"
                "                    default 0 = arm on MPRP bit 11)\n");
            std::exit(0);
        } else {
            // Unknown option: leave it to Verilator's plusarg parser.
        }
    }
    if (o.dd_max == 0) o.dd_max = o.max_cycles;
    return o;
}

// ---------------------------------------------------------------------------
// C++ model of besm6_os_media (same 4-bank / 256-zone / 1032-word layout).
// ---------------------------------------------------------------------------
class Media {
public:
    std::vector<uint64_t> mem;
    uint64_t rdata = 0;
    bool ready = false;

    Media() : mem(static_cast<size_t>(TOTAL_WORDS), 0) {}

    int index(int ctrl, int zone, int word) const {
        if (ctrl < 0 || ctrl > 3 || zone < 0 || zone >= MEDIA_ZONES ||
            word < 0 || word >= ZONE_WORDS)
            return -1;
        return ctrl * BANK_WORDS + zone * ZONE_WORDS + word;
    }

    // Registered response, called on the posedge with the pre-edge request.
    void step(bool rst, bool req, bool we, int ctrl, int zone, int word,
              uint64_t wdata) {
        if (rst) {
            ready = false;
            return;
        }
        int idx = index(ctrl, zone, word);
        if (req && we && idx >= 0) {
            mem[static_cast<size_t>(idx)] = wdata & MASK48;
        } else if (req) {
            rdata = (idx >= 0) ? mem[static_cast<size_t>(idx)] : 0;
        }
        ready = req;
    }

    // Raw SIMH drum/disk image: little-endian 64-bit words, low 48 bits kept.
    bool load_bin(int device, const std::string& path, std::string& err) {
        if (device < 0 || device > 3) {
            err = "bad media device";
            return false;
        }
        if (path.empty()) {
            err = "empty bin path";
            return false;
        }
        std::ifstream in(path, std::ios::binary);
        if (!in) {
            err = "cannot open " + path;
            return false;
        }
        int base = device * BANK_WORDS;
        int idx = 0;
        unsigned char b[8];
        while (idx < BANK_WORDS) {
            in.read(reinterpret_cast<char*>(b), 8);
            if (in.gcount() != 8) break;
            uint64_t raw = 0;
            for (int k = 0; k < 8; ++k)
                raw |= static_cast<uint64_t>(b[k]) << (8 * k);
            mem[static_cast<size_t>(base + idx)] = raw & MASK48;
            ++idx;
        }
        std::printf("L1VL_MEDIA_LOAD bin device=%d words=%d path=%s\n",
                    device, idx, path.c_str());
        return idx > 0;
    }

    // Boot-extract HEX: `zones` consecutive 1024-word data blocks.  Service
    // words (offset 0..7) stay zero, matching besm6_os_media.load_hex().
    bool load_hex(int device, int zone, const std::string& path, int zones,
                  std::string& err) {
        if (device < 0 || device > 3 || zone < 0 ||
            zone + zones > MEDIA_ZONES || zones <= 0 || zones > 64) {
            err = "bad hex zone window";
            return false;
        }
        if (path.empty()) {
            err = "empty hex path";
            return false;
        }
        std::ifstream in(path);
        if (!in) {
            err = "cannot open " + path;
            return false;
        }
        std::vector<uint64_t> tmp(static_cast<size_t>(zones) * 1024, 0);
        size_t idx = 0;
        std::string tok;
        while (in >> tok) {
            if (!tok.empty() && tok[0] == '@') {
                idx = static_cast<size_t>(std::strtoull(tok.c_str() + 1, nullptr, 16));
                continue;
            }
            uint64_t v = std::strtoull(tok.c_str(), nullptr, 16);
            if (idx < tmp.size()) tmp[idx] = v & MASK48;
            ++idx;
        }
        int start = device * BANK_WORDS + zone * ZONE_WORDS;
        for (int z = 0; z < zones; ++z) {
            for (int i = 0; i < 1024; ++i) {
                mem[static_cast<size_t>(start + z * ZONE_WORDS + 8 + i)] =
                    tmp[static_cast<size_t>(z) * 1024 + static_cast<size_t>(i)];
            }
        }
        std::printf("L1VL_MEDIA_LOAD hex device=%d zone=0o%o zones=%d words=%d path=%s\n",
                    device, zone, zones, zones * 1024, path.c_str());
        return true;
    }
};

// ---------------------------------------------------------------------------
// Harness.
// ---------------------------------------------------------------------------
class Harness {
public:
    Vbesm6_native_soc_top* top;
    Media* media;
    Options opt;

    uint64_t cyc = 0;
    uint64_t commits = 0;
    uint64_t dma_total = 0, dma_read = 0, dma_write = 0;
    uint64_t dma_002 = 0;
    uint64_t last_dma_acc = 0;
    int last_cmd_op = 0;
    int last_cmd_ea = 0;
    uint64_t panel_data_hits = 0, panel_fetch_hits = 0;
    uint64_t watch2027 = 0;
    // 0o2027/0o2030..0o2032 and 0o700xx are the OS software-interrupt
    // (imitation) pending masks; 0o77537 is the 0140 phase index and
    // 0o77540..0o77633 the 60-cell line-state table.
    static const int WATCH_N = 80;
    const int watch_addr[WATCH_N] = {
        1047, 1048, 2052, 2336, 2338, 2132, 2141, 456, 450, 1045,
        1049, 1050, 070027, 070030, 070031, 0x1C0 /*=0o700*/, 0x1C1 /*=0o701*/,
        0x1C3 /*=0o703*/, 0x1EA /*=0o752*/,
        // OS Dubna channel table: 0o1527 gate + 5-word descriptors at 0o1530+.
        0x357 /*=0o1527*/, 0x358 /*=0o1530*/, 0x359 /*=0o1531*/,
        0x35A /*=0o1532*/, 0x35B /*=0o1533*/, 0x35C /*=0o1534*/,
        0x35D /*=0o1535*/, 0x35E /*=0o1536*/, 0x35F /*=0o1537*/,
        0x360 /*=0o1540*/, 0x361 /*=0o1541*/, 0x362 /*=0o1542*/,
        0x363 /*=0o1543*/, 0x364 /*=0o1544*/,
        // 0o5500 service-gate words.
        0753, 0757, 02510, 03524, 03525, 05533,
        // Task/page witnesses: the pult loads page 28 (0o70000) from drum
        // zone 0o274.  A later write of that page is the task-selection
        // divergence, so every change is traced with the DMA state.
        070000, 070200, 071000, 071073, 071074, 060000, 076000,
        // Job table tail / descriptor words SIMH initialises.
        01564, 01570, 01571, 01563,
        // Saved-context stack area seen by the 0o1463 STI 00033.
        01525, 01526, 01527, 01542,
        // Task-context block at 0o333 (saved PC) / 0o335 (saved PSW).
        0332, 0333, 0334, 0335,
        // Interrupt-cause work list and the 0o1363/0o73546 writers.
        02026, 0725, 04003, 01043, 073631, 073635,
        // User-task context block saved at 0o5142.. and the interrupt-save
        // scratch block at 0o360; 0o1516 is the PSW image written by 0o1420.
        05142, 05143, 05144, 05145, 05146, 05147, 05150, 05151, 05152, 05153,
        0360, 0361, 01516, 01041, 01061, 01062};
    uint64_t watch_val[WATCH_N] = {};
    // Supervisor register witnesses: M33 is the IRET target that decides the
    // resumed task, M11 is the legacy four-bit truncation witness, M32/M27
    // are the ERET/SPSW halves of the same context restore.
    uint16_t prev_m11 = 0, prev_m27 = 0, prev_m32 = 0, prev_m33 = 0;
    bool m_watch_init = false;
    uint64_t m33_changes = 0;
    // 60-word line-state table watch (one 48-bit word per bit cell).
    uint64_t phase_tab[64] = {0};
    bool phase_tab_init = false;
    uint64_t phase_changes = 0;
    bool phase_nonzero_seen = false;
    uint64_t phase_nonzero_cyc = 0;
    uint64_t phase_nonzero_idx = 0;
    uint64_t phase_nonzero_val = 0;
    uint64_t console_chars = 0;
    uint64_t first_console_cyc = 0;
    bool first_console_seen = false;
    // The OS Dubna operator console is driven through the 033 0140 bit-serial
    // channel (decoded by tty_sample), not through the parallel Consul 0174
    // path.  Treat the first decoded line-serial character as a console hit too.
    uint64_t first_tty_cyc = 0;
    bool first_tty_seen = false;
    uint64_t tty_drain_cycles = 0;   // 0: stop on the first decoded character
    uint64_t console_drain_cycles = 0;  // >0: keep running after first Consul char
    bool console_stop = false;
    bool cycle_limit = false;
    bool stopped = false;

    std::vector<uint64_t> pc_hist;
    std::vector<uint64_t> key_hits;
    static const int KEY_COUNT = 28;

    struct KeyPc {
        const char* name;
        int pc;  // octal value, stored as int
    };
    KeyPc keys[KEY_COUNT] = {
        {"DD_ENTRY",   01000},
        {"K_500",      00500},
        {"K_501",      00501},
        {"K_550",      00550},
        {"K_570",      00570},
        {"STOP_216",   00216},
        {"SENTINEL_175", 00175},
        {"VERIFY_275", 00275},
        {"VERIFY_276", 00276},
        {"VERIFY_300", 00300},
        {"DD_347",     00347},
        {"DDTRACE_25407", 025407},
        {"DDTRACE_25652", 025652},
        {"AAX_351",    00351},
        {"DISP_4074",  004074},   // GRP read / interrupt-cause dispatch
        {"DISP_4103",  004103},   // UJ base+M14: console vs diagnostic path
        {"CONS_4135",  004135},   // timer bit present: console path
        {"DIAG_4147",  004147},   // timer bit missing / imitation path
        {"PRODUCER_75055", 075055}, // 60-cell phase-table producer
        {"IMIT_5220",  075220},     // imitation dispatcher (clears 0o2031 bit)
        {"IMIT_5234",  075234},     // imitation request pump
        {"IMIT_SET_5241", 075241},  // raise GRP imitation (033 031)
        {"IRQ_IMIT_6425", 006425},  // interrupt entry: 2031 |= 70027|70030|70031
        {"CONSOLE_5710", 075710},   // Consul 0174/0175 console output routine
        {"GRPSET_4403", 004403},    // PSW/GRP setup used as a monitor helper
        {"GRPSET_RET_4407", 004407},// return uj 0(M13) -> disk3 command path
        {"DISKCMD_74605", 074605},  // 033 20(M16) disk3/4 command
        {"EXT_5446", 005446},       // OSHM/console status poll
    };

    struct RingEntry {
        uint64_t cyc;
        uint16_t k;
        uint8_t h;
        uint8_t op;
        uint64_t a;
        uint16_t ea;
        uint16_t psw;
        uint8_t key;
    };
    static const int RING_N = 4096;
    RingEntry ring[RING_N];
    int ring_wr = 0;
    int ring_cnt = 0;

    uint16_t last_k = 0;
    uint8_t last_h = 0;
    uint8_t last_op = 0;
    uint64_t last_a = 0;
    uint16_t last_ea = 0;
    uint16_t last_psw = 0;
    uint8_t last_key = 0;
    uint64_t last_grp = 0;
    bool last_grp_valid = false;
    bool last_irq = false;
    uint64_t irq_rises = 0;
    uint64_t irq_high_cycles = 0;
    uint64_t last_mgrp = 0;
    bool mgrp_valid = false;
    // Internal-fault observability: the OS decodes GRP bits 0..23 for the
    // control-interrupt cause.  Log every trap entry and every change of those
    // bits so a spurious protection/check fault is attributable.
    bool prev_mmu_trap = false;
    uint64_t trap_logs = 0;
    uint64_t last_grp_internal = 0;
    bool grp_internal_valid = false;
    uint64_t grp_internal_events = 0;
    uint64_t tap_total = 0;
    uint64_t grp_events = 0;
    bool snap_25646 = false;
    bool snap_25410 = false;
    bool snap_25411 = false;
    bool preloop_dumped = false;
    uint64_t hit_71264 = 0;
    bool dumped_71 = false;
    bool first_71073 = false;
    bool first_72613 = false;
    uint64_t sti33_hits = 0;
    bool early_chan_dump = false;
    // 0o5523 U1A(M15): taken -> return to the interrupted task (0o1223);
    // not taken -> run the disk/console service at 0o73540.  Log the A and
    // the memory words that form the condition, because this is the
    // RTL-vs-SIMH divergence at the console/disk path.
    struct BrEntry {
        uint64_t cyc;
        uint16_t k;
        uint8_t h;
        uint64_t a;
        uint64_t m753, m2510, m3524, m757, m3522;
        uint16_t m15;
        uint16_t psw;
    };
    static const int BR_N = 32;
    BrEntry br_ring[BR_N];
    int br_wr = 0, br_cnt = 0;
    uint64_t hit_5523 = 0, hit_73540 = 0;

    // Interrupt catch-point instrumentation (--irq-trace).  The task's "M15"
    // is BESM-6 octal register M15 = decimal register 13; in the Verilator
    // register file the SV index is 13, which is C++ m_q[014] (see the
    // [1:15] unpacked array offset).  A is the architectural A after the
    // interrupted instruction committed.
    uint64_t irq_accepts = 0;
    uint64_t irq_and_zero = 0;      // A & Mem[0o4036] == 0 -> UZA 1442 branches
    uint64_t irq_and_nonzero = 0;   // falls through to 0o1416..0o1420
    uint64_t intr_entry_logs = 0;
    uint64_t sup_ret_logs = 0;
    std::map<uint16_t, uint64_t> m15_at_irq;   // interrupted M15 value -> count
    std::map<uint16_t, uint64_t> k_at_irq;     // interrupted K -> count
    std::map<uint16_t, uint64_t> a_at_irq;     // interrupted A high word -> count
    struct IrqEntry {
        uint64_t cyc;
        uint16_t intr_k;
        uint8_t intr_h;
        uint8_t op;
        uint64_t a;
        uint16_t m15;
        uint16_t psw;
        uint64_t m4036;
        uint64_t andv;
        uint16_t iret_k;
        uint8_t iret_h;
    };
    static const int IRQ_RING_N = 64;
    IrqEntry irq_ring[IRQ_RING_N];
    int irq_ring_wr = 0, irq_ring_cnt = 0;
    // Pre-edge (low phase) sample of the IRQ-accept decision and the
    // interrupted instruction's address.  irq_take is a combinational wire in
    // the core; it reflects the posedge decision while clk is still low.
    bool     pre_irq_take = false;
    uint16_t pre_k = 0;
    uint8_t  pre_h = 0;
    uint8_t  pre_op = 0;

    struct LoopEntry {
        uint64_t cyc;
        uint16_t k;
        uint8_t h;
        uint8_t op;
        uint64_t a;
        uint16_t m1;
        uint16_t psw;
    };
    static const int LOOP_RING_N = 64;
    LoopEntry loop_ring[LOOP_RING_N];
    int loop_ring_wr = 0;
    int loop_ring_cnt = 0;
    uint64_t loop_commits = 0;
    uint64_t pctrace_n = 0;

    struct DmaEntry {
        uint64_t cyc;
        uint8_t op;
        uint16_t ea;
        uint64_t acc;
        uint8_t rd;
        uint16_t k;
        uint8_t h;
    };
    static const int DMA_RING_N = 32;
    DmaEntry dma_ring[DMA_RING_N];
    int dma_ring_wr = 0;
    int dma_ring_cnt = 0;

    struct OshEntry {
        uint64_t cyc;
        uint16_t k;
        uint8_t h;
        uint16_t ea;
        uint64_t a;
    };
    static const int OSH_RING_N = 24;
    OshEntry osh_ring[OSH_RING_N];
    int osh_ring_wr = 0;
    int osh_ring_cnt = 0;
    uint64_t osh_total = 0;

    // timer
    bool timer_tick_q = false;
    uint64_t timer_count = 0;
    uint64_t timer_instr_next = 0;
    uint64_t timer_ticks = 0;
    bool phase_dd = false;

    // Bit-serial tty model (SIMH tt_print).  Lines 1..24 use
    // mask = 1 << (24 - line) in the 033 0140 register.
    uint8_t  tty_active[25] = {0};
    uint8_t  tty_sym[25] = {0};
    uint8_t  tty_outreg[25] = {0};   // 0 RUS, 1 LAT, 2 DIG
    uint32_t tty_sending = 0;
    uint64_t tty_samples = 0;
    uint64_t tty_chars = 0;
    uint64_t tty_writes = 0;
    bool nonzero_tty_seen = false;
    std::string tty_text;
    std::vector<int> tty_codes;

    // Scripted Consul-0 operator input (SIMH `send` on tty25).
    std::vector<uint8_t> cons_in;
    size_t   cons_in_pos = 0;
    bool     cons_in_armed = false;
    bool     cons_in_inflight = false;  // a char is in cons_rx0_q, not yet read
    bool     cons_in_pulse = false;     // assert valid at the next posedge
    bool     cons_in_ready = false;     // OS reached the W23 device-list milestone
    uint64_t cons_in_sent = 0;
    uint64_t cons_in_taken = 0;
    // Printable console text seen so far, used to detect the W23 milestone
    // exactly like the SIMH script's `go until "W23"`.
    std::string console_all;

    // non-fatal image warnings
    bool images_ok = true;

    // Optional compact event trace (not ODT/1: no deep hierarchical probes).
    std::ofstream trace;

    Harness(Vbesm6_native_soc_top* t, Media* m, const Options& o)
        : top(t), media(m), opt(o),
          pc_hist(32768, 0), key_hits(KEY_COUNT, 0) {
        init_pins();
        tty_drain_cycles = opt.tty_drain_cycles;
        console_drain_cycles = opt.console_drain_cycles;
        cons_in = decode_escapes(opt.console_in);
        for (auto& b : cons_in) b = consul_encode(b);
        int64_t first_tick = static_cast<int64_t>(opt.timer_instr_period) +
                             opt.timer_instr_phase;
        if (opt.timer_instr_period == 0)
            timer_instr_next = 0;
        else
            timer_instr_next = static_cast<uint64_t>(first_tick < 1 ? 1 : first_tick);
    }

    void init_pins() {
        top->clk = 0;
        top->rst = 1;
        top->clear_i = 0;
        top->ext_boot_load_i = 0;
        top->ext_boot_k_i = 0;
        top->ext_boot_h_i = 0;
        top->host_mem_we_i = 0;
        top->host_mem_addr_i = 0;
        top->host_mem_wdata_i = 0;
        top->pult_sw_we_i = 0;
        top->pult_sw_sel_i = 0;
        top->pult_sw_data_i = 0;
        top->pult_program_i = 0;
        top->pult_boot_start_i = 0;
        top->pult_req_button_i = 0;
        top->pult_req_clear_i = 0;
        top->psw_load_we_i = 0;
        top->psw_load_i = 0;
        top->ruu_load_we_i = 0;
        top->ruu_load_i = 04;  // 9'o4
        top->console_rx_data_i = 0;
        top->console_rx_valid_i = 0;
        top->tty_in_i = 0;
        top->media_rdata_i = 0;
        top->media_ready_i = 0;
        top->media_present_i = 0xF;
        top->timer_tick_i = 0;
        top->eval();
    }

    static int key_index(int k) {
        switch (k) {
            case 01000: return 0;
            case 00500: return 1;
            case 00501: return 2;
            case 00550: return 3;
            case 00570: return 4;
            case 00216: return 5;
            case 00175: return 6;
            case 00275: return 7;
            case 00276: return 8;
            case 00300: return 9;
            case 00347: return 10;
            case 025407: return 11;
            case 025652: return 12;
            case 00351: return 13;
            case 004074: return 14;
            case 004103: return 15;
            case 004135: return 16;
            case 004147: return 17;
            case 075055: return 18;
            case 075220: return 19;
            case 075234: return 20;
            case 075241: return 21;
            case 006425: return 22;
            case 075710: return 23;
            case 004403: return 24;
            case 004407: return 25;
            case 074605: return 26;
            case 005446: return 27;
            default: return -1;
        }
    }

    // MTK-2 teletype registers (SIMH besm6_tty.c).  Output is bit-serial on
    // line N through 033 0140; the fast clock samples the TT lines every
    // CLK_TPS/50 = 5 ticks (50 baud).
    const char* tty_process(int line, uint8_t sym) {
        static const char* rus[32] = {
            nullptr, "Т", "\r", "О", " ", "Х", "Н", "М", "\n", "Л", "Р", "Г",
            "И", "П", "Ц", "Ж", "Е", "З", "Д", "Б", "С", "Ы", "Ф", "Ь",
            "А", "В", "Й", nullptr, "У", "Я", "К", nullptr};
        static const char* lat[32] = {
            nullptr, "T", "\r", "O", " ", "H", "N", "M", "\n", "L", "R", "G",
            "I", "P", "C", "V", "E", "Z", "D", "B", "S", "Y", "F", "X",
            "A", "W", "J", nullptr, "U", "Q", "K", nullptr};
        static const char* dig[32] = {
            nullptr, "5", "\r", "9", " ", "Щ", ",", ".", "\n", ")", "4", "Ш",
            "8", "0", ":", "=", "3", "+", "$", "?", "'", "6", "Э", "/",
            "-", "2", "Ю", nullptr, "7", "1", "(", nullptr};
        sym ^= 31;   // Baudot TTYs are inverted
        if (sym == 0)  { tty_outreg[line] = 0; return ""; }
        if (sym == 033){ tty_outreg[line] = 2; return ""; }
        if (sym == 037){ tty_outreg[line] = 1; return ""; }
        const char* s = nullptr;
        switch (tty_outreg[line]) {
            case 0: s = rus[sym]; break;
            case 1: s = lat[sym]; break;
            default: s = dig[sym]; break;
        }
        return s ? s : "";
    }

    void tty_emit(int line, uint8_t sym) {
        ++tty_chars;
        const char* s = tty_process(line, sym);
        tty_codes.push_back(sym);
        if (s) tty_text += s;
        if (!first_tty_seen) {
            first_tty_seen = true;
            first_tty_cyc = cyc;
            std::printf("L1VL_FIRST_TTYCHAR cyc=%llu retired=%llu line=%d "
                        "sym=0o%o \"%s\"\n",
                        static_cast<unsigned long long>(cyc),
                        static_cast<unsigned long long>(top->retired_o),
                        line, static_cast<unsigned>(sym), s ? s : "");
            if (tty_drain_cycles == 0)
                console_stop = true;
        }
        if (tty_chars <= 256) {
            std::printf("L1VL_TTYCHAR cyc=%llu line=%d sym=0o%o \"%s\"\n",
                        static_cast<unsigned long long>(cyc), line,
                        static_cast<unsigned>(sym), s ? s : "");
        }
        if ((s && (std::strchr(s, '\n') || std::strchr(s, '\r'))) ||
            tty_text.size() >= 200)
            console_stop = true;
    }

    void tty_sample(uint32_t out) {
        ++tty_samples;
        for (int num = 1; num <= 24; ++num) {
            int bit = 24 - num;
            uint32_t mask = 1u << bit;
            int c = (out & mask) != 0;
            int idx = tty_active[num] * 2 + c;
            if (idx == 0) continue;
            if (idx == 1) {
                tty_sending |= mask;
                tty_active[num] = 1;
            } else if (idx == 12) {
                tty_emit(num, tty_sym[num]);
                tty_active[num] = 0;
                tty_sym[num] = 0;
                tty_sending &= ~mask;
            } else if (idx == 13) {
                tty_emit(num, 0);
                tty_active[num] = 0;
                tty_sym[num] = 0;
                tty_sending &= ~mask;
            } else {
                if (c) tty_sym[num] |= static_cast<uint8_t>(1u << (5 - tty_active[num]));
                ++tty_active[num];
            }
        }
    }

    void update_timer() {
        bool tick = false;
        if (opt.timer_period != 0) {
            // Legacy cycle-based accelerator.  Only the DD phase is timed;
            // this model cannot match SIMH's guest-instruction phase because
            // the RTL CPI is not 1.
            if (!phase_dd) {
                timer_count = 0;
            } else if (timer_count >= (opt.timer_period - 1)) {
                tick = true;
                timer_count = 0;
            } else {
                ++timer_count;
            }
        } else if (opt.timer_instr_period != 0) {
            // SIMH fast_clk model: one timer tick per CLK_DELAY (4000)
            // retired guest instructions, independent of RTL cycles/CPI.
            uint64_t r = top->retired_o;
            if (r >= timer_instr_next) {
                tick = true;
                uint64_t steps =
                    (r - timer_instr_next) / opt.timer_instr_period + 1;
                timer_instr_next += steps * opt.timer_instr_period;
            }
        }
        if (tick) {
            ++timer_ticks;
            // SIMH fast_clk(): tt_print()/tt_receive() at 50 baud.
            if ((timer_ticks % 5) == 0)
                tty_sample(top->tty_out_o);
            if (timer_ticks <= 16) {
                std::printf("L1VL_TIMER tick=%llu cyc=%llu retired=%llu "
                            "next_retired=%llu\n",
                            static_cast<unsigned long long>(timer_ticks),
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned long long>(top->retired_o),
                            static_cast<unsigned long long>(timer_instr_next));
            }
        }
        timer_tick_q = tick;
        top->timer_tick_i = tick ? 1 : 0;
    }

    // Scripted Consul-0 input.  Called just before the posedge so that
    // console_rx_valid_i/data_i are stable when the SoC latches them.
    //
    // SIMH's `attach tty25 console` + `send "..."` puts characters in a host
    // queue; consul_receive() moves one character into the one-deep CONSUL_IN
    // register and sets PRP CONS1_INPUT (bit 11).  The OS arms its input
    // interrupt with MPRP bit 11 before reading `033 4155/4173`, so we key the
    // first character on that mask and then deliver the next character only
    // after the guest has consumed the previous one.
    void console_in_pre_edge() {
        top->console_rx_valid_i = 0;
        top->console_rx_data_i = 0;
        if (cons_in.empty() || cons_in_pulse) return;
        if (!cons_in_armed) {
            uint64_t mgrp = top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__mprp_q & 0xFFFFFFULL;
            if (opt.console_in_start_cyc != 0) {
                if (cyc >= opt.console_in_start_cyc) {
                    cons_in_armed = true;
                    std::printf("L1VL_CONSIN_ARM cyc=%llu why=start-cyc\n",
                                static_cast<unsigned long long>(cyc));
                }
            } else if (cons_in_ready) {
                // Mirror `go until "W23"` + `send`: only inject once the OS
                // has printed the full device list (last entry W23) and is
                // ready to accept operator input.
                cons_in_armed = true;
                std::printf("L1VL_CONSIN_ARM cyc=%llu why=W23 mprp=0x%06llX\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned long long>(mgrp));
            } else if (cyc >= 200000000ULL && (mgrp & (1ULL << 11))) {
                // Fallback: if the device-list text never matched (e.g. a
                // missing device changed the listing) but the OS has enabled
                // Consul-0 input interrupts, start anyway.
                cons_in_armed = true;
                std::printf("L1VL_CONSIN_ARM cyc=%llu why=fallback mprp=0x%06llX\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned long long>(mgrp));
            }
        }
        if (!cons_in_armed || cons_in_inflight) return;
        if (cons_in_pos >= cons_in.size()) return;
        top->console_rx_data_i = cons_in[cons_in_pos];
        top->console_rx_valid_i = 1;
        cons_in_pulse = true;
    }

    void console_in_post_edge() {
        if (!cons_in_pulse) return;
        cons_in_pulse = false;
        cons_in_inflight = true;
        ++cons_in_sent;
        unsigned ch = cons_in[cons_in_pos];
        std::printf("L1VL_CONSIN_SEND cyc=%llu idx=%llu data=0o%03o ch='%c'\n",
                    static_cast<unsigned long long>(cyc),
                    static_cast<unsigned long long>(cons_in_pos),
                    ch, (ch >= 0x20 && ch < 0x7F) ? static_cast<char>(ch) : '.');
        ++cons_in_pos;
        if (cons_in_pos >= cons_in.size())
            std::printf("L1VL_CONSIN_DONE cyc=%llu sent=%llu\n",
                        static_cast<unsigned long long>(cyc),
                        static_cast<unsigned long long>(cons_in_sent));
    }

    // One full clock: negedge -> posedge -> negedge.  The media model and the
    // interval timer are registered at the same posedge as the SoC.
    void tick() {
        if (stopped) return;

        // Sample the media request in the settled low phase (pre-edge).
        bool mreq = top->media_req_o != 0;
        bool mwe = top->media_we_o != 0;
        int mctrl = static_cast<int>(top->media_ctrl_o) & 3;
        int mzone = static_cast<int>(top->media_zone_o) & 0xFFF;
        int mword = static_cast<int>(top->media_word_o) & 0x7FF;
        uint64_t mwdata = top->media_wdata_o;

        // Sample the IRQ-accept decision and the interrupted instruction's
        // address while clk is still low (settled pre-edge state).  irq_take is
        // a combinational wire; the capture happens on the following posedge.
        if (opt.irq_trace) {
            pre_irq_take = top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__irq_take != 0;
            pre_k = static_cast<uint16_t>(top->k_o & 0x7FFF);
            pre_h = static_cast<uint8_t>(top->h_o & 1);
            pre_op = static_cast<uint8_t>(top->opcode_o);
        }

        console_in_pre_edge();
        top->clk = 1;
        top->eval();
        ++cyc;

        // Registered media response for the next cycle.
        media->step(top->rst != 0, mreq, mwe, mctrl, mzone, mword, mwdata);
        top->media_rdata_i = media->rdata;
        top->media_ready_i = media->ready ? 1 : 0;

        update_timer();
        top->eval();
        observe();
        console_in_post_edge();

        top->clk = 0;
        top->eval();

        if (cyc >= opt.max_cycles) {
            cycle_limit = true;
        }
        if (opt.progress_every && (cyc % opt.progress_every) == 0)
            progress();
    }

    void handle_console(uint8_t data) {
        ++console_chars;
        char ch = (data >= 0x20 && data < 0x7F) ? static_cast<char>(data) : '.';
        if (!first_console_seen) {
            first_console_seen = true;
            first_console_cyc = cyc;
            std::printf("L1VL_FIRST_CONSOLE cyc=%llu data=0o%03o ch='%c'\n",
                        static_cast<unsigned long long>(cyc),
                        static_cast<unsigned>(data), ch);
        }
        if (console_chars <= 512) {
            std::printf("L1VL_CONSOLE cyc=%llu data=0o%03o ch='%c'\n",
                        static_cast<unsigned long long>(cyc),
                        static_cast<unsigned>(data), ch);
        }
        if (trace.is_open()) {
            trace << "{\"kind\":\"con\",\"cyc\":" << cyc
                  << ",\"data\":" << static_cast<unsigned>(data) << "}\n";
        }
        if (data >= 0x20 && data < 0x7F) console_line.push_back(ch);
        if (data >= 0x20 && data < 0x7F) {
            if (console_all.size() < 4096) console_all.push_back(ch);
            if (!cons_in_ready && console_all.size() >= 3 &&
                console_all.find("W23") != std::string::npos) {
                cons_in_ready = true;
                std::printf("L1VL_CONSIN_READY cyc=%llu why=W23\n",
                            static_cast<unsigned long long>(cyc));
            }
        }
        if (data == 0x0D || data == 0x0A) {
            if (!console_line.empty() || first_console_seen)
                std::printf("L1VL_CONSOLE_LINE \"%s\"\n", console_line.c_str());
            console_line.clear();
            // With a scripted operator session, a newline is normal traffic
            // (the OS echoes the command); only the !!! milestone or the cycle
            // limit stops the run.  Without a script, keep the historical
            // first-line stop so banner captures stay short.
            if (first_console_seen && console_drain_cycles == 0 && cons_in.empty())
                console_stop = true;
        }
        if (console_drain_cycles != 0) {
            // Banner capture mode: keep running for a fixed window after the
            // first Consul character instead of stopping at the first line or
            // at the "!!!" milestone.  Only arm the window once a character
            // has actually arrived; otherwise it fires at cycle 0+window.
            if (first_console_seen &&
                cyc >= first_console_cyc + console_drain_cycles)
                console_stop = true;
        } else {
            if (cons_in.empty() && console_chars - console_chars_at_first >= 200)
                console_stop = true;
            // A single-Enter script is the M2 acceptance check: stop at !!!
            // Long scripts continue past !!! toward later milestones.
            if (cons_in.size() <= 1 && console_line.find("!!!") != std::string::npos)
                console_stop = true;
        }
    }

    uint64_t console_chars_at_first = 0;

    void observe() {
        // ---- Internal-fault (control interrupt) observability --------------
        // The OS Dubna dispatcher reads GRP (002 0237) and decodes bits 0..23:
        // GRP_CHECK (bit 20) with GRP_RAM_CHECK (bit 3) clear means a БРЗ
        // write-cache parity error; the block number is in bits 0..2.  Log
        // every precise MMU trap and every change of those low GRP bits so a
        // spurious operand-protection fault (and its GRP encoding) is visible.
        {
            bool trap = top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__mmu_trap_entry != 0;
            if (trap && !prev_mmu_trap) {
                ++trap_logs;
                if (trap_logs <= 512) {
                    std::printf(
                        "L1VL_TRAP cyc=%llu k=0o%o h=%d op=0o%o a=0x%012llX "
                        "ea=0o%o fetch=%d kind=%d page=o%o wbkind=%d wbpage=o%o "
                        "grp=0x%012llX mmugrp=0x%012llX psw=0o%o sup=%d rz=%08X\n",
                        static_cast<unsigned long long>(cyc),
                        static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_k_q & 0x7FFF),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_h_q),
                        static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_opcode_q),
                        static_cast<unsigned long long>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_a_q),
                        static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_ea_q),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__trap_is_fetch),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__trap_kind_sel),
                        static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__trap_page_sel),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_mmu_kind_q),
                        static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_mmu_page_q),
                        static_cast<unsigned long long>(top->native_grp_o),
                        static_cast<unsigned long long>(top->mmu_grp_o),
                        static_cast<unsigned>(top->mmu_psw_o & 0x7FFF),
                        static_cast<int>(top->mmu_supervisor_o),
                        static_cast<unsigned>(
                            top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__g_mmu_rp__DOT__u_mmu_data__DOT__rz_q));
                    if (trap_logs == 1) {
                        // One-shot fault-site / handler dump: the instruction
                        // word at the faulting PC, the internal-entry vector,
                        // and the saved context registers.
                        uint16_t fk = static_cast<uint16_t>(
                            top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_k_q & 0x7FFF);
                        std::printf("L1VL_TRAPWORD 0o%o=0x%012llX 0o%o=0x%012llX\n",
                            static_cast<unsigned>(fk),
                            static_cast<unsigned long long>(rtl_mem(fk)),
                            static_cast<unsigned>(fk + 1),
                            static_cast<unsigned long long>(rtl_mem(fk + 1)));
                        for (int a = 0; a < 020; ++a)
                            std::printf("L1VL_TRAPVEC 0o%o=0x%012llX\n", 0500 + a,
                                        static_cast<unsigned long long>(rtl_mem(0500 + a)));
                        for (int r = 1; r <= 15; ++r)
                            std::printf("L1VL_TRAPM M%d=0o%o\n", r,
                                static_cast<unsigned>(
                                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[r] & 0x7FFF));
                        std::printf("L1VL_TRAPSUP m16=0o%o m17=0o%o m26=0o%o m27=0o%o "
                                    "spsw=0o%o status=0o%o eret=0o%o iret=0o%o "
                                    "m2025=0x%012llX m2026=0x%012llX\n",
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_hi_q[0] & 0x7FFF),
                            static_cast<unsigned>(top->mmu_psw_o & 0x7FFF),
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_m26_q & 0x7FFF),
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_m27_q & 0x7FFF),
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_flags_q & 0x7FFF),
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_status_q & 0x7FFF),
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_m26_q & 0x7FFF),
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_m27_q & 0x7FFF),
                            static_cast<unsigned long long>(rtl_mem(02025)),
                            static_cast<unsigned long long>(rtl_mem(02026)));
                    }
                }
            }
            prev_mmu_trap = trap;

            uint64_t gi = top->native_grp_o & 0x0000000000FFFFFFULL;
            if (!grp_internal_valid) { last_grp_internal = gi; grp_internal_valid = true; }
            if (gi != last_grp_internal) {
                ++grp_internal_events;
                if (grp_internal_events <= 512) {
                    std::printf("L1VL_GRPINT cyc=%llu grp_low=0x%06llX k=0o%o h=%d "
                                "op=0o%o a=0x%012llX full=0x%012llX\n",
                                static_cast<unsigned long long>(cyc),
                                static_cast<unsigned long long>(gi),
                                static_cast<unsigned>(last_k),
                                static_cast<int>(last_h),
                                static_cast<unsigned>(last_op),
                                static_cast<unsigned long long>(last_a),
                                static_cast<unsigned long long>(top->native_grp_o));
                }
                last_grp_internal = gi;
            }
        }

        // 60-word 0140 line-state table (0o77540..0o77633).  Every entry is
        // one 48-bit word per bit cell; the OS produces it from the console
        // output queue.  Log every change (bounded) so the producer is
        // directly attributable to a committed PC.
        {
            if (cyc > 80000000ULL) {
            for (int i = 0; i < 60; ++i) {
                uint64_t v = rtl_mem(077540 + i);
                if (!phase_tab_init) { phase_tab[i] = v; continue; }
                if (v != phase_tab[i]) {
                    ++phase_changes;
                    if (phase_changes <= 128) {
                        std::printf("L1VL_PHASE_TAB cyc=%llu idx=0o%o "
                                    "data=0x%012llX k=0o%o h=%d\n",
                                    static_cast<unsigned long long>(cyc), i,
                                    static_cast<unsigned long long>(v),
                                    static_cast<unsigned>(last_k),
                                    static_cast<int>(last_h));
                    }
                    phase_tab[i] = v;
                    if (v && !phase_nonzero_seen) {
                        phase_nonzero_seen = true;
                        phase_nonzero_cyc = cyc;
                        phase_nonzero_idx = static_cast<uint64_t>(i);
                        phase_nonzero_val = v;
                        std::printf("L1VL_FIRST_PHASE cyc=%llu idx=0o%o "
                                    "data=0x%012llX k=0o%o h=%d\n",
                                    static_cast<unsigned long long>(cyc), i,
                                    static_cast<unsigned long long>(v),
                                    static_cast<unsigned>(last_k),
                                    static_cast<int>(last_h));
                    }
                }
            }
            phase_tab_init = true;
            }
        }

        // Trace changes to the monitor words used by the console/checksum
        // branch.  0o2027 is 0o90a0000000 in SIMH at the console path; a wrong
        // value here sends the boot down the diagnostic checksum/STOP path.
        {
            for (int wi = 0; wi < WATCH_N; ++wi) {
                const bool is_chan = (wi >= 19);
                if (!is_chan && cyc <= 82000000ULL) continue;
                uint64_t w = rtl_mem(watch_addr[wi]);
                if (w != watch_val[wi]) {
                    if (is_chan) {
                        std::printf("L1VL_WATCH cyc=%llu k=0o%o h=%d addr=0o%o "
                                    "data=0x%012llX op=0o%o ea=0o%o a=0x%012llX "
                                    "dstate=%d dphase=%d dbase=0o%o dzone=0o%o "
                                    "didx=%d dcount=%d src=%d mctrl=%d host=%d\n",
                                    static_cast<unsigned long long>(cyc),
                                    static_cast<unsigned>(last_k),
                                    static_cast<int>(last_h),
                                    static_cast<unsigned>(watch_addr[wi]),
                                    static_cast<unsigned long long>(w),
                                    static_cast<unsigned>(last_op),
                                    static_cast<unsigned>(last_ea),
                                    static_cast<unsigned long long>(last_a),
                                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__d_state),
                                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__d_phase),
                                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__d_data_base),
                                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__d_zone),
                                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__d_idx),
                                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__d_data_count),
                                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__d_src_media),
                                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__d_media_ctrl),
                                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__host_pending_q));
                    } else {
                        std::printf("L1VL_WATCH cyc=%llu k=0o%o h=%d addr=0o%o "
                                    "data=0x%012llX\n",
                                    static_cast<unsigned long long>(cyc),
                                    static_cast<unsigned>(last_k),
                                    static_cast<int>(last_h),
                                    static_cast<unsigned>(watch_addr[wi]),
                                    static_cast<unsigned long long>(w));
                    }
                    watch_val[wi] = w;
                    if (is_chan && cyc < 82000000ULL && !early_chan_dump) {
                        early_chan_dump = true;
                        std::printf("L1VL_EARLY_CHAN_RING %d\n", 80);
                        int start = (ring_cnt == RING_N) ? ring_wr : 0;
                        int first = (ring_cnt > 80) ? (ring_cnt - 80) : 0;
                        for (int i = first; i < ring_cnt; ++i) {
                            const RingEntry& e = ring[(start + i) % RING_N];
                            std::printf("L1VL_EARLY_CHAN_PC cyc=%llu k=0o%o h=%d "
                                        "op=0o%o a=0x%012llX ea=0o%o "
                                        "mem=0x%012llX psw=0o%o\n",
                                        static_cast<unsigned long long>(e.cyc),
                                        static_cast<unsigned>(e.k),
                                        static_cast<int>(e.h),
                                        static_cast<unsigned>(e.op),
                                        static_cast<unsigned long long>(e.a),
                                        static_cast<unsigned>(e.ea),
                                        static_cast<unsigned long long>(rtl_mem(e.ea)),
                                        static_cast<unsigned>(e.psw));
                        }
                    }
                }
            }
        }

        // Supervisor context registers: M11/M27/M32/M33.  M33 is the IRET
        // target (the resumed task); the OS writes it from the saved context
        // stack at 0o1463 STI 00033.  Trace every change so the task choice is
        // attributable to a committed instruction (last_k/last_h/last_a).
        {
            auto mreg = [&](int idx) -> uint16_t {
                return static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[idx] & 0x7FFF);
            };
            uint16_t m11 = mreg(011), m27 = mreg(027), m32 = mreg(032), m33 = mreg(033);
            uint16_t m17 = mreg(015);  // decimal index 15 == octal 017 (stack pointer)
            if (!m_watch_init) {
                prev_m11 = m11; prev_m27 = m27; prev_m32 = m32; prev_m33 = m33;
                m_watch_init = true;
            }
            // M11 alone is noise (loop counters); only the context registers
            // M27/M32/M33 decide the resumed task.
            if (m27 != prev_m27 || m32 != prev_m32 || m33 != prev_m33) {
                ++m33_changes;
                if (m33_changes <= 4096) {
                    std::printf("L1VL_MREG cyc=%llu k=0o%o h=%d op=0o%o "
                                "ea=0o%o a=0x%012llX m11=0o%o m17=0o%o "
                                "m27=0o%o m32=0o%o m33=0o%o psw=0o%o sup=%d "
                                "stack=0o%o\n",
                                static_cast<unsigned long long>(cyc),
                                static_cast<unsigned>(last_k),
                                static_cast<int>(last_h),
                                static_cast<unsigned>(last_op),
                                static_cast<unsigned>(last_ea),
                                static_cast<unsigned long long>(last_a),
                                static_cast<unsigned>(m11), static_cast<unsigned>(m17),
                                static_cast<unsigned>(m27),
                                static_cast<unsigned>(m32), static_cast<unsigned>(m33),
                                static_cast<unsigned>(last_psw),
                                static_cast<int>(top->mmu_supervisor_o),
                                static_cast<unsigned>(rtl_mem((m17 - 1) & 077777)));
                }
                prev_m11 = m11; prev_m27 = m27; prev_m32 = m32; prev_m33 = m33;
            }
        }

        if (top->rootp->besm6_native_soc_top__DOT__panel_data_hit) {
            ++panel_data_hits;
            if (panel_data_hits <= 8)
                std::printf("L1VL_PANELDATA cyc=%llu k=0o%o h=%d psw=0o%o\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned>(last_k),
                            static_cast<int>(last_h),
                            static_cast<unsigned>(top->mmu_psw_o));
        }
        if (top->rootp->besm6_native_soc_top__DOT__panel_fetch_hit)
            ++panel_fetch_hits;

        if (cyc >= 82685900ULL && cyc <= 82685960ULL) {
            std::printf("L1VL_CYC cyc=%llu commit=%d k=0o%o h=%d op=0o%o "
                        "a=0x%012llX cmdv=%d cmddone=%d xc_st=%d xc_we=%d "
                        "xc_res=0x%012llX exwb_ext_a=0x%012llX\n",
                        static_cast<unsigned long long>(cyc),
                        static_cast<int>(top->commit_o),
                        static_cast<unsigned>(top->k_o & 0x7FFF),
                        static_cast<int>(top->h_o),
                        static_cast<unsigned>(top->opcode_o),
                        static_cast<unsigned long long>(top->a_o),
                        static_cast<int>(top->native_cmd_valid_o),
                        static_cast<int>(top->native_done_o),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_extracode__DOT__state_q),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_extracode__DOT__a_we_q),
                        static_cast<unsigned long long>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_extracode__DOT__a_res_q),
                        static_cast<unsigned long long>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_ext_a_q));
            std::printf("L1VL_IDEX cyc=%llu k=0o%o h=%d op=0o%o a=0x%012llX "
                        "valid=%d sel_m=0o%o ea=0o%o\n",
                        static_cast<unsigned long long>(cyc),
                        static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_k_q),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_h_q),
                        static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_opcode_q),
                        static_cast<unsigned long long>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_a_q),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_valid_q),
                        static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_selected_m_q),
                        static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_ea_q));
            std::printf("L1VL_SKIP cyc=%llu e2ext=%d e2skip=%d ewbext=%d ewbskip=%d\n",
                        static_cast<unsigned long long>(cyc),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex2_extracode_q),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex2_ext_skip_q),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_extracode_q),
                        static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_ext_skip_q));
        }

        // Bit-serial tty register writes (033 0140).  Log the raw line mask;
        // the 50-baud decoder samples it every fifth timer tick.
        if (top->tty_out_we_o) {
            ++tty_writes;
            uint64_t tty_data = top->tty_out_o & 0xFFFFFF;
            if (tty_data != 0 && !nonzero_tty_seen) {
                nonzero_tty_seen = true;
                std::printf("L1VL_FIRST_NONZERO_0140 cyc=%llu k=0o%o h=%d "
                            "data=0x%06llX\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned>(last_k),
                            static_cast<int>(last_h),
                            static_cast<unsigned long long>(tty_data));
            }
            if (tty_writes <= 512) {
                std::printf("L1VL_TTYWR cyc=%llu k=0o%o h=%d data=0x%06llX\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned>(last_k),
                            static_cast<int>(last_h),
                            static_cast<unsigned long long>(tty_data));
            }
        }

        // Console 1/2 transmitter.
        if (top->console_tx_we_o) {
            if (!first_console_seen) {
                console_chars_at_first = console_chars;
            }
            handle_console(static_cast<uint8_t>(top->console_tx_data_o));
        }

        // Native 033/032 completion commands and legacy 002 tap.
        if (top->native_cmd_valid_o) {
            int op = static_cast<int>(top->native_cmd_opcode_o);
            int ea = static_cast<int>(top->native_cmd_ea_o);
            uint64_t acc = top->native_cmd_acc_o;
            int dir_read = (ea >> 11) & 1;
            if (op == 033 || op == 032) {
                ++dma_total;
                last_dma_acc = acc;
                last_cmd_op = op;
                last_cmd_ea = ea;
                if (dir_read) ++dma_read; else ++dma_write;
                dma_ring[dma_ring_wr] = {cyc, static_cast<uint8_t>(op),
                                         static_cast<uint16_t>(ea), acc,
                                         static_cast<uint8_t>(dir_read),
                                         last_k, last_h};
                dma_ring_wr = (dma_ring_wr + 1) % DMA_RING_N;
                if (dma_ring_cnt < DMA_RING_N) ++dma_ring_cnt;
                if (!opt.quiet_dma && dma_total <= opt.dma_log_limit) {
                    std::printf("L1VL_DMA cyc=%llu op=0o%o ea=0o%o dir=%s acc=0x%012llX "
                                "p31=0x%012llX p27=0x%012llX m010=0x%012llX m020=0x%012llX\n",
                                static_cast<unsigned long long>(cyc), op, ea,
                                dir_read ? "read" : "write",
                                static_cast<unsigned long long>(acc),
                                static_cast<unsigned long long>(rtl_mem(076000)),
                                static_cast<unsigned long long>(rtl_mem(066000)),
                                static_cast<unsigned long long>(rtl_mem(010)),
                                static_cast<unsigned long long>(rtl_mem(020)));
                }
                if (trace.is_open()) {
                    trace << "{\"kind\":\"dma\",\"cyc\":" << cyc
                          << ",\"op\":\"" << std::oct << op << std::dec
                          << "\",\"ea\":\"" << std::oct << ea << std::dec
                          << "\",\"dir\":\"" << (dir_read ? "read" : "write")
                          << "\",\"acc\":\"0x" << std::hex << acc << std::dec
                          << "\",\"target\":\"" << target_name(op, ea, dir_read)
                          << "\"}\n";
                }
                if (op == 033 && dir_read && !first_033_read_seen) {
                    first_033_read_seen = true;
                    std::printf("L1VL_FIRST_033_READ cyc=%llu ea=0o%o op=0o%o target=%s\n",
                                static_cast<unsigned long long>(cyc), ea, op,
                                target_name(op, ea, 1));
                }
                // Consul-0 input read: 033 4155/4173 (Videoton/Consul 1 path)
                // and 033 4174 (parallel Consul).  The guest has now consumed
                // the character we left in cons_rx0_q, so release the next.
                if (op == 033 && dir_read) {
                    unsigned a7 = static_cast<unsigned>(ea) & 0177u;
                    if (a7 == 0155u || a7 == 0173u || a7 == 0174u) {
                        if (cons_in_inflight) {
                            cons_in_inflight = false;
                            ++cons_in_taken;
                            std::printf("L1VL_CONSIN_TAKEN cyc=%llu n=%llu ea=0o%o acc=0x%012llX\n",
                                        static_cast<unsigned long long>(cyc),
                                        static_cast<unsigned long long>(cons_in_taken),
                                        ea,
                                        static_cast<unsigned long long>(acc));
                        }
                    }
                }
            } else if (op == 002) {
                ++dma_002;
                if (first_002_tap_cyc == 0) {
                    first_002_tap_cyc = cyc;
                    std::printf("L1VL_002_TAP cyc=%llu ea=0o%o acc=0x%012llX\n",
                                static_cast<unsigned long long>(cyc), ea,
                                static_cast<unsigned long long>(acc));
                }
            }
        }

        if (top->native_done_o) {
            std::printf("L1VL_DMADONE cyc=%llu op=0o%o ea=0o%o acc_in=0x%012llX "
                        "acc_out=0x%012llX we=%d oshm=0o%o grp=0x%012llX "
                        "p31=0x%012llX p27=0x%012llX m010=0x%012llX m020=0x%012llX\n",
                        static_cast<unsigned long long>(cyc),
                        static_cast<unsigned>(last_cmd_op),
                        static_cast<unsigned>(last_cmd_ea),
                        static_cast<unsigned long long>(last_dma_acc),
                        static_cast<unsigned long long>(
                            top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__acc_out),
                        static_cast<int>(
                            top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__acc_we),
                        static_cast<unsigned>(
                            top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__oshm_q),
                        static_cast<unsigned long long>(
                            top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__grp_q),
                        static_cast<unsigned long long>(rtl_mem(076000)),
                        static_cast<unsigned long long>(rtl_mem(066000)),
                        static_cast<unsigned long long>(rtl_mem(010)),
                        static_cast<unsigned long long>(rtl_mem(020)));
        }

        // Core-owned 002 036/037 mirror.
        if (top->cpu_reg002_we_o) {
            unsigned ra = static_cast<unsigned>(top->cpu_reg002_addr_o);
            // Log every ПЗ (RZ) write: protection is what decides the OS Dubna
            // operand-protection self-test, and a stale/ignored RZ write keeps
            // the fault handler retrying the same instruction forever.
            if (ra >= 030 && ra <= 033) {
                std::printf("L1VL_RZWR cyc=%llu k=0o%o h=%d addr=0o%o "
                            "data=0x%012llX rz=0x%08X\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned>(last_k),
                            static_cast<int>(last_h),
                            ra,
                            static_cast<unsigned long long>(top->cpu_reg002_data_o),
                            static_cast<unsigned>(
                                top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__g_mmu_rp__DOT__u_mmu_data__DOT__rz_q));
            }
            if (reg002_count < 16) {
                std::printf("L1VL_REG002 cyc=%llu addr=0o%o data=0x%012llX\n",
                            static_cast<unsigned long long>(cyc),
                            ra,
                            static_cast<unsigned long long>(top->cpu_reg002_data_o));
            }
            ++reg002_count;
        }

        // Legacy guest-vector retire tap.
        if (top->tap_retire_o) {
            ++tap_total;
            if (tap_total <= 64) {
                std::printf("L1VL_TAP_RETIRE cyc=%llu k=0o%o h=%d op=0o%o ea=0o%o acc=0x%012llX\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned>(top->tap_retire_k_o),
                            static_cast<int>(top->tap_retire_h_o),
                            static_cast<unsigned>(top->tap_opcode_o),
                            static_cast<unsigned>(top->tap_ea_o),
                            static_cast<unsigned long long>(top->tap_acc_o));
            }
        }

        // Native external-interrupt level (|(GRP & MGRP)); count edges so the
        // 0501 delivery is observable even when the final level is low.
        {
            bool irq_now = top->native_irq_o != 0;
            if (irq_now && !last_irq) ++irq_rises;
            if (irq_now) ++irq_high_cycles;
            last_irq = irq_now;
        }
        {
            uint64_t mgrp = top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__mgrp_q;
            if (mgrp != last_mgrp || !mgrp_valid) {
                last_mgrp = mgrp;
                mgrp_valid = true;
                std::printf("L1VL_MGRP cyc=%llu mgrp=0x%012llX irq=%d\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned long long>(mgrp),
                            static_cast<int>(top->native_irq_o));
            }
        }

        if (top->native_grp_o != last_grp || !last_grp_valid) {
            last_grp = top->native_grp_o;
            last_grp_valid = true;
            ++grp_events;
            if (grp_events <= opt.grp_log_limit) {
                std::printf("L1VL_GRP cyc=%llu grp=0x%012llX irq=%d\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned long long>(last_grp),
                            static_cast<int>(top->native_irq_o));
            }
        }

        if (top->commit_o) {
            ++commits;
            int k = static_cast<int>(top->k_o);
            uint8_t h = static_cast<uint8_t>(top->h_o);
            uint8_t op = static_cast<uint8_t>(top->opcode_o);
            uint64_t a = top->a_o;
            int ea = static_cast<int>(top->ea_o);
            int psw = static_cast<int>(top->mmu_psw_o);
            int ki = key_index(k & 0x7FFF);
            ++pc_hist[static_cast<size_t>(k & 0x7FFF)];
            if (ki >= 0) ++key_hits[static_cast<size_t>(ki)];
            if (opt.chan3_trace) {
                int kk = k & 0x7FFF;
                bool want = (kk == 004074 || kk == 00501 || kk == 01000 ||
                             kk == 01223 || kk == 01224 || kk == 01257 ||
                             kk == 073540 || kk == 073541 || kk == 073547 ||
                             (kk >= 075234 && kk <= 075245) ||
                             kk == 074602 || kk == 074605);
                if (want && cyc >= 100000000ULL) {
                    uint64_t ipend = top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__irq_pending_q;
                    uint64_t ilvl = top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__irq_level_q;
                    uint64_t spsw = top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_flags_q;
                    std::printf("L1VL_CHAN3 cyc=%llu k=0o%o h=%d op=0o%o a=0x%012llX "
                                "psw=0o%o grp=0x%012llX mgrp=0x%012llX irq=%d "
                                "ipend=%d ilvl=%d sup=%d spsw=0o%o\n",
                                static_cast<unsigned long long>(cyc),
                                static_cast<unsigned>(kk), static_cast<int>(h),
                                static_cast<unsigned>(op),
                                static_cast<unsigned long long>(a),
                                static_cast<unsigned>(top->mmu_psw_o & 0x7FFF),
                                static_cast<unsigned long long>(top->native_grp_o),
                                static_cast<unsigned long long>(
                                    top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__mgrp_q),
                                static_cast<int>(top->native_irq_o),
                                static_cast<int>(ipend), static_cast<int>(ilvl),
                                static_cast<int>(top->mmu_supervisor_o),
                                static_cast<unsigned>(spsw));
                }
            }
            // Imitation / console-queue diagnostics: log the first commits of
            // the interesting routine entry points together with the pending
            // masks, so a self-re-arming interrupt loop is obvious.
            if (ki >= 18 && key_hits[static_cast<size_t>(ki)] <= 24) {
                std::printf("L1VL_QUEUE cyc=%llu pc=%s k=0o%o h=%d op=0o%o "
                            "a=0x%012llX grp=0x%012llX m2031=0x%012llX "
                            "m2032=0x%012llX m70027=0x%012llX "
                            "m70030=0x%012llX m70031=0x%012llX "
                            "m700=0x%012llX m701=0x%012llX m752=0x%012llX\n",
                            static_cast<unsigned long long>(cyc),
                            keys[ki].name,
                            static_cast<unsigned>(k & 0x7FFF),
                            static_cast<int>(h),
                            static_cast<unsigned>(op),
                            static_cast<unsigned long long>(a),
                            static_cast<unsigned long long>(top->native_grp_o),
                            static_cast<unsigned long long>(rtl_mem(02031)),
                            static_cast<unsigned long long>(rtl_mem(02032)),
                            static_cast<unsigned long long>(rtl_mem(070027)),
                            static_cast<unsigned long long>(rtl_mem(070030)),
                            static_cast<unsigned long long>(rtl_mem(070031)),
                            static_cast<unsigned long long>(rtl_mem(0700)),
                            static_cast<unsigned long long>(rtl_mem(0701)),
                            static_cast<unsigned long long>(rtl_mem(0752)));
                std::printf("L1VL_QUEUE_REG cyc=%llu pc=%s m13=0o%o m14=0o%o "
                            "m15=0o%o m16=0o%o m17=0o%o psw=0o%o\n",
                            static_cast<unsigned long long>(cyc),
                            keys[ki].name,
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[012] & 0x7FFF),
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[013] & 0x7FFF),
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[014] & 0x7FFF),
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[015] & 0x7FFF),
                            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[016] & 0x7FFF),
                            static_cast<unsigned>(top->mmu_psw_o & 0x7FFF));
            }
            last_k = static_cast<uint16_t>(k & 0x7FFF);
            last_h = h;
            last_op = op;
            last_a = a;
            last_ea = static_cast<uint16_t>(ea & 0x7FFF);
            last_psw = static_cast<uint16_t>(psw & 0x7FFF);
            last_key = static_cast<uint8_t>(ki);
            ring[ring_wr] = {cyc, last_k, last_h, last_op, last_a, last_ea,
                             last_psw, last_key};
            ring_wr = (ring_wr + 1) % RING_N;
            if (ring_cnt < RING_N) ++ring_cnt;

            // ---- Per-instruction context trace (diagnostic) --------------
            // Full architectural state for the OS-Dubna monitor/idle context
            // window, so the RTL can be diffed instruction-by-instruction
            // against the SIMH probe_boot.trace.  The stack-frame words
            // 0o333/0o335 and the idle-task constants are printed explicitly
            // because 0o1456..0o1463 restores M33/SPSW from them.
            if (opt.pctrace_cyc_hi != 0 &&
                cyc >= opt.pctrace_cyc_lo && cyc <= opt.pctrace_cyc_hi &&
                pctrace_n < opt.pctrace_limit) {
                ++pctrace_n;
                uint16_t m14 = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[013] & 0x7FFF);
                uint16_t m15 = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[014] & 0x7FFF);
                uint16_t m16 = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[015] & 0x7FFF);
                uint16_t m17 = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[016] & 0x7FFF);
                uint16_t m27 = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_flags_q & 0x7FFF);
                uint16_t m32 = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_m26_q & 0x7FFF);
                uint16_t m33 = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_m27_q & 0x7FFF);
                std::printf(
                    "L1VL_PCT cyc=%llu k=0o%o h=%d op=0o%o a=0x%012llX ea=0o%o "
                    "psw=0o%o m14=0o%o m15=0o%o m16=0o%o m17=0o%o "
                    "m27=0o%o m32=0o%o m33=0o%o irq=%d take=%d ret=%d "
                    "w333=0x%012llX w335=0x%012llX w72661=0x%012llX "
                    "w4022=0x%012llX m17mem=0x%012llX\n",
                    static_cast<unsigned long long>(cyc),
                    static_cast<unsigned>(last_k), static_cast<int>(last_h),
                    static_cast<unsigned>(last_op),
                    static_cast<unsigned long long>(last_a),
                    static_cast<unsigned>(last_ea),
                    static_cast<unsigned>(last_psw),
                    static_cast<unsigned>(m14), static_cast<unsigned>(m15),
                    static_cast<unsigned>(m16), static_cast<unsigned>(m17),
                    static_cast<unsigned>(m27), static_cast<unsigned>(m32),
                    static_cast<unsigned>(m33),
                    static_cast<int>(top->native_irq_o),
                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__irq_take),
                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__wb_sup_ret),
                    static_cast<unsigned long long>(rtl_mem(0333)),
                    static_cast<unsigned long long>(rtl_mem(0335)),
                    static_cast<unsigned long long>(rtl_mem(072661)),
                    static_cast<unsigned long long>(rtl_mem(04022)),
                    static_cast<unsigned long long>(rtl_mem(m17)));
            }

            // ---- Supervisor-return / IRQ PSW interaction probe ----------
            // The OS Dubna software IRET writes SPSW (octal 027 = decimal
            // index 23) with MTJ and then executes IJ reg=3.  Print the
            // SPSW mirrors and the IRQ sticky level at the return so an
            // IJ that fails to clear PSW bit 10 (0o2000) is visible.
            if (opt.irq_trace && sup_ret_logs < 400 &&
                (last_k == 01223 || last_k == 01224 ||
                 last_k == 01252 || last_k == 01253 ||
                 last_k == 01254 || last_k == 01255 ||
                 last_k == 01256 || last_k == 01257 ||
                 last_k == 01272 || last_k == 01273 ||
                 last_k == 01274 || last_k == 01000 ||
                 last_k == 00501 || last_k == 01300)) {
                ++sup_ret_logs;
                std::printf(
                    "L1VL_SUPRET cyc=%llu k=0o%o h=%d op=0o%o a=0x%012llX "
                    "psw=0o%o spsw=0o%o sflags=0o%o irq_pend=%d irq=0o%o "
                    "take=%d sup_ret=%d mwe=%d mwa=0o%o mnext=0o%o\n",
                    static_cast<unsigned long long>(cyc),
                    static_cast<unsigned>(last_k), static_cast<int>(last_h),
                    static_cast<unsigned>(last_op),
                    static_cast<unsigned long long>(last_a),
                    static_cast<unsigned>(top->mmu_psw_o & 0x7FFF),
                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_flags_q & 0x7FFF),
                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_flags_q & 0x7FFF),
                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__irq_pending_q),
                    static_cast<unsigned>(top->native_irq_o),
                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__irq_take),
                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__wb_sup_ret),
                    static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_m_write_en_q),
                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_m_write_addr_q),
                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_m_next_q & 0x7FFF));
            }

            // ---- Context save/restore window (--irq-trace) --------------
            // 0o1204..0o1212 saves the interrupted task's M27/M32/M33 via
            // ITS+store; 0o1456..0o1465 pops them back with STI.  Print every
            // commit so the SPSW value that IJ later restores is visible.
            if (opt.irq_trace &&
                ((last_k >= 01204 && last_k <= 01212) ||
                 (last_k >= 01456 && last_k <= 01465))) {
                std::printf(
                    "L1VL_CTX cyc=%llu k=0o%o h=%d op=0o%o a=0x%012llX "
                    "ea=0o%o m15=0o%o supsw=0o%o m27=0o%o m26=0o%o "
                    "psw=0o%o stkop=0x%012llX stkrg=0o%o\n",
                    static_cast<unsigned long long>(cyc),
                    static_cast<unsigned>(last_k), static_cast<int>(last_h),
                    static_cast<unsigned>(last_op),
                    static_cast<unsigned long long>(last_a),
                    static_cast<unsigned>(last_ea),
                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[014] & 0x7FFF),
                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_flags_q & 0x7FFF),
                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_m27_q & 0x7FFF),
                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_m26_q & 0x7FFF),
                    static_cast<unsigned>(top->mmu_psw_o & 0x7FFF),
                    static_cast<unsigned long long>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__stk_operand_q & 0xFFFFFFFFFFFFULL),
                    static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__wb_stack_rg));
            }

            // ---- Interrupt catch-point instrumentation (--irq-trace) ----
            // M15 (octal) is SV register field 13, i.e. C++ m_q[12] = m_q[014];
            // M16 (octal) is field 14 = m_q[015].  Verilator stores the SV
            // range [1:15] at C++ m_q[0..14], and its dynamic index is
            // (SV_index - 1), so the C++ literal is one less than the field.
            if (opt.irq_trace) {
                uint16_t m15v = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[014] & 0x7FFF);
                uint16_t m16v = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[015] & 0x7FFF);
                bool bt = top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__commit_branch_take != 0;
                // Channel-completion / interrupt dispatch: 0o1301..0o1320 is
                // the ANX cause select, 0o1361..0o1376 the save-context path.
                bool disp = (last_k >= 01301 && last_k <= 01320) ||
                            (last_k >= 01361 && last_k <= 01376) ||
                            (last_k >= 01413 && last_k <= 01421);
                if (disp && intr_entry_logs < 1200) {
                    ++intr_entry_logs;
                    uint64_t m67x = rtl_mem((0677 + m15v) & 077777);
                    std::printf(
                        "L1VL_IRQDISP cyc=%llu k=0o%o h=%d op=0o%o "
                        "a=0x%012llX m15=0o%o m16=0o%o psw=0o%o "
                        "grp=0x%012llX mgrp=0x%012llX m1043=0x%012llX "
                        "m67x=0x%012llX m1516=0x%012llX branch=%d\n",
                        static_cast<unsigned long long>(cyc),
                        static_cast<unsigned>(last_k), static_cast<int>(last_h),
                        static_cast<unsigned>(last_op),
                        static_cast<unsigned long long>(last_a),
                        static_cast<unsigned>(m15v),
                        static_cast<unsigned>(m16v),
                        static_cast<unsigned>(last_psw),
                        static_cast<unsigned long long>(top->native_grp_o),
                        static_cast<unsigned long long>(
                            top->rootp->besm6_native_soc_top__DOT__u_native_io__DOT__mgrp_q),
                        static_cast<unsigned long long>(rtl_mem(01043)),
                        static_cast<unsigned long long>(m67x),
                        static_cast<unsigned long long>(rtl_mem(01516)),
                        static_cast<int>(bt));
                }
            }

            auto dump_ring = [&](const char* tag, int n) {
                std::printf("L1VL_%s_RING %d\n", tag, n);
                int start = (ring_cnt == RING_N) ? ring_wr : 0;
                int first = (ring_cnt > n) ? (ring_cnt - n) : 0;
                for (int i = first; i < ring_cnt; ++i) {
                    const RingEntry& e = ring[(start + i) % RING_N];
                    std::printf("L1VL_%s_PC cyc=%llu k=0o%o h=%d op=0o%o "
                                "a=0x%012llX ea=0o%o mem=0x%012llX psw=0o%o\n",
                                tag,
                                static_cast<unsigned long long>(e.cyc),
                                static_cast<unsigned>(e.k),
                                static_cast<int>(e.h),
                                static_cast<unsigned>(e.op),
                                static_cast<unsigned long long>(e.a),
                                static_cast<unsigned>(e.ea),
                                static_cast<unsigned long long>(rtl_mem(e.ea)),
                                static_cast<unsigned>(e.psw));
                }
            };

            // Console-return dispatcher: 0o6422 A = Mem[70027]|Mem[70030]|
            // Mem[70031].  SIMH returns A=0 and continues the console path;
            // the RTL returns A=1 and falls into 0o6425.  Log C/ApplyC and the
            // effective words so the source of that bit is explicit.
            if ((last_k == 06422 || last_k == 06423) && last_h == 0) {
                uint16_t cc = static_cast<uint16_t>(top->c_o & 0x7FFF);
                int cact = static_cast<int>(top->c_active_o);
                uint16_t m16v = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[015] & 0x7FFF);
                std::printf("L1VL_C6422 cyc=%llu k=0o%o a=0x%012llX c=0o%o ca=%d "
                            "m16=0o%o paddr=0o%o psw=0o%o "
                            "m70027=0x%012llX m70030=0x%012llX "
                            "m70031=0x%012llX m2026=0x%012llX\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned>(last_k),
                            static_cast<unsigned long long>(last_a),
                            static_cast<unsigned>(cc), cact,
                            static_cast<unsigned>(m16v),
                            static_cast<unsigned>(
                                top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__g_mmu_rp__DOT__u_mmu_data__DOT__paddr),
                            static_cast<unsigned>(last_psw),
                            static_cast<unsigned long long>(rtl_mem(070027)),
                            static_cast<unsigned long long>(rtl_mem(070030)),
                            static_cast<unsigned long long>(rtl_mem(070031)),
                            static_cast<unsigned long long>(rtl_mem(02026)));
            }

            // The first user-area task dispatch: whoever enters 0o71073 first
            // decides whether the RTL resumes the user job instead of the
            // monitor/idle task.  Dump the preceding commits.
            if (!first_71073 && last_k == 071073 && last_h == 0) {
                first_71073 = true;
                std::printf("L1VL_FIRST_71073 cyc=%llu retired=%llu\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned long long>(top->retired_o));
                dump_ring("FIRST71073", 120);
            }
            if (!first_72613 && last_k == 072613 && last_h == 0) {
                first_72613 = true;
                std::printf("L1VL_FIRST_72613 cyc=%llu retired=%llu\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned long long>(top->retired_o));
            }

            // 0o1463 STI 00033: the context restore pops the next M33 (IRET
            // target) from the task stack at M17-1.  M17 is SV register field
            // 15 = C++ m_q[14] = m_q[016]; M33/M32/M27 are the supervisor
            // storage sup_m27_q/sup_m26_q/sup_flags_q (fields 27/26/23).
            if (last_k == 01463 && last_h == 0) {                ++sti33_hits;
                if (sti33_hits <= 4096) {
                    uint16_t m17 = static_cast<uint16_t>(
                        top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[016] & 0x7FFF);
                    std::printf("L1VL_STI33 cyc=%llu m17=0o%o stack=0o%o "
                                "m33=0o%o m32=0o%o m27=0o%o a=0x%012llX\n",
                                static_cast<unsigned long long>(cyc),
                                static_cast<unsigned>(m17),
                                static_cast<unsigned>(rtl_mem(m17 & 077777)),
                                static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_m27_q & 0x7FFF),
                                static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_m26_q & 0x7FFF),
                                static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_flags_q & 0x7FFF),
                                static_cast<unsigned long long>(last_a));
                }
            }

            if ((last_k == 05523 && last_h == 0) || (last_k == 073540 && last_h == 0)) {
                const bool at5523 = (last_k == 05523);
                if (at5523) ++hit_5523; else ++hit_73540;
                uint16_t m16 = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[015] & 0x7FFF);
                BrEntry e = {cyc, last_k, last_h, last_a,
                             rtl_mem(0753), rtl_mem(02510), rtl_mem(03524),
                             rtl_mem(0757), rtl_mem((03522 + m16) & 077777),
                             static_cast<uint16_t>(
                                 top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[014] & 0x7FFF),
                             static_cast<uint16_t>(last_psw)};
                br_ring[br_wr] = e;
                br_wr = (br_wr + 1) % BR_N;
                if (br_cnt < BR_N) ++br_cnt;
                if (hit_5523 + hit_73540 <= 32) {
                    std::printf("L1VL_BR cyc=%llu k=0o%o h=%d a=0x%012llX "
                                "m753=0x%012llX m2510=0x%012llX m3524=0x%012llX "
                                "m757=0x%012llX m3522=0x%012llX m15=0o%o psw=0o%o "
                                "rmr=0o%o\n",
                                static_cast<unsigned long long>(cyc),
                                static_cast<unsigned>(last_k),
                                static_cast<int>(last_h),
                                static_cast<unsigned long long>(last_a),
                                static_cast<unsigned long long>(e.m753),
                                static_cast<unsigned long long>(e.m2510),
                                static_cast<unsigned long long>(e.m3524),
                                static_cast<unsigned long long>(e.m757),
                                static_cast<unsigned long long>(e.m3522),
                                static_cast<unsigned>(e.m15),
                                static_cast<unsigned>(e.psw),
                                static_cast<unsigned>(
                                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__r_o));
                }
            }

            if (last_k == 071264 && last_h == 0) {                ++hit_71264;
                if (!dumped_71) {
                    dumped_71 = true;
                    uint32_t m1 = static_cast<uint32_t>(
                        top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[0] & 0x7FFF);
                    std::printf("L1VL_CHAN cyc=%llu m1=0o%o m1530=0x%012llX\n",
                                static_cast<unsigned long long>(cyc),
                                static_cast<unsigned>(m1),
                                static_cast<unsigned long long>(rtl_mem((01530 + m1) & 077777)));
                    // Show how the CPU got here: the last 200 retired
                    // half-instructions, including the interrupt/IRET path.
                    std::printf("L1VL_CHAN_RING %d\n", 200);
                    int start = (ring_cnt == RING_N) ? ring_wr : 0;
                    int first = (ring_cnt > 200) ? (ring_cnt - 200) : 0;
                    for (int i = first; i < ring_cnt; ++i) {
                        const RingEntry& e = ring[(start + i) % RING_N];
                        std::printf("L1VL_CHAN_PC cyc=%llu k=0o%o h=%d op=0o%o "
                                    "a=0x%012llX ea=0o%o mem=0x%012llX psw=0o%o\n",
                                    static_cast<unsigned long long>(e.cyc),
                                    static_cast<unsigned>(e.k),
                                    static_cast<int>(e.h),
                                    static_cast<unsigned>(e.op),
                                    static_cast<unsigned long long>(e.a),
                                    static_cast<unsigned>(e.ea),
                                    static_cast<unsigned long long>(rtl_mem(e.ea)),
                                    static_cast<unsigned>(e.psw));
                    }
                    std::printf("L1VL_CHAN_MEM 0o1520..0o1550\n");
                    for (int a = 01520; a <= 01550; ++a)
                        std::printf("L1VL_CHAN_MEM 0o%o=0x%012llX\n", a,
                                    static_cast<unsigned long long>(rtl_mem(a)));
                    std::printf("L1VL_CHAN_MEM 0o71256..0o71340\n");
                    for (int a = 071256; a <= 071340; ++a)
                        std::printf("L1VL_CHAN_MEM 0o%o=0x%012llX\n", a,
                                    static_cast<unsigned long long>(rtl_mem(a)));
                }
            }

            // Snapshot the checksum compare points once each.
            if (last_k == 11174 && !snap_25646) {
                snap_25646 = true;
                print_memory_snapshot("k25646");
                if (!opt.dump_mem.empty())
                    dump_memory_file(opt.dump_mem + ".k25646");
            }
            if (last_k == 11174 && cyc > 80000000ULL && !preloop_dumped) {
                preloop_dumped = true;
                std::printf("L1VL_PRELOOP_COMMITS %d\n", ring_cnt);
                int start = (ring_cnt == RING_N) ? ring_wr : 0;
                for (int i = 0; i < ring_cnt; ++i) {
                    const RingEntry& e = ring[(start + i) % RING_N];
                    std::printf("L1VL_PRELOOP cyc=%llu k=0o%o h=%d op=0o%o "
                                "a=0x%012llX ea=0o%o mem=0x%012llX psw=0o%o\n",
                                static_cast<unsigned long long>(e.cyc),
                                static_cast<unsigned>(e.k),
                                static_cast<int>(e.h),
                                static_cast<unsigned>(e.op),
                                static_cast<unsigned long long>(e.a),
                                static_cast<unsigned>(e.ea),
                                static_cast<unsigned long long>(rtl_mem(e.ea)),
                                static_cast<unsigned>(e.psw));
                }
            }
            if (last_k == 11016 && !snap_25410) {
                snap_25410 = true;
                print_memory_snapshot("k25410");
            }
            if (last_k == 11017 && !snap_25411) {
                snap_25411 = true;
                print_memory_snapshot("k25411");
            }

            if (last_k >= 2108 && last_k <= 2115) {
                std::printf("L1VL_CONSOLEPATH cyc=%llu k=0o%o h=%d op=0o%o "
                            "a=0x%012llX grp=0x%012llX m2027=0x%012llX "
                            "m4440=0x%012llX m4442=0x%012llX m0702=0x%012llX "
                            "m0710=0x%012llX\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned>(last_k),
                            static_cast<int>(last_h),
                            static_cast<unsigned>(last_op),
                            static_cast<unsigned long long>(last_a),
                            static_cast<unsigned long long>(top->native_grp_o),
                            static_cast<unsigned long long>(rtl_mem(1047)),
                            static_cast<unsigned long long>(rtl_mem(2336)),
                            static_cast<unsigned long long>(rtl_mem(2338)),
                            static_cast<unsigned long long>(rtl_mem(450)),
                            static_cast<unsigned long long>(rtl_mem(456)));
            }

            // Checksum loop 0o25646..0o25652: record the architectural A and
            // the M1 index register at each half-instruction retire.
            if (last_k >= 11174 && last_k <= 11178) {
                uint16_t m1 = static_cast<uint16_t>(
                    top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[0]);
                LoopEntry e = {cyc, last_k, last_h, last_op, last_a, m1, last_psw};
                loop_ring[loop_ring_wr] = e;
                loop_ring_wr = (loop_ring_wr + 1) % LOOP_RING_N;
                if (loop_ring_cnt < LOOP_RING_N) ++loop_ring_cnt;
                ++loop_commits;
                if (loop_commits <= 100) {
                    std::printf("L1VL_LOOP cyc=%llu k=0o%o h=%d op=0o%o "
                                "a=0x%012llX m1=0o%o psw=0o%o\n",
                                static_cast<unsigned long long>(cyc),
                                static_cast<unsigned>(last_k),
                                static_cast<int>(last_h),
                                static_cast<unsigned>(last_op),
                                static_cast<unsigned long long>(last_a),
                                static_cast<unsigned>(m1),
                                static_cast<unsigned>(last_psw));
                }
            }

            // The 033 4035 OSHM status read is the first error-status
            // indicator after the DD drum test.  The commit's A is the
            // value the CPU actually received.
            if (last_op == 033 && ((last_ea & 0x7F) == 0x35)) {
                ++osh_total;
                osh_ring[osh_ring_wr] = {cyc, last_k, last_h, last_ea, last_a};
                osh_ring_wr = (osh_ring_wr + 1) % OSH_RING_N;
                if (osh_ring_cnt < OSH_RING_N) ++osh_ring_cnt;
            }

        }

        // Interrupt catch-point capture.  pre_* were sampled in the low phase
        // before this posedge; A/M15/PSW are read post-edge, i.e. after the
        // interrupted instruction committed.  The saved return word is the
        // next half-address (ex_wb_k_q + h_q, ~h_q), matching
        // besm6_core_pipe_irq.svh irq_next_k/irq_next_h.
        if (opt.irq_trace && pre_irq_take) {
            uint16_t m15v = static_cast<uint16_t>(
                top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__m_q[014] & 0x7FFF);
            uint64_t a_post = top->a_o;
            uint64_t m4036 = rtl_mem(04036);
            uint64_t andv = a_post & m4036;
            uint16_t iret_k = static_cast<uint16_t>((pre_k + pre_h) & 0x7FFF);
            uint8_t iret_h = static_cast<uint8_t>((~pre_h) & 1);
            ++irq_accepts;
            if (andv == 0) ++irq_and_zero; else ++irq_and_nonzero;
            ++m15_at_irq[m15v];
            ++k_at_irq[pre_k];
            ++a_at_irq[static_cast<uint16_t>((a_post >> 36) & 0xFFF)];
            IrqEntry e = {cyc, pre_k, pre_h, pre_op, a_post, m15v,
                          static_cast<uint16_t>(top->mmu_psw_o & 0x7FFF),
                          m4036, andv, iret_k, iret_h};
            irq_ring[irq_ring_wr] = e;
            irq_ring_wr = (irq_ring_wr + 1) % IRQ_RING_N;
            if (irq_ring_cnt < IRQ_RING_N) ++irq_ring_cnt;
            if (irq_accepts <= 48) {
                std::printf(
                    "L1VL_IRQACCEPT n=%llu cyc=%llu intr_k=0o%o h=%d "
                    "op=0o%o iret_k=0o%o h=%d a=0x%012llX m15=0o%o "
                    "psw=0o%o m4036=0x%012llX and=0x%012llX %s\n",
                    static_cast<unsigned long long>(irq_accepts),
                    static_cast<unsigned long long>(cyc),
                    static_cast<unsigned>(pre_k), static_cast<int>(pre_h),
                    static_cast<unsigned>(pre_op),
                    static_cast<unsigned>(iret_k), static_cast<int>(iret_h),
                    static_cast<unsigned long long>(a_post),
                    static_cast<unsigned>(m15v),
                    static_cast<unsigned>(e.psw),
                    static_cast<unsigned long long>(m4036),
                    static_cast<unsigned long long>(andv),
                    andv == 0 ? "UZA1442=BRANCH" : "UZA1442=FALLTHRU");
            }
        }
    }

    bool first_033_read_seen = false;
    uint64_t first_002_tap_cyc = 0;
    uint64_t reg002_count = 0;
    std::string console_line;

    static const char* target_name(int op, int ea, int rd) {
        if (op == 033 || op == 032) {
            int a = ea & 0x7F;
            if (rd) {
                switch (a) {
                    case 003: return "disk3_status";
                    case 004: return "disk4_status";
                    case 030: return "PRP_HI";
                    case 031: return "READY";
                    case 034: return "PRP_LO";
                    case 035: return "ERROR_OSHM";
                    case 0100: return "tty_in";
                    case 0102: return "READY2";
                    case 0143: return "mux";
                    case 0155: return "consul1";
                    case 0173: return "consul1";
                    case 0174: return "consul1";
                    case 0175: return "consul2";
                    case 0177: return "tableau";
                    default: return "unknown";
                }
            } else {
                switch (a) {
                    case 001: return "drum1";
                    case 002: return "drum2";
                    case 003: return "disk3";
                    case 004: return "disk4";
                    case 023: return "disk3_cmd";
                    case 024: return "disk4_cmd";
                    case 030: return "PRP_CLEAR";
                    case 031: return "GRP_SIM";
                    case 034: return "MPRP";
                    case 040: return "printer1_hammers";
                    case 050: return "printer2_hammers";
                    case 0140: return "tty_channel";
                    case 0143: return "mux";
                    case 0174: return "consul1";
                    case 0175: return "consul2";
                    default: return "unknown";
                }
            }
        }
        return "reg";
    }

    void progress() {
        std::printf(
            "L1VL_PROGRESS cyc=%llu retired=%llu k=0o%o h=%d op=0o%o "
            "dma=%llu(r=%llu,w=%llu) cons=%llu verify=%llu grp=0x%012llX\n",
            static_cast<unsigned long long>(cyc),
            static_cast<unsigned long long>(top->retired_o),
            static_cast<unsigned>(last_k), static_cast<int>(last_h),
            static_cast<unsigned>(last_op),
            static_cast<unsigned long long>(dma_total),
            static_cast<unsigned long long>(dma_read),
            static_cast<unsigned long long>(dma_write),
            static_cast<unsigned long long>(console_chars),
            static_cast<unsigned long long>(key_hits[8]),
            static_cast<unsigned long long>(top->native_grp_o));
        std::fflush(stdout);
    }

    void print_state(const char* tag) {
        std::printf(
            "L1VL_STATE %s cyc=%llu retired=%llu k=0o%o h=%d op=0o%o "
            "a=0x%012llX ea=0o%o psw=0o%o sup=%d grp=0x%012llX irq=%d "
            "dma=%llu(r=%llu,w=%llu) cons=%llu\n",
            tag,
            static_cast<unsigned long long>(cyc),
            static_cast<unsigned long long>(top->retired_o),
            static_cast<unsigned>(last_k), static_cast<int>(last_h),
            static_cast<unsigned>(last_op),
            static_cast<unsigned long long>(last_a),
            static_cast<unsigned>(last_ea),
            static_cast<unsigned>(last_psw),
            static_cast<int>(top->mmu_supervisor_o),
            static_cast<unsigned long long>(top->native_grp_o),
            static_cast<int>(top->native_irq_o),
            static_cast<unsigned long long>(dma_total),
            static_cast<unsigned long long>(dma_read),
            static_cast<unsigned long long>(dma_write),
            static_cast<unsigned long long>(console_chars));
    }

    // Detailed snapshot used when the DD phase stops without a console: shows
    // whether the pipeline is stalled (no commit) and which instruction owns
    // the freeze, together with the idle-loop code bytes.
    void print_stall_snapshot() {
        std::printf(
            "L1VL_STALL cyc=%llu retired=%llu k=0o%o h=%d psw=0o%o "
            "spsw=0o%o supsw=0o%o status=0o%o ruu=0o%o "
            "ifv=%d idv=%d ex2v=%d wbv=%d trap=%d fetchprot=%d "
            "iwants=%d ipre=%d ipend=%d irq=%d take=%d sup_ret=%d\n",
            static_cast<unsigned long long>(cyc),
            static_cast<unsigned long long>(top->retired_o),
            static_cast<unsigned>(last_k), static_cast<int>(last_h),
            static_cast<unsigned>(top->mmu_psw_o & 0x7FFF),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_flags_q & 0x7FFF),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_flags_q & 0x7FFF),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__u_regs__DOT__sup_status_q & 0x7FFF),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ruu_q & 0x1FF),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__if_id_valid_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_valid_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex2_valid_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_valid_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__mmu_trap_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__fetch_prot_pending_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__irq_wants),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__irq_pre_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__irq_pending_q),
            static_cast<int>(top->native_irq_o),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__irq_take),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__wb_sup_ret));
        std::printf(
            "L1VL_PIPE2 rreq=%d racc=%d rdone=%d e2sa=%d "
            "mrep=%d mwrp=%d "
            "wbhold=%d e2hold=%d "
            "chold=%d fault_i=%d stallif=%d\n",
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_read_req),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_read_accept),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_read_done_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex2_store_ahead),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__mem_req_pending),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__mem_write_pending),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__wb_hold),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex2_local_hold),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__completion_held_i),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__fault_i),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__stall_if_total));
        std::printf(
            "L1VL_BUS bus_state=%d sel_q=%d q_addr=0o%o fdone=%d ddone=%d "
            "mc_state=%d mc_count=%d mc_head=%d\n",
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_bus__DOT__state),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_bus__DOT__sel_q),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_bus__DOT__q_addr),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_bus__DOT__fetch_done_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_bus__DOT__data_done_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_mc__DOT__state),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_mc__DOT__count),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_mc__DOT__head));
        std::printf(
            "L1VL_PIPE id_ex(k=0o%o h=%d op=0o%o ea=0o%o reg=%o) "
            "ex2(k=0o%o h=%d op=0o%o) wb(k=0o%o h=%d op=0o%o ea=0o%o "
            "reg=%o sup=%d fault=%d store=%d stk=%d stkdone=%d)\n",
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_k_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_h_q),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_opcode_q),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_ea_q),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__id_ex_reg_q),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex2_k_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex2_h_q),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex2_opcode_q),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_k_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_h_q),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_opcode_q),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_ea_q),
            static_cast<unsigned>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_reg_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_supported_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_fault_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__ex_wb_store_q),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__wb_stack_live),
            static_cast<int>(top->rootp->besm6_native_soc_top__DOT__u_cpu__DOT__u_pipe__DOT__stk_done_q));
        for (int a = 072155; a <= 072177; ++a)
            std::printf("L1VL_IDLEMEM addr=0o%o data=0x%012llX\n", a,
                        static_cast<unsigned long long>(rtl_mem(a)));
    }

    void print_top_pcs() {
        std::printf("L1VL_TOP_PCS\n");
        std::vector<std::pair<uint64_t, int>> v;
        v.reserve(32768);
        for (int i = 0; i < 32768; ++i)
            if (pc_hist[static_cast<size_t>(i)]) v.push_back({pc_hist[static_cast<size_t>(i)], i});
        std::sort(v.begin(), v.end(), [](const auto& a, const auto& b) {
            if (a.first != b.first) return a.first > b.first;
            return a.second < b.second;
        });
        int n = std::min<int>(16, static_cast<int>(v.size()));
        for (int i = 0; i < n; ++i)
            std::printf("L1VL_TOP_PC n=%llu pc=0o%o\n",
                        static_cast<unsigned long long>(v[static_cast<size_t>(i)].first),
                        v[static_cast<size_t>(i)].second);
    }

    void print_last_dmas() {
        std::printf("L1VL_LAST_DMAS %d\n", dma_ring_cnt);
        int start = (dma_ring_cnt == DMA_RING_N) ? dma_ring_wr : 0;
        for (int i = 0; i < dma_ring_cnt; ++i) {
            const DmaEntry& e = dma_ring[(start + i) % DMA_RING_N];
            std::printf("L1VL_LAST_DMA cyc=%llu op=0o%o ea=0o%o dir=%s "
                        "acc=0x%012llX isp=0o%o h=%d target=%s\n",
                        static_cast<unsigned long long>(e.cyc),
                        static_cast<unsigned>(e.op),
                        static_cast<unsigned>(e.ea),
                        e.rd ? "read" : "write",
                        static_cast<unsigned long long>(e.acc),
                        static_cast<unsigned>(e.k), static_cast<int>(e.h),
                        target_name(e.op, e.ea, e.rd));
        }
    }

    void print_osh_results() {
        std::printf("L1VL_OSH_RESULTS total=%llu shown=%d\n",
                    static_cast<unsigned long long>(osh_total), osh_ring_cnt);
        int start = (osh_ring_cnt == OSH_RING_N) ? osh_ring_wr : 0;
        for (int i = 0; i < osh_ring_cnt; ++i) {
            const OshEntry& e = osh_ring[(start + i) % OSH_RING_N];
            std::printf("L1VL_OSH cyc=%llu k=0o%o h=%d ea=0o%o a=0x%012llX\n",
                        static_cast<unsigned long long>(e.cyc),
                        static_cast<unsigned>(e.k), static_cast<int>(e.h),
                        static_cast<unsigned>(e.ea),
                        static_cast<unsigned long long>(e.a));
        }
    }

    void print_ring() {
        std::printf("L1VL_LAST_COMMITS %d\n", ring_cnt);
        int start = (ring_cnt == RING_N) ? ring_wr : 0;
        for (int i = 0; i < ring_cnt; ++i) {
            int idx = (start + i) % RING_N;
            const RingEntry& e = ring[idx];
            std::printf(
                "L1VL_COMMIT cyc=%llu k=0o%o h=%d op=0o%o a=0x%012llX "
                "ea=0o%o psw=0o%o key=%s\n",
                static_cast<unsigned long long>(e.cyc),
                static_cast<unsigned>(e.k), static_cast<int>(e.h),
                static_cast<unsigned>(e.op),
                static_cast<unsigned long long>(e.a),
                static_cast<unsigned>(e.ea),
                static_cast<unsigned>(e.psw),
                e.key == 0xFF ? "-" : keys[static_cast<int>(e.key)].name);
        }
    }

    void print_irq_summary() {
        if (!opt.irq_trace) return;
        std::printf("L1VL_IRQ_TOTAL accepts=%llu and_zero=%llu and_nonzero=%llu "
                    "distinct_m15=%zu distinct_intr_k=%zu\n",
                    static_cast<unsigned long long>(irq_accepts),
                    static_cast<unsigned long long>(irq_and_zero),
                    static_cast<unsigned long long>(irq_and_nonzero),
                    m15_at_irq.size(), k_at_irq.size());
        for (const auto& kv : m15_at_irq)
            std::printf("L1VL_IRQ_M15 m15=0o%o count=%llu\n",
                        static_cast<unsigned>(kv.first),
                        static_cast<unsigned long long>(kv.second));
        for (const auto& kv : k_at_irq)
            std::printf("L1VL_IRQ_K k=0o%o count=%llu\n",
                        static_cast<unsigned>(kv.first),
                        static_cast<unsigned long long>(kv.second));
        for (const auto& kv : a_at_irq)
            std::printf("L1VL_IRQ_AHI ahi=0o%o count=%llu\n",
                        static_cast<unsigned>(kv.first),
                        static_cast<unsigned long long>(kv.second));
        int start = (irq_ring_cnt == IRQ_RING_N) ? irq_ring_wr : 0;
        for (int i = 0; i < irq_ring_cnt; ++i) {
            const IrqEntry& e = irq_ring[(start + i) % IRQ_RING_N];
            std::printf("L1VL_IRQ_LAST cyc=%llu intr_k=0o%o h=%d op=0o%o "
                        "iret_k=0o%o h=%d a=0x%012llX m15=0o%o psw=0o%o "
                        "and=0x%012llX %s\n",
                        static_cast<unsigned long long>(e.cyc),
                        static_cast<unsigned>(e.intr_k), static_cast<int>(e.intr_h),
                        static_cast<unsigned>(e.op),
                        static_cast<unsigned>(e.iret_k), static_cast<int>(e.iret_h),
                        static_cast<unsigned long long>(e.a),
                        static_cast<unsigned>(e.m15),
                        static_cast<unsigned>(e.psw),
                        static_cast<unsigned long long>(e.andv),
                        e.andv == 0 ? "BRANCH" : "FALLTHRU");
        }
    }

    void trace_open() {
        if (opt.trace_path.empty()) return;
        trace.open(opt.trace_path, std::ios::out | std::ios::trunc);
        if (!trace) {
            std::printf("L1VL_WARN cannot open trace: %s\n", opt.trace_path.c_str());
            return;
        }
        trace << "{\"kind\":\"meta\",\"schema\":\"l1vl/1\","
                 "\"source\":\"sim_l1vl_main\",\"v\":1}\n";
    }

    void trace_close() {
        if (trace.is_open()) trace.close();
    }

    void trace_phase(const char* name, int ok, const char* why, uint64_t cycles) {
        if (!trace.is_open()) return;
        trace << "{\"kind\":\"phase\",\"name\":\"" << name
              << "\",\"ok\":" << ok << ",\"why\":\"" << why
              << "\",\"cycles\":" << cycles << ",\"cyc\":" << cyc << "}\n";
    }

    void print_key_hits() {
        std::printf("L1VL_KEY_HITS\n");
        for (int i = 0; i < KEY_COUNT; ++i)
            std::printf("L1VL_KEY name=%s pc=0o%o hits=%llu\n",
                        keys[i].name, keys[i].pc,
                        static_cast<unsigned long long>(key_hits[static_cast<size_t>(i)]));
    }

    // ---- boot primitives (mirror the SV tasks) ---------------------------
    void host_write(int addr, uint64_t data) {
        top->host_mem_we_i = 1;
        top->host_mem_addr_i = static_cast<uint32_t>(addr) & 0x1FFFF;
        top->host_mem_wdata_i = data & MASK48;
        tick();
        top->host_mem_we_i = 0;
        int guard = 0;
        while (top->host_mem_busy_o && !cycle_limit && ++guard < 100000) tick();
        tick();
    }

    void pult_sw(int sel, uint64_t data) {
        top->pult_sw_we_i = 1;
        top->pult_sw_sel_i = static_cast<uint32_t>(sel) & 7;
        top->pult_sw_data_i = data & MASK48;
        tick();
        top->pult_sw_we_i = 0;
    }

    void start_at(int pc, int h) {
        top->ext_boot_load_i = 1;
        top->ext_boot_k_i = static_cast<uint32_t>(pc) & 0x7FFF;
        top->ext_boot_h_i = static_cast<uint32_t>(h) & 1;
        for (int i = 0; i < 4 && !cycle_limit; ++i) tick();
        top->ext_boot_load_i = 0;
    }

    void pult_start() {
        top->pult_boot_start_i = 1;
        tick();
        top->pult_boot_start_i = 0;
    }

    void pulse_clear() {
        top->clear_i = 1;
        tick();
        top->clear_i = 0;
        tick();
        tick();
    }

    enum StopReason { STOP_TIMEOUT, STOP_HALT, STOP_TRAP, STOP_UNSUPPORTED,
                      STOP_CONSOLE, STOP_CYCLELIMIT };

    static const char* stop_name(StopReason r) {
        switch (r) {
            case STOP_TIMEOUT: return "timeout";
            case STOP_HALT: return "halt";
            case STOP_TRAP: return "trap";
            case STOP_UNSUPPORTED: return "unsupported";
            case STOP_CONSOLE: return "console";
            case STOP_CYCLELIMIT: return "cyclelimit";
        }
        return "?";
    }

    StopReason wait_stop(uint64_t limit, uint64_t start_cyc, uint64_t& used) {
        uint64_t frozen_ret = top->retired_o;
        uint64_t frozen_cyc = 0;
        while ((cyc - start_cyc) < limit) {
            if (top->halt_o) { used = cyc - start_cyc; return STOP_HALT; }
            if (top->trap_o) { used = cyc - start_cyc; return STOP_TRAP; }
            if (top->unsupported_o) { used = cyc - start_cyc; return STOP_UNSUPPORTED; }
            if (cycle_limit) { used = cyc - start_cyc; return STOP_CYCLELIMIT; }
            // A permanently frozen retire counter is a pipeline/bus deadlock.
            // Stop early (after a generous settle window) so the stall snapshot
            // can be captured without burning the rest of the cycle budget.
            if (top->retired_o != frozen_ret) {
                frozen_ret = top->retired_o;
                frozen_cyc = cyc;
            } else if (cyc > 50000000ULL && (cyc - frozen_cyc) > 1000000ULL) {
                std::printf("L1VL_FROZEN cyc=%llu retired=%llu (no commit for 1M cycles)\n",
                            static_cast<unsigned long long>(cyc),
                            static_cast<unsigned long long>(top->retired_o));
                used = cyc - start_cyc;
                return STOP_CYCLELIMIT;
            }
            if ((first_console_seen || first_tty_seen) && console_stop) {
                used = cyc - start_cyc;
                return STOP_CONSOLE;
            }
            if (first_tty_seen && tty_drain_cycles != 0 &&
                cyc - first_tty_cyc >= tty_drain_cycles) {
                used = cyc - start_cyc;
                return STOP_CONSOLE;
            }
            tick();
        }
        used = cyc - start_cyc;
        if (cycle_limit) return STOP_CYCLELIMIT;
        if ((first_console_seen || first_tty_seen) && console_stop) return STOP_CONSOLE;
        return STOP_TIMEOUT;
    }

    uint64_t rtl_mem(int addr) const {
        return top->rootp->besm6_native_soc_top__DOT__g_mem128__DOT__u_mem__DOT__mem
                   [static_cast<size_t>(addr & 0x1FFFF)] & MASK48;
    }

    uint64_t media_mem(int bank, int zone, int word) const {
        int idx = media->index(bank, zone, word);
        return (idx >= 0) ? (media->mem[static_cast<size_t>(idx)] & MASK48) : 0;
    }

    // Memory/media snapshot for the checksum STOP.  Uses Verilator's public
    // root pointer (no RTL change, no --public-flat-rw needed).
    void print_memory_snapshot(const char* tag = "end") {
        std::printf("L1VL_MEMSNAP tag=%s\n", tag);
        for (int i = 0; i < 8; ++i)
            std::printf("L1VL_RTLMEM addr=0o%o data=0x%012llX\n",
                        076000 + i,
                        static_cast<unsigned long long>(rtl_mem(076000 + i)));
        std::printf("L1VL_RTLMEM addr=0o%o data=0x%012llX\n", 077777,
                    static_cast<unsigned long long>(rtl_mem(077777)));
        for (int a : {0100, 0101, 0102, 0103})
            std::printf("L1VL_RTLMEM addr=0o%o data=0x%012llX\n", a,
                        static_cast<unsigned long long>(rtl_mem(a)));
        for (int i = 0; i < 4; ++i)
            std::printf("L1VL_RTLMEM addr=0o%o data=0x%012llX\n", 066000 + i,
                        static_cast<unsigned long long>(rtl_mem(066000 + i)));
        for (int a : {0471, 0472, 04004})
            std::printf("L1VL_RTLMEM addr=0o%o data=0x%012llX\n", a,
                        static_cast<unsigned long long>(rtl_mem(a)));
        // DD image / pult source words: page 0 word 0101 is the expected
        // checksum; page 31 word 0 is the drum-1 read-back under test.
        std::printf("L1VL_MEDIAMEM bank=1 zone=0o%o word=0o%o data=0x%012llX\n",
                    0240, 8 + 0101,
                    static_cast<unsigned long long>(
                        media_mem(1, 0240, 8 + 0101)));
        std::printf("L1VL_MEDIAMEM bank=1 zone=0o%o word=0o%o data=0x%012llX\n",
                    0240, 8 + 0,
                    static_cast<unsigned long long>(
                        media_mem(1, 0240, 8 + 0)));
        // Pult source for memory page 31: drum 2 / DD zone 0o277 (191).
        std::printf("L1VL_MEDIAMEM bank=1 zone=0o%o word=0o%o data=0x%012llX\n",
                    0277, 8 + 0,
                    static_cast<unsigned long long>(
                        media_mem(1, 0277, 8 + 0)));
        std::printf("L1VL_MEDIAMEM bank=1 zone=0o%o word=0o%o data=0x%012llX\n",
                    0277, 8 + 1,
                    static_cast<unsigned long long>(
                        media_mem(1, 0277, 8 + 1)));
        for (int z : {0, 1, 2, 191}) {
            std::printf("L1VL_MEDIAMEM bank=0 zone=0o%o word=0o%o data=0x%012llX\n",
                        z, 8 + 0,
                        static_cast<unsigned long long>(
                            media_mem(0, z, 8 + 0)));
        }
        for (int z : {0, 1, 2, 191}) {
            std::printf("L1VL_MEDIAMEM bank=0 zone=0o%o word=0o%o data=0x%012llX\n",
                        z, 8 + 0101,
                        static_cast<unsigned long long>(
                            media_mem(0, z, 8 + 0101)));
        }
    }

    void dump_memory_file(const std::string& path) {
        if (path.empty()) return;
        std::FILE* f = std::fopen(path.c_str(), "w");
        if (f == nullptr) {
            std::printf("L1VL_WARN cannot write mem dump %s\n", path.c_str());
            return;
        }
        for (int a = 0; a <= 077777; ++a)
            std::fprintf(f, "%05o %012llX\n", a,
                         static_cast<unsigned long long>(rtl_mem(a)));
        std::fclose(f);
        std::printf("L1VL_MEMDUMP %s words=%d\n", path.c_str(), 077777 + 1);
    }

    int run() {
        std::printf("L1VL_START max_cycles=%llu timer_period=%llu "
                    "timer_instr_period=%llu\n",
                    static_cast<unsigned long long>(opt.max_cycles),
                    static_cast<unsigned long long>(opt.timer_period),
                    static_cast<unsigned long long>(opt.timer_instr_period));
        trace_open();

        // Reset (12 posedges high, 4 low), matching the SV TB.
        top->rst = 1;
        for (int i = 0; i < 12 && !cycle_limit; ++i) tick();
        top->rst = 0;
        for (int i = 0; i < 4 && !cycle_limit; ++i) tick();

        // --- Phase 0: clear physical page 0 (dubna.ini) -------------------
        top->pult_program_i = 0;
        pult_sw(1, CLEAR_W1);
        pult_sw(2, CLEAR_W2);
        pult_sw(3, CLEAR_W3);
        std::printf("L1VL_TR_DEBUG tr1=0x%012llX tr2=0x%012llX tr3=0x%012llX panel1=0x%012llX\n",
                    static_cast<unsigned long long>(top->panel1_o),
                    static_cast<unsigned long long>(top->panel2_o),
                    static_cast<unsigned long long>(top->panel3_o),
                    static_cast<unsigned long long>(top->panel1_o));
        start_at(1, 0);
        uint64_t used = 0;
        uint64_t cstart = cyc;
        StopReason why = wait_stop(opt.clear_max, cstart, used);
        std::printf("L1VL_PHASE clear ok=%d why=%s cycles=%llu pc=0o%o halt=%d trap=%d unsup=%d\n",
                    (why == STOP_HALT) ? 1 : 0, stop_name(why),
                    static_cast<unsigned long long>(used),
                    static_cast<unsigned>(last_k),
                    static_cast<int>(top->halt_o),
                    static_cast<int>(top->trap_o),
                    static_cast<int>(top->unsupported_o));
        trace_phase("clear", (why == STOP_HALT) ? 1 : 0, stop_name(why), used);

        // Restore the boot_dubna-25 switches.
        pult_sw(1, TR1_BOOT);
        pult_sw(2, TR2_BOOT);
        pult_sw(3, TR3_BOOT);
        pult_sw(4, TR4_BOOT);
        pult_sw(5, TR5_BOOT);
        pult_sw(6, TR6_BOOT);
        pult_sw(7, TR7_BOOT);

        // --- Phase 1: pult-9 sequencer reads 32 DD pages ------------------
        pulse_clear();
        top->pult_program_i = 9;
        top->ext_boot_load_i = 1;
        top->ext_boot_k_i = 0;
        top->ext_boot_h_i = 0;
        pult_start();
        cstart = cyc;
        bool pult_ok = false;
        while ((cyc - cstart) < opt.pult_max) {
            if (top->pult_seq_jump_o || top->pult_seq_done_o) {
                pult_ok = true;
                break;
            }
            if (cycle_limit) break;
            tick();
        }
        used = cyc - cstart;
        std::printf("L1VL_PHASE pult ok=%d why=%s cycles=%llu pc=0o%o halt=%d trap=%d unsup=%d busy=%d done=%d jump=%d\n",
                    pult_ok ? 1 : 0, pult_ok ? "sequencer" : "timeout",
                    static_cast<unsigned long long>(used),
                    static_cast<unsigned>(last_k),
                    static_cast<int>(top->halt_o),
                    static_cast<int>(top->trap_o),
                    static_cast<int>(top->unsupported_o),
                    static_cast<int>(top->pult_seq_busy_o),
                    static_cast<int>(top->pult_seq_done_o),
                    static_cast<int>(top->pult_seq_jump_o));
        trace_phase("pult", pult_ok ? 1 : 0,
                    pult_ok ? "sequencer" : "timeout", used);

        // Let the memory controller write queue drain before the DD phase.
        for (int i = 0; i < 256 && !cycle_limit; ++i) tick();

        // Compare the pult-loaded page 31 / page 0 with the media and the
        // expected DD image words.
        print_memory_snapshot("pult");
        std::printf("L1VL_PULT_DONE pages=32 media_words=%d\n", TOTAL_WORDS);

        // --- Phase 2: DD start at 1000 ------------------------------------
        host_write(02257, MASK48);  // checksum bypass
        for (int i = 0; i < 32 && !cycle_limit; ++i) tick();
        std::printf("L1VL_PATCH m2257=0x%012llX\n", static_cast<unsigned long long>(MASK48));

        pulse_clear();
        top->pult_program_i = 0;
        phase_dd = true;
        start_at(01000, 0);
        cstart = cyc;
        why = wait_stop(opt.dd_max, cstart, used);
        phase_dd = false;

        std::printf("L1VL_PHASE dd ok=%d why=%s cycles=%llu pc=0o%o h=%d halt=%d trap=%d unsup=%d retired=%llu\n",
                    (why == STOP_CONSOLE) ? 1 : 0, stop_name(why),
                    static_cast<unsigned long long>(used),
                    static_cast<unsigned>(last_k),
                    static_cast<int>(last_h),
                    static_cast<int>(top->halt_o),
                    static_cast<int>(top->trap_o),
                    static_cast<int>(top->unsupported_o),
                    static_cast<unsigned long long>(top->retired_o));
        trace_phase("dd", (why == STOP_CONSOLE) ? 1 : 0, stop_name(why), used);

        print_state("end");
        if (why != STOP_CONSOLE)
            print_stall_snapshot();
        if (!opt.dump_mem.empty())
            dump_memory_file(opt.dump_mem + ".end");
        std::printf("L1VL_TIMER_TOTAL ticks=%llu instr_period=%llu "
                    "cycle_period=%llu irq_rises=%llu irq_high_cycles=%llu "
                    "mgrp=0x%012llX\n",
                    static_cast<unsigned long long>(timer_ticks),
                    static_cast<unsigned long long>(opt.timer_instr_period),
                    static_cast<unsigned long long>(opt.timer_period),
                    static_cast<unsigned long long>(irq_rises),
                    static_cast<unsigned long long>(irq_high_cycles),
                    static_cast<unsigned long long>(last_mgrp));
        print_irq_summary();
        std::printf("L1VL_TTY_TOTAL writes=%llu samples=%llu chars=%llu\n",
                    static_cast<unsigned long long>(tty_writes),
                    static_cast<unsigned long long>(tty_samples),
                    static_cast<unsigned long long>(tty_chars));
        std::printf("L1VL_PHASE_TABLE changes=%llu nonzero=%d idx=0o%o "
                    "val=0x%012llX cyc=%llu phase_ctr=0o%o\n",
                    static_cast<unsigned long long>(phase_changes),
                    phase_nonzero_seen ? 1 : 0,
                    static_cast<unsigned>(phase_nonzero_idx),
                    static_cast<unsigned long long>(phase_nonzero_val),
                    static_cast<unsigned long long>(phase_nonzero_cyc),
                    static_cast<unsigned>(rtl_mem(077537) & 0x7F));
        std::printf("L1VL_PANEL_HITS data=%llu fetch=%llu\n",
                    static_cast<unsigned long long>(panel_data_hits),
                    static_cast<unsigned long long>(panel_fetch_hits));
        std::printf("L1VL_BR_TOTAL hit5523=%llu hit73540=%llu\n",
                    static_cast<unsigned long long>(hit_5523),
                    static_cast<unsigned long long>(hit_73540));
        for (int i = 0; i < br_cnt; ++i) {
            int idx = (br_wr - br_cnt + i + BR_N) % BR_N;
            const BrEntry& e = br_ring[idx];
            std::printf("L1VL_BR_LAST cyc=%llu k=0o%o h=%d a=0x%012llX "
                        "m753=0x%012llX m2510=0x%012llX m3524=0x%012llX "
                        "m757=0x%012llX m3522=0x%012llX m15=0o%o psw=0o%o\n",
                        static_cast<unsigned long long>(e.cyc),
                        static_cast<unsigned>(e.k),
                        static_cast<int>(e.h),
                        static_cast<unsigned long long>(e.a),
                        static_cast<unsigned long long>(e.m753),
                        static_cast<unsigned long long>(e.m2510),
                        static_cast<unsigned long long>(e.m3524),
                        static_cast<unsigned long long>(e.m757),
                        static_cast<unsigned long long>(e.m3522),
                        static_cast<unsigned>(e.m15),
                        static_cast<unsigned>(e.psw));
        }
        std::printf("L1VL_LOOP_TOTAL commits=%llu\n",
                    static_cast<unsigned long long>(loop_commits));
        for (int i = 0; i < loop_ring_cnt; ++i) {
            int idx = (loop_ring_wr - loop_ring_cnt + i + LOOP_RING_N) % LOOP_RING_N;
            const LoopEntry& e = loop_ring[idx];
            std::printf("L1VL_LOOP_LAST cyc=%llu k=0o%o h=%d op=0o%o "
                        "a=0x%012llX m1=0o%o psw=0o%o\n",
                        static_cast<unsigned long long>(e.cyc),
                        static_cast<unsigned>(e.k),
                        static_cast<int>(e.h),
                        static_cast<unsigned>(e.op),
                        static_cast<unsigned long long>(e.a),
                        static_cast<unsigned>(e.m1),
                        static_cast<unsigned>(e.psw));
        }
        print_memory_snapshot();
        dump_memory_file(opt.dump_mem);
        print_last_dmas();
        std::printf("L1VL_GRP_TOTAL events=%llu (logged=%llu)\n",
                    static_cast<unsigned long long>(grp_events),
                    static_cast<unsigned long long>(std::min<uint64_t>(grp_events, opt.grp_log_limit)));
        print_key_hits();
        print_top_pcs();
        print_ring();

        bool milestone = first_console_seen || first_tty_seen;
        std::printf("L1VL_RESULT status=%s first_console=%d first_console_cyc=%llu "
                    "console_chars=%llu first_tty=%d first_tty_cyc=%llu "
                    "tty_chars=%llu dmas=%llu dma_read=%llu dma_write=%llu "
                    "retired=%llu cycles=%llu\n",
                    milestone ? "console" : stop_name(why),
                    first_console_seen ? 1 : 0,
                    static_cast<unsigned long long>(first_console_cyc),
                    static_cast<unsigned long long>(console_chars),
                    first_tty_seen ? 1 : 0,
                    static_cast<unsigned long long>(first_tty_cyc),
                    static_cast<unsigned long long>(tty_chars),
                    static_cast<unsigned long long>(dma_total),
                    static_cast<unsigned long long>(dma_read),
                    static_cast<unsigned long long>(dma_write),
                    static_cast<unsigned long long>(top->retired_o),
                    static_cast<unsigned long long>(cyc));
        std::printf("L1VL_CONSOLE_TEXT \"%s\"\n", console_line.c_str());
        std::printf("L1VL_TTY_TEXT \"%s\"\n", tty_text.c_str());
        if (trace.is_open()) {
            trace << "{\"kind\":\"result\",\"status\":\""
                  << (milestone ? "console" : stop_name(why))
                  << "\",\"cycles\":" << cyc
                  << ",\"retired\":" << top->retired_o
                  << ",\"dmas\":" << dma_total
                  << ",\"dma_read\":" << dma_read
                  << ",\"dma_write\":" << dma_write
                  << ",\"console_chars\":" << console_chars
                  << ",\"first_console\":" << (first_console_seen ? 1 : 0)
                  << ",\"first_console_cyc\":" << first_console_cyc
                  << "}\n";
        }
        trace_close();
        std::printf("L1VL_DONE\n");
        return milestone ? 0 : (why == STOP_CYCLELIMIT ? 3 : 1);
    }
};

// MinGW needs this optional Verilator symbol at link time (see verilator/README.md).
double sc_time_stamp() { return 0.0; }

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    Options opt = parse_options(argc, argv);

    // Useful defaults for a quick manual run after boot-extract; the scripts
    // pass explicit paths.
    if (opt.dd_hex.empty())
        opt.dd_hex = "C:/Users/sysadm/AppData/Local/Temp/opencode/osdubna-l1/dd-drum25.hex";
    if (opt.ms21_hex.empty())
        opt.ms21_hex = "C:/Users/sysadm/AppData/Local/Temp/opencode/osdubna-l1/ms-drum21.hex";
    if (opt.ms22_hex.empty())
        opt.ms22_hex = "C:/Users/sysadm/AppData/Local/Temp/opencode/osdubna-l1/ms-drum22.hex";
    if (opt.drum1_bin.empty())
        opt.drum1_bin = "C:/projects/os-dubna/BUILD/data/base/dubdrum1.bin";
    if (opt.drum2_bin.empty())
        opt.drum2_bin = "C:/projects/os-dubna/BUILD/data/base/dubdrum2.bin";

    std::printf("L1VL_IMAGES dd=%s ms21=%s ms22=%s drum1=%s drum2=%s\n",
                opt.dd_hex.c_str(), opt.ms21_hex.c_str(), opt.ms22_hex.c_str(),
                opt.drum1_bin.c_str(), opt.drum2_bin.c_str());

    Media media;
    std::string err;
    bool ok = true;
    // Raw banks first, then the boot-extract overlays (same order as the SV TB).
    if (!opt.drum1_bin.empty() && file_exists(opt.drum1_bin))
        ok = media.load_bin(0, opt.drum1_bin, err) && ok;
    else
        std::printf("L1VL_WARN missing drum1 bin: %s\n", opt.drum1_bin.c_str());
    if (!opt.drum2_bin.empty() && file_exists(opt.drum2_bin))
        ok = media.load_bin(1, opt.drum2_bin, err) && ok;
    else
        std::printf("L1VL_WARN missing drum2 bin: %s\n", opt.drum2_bin.c_str());
    if (file_exists(opt.dd_hex))
        ok = media.load_hex(1, DD_ZONE, opt.dd_hex, 35, err) && ok;
    else { std::printf("L1VL_ERROR missing DD hex: %s\n", opt.dd_hex.c_str()); ok = false; }
    if (file_exists(opt.ms21_hex))
        ok = media.load_hex(2, MS21_ZONE, opt.ms21_hex, 32, err) && ok;
    else { std::printf("L1VL_ERROR missing MS21 hex: %s\n", opt.ms21_hex.c_str()); ok = false; }
    if (file_exists(opt.ms22_hex))
        ok = media.load_hex(2, MS22_ZONE, opt.ms22_hex, 32, err) && ok;
    else { std::printf("L1VL_ERROR missing MS22 hex: %s\n", opt.ms22_hex.c_str()); ok = false; }
    if (!ok) {
        std::printf("L1VL_ERROR images: %s\n", err.c_str());
        return 2;
    }

    Vbesm6_native_soc_top* top = new Vbesm6_native_soc_top;
    Harness h(top, &media, opt);
    int rc = h.run();
    top->final();
    delete top;
    return rc;
}
