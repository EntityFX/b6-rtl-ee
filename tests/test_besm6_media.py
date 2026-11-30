"""Standalone checks for the external besm6_media service block.

The block is an external wrapper: it is not instantiated inside the CPU and
the testbench connects only the common service bus, a simple RAM and the
device-side media port.  These tests check source structure, the read-only
hex exporter and an optional Icarus Verilog run.

They do not claim synthesis, timing, electrical qualification, OS boot or a
historical drum/disk controller.  ``verified`` is deliberately not raised.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"
FIXTURES = TB / "fixtures" / "media"
MEDIA_SV = RTL / "besm6_media.sv"
TB_SV = TB / "besm6_media_tb.sv"
EXPORTER = ROOT / "tools" / "export_rtl_media.py"

TAPE_ID_MONSYS = 0xB6FBB3E73009


def load_exporter():
    spec = importlib.util.spec_from_file_location("export_rtl_media", EXPORTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def find_iverilog():
    """Return (iverilog, vvp) from PATH, IVERILOG_BIN or a portable copy."""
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


def write_simh(path, words):
    path = Path(path)
    path.write_bytes(b"".join(word.to_bytes(6, "big") for word in words))
    return path


class TestMediaSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MEDIA_SV.read_text(encoding="utf-8")
        cls.tb = TB_SV.read_text(encoding="utf-8")
        cls.contract = (ROOT / "docs" / "extracode-rtl-contract.md").read_text(
            encoding="utf-8")

    def test_common_service_bus_ports_are_present(self):
        ports = (
            "clk", "rst", "clear_i", "start_i", "opcode_i", "ea_i", "a_i",
            "r_i", "m14_i", "busy_o", "done_o", "a_o", "a_we_o", "y_o",
            "y_we_o", "r_o", "r_we_o", "m14_o", "m14_we_o", "halt_o",
            "trap_o", "unsupported_o", "char_o", "char_we_o", "mem_req_o",
            "mem_write_o", "mem_addr_o", "mem_wdata_o", "mem_rdata_i",
            "mem_ready_i",
        )
        for port in ports:
            self.assertRegex(self.source, rf"\b{port}\b",
                             f"missing common service bus port {port}")
        for output in ("char_o", "char_we_o"):
            self.assertRegex(self.source, rf"output logic.*{output}")

    def test_media_block_is_external_not_cpu_internal(self):
        self.assertIn("module besm6_media (", self.source)
        self.assertIn("EXTERNAL service wrapper", self.source)
        self.assertNotIn("besm6_core u_", self.source)
        self.assertNotIn("besm6_extracode u_", self.source)
        code = "\n".join(line.split("//", 1)[0] for line in
                         self.source.splitlines())
        for forbidden in ("import ", "DPI-C", "dpi_import", "$system",
                          "$fopen", "$fwrite", "$fdisplay"):
            self.assertNotIn(forbidden, code)
        self.assertIn("besm6_math/print/media", self.contract)
        self.assertIn("не инстанцируются внутри `besm6_core`", self.contract)

    def test_e70_e57_e71_are_explicit(self):
        self.assertIn("localparam logic [6:0] OP_S57 = 7'd47;", self.source)
        self.assertIn("localparam logic [6:0] OP_S70 = 7'd56;", self.source)
        self.assertIn("localparam logic [6:0] OP_S71 = 7'd57;", self.source)
        for field in ("ctrl_q[17:12]", "ctrl_q[39]", "ctrl_q[38]",
                      "ctrl_q[47]", "ctrl_q[35]", "ctrl_q[34:30]",
                      "ctrl_q[25:24]", "ctrl_q[11:0]"):
            self.assertIn(field, self.source)
        for e57 in ("E57_KEY_VALUE", "E57_DISC_LOCAL", "E57_KEY_MASK"):
            self.assertIn(e57, self.source)
        self.assertIn("e71_start_reg", self.source)
        self.assertIn("char_we_o", self.source)
        self.assertIn("media_rdata_o", self.source)
        self.assertIn("trap_q", self.source)
        self.assertIn("unsup_q", self.source)

    def test_map_drum_to_disk_and_full_geometry(self):
        # MapDrumToDisk(17, 24) must be a real routing rule, and the disk
        # image must be the full 288-zone TapeImage geometry.
        for text in ("MAPPED_DISK_UNIT", "MAPPED_DRUM_DEFAULT",
                     "c_is_mapped", "drum_bank", "MAP_DRUM", "DISK_ZONES",
                     "294912"):
            self.assertIn(text, self.source)
        self.assertIn("localparam int DISK_ZONES  = 288;", self.source)
        self.assertIn("localparam logic [5:0] MAPPED_DISK_UNIT  = 6'd24;",
                      self.source)
        self.assertIn("localparam logic [5:0] MAPPED_DRUM_DEFAULT = 6'd17;",
                      self.source)
        # The dense disk index is 19 bits, so 294912 words are addressable.
        self.assertIn("input  logic [18:0] media_addr_i", self.source)
        for plusarg in ("DRUM0", "DRUM1", "DRUM16", "DRUM17", "DISK"):
            self.assertIn(f'$value$plusargs("{plusarg}=%s"', self.source)

    def test_no_done_on_refused_operation(self):
        # Done is raised only from ST_DONE; refusals go through ST_FAIL.
        self.assertIn("ST_DONE: begin", self.source)
        self.assertIn("done_q       <= 1'b1;", self.source)
        self.assertIn("ST_FAIL: begin", self.source)
        self.assertIn("trap_q  <= 1'b1;", self.source)
        fail_block = self.source[self.source.index("ST_FAIL: begin"):
                                 self.source.index("default: begin",
                                                   self.source.index("ST_FAIL: begin"))]
        self.assertNotIn("done_q", fail_block)

    def test_testbench_covers_required_transactions(self):
        for text in ("e70_drum_read", "e70_drum1_read", "e70_drum_write",
                     "e70_disk_read",
                     "e70_disk_write", "e70_physio_unit17_read",
                     "e70_physio_unit17_write", "e70_drum16_read",
                     "e70_drum17_read", "e70_disk_zone287_read",
                     "e70_zone288_refused", "e70_unit40_refused",
                     "media_port_disk_top", "media_port_drum16_top",
                     "e57_assign", "e57_release", "e71_terminal_output",
                     "MEDIA_TB PASS"):
            self.assertIn(text, self.tb)
        for plusarg in ("+DRUM0", "+DRUM1", "+DRUM16", "+DRUM17", "+DISK",
                        "+DISK_UNIT", "+MAP_DRUM", "+TAPE_ID"):
            self.assertIn(plusarg.strip("+"), self.source + self.tb)
        self.assertIn("besm6_ram", self.tb)
        self.assertNotIn("besm6_core", self.tb)

    def test_small_fixtures_are_hashed(self):
        for name, expected_words in (("drum0", 8), ("disk24", 16)):
            hex_path = FIXTURES / f"{name}.hex"
            meta_path = FIXTURES / f"{name}.meta.json"
            self.assertTrue(hex_path.is_file(), hex_path)
            self.assertTrue(meta_path.is_file(), meta_path)
            words = [int(line, 16) for line in
                     hex_path.read_text(encoding="ascii").splitlines()]
            self.assertEqual(len(words), expected_words)
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["schema"], "besm6-rtl-media-v1")
            self.assertEqual(meta["export"]["hex_sha256"], sha256(hex_path))
            self.assertEqual(meta["export"]["words"], expected_words)
            self.assertFalse(meta["validation"]["verified"])
            self.assertIn("not a copy of a real tape",
                          meta.get("provenance_note", ""))

    def test_full_media_fixtures_are_not_truncated(self):
        expected = {
            "disk24_288z": (294912, 288),
            "drum1": (32768, None),
            "drum16": (32768, None),
            "drum17": (32768, None),
        }
        for name, (words, zones) in expected.items():
            hex_path = FIXTURES / f"{name}.hex"
            meta_path = FIXTURES / f"{name}.meta.json"
            self.assertTrue(hex_path.is_file(), hex_path)
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["export"]["words"], words)
            self.assertFalse(meta["export"]["truncated"])
            self.assertEqual(meta["export"]["hex_sha256"], sha256(hex_path))
            self.assertEqual(meta["export"]["rtl_capacity_words"], words)
            if zones is not None:
                self.assertEqual(meta["export"]["full_zones"], zones)
                self.assertEqual(meta["export"]["rtl_capacity_zones"], 288)
                self.assertEqual(meta["device"]["plusarg_load"], "+DISK=<hex>")
            else:
                self.assertEqual(meta["device"]["plusarg_load"],
                                 f"+DRUM{meta['device']['e70_unit']}=<hex>")
            lines = hex_path.read_text(encoding="ascii").splitlines()
            self.assertEqual(len(lines), words)
            self.assertEqual(meta["map_drum_to_disk"]["mapped_drum"], 17)
            self.assertEqual(meta["map_drum_to_disk"]["disk_unit"], 24)


class TestExporter(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="besm6-media-export-"))
        self.exporter = load_exporter()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_round_trip_sha_and_control_words(self):
        words = [0xD00000000000 + index for index in range(8)]
        source = write_simh(self.tmp / "mini_drum.simh", words)
        before = source.read_bytes()
        result = self.exporter.export_image(
            image=source, kind="drum", unit=0, out_dir=self.tmp,
            name="drum0", force=True,
            note="unit-test synthetic image")
        self.assertEqual(source.read_bytes(), before,
                         "the exporter must not rewrite its source")
        meta = json.loads((self.tmp / "drum0.meta.json").read_text("utf-8"))
        self.assertEqual(meta["source"]["sha256"],
                         hashlib.sha256(before).hexdigest())
        self.assertEqual(meta["export"]["hex_sha256"], sha256(self.tmp / "drum0.hex"))
        self.assertEqual(meta["export"]["words"], 8)
        exported = [int(line, 16) for line in
                    (self.tmp / "drum0.hex").read_text("ascii").splitlines()]
        self.assertEqual(exported, words)
        self.assertEqual(meta["device"]["kind"], "drum")
        self.assertEqual(meta["device"]["drum_controller"], 0)
        # Every reported control word must decode back with uvu_block.
        import uvu_block  # noqa: E402  (path is added by the exporter)
        for record in meta["control_words"].values():
            control = int(record["control"], 16)
            transfer = uvu_block.decode_e70(control)
            self.assertEqual(transfer.unit, 0)
            self.assertEqual(transfer.device, "drum")
        self.assertFalse(meta["validation"]["verified"])

    def test_disk_export_and_truncation(self):
        words = [0xE00000000000 + index for index in range(40)]
        source = write_simh(self.tmp / "mini_disk.simh", words)
        result = self.exporter.export_image(
            image=source, kind="disk", unit=24, out_dir=self.tmp,
            name="disk24", words_limit=16, force=True)
        meta = result["meta_data"]
        self.assertEqual(len(result["words"]), 16)
        self.assertTrue(meta["export"]["truncated"])
        self.assertEqual(meta["source"]["total_words"], 40)
        self.assertEqual(meta["device"]["disk_unit"], 24)
        self.assertEqual(meta["export"]["rtl_capacity_zones"], 288)
        record = meta["control_words"]["read"]
        import uvu_block  # noqa: E402
        transfer = uvu_block.decode_e70(int(record["control"], 16))
        self.assertEqual(transfer.unit, 24)
        self.assertEqual(transfer.device, "host")

    def test_full_288_zone_disk_export(self):
        cap = 288 * 1024
        words = [0xC00000000000 + index for index in range(cap)]
        source = write_simh(self.tmp / "full_disk.simh", words)
        result = self.exporter.export_image(
            image=source, kind="disk", unit=24, out_dir=self.tmp,
            name="full24", force=True, note="full geometry unit test")
        meta = result["meta_data"]
        self.assertEqual(meta["export"]["words"], cap)
        self.assertEqual(meta["export"]["full_zones"], 288)
        self.assertEqual(meta["export"]["partial_zone_words"], 0)
        self.assertFalse(meta["export"]["truncated"])
        self.assertEqual(meta["export"]["rtl_capacity_words"], cap)
        self.assertEqual(len(result["words"]), cap)
        self.assertEqual(result["words"][-1], words[-1])
        self.assertEqual(meta["device"]["plusarg_load"], "+DISK=<hex>")

    def test_oversized_disk_is_an_explicit_error(self):
        cap = 288 * 1024
        source = self.tmp / "too_big.simh"
        source.write_bytes(b"\x00\x00\x00\x00\x00\x01" * (cap + 1))
        with self.assertRaises(self.exporter.ExportError):
            self.exporter.export_image(
                image=source, kind="disk", unit=24, out_dir=self.tmp,
                name="too_big", force=True)

    def test_drum_controllers_16_and_17(self):
        words = [0x161600000000 + index for index in range(4)]
        source = write_simh(self.tmp / "aux.simh", words)
        for unit in (16, 17):
            result = self.exporter.export_image(
                image=source, kind="drum", unit=unit, out_dir=self.tmp,
                name=f"drum{unit}", force=True)
            meta = result["meta_data"]
            self.assertEqual(meta["device"]["e70_unit"], unit)
            self.assertEqual(meta["device"]["drum_controller"], unit)
            self.assertEqual(meta["device"]["plusarg_load"],
                             f"+DRUM{unit}=<hex>")
            self.assertEqual(meta["export"]["rtl_capacity_words"], 32768)
            self.assertFalse(meta["export"]["truncated"])

    def test_refusals_are_explicit(self):
        source = write_simh(self.tmp / "mini.simh", [1, 2, 3, 4])
        for kind, unit in (("drum", 2), ("drum", 18), ("disk", 23),
                           ("disk", 40), ("tape", 23)):
            with self.assertRaises(self.exporter.ExportError):
                self.exporter.export_image(
                    image=source, kind=kind, unit=unit, out_dir=self.tmp,
                    name=f"bad{unit}", force=True)
        bad = self.tmp / "bad.bin"
        bad.write_bytes(b"\x00\x01")
        with self.assertRaises(self.exporter.ExportError):
            self.exporter.read_simh_image(bad)

    def test_no_overwrite_without_force(self):
        source = write_simh(self.tmp / "mini.simh", [1, 2])
        self.exporter.export_image(image=source, kind="disk", unit=24,
                                   out_dir=self.tmp, name="same", force=True)
        with self.assertRaises(self.exporter.ExportError):
            self.exporter.export_image(image=source, kind="disk", unit=24,
                                       out_dir=self.tmp, name="same")


class TestMediaIcarus(unittest.TestCase):
    def test_standalone_media_run(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        required = [
            MEDIA_SV, TB / "besm6_ram.sv", TB_SV,
            FIXTURES / "drum0.hex", FIXTURES / "drum1.hex",
            FIXTURES / "drum16.hex", FIXTURES / "drum17.hex",
            FIXTURES / "disk24_288z.hex",
        ]
        for path in required:
            self.assertTrue(path.is_file(), path)
        vvp_file = Path(tempfile.gettempdir()) / "besm6_media_tb.vvp"
        compile_cmd = [
            str(iverilog), "-g2012", "-s", "besm6_media_tb",
            "-o", str(vvp_file), str(MEDIA_SV),
            str(TB / "besm6_ram.sv"), str(TB_SV),
        ]
        compiled = subprocess.run(compile_cmd, cwd=ROOT, capture_output=True,
                                  text=True, timeout=300)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)
        self.assertNotIn("error", (compiled.stdout + compiled.stderr).lower())
        run_cmd = [
            str(vvp), str(vvp_file),
            f"+DRUM0={FIXTURES / 'drum0.hex'}",
            f"+DRUM1={FIXTURES / 'drum1.hex'}",
            f"+DRUM16={FIXTURES / 'drum16.hex'}",
            f"+DRUM17={FIXTURES / 'drum17.hex'}",
            f"+DISK={FIXTURES / 'disk24_288z.hex'}",
            "+DISK_UNIT=24",
            "+MAP_DRUM=17",
            f"+TAPE_ID={TAPE_ID_MONSYS:012X}",
        ]
        run = subprocess.run(run_cmd, cwd=ROOT, capture_output=True, text=True,
                             timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        output = run.stdout
        self.assertIn("MEDIA_TB PASS cases=45", output)
        self.assertNotIn("MEDIA_TB FAIL", output)
        expected = (
            "MEDIA_OK e71_terminal_output",
            "MEDIA_CHECK e71_char0 = 000000000048",
            "MEDIA_CHECK e71_char1 = 000000000049",
            "MEDIA_OK e70_drum_read",
            "MEDIA_OK e70_drum1_read",
            "MEDIA_CHECK e70_drum1_word0 = 2a4e414d4581",
            "MEDIA_CHECK e70_drum1_word1024 = 272927293b9f",
            "MEDIA_CHECK e70_drum1_word1179 = 494c45ca0a0a",
            "MEDIA_OK e70_drum_write",
            "MEDIA_CHECK e70_drum_readback_last = a5a5000003ff",
            "MEDIA_OK e70_drum_sector_write",
            "MEDIA_CHECK e70_drum_sector_media_last = c0de000000ff",
            "MEDIA_OK e70_drum_sector_read",
            "MEDIA_OK e70_drum_raw_sector_write",
            "MEDIA_CHECK e70_drum_raw_sector_media_last = beef000000ff",
            "MEDIA_OK e70_disk_read_control_mem",
            "MEDIA_CHECK e70_disk_fixture0 = ea0000090000",
            "MEDIA_OK e70_disk_write",
            "MEDIA_CHECK e70_disk_readback_last = 5a5a000003ff",
            "MEDIA_OK e70_physio_unit17_read",
            "MEDIA_CHECK e70_physio_mem0 = b6fba9d2fc8a",
            "MEDIA_CHECK e70_physio_mem_last = 00c00001101d",
            "MEDIA_OK e70_physio_unit17_write",
            "MEDIA_CHECK e70_physio_readback_last = 1717c50000ff",
            "MEDIA_OK e70_drum16_read",
            "MEDIA_CHECK e70_drum16_read0 = 161600000400",
            "MEDIA_OK e70_drum16_write",
            "MEDIA_OK e70_drum16_physio_not_mapped",
            "MEDIA_OK e70_drum17_read",
            "MEDIA_CHECK e70_drum17_read0 = 171700000800",
            "MEDIA_OK e70_drum17_write",
            "MEDIA_OK e70_disk_zone287_read",
            "MEDIA_CHECK e70_disk_zone287_word0 = 83312e864220",
            "MEDIA_CHECK e70_disk_zone287_last = ffffff000000",
            "MEDIA_FAIL_OK e70_zone288_refused trap=1 unsupported=0",
            "MEDIA_FAIL_OK e70_unit40_refused trap=1 unsupported=1",
            "MEDIA_FAIL_OK e70_disk_seek_refused trap=1 unsupported=1",
            "MEDIA_CHECK media_port_disk_top = deadbeef0001",
            "MEDIA_CHECK media_port_drum16_top = 1616f0000001",
            "MEDIA_CHECK media_port_drum17_top = 1717f0000001",
            "MEDIA_FAIL_OK e70_disk_read_only_write trap=1 unsupported=0",
            "MEDIA_FAIL_OK e57_file_open_refused trap=1 unsupported=1",
            "MEDIA_OK e57_assign",
            "MEDIA_CHECK e57_assign_unit = 000000000018",
            "MEDIA_OK e57_find",
            "MEDIA_OK e57_volume_open",
            "MEDIA_OK e57_release",
            "MEDIA_FAIL_OK e70_disk_after_release trap=1 unsupported=0",
        )
        for text in expected:
            self.assertIn(text, output)


if __name__ == "__main__":
    unittest.main()
