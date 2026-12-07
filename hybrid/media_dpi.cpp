// Adapter between the SV DPI shim and the full C++ media model.
//
// The model itself is in hybrid/vendor/ and is copied unchanged from the
// standalone b6-rtl-ee-media-cpp worktree.  This file owns the small amount
// of integration state the model does not:
//   * a singleton model handle;
//   * the 32K-word guest-memory shadow used for upload/download;
//   * the changed-word list produced after each service;
//   * hex-image loaders for the hybrid testbench plusargs.
//
// The shim uploads the control word and the planned data ranges before each
// service and writes back only the words the model changed.  Media services
// are infrequent, so this is much simpler than a cycle-accurate memory port
// and is exact for final state.

#include "media_dpi.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include "vendor/media_capi.h"

namespace {

constexpr uint32_t kGuestWords = 32768;
constexpr uint32_t kDiskWords = 288 * 1024;
constexpr uint32_t kRtlDiskBase = 0xC0000;  // RTL media address-map disk base
constexpr uint64_t kWordMask = 0xFFFFFFFFFFFFull;

besm6_media_model* g_model = nullptr;
std::vector<uint64_t> g_shadow(kGuestWords, 0);
std::vector<int> g_dirty_addr;
std::vector<uint64_t> g_dirty_word;
bool g_guest_active = false;
bool g_input_enabled = false;
bool g_input_taken = false;

struct PlanRange {
    uint32_t addr;
    uint32_t len;
};
std::vector<PlanRange> g_plan;

void ensure_model() {
    if (g_model == nullptr) {
        g_model = besm6_media_create(3);
        if (g_model == nullptr) {
            std::fprintf(stderr, "media_dpi: failed to create model\n");
        }
    }
}

int hex_digit(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool parse_hex(const std::string& text, uint64_t* value) {
    size_t i = 0;
    if (text.size() >= 2 && text[0] == '0' &&
        (text[1] == 'x' || text[1] == 'X')) {
        i = 2;
    }
    if (i >= text.size()) return false;
    uint64_t v = 0;
    for (; i < text.size(); ++i) {
        const int d = hex_digit(text[i]);
        if (d < 0) return false;
        v = (v << 4) | static_cast<uint64_t>(d);
    }
    *value = v;
    return true;
}

std::string strip_comment(const std::string& line) {
    const size_t slash = line.find("//");
    const size_t hash = line.find('#');
    size_t cut = std::string::npos;
    if (slash != std::string::npos) cut = slash;
    if (hash != std::string::npos && (cut == std::string::npos || hash < cut)) {
        cut = hash;
    }
    std::string out = (cut == std::string::npos) ? line : line.substr(0, cut);
    for (char& c : out) {
        if (c == ',') c = ' ';
    }
    return out;
}

template <typename Fn>
void for_each_hex_word(const char* path, Fn fn) {
    std::ifstream in(path);
    if (!in) {
        std::fprintf(stderr, "media_dpi: cannot open image %s\n", path);
        return;
    }
    uint32_t addr = 0;
    std::string line;
    while (std::getline(in, line)) {
        std::istringstream iss(strip_comment(line));
        std::string tok;
        while (iss >> tok) {
            if (!tok.empty() && tok[0] == '@') {
                uint64_t a = 0;
                if (parse_hex(tok.substr(1), &a)) {
                    addr = static_cast<uint32_t>(a & 0xFFFFFFFFu);
                }
            } else {
                uint64_t w = 0;
                if (parse_hex(tok, &w)) {
                    fn(addr, w & kWordMask);
                    addr = (addr + 1u) & 0xFFFFFFFFu;
                }
            }
        }
    }
}

uint32_t first_hex_address(const char* path) {
    std::ifstream in(path);
    if (!in) return 0;
    std::string line;
    while (std::getline(in, line)) {
        std::istringstream iss(strip_comment(line));
        std::string tok;
        if (!(iss >> tok)) continue;
        if (!tok.empty() && tok[0] == '@') {
            uint64_t a = 0;
            if (parse_hex(tok.substr(1), &a)) {
                return static_cast<uint32_t>(a & 0xFFFFFFFFu);
            }
        }
        return 0;  // a bare word means the image is relative to zero
    }
    return 0;
}

}  // namespace

extern "C" {

void besm6_media_dpi_reset(void) {
    ensure_model();
    if (g_model != nullptr) besm6_media_reset(g_model);
    g_dirty_addr.clear();
    g_dirty_word.clear();
    g_guest_active = false;
    g_input_taken = false;
}

void besm6_media_dpi_set_m(int reg, int value) {
    ensure_model();
    if (g_model != nullptr) {
        besm6_media_set_m(g_model, reg, static_cast<uint16_t>(value & 0x7FFF));
    }
}

void besm6_media_dpi_guest_begin(void) {
    ensure_model();
    g_guest_active = true;
    g_dirty_addr.clear();
    g_dirty_word.clear();
}

void besm6_media_dpi_guest_write(int addr, int64_t word) {
    ensure_model();
    if (g_model == nullptr) return;
    const uint32_t a = static_cast<uint32_t>(addr) & (kGuestWords - 1);
    const uint64_t w = static_cast<uint64_t>(word) & kWordMask;
    besm6_media_write_mem(g_model, a, w);
    g_shadow[a] = w;
}

int besm6_media_dpi_service(int opcode, int ea, int64_t a, int r,
                            int64_t* a_out, int* a_we, int* halt,
                            int* trap, int* unsupported) {
    ensure_model();
    if (g_model == nullptr) {
        if (a_out) *a_out = 0;
        if (a_we) *a_we = 0;
        if (halt) *halt = 0;
        if (trap) *trap = 1;
        if (unsupported) *unsupported = 1;
        return BESM6_MEDIA_DPI_STATUS_UNSUPPORTED;
    }

    uint64_t out_a = 0;
    int out_a_we = 0;
    int out_halt = 0;
    char message[256] = {0};
    const int pending_before = besm6_media_terminal_input_pending(g_model);
    const int status = besm6_media_service(
        g_model, opcode, ea, static_cast<uint64_t>(a) & kWordMask, r, &out_a,
        &out_a_we, &out_halt, message, static_cast<int>(sizeof(message)));
    const int pending_after = besm6_media_terminal_input_pending(g_model);
    if (status == BESM6_MEDIA_DONE && pending_before > 0 &&
        pending_after < pending_before) {
        g_input_taken = true;
    }

    if (a_out) *a_out = static_cast<int64_t>(out_a);
    if (a_we) *a_we = out_a_we;
    if (halt) *halt = out_halt;
    if (trap) *trap = (status != BESM6_MEDIA_DONE) ? 1 : 0;
    if (unsupported) {
        *unsupported = (status == BESM6_MEDIA_UNSUPPORTED) ? 1 : 0;
    }

    if (status != BESM6_MEDIA_DONE) {
        const char* label = (status == BESM6_MEDIA_UNSUPPORTED)
                                ? "unsupported"
                                : "trap";
        std::fprintf(stderr, "media_dpi: %s opcode=%d ea=%03o a=%012llx: %s\n",
                     label, opcode, ea & 0x7FFF,
                     static_cast<unsigned long long>(a & kWordMask), message);
    }

    g_dirty_addr.clear();
    g_dirty_word.clear();
    if (g_guest_active) {
        for (uint32_t i = 0; i < kGuestWords; ++i) {
            const uint64_t w = besm6_media_read_mem(g_model, i) & kWordMask;
            if (w != g_shadow[i]) {
                g_dirty_addr.push_back(static_cast<int>(i));
                g_dirty_word.push_back(w);
                g_shadow[i] = w;
            }
        }
    }
    return status;
}

int besm6_media_dpi_dirty_count(void) {
    return static_cast<int>(g_dirty_addr.size());
}

int besm6_media_dpi_dirty_addr(int index) {
    if (index < 0 || index >= static_cast<int>(g_dirty_addr.size())) return 0;
    return g_dirty_addr[static_cast<size_t>(index)];
}

int64_t besm6_media_dpi_dirty_word(int index) {
    if (index < 0 || index >= static_cast<int>(g_dirty_word.size())) return 0;
    return static_cast<int64_t>(g_dirty_word[static_cast<size_t>(index)]);
}

int besm6_media_dpi_plan(int opcode, int ea, int64_t a) {
    ensure_model();
    g_plan.clear();
    if (g_model == nullptr) return 0;

    const uint32_t ea_m = static_cast<uint32_t>(ea) & 0x7FFF;
    const uint64_t av = static_cast<uint64_t>(a) & kWordMask;

    if (opcode == 56) {  // *70 drum/disk transfer: one memory page
        const uint64_t ctrl =
            (ea_m == 0) ? av : (besm6_media_read_mem(g_model, ea_m) & kWordMask);
        const int unit = static_cast<int>((ctrl >> 12) & 0x3F);
        if (unit >= 24) {
            const int page = static_cast<int>((ctrl >> 30) & 0x1F);
            const uint32_t mem_base =
                static_cast<uint32_t>((page << 10) & 0x7FFF);
            g_plan.push_back({mem_base, 1024u});
        } else {
            const bool sect = ((ctrl >> 47) & 1u) != 0;
            const int paragraph = static_cast<int>((ctrl >> 24) & 0x3);
            const int page = static_cast<int>((ctrl >> 30) & 0x1F);
            uint32_t mem_base = static_cast<uint32_t>(page << 10);
            if (sect) mem_base += static_cast<uint32_t>(paragraph << 8);
            mem_base &= 0x7FFFu;
            g_plan.push_back({mem_base, sect ? 256u : 1024u});
        }
    } else if (opcode == 57) {  // *71 terminal text
        const uint64_t ctrl =
            besm6_media_read_mem(g_model, ea_m) & kWordMask;
        const int flags = static_cast<int>((ctrl >> 39) & 0x1F);
        if (flags == 4) {
            const int start_reg = static_cast<int>((ctrl >> 44) & 0xF);
            const int start_off = static_cast<int>((ctrl >> 24) & 0x7FFF);
            const int end_reg = static_cast<int>((ctrl >> 20) & 0xF);
            const int end_off = static_cast<int>(ctrl & 0x7FFF);
            const int start =
                (start_off + (besm6_media_get_m(g_model, start_reg) & 0x7FFF)) &
                0x7FFF;
            const int end =
                (end_off + (besm6_media_get_m(g_model, end_reg) & 0x7FFF)) &
                0x7FFF;
            uint32_t len = 4096u;  // model's runaway guard
            if (end != 0) {
                const uint32_t span =
                    static_cast<uint32_t>((end - start) & 0x7FFF);
                if (span + 1u < len) len = span + 1u;
            }
            g_plan.push_back({static_cast<uint32_t>(start), len});
        }
    } else if (opcode == 47) {  // *57: only 077777 file ops read guest lists
        if (ea_m == 0x7FFFu) {
            g_plan.push_back({static_cast<uint32_t>(av & 0x7FFF), 1024u});
        }
    }
    return static_cast<int>(g_plan.size());
}

int besm6_media_dpi_plan_count(void) {
    return static_cast<int>(g_plan.size());
}

int besm6_media_dpi_plan_addr(int index) {
    if (index < 0 || index >= static_cast<int>(g_plan.size())) return 0;
    return static_cast<int>(g_plan[static_cast<size_t>(index)].addr);
}

int besm6_media_dpi_plan_len(int index) {
    if (index < 0 || index >= static_cast<int>(g_plan.size())) return 0;
    return static_cast<int>(g_plan[static_cast<size_t>(index)].len);
}

int besm6_media_dpi_take_char(void) {
    ensure_model();
    return g_model == nullptr ? -1 : besm6_media_take_char(g_model);
}

int besm6_media_dpi_e71_flags(int ea) {
    ensure_model();
    if (g_model == nullptr) return 0;
    const uint64_t word =
        besm6_media_read_mem(g_model, static_cast<uint32_t>(ea) & 0x7FFF);
    return static_cast<int>((word >> 39) & 0x1F);
}

void besm6_media_dpi_push_line(const char* utf8) {
    ensure_model();
    if (g_model == nullptr) return;
    besm6_media_push_terminal_line(g_model, utf8 == nullptr ? "" : utf8);
}

int besm6_media_dpi_input_ready(void) {
    ensure_model();
    if (!g_input_enabled || g_model == nullptr) return 0;
    return besm6_media_terminal_input_ready(g_model);
}

int besm6_media_dpi_input_enabled(void) {
    return g_input_enabled ? 1 : 0;
}

void besm6_media_dpi_set_input_enabled(int on) {
    g_input_enabled = (on != 0);
    ensure_model();
    if (g_model != nullptr)
        besm6_media_set_terminal_input_enabled(g_model, g_input_enabled ? 1 : 0);
}

int besm6_media_dpi_input_taken(void) {
    const int taken = g_input_taken ? 1 : 0;
    g_input_taken = false;
    return taken;
}

// ---------------------------------------------------------------------------
// Harness image/catalog configuration.
// ---------------------------------------------------------------------------

void besm6_media_dpi_load_drum(int bank, const char* path) {
    ensure_model();
    if (g_model == nullptr || path == nullptr || bank < 0 || bank >= 24) return;
    const uint32_t base = static_cast<uint32_t>(bank) * 32768u;
    const uint32_t first = first_hex_address(path);
    const bool absolute = first >= 32768u;
    for_each_hex_word(path, [&](uint32_t addr, uint64_t word) {
        uint32_t w;
        if (absolute) {
            if (addr < base || addr >= base + 32768u) return;
            w = addr - base;
        } else {
            if (addr >= 32768u) return;
            w = addr;
        }
        besm6_media_write_drum_word(g_model, bank, w, word);
    });
}

void besm6_media_dpi_load_disk(int slot, const char* path) {
    ensure_model();
    if (g_model == nullptr || path == nullptr || slot < 0) return;
    const uint32_t flat_base = static_cast<uint32_t>(slot) * kDiskWords;
    const uint32_t rtl_base = kRtlDiskBase + flat_base;
    const uint32_t first = first_hex_address(path);
    for_each_hex_word(path, [&](uint32_t addr, uint64_t word) {
        uint32_t w;
        if (first >= kRtlDiskBase) {
            if (addr < rtl_base || addr >= rtl_base + kDiskWords) return;
            w = addr - rtl_base;
        } else if (first >= kDiskWords) {
            if (addr < flat_base || addr >= flat_base + kDiskWords) return;
            w = addr - flat_base;
        } else {
            if (addr >= kDiskWords) return;
            w = addr;
        }
        besm6_media_write_disk_word(g_model, slot, w, word);
    });
}

void besm6_media_dpi_load_physio(const char* path) {
    ensure_model();
    if (g_model == nullptr || path == nullptr) return;
    constexpr uint32_t kPhysioBase = kRtlDiskBase + 3 * kDiskWords;
    const uint32_t first = first_hex_address(path);
    for_each_hex_word(path, [&](uint32_t addr, uint64_t word) {
        uint32_t w;
        if (first >= kPhysioBase) {
            if (addr < kPhysioBase || addr >= kPhysioBase + kDiskWords) return;
            w = addr - kPhysioBase;
        } else {
            if (addr >= kDiskWords) return;
            w = addr;
        }
        besm6_media_write_physio_word(g_model, w, word);
    });
}

void besm6_media_dpi_copy_physio_from_slot(int slot) {
    ensure_model();
    if (g_model != nullptr) besm6_media_copy_physio_from_slot(g_model, slot);
}

void besm6_media_dpi_configure_physio(int present, int mapped_drum) {
    ensure_model();
    if (g_model != nullptr) {
        besm6_media_configure_physio(g_model, present, mapped_drum);
    }
}

void besm6_media_dpi_configure_volume(int slot, int64_t id, int present,
                                      int writable) {
    ensure_model();
    if (g_model != nullptr) {
        besm6_media_configure_volume(g_model, slot, static_cast<uint64_t>(id),
                                     present, writable);
    }
}

int besm6_media_dpi_configure_unit(int unit, int64_t tape_id, int present,
                                   int writable) {
    ensure_model();
    if (g_model == nullptr) return BESM6_MEDIA_DPI_STATUS_UNSUPPORTED;
    return besm6_media_configure_unit(
        g_model, unit, static_cast<uint64_t>(tape_id), present, writable);
}

void besm6_media_dpi_set_file_catalog(int on) {
    ensure_model();
    if (g_model != nullptr) besm6_media_set_file_catalog_enabled(g_model, on);
}

int besm6_media_dpi_add_file(int64_t disc, int64_t name, int slot, int zones) {
    ensure_model();
    if (g_model == nullptr) return 0;
    return besm6_media_add_file(g_model, static_cast<uint64_t>(disc),
                                static_cast<uint64_t>(name), slot, zones);
}

void besm6_media_dpi_set_scratch_slot(int slot) {
    ensure_model();
    if (g_model != nullptr) besm6_media_set_scratch_slot(g_model, slot);
}

}  // extern "C"
