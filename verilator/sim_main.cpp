// Verilator C++ harness for the four-stage pipeline core.
//
// This is a bounded functional harness, not a replacement for the full
// 13-example machine regression.  It drives `besm6_core_pipe` directly with a
// simple 32K x 48-bit word memory (combinational read, synchronous full-word
// write, ready always high), boots at K=0x20/H=0, and runs until the retire
// limit is reached or the core reports halt/trap/unsupported/fatal/fault.
//
// The program image and the Icarus reference testbench share one sparse
// $readmemh file (prog_alu.mem), so both simulators execute exactly the same
// words.  Output is a deterministic state/memory dump that `verify.ps1`
// compares byte-for-byte against ref_tb.sv.
//
// Build and run are documented in verilator/README.md.

#include <cerrno>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "verilated.h"
#include "Vbesm6_core_pipe.h"

// Verilator's runtime references this optional user hook; define it so the
// mingw link does not fail on an undefined weak symbol.  No wall-clock time is
// exposed to the RTL, so returning zero is correct for this harness.
double sc_time_stamp() { return 0.0; }

namespace {

constexpr int kMemWords = 32768;
constexpr uint64_t kMask48 = (1ULL << 48) - 1;

struct WriteRecord {
    uint64_t retired;
    uint32_t addr;
    uint64_t data;
};

struct Options {
    std::string mem = "prog_alu.mem";
    uint64_t retires = 48;
    uint64_t max_cycles = 100000;
};

bool load_mem(const std::string& path, std::vector<uint64_t>& mem) {
    FILE* f = std::fopen(path.c_str(), "r");
    if (f == nullptr) {
        std::fprintf(stderr, "cannot open %s\n", path.c_str());
        return false;
    }

    char line[512];
    int addr = -1;
    while (std::fgets(line, sizeof(line), f) != nullptr) {
        char* p = line;
        while (*p == ' ' || *p == '\t') ++p;
        if (*p == '\0' || *p == '\n' || *p == '\r' || *p == '/' || *p == '#')
            continue;
        if (*p == '@') {
            unsigned a = 0;
            if (std::sscanf(p + 1, "%x", &a) != 1) {
                std::fprintf(stderr, "bad address line: %s\n", line);
                std::fclose(f);
                return false;
            }
            addr = static_cast<int>(a);
            continue;
        }
        if (addr < 0) {
            std::fprintf(stderr, "word before @address: %s\n", line);
            std::fclose(f);
            return false;
        }
        unsigned long long raw = 0;
        if (std::sscanf(p, "%llx", &raw) != 1) {
            std::fprintf(stderr, "bad word line: %s\n", line);
            std::fclose(f);
            return false;
        }
        mem[static_cast<size_t>(addr) & (kMemWords - 1)] =
            static_cast<uint64_t>(raw) & kMask48;
        ++addr;
    }
    std::fclose(f);
    return true;
}

uint64_t m_flat_bits(const Vbesm6_core_pipe* top, int bit, int width) {
    const int word = bit / 32;
    const int off = bit % 32;
    uint64_t v = static_cast<uint64_t>(static_cast<uint32_t>(top->m_flat_o[word])) >> off;
    if (off + width > 32)
        v |= static_cast<uint64_t>(static_cast<uint32_t>(top->m_flat_o[word + 1]))
             << (32 - off);
    return v & ((1ULL << width) - 1);
}

uint64_t m_reg(const Vbesm6_core_pipe* top, int index) {
    return m_flat_bits(top, (index - 1) * 15, 15);
}

class Harness {
public:
    Harness(VerilatedContext* ctx, std::vector<uint64_t> mem)
        : top_(new Vbesm6_core_pipe{ctx}), mem_(std::move(mem)) {
        top_->clk = 0;
        top_->rst = 1;
    }

    ~Harness() {
        top_->final();
        delete top_;
    }

    Vbesm6_core_pipe* top() { return top_; }
    const Vbesm6_core_pipe* top() const { return top_; }
    const std::vector<uint64_t>& mem() const { return mem_; }
    const std::vector<WriteRecord>& writes() const { return writes_; }
    uint64_t cycles() const { return cycles_; }
    bool halted() const { return top_->pipe_halted_o; }

