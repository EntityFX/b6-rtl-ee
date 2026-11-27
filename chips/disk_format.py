"""Logical host-side formatting of the selected KMD/DISPAK disk image.

Source contract: `Besm6.Runtime/Devices/SupervisorIoController.cs` constants
(`ZoneWords = 1032`, `FormattedDiskZones = 1015`) and
`SupervisorIoController.Exchange.cs` (`CreateScratchDisk`, `AttachSimhDiskImage`,
`ReadTrackHeader`, zone geometry). The module is a value/structure formatter
only: it builds 50-bit words for an attached image and computes the four
comb-encoded track-header words. It does not perform an exchange, drive
`uvu_transfer`, or participate in the S7 boot path.

Control bits are recomputed from the payload exactly as
`MemoryWord50.Form(data, invertLeft, invertRight)` does in the C# reference.
The resulting values are suitable inputs for `uvu_transfer.attach_disk`, but
this module does not import or replace that engine.

Uncertainty boundaries:

* The C# host formatter is the selected reference, not a hardware passport.
  In particular, 1015 zones is the pinned `DISK_TOTBLK 01767` configuration.
* Track headers are computed on read. They are **not** stored in the scratch
  image; `CreateScratchDisk` only writes the per-zone service words.
* SIMH slots use little-endian 64-bit words with semantic tags 1 (command) and
  2 (number), as in the C# adapter. Tag 1/2 are not physical parity or a
  historical disk-format specification. Mixed control bits are rejected.
* No nanosecond timing, rotation, seek, RAS/CAS, refresh, media defects, ECC,
  guest FORMAT, filesystem semantics or real-media layout is modelled.
"""
from __future__ import annotations

MASK48 = (1 << 48) - 1
MASK50 = (1 << 50) - 1

ZONE_WORDS = 1032
SERVICE_WORDS = 8
DATA_WORDS = 1024
FORMATTED_ZONES = 1015  # DISK_TOTBLK 01767 in the pinned C#/SIMH configuration.
DISK_UNITS = 16

IMAGE_WORDS = FORMATTED_ZONES * ZONE_WORDS
IMAGE_BYTES = IMAGE_WORDS * 8
SIMH_ZONE_BYTES = ZONE_WORDS * 8

DEFAULT_VOLUME = 2052
VOLUME_MIN = 2048
VOLUME_MAX = 4095
KEY_PREFIX = 0x5F1C7

TRACK_HEADER_WORDS = 4
HEADER_SERVICE_BASE = (24, 32)  # Channel 3 / channel 4 in ReadTrackHeader.


class DiskFormatError(ValueError):
    """Unknown or invalid unit, zone, volume, word or SIMH slot."""


def _require_int(name, value, minimum, maximum):
    if type(value) is not int:
        raise DiskFormatError(f"{name} must be an int")
    if not minimum <= value <= maximum:
        raise DiskFormatError(f"{name} out of range: {value}")
    return value


def _require_payload(value):
    if type(value) is not int or not 0 <= value <= MASK48:
        raise DiskFormatError("word payload must fit 48 bits")
    return value


def _check_volume(volume):
    return _require_int("volume", volume, VOLUME_MIN, VOLUME_MAX)


def _check_unit(unit):
    return _require_int("disk unit", unit, 0, DISK_UNITS - 1)


def _check_zone(zone):
    return _require_int("zone", zone, 0, FORMATTED_ZONES - 1)


def _check_half(half):
    return _require_int("half", half, 0, 1)


def form_word(payload, invert_left, invert_right):
    """Mirror `MemoryWord50.Form`: derive the two control bits from parity.

    `invert_left`/`invert_right` select command-like (False, False) or
    number-like (True, True) control classes. The bits are stored at 49/48.
    """
    payload = _require_payload(payload)
    if type(invert_left) is not bool or type(invert_right) is not bool:
        raise DiskFormatError("control inversions must be bool")
    left = (payload >> 24).bit_count() & 1
    right = 1 ^ ((payload & 0xFFFFFF).bit_count() & 1)
    if invert_left:
        left ^= 1
    if invert_right:
        right ^= 1
    return payload | (left << 49) | (right << 48)


def form_number_word(payload):
    """Control class used by `CreateScratchDisk` and `ReadTrackHeader`."""
    return form_word(payload, True, True)


def form_command_word(payload):
    """Command-like control class, as tag 1 in the SIMH adapter."""
    return form_word(payload, False, False)


def volume_key(volume):
    """48-bit volume/key payload: `(0x5F1C7 << 24) | (volume << 12)`."""
    volume = _check_volume(volume)
    return (KEY_PREFIX << 24) | (volume << 12)


def zone_offset(zone):
    """First word of a zone inside the full scratch image."""
    return _check_zone(zone) * ZONE_WORDS


def service_offset(zone, half):
    """First service word for one half: zone base plus 0 or 4."""
    return zone_offset(zone) + _check_half(half) * 4


