"""Read-only contract markers for Wave 11 planning/docs.

This test pins key phrases in Wave 11 documentation. It is intentionally
format-tolerant: checks use key phrases, not exact markdown layout.
"""

from pathlib import Path
import unittest


SIM = Path(__file__).resolve().parents[1]
DOCS = SIM / "docs"

B_VERIFIED_WP = DOCS / "archive/bv-intake.md"
D4_SLICE_PLAN = DOCS / "archive/d4-slices.md"
PHYSICAL_BOM_DELTA = DOCS / "archive/bom-planning.md"
B_VERIFIED_EVIDENCE = DOCS / "b-verified-evidence-pack.md"


def _normalize(text: str) -> str:
    """Lowercase and collapse whitespace for format-tolerant matching."""
    return " ".join(text.lower().split())


class Wave11DocsContractsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b_verified_wp = B_VERIFIED_WP.read_text(encoding="utf-8")
        cls.d4_slice_plan = D4_SLICE_PLAN.read_text(encoding="utf-8")
        cls.physical_bom_delta = PHYSICAL_BOM_DELTA.read_text(encoding="utf-8")
        cls.b_verified_evidence = B_VERIFIED_EVIDENCE.read_text(encoding="utf-8")
        cls.d4_norm = _normalize(cls.d4_slice_plan)
        cls.wp_norm = _normalize(cls.b_verified_wp)
        cls.evidence_norm = _normalize(cls.b_verified_evidence)
        cls.delta_norm = _normalize(cls.physical_bom_delta)

    def test_files_exist(self):
        for path in (
            B_VERIFIED_WP,
            D4_SLICE_PLAN,
            PHYSICAL_BOM_DELTA,
            B_VERIFIED_EVIDENCE,
        ):
            self.assertTrue(path.is_file(), path)

    def test_b_verified_user_accepted_no_invented_values_source_citation(self):
        # B-verified is user-accepted provisional by explicit directive (v2 contract).
        self.assertRegex(self.wp_norm, r"user[_ -]accepted|user_accepted_provisional")
        self.assertRegex(self.evidence_norm, r"user[_ -]accepted|user_accepted_provisional")

        # No invented values / do not invent.
        self.assertRegex(
            self.b_verified_wp,
            r"(?i)не\s+invent|запрещено\s+invent|не\s+выдумывать|no\s+invented",
            "no-invent marker missing in archive/bv-intake.md",
        )
        self.assertRegex(
            self.b_verified_evidence,
            r"(?i)не\s+выдумывать|правдоподобн\w+\s+оценк|нельзя\s+заполнять\s+отсутствующ|no\s+invented",
            "no-invented-values marker missing in b-verified-evidence-pack.md",
        )

        # Source citation / scan page evidence required.
        self.assertIn("source_scan_page", self.b_verified_wp)
        self.assertIn("source_scan_page", self.b_verified_evidence)
        self.assertRegex(
            self.b_verified_wp,
            r"(?i)source_scan_page|первичн\w+.*(скан|страниц|источник)|file\+page|citation",
            "source citation marker missing in workpackages",
        )

    def test_d4_gates_and_safety_contracts(self):
        text = self.d4_slice_plan

        # S7 gate markers.
        for marker in ("1365277", "memory_diffs=0", "2502"):
            self.assertIn(marker, text, f"D4 S7 gate marker missing: {marker}")

        # hardwareOsBootProven remains false.
        self.assertRegex(
            text,
            r"hardwareOsBootProven\s*`?[:=]?\s*`?false|`hardwareOsBootProven=false`",
            "hardwareOsBootProven=false marker missing",
        )

        # No silent host substitution.
        self.assertRegex(
            text,
            r"(?i)no\s+silent\s+host\s+substitution|никак\w+\s+silent\s+host\s+substitution",
            "no silent host substitution marker missing",
        )

        # 0x141 is not remapped to 0x140.
        self.assertIn("0x141", text)
        self.assertIn("0x140", text)
        self.assertRegex(
            text,
            r"(?i)0x141\s*(?:\*\*)?\s*не\s*remap|0x141[^\n]{0,120}not\s+remap",
            "0x141 not remapped marker missing",
        )

        # HardwareIoProfile is opt-in only.
        self.assertIn("HardwareIoProfile", text)
        self.assertRegex(
            text,
            r"(?i)HardwareIoProfile[^\n]{0,120}opt-in|opt-in[^\n]{0,120}HardwareIoProfile",
            "HardwareIoProfile opt-in marker missing",
        )

    def test_physical_bom_delta_sourced_numbers_and_not_procurement(self):
        text = self.physical_bom_delta
        norm = self.delta_norm

        # Sourced explicit NAND BOM numbers.
        for number in ("47953", "12003", "59"):
            self.assertIn(number, text, f"physical BOM delta number missing: {number}")

        # Sourced planning estimate numbers.
        for number in ("5789", "8380"):
            self.assertIn(number, text, f"physical BOM delta number missing: {number}")

        # Not a procurement specification.
        self.assertRegex(
            text,
            r"(?i)не\s+закупочная\s+спецификация|not\s+procurement",
            "not-procurement marker missing in physical BOM delta",
        )
        # Keep the check anchored to the document's stated boundary.
        self.assertIn("закупоч", norm)


if __name__ == "__main__":
    unittest.main()
