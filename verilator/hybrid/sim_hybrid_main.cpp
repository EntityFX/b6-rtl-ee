// sim_hybrid_main.cpp -- Win32 front-end for the keyboard hybrid machine.
//
// SOURCE-ONLY prototype.  It is built only with:
//   verilator/hybrid/build_hybrid_machine.ps1 -Keyboard
// and is deliberately not part of the default batch build.
//
// The machine itself is the normal besm6_machine_tb (full RTL CPU/print/math,
// media replaced by the C++ DPI model).  This front-end only:
//   * assembles one host line per Enter in a Win32 window;
//   * calls besm6_media_dpi_push_line() (non-blocking queue);
//   * receives every char_o/char_we_o pulse through sim_char_out();
//   * renders KOI-7 (2048 uses write/read unit 54 -> E71 flags 4/6) as live text.
//
// It never calls a blocking console read and never runs inside eval() except
// for the short sim_char_out() callback, so the Verilator loop stays live.

#include <windows.h>

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "verilated.h"
#include "Vbesm6_machine_tb.h"

#include "../../hybrid/media_dpi.h"

namespace {

constexpr int kWidth = 760;
constexpr int kHeight = 560;
constexpr int kLineHeight = 20;

HWND g_hwnd = nullptr;
HFONT g_font = nullptr;
bool g_quit = false;
bool g_headless = false;
std::wstring g_text;
std::wstring g_line;
VerilatedContext* g_ctx = nullptr;

uint64_t g_input_time = 0;
bool g_latency_pending = false;
int g_latency_skip = 0;

// KOI-7 -> Unicode, matching Besm6.Runtime.Encoding.EncodingTables.  The
// 2048 terminal stream uses this table; ASCII letters are mostly identity.
const wchar_t kKoi7[128] = {
    0x0000, 0x0001, 0x0002, 0x0003, 0x0004, 0x042A, 0x0006, 0x00D7,
    0x0008, 0x0009, 0x000A, 0x000B, 0x000C, 0x000D, 0x2A7D, 0x2A7E,
    0x2018, 0x0011, 0x0012, 0x0013, 0x0014, 0x2015, 0x2191, 0x23E8,
    0x2260, 0x00B0, 0x00F7, 0x2019, 0x2283, 0x2261, 0x2228, 0x00AC,
    0x0020, 0x0021, 0x0022, 0x0023, 0x0024, 0x0025, 0x0026, 0x0027,
    0x0028, 0x0029, 0x002A, 0x002B, 0x002C, 0x002D, 0x002E, 0x002F,
    0x0030, 0x0031, 0x0032, 0x0033, 0x0034, 0x0035, 0x0036, 0x0037,
    0x0038, 0x0039, 0x003A, 0x003B, 0x003C, 0x003D, 0x003E, 0x003F,
    0x0040, 0x0041, 0x0042, 0x0043, 0x0044, 0x0045, 0x0046, 0x0047,
    0x0048, 0x0049, 0x004A, 0x004B, 0x004C, 0x004D, 0x004E, 0x004F,
    0x0050, 0x0051, 0x0052, 0x0053, 0x0054, 0x0055, 0x0056, 0x0057,
    0x0058, 0x0059, 0x005A, 0x005B, 0x203E, 0x005D, 0x007C, 0x005F,
    0x042E, 0x0410, 0x0411, 0x0426, 0x0414, 0x0415, 0x0424, 0x0413,
    0x0425, 0x0418, 0x0419, 0x041A, 0x041B, 0x041C, 0x041D, 0x041E,
    0x041F, 0x042F, 0x0420, 0x0421, 0x0422, 0x0423, 0x0416, 0x0412,
    0x042C, 0x042B, 0x0417, 0x0428, 0x042D, 0x0429, 0x0427, 0x007F,
};

std::string wide_to_utf8(const std::wstring& text) {
    if (text.empty()) return std::string();
    const int n = WideCharToMultiByte(CP_UTF8, 0, text.data(),
                                      static_cast<int>(text.size()),
                                      nullptr, 0, nullptr, nullptr);
    std::string out(static_cast<size_t>(n), '\0');
    WideCharToMultiByte(CP_UTF8, 0, text.data(),
                        static_cast<int>(text.size()), out.data(), n,
                        nullptr, nullptr);
    return out;
}

void push_current_line() {
    const std::string utf8 = wide_to_utf8(g_line);
    besm6_media_dpi_push_line(utf8.c_str());
    g_line.clear();
}

void pump_messages() {
    MSG msg;
    while (PeekMessage(&msg, nullptr, 0, 0, PM_REMOVE)) {
        if (msg.message == WM_QUIT) {
            g_quit = true;
            break;
        }
        TranslateMessage(&msg);
        DispatchMessage(&msg);
    }
}

LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_KEYDOWN:
        if (wp == VK_RETURN) {
            push_current_line();
        } else if (wp == VK_BACK) {
            if (!g_line.empty()) g_line.pop_back();
        } else if (wp == VK_ESCAPE) {
            g_line.clear();
        } else if (wp == VK_F12) {
            // kept free for a later screenshot; no-op in the prototype
        } else {
            BYTE keys[256];
            WCHAR buf[4] = {0};
            GetKeyboardState(keys);
            const int n = ToUnicode(static_cast<UINT>(wp),
                                    static_cast<UINT>((lp >> 16) & 0xFF),
                                    keys, buf, 4, 0);
            for (int i = 0; i < n; ++i) {
                if (buf[i] >= 0x20 && buf[i] < 0x7F)
                    g_line.push_back(buf[i]);
            }
        }
        InvalidateRect(hwnd, nullptr, FALSE);
        return 0;
    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC hdc = BeginPaint(hwnd, &ps);
        RECT rc;
        GetClientRect(hwnd, &rc);
        FillRect(hdc, &rc, static_cast<HBRUSH>(GetStockObject(BLACK_BRUSH)));
        SetBkMode(hdc, TRANSPARENT);
        SetTextColor(hdc, RGB(230, 230, 230));
        if (g_font != nullptr) SelectObject(hdc, g_font);

