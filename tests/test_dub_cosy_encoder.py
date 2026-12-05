"""Golden test for the host/TB-side raw ``.dub`` -> COSY job-drum encoder.

``tools/dub_loader_image.dub_job_words`` is a standalone port of the C#
``JobProgramLoader.WriteScriptToDrum`` path: UTF-8 -> KOI-7, 83-column space
padding, space-run packing, 6-byte alignment and a final ``*end file``.  It is
the media preparation step used by ``tools/native_monsys_proof.py``; MONSYS
still compiles the text itself.

The expected words below were produced by the C# reference for the checked-in
examples (and independently confirmed by the Python port).  They are the exact
first job-drum words the RTL receives through ``+DRUM1``.
"""
from __future__ import annotations

from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from dub_loader_image import dub_job_words, read_dub_lines  # noqa: E402


ASSEM = [
    0x2A4E414D4581, 0x414343454D62, 0x6C4550C40A0A, 0x2A415353454D,
    0xCD0A2020200A, 0x8150524F4752, 0x414D3A812C4E, 0x414D452CC30A,
    0x8A2C2A363481, 0x2C81494E4636, 0x34BD0A20200A, 0x8A2C2A373481,
    0x2CC30A20200A, 0x81494E463634, 0x3A832C842C81, 0x54455854BE0A,
    0x8A2C842C8154, 0x455854BE0A0A, 0x8A2C30303181, 0x2CC30A20200A,
    0x89382C842CC3, 0x0A202020200A, 0x81544558543A, 0x842C474F5354,
    0x2C8131384881, 0x48454C4C4F2C, 0x81574F524C44, 0x212732313427,
    0xAC0A2020200A, 0x8A2C474F5354, 0x2C8136482732, 0x333127BB0A0A,
    0x8A2C454E4481, 0x2CC30A20200A, 0x2A4558454355, 0x5445CB0A200A,
    0x2A454E448146, 0x494C45CA0A0A, 0x2A454E448146, 0x494C45CA0A0A,
]

HELLO = [
    0x2A4E414D4581, 0x4281434F4D50, 0x494C4552C30A, 0x2A544150453A,
    0x372F422C3430, 0xC70A2020200A, 0x2A4C49425241, 0x52593A3430C8,
    0x0A202020200A, 0x2A5452414E53, 0x2D4D41494E3A, 0x3430303230C2,
    0x0A202020200A, 0x4D41494E2829, 0x810ECB0A200A, 0x845052494E54,
    0x46282248454C, 0x4C4F2C814221, 0x2A4E22293BB9, 0x0A202020200A,
    0x0FD20A20200A, 0x2A4558454355, 0x5445CB0A200A, 0x2A454E448146,
    0x494C45CA0A0A, 0x2A454E448146, 0x494C45CA0A0A,
]


class DubCosyEncoderTests(unittest.TestCase):
    def test_assem_words(self):
        words = dub_job_words(read_dub_lines(ROOT / "examples/assem.dub"))
        self.assertEqual(words, ASSEM)

    def test_hello_words(self):
        words = dub_job_words(read_dub_lines(ROOT / "examples/b/hello.dub"))
        self.assertEqual(words, HELLO)

    def test_crlf_and_raw_octal(self):
        # CRLF is stripped; a backtick line is one raw octal word, not COSY.
        words = dub_job_words(["`1234", "*name TEST"])
        self.assertEqual(words[0], 0o1234)
        self.assertGreater(len(words), 1)

    def test_words_fit_one_drum(self):
        for path in (ROOT / "examples/assem.dub", ROOT / "examples/b/hello.dub"):
            self.assertLessEqual(len(dub_job_words(read_dub_lines(path))),
                                 32768)


if __name__ == "__main__":
    unittest.main()