    void tick(bool rst, bool boot_load) {
        top_->clk = 0;
        apply(rst, boot_load);
        top_->eval();

        // Pre-edge handshake values, exactly what a posedge always_ff sees.
        const bool do_write = top_->data_req_o && top_->data_write_o &&
                              top_->data_ready_i;
        const uint32_t wa = top_->data_addr_o & (kMemWords - 1);
        const uint64_t wd = top_->data_wdata_o & kMask48;
        const uint64_t retired_before = top_->retired_o;

        top_->clk = 1;
        top_->eval();

        if (do_write && wa != 0) {
            mem_[wa] = wd;
            writes_.push_back(WriteRecord{retired_before + 1, wa, wd});
        }

        top_->clk = 0;
        apply(rst, boot_load);
        top_->eval();
    }

    void count_cycle() { ++cycles_; }

private:
    void apply(bool rst, bool boot_load) {
        top_->rst = rst ? 1 : 0;
        top_->boot_load_i = boot_load ? 1 : 0;
        top_->boot_k_i = 0x0020;
        top_->boot_h_i = 0;

        top_->clear_i = 0;
        top_->completion_held_i = 0;
        top_->fault_i = 0;
        top_->xc_intercept_set_i = 0;

        top_->flush_all_i = 0;
        top_->redirect_i = 0;
        top_->redirect_k_i = 0;
        top_->redirect_h_i = 0;
        top_->ext_skip_half_i = 0;

        top_->ext_done_i = 0;
        top_->ext_a_i = 0;
        top_->ext_a_we_i = 0;
        top_->ext_r_i = 0;
        top_->ext_r_we_i = 0;
        top_->ext_halt_i = 0;
        top_->ext_trap_i = 0;
        top_->ext_vector_i = 0;

        top_->fetch_ready_i = (!rst && !boot_load) ? 1 : 0;
        top_->fetch_data_i = mem_[top_->fetch_addr_o & (kMemWords - 1)];
        top_->fetch_fault_i = 0;

        top_->data_ready_i = 1;
        top_->data_rdata_i = mem_[top_->data_addr_o & (kMemWords - 1)];
        top_->data_fault_i = 0;

        top_->invalidate_valid_i = 0;
        top_->invalidate_addr_i = 0;

        top_->irq_i = 0;
        top_->irq_vector_i = 0;

        top_->dbg_arm_valid_i = 0;
        top_->dbg_arm_xfer_i = 0;
        top_->dbg_arm_mode_i = 0;
        top_->dbg_arm_watch_i = 0;
        top_->dbg_arm_cont_i = 0;
    }

    Vbesm6_core_pipe* top_;
    std::vector<uint64_t> mem_;
    std::vector<WriteRecord> writes_;
    uint64_t cycles_ = 0;
};

void print_state(const Harness& h, const Options& opt) {
    const Vbesm6_core_pipe* top = h.top();

    std::printf("STATE retired=%llu cycles=%llu K=%04x H=%u A=%012llx Y=%012llx "
                "R=%02x C=%04x AC=%u trap=%u unsup=%u fatal=%u halted=%u "
                "fault=%u\n",
                static_cast<unsigned long long>(top->retired_o),
                static_cast<unsigned long long>(h.cycles()),
                static_cast<unsigned>(top->k_o) & 0x7FFF,
                static_cast<unsigned>(top->h_o) & 1,
                static_cast<unsigned long long>(top->a_o) & kMask48,
                static_cast<unsigned long long>(top->y_o) & kMask48,
                static_cast<unsigned>(top->r_o) & 0x3F,
                static_cast<unsigned>(top->c_o) & 0x7FFF,
                static_cast<unsigned>(top->c_active_o) & 1,
                static_cast<unsigned>(top->pipe_trap_o) & 1,
                static_cast<unsigned>(top->pipe_unsupported_o) & 1,
                static_cast<unsigned>(top->pipe_fatal_o) & 1,
                static_cast<unsigned>(top->pipe_halted_o) & 1,
                static_cast<unsigned>(top->pipe_fault_o) & 1);

    for (int i = 1; i <= 15; ++i)
        std::printf("M%02d=%04llx\n", i,
                    static_cast<unsigned long long>(m_reg(top, i)));

    std::printf("SUP mode=%u flags=%04x m26=%04x m27=%04x status=%04x ret=%u\n",
                static_cast<unsigned>(top->sup_mode_o) & 0x3,
                static_cast<unsigned>(top->sup_saved_flags_o) & 0x7FFF,
                static_cast<unsigned>(top->sup_m26_o) & 0x7FFF,
                static_cast<unsigned>(top->sup_m27_o) & 0x7FFF,
                static_cast<unsigned>(top->sup_status_o) & 0x7FFF,
                static_cast<unsigned>(top->sup_ret_o) & 1);

    std::printf("WRITES n=%zu\n", h.writes().size());
    for (size_t i = 0; i < h.writes().size(); ++i) {
        const WriteRecord& w = h.writes()[i];
        std::printf("WRITE %02zu retired=%llu addr=%04x data=%012llx\n", i,
                    static_cast<unsigned long long>(w.retired), w.addr,
                    static_cast<unsigned long long>(w.data));
    }

    int nonzero = 0;
    for (int a = 0; a < kMemWords; ++a)
        if (h.mem()[static_cast<size_t>(a)] != 0) ++nonzero;
    std::printf("MEMCOUNT n=%d\n", nonzero);
    for (int a = 0; a < kMemWords; ++a) {
        const uint64_t w = h.mem()[static_cast<size_t>(a)];
        if (w != 0)
            std::printf("MEM %04x %012llx\n", a,
                        static_cast<unsigned long long>(w));
    }

    // Hint for manual runs; verify.ps1 compares stdout only, so this goes to
    // stderr and never takes part in the state comparison.
    std::fprintf(stderr, "VERILATOR_RETIRES=%llu VERILATOR_CYCLES=%llu\n",
                 static_cast<unsigned long long>(opt.retires),
                 static_cast<unsigned long long>(h.cycles()));
}

bool parse_u64(const char* text, uint64_t* out) {
    char* end = nullptr;
    errno = 0;
    const unsigned long long v = std::strtoull(text, &end, 0);
    if (errno != 0 || end == text || *end != '\0') return false;
    *out = static_cast<uint64_t>(v);
    return true;
}

}  // namespace

