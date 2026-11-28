"""Hosted block-I/O boundary for *57/*64/*50/*70.

These services format output and touch tape images on the host. They do not
execute BESM instructions and must not be presented as hardware extracodes.
"""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "harness"))
from drum import Drum  # noqa: E402
from dubna import DubnaIO  # noqa: E402
from math_service import HostedMathService  # noqa: E402
from monsys_job import encode_cosy_line, koi7  # noqa: E402


MASK48 = (1 << 48) - 1
PAGE_NBYTES = 288 * 6
# Source: ../besm6.net/src/Besm6.Runtime/Storage/TapeImage.cs:27-31,199-210.
TAPE_MONSYS = 0xB6FBB3E73009
TAPE_LIBRAR_12 = 0xB298B2872012
TAPE_LIBRAR_37 = 0xB298B2872037
TAPE_BEMSH = 0x929CF08636D9
TAPE_B = 0x880000000007
TAPE_ID_TO_FILE = {
    TAPE_MONSYS: "monsys.9",
    TAPE_LIBRAR_12: "librar.12",
    TAPE_LIBRAR_37: "librar.37",
    TAPE_BEMSH: "bemsh.739",
    TAPE_B: "b.7",
}
TAPE_FILE_TO_ID = {name: tape_id for tape_id, name in TAPE_ID_TO_FILE.items()}
# Source: HostedStorageService.Files.cs:102-107 and TapeMountService.cs:112-121.
E57_KEY_VALUE = 0xD38EA0800000
E57_KEY_MASK = 0xFFFFE0F00000
E57_DISC_LOCAL = 0xB2F8E1B00000
E57_DISC_HOME = 0xA2FB65000000
E57_DISC_TMP = 0xD2DC00000000
E57_BIT48 = 1 << 47
E57_NO_ACCESS = 8
E57_NOT_FOUND = 16


class _RamShim:
    """Raw host-memory view for extracode services.

    C# separates two paths: operand resolution (PageAssignment) turns address 0
    into the zero operand, while TapeImage.ReadToMemory/WriteFromMemory and the
    hosted services call IMemory.Read/Write directly.  BlockMachine.read/write
    already implement the operand rule; this shim must stay raw, otherwise an
    E70 transfer into page 0 loses word 0 and a later drum read returns zero.
    It is also physical: C# IHostMemory addresses are not translated by RP
    (`Besm6.Architecture/Memory/IHostMemory.cs:4-7`), so using
    read_math/write_math here diverges as soon as the page map is live.
    """

    def __init__(self, machine):
        self.machine = machine

    def read_word(self, address):
        # C# hosted services receive IHostMemory, not the CPU's translating
        # MappedMemoryBackend.  The address is physical and ignores RP/RZ.
        return self.machine.memory.read_raw(address & 0x7FFF) & MASK48

    def write_word(self, address, value):
        self.machine.memory.write_raw(address & 0x7FFF, value & MASK48)


class _CpuShim:
    """Minimal surface required by DubnaIO.e64/e50/e70."""

    def __init__(self, machine):
        self.machine = machine
        self.ram = _RamShim(machine)

    @property
    def a(self):
        return self.machine.a.value

    @a.setter
    def a(self, value):
        self.machine.a.clock(value)

    @property
    def m(self):
        return [self.machine.address.get_m(i) for i in range(16)]

    def get_m(self, index):
        return self.machine.address.get_m(index)

    def set_m(self, index, value):
        self.machine.address.set_m(index, value)

    def set_y(self, value):
        self.machine.y.clock(value & MASK48)


