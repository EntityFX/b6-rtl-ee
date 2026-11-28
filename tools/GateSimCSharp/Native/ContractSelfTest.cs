using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace EntityFX.Besm6.GateSim.Native;

/// <summary>
/// Deterministic vectors across the new native contracts.  The Python oracle
/// in tests/test_gatesim_hardware_contracts.py reproduces the same lines; a
/// matching hash is contract parity, not a guest boot or verified machine run.
/// </summary>
public static class ContractSelfTest
{
    public static ContractSelfTestResult Run()
    {
        var lines = new List<string>();

        ulong[] dataWords = { 0, 1, 0x0123_4567_89ABUL, 0xFFFF_FFFF_FFFFUL, 0x8000_0000_0001UL };
        foreach (ulong data in dataWords)
        foreach (bool invertLeft in new[] { false, true })
        foreach (bool invertRight in new[] { false, true })
        {
            ulong raw = ControlBits50.Form(data, invertLeft, invertRight);
            IReadOnlyDictionary<string, object> described = ControlBits50.Describe(raw);
            bool left = (bool)described["left_control"];
            bool right = (bool)described["right_control"];
            bool leftValid = (bool)described["valid_instruction_left"];
            bool rightValid = (bool)described["valid_instruction_right"];
            bool operand = (bool)described["valid_operand"];
            lines.Add($"w50:{raw:x}:{Bit(left)}{Bit(right)}{Bit(leftValid)}{Bit(rightValid)}{Bit(operand)}");
        }

        ulong[] controls =
        {
            0,
            1UL << HardwareIo.ReadBit | 24UL << HardwareIo.UnitShift,
            1UL << HardwareIo.SectIoBit | 1UL << HardwareIo.ReadBit | 17UL << HardwareIo.UnitShift,
            1UL << HardwareIo.PhysIoBit | 17UL << HardwareIo.UnitShift,
            1UL << HardwareIo.SeekBit | 24UL << HardwareIo.UnitShift,
            24UL << HardwareIo.UnitShift | 1024,
            40UL << HardwareIo.UnitShift,
            1UL << HardwareIo.RawSectBit | 1UL << HardwareIo.SectIoBit | 1UL << HardwareIo.ReadBit,
        };
        foreach (ulong control in controls)
        {
            E70Transfer transfer = HardwareIo.DecodeE70(control);
            string fields = string.Join(':', new object[]
            {
                Bit(transfer.IsRead), Bit(transfer.PhysIo), Bit(transfer.SectIo),
                Bit(transfer.RawSect), transfer.Unit.ToString(), transfer.Tract.ToString(),
                transfer.Sector.ToString(), transfer.Paragraph.ToString(),
                transfer.MemPage.ToString(), transfer.MemAddress.ToString(),
                transfer.Words.ToString(), transfer.Device, Bit(transfer.MappedDisk),
                Bit(transfer.RawValid), transfer.Zone.ToString(), Bit(transfer.Seek),
            });
            string decision;
            try
            {
                E70Exchange exchange = HardwareIo.PlanE70(transfer);
                decision = string.Join(':', new[]
                {
                    exchange.Route, exchange.Unit.ToString(),
                    exchange.EngineUnitOrController.ToString(),
                    (exchange.Channel ?? -1).ToString(),
                    (exchange.Controller ?? -1).ToString(),
                    exchange.MemAddress.ToString(), exchange.Words.ToString(),
                    exchange.WordsPlanned.ToString(), $"{exchange.ReadyBit:x}",
                });
            }
            catch (UnsupportedExtracodeException error)
            {
                decision = "refused:" + RefusalCode(error.Reason);
            }
            lines.Add($"e70:{control:x}:{fields}:{decision}");
        }

        foreach (string name in new[] { "*50", "*57", "*64", "*74" })
        {
            bool refused = false;
            bool halt = false;
            try
            {
                ExtracodeDecision result = HardwareIo.Dispatch(name, 0);
                halt = result.Halt;
            }
            catch (UnsupportedExtracodeException)
            {
                refused = true;
            }
            lines.Add($"extracode:{name}:{Bit(refused)}{Bit(halt)}");
        }

        var irq = new UvuInterruptController();
        irq.RaiseExternal((1UL << 24) | (1UL << 30));
        irq.SetExternalMask((1UL << 24) | (1UL << 30));
        lines.Add(IrqLine(irq, 1));
        irq.AckExternal(1UL << 24);
        lines.Add(IrqLine(irq, 2));
        irq.DriveWiredExternal(UvuInterruptController.Drum1Free, true);
        irq.AckExternal(0);
        lines.Add(IrqLine(irq, 3));
        irq.DriveWiredExternal(UvuInterruptController.Drum1Free, false);
        irq.SetPeripheralMask(3);
        irq.ObserveDevice(24, 3, write: true);
        irq.ObserveDevice(25, 1UL << 14, write: true);
        lines.Add(IrqLine(irq, 4));
        irq.ObserveRegister(UvuInterruptController.RegInterruptAck, 0, write: true);
        lines.Add(IrqLine(irq, 5));
        bool aliasWriteRefused = false;
        try { irq.ObserveRegister(UvuInterruptController.RegInterruptReadAlias, 0, write: true); }
        catch (UvuPortException) { aliasWriteRefused = true; }
        lines.Add($"irq:refusal:{Bit(aliasWriteRefused)}");

        var dram = new DramController();
        dram.EnqueueRead(0);
        dram.EnqueueWrite(7);
        for (int tick = 0; tick < 12; tick++)
        {
            MemoryGrant? grant = dram.Tick();
            lines.Add(grant is null
                ? $"dram:{tick}:-"
                : $"dram:{tick}:{grant.Kind}:{grant.Bank}:{grant.Row}:"
                  + $"{grant.StartTick}:{grant.DoneTick}:{grant.Address?.ToString() ?? "-"}:"
                  + $"{grant.RefreshIndex?.ToString() ?? "-"}");
        }
        lines.Add($"dram:events:{dram.Events.Count}:{string.Join(',', dram.Events.Select(e => e.Signal))}");

        string guestHash = SupervisorAbi.DigestWords(new ulong[] { 0x0123_4567_89AB, 0x0000_0000_0042 });
        using JsonDocument guestDocument = JsonDocument.Parse(JsonSerializer.Serialize(new
        {
            schema = SupervisorAbi.GuestMapSchema,
            verified = false,
            installable = false,
            control_bits = SupervisorAbi.ControlBitsAbsent,
            word_encoding = "hex48-lowercase",
            byte_format = "word48-be6",
            status_vocab = new[] { SupervisorAbi.StatusExtracted, SupervisorAbi.StatusBlocked },
            vectors = new object[]
            {
                new
                {
                    status = SupervisorAbi.StatusExtracted,
                    vector = 0x140,
                    opcode = (int?)null,
                    entry = 0x140,
                    words = new[] { "0123456789ab", "000000000042" },
                    sha256 = guestHash,
                    return_ij = 3,
                    evidence = "self-test data only",
                },
                new { status = SupervisorAbi.StatusBlocked, vector = 0x141 },
            },
        }));
        SortedDictionary<int, GuestVectorEntry> map = SupervisorAbi.LoadGuestMap(guestDocument.RootElement);
        bool extractedRefused = false;
        try { SupervisorAbi.PrepareInstalledDispatch(0x140, map); }
        catch (GuestVectorUnavailableException) { extractedRefused = true; }
        GuestVectorEntry extracted = map[0x140];
        var installedMap = new Dictionary<int, GuestVectorEntry>
        {
            [0x140] = extracted with { Status = SupervisorAbi.EntryInstalled, GuestWordsInstalled = true },
        };
        GuestDispatch dispatch = SupervisorAbi.PrepareInstalledDispatch(0x140, installedMap);
        lines.Add($"guest:0x140:{map.Count}:{dispatch.Vector:x}:{dispatch.Executor}:"
            + $"{Bit(dispatch.HostCallback)}{Bit(extractedRefused)}");

        byte[] bytes = Encoding.UTF8.GetBytes(string.Join('\n', lines) + "\n");
        return new ContractSelfTestResult(lines.Count, lines.ToArray(),
            Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant());
    }

    private static string IrqLine(UvuInterruptController irq, int step) =>
        $"irq:{step}:{irq.External:x}:{irq.ExternalMask:x}:{irq.PendingExternal:x}";

    private static int Bit(bool value) => value ? 1 : 0;

    private static string RefusalCode(string reason)
    {
        if (reason.Contains("MapDrumToDisk")) return "mapped_disk";
        if (reason.Contains("drum unit")) return "drum_unit";
        if (reason.Contains("disk unit")) return "disk_unit";
        if (reason.Contains("seek")) return "seek";
        if (reason.Contains("zone")) return "zone";
        return "other";
    }
}

public sealed record ContractSelfTestResult(
    int Vectors, IReadOnlyList<string> Lines, string OutputSha256);
