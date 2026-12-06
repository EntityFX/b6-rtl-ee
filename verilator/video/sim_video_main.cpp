// Verilator C++ harness for the BESM-6 video/UI capture path.
//
// This is a separate, additive path from sv/tb/tb_besm6_sim_capture.sv.  It
// drives the real besm6_tang_video_ui RTL (through video_capture_top) with the
// shared video_scene ROM and clocks every SoC and pixel edge.  Pixels are
// collected into a binary RGB buffer and written as a P6 file only after a
// complete 640x480 (or reduced-geometry) frame has been captured.
//
// The two clocks are manually scheduled to match the Icarus control:
//   10 MHz SoC clk (posedge every 100 ns)
//   100 MHz pixel clk (posedge every 10 ns)
// Each SoC cycle is exactly ten pixel cycles, with the SoC posedge between
// pixel posedges 5 and 6 of the group, matching the free-running Icarus clocks.
//
// Simulation only.  No board, VGA connector, monitor or timing sign-off is
// claimed.  A Verilator image is still a simulation image.

#include <cerrno>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "verilated.h"
#include "Vvideo_capture_top.h"

#ifdef _WIN32
#include <windows.h>
#include <psapi.h>
#endif

// Geometry is supplied by build_video.ps1 so the C++ harness and the Verilator
// -G parameter overrides cannot drift.
#ifndef VIDEO_H_VISIBLE
#define VIDEO_H_VISIBLE 640
#endif
#ifndef VIDEO_H_FRONT
#define VIDEO_H_FRONT 16
#endif
#ifndef VIDEO_H_SYNC
#define VIDEO_H_SYNC 96
#endif
#ifndef VIDEO_H_BACK
#define VIDEO_H_BACK 48
#endif
#ifndef VIDEO_V_VISIBLE
#define VIDEO_V_VISIBLE 480
#endif
#ifndef VIDEO_V_FRONT
#define VIDEO_V_FRONT 10
#endif
#ifndef VIDEO_V_SYNC
#define VIDEO_V_SYNC 2
#endif
#ifndef VIDEO_V_BACK
#define VIDEO_V_BACK 33
#endif

// Verilator's runtime references this optional user hook.
double sc_time_stamp() { return 0.0; }

