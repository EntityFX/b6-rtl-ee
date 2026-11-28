using EntityFX.Besm6.GateSim.Host;

namespace EntityFX.Besm6.GateSim.Native;

/// <summary>
/// Hardware-side I/O contracts ported from chips/uvu_block.py, uvu_adapter.py
/// and chips/hardware_io_path.py.  The hosted E57/E50 services have no hardware
/// implementation in this repository; they are refused with an explicit reason
/// instead of being silently executed or reported as success.
/// </summary>
public static class HardwareIo
{
    public const int ReadBit = 39;
    public const int PhysIoBit = 38;
    public const int SectIoBit = 47;
    public const int RawSectBit = 35;
    public const int SeekBit = 40;
    public const int UnitShift = 12;
    public const int UnitMask = 0x3F;
    public const int TractMask = 0x1F;
    public const int SectorShift = 6;
    public const int ParagraphShift = 24;
    public const int MemPageShift = 30;
    public const int DrumUnits = 24;
    public const int MappedDrumUnit = 17;
    public const int DiskUnitBase = 24;
    public const int DiskUnitLimit = 40;
    public const int DiskZoneLimit = 1024;

    public const ulong Channel3Free = 1UL << 28;
    public const ulong Channel4Free = 1UL << 27;
    public const ulong Drum1Free = 1UL << 45;
    public const ulong Drum2Free = 1UL << 44;

    public static E70Transfer DecodeE70(ulong control)
    {
        if (control > ControlBits50.Mask48)
            throw new ArgumentOutOfRangeException(nameof(control), "E70 control word must fit 48 bits");
        int unit = (int)((control >> UnitShift) & UnitMask);
        bool isRead = (control & (1UL << ReadBit)) != 0;
        bool physIo = (control & (1UL << PhysIoBit)) != 0;
        bool sectIo = (control & (1UL << SectIoBit)) != 0;
        bool rawSect = (control & (1UL << RawSectBit)) != 0;
        int tract = (int)(control & TractMask);
        int sector = (int)((control >> SectorShift) & 3);
        int paragraph = (int)((control >> ParagraphShift) & 3);
        int memPage = (int)((control >> MemPageShift) & 0x1F);
        int memAddress = memPage << 10;
        if (sectIo) memAddress += paragraph << 8;
        if (rawSect && sectIo)
        {
            ulong raw = control & 0xFFF;
            sector = (int)(raw & 3);
            tract = (int)((raw >> 2) & TractMask);
        }
        return new E70Transfer(
            control, isRead, physIo, sectIo, rawSect, unit, tract, sector,
            paragraph, memPage, memAddress,
            sectIo ? 256 : 1024,
            unit < DrumUnits ? "drum" : "host",
            physIo && unit >= MappedDrumUnit,
            rawSect && sectIo,
            (int)(control & 0xFFF),
            (control & (1UL << SeekBit)) != 0);
    }

    /// <summary>
    /// Route a decoded E70 word to the two logical channels/drum controllers.
    /// Routing is adapter policy, not a chip passport; unsupported units and
    /// MapDrumToDisk are rejected before any silent no-op can hide them.
    /// </summary>
    public static E70Exchange PlanE70(
        E70Transfer transfer, IReadOnlyDictionary<int, MountedMedia>? mounted = null)
    {
        if (transfer.MappedDisk)
            throw new UnsupportedExtracodeException("*70",
                "physIo/MapDrumToDisk is a C# hosted policy and has no hardware path");

        if (transfer.Device == "drum")
        {
            if (transfer.Unit >= 2)
                throw new UnsupportedExtracodeException("*70",
                    $"E70 drum unit {transfer.Unit} has no image; only units 0 and 1 are attached");
            ulong readyBit = transfer.Unit == 0 ? Drum1Free : Drum2Free;
            int serviceWords = transfer.SectIo ? 2 : 8;
            CheckReadOnly(transfer, mounted, transfer.Unit);
            return new E70Exchange("drum", transfer.Unit, transfer.Unit, null,
                transfer.Unit, transfer.Zone, transfer.Sector, transfer.MemAddress,
                transfer.IsRead, transfer.Words, serviceWords + transfer.Words, readyBit);
        }

        if (transfer.Unit < DiskUnitBase || transfer.Unit >= DiskUnitLimit)
            throw new UnsupportedExtracodeException("*70",
                $"E70 disk unit {transfer.Unit} is not supported; this route maps units 24..39");
        if (transfer.Seek)
            throw new UnsupportedExtracodeException("*70",
                "E70 disk seek (bit 40) is not a data transfer and is not modelled");
        if (transfer.Zone >= DiskZoneLimit)
            throw new UnsupportedExtracodeException("*70",
                $"E70 disk zone {transfer.Zone} cannot be encoded by the channel");
        int engineUnit = transfer.Unit - DiskUnitBase;
        int channel = engineUnit / 8;
        ulong channelReady = channel == 0 ? Channel3Free : Channel4Free;
        CheckReadOnly(transfer, mounted, transfer.Unit);
        // The C# E70 disk path always moves a full zone; sectIo is ignored here.
        const int diskWords = 1024;
        return new E70Exchange("disk", transfer.Unit, engineUnit, channel, null,
            transfer.Zone, transfer.Sector, transfer.MemAddress, transfer.IsRead,
            diskWords, 8 + diskWords, channelReady);
    }