        // Split at newlines and draw the last screenful.
        std::vector<std::wstring> lines;
        std::wstring current;
        for (wchar_t ch : g_text) {
            if (ch == L'\n') {
                lines.push_back(current);
                current.clear();
            } else if (ch != L'\r') {
                current.push_back(ch);
            }
        }
        lines.push_back(current);

        const int visible = (kHeight - kLineHeight * 2) / kLineHeight;
        int first = static_cast<int>(lines.size()) - visible;
        if (first < 0) first = 0;
        int y = 8;
        for (int i = first; i < static_cast<int>(lines.size()); ++i) {
            TextOutW(hdc, 8, y, lines[static_cast<size_t>(i)].c_str(),
                     static_cast<int>(lines[static_cast<size_t>(i)].size()));
            y += kLineHeight;
        }
        const std::wstring prompt = L"> " + g_line + L"_";
        TextOutW(hdc, 8, kHeight - kLineHeight - 8, prompt.c_str(),
                 static_cast<int>(prompt.size()));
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

bool create_window(HINSTANCE inst) {
    WNDCLASSEXA wc{};
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = WndProc;
    wc.hInstance = inst;
    wc.hCursor = LoadCursor(nullptr, IDC_ARROW);
    wc.hbrBackground = static_cast<HBRUSH>(GetStockObject(BLACK_BRUSH));
    wc.lpszClassName = "Besm6HybridKeyboardWindow";
    if (!RegisterClassExA(&wc)) return false;

    RECT rc{0, 0, kWidth, kHeight};
    AdjustWindowRect(&rc, WS_OVERLAPPEDWINDOW, FALSE);
    g_hwnd = CreateWindowExA(
        0, wc.lpszClassName,
        "BESM-6 hybrid: 2048 keyboard (W/A/S/D/Q, Enter)",
        WS_OVERLAPPEDWINDOW, CW_USEDEFAULT, CW_USEDEFAULT,
        rc.right - rc.left, rc.bottom - rc.top, nullptr, nullptr, inst,
        nullptr);
    if (g_hwnd == nullptr) return false;

    g_font = CreateFontW(-16, 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE,
                         DEFAULT_CHARSET, OUT_DEFAULT_PRECIS,
                         CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY,
                         FIXED_PITCH | FF_MODERN, L"Consolas");
    ShowWindow(g_hwnd, SW_SHOW);
    UpdateWindow(g_hwnd);
    return true;
}

void push_scripted_lines(const char* keys) {
    if (keys == nullptr) return;
    std::string item;
    for (const char* p = keys;; ++p) {
        if (*p == ',' || *p == ';' || *p == '\0') {
            if (!item.empty()) {
                const std::string utf8 = item;
                besm6_media_dpi_push_line(utf8.c_str());
            }
            item.clear();
            if (*p == '\0') break;
        } else {
            item.push_back(*p);
        }
    }
}

}  // namespace