namespace {

constexpr int kClkPerVid = 10;  // 100 MHz pixel / 10 MHz SoC
constexpr int kHVisible = VIDEO_H_VISIBLE;
constexpr int kVVisible = VIDEO_V_VISIBLE;
constexpr int kHSync = VIDEO_H_SYNC;
constexpr int kVSync = VIDEO_V_SYNC;
constexpr int kHTotal = VIDEO_H_VISIBLE + VIDEO_H_FRONT + VIDEO_H_SYNC +
                        VIDEO_H_BACK;
constexpr int kVTotal = VIDEO_V_VISIBLE + VIDEO_V_FRONT + VIDEO_V_SYNC +
                        VIDEO_V_BACK;
constexpr uint64_t kFrameClks =
    static_cast<uint64_t>(kHTotal) * static_cast<uint64_t>(kVTotal);

struct Options {
    int scene = 0;
    std::string out;
    uint64_t max_vid_cycles = 60'000'000;
};

struct Sample {
    bool de = false;
    bool hsync = false;
    bool vsync = false;
    uint32_t rgb = 0;
};

struct Sim {
    VerilatedContext* ctx = nullptr;
    Vvideo_capture_top* top = nullptr;
    int phase = 0;  // 0..9 within the 10-pixel SoC cycle
    uint64_t vid_cycles = 0;
    uint64_t total_vid_cycles = 0;
    Sample last;   // outputs at the most recent pixel posedge
};

Sample vid_cycle(Sim& s) {
    // phase 5: SoC posedge at t = 10*phase ns, between pixel posedges 5 and 6.
    if (s.phase == 5) {
        s.top->clk = 1;
        s.top->eval();
    }

    s.top->vid_clk = 1;
    s.top->eval();

    Sample smp;
    smp.de = s.top->de_o != 0;
    smp.hsync = s.top->hsync_o != 0;
    smp.vsync = s.top->vsync_o != 0;
    smp.rgb = static_cast<uint32_t>(s.top->rgb_o) & 0x00FFFFFFu;

    s.top->vid_clk = 0;
    s.top->eval();

    if (s.phase == 9) {
        s.top->clk = 0;
        s.top->eval();
    }

    s.phase = (s.phase + 1) % kClkPerVid;
    ++s.vid_cycles;
    ++s.total_vid_cycles;
    s.last = smp;
    return smp;
}

void run_vid(Sim& s, uint64_t n) {
    for (uint64_t i = 0; i < n; ++i) (void)vid_cycle(s);
}

void run_soc(Sim& s, uint64_t n) { run_vid(s, n * kClkPerVid); }

bool parse_u64(const char* text, uint64_t* out) {
    char* end = nullptr;
    errno = 0;
    const unsigned long long v = std::strtoull(text, &end, 0);
    if (errno != 0 || end == text || *end != '\0') return false;
    *out = static_cast<uint64_t>(v);
    return true;
}

int scene_from_name(const std::string& name) {
    if (name == "acpu_early") return 0;
    if (name == "menu") return 1;
    if (name == "debug_mem") return 2;
    if (name == "scroll_new") return 3;
    if (name == "scroll_home") return 4;
    if (name == "term") return 5;
    if (name == "debug_regs") return 6;
    return -1;
}

double peak_rss_mib() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS pmc;
    if (GetProcessMemoryInfo(GetCurrentProcess(), &pmc, sizeof(pmc)))
        return static_cast<double>(pmc.PeakWorkingSetSize) / (1024.0 * 1024.0);
#endif
    return 0.0;
}

// Wait for a low-to-high transition of hsync/vsync and return the sample at
// the transition.  The video core drives hsync/vsync active low.  The bound is
// twice a full frame, so a stuck sync cannot hang the harness.
Sample wait_sync_posedge(Sim& s, bool Sample::*field) {
    bool prev = s.last.*field;
    Sample smp = s.last;
    for (uint64_t i = 0; i < 2 * kFrameClks; ++i) {
        smp = vid_cycle(s);
        const bool cur = smp.*field;
        if (!prev && cur) return smp;
        prev = cur;
    }
    return smp;
}

struct Timing {
    int hperiod = 0;
    int hlow = 0;
    int vperiod = 0;
    int vlow = 0;
};

void measure_h(Sim& s, int* period, int* low) {
    Sample smp = wait_sync_posedge(s, &Sample::hsync);
    bool prev = smp.hsync;
    int p = 0, l = 0;
    for (uint64_t i = 0; i < 2 * kFrameClks; ++i) {
        smp = vid_cycle(s);
        ++p;
        if (!smp.hsync) ++l;
        const bool rose = !prev && smp.hsync;
        prev = smp.hsync;
        if (rose) break;
    }
    *period = p;
    *low = l;
}

void measure_v(Sim& s, int* period, int* low) {
    Sample smp = wait_sync_posedge(s, &Sample::vsync);
    bool prev = smp.vsync;
    int p = 0, l = 0;
    for (uint64_t i = 0; i < 2 * kFrameClks; ++i) {
        smp = vid_cycle(s);
        ++p;
        if (!smp.vsync) ++l;
        const bool rose = !prev && smp.vsync;
        prev = smp.vsync;
        if (rose) break;
    }
    *period = p;
    *low = l;
}

bool write_ppm(const std::string& path, const std::vector<uint8_t>& rgb,
               int width, int height) {
    FILE* f = std::fopen(path.c_str(), "wb");
    if (f == nullptr) {
        std::fprintf(stderr, "cannot open %s\n", path.c_str());
        return false;
    }
    std::fprintf(f, "P6\n%d %d\n255\n", width, height);
    const size_t n = rgb.size();
    if (std::fwrite(rgb.data(), 1, n, f) != n) {
        std::fclose(f);
        std::fprintf(stderr, "short write to %s\n", path.c_str());
        return false;
    }
    if (std::fclose(f) != 0) return false;
    return true;
}

}  // namespace