def absolute_head(zone, half):
    """Absolute head number used by `ReadTrackHeader`: zone * 2 + half."""
    return _check_zone(zone) * 2 + _check_half(half)


def header_service_address(channel, half):
    """Memory service address for the four header words (24/28, 32/36)."""
    channel = _require_int("channel", channel, 0, 1)
    return HEADER_SERVICE_BASE[channel] + _check_half(half) * 4


def track_address_code(zone, half):
    """Address code including the zone >= 1000 flag and `~a & 4095` check.

    The XOR-fold loop and the final complement follow the pinned C#
    `ReadTrackHeader`; the low twelve bits are a check field, not data.
    """
    absolute = absolute_head(zone, half)
    address_code = ((absolute // 10) << 20) | ((absolute % 10) << 16)
    if zone >= 1000:
        address_code |= 1 << 29
    a = address_code >> 12
    b = address_code >> 24
    while b:
        carry = a & b
        a ^= b
        b = carry >> 1
    return address_code | (~a & 4095)


def track_header_payloads(zone, half):
    """Four 48-bit pre-comb header payloads for one absolute head."""
    address_code = track_address_code(zone, half)
    return (
        0xF04000000000 | (address_code << 8),
        0x7E0,
        0x100000003FFF | (address_code << 14),
        MASK48,
    )


def comb_encode(value):
    """Transpose 5 columns x 9 rows from 45 payload bits to 45 comb bits.

    Bit `column * 9 + row` becomes bit `column + row * 5`. Bits 45..47 are
    outside the C# loop and are ignored. The result always fits 45 bits.
    """
    value = _require_payload(value)
    comb = 0
    for column in range(5):
        for row in range(9):
            comb |= ((value >> (column * 9 + row)) & 1) << (column + row * 5)
    return comb


def track_header_words(zone, half):
    """The four 50-bit comb-encoded words returned by a header read."""
    return tuple(form_number_word(comb_encode(value))
                 for value in track_header_payloads(zone, half))


def _fill_zone(words, offset, zone, key_word, blank_word):
    words[offset] = form_number_word((2 * zone) << 36)
    words[offset + 1] = key_word
    words[offset + 2] = blank_word
    words[offset + 3] = blank_word
    words[offset + 4] = form_number_word((2 * zone + 1) << 36)
    words[offset + 5] = key_word
    words[offset + 6] = blank_word
    words[offset + 7] = blank_word


def build_scratch_zone(zone, volume=DEFAULT_VOLUME):
    """One 1032-word zone with the C# service layout (data words blank)."""
    zone = _check_zone(zone)
    volume = _check_volume(volume)
    blank_word = form_number_word(0)
    words = [blank_word] * ZONE_WORDS
    _fill_zone(words, 0, zone, form_number_word(volume_key(volume)),
               blank_word)
    return words


def build_scratch_image(volume=DEFAULT_VOLUME):
    """Full 1015-zone, 1047480-word scratch image, as `CreateScratchDisk`."""
    volume = _check_volume(volume)
    blank_word = form_number_word(0)
    key_word = form_number_word(volume_key(volume))
    words = [blank_word] * IMAGE_WORDS
    for zone in range(FORMATTED_ZONES):
        _fill_zone(words, zone * ZONE_WORDS, zone, key_word, blank_word)
    return words


def simh_tag(word):
    """Return 1 or 2 for a 50-bit word, or raise for mixed/bad control bits.

    Tag 1 is the command-like class and tag 2 the number-like class used by
    the C# `AttachSimhDiskImage`; this is an adapter convention, not a
    physical parity or a historical passport.
    """
    if type(word) is not int or not 0 <= word <= MASK50:
        raise DiskFormatError("media word must fit 50 bits")
    payload = word & MASK48
    if word == form_command_word(payload):
        return 1
    if word == form_number_word(payload):
        return 2
    raise DiskFormatError(
        "word control bits match neither SIMH tag 1 nor tag 2")


def encode_simh_image(words):
    """Encode 50-bit words as little-endian 64-bit slots with tags 1/2.

    The tag is derived from the word's actual control class and checked
    explicitly. Mixed control bits, non-50-bit words and non-whole-zone
    lengths are errors rather than guesses.
    """
    if not isinstance(words, (list, tuple)):
        raise TypeError("SIMH image words must be a list or tuple")
    if not words or len(words) % ZONE_WORDS:
        raise DiskFormatError("SIMH image must consist of full 1032-word zones")
    output = bytearray(len(words) * 8)
    for index, word in enumerate(words):
        tag = simh_tag(word)
        slot = (tag << 48) | (word & MASK48)
        output[index * 8:(index + 1) * 8] = slot.to_bytes(8, "little")
    return bytes(output)


def decode_simh_image(data):
    """Decode little-endian 64-bit SIMH slots with explicit tag checking.

    Only tags 1 and 2 are accepted. The 48-bit payload is re-formed into a
    50-bit word with the same control-class rule as `AttachSimhDiskImage`;
    invalid tags, bad lengths and non-byte input are rejected.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError("SIMH image must be a bytes-like object")
    data = bytes(data)
    if not data or len(data) % SIMH_ZONE_BYTES:
        raise DiskFormatError(
            "SIMH image must consist of full 8256-byte zones")
    words = []
    for index in range(len(data) // 8):
        value = int.from_bytes(data[index * 8:(index + 1) * 8], "little")
        tag = value >> 48
        if tag not in (1, 2):
            raise DiskFormatError(
                f"Unsupported SIMH tag {tag} at word {index}")
        words.append(form_word(value & MASK48, tag == 2, tag == 2))
    return words


class DiskFormatter:
    """Owns up to sixteen formatted scratch images (units 0..15).

    The class stores values only. It does not attach media to
    `UvuTransferEngine`, start an exchange, or claim a real device state.
    """

    def __init__(self, volume=DEFAULT_VOLUME):
        self.volume = _check_volume(volume)
        self._images = [None] * DISK_UNITS

    def _image(self, unit):
        unit = _check_unit(unit)
        image = self._images[unit]
        if image is None:
            raise DiskFormatError(f"disk unit {unit} has no scratch image")
        return image

    def create_scratch(self, unit, volume=None):
        """Create and store one full scratch image; return a copy."""
        unit = _check_unit(unit)
        selected = self.volume if volume is None else _check_volume(volume)
        image = build_scratch_image(selected)
        self._images[unit] = image
        return list(image)

    def snapshot(self, unit):
        """Return a copy of a formatted image, like `SnapshotDisk`."""
        return list(self._image(unit))

    def zone_words(self, unit, zone):
        """Return a copy of one 1032-word zone from a formatted image."""
        offset = zone_offset(zone)
        return list(self._image(unit)[offset:offset + ZONE_WORDS])

    def track_header(self, zone, half):
        """Return the four computed header words for an absolute head."""
        return track_header_words(zone, half)

    def report(self):
        key = volume_key(self.volume)
        created = [unit for unit, image in enumerate(self._images)
                   if image is not None]
        return {
            "scope": ("logical host-side disk formatting values; no exchange "
                      "engine, no S7 wiring, no real media"),
            "geometry": {
                "units": DISK_UNITS,
                "formatted_zones": FORMATTED_ZONES,
                "formatted_zones_octal": "01767",
                "zone_words": ZONE_WORDS,
                "service_words": SERVICE_WORDS,
                "data_words": DATA_WORDS,
                "word_bits": 50,
                "image_words": IMAGE_WORDS,
                "simh_slot_bytes": 8,
                "simh_image_bytes": IMAGE_BYTES,
                "track_header_words": TRACK_HEADER_WORDS,
                "header_service_addresses": {
                    "channel0": [24, 28],
                    "channel1": [32, 36],
                },
            },
            "format": {
                "volume": self.volume,
                "volume_range": [VOLUME_MIN, VOLUME_MAX],
                "key_payload": f"0x{key:012x}",
                "key_word": f"0x{form_number_word(key):013x}",
                "blank_word": f"0x{form_number_word(0):013x}",
                "service_layout": [
                    "half0 address (2*zone << 36)",
                    "half0 key",
                    "blank",
                    "blank",
                    "half1 address ((2*zone+1) << 36)",
                    "half1 key",
                    "blank",
                    "blank",
                ],
                "track_header_stored_in_image": False,
            },
            "created_units": created,
            "source_backed": [
                "ZoneWords=1032, FormattedDiskZones=1015 (DISK_TOTBLK 01767)",
                "CreateScratchDisk service words, key composition and volume range",
                "absoluteHead=zone*2+half, address code and ~a & 4095 check",
                "zone>=1000 address-code flag",
                "5x9 comb transposition and the four header payload constants",
                "header service addresses 24/28 (channel 3) and 32/36 (channel 4)",
                "SIMH little-endian 64-bit slots, tags 1/2 and tag==2 control class",
            ],
            "assumptions": [
                "The pinned C# host formatter is the reference, not a hardware passport.",
                "1015 zones and 1032 words are the selected KMD configuration, not universal geometry.",
                "Track headers are generated per read; the scratch image stores only service words.",
                "SIMH tags 1/2 are C# adapter semantic classes, not parity or a historical format passport.",
                "The volume/key values are formatter inputs, not decoded guest filesystem metadata.",
            ],
            "unmodelled": [
                "guest FORMAT, filesystem structure and metadata",
                "nanosecond timing, rotation, seek, head settling and media defects",
                "RAS/CAS, refresh, physical 50-bit control-bit provenance and ECC",
                "real controller wiring, S7 boot integration and exchange scheduling",
                "uvu_transfer replacement or driving; its engine is not imported here",
            ],
        }