int main(int argc, char** argv) {
    Options opt;
    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--mem" && i + 1 < argc) {
            opt.mem = argv[++i];
        } else if (arg == "--retires" && i + 1 < argc) {
            if (!parse_u64(argv[++i], &opt.retires)) {
                std::fprintf(stderr, "bad --retires value\n");
                return 2;
            }
        } else if (arg == "--max-cycles" && i + 1 < argc) {
            if (!parse_u64(argv[++i], &opt.max_cycles)) {
                std::fprintf(stderr, "bad --max-cycles value\n");
                return 2;
            }
        } else if (arg == "--help" || arg == "-h") {
            std::printf("usage: %s [--mem FILE] [--retires N] "
                        "[--max-cycles N]\n",
                        argv[0]);
            return 0;
        } else {
            std::fprintf(stderr, "unknown argument: %s\n", arg.c_str());
            return 2;
        }
    }

    std::vector<uint64_t> mem(kMemWords, 0);
    if (!load_mem(opt.mem, mem)) return 2;

    VerilatedContext* ctx = new VerilatedContext;
    {
        Harness h(ctx, mem);
        Vbesm6_core_pipe* top = h.top();

        // Reset: three posedges with rst=1, then boot at K=0x20/H=0, then the
        // first fetch.  This mirrors besm6_core_pipe_lockstep_tb.sv.
        for (int i = 0; i < 3; ++i) h.tick(true, false);
        h.tick(false, true);
        h.tick(false, false);
        h.count_cycle();

        const auto start = std::chrono::steady_clock::now();
        while (top->retired_o < opt.retires && h.cycles() < opt.max_cycles &&
               !top->pipe_halted_o && !top->pipe_trap_o &&
               !top->pipe_unsupported_o && !top->pipe_fatal_o &&
               !top->pipe_fault_o) {
            h.tick(false, false);
            h.count_cycle();
        }
        const auto stop = std::chrono::steady_clock::now();
        const double seconds =
            std::chrono::duration<double>(stop - start).count();

        print_state(h, opt);
        std::fflush(stdout);

        std::fprintf(stderr,
                     "WALL_S=%.6f CYCLES_PER_S=%.0f RETIRED_PER_S=%.0f\n",
                     seconds,
                     seconds > 0.0
                         ? static_cast<double>(h.cycles()) / seconds
                         : 0.0,
                     seconds > 0.0
                         ? static_cast<double>(top->retired_o) / seconds
                         : 0.0);
    }

    delete ctx;
    return 0;
}
