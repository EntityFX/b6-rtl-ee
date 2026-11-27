"""Opt-in D4.1 guest-handler ABI harness (isolated, no boot proof).

This module exercises the *contract* for a guest interrupt/extracode handler
without claiming D4 hardware OS boot.  It is intentionally isolated from the
default S7 path: importing it changes nothing, and it never attaches BlockIo,
DubnaIO, host files, mounts, or a fake host handler.

ABI contract (source-backed, internal 0x140 path only)
------------------------------------------------------
Entry is performed by :class:`supervisor_block.SupervisorBlock` /
:class:`interrupt_delivery.InterruptDelivery`:

* ``enter_extracode`` also supplies ``CpuTransfer.extracode_address``.  The
  harness commits that effective address to M14 (C# M16 == 14, the E70 exec
  address cell) before control reaches the guest vector.  Internal and
  external interrupt transfers must not supply that field; if one does, the
  harness refuses it before mutation instead of writing a stale argument.
* ``accept_internal_interrupt(signal, return_word, saved_flags)`` latches
  ``signal`` into ``GRP``; composes ``M23`` from captured flags and the
  supplied ``saved_flags & 0x330``; writes ``M27 = return_word``; sets
  ``M17`` address-control bits; switches to ``INTERRUPT`` mode; returns a
  :class:`supervisor_block.CpuTransfer` ``(k=0x140, right=False, apply_c=False)``.
* The caller/harness applies that transfer to ``K/H/ApplyC`` and then executes
  *guest code* at ``0x140``.  This harness does not substitute a Python callback
  for guest handler semantics.
* Guest return uses the ``ij`` instruction.  ``ij 3`` (selector 3) restores
  ``M17`` address-control and mode from ``M23``, restores ``H``/``ApplyC`` from
  ``M23``, and transfers control to ``M27``.  ``ij 2`` selects ``M26`` (extracode
  return).  The selector is ``instruction_register & 7`` as implemented by
  ``SupervisorBlock.return_from_interrupt``.

Unsupported in this slice
-------------------------
* External/peripheral vector ``0x141`` is not remapped to ``0x140``.
  ``InterruptDelivery`` raises :class:`interrupt_delivery.UnsupportedDelivery`
  before mutation/ack side effects, and this harness reports it explicitly.
* No guest handler execution is claimed for ``0x141``.
* No cold MONSYS boot, no host-free OS boot path, no device completion/interrupt
  wiring into guest execution, no timing claims.
* ``hardwareOsBootProven`` remains ``false``.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from interrupt_delivery import (  # noqa: E402
    EXTERNAL_VECTOR,
    INTERNAL_VECTOR,
    InterruptDelivery,
    UnsupportedDelivery,
)
from machine_core import BlockMachine  # noqa: E402
from supervisor_block import (  # noqa: E402
    ADDRESS_CONTROL_MASK,
    EXTRACODE,
    INTERRUPT,
    KIND_EXTRACODE,
    KIND_INTERNAL,
    MATHEMATICAL,
    SAVED_RIGHT_HALF,
    SupervisorBlock,
    capture_flags,
    reference_saved,
)

MASK15 = 0x7FFF
MASK48 = (1 << 48) - 1
DEFAULT_HANDLER_ADDR = INTERNAL_VECTOR  # 0x140
DEFAULT_MAX_STEPS = 64
PROFILE = "d4-guest-handler-abi-harness"
TIMING_STATUS = "unknown"

# Long-instruction encoding: [reg:4][1:1][op:7][addr:15]
# ij is LONG index 10 => opcode 0320(octal) in bits 19-12.
_IJ_OPCODE = 0o320


def encode_long(reg: int, opcode_octal: int, addr: int) -> int:
    """Encode a BESM-6 long halfword."""
    reg &= 0xF
    addr &= MASK15
    opcode_octal &= 0xFF
    return (reg << 20) | (1 << 19) | (opcode_octal << 12) | addr


def encode_ij(selector: int, addr: int = 0) -> int:
    """Encode ``ij`` (return from interrupt/extracode).

    Selector 2 uses M26 (extracode return), selector 3 uses M27 (interrupt
    return), per ``SupervisorBlock.return_from_interrupt``.
    """
    return encode_long(selector & 0xF, _IJ_OPCODE, addr)


IJ_RETURN_EXTRACODE = encode_ij(2)
IJ_RETURN_INTERRUPT = encode_ij(3)

SUPPORTED = {
    "internal_0x140": (
        "Internal supervisor entry through InterruptDelivery/SupervisorBlock, "
        "guest handler stub execution at 0x140, and ij 3 return to M27."),
    "extracode_entry_m26": (
        "Extracode entry through SupervisorBlock.enter_extracode, guest stub "
        "execution at opcode vector, and ij 2 return to M26. ABI contract only."),
    "abi_observation": (
        "Records GRP/M17/M23/M26/M27/K/H/ApplyC/mode and CpuTransfer fields "
        "before/after delivery and after guest return."),
}

UNSUPPORTED = {
    "external_0x141": (
        "External/peripheral guest handler path is not implemented; 0x141 is "
        "never remapped to 0x140 and is refused explicitly."),
    "guest_os_boot": "No MONSYS/OS cold boot, no boot image, no D4 proof.",
    "host_free_boot_extracodes": (
        "No host-free *64/*50/*61/*63/*65/*67/*72/*75/*76 boot path."),
    "device_completion_to_guest": (
        "No device completion -> interrupt controller -> guest handler wiring."),
    "timing": "No instruction-boundary, gate, or electrical timing claims.",
}

ASSUMPTIONS = (
    "The harness is opt-in. Importing it or creating it does not attach "
    "BlockIo, DubnaIO, hardware I/O profiles, or modify default S7 behavior.",
    "Guest handler semantics are executed as machine instructions loaded into "
    "memory; Python callbacks are not used as handler substitutes.",
    "Internal delivery uses the existing SupervisorBlock/InterruptDelivery "
    "contract: vector 0x140, cause latched in GRP, return word in M27, saved "
    "flags composed into M23, mode=INTERRUPT.",
    "Return uses the ij instruction (selector & 7 == 3 selects M27) via "
    "SupervisorBlock.return_from_interrupt.",
    "External/peripheral 0x141 is unsupported and must raise "
    "UnsupportedDelivery before mutation/acknowledgement side effects.",
    "This harness proves ABI contract behavior only; hardwareOsBootProven "
    "remains false.",
)

UNMODELLED = (
    "external/peripheral guest handler (0x141)",
    "guest extracode handler dispatch beyond ABI spike",
    "real device completion and interrupt delivery into guest execution",
    "cold MONSYS/OS boot",
    "host-free boot-critical extracode transport",
    "asynchronous timing, overlap, electrical/pinout/BOM evidence",
)


@dataclass
class AbiSnapshot:
    k: int
    h: int
    apply_c: int
    m14: int
    mode: int
    m17: int
    m23: int
    m26: int
    m27: int
    grp: int
    halted: bool

    def as_dict(self):
        return asdict(self)


class GuestHandlerHarnessError(RuntimeError):
    """Harness configuration or contract failure."""


class ExtracodeAddressConflict(GuestHandlerHarnessError):
    """A non-extracode transfer carried an unexpected M14 address."""


class GuestHandlerAbiHarness:
    """Isolated opt-in harness for D4.1 guest handler ABI contract.

    The harness owns no global state and does not modify BlockMachine defaults.
    It can create a fresh machine or use an explicitly supplied one.
    """

    def __init__(self, machine: BlockMachine | None = None):
        self.machine = machine if machine is not None else BlockMachine()
        self._validate_machine(self.machine)
        self.events: list[dict] = []
        self.handler_addr = DEFAULT_HANDLER_ADDR

    @staticmethod
    def _validate_machine(machine: BlockMachine) -> None:
        if not hasattr(machine, "memory") or not hasattr(machine, "step"):
            raise TypeError("machine must provide memory and step()")
        supervisor = getattr(machine, "supervisor_block", None)
        if supervisor is None:
            raise GuestHandlerHarnessError(
                "machine.supervisor_block is required for guest handler ABI "
                "harness; use a BlockMachine with hardware blocks attached")

    @property
    def supervisor(self) -> SupervisorBlock:
        return self.machine.supervisor_block

    def snapshot(self) -> AbiSnapshot:
        m = self.machine
        regs = m.address.registers
        return AbiSnapshot(
            k=m.fetch.k & MASK15,
            h=int(m.fetch.half) & 1,
            apply_c=int(m.address.apply_c) & 1,
            m14=regs.register("M14").value & MASK15,
            mode=int(self.supervisor.mode),
            m17=regs.register("M17").value & MASK15,
            m23=regs.register("M23").value & MASK15,
            m26=regs.register("M26").value & MASK15,
            m27=regs.register("M27").value & MASK15,
            grp=self.supervisor.internal_interrupts & MASK48,
            halted=bool(m.halted),
        )

    def install_handler_stub(self, words: list[int] | tuple[int, ...],
                             addr: int = DEFAULT_HANDLER_ADDR) -> dict:
        """Load raw guest instruction halfwords at ``addr``.

        ``words`` are 24-bit halfwords placed in memory as left halves of
        successive 48-bit words (one halfword per machine word, right half
        zeroed), matching the simple fetch path used by this harness.  The
        caller owns the stub semantics.
        """
        if type(addr) is not int or not 0 <= addr <= MASK15:
            raise ValueError("addr must fit 15 bits")
        if not words:
            raise ValueError("handler stub must contain at least one halfword")
        for i, half in enumerate(words):
            if type(half) is not int or not 0 <= half <= 0xFFFFFF:
                raise ValueError(f"stub word {i} must be a 24-bit halfword")
            self.machine.memory.write_math(addr + i, (half & 0xFFFFFF) << 24)
        self.handler_addr = addr
        record = {
            "event": "install_handler_stub",
            "addr": addr,
            "words": len(words),
            "guest_code": True,
        }
        self.events.append(record)
        return record

    def install_return_stub(self, selector: int = 3,
                            addr: int = DEFAULT_HANDLER_ADDR) -> dict:
        """Install a minimal guest return stub: ``ij <selector>``."""
        if selector not in (2, 3):
            raise ValueError("selector must be 2 (M26/extracode) or 3 (M27/interrupt)")
        half = encode_ij(selector)
        record = self.install_handler_stub([half], addr=addr)
        record["stub"] = "ij"
        record["selector"] = selector
        return record

    def apply_transfer(self, transfer) -> dict:
        """Apply a SupervisorBlock CpuTransfer to machine fetch/address state."""
        extracode_address = getattr(transfer, "extracode_address", None)
        if extracode_address is not None:
            if type(extracode_address) is not int:
                raise TypeError("extracode_address must be an int or None")
            if not 0 <= extracode_address <= MASK15:
                raise ValueError("extracode_address must fit 15 bits")
            if self.supervisor.mode != EXTRACODE:
                raise ExtracodeAddressConflict(
                    "extracode_address is only valid for EXTRACODE entry; "
                    f"current mode is {self.supervisor.mode}")
        self.machine.address.set_m(14, extracode_address & MASK15
                                   if extracode_address is not None else 0)
        self.machine.fetch.k = transfer.k & MASK15
        self.machine.fetch.half = 1 if transfer.right else 0
        self.machine.address.apply_c = bool(transfer.apply_c)
        self.machine.halted = False
        record = {
            "event": "apply_transfer",
            "k": transfer.k & MASK15,
            "right": bool(transfer.right),
            "apply_c": bool(transfer.apply_c),
            "extracode_address": extracode_address,
            "m14_committed": (
                None if extracode_address is None
                else extracode_address & MASK15),
            "m14_cleared": extracode_address is None,
        }
        self.events.append(record)
        return record

    def deliver_internal(self, signal: int, return_word: int, saved_flags: int,
                         *, supervisor: SupervisorBlock | None = None,
                         delivery: InterruptDelivery | None = None) -> dict:
        """Deliver an internal interrupt through the real InterruptDelivery path.

        This does not execute the guest handler; it only performs the supervisor
        entry contract and applies the resulting CpuTransfer.
        """
        sup = supervisor or self.supervisor
        dlv = delivery or InterruptDelivery(supervisor=sup)
        before = self.snapshot()
        result = dlv.deliver_signal(
            signal, return_word, saved_flags,
            vector=INTERNAL_VECTOR, source="internal")
        self.apply_transfer(result.transfer)
        after = self.snapshot()
        record = {
            "event": "deliver_internal",
            "vector": INTERNAL_VECTOR,
            "signal": signal & MASK48,
            "return_word": return_word & MASK15,
            "saved_flags": saved_flags & MASK15,
            "before": before.as_dict(),
            "after": after.as_dict(),
            "transfer": {
                "k": result.transfer.k & MASK15,
                "right": bool(result.transfer.right),
                "apply_c": bool(result.transfer.apply_c),
            },
            "delivery_status": result.status,
        }
        self.events.append(record)
        return record

    def deliver_extracode(self, opcode: int, effective_address: int,
                           return_word: int) -> dict:
        """Deliver an extracode entry through SupervisorBlock.enter_extracode.

        This exercises the extracode ABI contract (M23 saved flags, M26 return
        word, mode=EXTRACODE, vector from opcode). It does not execute host
        extracode semantics and does not claim boot proof.
        """
        sup = self.supervisor
        before = self.snapshot()
        transfer = sup.enter_extracode(opcode, effective_address, return_word)
        self.apply_transfer(transfer)
        after = self.snapshot()
        record = {
            "event": "deliver_extracode",
            "opcode": opcode & 0xFF,
            "vector": transfer.k & MASK15,
            "effective_address": effective_address & MASK15,
            "return_word": return_word & MASK15,
            "before": before.as_dict(),
            "after": after.as_dict(),
            "transfer": {
                "k": transfer.k & MASK15,
                "right": bool(transfer.right),
                "apply_c": bool(transfer.apply_c),
                "extracode_address": getattr(transfer, "extracode_address", None),
            },
        }
        self.events.append(record)
        return record

    def refuse_external(self, signal: int = 0, return_word: int = 0,
                        saved_flags: int = 0,
                        *, source: str = "external",
                        delivery: InterruptDelivery | None = None) -> dict:
        """Prove 0x141 is explicitly refused and never remapped to 0x140."""
        dlv = delivery or InterruptDelivery(supervisor=self.supervisor)
        before = self.snapshot()
        error = None
        try:
            dlv.deliver_signal(
                signal, return_word, saved_flags,
                vector=EXTERNAL_VECTOR, source=source)
        except UnsupportedDelivery as exc:
            error = exc
        if error is None:
            raise AssertionError(
                "0x141 delivery was accepted; this violates D4.1 contract")
        after = self.snapshot()
        record = {
            "event": "refuse_external",
            "vector": EXTERNAL_VECTOR,
            "source": source,
            "error_type": type(error).__name__,
            "error_vector": error.vector,
            "error_source": error.source,
            "before": before.as_dict(),
            "after": after.as_dict(),
            "mutated": before.as_dict() != after.as_dict(),
            "remapped_to_0x140": False,
        }
        self.events.append(record)
        return record

    def run_guest_handler(self, max_steps: int = DEFAULT_MAX_STEPS) -> dict:
        """Execute guest code until ij return leaves 0x140 handler space.

        The harness runs real machine steps. It does not inject a Python return.
        Success means: an ``ij`` instruction was executed, machine is not halted,
        and control transferred to the expected return address.
        """
        if type(max_steps) is not int or max_steps < 1:
            raise ValueError("max_steps must be a positive integer")
        before = self.snapshot()
        steps = []
        returned = False
        reason = "max_steps"
        for _ in range(max_steps):
            if self.machine.halted:
                reason = "halted"
                break
            k_before = self.machine.fetch.k & MASK15
            h_before = int(self.machine.fetch.half)
            try:
                result = self.machine.step()
            except Exception as exc:  # pragma: no cover - recorded in report
                steps.append({
                    "k": k_before, "h": h_before,
                    "error": type(exc).__name__, "message": str(exc),
                })
                reason = f"error:{type(exc).__name__}"
                break
            steps.append({
                "k": k_before,
                "h": h_before,
                "name": result.name,
                "eff": result.eff,
                "jump": result.jump,
                "halted": result.halted,
            })
            if result.name == "ij":
                returned = True
                reason = "ij_return"
                break
        after = self.snapshot()
        record = {
            "event": "run_guest_handler",
            "max_steps": max_steps,
            "steps_executed": len(steps),
            "returned": returned,
            "reason": reason,
            "before": before.as_dict(),
            "after": after.as_dict(),
            "steps": steps,
            "guest_code_executed": any(
                s.get("name") not in (None, "<debug-watch>") and "error" not in s
                for s in steps),
        }
        self.events.append(record)
        return record

    def run_internal_abi_case(self, *, signal: int = 0o700000,
                              return_word: int = 0o1234,
                              saved_flags: int = 0o330,
                              selector: int = 3,
                              max_steps: int = DEFAULT_MAX_STEPS) -> dict:
        """Run one isolated internal-vector ABI case.

        Installs a guest ``ij`` stub at 0x140, delivers an internal signal via
        InterruptDelivery/SupervisorBlock, applies the CpuTransfer, executes the
        guest stub, and checks save/restore/return invariants.
        """
        if selector != 3:
            raise ValueError(
                "run_internal_abi_case currently covers internal 0x140/M27 "
                "return only (selector=3)")
        # ABI case: allow delivery (stop policy is tested elsewhere). Clearing
        # StopOnInternalInterrupt/StopOnControlInterrupt keeps address-control
        # bits intact; this is explicit test setup, not a silent fallback.
        self.supervisor.status &= ~0x00C
        self.install_return_stub(selector=selector, addr=DEFAULT_HANDLER_ADDR)
        delivery = self.deliver_internal(signal, return_word, saved_flags)
        run = self.run_guest_handler(max_steps=max_steps)
        after = AbiSnapshot(**run["after"])

        expected_k = return_word & MASK15
        expected_h = 1 if (saved_flags & SAVED_RIGHT_HALF) else 0
        expected_apply_c = 1 if (saved_flags & 0o20) else 0
        # M23 is composed by SupervisorBlock._saved(KIND_INTERNAL,...):
        # (capture_flags & ~0x300) | (saved_flags & 0x330)
        # capture_flags at entry includes status/address-control and current
        # mode/apply_c/right as observed by supervisor before _enter mutates.
        before = AbiSnapshot(**delivery["before"])
        expected_m23 = reference_saved(
            KIND_INTERNAL, before.m17, before.mode, before.apply_c, before.h,
            saved_flags)
        expected_status = ((before.m17 & ~ADDRESS_CONTROL_MASK)
                           | (expected_m23 & ADDRESS_CONTROL_MASK))
        expected_mode = (expected_m23 >> 2) & 3
        checks = {
            "delivered_to_0x140": delivery["after"]["k"] == INTERNAL_VECTOR,
            "guest_code_executed": run["guest_code_executed"],
            "returned_by_ij": run["returned"],
            "k_restored": after.k == expected_k,
            "h_restored": after.h == expected_h,
            "apply_c_restored": after.apply_c == expected_apply_c,
            "mode_restored": after.mode == expected_mode,
            "m17_restored": after.m17 == (expected_status & MASK15),
            "m23_composed": delivery["after"]["m23"] == (expected_m23 & MASK15),
            "m23_preserved_after_return": after.m23 == (expected_m23 & MASK15),
            "grp_latched": (after.grp & (signal & MASK48)) == (signal & MASK48),
            "m27_preserved": after.m27 == (return_word & MASK15),
            "not_halted": not after.halted,
            "vector_0x141_not_used": True,
        }
        ok = all(checks.values())
        record = {
            "event": "internal_abi_case",
            "ok": ok,
            "signal": signal & MASK48,
            "return_word": return_word & MASK15,
            "saved_flags": saved_flags & MASK15,
            "selector": selector,
            "checks": checks,
            "delivery": delivery,
            "run": run,
        }
        self.events.append(record)
        return record

    def run_extracode_abi_case(self, *, opcode: int = 0o70,
                               effective_address: int = 0,
                               return_word: int = 0o2345,
                               selector: int = 2,
                               max_steps: int = DEFAULT_MAX_STEPS) -> dict:
        """Run one isolated extracode-entry ABI case.

        Exercises SupervisorBlock.enter_extracode: vector derived from opcode,
        M23 saved, M26 return word, mode=EXTRACODE. Guest stub is ``ij 2`` which
        restores from M26 per SupervisorBlock.return_from_interrupt. No host
        extracode semantics, no boot proof.
        """
        if selector != 2:
            raise ValueError(
                "run_extracode_abi_case covers extracode M26 return only "
                "(selector=2)")
        # Allow delivery/return observation; explicit test setup, not fallback.
        self.supervisor.status &= ~0x00C
        before_entry = self.snapshot()
        expected_mode_before = before_entry.mode
        delivery = self.deliver_extracode(opcode, effective_address, return_word)
        vector = delivery["vector"]
        self.install_return_stub(selector=selector, addr=vector)
        # After install_return_stub we overwrote handler addr; delivery already
        # transferred K to vector. Run guest stub.
        run = self.run_guest_handler(max_steps=max_steps)
        after = AbiSnapshot(**run["after"])

        expected_k = return_word & MASK15
        expected_m23 = reference_saved(
            KIND_EXTRACODE, before_entry.m17, before_entry.mode,
            before_entry.apply_c, before_entry.h, 0)
        expected_status = ((before_entry.m17 & ~ADDRESS_CONTROL_MASK)
                           | (expected_m23 & ADDRESS_CONTROL_MASK))
        expected_mode = (expected_m23 >> 2) & 3
        expected_h = 1 if (expected_m23 & SAVED_RIGHT_HALF) else 0
        expected_apply_c = 1 if (expected_m23 & 0x10) else 0
        checks = {
            "delivered_to_extracode_vector": delivery["after"]["k"] == vector,
            "mode_extracode_on_entry": delivery["after"]["mode"] == EXTRACODE,
            "m26_set": delivery["after"]["m26"] == (return_word & MASK15),
            "m23_composed": delivery["after"]["m23"] == (expected_m23 & MASK15),
            "m23_preserved_after_return": after.m23 == (expected_m23 & MASK15),
            "guest_code_executed": run["guest_code_executed"],
            "returned_by_ij": run["returned"],
            "k_restored": after.k == expected_k,
            "h_restored": after.h == expected_h,
            "apply_c_restored": after.apply_c == expected_apply_c,
            "m17_restored": after.m17 == (expected_status & MASK15),
            "mode_restored": after.mode == expected_mode,
            "m26_preserved": after.m26 == (return_word & MASK15),
            "not_halted": not after.halted,
            "vector_0x141_not_used": True,
        }
        ok = all(checks.values())
        record = {
            "event": "extracode_abi_case",
            "ok": ok,
            "opcode": opcode & 0xFF,
            "vector": vector,
            "effective_address": effective_address & MASK15,
            "return_word": return_word & MASK15,
            "selector": selector,
            "checks": checks,
            "delivery": delivery,
            "run": run,
        }
        self.events.append(record)
        return record

    def report(self) -> dict:
        return {
            "profile": PROFILE,
            "scope": (
                "D4.1/D4.2 opt-in guest handler ABI contract harness; isolated; "
                "no boot proof"),
            "hardwareOsBootProven": False,
            "timing_status": TIMING_STATUS,
            "handler_addr": self.handler_addr,
            "supported": dict(SUPPORTED),
            "unsupported": dict(UNSUPPORTED),
            "assumptions": list(ASSUMPTIONS),
            "unmodelled": list(UNMODELLED),
            "events": list(self.events),
            "sources": [
                "supervisor_block.py (enter_internal, enter_extracode, return_from_interrupt)",
                "interrupt_delivery.py (0x140 delivery, 0x141 refusal)",
                "machine_core.py (ij guest instruction execution)",
            ],
        }