extern "C" void sim_char_out(int ch) {
    if (ch == 0x0A || ch == 0xFE || ch == 0xFD) {
        g_text.push_back(L'\n');
    } else if (ch != 0x0D) {
        const unsigned char c = static_cast<unsigned char>(ch);
        g_text.push_back(c < 128 ? kKoi7[c] : static_cast<wchar_t>(c));
    }

    if (g_latency_pending && g_ctx != nullptr) {
        if (g_latency_skip > 0) {
            --g_latency_skip;
        } else {
            const uint64_t now = g_ctx->time();
            const uint64_t cycles = (now - g_input_time) / 10;  // TB clock 10 ns
            std::printf("MOVE_LATENCY cycles=%llu\n",
                        static_cast<unsigned long long>(cycles));
            std::fflush(stdout);
            g_latency_pending = false;
        }
    }

    if (!g_headless && g_hwnd != nullptr)
        InvalidateRect(g_hwnd, nullptr, FALSE);
}

double sc_time_stamp() { return 0.0; }

int main(int argc, char** argv) {
    VerilatedContext ctx;
    ctx.commandArgs(argc, argv);
    g_ctx = &ctx;

    const char* keys = nullptr;
    const char* text_out = nullptr;
    for (int i = 1; i < argc; ++i) {
        if (std::strncmp(argv[i], "+KEYS=", 6) == 0) keys = argv[i] + 6;
        if (std::strncmp(argv[i], "+TEXT_OUT=", 10) == 0) text_out = argv[i] + 10;
        if (std::strcmp(argv[i], "+HEADLESS=1") == 0) g_headless = true;
    }

    Vbesm6_machine_tb top{&ctx, ""};
    besm6_media_dpi_set_input_enabled(1);
    push_scripted_lines(keys);

    HINSTANCE inst = GetModuleHandleA(nullptr);
    if (!g_headless && !create_window(inst)) {
        std::fprintf(stderr, "cannot create window\n");
        return 2;
    }
    std::printf("BESM-6 hybrid keyboard: W/A/S/D/Q, Enter; close to quit\n");
    std::fflush(stdout);

    const auto t0 = std::chrono::steady_clock::now();
    uint64_t iter = 0;
    while (!ctx.gotFinish() && !g_quit) {
        top.eval();

        if (besm6_media_dpi_input_taken()) {
            g_input_time = ctx.time();
            g_latency_pending = true;
            g_latency_skip = 2;  // skip the C# "-\r" prompt
        }

        if ((iter++ & 0x3FF) == 0) pump_messages();
        if (!top.eventsPending()) break;
        ctx.time(top.nextTimeSlot());
    }

    top.final();
    if (!g_headless) pump_messages();
    if (g_hwnd != nullptr) DestroyWindow(g_hwnd);
    if (g_font != nullptr) DeleteObject(g_font);

    const double wall_s = std::chrono::duration<double>(
        std::chrono::steady_clock::now() - t0).count();
    const double sim_s = static_cast<double>(ctx.time()) / 1e9;
    std::printf("HYBRID_KEYBOARD_PERF wall_s=%.3f sim_s=%.3f speed=%.4f\n",
                wall_s, sim_s, wall_s > 0.0 ? sim_s / wall_s : 0.0);
    if (text_out != nullptr) {
        const std::string utf8 = wide_to_utf8(g_text);
        if (FILE* f = std::fopen(text_out, "wb")) {
            std::fwrite(utf8.data(), 1, utf8.size(), f);
            std::fclose(f);
            std::printf("HYBRID_KEYBOARD_TEXT chars=%zu path=%s\n",
                        utf8.size(), text_out);
        } else {
            std::fprintf(stderr, "cannot write text: %s\n", text_out);
        }
    }
    std::fflush(stdout);
    return 0;
}
