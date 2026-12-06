"""Checks for the BESM-6 keyboard/input RTL blocks.

Two layers are tested, following ``test_besm6_periph.py``:

* source structure: ``besm6_ps2_rx`` is a PS/2 device-to-host receiver with
  falling-edge sampling, an 11-bit set-2 frame, odd parity and E0/F0 prefix
  handling; ``besm6_ui_keys`` debounces the three Dock keys and cycles the
  page selector; ``besm6_uart_key`` parameterizes the existing 8N1 UART and
  maps terminal bytes/F1-F3 to the clean event interface;
* directed Icarus testbenches that inject PS/2 frames, drive debounced keys
  and send UART bytes and escape sequences.

These are simulation checks only.  They do not claim a real PS/2 adapter, a
USB host, a board pinout, a timing closure or a working on-board keyboard.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"


def find_iverilog():
    candidates = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates += [
        Path(tempfile.gettempdir()) / "iverilog-portable" / "app" / "bin",
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


def compile_run(iverilog, vvp, sources, top, out_path):
    cmd = [str(iverilog), "-g2012", "-s", top, "-I", str(RTL),
           "-o", str(out_path), *map(str, sources)]
    compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              timeout=300)
    if compiled.returncode != 0:
        raise AssertionError(compiled.stdout + compiled.stderr)
    run = subprocess.run([str(vvp), str(out_path)], cwd=ROOT,
                         capture_output=True, text=True, timeout=300)
    if run.returncode != 0:
        raise AssertionError(run.stdout + run.stderr)
    return run.stdout + run.stderr


class TestKeyboardSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ps2 = (RTL / "input" / "besm6_ps2_rx.sv").read_text(encoding="utf-8")
        cls.ui = (RTL / "input" / "besm6_ui_keys.sv").read_text(encoding="utf-8")
        cls.uart_key = (RTL / "input" / "besm6_uart_key.sv").read_text(encoding="utf-8")
        cls.ps2_tb = (TB / "tb_besm6_ps2_rx.sv").read_text(encoding="utf-8")
        cls.ui_tb = (TB / "tb_besm6_ui_keys.sv").read_text(encoding="utf-8")
        cls.uart_tb = (TB / "tb_besm6_uart_key.sv").read_text(encoding="utf-8")

    def test_ps2_module_and_ports(self):
        self.assertIn("module besm6_ps2_rx #(", self.ps2)
        self.assertIn("parameter int FILTER_CYCLES = 2", self.ps2)
        for port in ("clk", "rst", "ps2_clk_i", "ps2_data_i", "key_valid_o",
                     "key_code_o", "key_ext_o", "key_release_o",
                     "frame_error_o"):
            self.assertRegex(self.ps2, rf"\b{port}\b",
                             f"missing PS/2 port {port}")
        self.assertIn("output logic [7:0] key_code_o", self.ps2)

    def test_ps2_falling_edge_odd_parity_and_11_bits(self):
        # Two-flop synchronizers and filtered falling-edge detection.
        self.assertIn("clk_meta_q  <= ps2_clk_i;", self.ps2)
        self.assertIn("clk_sync_q  <= clk_meta_q;", self.ps2)
        self.assertIn("data_sync_q <= data_meta_q;", self.ps2)
        self.assertIn("assign clk_fall = clk_filt_d_q && !clk_filt_q;",
                      self.ps2)
        # Start + 8 data + parity + stop.
        self.assertIn("4'd0: begin", self.ps2)
        self.assertIn("4'd9: begin", self.ps2)
        self.assertIn("if (bit_idx_q == 4'd10) begin", self.ps2)
        # LSB-first data and odd parity over data+parity.
        self.assertIn("shift_q <= {data_sync_q, shift_q[7:1]};", self.ps2)
        self.assertIn("((^shift_q) ^ parity_q);", self.ps2)
        # Start must be 0 and stop must be 1.
        self.assertIn("!start_q && data_sync_q", self.ps2)

    def test_ps2_set2_make_break_prefixes(self):
        self.assertIn("frame_code == 8'hE0", self.ps2)
        self.assertIn("frame_code == 8'hF0", self.ps2)
        self.assertIn("key_ext_o     <= ext_pending_q;", self.ps2)
        self.assertIn("key_release_o <= rel_pending_q;", self.ps2)
        self.assertIn("key_valid_o   <= 1'b1;", self.ps2)
        # Protocol bytes are filtered, not reported as keys.
        for code in ("8'hFA", "8'hAA", "8'hFC", "8'hFD", "8'hFE", "8'hEE"):
            self.assertIn(code, self.ps2)

    def test_ui_ports_debounce_and_page_policy(self):
        self.assertIn("module besm6_ui_keys #(", self.ui)
        self.assertIn("parameter int DEBOUNCE_CYCLES = 330_000", self.ui)
        self.assertIn("parameter bit ACTIVE_LOW      = 1'b1", self.ui)
        for port in ("clk", "rst", "key_i", "reset_key_i", "page_sel_o",
                     "key_pressed_o", "reset_req_o"):
            self.assertRegex(self.ui, rf"\b{port}\b",
                             f"missing UI key port {port}")
        self.assertIn("key_cnt_q[i] >= DEBOUNCE_LIMIT", self.ui)
        self.assertIn("if (page_sel_o == 2'd2)", self.ui)
        self.assertIn("page_sel_o <= 2'd0;", self.ui)
        # Press events, not holding, drive the page.
        self.assertIn("key_pressed_o <= press_d[2:0];", self.ui)

    def test_uart_key_parameterization_and_interface(self):
        self.assertIn("module besm6_uart_key #(", self.uart_key)
        self.assertIn("parameter int CLK_HZ", self.uart_key)
        self.assertIn("33_000_000", self.uart_key)
        self.assertIn("parameter int BAUD", self.uart_key)
        self.assertIn("115200", self.uart_key)
        # Arrow/PgUp/PgDn/Home/End file-menu events.
        for port in ("menu_up_o", "menu_down_o", "menu_page_up_o",
                     "menu_page_down_o", "menu_home_o", "menu_end_o"):
            self.assertIn(port, self.uart_key)
        self.assertIn("localparam int DIV_INT =", self.uart_key)
        for port in ("uart_rx_i", "page_sel_o", "char_o", "char_valid_o",
                     "special_o", "special_valid_o", "frame_error_o"):
            self.assertRegex(self.uart_key, rf"\b{port}\b",
                             f"missing uart_key port {port}")
        self.assertIn("besm6_uart #(", self.uart_key)

    def test_uart_key_escape_sequences_and_special_events(self):
        # Documented SS3 and CSI forms for F1/F2/F3.
        self.assertIn("ESC O P", self.uart_key)
        self.assertIn("ESC [ 1 1 ~", self.uart_key)
        self.assertIn("8'h50", self.uart_key)
        self.assertIn("8'h51", self.uart_key)
        self.assertIn("8'h52", self.uart_key)
        self.assertIn("8'd11", self.uart_key)
        self.assertIn("8'd12", self.uart_key)
        self.assertIn("8'd13", self.uart_key)
        # Special map and printable range.
        self.assertIn("SPECIAL_ENTER     = 3'd1", self.uart_key)
        self.assertIn("SPECIAL_BACKSPACE = 3'd2", self.uart_key)
        self.assertIn("SPECIAL_F1        = 3'd5", self.uart_key)
        self.assertIn("(u_rx_data >= 8'h20)", self.uart_key)
        self.assertIn("(u_rx_data <= 8'h7E)", self.uart_key)

    def test_rtl_has_no_simulation_or_host_constructs(self):
        for name, text in (("ps2", self.ps2), ("ui", self.ui),
                           ("uart_key", self.uart_key)):
            low = text.lower()
            self.assertNotIn("$display", low, f"{name} uses $display")
            self.assertNotIn("$finish", low, f"{name} uses $finish")
            self.assertNotIn("initial ", low, f"{name} has an initial block")
            self.assertNotIn("import \"dpi", low, f"{name} uses DPI")


class TestKeyboardSimulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        found = find_iverilog()
        if found is None:
            raise unittest.SkipTest("Icarus Verilog not found")
        cls.iverilog, cls.vvp = found

    def _run(self, name, sources, top):
        with tempfile.TemporaryDirectory(prefix="b6_keyboard_") as tmp:
            out = Path(tmp) / f"{name}.vvp"
            output = compile_run(self.iverilog, self.vvp, sources, top, out)
        self.assertIn("PASS", output)
        self.assertNotIn("FAIL", output)
        return output

    def test_ps2_frames(self):
        out = self._run(
            "ps2",
            [RTL / "besm6_ps2_rx.sv", TB / "tb_besm6_ps2_rx.sv"],
            "tb_besm6_ps2_rx",
        )
        self.assertIn("TB_BESM6_PS2_RX PASS", out)

    def test_ui_keys_and_page_cycle(self):
        out = self._run(
            "ui",
            [RTL / "besm6_ui_keys.sv", TB / "tb_besm6_ui_keys.sv"],
            "tb_besm6_ui_keys",
        )
        self.assertIn("TB_BESM6_UI_KEYS PASS", out)

    def test_uart_bytes_and_escape_sequences(self):
        out = self._run(
            "uart_key",
            [RTL / "besm6_uart.sv", RTL / "besm6_uart_key.sv",
             TB / "tb_besm6_uart_key.sv"],
            "tb_besm6_uart_key",
        )
        self.assertIn("TB_BESM6_UART_KEY PASS", out)


if __name__ == "__main__":
    unittest.main()
