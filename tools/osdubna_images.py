#!/usr/bin/env python3
"""Инструмент образов OS Dubna (только стандартная библиотека Python).

Поддерживает два формата SIMH/BESM-6:

* барабан (``dubdrum1.bin``/``dubdrum2.bin``): 256 зон;
* диск (``disk9.bin``/``disk11.bin``): 1024 зоны, 4 физических предблока.

Зона: 8 служебных слов (64 байта) + 1024 слова данных по 8 байт little-endian.
48-битное значение слова лежит в младших разрядах; выше — теги/чётность.

Примеры::

    python tools/osdubna_images.py info dubdrum2.bin
    python tools/osdubna_images.py zones disk9.bin --start 0o0 --count 0o10
    python tools/osdubna_images.py export-hex dubdrum2.bin \\
        --preset dd-drum25 --out dd-drum25.hex
    python tools/osdubna_images.py boot-extract --out artifacts/osdubna-l1
    python tools/osdubna_images.py verify --json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Sequence

WORD_BYTES = 8
HEADER_WORDS = 8
DATA_WORDS = 1024
ZONE_WORDS = HEADER_WORDS + DATA_WORDS          # 1032
ZONE_BYTES = ZONE_WORDS * WORD_BYTES            # 8256
MASK48 = (1 << 48) - 1
MASK45 = (1 << 45) - 1

DRUM_ZONES = 256
DISK_ZONES = 1024
DISK_PREBLOCKS = 4

# OS Dubna нумерует свои барабаны 20..27; в образе это 8 областей по 32 зоны.
DRUM_FIRST = 20
DRUM_LAST = 27
DRUM_ZONES_PER_BANK = 32
DD_DRUM = 25
DD_FILE_ZONE = (DD_DRUM - DRUM_FIRST) * DRUM_ZONES_PER_BANK  # 160 = 0o240

MS_DRUM21_ZONE0 = 0
MS_DRUM22_ZONE0 = 0o40           # 32
MS_ZONE_COUNT = 0o100            # 64 зоны 0..0o77
MS_MONITOR_PAGE_ZONE = 0o35      # 29: копия страницы 0 памяти

DISK11_REEL_ZONES = 0o650        # 424 зоны в каждом срезе
DISK11_REEL_BASE = {"12": 4, "37": 428}

DEFAULT_IMAGE_DIR = Path(
    os.environ.get("OSDUBNA_IMAGES", r"C:\projects\os-dubna\BUILD\data\base")
)

# Библиотеки на 12/LIBRAR и 37/LIBRAR (Monsys9_Tape.md, таблица библиотек).
# Номера зон — восьмеричные, как в документации.
LIBRARY_ZONES: dict[int, tuple[str, int]] = {
    1: ("12", 0o0),
    12: ("12", 0o375),
    27: ("12", 0o600),
    25: ("12", 0o640),
    2: ("37", 0o0),
    3: ("37", 0o340),
    5: ("37", 0o545),
    6: ("37", 0o650),
    7: ("37", 0o1061),
    10: ("37", 0o1220),
    11: ("37", 0o1370),
}


class ImageError(ValueError):
    """Ошибка формата/диапазона образа."""


def parse_number(text: str) -> int:
    """Число в восьмеричном виде по умолчанию (как в документации OS Dubna).

    Принимает ``0o777``, ``0x1FF``, ``0d511``; голое число считается
    восьмеричным.
    """
    value = text.strip().replace("_", "")
    try:
        if value.lower().startswith("0o"):
            return int(value[2:], 8)
        if value.lower().startswith("0x"):
            return int(value[2:], 16)
        if value.lower().startswith("0d"):
            return int(value[2:], 10)
        return int(value, 8)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"не число: {text!r} (по умолчанию восьмеричное; используйте 0d для десятичного)"
        ) from exc


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_hex(path.read_bytes())


@dataclass(frozen=True)
class Zone:
    index: int
    header_raw: tuple[int, ...]
    data_raw: tuple[int, ...]

    @property
    def header(self) -> tuple[int, ...]:
        return tuple(word & MASK48 for word in self.header_raw)

    @property
    def words(self) -> tuple[int, ...]:
        return tuple(word & MASK48 for word in self.data_raw)

    @property
    def nonzero_words(self) -> int:
        return sum(1 for word in self.words if word)


class ZoneImage:
    """Образ барабана или диска SIMH/BESM-6."""

    def __init__(self, path: str | os.PathLike[str], kind: str | None = None):
        self.path = Path(path)
        try:
            self.data = self.path.read_bytes()
        except OSError as exc:
            raise ImageError(f"{self.path}: не удалось прочитать: {exc}") from exc
        self.sha256 = sha256_hex(self.data)
        size = len(self.data)
        if size == 0 or size % ZONE_BYTES:
            raise ImageError(
                f"{self.path}: размер {size} не кратен размеру зоны {ZONE_BYTES}"
            )
        self.zone_count = size // ZONE_BYTES
        if kind is None:
            kind = detect_kind(size)
        if kind not in ("drum", "disk"):
            raise ImageError(f"{self.path}: неизвестный тип образа {kind!r}")
        self.kind = kind

    def require_geometry(self) -> None:
        expected = DRUM_ZONES if self.kind == "drum" else DISK_ZONES
        if self.zone_count != expected:
            raise ImageError(
                f"{self.path}: {self.zone_count} зон, ожидалось {expected} "
                f"для {self.kind}"
            )

    def zone(self, index: int) -> Zone:
        if not 0 <= index < self.zone_count:
            raise ImageError(
                f"{self.path}: зона {index} вне диапазона 0..{self.zone_count - 1}"
            )
        offset = index * ZONE_BYTES
        header = struct.unpack_from(f"<{HEADER_WORDS}Q", self.data, offset)
        data = struct.unpack_from(
            f"<{DATA_WORDS}Q", self.data, offset + HEADER_WORDS * WORD_BYTES
        )
        return Zone(index, header, data)

    def iter_zones(self, start: int = 0, count: int | None = None) -> Iterator[Zone]:
        if count is None:
            count = self.zone_count - start
        if start < 0 or count < 0 or start + count > self.zone_count:
            raise ImageError(
                f"{self.path}: диапазон зон {start}..{start + count - 1} "
                f"вне 0..{self.zone_count - 1}"
            )
        for index in range(start, start + count):
            yield self.zone(index)

    def data_words(self, start: int, count: int) -> list[int]:
        words: list[int] = []
        for zone in self.iter_zones(start, count):
            words.extend(word & MASK48 for word in zone.data_raw)
        return words

    def nonzero_zones(self) -> list[int]:
        result: list[int] = []
        for zone in self.iter_zones():
            if any(word & MASK48 for word in zone.data_raw):
                result.append(zone.index)
        return result


def detect_kind(size: int) -> str:
    if size == DRUM_ZONES * ZONE_BYTES:
        return "drum"
    if size == DISK_ZONES * ZONE_BYTES:
        return "disk"
    raise ImageError(
        f"размер {size} не совпадает ни с барабаном "
        f"({DRUM_ZONES}×{ZONE_BYTES}), ни с диском ({DISK_ZONES}×{ZONE_BYTES})"
    )


def drum_zone_base(drum: int) -> int:
    """Начальная зона файла для логического барабана OS Dubna 20..27."""
    if not DRUM_FIRST <= drum <= DRUM_LAST:
        raise ImageError(f"барабан {drum} вне диапазона {DRUM_FIRST}..{DRUM_LAST}")
    return (drum - DRUM_FIRST) * DRUM_ZONES_PER_BANK


def disk_logical_to_physical(logical: int) -> int:
    """Логическая зона диска SIMH -> физическая зона файла (+4 предблока)."""
    if logical < 0:
        raise ImageError(f"логическая зона {logical} отрицательна")
    return logical + DISK_PREBLOCKS


def disk11_physical(reel: str, offset: int) -> int:
    if reel not in DISK11_REEL_BASE:
        raise ImageError(f"неизвестный срез disk11: {reel!r}")
    if not 0 <= offset < DISK11_REEL_ZONES:
        raise ImageError(
            f"смещение {offset} вне среза {reel} (0..{DISK11_REEL_ZONES - 1})"
        )
    return DISK11_REEL_BASE[reel] + offset


# --- Служебные слова диска -------------------------------------------------
#
# SIMH besm6_disk.c/defs.h: каждая дорожка (половина зоны) имеет 4 служебных
# слова, закодированных «гребёнкой» collect() и дополненных чётностью в битах
# 49-48.  Здесь реализован только 45-битный гребень (как в исходнике).

def collect(value: int) -> int:
    """Кодирование «гребёнкой» (SIMH besm6_disk.c: collect)."""
    result = 0
    for i in range(5):
        for j in range(9):
            if value & (1 << (i * 9 + j)):
                result |= 1 << (i + j * 5)
    return result & MASK48


def spread(value: int) -> int:
    """Обратное к collect (SIMH besm6_disk.c: spread)."""
    result = 0
    for i in range(5):
        for j in range(9):
            if value & (1 << (i + j * 5)):
                result |= 1 << (i * 9 + j)
    return result & MASK48


@dataclass(frozen=True)
class TrackHeader:
    valid: bool
    reason: str = ""
    cylinder: int | None = None
    head: int | None = None
    zone: int | None = None
    track: int | None = None
    iaksa: int | None = None


def decode_track_header(raw_header: Sequence[int]) -> TrackHeader:
    """Разобрать 4 служебных слова дорожки диска SIMH (EC-5052, 7.25 МБ).

    Это формат, который строит ``disk_read_header`` в besm6_disk.c.
    В ``disk9.bin``/``disk11.bin`` служебные слова скопированы с ленты
    9/MONSYS, поэтому они *не* обязаны проходить эту проверку.
    """
    if len(raw_header) != 4:
        return TrackHeader(False, "нужно 4 служебных слова")
    decoded = [spread(word & MASK48) for word in raw_header]
    iaksa0 = (decoded[0] >> 8) & 0o3777777777
    iaksa2 = (decoded[2] >> 14) & 0o3777777777
    if (decoded[0] & 0o404000000000000) != 0o404000000000000:
        return TrackHeader(False, "нет адресного маркера")
    if (decoded[1] & MASK45) != 0o3740:
        return TrackHeader(False, "нет константы 03740")
    if (decoded[3] & MASK45) != MASK45:
        return TrackHeader(False, "нет хвоста из единиц")
    if iaksa0 != iaksa2:
        return TrackHeader(False, "адрес в словах 0 и 2 не совпадает")
    cylinder = (iaksa0 >> 20) & 0x3FF
    head = (iaksa0 >> 16) & 0xF
    track_index = cylinder * 10 + head
    zone = track_index >> 1
    track = track_index & 1
    return TrackHeader(True, "", cylinder, head, zone, track, iaksa0)


# --- Пресеты ---------------------------------------------------------------

@dataclass(frozen=True)
class Preset:
    name: str
    kind: str
    space: str          # physical | logical | lib12 | lib37
    start: int
    count: int
    description: str
    drum: int | None = None


def _build_presets() -> dict[str, Preset]:
    presets: dict[str, Preset] = {
        "dd-drum25": Preset(
            "dd-drum25", "drum", "physical", DD_FILE_ZONE, 35,
            "ДД с барабана 25, зоны 0-34 (35 зон; основной вариант)", DD_DRUM),
        "dd-drum25-32": Preset(
            "dd-drum25-32", "drum", "physical", DD_FILE_ZONE, 32,
            "ДД с барабана 25, зоны 0-31 (32 зоны; альтернатива)", DD_DRUM),
        "ms-drum21": Preset(
            "ms-drum21", "disk", "logical", MS_DRUM21_ZONE0, 32,
            "МС, барабан 21: зоны 0-0o37", 21),
        "ms-drum22": Preset(
            "ms-drum22", "disk", "logical", MS_DRUM22_ZONE0, 32,
            "МС, барабан 22: зоны 0o40-0o77", 22),
        "ms-monsys": Preset(
            "ms-monsys", "disk", "logical", 0, MS_ZONE_COUNT,
            "МС целиком: 9/MONSYS зоны 0-0o77", None),
        "ms-lib22": Preset(
            "ms-lib22", "disk", "logical", 0o172, 0o46,
            "Библиотека 22/24 на 9/MONSYS", None),
        "ms-lib21": Preset(
            "ms-lib21", "disk", "logical", 0o240, 0o60,
            "Библиотека 21 на 9/MONSYS", None),
        "ms-lib23": Preset(
            "ms-lib23", "disk", "logical", 0o320, 0o60,
            "Библиотека 23 на 9/MONSYS", None),
    }

    by_reel: dict[str, list[tuple[int, int]]] = {"12": [], "37": []}
    for library, (reel, start) in LIBRARY_ZONES.items():
        by_reel[reel].append((library, start))
    for reel, items in by_reel.items():
        items.sort(key=lambda item: (item[1], item[0]))
        for index, (library, start) in enumerate(items):
            if start >= DISK11_REEL_ZONES:
                continue
            end = (items[index + 1][1] if index + 1 < len(items)
                   else DISK11_REEL_ZONES)
            end = min(end, DISK11_REEL_ZONES)
            if end <= start:
                continue
            presets[f"disk11-lib{library}"] = Preset(
                f"disk11-lib{library}", "disk", f"lib{reel}", start, end - start,
                f"Библиотека {library} на {reel}/LIBRAR "
                f"(зоны 0o{start:o}-0o{end - 1:o}; "
                f"конец — по следующей библиотеке)",
                None)
    return presets


PRESETS = _build_presets()


def resolve_start(image: ZoneImage, preset: Preset) -> int:
    if preset.space == "physical":
        return preset.start
    if preset.space == "logical":
        return disk_logical_to_physical(preset.start)
    if preset.space in ("lib12", "lib37"):
        if preset.start >= DISK11_REEL_ZONES:
            raise ImageError(
                f"{preset.name}: зона {preset.start} не входит в срез "
                f"{preset.space[-2:]}"
            )
        return disk11_physical(preset.space[-2:], preset.start)
    raise ImageError(f"{preset.name}: неизвестное пространство {preset.space!r}")


# --- HEX -------------------------------------------------------------------

def format_hex(words: Iterable[int], base: int = 0) -> str:
    """Формат $readmemh: строка @адрес и 12 шестнадцатеричных цифр на слово."""
    lines = [f"@{base:06X}"]
    lines.extend(f"{word & MASK48:012X}" for word in words)
    return "\n".join(lines) + "\n"


def write_hex(path: Path, words: Iterable[int], base: int = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="ascii", newline="\n") as stream:
        stream.write(format_hex(words, base))


def parse_hex_text(text: str) -> tuple[int, list[int]]:
    """Прочитать простой $readmemh (для тестов и проверки артефактов)."""
    base = 0
    words: list[int] = []
    for line_number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith(("//", "#")):
            continue
        if line.startswith("@"):
            base = int(line[1:], 16)
            continue
        try:
            words.append(int(line, 16) & MASK48)
        except ValueError as exc:
            raise ImageError(f"строка {line_number}: не HEX-слово {line!r}") from exc
    return base, words


# --- Инспекция -------------------------------------------------------------

def image_info(image: ZoneImage) -> dict:
    nonzero = image.nonzero_zones()
    return {
        "path": str(image.path.resolve()),
        "kind": image.kind,
        "bytes": len(image.data),
        "sha256": image.sha256,
        "zones": image.zone_count,
        "header_words": HEADER_WORDS,
        "data_words_per_zone": DATA_WORDS,
        "zone_bytes": ZONE_BYTES,
        "nonzero_zones": len(nonzero),
        "first_nonzero_zone": nonzero[0] if nonzero else None,
        "last_nonzero_zone": nonzero[-1] if nonzero else None,
    }


def print_info(image: ZoneImage) -> None:
    info = image_info(image)
    print(f"файл:            {info['path']}")
    print(f"тип:             {info['kind']}")
    print(f"размер:          {info['bytes']} байт ({info['zones']} зон)")
    print(f"зона:            {info['header_words']} служ. слов + "
          f"{info['data_words_per_zone']} слов данных = {info['zone_bytes']} байт")
    print(f"SHA256:          {info['sha256']}")
    print(f"непустых зон:    {info['nonzero_zones']}")
    if info["first_nonzero_zone"] is not None:
        print(f"первая/последняя: {info['first_nonzero_zone']} / "
              f"{info['last_nonzero_zone']}")


def print_zones(image: ZoneImage, start: int, count: int) -> None:
    for zone in image.iter_zones(start, count):
        first = zone.words[0]
        print(f"{zone.index:04d} 0o{zone.index:o}  "
              f"hdr={zone.header[0] & 0xFFFFFFFFFFFF:012X}  "
              f"data_nz={zone.nonzero_words:4d}  first={first:012X}")


# --- Экспорт ---------------------------------------------------------------

def export_range(image: ZoneImage, physical_start: int, count: int,
                 out: Path, base: int = 0) -> dict:
    words = image.data_words(physical_start, count)
    write_hex(out, words, base)
    return {
        "file": str(out),
        "sha256": sha256_file(out),
        "words": len(words),
        "base": base,
        "format": "$readmemh 48-bit (12 hex digits)",
        "source_zone_start": physical_start,
        "source_zone_end": physical_start + count - 1,
        "source_zone_count": count,
    }


def preset_range(image: ZoneImage, preset: Preset) -> tuple[int, int]:
    start = resolve_start(image, preset)
    if start + preset.count > image.zone_count:
        raise ImageError(
            f"{preset.name}: диапазон {start}..{start + preset.count - 1} "
            f"выходит за {image.zone_count} зон образа"
        )
    return start, preset.count


# --- Проверка реальных образов ---------------------------------------------

def _check(name: str, fn) -> dict:
    try:
        ok, detail = fn()
    except Exception as exc:  # noqa: BLE001 - проверка должна вернуть отчёт
        return {"name": name, "ok": False, "detail": f"{type(exc).__name__}: {exc}"}
    return {"name": name, "ok": bool(ok), "detail": detail}


def verify_images(drum_path: Path, disk9_path: Path, disk11_path: Path,
                  dd_zones: int = 35) -> dict:
    checks: list[dict] = []
    sources: list[dict] = []

    drum = disk9 = disk11 = None

    def load(path: Path, kind: str, expected_zones: int) -> ZoneImage:
        image = ZoneImage(path, kind=kind)
        if image.zone_count != expected_zones:
            raise ImageError(
                f"{path}: {image.zone_count} зон, ожидалось {expected_zones}")
        sources.append({
            "path": str(path.resolve()),
            "kind": kind,
            "bytes": len(image.data),
            "zones": image.zone_count,
            "sha256": image.sha256,
        })
        return image

    checks.append(_check("drum-size", lambda: (
        load(drum_path, "drum", DRUM_ZONES).zone_count == DRUM_ZONES,
        f"{DRUM_ZONES} зон")))

    try:
        drum = ZoneImage(drum_path, kind="drum")
    except ImageError:
        drum = None

    def dd_checks() -> tuple[bool, str]:
        if drum is None:
            raise ImageError("барабан не загружен")
        base = drum_zone_base(DD_DRUM)
        if base != 0o240:
            return False, f"база барабана 25 = {base}, ожидалось 160 (0o240)"
        zones = [drum.zone(base + i) for i in range(dd_zones)]
        empty = [i for i, zone in enumerate(zones) if not zone.nonzero_words]
        if empty:
            return False, f"пустые зоны ДД: {empty}"
        first = zones[0]
        if not (first.header_raw[0] or first.data_raw[0]):
            return False, "зона 0 ДД пуста"
        if not any(first.header_raw):
            return False, "у зоны 0 ДД нет служебных слов"
        return True, (f"база файла 0o{base:o} ({base}), "
                      f"зон {dd_zones}, зона 0 непуста, служ. слова есть")

    checks.append(_check("drum-25-dd", dd_checks))

    def disk9_load() -> tuple[bool, str]:
        nonlocal disk9
        disk9 = load(disk9_path, "disk", DISK_ZONES)
        return True, f"{DISK_ZONES} зон"

    checks.append(_check("disk9-size", disk9_load))
    if disk9 is None:
        try:
            disk9 = ZoneImage(disk9_path, kind="disk")
        except ImageError:
            disk9 = None

    def ms_gap() -> tuple[bool, str]:
        if disk9 is None:
            raise ImageError("disk9 не загружен")
        physical = disk_logical_to_physical(0o34)
        zone = disk9.zone(physical)
        return (zone.nonzero_words == 0,
                f"логическая 0o34 -> физическая {physical}: "
                f"{zone.nonzero_words} непустых слов (ожидалось 0)")

    checks.append(_check("ms-free-gap-0o34", ms_gap))

    def monitor_page() -> tuple[bool, str]:
        if disk9 is None:
            raise ImageError("disk9 не загружен")
        physical = disk_logical_to_physical(MS_MONITOR_PAGE_ZONE)
        zone = disk9.zone(physical)
        first_raw = zone.data_raw[0]
        if not zone.nonzero_words:
            return False, f"страница монитора (0o35 -> {physical}) пуста"
        if first_raw >> 48 == 0:
            return False, f"первое слово страницы без тега: {first_raw:016X}"
        return True, (f"0o35 -> физическая {physical}, "
                      f"{zone.nonzero_words} непустых слов, "
                      f"первое {first_raw:016X}")

    checks.append(_check("ms-monitor-page", monitor_page))

    def ms_drums() -> tuple[bool, str]:
        if disk9 is None:
            raise ImageError("disk9 не загружен")
        ranges = [(0, 32, 21), (0o40, 32, 22)]
        details = []
        for start, count, drum_no in ranges:
            physical = disk_logical_to_physical(start)
            zones = [disk9.zone(physical + i) for i in range(count)]
            nonempty = sum(1 for zone in zones if zone.nonzero_words)
            details.append(f"МБ{drum_no}: {nonempty}/{count}")
            if nonempty < 30:
                return False, "; ".join(details)
        return True, "; ".join(details)

    checks.append(_check("ms-drums-21-22", ms_drums))

    def disk11_load() -> tuple[bool, str]:
        nonlocal disk11
        disk11 = load(disk11_path, "disk", DISK_ZONES)
        return True, f"{DISK_ZONES} зон"

    checks.append(_check("disk11-size", disk11_load))
    if disk11 is None:
        try:
            disk11 = ZoneImage(disk11_path, kind="disk")
        except ImageError:
            disk11 = None

    def disk11_reels() -> tuple[bool, str]:
        if disk11 is None:
            raise ImageError("disk11 не загружен")
        details = []
        for reel, base in DISK11_REEL_BASE.items():
            zone = disk11.zone(base)
            details.append(f"{reel}/LIBRAR@0: {zone.nonzero_words} сл.")
            if not zone.nonzero_words:
                return False, "; ".join(details)
        return True, "; ".join(details)

    checks.append(_check("disk11-reels", disk11_reels))

    def disk11_libraries() -> tuple[bool, str]:
        if disk11 is None:
            raise ImageError("disk11 не загружен")
        details = []
        for name, preset in PRESETS.items():
            if not name.startswith("disk11-lib"):
                continue
            start, count = preset_range(disk11, preset)
            zone = disk11.zone(start)
            details.append(f"{name}:0o{start:o}:{zone.nonzero_words}")
            if not zone.nonzero_words:
                return False, "; ".join(details)
        return True, ", ".join(details)

    checks.append(_check("disk11-library-starts", disk11_libraries))

    return {
        "ok": all(item["ok"] for item in checks),
        "checks": checks,
        "sources": sources,
        "dd_zones": dd_zones,
    }


# --- Загрузочный манифест L1 -------------------------------------------------

def boot_extract(drum_path: Path, disk_path: Path, out_dir: Path,
                 dd_zones: int = 35) -> dict:
    if dd_zones not in (32, 35):
        raise ImageError("dd_zones должен быть 32 или 35")
    drum = ZoneImage(drum_path, kind="drum")
    disk = ZoneImage(disk_path, kind="disk")
    drum.require_geometry()
    disk.require_geometry()

    dd_start = drum_zone_base(DD_DRUM)
    if dd_start + dd_zones > drum.zone_count:
        raise ImageError("образ барабана короче зон ДД")
    ms21_start = disk_logical_to_physical(MS_DRUM21_ZONE0)
    ms21_count = 32
    ms22_start = disk_logical_to_physical(MS_DRUM22_ZONE0)
    ms22_count = 32
    if ms22_start + ms22_count > disk.zone_count:
        raise ImageError("образ disk9 короче зон МС")

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    artifacts: list[dict] = []

    def add(role: str, source: ZoneImage, physical_start: int, count: int,
            filename: str, drum_no: int | None, logical_start: int | None,
            purpose: str) -> None:
        path = out_dir / filename
        item = export_range(source, physical_start, count, path, base=0)
        item.update({
            "role": role,
            "purpose": purpose,
            "drum": drum_no,
            "source": str(source.path.resolve()),
            "source_sha256": source.sha256,
            "source_zone_start": physical_start,
            "source_zone_end": physical_start + count - 1,
            "source_zone_count": count,
        })
        if logical_start is not None:
            item["logical_zone_start"] = logical_start
            item["logical_zone_end"] = logical_start + count - 1
        artifacts.append(item)

    add("dd-drum25", drum, dd_start, dd_zones, "dd-drum25.hex", DD_DRUM, 0,
        "Диспетчер ДД из барабана 25 (вход 1000, ПУЛЬТ 0140 1200)")
    add("ms-drum21", disk, ms21_start, ms21_count, "ms-drum21.hex", 21, 0,
        "Мониторная система, барабан 21 (9/MONSYS зоны 0-0o37)")
    add("ms-drum22", disk, ms22_start, ms22_count, "ms-drum22.hex", 22, 0o40,
        "Мониторная система, барабан 22 (9/MONSYS зоны 0o40-0o77)")

    manifest = {
        "schema": "osdubna-l1-boot-v1",
        "scope": "L1 console boot: DD drum 25 + Monitor System drums 21/22; "
                 "disk11 libraries are not required at L1",
        "boot": {
            "entry_decimal": 0o1000,
            "entry_octal": "1000",
            "pult_control_word_octal": "01401200",
            "pult_control_word_note": "0140 1200: page read, drum 25 (zone 0o240)",
            "drum": DD_DRUM,
            "drum_file_zone_octal": f"0o{dd_start:o}",
            "drum_file_zone_decimal": dd_start,
            "dd_zones": dd_zones,
            "dd_zones_alternative": 32 if dd_zones == 35 else 35,
            "dd_zone_open_question": "35 зон по Boot_Process.md; 32 зоны по "
                                     "записи 25/000-037 в newdd. Проверить на L1.",
        },
        "sources": [
            {
                "role": "drum-image",
                "path": str(drum.path.resolve()),
                "kind": "drum",
                "bytes": len(drum.data),
                "zones": drum.zone_count,
                "sha256": drum.sha256,
            },
            {
                "role": "disk9-image",
                "path": str(disk.path.resolve()),
                "kind": "disk",
                "bytes": len(disk.data),
                "zones": disk.zone_count,
                "sha256": disk.sha256,
            },
        ],
        "artifacts": artifacts,
        "notes": [
            "HEX содержит только 1024 слова данных зоны; 8 служебных слов "
            "не экспортируются.",
            "Значение слова — младшие 48 бит; теги/чётность отброшены.",
            "@base=0; для абсолютного банка барабана добавьте "
            "drum*32768 к адресу, для плотного диска — logical_zone*1024.",
            "disk9: физическая зона = логическая + 4 предблока.",
        ],
    }
    manifest_path = out_dir / "l1-boot-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest["manifestPath"] = str(manifest_path)
    return manifest


# --- CLI -------------------------------------------------------------------

def _add_image_kind(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--kind", choices=("auto", "drum", "disk"), default="auto",
                        help="тип образа (по умолчанию по размеру)")


def _open(path: Path, kind: str) -> ZoneImage:
    return ZoneImage(path, kind=None if kind == "auto" else kind)


def _cmd_info(args: argparse.Namespace) -> int:
    image = _open(Path(args.image), args.kind)
    if args.json:
        print(json.dumps(image_info(image), indent=2, sort_keys=True))
    else:
        print_info(image)
    return 0


def _cmd_zones(args: argparse.Namespace) -> int:
    image = _open(Path(args.image), args.kind)
    count = args.count
    if args.end is not None:
        if args.count is not None:
            raise ImageError("укажите --count или --end, не оба")
        count = args.end - args.start + 1
    if count is None:
        count = min(16, image.zone_count - args.start)
    print_zones(image, args.start, count)
    return 0


def _cmd_headers(args: argparse.Namespace) -> int:
    image = _open(Path(args.image), args.kind)
    zone = image.zone(args.zone)
    result = []
    for track in range(2):
        header = zone.header_raw[track * 4:(track + 1) * 4]
        decoded = decode_track_header(header)
        result.append({
            "track": track,
            "raw": [f"0x{word:016X}" for word in header],
            "decoded": {
                "valid": decoded.valid,
                "reason": decoded.reason,
                "cylinder": decoded.cylinder,
                "head": decoded.head,
                "zone": decoded.zone,
                "track": decoded.track,
                "iaksa_octal": (f"0o{decoded.iaksa:o}"
                                if decoded.iaksa is not None else None),
            },
        })
    payload = {"zone": args.zone, "tracks": result}
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"зона {args.zone} (0o{args.zone:o})")
        for track in result:
            decoded = track["decoded"]
            print(f"  дорожка {track['track']}: valid={decoded['valid']} "
                  f"{decoded['reason']}")
            if decoded["valid"]:
                print(f"    цилиндр={decoded['cylinder']} головка={decoded['head']} "
                      f"зона={decoded['zone']} дорожка={decoded['track']}")
    return 0


def _cmd_presets(args: argparse.Namespace) -> int:
    for name in sorted(PRESETS):
        preset = PRESETS[name]
        print(f"{name:18s} {preset.kind:5s} {preset.space:8s} "
              f"0o{preset.start:o}+{preset.count}  {preset.description}")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    image = _open(Path(args.image), args.kind)
    if args.preset:
        if args.start is not None or args.count is not None or args.end is not None:
            raise ImageError("с --preset не указывайте --start/--count/--end")
        if args.space != "physical":
            raise ImageError("с --preset не указывайте --space")
        preset = PRESETS.get(args.preset)
        if preset is None:
            raise ImageError(f"неизвестный пресет {args.preset!r}; "
                             f"см. команду presets")
        if preset.kind != image.kind:
            raise ImageError(
                f"{args.preset}: пресет для {preset.kind}, образ {image.kind}")
        start, count = preset_range(image, preset)
        logical = preset.start if preset.space == "logical" else None
        description = preset.description
    else:
        if args.start is None:
            raise ImageError("нужен --start (или --preset)")
        if args.space == "logical":
            start = disk_logical_to_physical(args.start)
            logical = args.start
        elif args.space in ("lib12", "lib37"):
            start = disk11_physical(args.space[-2:], args.start)
            logical = None
        else:
            start = args.start
            logical = None
        if args.end is not None:
            if args.count is not None:
                raise ImageError("укажите --count или --end, не оба")
            count = args.end - args.start + 1
        elif args.count is not None:
            count = args.count
        else:
            raise ImageError("нужен --count или --end")
        if start < 0 or count <= 0 or start + count > image.zone_count:
            raise ImageError(
                f"диапазон {start}..{start + count - 1} вне 0..{image.zone_count - 1}")
        description = ""

    out = Path(args.out)
    item = export_range(image, start, count, out, args.base)
    item.update({
        "kind": image.kind,
        "preset": args.preset,
        "description": description,
        "source": str(image.path.resolve()),
        "source_sha256": image.sha256,
    })
    if logical is not None:
        item["logical_zone_start"] = logical
        item["logical_zone_end"] = logical + count - 1
    if args.json:
        print(json.dumps(item, indent=2, sort_keys=True))
    else:
        print(f"{item['file']}: {item['words']} слов, "
              f"зоны {start}..{start + count - 1} (0o{start:o}..0o{start + count - 1:o}), "
              f"base=0x{item['base']:X}")
        print(f"SHA256: {item['sha256']}")
    return 0


def _cmd_boot_extract(args: argparse.Namespace) -> int:
    manifest = boot_extract(Path(args.drum), Path(args.disk), Path(args.out),
                            args.dd_zones)
    if args.json:
        print(json.dumps(manifest, indent=2, sort_keys=True))
    else:
        print(f"манифест: {manifest['manifestPath']}")
        for item in manifest["artifacts"]:
            print(f"  {item['role']:10s} {item['file']}  "
                  f"{item['words']} слов  SHA256 {item['sha256'][:16]}…")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    result = verify_images(Path(args.drum), Path(args.disk9),
                           Path(args.disk11), args.dd_zones)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        for check in result["checks"]:
            mark = "OK  " if check["ok"] else "FAIL"
            print(f"{mark} {check['name']}: {check['detail']}")
        print("ИТОГ:", "OK" if result["ok"] else "FAIL")
    return 0 if result["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Образы OS Dubna: инспекция, экспорт $readmemh, манифест L1")
    sub = parser.add_subparsers(dest="command", required=True)

    info = sub.add_parser("info", help="сводка об образе")
    info.add_argument("image")
    _add_image_kind(info)
    info.add_argument("--json", action="store_true")
    info.set_defaults(func=_cmd_info)

    zones = sub.add_parser("zones", help="список зон")
    zones.add_argument("image")
    _add_image_kind(zones)
    zones.add_argument("--start", type=parse_number, default=0)
    zones.add_argument("--count", type=parse_number)
    zones.add_argument("--end", type=parse_number,
                       help="последняя зона включительно (альтернатива --count)")
    zones.set_defaults(func=_cmd_zones)

    headers = sub.add_parser("headers", help="разбор служебных слов диска")
    headers.add_argument("image")
    _add_image_kind(headers)
    headers.add_argument("--zone", type=parse_number, required=True)
    headers.add_argument("--json", action="store_true")
    headers.set_defaults(func=_cmd_headers)

    presets = sub.add_parser("presets", help="известные диапазоны/пресеты")
    presets.set_defaults(func=_cmd_presets)

    export = sub.add_parser("export-hex", help="экспорт диапазона зон в $readmemh")
    export.add_argument("image")
    _add_image_kind(export)
    export.add_argument("--preset", choices=sorted(PRESETS))
    export.add_argument("--start", type=parse_number)
    export.add_argument("--count", type=parse_number)
    export.add_argument("--end", type=parse_number)
    export.add_argument("--space", choices=("physical", "logical", "lib12", "lib37"),
                        default="physical",
                        help="пространство номеров зон для --start/--end")
    export.add_argument("--base", type=parse_number, default=0,
                        help="адрес первого слова в @ (по умолчанию 0)")
    export.add_argument("--out", required=True)
    export.add_argument("--json", action="store_true")
    export.set_defaults(func=_cmd_export)

    boot = sub.add_parser("boot-extract",
                          help="экспорт ДД+МС и манифест для L1")
    boot.add_argument("--drum", default=str(DEFAULT_IMAGE_DIR / "dubdrum2.bin"))
    boot.add_argument("--disk", default=str(DEFAULT_IMAGE_DIR / "disk9.bin"))
    boot.add_argument("--out", required=True)
    boot.add_argument("--dd-zones", type=int, choices=(32, 35), default=35)
    boot.add_argument("--json", action="store_true")
    boot.set_defaults(func=_cmd_boot_extract)

    verify = sub.add_parser("verify", help="проверки реальных образов")
    verify.add_argument("--drum", default=str(DEFAULT_IMAGE_DIR / "dubdrum2.bin"))
    verify.add_argument("--disk9", default=str(DEFAULT_IMAGE_DIR / "disk9.bin"))
    verify.add_argument("--disk11", default=str(DEFAULT_IMAGE_DIR / "disk11.bin"))
    verify.add_argument("--dd-zones", type=int, choices=(32, 35), default=35)
    verify.add_argument("--json", action="store_true")
    verify.set_defaults(func=_cmd_verify)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    stream = sys.stdout
    if hasattr(stream, "reconfigure"):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ImageError as exc:
        print(f"ошибка: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
