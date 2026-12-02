// Minimal hybrid media model behind the DPI-C seam.
//
// Scope: enough for the smoke/hello hybrid machine milestone and a useful
// starting point for the full media model.  It is deterministic and has no
// host I/O.
//
//   * E71 (opcode 57): terminal output for control-word flags == 4.  Text
//     bytes are read from guest memory through the shim, NUL terminates, the
//     C# newline suffix is emitted, and the 4096-word runaway guard traps.
//   * E57 (opcode 47) and E70 (opcode 56): explicit trap (unsupported=1).
//     There is no catalog and no dense volume/drum image.
//   * Media image memory: a sparse in-process word map.  It is not used by the
//     minimal E70 trap path, but it exposes the same address/data API a full
//     model needs and lets a test preload/peek words.
//
// This is NOT media signoff.  The RTL besm6_media remains the reference.

#include "media_dpi.h"

#include <unordered_map>

namespace {

enum Phase {
    PH_NONE = 0,
    PH_CTRL,
    PH_WORD,
    PH_BYTES,
    PH_AFTER_LF,
    PH_DONE,
    PH_TRAP
};

struct ServiceState {
    Phase phase = PH_NONE;
    int status = BESM6_MEDIA_STATUS_DONE;

    int guest_addr = 0;
    int m[16] = {0};

    // E71 control/text state.
    int64_t ctrl = 0;
    int start_addr = 0;
    int end_addr = 0;
    int word_addr = 0;
    int byte_idx = 0;
    int words_read = 0;
    int64_t word = 0;

    // Result fields.
    int done = 0;
    int a_we = 0;
    int r_we = 0;
    int m14_we = 0;
    int halt = 0;
    int trap = 0;
    int unsupported = 0;
    int64_t a = 0;
    int r = 0;
    int m14 = 0;
};

ServiceState g_svc;
std::unordered_map<uint32_t, uint64_t> g_media_mem;

void clear_result() {
    g_svc.done = 0;
    g_svc.a_we = 0;
    g_svc.r_we = 0;
    g_svc.m14_we = 0;
    g_svc.halt = 0;
    g_svc.trap = 0;
    g_svc.unsupported = 0;
    g_svc.a = 0;
    g_svc.r = 0;
    g_svc.m14 = 0;
}

void finish_done() {
    g_svc.done = 1;
    g_svc.trap = 0;
    g_svc.unsupported = 0;
    g_svc.status = BESM6_MEDIA_STATUS_DONE;
    g_svc.phase = PH_DONE;
}

void finish_trap(int unsupported) {
    g_svc.done = 0;
    g_svc.trap = 1;
    g_svc.unsupported = unsupported ? 1 : 0;
    g_svc.status = BESM6_MEDIA_STATUS_TRAP;
    g_svc.phase = PH_TRAP;
}

int mreg(int idx) {
    if (idx <= 0 || idx > 15) {
        return 0;
    }
    return g_svc.m[idx] & 0x7FFF;
}

// Request the newline that C# HostedTerminalService appends after a terminal
// write, then finish on the next service_char() call.
void emit_lf_then_done() {
    g_svc.phase = PH_AFTER_LF;
    g_svc.status = BESM6_MEDIA_STATUS_CHAR;
}

}  // namespace