class BlockIo:
    def __init__(self, machine, tapes_dir=None, job=None, host_file_directory=None,
                 hosted_e57=False, use_wall_clock=False, guest_time_seconds=None):
        self.machine = machine
        self.hosted_e57 = hosted_e57 is True
        self.cpu = _CpuShim(machine)
        self.math = HostedMathService(
            self.cpu, use_wall_clock=use_wall_clock,
            guest_time_seconds=guest_time_seconds)
        # A job carries *tape cards; omitting it silently changes the mounted
        # image (for example MONSYS instead of TRANSPORT).
        self.io = DubnaIO(job, tapes_dir=tapes_dir)
        self.io.math_service = self.math
        self.drums = {}
        # C# MONSYS bootstrap maps drum 17 and above onto a private clone of
        # disk 24. The redirect applies only when the physIo control bit is set.
        self.mapped_drum = 17
        self.mapped_disk_unit = 24
        self.disk_paths = {}
        # C# keeps mounted TapeImage objects by volume id.  A fixture exports
        # the image under its own filename, so E57 ASSIGN after RELEASE must be
        # able to remount by volume id without relying on ``monsys.9`` existing.
        self.tape_paths = {}
        self.disk_volumes = {}
        self.disks_by_tape_id = {}
        self.host_file_directory = (Path(host_file_directory) if host_file_directory
                                    else None)
        self._host_file_paths = []
        self._mapped_disk_words = None

    def mount_disk(self, unit, path, directory=None, volume_id=None):
        """Attach one image by filename for the functional tape reader."""
        if directory is not None:
            self.io.tapes_dir = Path(directory)
        path = Path(path)
        self.io.mounts[unit] = path.name
        self.disk_paths[unit] = path
        if volume_id is None:
            volume_id = TAPE_FILE_TO_ID.get(path.name, 0)
        self.disk_volumes[unit] = volume_id
        if volume_id:
            self.disks_by_tape_id[volume_id] = unit
            self.tape_paths[volume_id] = path
        if unit == self.mapped_disk_unit and self._mapped_disk_words is None:
            # C# MonsysBootstrapper.MapDrumToDisk clones the MONSYS disk at boot.
            # Later E57 ASSIGN/RELEASE must not replace that private physIo image.
            data = path.read_bytes()
            self._mapped_disk_words = [int.from_bytes(data[i:i + 6], "big")
                                       for i in range(0, len(data), 6)]

    @property
    def mapped_disk_words(self):
        """Private writable clone used by physIo transfers (C# MapDrumToDisk)."""
        return self._mapped_disk_words if self._mapped_disk_words is not None else []

    def load_drum(self, unit, words):
        drum = self.drums.setdefault(unit, Drum())
        for index, value in enumerate(words[:drum.words]):
            drum.write(index, value)

    def _transfer_words(self, is_read, words, offset, address, count):
        for index in range(count):
            target = (address + index) & 0x7FFF
            if is_read:
                value = words[offset + index] if 0 <= offset + index < len(words) else 0
                self.cpu.ram.write_word(target, value)
            elif 0 <= offset + index < len(words):
                words[offset + index] = self.cpu.ram.read_word(target)

    def _drum_transfer(self, ctrl):
        # Exact field decode from HostedStorageService.Transfers.cs E70().
        is_read = bool(ctrl & (1 << 39))
        unit = (ctrl >> 12) & 0x3F
        tract = ctrl & 0x1F
        sector = (ctrl >> 6) & 0x3
        paragraph = (ctrl >> 24) & 0x3
        phys_io = bool(ctrl & (1 << 38))
        sect_io = bool(ctrl & (1 << 47))
        raw_sect = bool(ctrl & (1 << 35))
        mem_addr = ((ctrl >> 30) & 0x1F) << 10
        if sect_io:
            mem_addr += paragraph << 8
        if raw_sect and sect_io:
            raw = ctrl & 0xFFF
            sector = raw & 0x3
            tract = (raw >> 2) & 0x1F
        nwords = 256 if sect_io else 1024

        if phys_io and self.mapped_drum >= 0 and unit >= self.mapped_drum:
            words = self.mapped_disk_words
            disk_zone = tract + (unit - self.mapped_drum) * 32
            offset = disk_zone * 1024 + (sector * 256 if sect_io else 0)
            self._transfer_words(is_read, words, offset, mem_addr, nwords)
            return

        drum = self.drums.setdefault(unit, Drum())
        offset = tract * 1024 + (sector * 256 if sect_io else 0)
        values = [self.cpu.ram.read_word((mem_addr + i) & 0x7FFF)
                  for i in range(nwords)]
        if is_read:
            self._transfer_words(True, drum.data, offset, mem_addr, nwords)
        else:
            drum.write_block(offset, values)

    _UNCHANGED = object()

    def _system_extracode(self, name, sub):
        """Exact subcommand tables from HostedSystemService.Operations.cs."""
        if name == "*63":
            table = {
                1: 206, 3: self._UNCHANGED, 4: 206, 7: 5 << 33,
                322: 1024, 324: 0, 379: 2048, 381: 2560, 450: 0,
                452: 1 << 43, 496: 1536, 497: 1536,
                501: 116888797660524, 502: 87149724850530,
                1024: 342391, 1536: 0, 1537: 0, 1544: 0, 1545: 0,
                2048: 0, 12273: self._UNCHANGED,
            }
        else:
            table = {
                1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0, 7: 0,
                322: 1024, 342: 3072, 368: 2560, 372: 512,
                381: 4608, 382: 3584, 496: 0x800000600, 497: 2048,
                498: 4096, 500: 0x82828F5C28F6, 502: 0x4F4320645962,
                514: 233475, 1024: 0, 1536: 0, 1537: 0, 1541: 0,
                2048: 0, 2561: 0,
            }
            table.update({i: 0 for i in range(4608, 4624)})
            if 448 <= sub < 496:
                return 1 << (495 - sub)
            if 3072 <= sub < 3200:
                raise NotImplementedError("*65 ALLTOISO table is not ported")
        if sub not in table:
            raise NotImplementedError(f"{name} subcommand {sub:o} is not implemented")
        return table[sub]

    # ── E57: hosted tape/file service, source-backed by HostedStorageService ──

    @staticmethod
    def _iso_filename(word):
        chars = []
        for shift in range(40, -1, -8):
            code = (word >> shift) & 0x7F
            chars.append(" " if code == 0 else chr(code).lower())
        return "".join(chars).rstrip()

    @staticmethod
    def _masked_disc(disc):
        return disc & 0xFFFFFFFFF000

    def _mounted_unit(self, unit):
        return (unit in self.io.mounts or unit in self.io.disk_images
                or unit in self.disk_paths)

    def _tape_path_for_id(self, tape_id):
        # Prefer the image actually mounted at boot; C# keeps TapeImage objects
        # alive after RELEASE, so ASSIGN must find the same bytes again.
        path = self.tape_paths.get(tape_id)
        if path is not None:
            path = Path(path)
            if path.is_file():
                return path
        name = TAPE_ID_TO_FILE.get(tape_id)
        if not name:
            return None
        path = Path(self.io.tapes_dir) / name
        return path if path.is_file() else None

    def _mount_tape(self, tape_id, unit, write_permit):
        if not 24 <= unit < 56:
            raise RuntimeError(f"E57 ASSIGN: invalid disk unit {unit:o}")
        if self._mounted_unit(unit):
            return self.disk_volumes.get(unit) == tape_id
        path = self._tape_path_for_id(tape_id)
        if path is None:
            # C# creates an empty disk when no image file exists.
            self.io.disk_images[unit] = {}
            self.disk_paths.pop(unit, None)
            self.io.mounts.pop(unit, None)
        else:
            self.mount_disk(unit, path, path.parent, volume_id=tape_id)
        if write_permit:
            self.io.read_only_units.discard(unit)
        else:
            self.io.read_only_units.add(unit)
        self.disk_volumes[unit] = tape_id
        self.disks_by_tape_id[tape_id] = unit
        return True

    def _release_tapes(self, mask):
        for index in range(32):
            if not (mask >> (47 - index)) & 1:
                continue
            unit = 24 + index
            volume = self.disk_volumes.pop(unit, None)
            if volume is not None and self.disks_by_tape_id.get(volume) == unit:
                del self.disks_by_tape_id[volume]
            self.io.mounts.pop(unit, None)
            self.disk_paths.pop(unit, None)
            self.io.disk_images.pop(unit, None)
            self.io.read_only_units.discard(unit)
            # The private MapDrumToDisk clone survives release, as in C#.
            # Resetting it here made a later physIo transfer read a replacement
            # disk image and zero the mapped page.

    def _find_tape(self, tape_id):
        unit = self.disks_by_tape_id.get(tape_id)
        return unit if unit is not None and self._mounted_unit(unit) else 0

    def _file_search(self, disc, file_name, write_mode):
        disc = self._masked_disc(disc)
        # C# uses HostFileDirectory as an override for every disc scope.
        if self.host_file_directory is not None:
            directory = self.host_file_directory
        elif disc == E57_DISC_LOCAL:
            directory = Path.cwd()
        elif disc == E57_DISC_HOME:
            directory = Path.home()
        elif disc == E57_DISC_TMP:
            directory = Path(tempfile.gettempdir())
        else:
            return 0
        name = self._iso_filename(file_name)
        if not name or name != Path(name).name:
            return 0
        path = directory / (name + ".bin")
        exists = (path.exists() or path.with_suffix(".txt").exists()
                  or path.with_suffix(".utxt").exists())
        if not write_mode and not exists:
            return 0
        if write_mode and not directory.is_dir():
            return 0
        self._host_file_paths.append(path)
        return len(self._host_file_paths)

    @staticmethod
    def _read_host_file(path):
        if path.exists():
            return path.read_bytes()
        text_path = path.with_suffix(".txt")
        if text_path.exists():
            data = bytearray()
            for line in text_path.read_text(encoding="utf-8").splitlines():
                data.extend(encode_cosy_line(line))
            return bytes(data)
        unicode_path = path.with_suffix(".utxt")
        if unicode_path.exists():
            return koi7(unicode_path.read_text(encoding="utf-8"))
        return None

    def _file_mount(self, unit, file_index, write_mode, _file_offset):
        if not 24 <= unit < 56:
            raise RuntimeError(f"E57 FILE_OPEN: invalid disk unit {unit:o}")
        if self._mounted_unit(unit):
            return 16
        if file_index == 0 or file_index > len(self._host_file_paths):
            return 8
        data = self._read_host_file(self._host_file_paths[file_index - 1])
        if data is None and not write_mode:
            return 8
        data = data or b""
        minimum = PAGE_NBYTES
        length = max(minimum, ((len(data) + 5) // 6) * 6)
        data = data + bytes(length - len(data))
        words = [int.from_bytes(data[i:i + 6], "big")
                 for i in range(0, len(data), 6)]
        self.io.disk_images[unit] = {index: word for index, word in enumerate(words)
                                     if word}
        self.disk_paths.pop(unit, None)
        self.io.mounts.pop(unit, None)
        self.disk_volumes[unit] = 0
        if write_mode:
            self.io.read_only_units.discard(unit)
        else:
            self.io.read_only_units.add(unit)
        return 0

    def _scratch_mount(self, unit, zones):
        if not 24 <= unit < 56:
            raise RuntimeError(f"E57 SCRATCH_OPEN: invalid disk unit {unit:o}")
        if self._mounted_unit(unit):
            raise RuntimeError(f"E57 SCRATCH_OPEN: disk unit {unit:o} is already mounted")
        self.io.disk_images[unit] = {}
        self.disk_paths.pop(unit, None)
        self.io.mounts.pop(unit, None)
        self.disk_volumes[unit] = 0
        self.io.read_only_units.discard(unit)

    def _e57_file(self, request):
        if request & E57_KEY_MASK != E57_KEY_VALUE:
            raise RuntimeError("Wrong access key in *57 77777")
        info_addr = request & 0x7FFF
        operation = (request >> 15) & 0x1F
        read = self.cpu.ram.read_word
        write = self.cpu.ram.write_word

        def set_a(value):
            self.machine.a.clock(value & MASK48)

        if operation == 0:  # VOLUME_OPEN
            disc = read(info_addr + 1) & 0xFFFFFFFFF000
            if disc not in (E57_DISC_LOCAL, E57_DISC_HOME, E57_DISC_TMP):
                raise RuntimeError(f"Unsupported disc name: 0x{disc:X}")
            set_a(0)
            return
        if operation == 2:  # FILE_SEARCH
            address = info_addr + 1
            for _ in range(0x8000):
                if read(address) == E57_BIT48:
                    break
                file_name = read(address + 1)
                reply = read(address + 2)
                write_mode = bool((reply >> 29) & 1)
                offset = self._file_search(read(info_addr), file_name, write_mode)
                error = 0 if offset else (E57_NO_ACCESS if write_mode else E57_NOT_FOUND)
                reply &= ~((1 << 29) - 1)
                reply &= ~(0x3F << 42)
                reply |= offset & ((1 << 29) - 1)
                reply |= error << 42
                write(address + 2, reply)
                address += 4
            else:
                raise RuntimeError("E57 FILE_SEARCH: terminator not found")
            set_a(0)
            return
        if operation == 3:  # FILE_OPEN
            address = info_addr + 1
            for _ in range(0x8000):
                item = read(address)
                if item == 0:
                    break
                offset = item & ((1 << 29) - 1)
                write_mode = bool((item >> 29) & 1)
                unit = (item >> 36) & 0x3F
                error = self._file_mount(unit, offset, write_mode, 0)
                item = (item & ~(0x3F << 42)) | ((error & 0x3F) << 42)
                write(address, item)
                address += 1
            else:
                raise RuntimeError("E57 FILE_OPEN: terminator not found")
            set_a(0)
            return
        if operation == 4:  # SCRATCH_OPEN
            address = info_addr
            for _ in range(0x8000):
                item = read(address)
                if item == 0:
                    break
                size = item & 0x1F
                unit = (item >> 36) & 0x3F
                self._scratch_mount(unit, size * 32)
                address += 1
            else:
                raise RuntimeError("E57 SCRATCH_OPEN: terminator not found")
            set_a(0)
            return
        raise RuntimeError(f"E57 77777: unsupported operation {operation:o}")

    def _e57(self, _eff):
        addr = self.machine.address.get_m(14) & 0x7FFF
        set_a = lambda value: self.machine.a.clock(value & MASK48)
        if addr == 0:
            self.math.floor()
            return
        if addr == 2:
            set_a(0)
            return
        if addr == 3:
            return
        if addr == 5:
            set_a(0)
            return
        if addr == 7:
            raise RuntimeError("E57: Task paused waiting for tape")
        if addr == 0o77777:
            self._e57_file(self.machine.a.value)
            return
        if addr < 8:
            raise RuntimeError(f"E57: unimplemented extracode *57 {addr:o}")
        assign, release, ready, write_permit = 0o2000, 0o4000, 0o40, 0o100
        if addr & assign:
            tape_id = self.machine.a.value
            unit = self.machine.address.get_m(13) & 0x7F
            if not self._mount_tape(tape_id, unit, bool(addr & write_permit)):
                raise RuntimeError(
                    f"E57 ASSIGN: cannot mount tape 0x{tape_id:X} on unit {unit:o}")
            set_a(unit)
            return
        if addr & release:
            if not addr & ready:
                self._release_tapes(self.machine.a.value)
            set_a(0)
            return
        set_a(self._find_tape(self.machine.a.value))

    def __call__(self, name, eff, _machine):
        # BlockMachine flushes accepted BRZ stores before entering this hosted
        # boundary: these services use raw host memory, not operand resolution.
        if name == "*64":
            self.io.e64(self.cpu, eff)
        elif name == "*50":
            self.math.execute()
        elif name in ("*51", "*52", "*53", "*54", "*55", "*56"):
            # E51..E56 map to the existing E50 elementary-function table.
            self.math.execute(int(name[1:]) - 50)
        elif name == "*70":
            ctrl = self.cpu.a if eff == 0 else self.cpu.ram.read_word(eff)
            unit = (ctrl >> 12) & 0x3F
            if unit < 24:
                self._drum_transfer(ctrl)
            else:
                self.io.e70(self.cpu, eff)
        elif name == "*74":
            return None
        elif name == "*75":
            # C# HostedSystemService.E75: store A into M14 when M14 > 0.
            target = eff & 0x7FFF
            if target > 0:
                self.cpu.ram.write_word(target, self.machine.a.value)
        elif name == "*61":
            # C# HostedTerminalService.E61: all non-077777 subcommands reset A.
            if (eff & 0x7FFF) == 0x7FFF:
                raise NotImplementedError("*61 plotter output is not ported")
            self.machine.a.clock(0)
        elif name == "*67":
            # C# HostedSystemService.E67: read the debug control word, arm the
            # watch and transfer to xfer. cont is the K before the transfer.
            word = self.cpu.ram.read_word(eff)
            xfer = (word >> 24) & 0x7FFF
            print_info = bool((word >> 23) & 1)
            mode = (word >> 20) & 3
            watch = word & 0x7FFF
            cont = self.machine.fetch.k
            self.machine.arm_debug_watch(xfer, print_info, mode, watch, cont)
            # Return the new K so the step frame consumes both halves without
            # adding another +1 after ArmDebugWatch has already branched.
            return xfer
        elif name == "*76":
            # C# HostedSystemService.E76: subcommands 0, 1 and >=10 are no-ops.
            sub = eff & 0x7FFF
            if sub in (0, 1) or sub >= 10:
                return None
            raise NotImplementedError(f"*76 subcommand {sub:o} is not implemented")
        elif name == "*72":
            # C# HostedSystemService.E72: only subcommand 4 and >=8 are no-ops.
            sub = eff & 0x7FFF
            if sub == 4 or sub >= 8:
                return None
            raise NotImplementedError(f"*72 subcommand {sub:o} is not implemented")
        elif name == "*73":
            # C# ExtracodeHandler.E73: ITM/ASS no-op (returns true).
            return None
        elif name in ("*20", "*21"):
            # C# ExtracodeHandler.E20/E21: reserved/no-op and semaphore no-op.
            return None
        elif name == "*57":
            # C# HostedStorageService.E57: tape/file mount and plotter/page control.
            self._e57(eff)
        elif name == "*71":
            # C# HostedTerminalService.E71: terminal/puncher I/O.
            # Not ported in BlockIo; fail explicitly, no silent host success.
            raise NotImplementedError(
                f"*71 subcommand {eff & 0x7FFF:o} is not implemented in BlockIo")
        elif name in ("*60", "*62", "*66"):
            # C# enum reserves these; ExtracodeHandler default returns false.
            raise NotImplementedError(
                f"{name}: reserved extracode is not handled by C# reference")
        elif name in ("*63", "*65"):
            value = self._system_extracode(name, eff & 0x7FFF)
            if value is not self._UNCHANGED:
                self.machine.a.clock(value)
        else:
            raise NotImplementedError(f"hosted block I/O does not implement {name}")
        return None

    def finish(self):
        self.io.finish()
        return "".join(self.io.output)

    @property
    def unhandled(self):
        return tuple(self.io.unhandled)
