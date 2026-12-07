// sim_fpga_like_main.cpp -- interactive Verilator/Win32 front-end for
// tb_besm6_fpga_like (real besm6_tang138k_full_top + SD + video UI).
//
// The window shows the live 640x480 VGA stream; keys are translated to the
// board UART menu protocol and queued for the SV-side DPI poller:
//   F1/F2/F3 (or 1/2/3)  select job
//   Enter                 confirm
//   Up/Down/PgUp/PgDn/Home/End  menu navigation
//   R                     rescan
//
// Simulation only: no board, monitor, SD-card or timing sign-off is claimed.

#include <windows.h>

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <fstream>
#include <string>

#include "verilated.h"
#include "Vtb_besm6_fpga_like.h"

namespace {

constexpr int kWidth = 640;
constexpr int kHeight = 480;

std::deque<int> g_keys;
uint64_t g_frames = 0;
uint64_t g_frame_ms = 0;
bool g_frame_saved = false;
bool g_save_requested = false;
std::string g_frame_out;
HWND g_hwnd = nullptr;
bool g_quit = false;
uint32_t* g_fb = nullptr;
BITMAPINFO g_bmi{};

void push_key(int a) { g_keys.push_back(a & 0xff); }
void push_key(int a, int b) { push_key(a); push_key(b); }
void push_key(int a, int b, int c) { push_key(a); push_key(b); push_key(c); }
void push_key(int a, int b, int c, int d) {
    push_key(a); push_key(b); push_key(c); push_key(d);
}

void save_ppm(const std::string& path) {
    if (!g_fb) return;
    std::ofstream f(path, std::ios::binary);
    if (!f) {
        std::fprintf(stderr, "cannot write %s\n", path.c_str());
        return;
    }
    f << "P6\n" << kWidth << ' ' << kHeight << "\n255\n";
    for (int i = 0; i < kWidth * kHeight; ++i) {
        const uint32_t v = g_fb[i];
        const char px[3] = {static_cast<char>((v >> 16) & 0xff),
                            static_cast<char>((v >> 8) & 0xff),
                            static_cast<char>(v & 0xff)};
        f.write(px, 3);
    }
}

LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_KEYDOWN:
        switch (wp) {
        case VK_F1: case '1': push_key(0x1b, 0x4f, 0x50); break;
        case VK_F2: case '2': push_key(0x1b, 0x4f, 0x51); break;
        case VK_F3: case '3': push_key(0x1b, 0x4f, 0x52); break;
        case VK_F4: case '4': push_key(0x1b, 0x4f, 0x53); break;
        case VK_RETURN: push_key(0x0d); break;
        case VK_UP: push_key(0x1b, '[', 'A'); break;
        case VK_DOWN: push_key(0x1b, '[', 'B'); break;
        case VK_RIGHT: push_key(0x1b, '[', 'C'); break;
        case VK_LEFT: push_key(0x1b, '[', 'D'); break;
        case VK_HOME: push_key(0x1b, '[', 'H'); break;
        case VK_END: push_key(0x1b, '[', 'F'); break;
        case VK_PRIOR: push_key(0x1b, '[', '5', '~'); break;
        case VK_NEXT: push_key(0x1b, '[', '6', '~'); break;
        case VK_F12: g_save_requested = true; break;
        case 'R': push_key('R'); break;
        default: break;
        }
        return 0;
    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC hdc = BeginPaint(hwnd, &ps);
        if (g_fb) {
            StretchDIBits(hdc, 0, 0, kWidth, kHeight, 0, 0, kWidth, kHeight,
                          g_fb, &g_bmi, DIB_RGB_COLORS, SRCCOPY);
        }
        EndPaint(hwnd, &ps);
        return 0;
    }
    case WM_CLOSE:
        g_quit = true;
        DestroyWindow(hwnd);
        return 0;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    default:
        return DefWindowProc(hwnd, msg, wp, lp);
    }
}

void pump_messages() {
    MSG msg;
    while (PeekMessage(&msg, nullptr, 0, 0, PM_REMOVE)) {
        if (msg.message == WM_QUIT) { g_quit = true; break; }
        TranslateMessage(&msg);
        DispatchMessage(&msg);
    }
}