extern "C" {

void besm6_media_dpi_reset(void) {
    g_svc = ServiceState();
}

uint64_t besm6_media_dpi_mem_read(uint32_t addr) {
    addr &= 0x1FFFFFu;
    auto it = g_media_mem.find(addr);
    return (it == g_media_mem.end()) ? 0 : it->second;
}

void besm6_media_dpi_mem_write(uint32_t addr, uint64_t data) {
    addr &= 0x1FFFFFu;
    g_media_mem[addr] = data & 0xFFFFFFFFFFFFull;
}

int besm6_media_dpi_service_begin(
    int opcode, int ea, int64_t a, int r, int m14,
    int m1, int m2, int m3, int m4, int m5,
    int m6, int m7, int m8, int m9, int m10,
    int m11, int m12, int m13, int m14v, int m15) {
    g_svc = ServiceState();
    clear_result();

    g_svc.guest_addr = ea & 0x7FFF;
    g_svc.a = a & 0xFFFFFFFFFFFFll;
    g_svc.r = r & 0x3F;
    g_svc.m14 = m14 & 0x7FFF;
    const int regs[15] = {m1, m2, m3, m4, m5, m6, m7, m8,
                          m9, m10, m11, m12, m13, m14v, m15};
    for (int i = 0; i < 15; ++i) {
        g_svc.m[i + 1] = regs[i] & 0x7FFF;
    }

    switch (opcode) {
        case 57:  // *71 terminal output
            g_svc.phase = PH_CTRL;
            g_svc.status = BESM6_MEDIA_STATUS_READ;
            g_svc.guest_addr = ea & 0x7FFF;
            return g_svc.status;
        case 47:  // *57 tape/file/catalog: no catalog in the minimal model
        case 56:  // *70 drum/disk: no dense storage in the minimal model
        default:
            finish_trap(1);
            return g_svc.status;
    }
}

int besm6_media_dpi_service_word(int64_t word) {
    const int64_t w = word & 0xFFFFFFFFFFFFll;

    switch (g_svc.phase) {
        case PH_CTRL: {
            g_svc.ctrl = w;
            const int start_reg = static_cast<int>((w >> 44) & 0xF);
            const int flags = static_cast<int>((w >> 39) & 0x1F);
            const int start_off = static_cast<int>((w >> 24) & 0x7FFF);
            const int end_reg = static_cast<int>((w >> 20) & 0xF);
            const int end_off = static_cast<int>(w & 0x7FFF);

            if (flags == 4) {
                g_svc.start_addr =
                    (start_off + mreg(start_reg)) & 0x7FFF;
                g_svc.end_addr = (end_off + mreg(end_reg)) & 0x7FFF;
                g_svc.word_addr = g_svc.start_addr;
                g_svc.byte_idx = 0;
                g_svc.words_read = 0;
                // C# checks the end before the first text read.  End == 0 is
                // the "read until NUL" form, not a zero-length range.
                if (g_svc.end_addr != 0 &&
                    g_svc.word_addr > g_svc.end_addr) {
                    emit_lf_then_done();
                } else {
                    g_svc.phase = PH_WORD;
                    g_svc.status = BESM6_MEDIA_STATUS_READ;
                    g_svc.guest_addr = g_svc.word_addr;
                }
            } else if (flags == 0) {
                // Source-backed default: no terminal action.
                finish_done();
            } else {
                // Puncher, terminal input and other modes are explicit
                // unsupported traps, matching the RTL model.
                finish_trap(1);
            }
            return g_svc.status;
        }

        case PH_WORD:
            g_svc.word = w;
            g_svc.byte_idx = 0;
            g_svc.phase = PH_BYTES;
            g_svc.status = BESM6_MEDIA_STATUS_CHAR;
            return g_svc.status;

        default:
            finish_trap(0);
            return g_svc.status;
    }
}

int besm6_media_dpi_service_char(void) {
    switch (g_svc.phase) {
        case PH_BYTES: {
            while (g_svc.byte_idx < 6) {
                const int shift = 40 - g_svc.byte_idx * 8;
                const int c = static_cast<int>((g_svc.word >> shift) & 0xFF);
                g_svc.byte_idx++;
                if (c == 0) {
                    emit_lf_then_done();
                    return '\n';
                }
                return c;
            }

            // Six non-NUL bytes: advance to the next guest word.
            const int next = (g_svc.word_addr + 1) & 0x7FFF;
            if (g_svc.end_addr != 0 && next > g_svc.end_addr) {
                emit_lf_then_done();
                return '\n';
            }
            g_svc.words_read++;
            if (g_svc.words_read >= 4096) {
                finish_trap(0);  // runaway text, not an unsupported mode
                return -1;
            }
            g_svc.word_addr = next;
            g_svc.phase = PH_WORD;
            g_svc.status = BESM6_MEDIA_STATUS_READ;
            g_svc.guest_addr = next;
            return -1;
        }

        case PH_AFTER_LF:
            finish_done();
            return -1;

        case PH_DONE:
        case PH_TRAP:
        default:
            return -1;
    }
}

int besm6_media_dpi_service_addr(void) {
    return g_svc.guest_addr & 0x7FFF;
}

int besm6_media_dpi_service_status(void) {
    return g_svc.status;
}

void besm6_media_dpi_result(
    int* done, int64_t* a, int* a_we, int* r, int* r_we,
    int* m14, int* m14_we, int* halt, int* trap, int* unsupported) {
    if (done) *done = g_svc.done;
    if (a) *a = g_svc.a;
    if (a_we) *a_we = g_svc.a_we;
    if (r) *r = g_svc.r;
    if (r_we) *r_we = g_svc.r_we;
    if (m14) *m14 = g_svc.m14;
    if (m14_we) *m14_we = g_svc.m14_we;
    if (halt) *halt = g_svc.halt;
    if (trap) *trap = g_svc.trap;
    if (unsupported) *unsupported = g_svc.unsupported;
}

}  // extern "C"
