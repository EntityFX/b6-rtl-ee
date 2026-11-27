"""Hosted block-I/O boundary for *64/*50/*70.

These services format output and touch tape images on the host. They do not
execute BESM instructions and must not be presented as hardware extracodes.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "harness"))
from drum import Drum  # noqa: E402
from dubna import DubnaIO  # noqa: E402


class _RamShim:
    """Raw host-memory view for extracode services.

    C# separates two paths: operand resolution (PageAssignment) turns address 0
    into the zero operand, while TapeImage.ReadToMemory/WriteFromMemory and the
    hosted services call IMemory.Read/Write directly.  BlockMachine.read/write
    already implement the operand rule; this shim must stay raw, otherwise an
    E70 transfer into page 0 loses word 0 and a later drum read returns zero.
    """

    def __init__(self, machine):
        self.machine = machine

    def read_word(self, address):
        return self.machine.memory.read_math(address & 0x7FFF) & ((1 << 48) - 1)

    def write_word(self, address, value):
        self.machine.memory.write_math(address & 0x7FFF, value & ((1 << 48) - 1))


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


class BlockIo:
    def __init__(self, machine, tapes_dir=None, job=None):
        self.machine = machine
        self.cpu = _CpuShim(machine)
        # A job carries *tape cards; omitting it silently changes the mounted
        # image (for example MONSYS instead of TRANSPORT).
        self.io = DubnaIO(job, tapes_dir=tapes_dir)
        self.drums = {}
        # C# MONSYS bootstrap maps drum 17 and above onto a private clone of
        # disk 24. The redirect applies only when the physIo control bit is set.
        self.mapped_drum = 17
        self.mapped_disk_unit = 24
        self.disk_paths = {}
        self._mapped_disk_words = None

    def mount_disk(self, unit, path, directory=None):
        """Attach one image by filename for the functional tape reader."""
        if directory is not None:
            self.io.tapes_dir = Path(directory)
        self.io.mounts[unit] = Path(path).name
        self.disk_paths[unit] = Path(path)
        if unit == self.mapped_disk_unit:
            self._mapped_disk_words = None

    @property
    def mapped_disk_words(self):
        """Private writable clone used by physIo transfers (C# MapDrumToDisk)."""
        if self._mapped_disk_words is None:
            path = self.disk_paths.get(self.mapped_disk_unit)
            if path is None:
                name = self.io.mounts.get(self.mapped_disk_unit)
                if not name:
                    return []
                path = self.io.tapes_dir / name
            data = path.read_bytes()
            self._mapped_disk_words = [int.from_bytes(data[i:i + 6], "big")
                                       for i in range(0, len(data), 6)]
        return self._mapped_disk_words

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

    def __call__(self, name, eff, _machine):
        # BlockMachine flushes accepted BRZ stores before entering this hosted
        # boundary: these services use raw host memory, not operand resolution.
        if name == "*64":
            self.io.e64(self.cpu, eff)
        elif name == "*50":
            self.io.e50(self.cpu, eff)
        elif name in ("*51", "*52", "*53", "*54", "*55", "*56"):
            # E51..E56 map to the existing E50 elementary-function table.
            self.io.e50(self.cpu, int(name[1:]) - 50)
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
            # Not fully ported in BlockIo; fail explicitly, no silent host success.
            raise NotImplementedError(
                f"*57 subcommand {eff & 0x7FFF:o} is not implemented in BlockIo")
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