bool create_window(HINSTANCE inst) {
    WNDCLASSEXA wc{};
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = WndProc;
    wc.hInstance = inst;
    wc.hCursor = LoadCursor(nullptr, IDC_ARROW);
    wc.hbrBackground = reinterpret_cast<HBRUSH>(GetStockObject(BLACK_BRUSH));
    wc.lpszClassName = "Besm6FpgaLikeWindow";
    if (!RegisterClassExA(&wc)) return false;

    RECT rc{0, 0, kWidth, kHeight};
    AdjustWindowRect(&rc, WS_OVERLAPPEDWINDOW, FALSE);
    g_hwnd = CreateWindowExA(
        0, wc.lpszClassName,
        "BESM-6 FPGA-like: F1/F2/F3 select, arrows, Enter, R rescan",
        WS_OVERLAPPEDWINDOW, CW_USEDEFAULT, CW_USEDEFAULT,
        rc.right - rc.left, rc.bottom - rc.top, nullptr, nullptr, inst, nullptr);
    if (!g_hwnd) return false;

    g_bmi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    g_bmi.bmiHeader.biWidth = kWidth;
    g_bmi.bmiHeader.biHeight = -kHeight;
    g_bmi.bmiHeader.biPlanes = 1;
    g_bmi.bmiHeader.biBitCount = 32;
    g_bmi.bmiHeader.biCompression = BI_RGB;
    void* bits = nullptr;
    HDC hdc = GetDC(g_hwnd);
    HBITMAP dib = CreateDIBSection(hdc, &g_bmi, DIB_RGB_COLORS, &bits,
                                   nullptr, 0);
    ReleaseDC(g_hwnd, hdc);
    if (!dib || !bits) return false;
    g_fb = static_cast<uint32_t*>(bits);
    for (int i = 0; i < kWidth * kHeight; ++i) g_fb[i] = 0x00000000;

    ShowWindow(g_hwnd, SW_SHOW);
    UpdateWindow(g_hwnd);
    return true;
}

}  // namespace

extern "C" int sim_key_poll() {
    if (g_keys.empty()) return -1;
    const int c = g_keys.front();
    g_keys.pop_front();
    return c;
}

double sc_time_stamp() { return 0.0; }

int main(int argc, char** argv) {
    VerilatedContext ctx;
    ctx.commandArgs(argc, argv);
    for (int i = 1; i < argc; ++i) {
        const char* a = argv[i];
        if (std::strncmp(a, "+FRAMEOUT=", 10) == 0) g_frame_out = a + 10;
        else if (std::strncmp(a, "+FRAME_MS=", 10) == 0)
            g_frame_ms = std::strtoull(a + 10, nullptr, 0);
    }
    Vtb_besm6_fpga_like top{&ctx, ""};

    HINSTANCE inst = GetModuleHandleA(nullptr);
    if (!create_window(inst)) {
        std::fprintf(stderr, "cannot create window\n");
        return 2;
    }
    std::printf("BESM-6 FPGA-like: F1/F2/F3 (or 1/2/3), arrows, Enter, R; F12 screenshot; close to quit\n");
    std::fflush(stdout);
    const auto t0 = std::chrono::steady_clock::now();

    int last_pclk = 0;
    int x = 0, y = 0;
    bool last_vsync = true;
    uint64_t iter = 0;

    while (!ctx.gotFinish() && !g_quit) {
        top.eval();

        const int pclk = top.pclk_o;
        if (pclk && !last_pclk) {
            const bool vs = top.vsync_o != 0;
            // The video core drives vsync active low; the low-to-high edge
            // marks the end of the sync pulse, i.e. the start of a new frame.
            if (vs && !last_vsync) { x = 0; y = 0; }
            if (top.de_o) {
                const uint32_t rgb =
                    static_cast<uint32_t>(top.rgb_o) & 0x00ffffffu;
                if (x >= 0 && x < kWidth && y >= 0 && y < kHeight)
                    g_fb[y * kWidth + x] = rgb;
                ++x;
                if (x == kWidth) {
                    x = 0;
                    ++y;
                    if (y == kHeight) {
                        y = 0;
                        ++g_frames;
                        InvalidateRect(g_hwnd, nullptr, FALSE);
                        const bool due = (g_frame_ms == 0) ||
                            (ctx.time() >= g_frame_ms * 1000000ULL);
                        if (!g_frame_out.empty() && !g_frame_saved && due) {
                            save_ppm(g_frame_out);
                            g_frame_saved = true;
                            std::printf("screenshot: %s (frame %llu)\n",
                                        g_frame_out.c_str(),
                                        static_cast<unsigned long long>(g_frames));
                            std::fflush(stdout);
                        }
                        if (g_save_requested) {
                            const std::string path = g_frame_out.empty()
                                ? std::string("screenshot.ppm") : g_frame_out;
                            save_ppm(path);
                            g_save_requested = false;
                            std::printf("screenshot: %s (frame %llu)\n",
                                        path.c_str(),
                                        static_cast<unsigned long long>(g_frames));
                            std::fflush(stdout);
                        }
                    }
                }
            }
            last_vsync = vs;
        }
        last_pclk = pclk;

        if ((iter++ & 0x3ff) == 0) pump_messages();
        if (!top.eventsPending()) break;
        ctx.time(top.nextTimeSlot());
    }

    top.final();
    pump_messages();
    if (g_hwnd) DestroyWindow(g_hwnd);

    const double wall_s = std::chrono::duration<double>(
        std::chrono::steady_clock::now() - t0).count();
    const double sim_s = static_cast<double>(ctx.time()) / 1e9;
    const double speed = wall_s > 0.0 ? sim_s / wall_s : 0.0;
    const double fps = wall_s > 0.0
        ? static_cast<double>(g_frames) / wall_s : 0.0;
    std::printf("FPGA_LIKE_PERF wall_s=%.3f sim_s=%.3f speed=%.4f "
                "frames=%llu fps=%.2f\n",
                wall_s, sim_s, speed,
                static_cast<unsigned long long>(g_frames), fps);
    std::fflush(stdout);
    return 0;
}