int main(int argc, char** argv) {
    Options opt;
    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--scene" && i + 1 < argc) {
            const std::string value = argv[++i];
            const int named = scene_from_name(value);
            if (named >= 0) {
                opt.scene = named;
            } else {
                uint64_t numeric = 0;
                if (!parse_u64(value.c_str(), &numeric) || numeric > 7) {
                    std::fprintf(stderr, "bad --scene value: %s\n", value.c_str());
                    return 2;
                }
                opt.scene = static_cast<int>(numeric);
            }
        } else if (arg == "--out" && i + 1 < argc) {
            opt.out = argv[++i];
        } else if (arg == "--max-vid-cycles" && i + 1 < argc) {
            if (!parse_u64(argv[++i], &opt.max_vid_cycles)) {
                std::fprintf(stderr, "bad --max-vid-cycles value\n");
                return 2;
            }
        } else if (arg == "--help" || arg == "-h") {
            std::printf(
                "usage: %s [--scene NAME|N] [--out FILE] "
                "[--max-vid-cycles N]\n"
                "scenes: acpu_early menu debug_mem scroll_new scroll_home "
                "term debug_regs\n",
                argv[0]);
            return 0;
        } else {
            std::fprintf(stderr, "unknown argument: %s\n", arg.c_str());
            return 2;
        }
    }

    const int H_VISIBLE = kHVisible;
    const int V_VISIBLE = kVVisible;
    const int H_TOTAL = kHTotal;
    const int V_TOTAL = kVTotal;
    const uint64_t frame_clks =
        static_cast<uint64_t>(H_TOTAL) * static_cast<uint64_t>(V_TOTAL);

    if (opt.out.empty()) {
        char name[128];
        std::snprintf(name, sizeof(name),
                      "artifacts/video_verilator/scene_%d_verilator.ppm",
                      opt.scene);
        opt.out = name;
    }

    const auto total_start = std::chrono::steady_clock::now();

    Sim sim;
    sim.ctx = new VerilatedContext;
    sim.top = new Vvideo_capture_top{sim.ctx};
    sim.top->clk = 0;
    sim.top->vid_clk = 0;
    sim.top->rst = 1;
    sim.top->scene_i = static_cast<uint8_t>(opt.scene & 7);
    sim.top->eval();

    // Eight full SoC cycles of reset, then release at the SoC negedge.  The
    // Icarus control uses exactly the same sequence.
    run_soc(sim, 8);
    sim.top->rst = 0;
    sim.top->eval();

    uint64_t guard = 0;
    while (!sim.top->vid_ready_o && guard < opt.max_vid_cycles) {
        (void)vid_cycle(sim);
        ++guard;
    }
    if (!sim.top->vid_ready_o) {
        std::fprintf(stderr, "VIDEO_VERILATOR FAIL: vid_ready timeout\n");
        return 1;
    }

    guard = 0;
    while (!sim.top->scene_done_o && guard < opt.max_vid_cycles) {
        (void)vid_cycle(sim);
        ++guard;
    }
    if (!sim.top->scene_done_o) {
        std::fprintf(stderr, "VIDEO_VERILATOR FAIL: scene_done timeout\n");
        return 1;
    }

    // Let the final page settle.  The scene already waited several frame
    // periods; these two extra frames make the scan-out window unambiguous.
    // Both harnesses use the same two vsync edges, so the captured frame is
    // at the same absolute SoC cycle and the free-running CYC status matches.
    for (int i = 0; i < 2; ++i) (void)wait_sync_posedge(sim, &Sample::vsync);

    std::vector<uint8_t> frame(static_cast<size_t>(H_VISIBLE) * V_VISIBLE * 3,
                               0);
    uint64_t de_count = 0;
    uint64_t nz_count = 0;
    uint64_t blank_nz = 0;
    uint64_t x_count = 0;

    const auto frame_start = std::chrono::steady_clock::now();
    for (uint64_t i = 0; i < frame_clks; ++i) {
        const Sample smp = vid_cycle(sim);
        (void)x_count;  // Verilator is two-state; X is not representable here.
        if (smp.de) {
            if (de_count < frame.size() / 3) {
                const size_t off = static_cast<size_t>(de_count) * 3;
                frame[off + 0] = static_cast<uint8_t>((smp.rgb >> 16) & 0xFF);
                frame[off + 1] = static_cast<uint8_t>((smp.rgb >> 8) & 0xFF);
                frame[off + 2] = static_cast<uint8_t>(smp.rgb & 0xFF);
            }
            ++de_count;
            if (smp.rgb != 0) ++nz_count;
        } else if (smp.rgb != 0) {
            ++blank_nz;
        }
    }
    const auto frame_stop = std::chrono::steady_clock::now();

    // Measure sync timing after the frame is already in the binary buffer, so
    // the measurement cannot change the captured frame's absolute cycle.
    Timing timing;
    measure_h(sim, &timing.hperiod, &timing.hlow);
    measure_v(sim, &timing.vperiod, &timing.vlow);

    const auto total_stop = std::chrono::steady_clock::now();
    const double frame_s =
        std::chrono::duration<double>(frame_stop - frame_start).count();
    const double total_s =
        std::chrono::duration<double>(total_stop - total_start).count();

    const uint64_t expected_de =
        static_cast<uint64_t>(H_VISIBLE) * static_cast<uint64_t>(V_VISIBLE);
    const bool de_ok = (de_count == expected_de);
    const bool blank_ok = (blank_nz == 0);
    const bool sync_ok = (timing.hperiod == H_TOTAL) &&
                         (timing.hlow == kHSync) &&
                         (timing.vperiod == static_cast<int>(frame_clks)) &&
                         (timing.vlow == H_TOTAL * kVSync);

    bool wrote = false;
    if (de_ok) wrote = write_ppm(opt.out, frame, H_VISIBLE, V_VISIBLE);

    std::printf(
        "VIDEO_VERILATOR scene=%d geometry=%dx%d frame_clks=%llu "
        "de=%llu nz=%llu blank_nz=%llu x=%llu\n",
        opt.scene, H_VISIBLE, V_VISIBLE,
        static_cast<unsigned long long>(frame_clks),
        static_cast<unsigned long long>(de_count),
        static_cast<unsigned long long>(nz_count),
        static_cast<unsigned long long>(blank_nz),
        static_cast<unsigned long long>(x_count));
    std::printf(
        "VIDEO_VERILATOR sync h_period=%d h_low=%d v_period=%d v_low=%d\n",
        timing.hperiod, timing.hlow, timing.vperiod, timing.vlow);
    std::printf(
        "VIDEO_VERILATOR frame_wall_s=%.6f frame_vid_clocks=%llu "
        "vid_clocks_per_s=%.0f\n",
        frame_s, static_cast<unsigned long long>(frame_clks),
        frame_s > 0.0 ? static_cast<double>(frame_clks) / frame_s : 0.0);
    std::printf(
        "VIDEO_VERILATOR total_wall_s=%.6f total_vid_clocks=%llu "
        "peak_rss_mib=%.2f out=%s\n",
        total_s, static_cast<unsigned long long>(sim.total_vid_cycles),
        peak_rss_mib(), opt.out.c_str());

    const bool pass = de_ok && blank_ok && sync_ok && wrote;
    std::printf("VIDEO_VERILATOR %s\n", pass ? "PASS" : "FAIL");
    std::fflush(stdout);

    sim.top->final();
    delete sim.top;
    delete sim.ctx;
    return pass ? 0 : 1;
}