    private static void CheckReadOnly(
        E70Transfer transfer, IReadOnlyDictionary<int, MountedMedia>? mounted, int unit)
    {
        if (transfer.IsRead || mounted is null
            || !mounted.TryGetValue(unit, out MountedMedia? media) || !media.ReadOnly)
            return;
        throw new UnsupportedExtracodeException("*70",
            $"unit {unit} is read-only for this write");
    }

    /// <summary>
    /// Only *70 and the *74 ABI halt have hardware-side behaviour in this
    /// project.  E57/E50 and every hosted service are explicitly refused.
    /// </summary>
    public static string RefuseHostedExtracode(string name) => name switch
    {
        "*50" => "hosted math service; no hardware math extracode path in this slice",
        "*51" => "hosted math elementary function; no hardware path",
        "*52" => "hosted math elementary function; no hardware path",
        "*53" => "hosted math elementary function; no hardware path",
        "*54" => "hosted math elementary function; no hardware path",
        "*55" => "hosted math elementary function; no hardware path",
        "*56" => "hosted math elementary function; no hardware path",
        "*57" => "hosted tape/file mount service (E57); no hardware path in this slice",
        "*60" => "reserved extracode; no C# handler semantics, no hardware path",
        "*61" => "hosted terminal service; console ports are not the E61 protocol",
        "*62" => "reserved extracode; no C# handler semantics, no hardware path",
        "*63" => "hosted system service; its subcommand table is not a device",
        "*64" => "hosted print/formatting service; console ports are not the E64 contract",
        "*65" => "hosted system service; ALLTOISO table is not modelled",
        "*66" => "reserved extracode; no C# handler semantics, no hardware path",
        "*67" => "hosted debug-watch service; no hardware path",
        "*71" => "hosted terminal service; no hardware path",
        "*72" => "hosted system service; no hardware path",
        "*73" => "hosted no-op service; no hardware path",
        "*75" => "hosted system service (store A into M14); no hardware path",
        "*76" => "hosted system service; no hardware path",
        "*200" => "hosted no-op service (E20); no hardware path",
        "*210" => "hosted semaphore no-op service (E21); no hardware path",
        _ => "no hardware service is modelled for this extracode; the hosted BlockIo/DubnaIO path is not substituted",
    };

    public static ExtracodeDecision Dispatch(string name, ulong control,
        IReadOnlyDictionary<int, MountedMedia>? mounted = null)
    {
        if (name == "*70")
        {
            E70Transfer transfer = DecodeE70(control);
            return new ExtracodeDecision(name, true, false,
                PlanE70(transfer, mounted), "E70 route planned; no guest execution");
        }
        if (name == "*74")
            return new ExtracodeDecision(name, true, true, null,
                "*74: ABI halt/exception; no device and no host service");
        throw new UnsupportedExtracodeException(name, RefuseHostedExtracode(name));
    }
}

public sealed class UnsupportedExtracodeException : Exception
{
    public string Name { get; }
    public string Reason { get; }

    public UnsupportedExtracodeException(string name, string reason)
        : base($"{name}: {reason}")
    {
        Name = name;
        Reason = reason;
    }
}

public sealed record E70Transfer(
    ulong Control, bool IsRead, bool PhysIo, bool SectIo, bool RawSect,
    int Unit, int Tract, int Sector, int Paragraph, int MemPage, int MemAddress,
    int Words, string Device, bool MappedDisk, bool RawValid, int Zone, bool Seek);

public sealed record E70Exchange(
    string Route, int Unit, int EngineUnitOrController, int? Channel,
    int? Controller, int Zone, int Sector, int MemAddress, bool IsRead,
    int Words, int WordsPlanned, ulong ReadyBit);

public sealed record ExtracodeDecision(
    string Name, bool Accepted, bool Halt, E70Exchange? Exchange, string Reason);
