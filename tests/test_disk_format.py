import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from disk_format import (  # noqa: E402
    DEFAULT_VOLUME, DISK_UNITS, FORMATTED_ZONES, IMAGE_BYTES, IMAGE_WORDS,
    MASK48, SIMH_ZONE_BYTES, VOLUME_MAX, VOLUME_MIN, ZONE_WORDS,
    DiskFormatError, DiskFormatter, absolute_head, build_scratch_image,
    build_scratch_zone, comb_encode, decode_simh_image, encode_simh_image,
    form_command_word, form_number_word, form_word, header_service_address,
    service_offset, simh_tag, track_address_code, track_header_payloads,
    track_header_words, volume_key, zone_offset,
)


class DiskFormatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.formatter = DiskFormatter()
        cls.image = cls.formatter.create_scratch(0)

    def test_scratch_image_length_and_geometry(self):
        self.assertEqual(IMAGE_WORDS, 1015 * 1032)
        self.assertEqual(IMAGE_WORDS, 1047480)
        self.assertEqual(IMAGE_BYTES, 8379840)
        self.assertEqual(len(self.image), IMAGE_WORDS)

        report = self.formatter.report()
        geometry = report["geometry"]
        self.assertEqual(geometry["units"], DISK_UNITS)
        self.assertEqual(geometry["formatted_zones"], FORMATTED_ZONES)
        self.assertEqual(geometry["formatted_zones_octal"], "01767")
        self.assertEqual(geometry["zone_words"], ZONE_WORDS)
        self.assertEqual(geometry["service_words"], 8)
        self.assertEqual(geometry["data_words"], 1024)
        self.assertEqual(geometry["word_bits"], 50)
        self.assertEqual(geometry["image_words"], IMAGE_WORDS)
        self.assertEqual(geometry["simh_slot_bytes"], 8)
        self.assertEqual(geometry["simh_image_bytes"], IMAGE_BYTES)
        self.assertEqual(geometry["track_header_words"], 4)
        self.assertEqual(geometry["header_service_addresses"],
                         {"channel0": [24, 28], "channel1": [32, 36]})
        self.assertEqual(report["created_units"], [0])

    def test_zone_and_service_offsets(self):
        self.assertEqual(zone_offset(0), 0)
        self.assertEqual(zone_offset(1), ZONE_WORDS)
        self.assertEqual(zone_offset(1014), 1046448)
        self.assertEqual(zone_offset(1014) + ZONE_WORDS - 1, IMAGE_WORDS - 1)
        self.assertEqual(service_offset(0, 0), 0)
        self.assertEqual(service_offset(0, 1), 4)
        self.assertEqual(service_offset(1014, 0), 1046448)
        self.assertEqual(service_offset(1014, 1), 1046452)

        for bad_zone in (-1, FORMATTED_ZONES, 1.0, True):
            with self.assertRaises(DiskFormatError):
                zone_offset(bad_zone)
        for bad_half in (-1, 2, 1.0, True):
            with self.assertRaises(DiskFormatError):
                service_offset(0, bad_half)

    def test_service_layout_and_key_at_zone_boundaries(self):
        blank = form_number_word(0)
        key = form_number_word(volume_key(DEFAULT_VOLUME))
        for zone in (0, 1, 507, 1000, 1014):
            offset = zone_offset(zone)
            expected = [
                form_number_word((2 * zone) << 36),
                key,
                blank,
                blank,
                form_number_word((2 * zone + 1) << 36),
                key,
                blank,
                blank,
            ]
            self.assertEqual(self.image[offset:offset + 8], expected)
            self.assertEqual(self.image[offset + 8], blank)
            self.assertEqual(self.image[offset + ZONE_WORDS - 1], blank)

        # The last zone ends exactly at the image end; the next word would
        # be outside the image rather than another zone's service area.
        self.assertEqual(zone_offset(1014) + ZONE_WORDS, IMAGE_WORDS)

    def test_volume_key_pattern_and_validation(self):
        self.assertEqual(volume_key(DEFAULT_VOLUME), 0x5F1C7804000)
        self.assertEqual(volume_key(2048), (0x5F1C7 << 24) | (2048 << 12))
        self.assertEqual(volume_key(VOLUME_MIN), (0x5F1C7 << 24) | (2048 << 12))
        self.assertEqual(volume_key(VOLUME_MAX), (0x5F1C7 << 24) | (4095 << 12))
        self.assertLessEqual(volume_key(VOLUME_MAX), MASK48)
        zone = build_scratch_zone(3, VOLUME_MAX)
        self.assertEqual(zone[1], form_number_word(volume_key(VOLUME_MAX)))
        self.assertEqual(zone[5], zone[1])

        for bad_volume in (VOLUME_MIN - 1, VOLUME_MAX + 1, -1, True,
                           2052.0, "2052"):
            with self.assertRaises(DiskFormatError):
                volume_key(bad_volume)
        with self.assertRaises(DiskFormatError):
            DiskFormatter(volume=VOLUME_MAX + 1)
        with self.assertRaises(DiskFormatError):
            DiskFormatter().create_scratch(0, volume=VOLUME_MIN - 1)

    def test_form_word_control_classes(self):
        self.assertEqual(form_command_word(0), 1 << 48)
        self.assertEqual(form_number_word(0), 1 << 49)
        self.assertEqual(form_word(0, False, False), 1 << 48)
        self.assertEqual(form_word(0, True, True), 1 << 49)
        self.assertEqual(form_word(0, False, True), 0)
        self.assertEqual(form_word(0, True, False), 3 << 48)
        self.assertEqual(form_number_word(volume_key(DEFAULT_VOLUME)),
                         0x205F1C7804000)

    def test_track_address_code_absolute_head_and_zone_flag(self):
        self.assertEqual(absolute_head(0, 0), 0)
        self.assertEqual(absolute_head(0, 1), 1)
        self.assertEqual(absolute_head(1014, 1), 2029)
        self.assertEqual(track_address_code(0, 0), 0xFFF)
        self.assertEqual(track_address_code(0, 1), 0x10FEF)
        self.assertEqual(track_address_code(1, 0), 0x20FDF)
        self.assertEqual(track_address_code(999, 1), 0xC790863)
        self.assertEqual(track_address_code(1000, 0), 0x2C8007D3)
        self.assertEqual(track_address_code(1014, 1), 0x2CA90543)

        self.assertEqual(track_address_code(999, 1) & (1 << 29), 0)
        self.assertEqual(track_address_code(1000, 0) & (1 << 29), 1 << 29)
        self.assertEqual(track_address_code(1000, 1) & (1 << 29), 1 << 29)

    def test_track_header_payloads_and_comb_words(self):
        payloads = track_header_payloads(0, 0)
        self.assertEqual(len(payloads), 4)
        self.assertEqual(payloads, (
            0xF040000FFF00, 0x7E0, 0x100003FFFFFF, MASK48))
        self.assertEqual(track_header_payloads(1014, 1), (
            0xF06CA9054300, 0x7E0, 0x1B2A4150FFFF, MASK48))

        self.assertEqual(track_header_words(0, 0), (
            0x21310842148C6, 0x2010842000042,
            0x31339CE739CE7, 0x1FFFFFFFFFFF))
        self.assertEqual(len(track_header_words(1014, 1)), 4)

    def test_comb_bit_mapping(self):
        self.assertEqual(comb_encode(0), 0)
        self.assertEqual(comb_encode(1 << 0), 1)
        self.assertEqual(comb_encode(1 << 1), 1 << 5)
        self.assertEqual(comb_encode(1 << 9), 1 << 1)
        self.assertEqual(comb_encode(1 << 44), 1 << 44)
        self.assertEqual(comb_encode(1 << 45), 0)
        self.assertEqual(comb_encode(1 << 47), 0)
        self.assertEqual(
            comb_encode(0x7E0),
            (1 << 1) | (1 << 6) | (1 << 25) | (1 << 30)
            | (1 << 35) | (1 << 40))

    def test_header_service_addresses_and_zone_bounds(self):
        self.assertEqual(header_service_address(0, 0), 24)
        self.assertEqual(header_service_address(0, 1), 28)
        self.assertEqual(header_service_address(1, 0), 32)
        self.assertEqual(header_service_address(1, 1), 36)

        for bad_channel in (-1, 2, 0.0, True):
            with self.assertRaises(DiskFormatError):
                header_service_address(bad_channel, 0)
        for bad_half in (-1, 2, 0.0, True):
            with self.assertRaises(DiskFormatError):
                header_service_address(0, bad_half)
        for bad_zone in (-1, FORMATTED_ZONES, 0.0, True):
            with self.assertRaises(DiskFormatError):
                track_header_words(bad_zone, 0)
        for bad_half in (-1, 2, 0.0, True):
            with self.assertRaises(DiskFormatError):
                track_header_words(0, bad_half)

    def test_determinism_and_snapshot_isolation(self):
        first = build_scratch_image(DEFAULT_VOLUME)
        second = build_scratch_image(DEFAULT_VOLUME)
        self.assertEqual(first, second)
        self.assertIsNot(first, second)
        self.assertEqual(track_header_words(37, 1),
                         track_header_words(37, 1))

        formatter = DiskFormatter()
        made = formatter.create_scratch(2)
        self.assertEqual(made, self.image)
        made[zone_offset(0)] ^= 1
        self.assertEqual(formatter.snapshot(2)[0], self.image[0])
        self.assertIsNot(formatter.snapshot(2), formatter.snapshot(2))

    def test_unknown_units_and_uncreated_slots(self):
        formatter = DiskFormatter()
        for bad_unit in (-1, DISK_UNITS, 1.0, True):
            with self.assertRaises(DiskFormatError):
                formatter.create_scratch(bad_unit)
        with self.assertRaises(DiskFormatError):
            formatter.snapshot(0)
        with self.assertRaises(DiskFormatError):
            formatter.zone_words(0, 0)

        formatter.create_scratch(DISK_UNITS - 1)
        self.assertEqual(len(formatter.snapshot(DISK_UNITS - 1)),
                         IMAGE_WORDS)
        self.assertEqual(len(formatter.zone_words(DISK_UNITS - 1, 1014)),
                         ZONE_WORDS)
        with self.assertRaises(DiskFormatError):
            formatter.zone_words(DISK_UNITS - 1, FORMATTED_ZONES)

    def test_simh_decode_tags_and_control_classes(self):
        def slot(payload, tag):
            return ((tag << 48) | payload).to_bytes(8, "little")

        command_slots = slot(0, 1) * ZONE_WORDS
        decoded = decode_simh_image(command_slots)
        self.assertEqual(len(decoded), ZONE_WORDS)
        self.assertEqual(set(decoded), {form_command_word(0)})

        number_slots = slot(0, 2) * ZONE_WORDS
        decoded = decode_simh_image(number_slots)
        self.assertEqual(len(decoded), ZONE_WORDS)
        self.assertEqual(set(decoded), {form_number_word(0)})

        payload = 0x123456789ABC
        mixed = slot(payload, 1) + slot(payload, 2)
        mixed += slot(0, 1) * (ZONE_WORDS - 2)
        decoded = decode_simh_image(mixed)
        self.assertEqual(decoded[:2], [
            form_command_word(payload), form_number_word(payload)])

    def test_simh_decode_errors(self):
        def slot(payload, tag):
            return ((tag << 48) | payload).to_bytes(8, "little")

        for bad_data in (
                b"", b"\x00" * 8, b"\x00" * (SIMH_ZONE_BYTES - 8),
                b"\x00" * (SIMH_ZONE_BYTES + 8),
                slot(0, 1) * (ZONE_WORDS + 1)):
            with self.assertRaises(DiskFormatError):
                decode_simh_image(bad_data)

        with self.assertRaises(DiskFormatError) as caught:
            decode_simh_image(slot(0, 0) * ZONE_WORDS)
        self.assertIn("word 0", str(caught.exception))
        with self.assertRaises(DiskFormatError):
            decode_simh_image(slot(0, 3) * ZONE_WORDS)
        with self.assertRaises(TypeError):
            decode_simh_image([0] * ZONE_WORDS)

    def test_simh_encode_tags_roundtrip_and_errors(self):
        zone = build_scratch_zone(7, 3000)
        encoded = encode_simh_image(zone)
        self.assertEqual(len(encoded), SIMH_ZONE_BYTES)
        self.assertEqual(decode_simh_image(encoded), zone)
        self.assertTrue(all(simh_tag(word) == 2 for word in zone))

        first = int.from_bytes(encoded[:8], "little")
        self.assertEqual(first >> 48, 2)
        self.assertEqual(first & MASK48, zone[0] & MASK48)
        last = int.from_bytes(encoded[-8:], "little")
        self.assertEqual(last >> 48, 2)

        self.assertEqual(simh_tag(form_command_word(0)), 1)
        self.assertEqual(simh_tag(form_number_word(0)), 2)
        for bad_word in (0, 3 << 48, 1 << 50, -1, True, 0.0):
            with self.assertRaises(DiskFormatError):
                simh_tag(bad_word)

        with self.assertRaises(DiskFormatError):
            encode_simh_image([])
        with self.assertRaises(DiskFormatError):
            encode_simh_image([form_number_word(0)] * (ZONE_WORDS - 1))
        with self.assertRaises(DiskFormatError):
            encode_simh_image([0] * ZONE_WORDS)
        with self.assertRaises(DiskFormatError):
            encode_simh_image([1 << 50] * ZONE_WORDS)
        with self.assertRaises(TypeError):
            encode_simh_image("not words")

    def test_report_assumptions_and_unmodelled(self):
        report = self.formatter.report()
        self.assertIn("geometry", report)
        self.assertIn("assumptions", report)
        self.assertIn("unmodelled", report)
        self.assertIn("source_backed", report)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertTrue(report["source_backed"])
        self.assertEqual(report["format"]["volume"], DEFAULT_VOLUME)
        self.assertEqual(report["format"]["volume_range"],
                         [VOLUME_MIN, VOLUME_MAX])
        self.assertEqual(int(report["format"]["key_payload"], 16),
                         volume_key(DEFAULT_VOLUME))
        self.assertEqual(int(report["format"]["key_word"], 16),
                         form_number_word(volume_key(DEFAULT_VOLUME)))
        self.assertFalse(report["format"]["track_header_stored_in_image"])
        self.assertEqual(report["created_units"], [0])


if __name__ == "__main__":
    unittest.main()
