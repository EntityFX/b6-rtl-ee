using System.Security.Cryptography;
using System.Text;
using EntityFX.Besm6.GateSim.Native;

namespace EntityFX.Besm6.GateSim.Host;

/// <summary>
/// Explicitly opted-in hosted extracode boundary for the native contour.  It is
/// a direct port of chips/block_io.py + harness/dubna.py using only the images
/// embedded in a CSharpBridge fixture.  E50..E56 math is a hosted diagnostic
/// service and is never presented as hardware; all services are reached only
/// through the native machine's explicit extracode dispatch.
/// </summary>
public sealed class NativeIo
{
    private const ulong Mask48 = 0xFFFF_FFFF_FFFFUL;

    private const int GSpace = 0x0F;
    private const int GEndOfInfo = 0x7A;
    private const int GEof = 0xFF;
    private const int GNewline = 0x8C;
    private const int GCr = 0x7D;
    private const int GNewPage = 0x81;
    private const int GSetPos = 0x7B;
    private const int GSetPos2 = 0x80;
    private const int GEoln = 0x7C;
    private const int GRepeat = 0xB5;
    private const int GOverprint = 0x8A;
    private const int GNullWidth = 0x63;
    private const int GNullWidth2 = 0xE1;

    private static readonly int[] GostToUnicode = BuildGostMap();

    private readonly Memory48 _memory;
    private readonly StringBuilder _output = new();
    private readonly List<string> _unhandled = new();
    private readonly Dictionary<int, MountedMedia> _mounts = new();
    private readonly Dictionary<int, MutableImage> _images = new();
    private readonly Dictionary<int, MutableImage> _drums = new();
    private readonly Dictionary<int, Dictionary<int, ulong>> _scratchDisks = new();
    private readonly HashSet<int> _readOnlyUnits = new();
    private readonly Dictionary<int, long> _volumeByUnit = new();
    private readonly Dictionary<long, int> _unitByVolume = new();
    private readonly Dictionary<long, MountedMedia> _mediaByVolume = new();
    private readonly List<string> _hostFilePaths = new();
    private readonly string? _hostFileDirectory;
    private readonly string _disk24FixtureHash = Hash(Array.Empty<byte>());

    private ulong[]? _mappedDiskWords;
    private NativeCpuState? _cpu;
    private NativeMathService? _math;

    private int _position;
    private int _skip;
    private int[] _line = Enumerable.Repeat(GSpace, 128).ToArray();
    private bool _lineDirty;
    private bool _overprint;
    private int _lineCount;
    private bool _finished;

    public NativeIo(GateFixture fixture)
    {
        ArgumentNullException.ThrowIfNull(fixture);
        _memory = fixture.Memory;
        string hostDirectory = Path.Combine(fixture.Directory, "host-files");
        _hostFileDirectory = Directory.Exists(hostDirectory) ? hostDirectory : null;
        foreach (MountedMedia media in fixture.Media)
        {
            _mounts[media.Unit] = media;
            _images[media.Unit] = new MutableImage(media.Image.Data.ToArray());
            if (media.Kind.Equals("Disk", StringComparison.OrdinalIgnoreCase))
            {
                _volumeByUnit[media.Unit] = media.VolumeId;
                _unitByVolume[media.VolumeId] = media.Unit;
                _mediaByVolume[media.VolumeId] = media;
                if (media.ReadOnly) _readOnlyUnits.Add(media.Unit);
                if (media.Unit == 24)
                {
                    _mappedDiskWords = WordsFromBytes(media.Image.Data);
                    _disk24FixtureHash = media.Sha256;
                }
            }
            else if (media.Kind.Equals("Drum", StringComparison.OrdinalIgnoreCase))
            {
                _drums[media.Unit] = new MutableImage(media.Image.Data.ToArray());
            }
        }
    }

    /// <summary>Bind the hosted *50 service to the native machine state.</summary>
    internal void Attach(NativeCpuState cpu)
    {
        ArgumentNullException.ThrowIfNull(cpu);
        _cpu = cpu;
        _math = new NativeMathService(cpu, RawRead, RawWrite);
    }

    /// <summary>Text accumulated by E64 so far.  Call <see cref="Finish"/> once at end of run.</summary>
    public string OutputText => _output.ToString();

    public IReadOnlyList<string> Unhandled => _unhandled;

    /// <summary>True when *74 requested a halt, independently of the ISA's own halt flag.</summary>
    internal bool HaltRequested { get; private set; }

    /// <summary>Jump address requested by *67, consumed by the machine after a half-step.</summary>
    internal int? PendingJump { get; private set; }

    /// <summary>Set when an extracode wrote guest memory through this boundary.</summary>
    internal bool MemoryDirty { get; private set; }

    internal bool ConsumeMemoryDirty()
    {
        bool dirty = MemoryDirty;
        MemoryDirty = false;
        return dirty;
    }

    internal void ClearPendingJump() => PendingJump = null;

    /// <summary>
    /// Record the bare extracode name (as harness/dubna.py does).  The reason is
    /// intentionally not part of the observable list; it is documented at the
    /// refusal site so no unsupported service can be mistaken for success.
    /// </summary>
    internal void RefuseUnsupported(string name, string reason)
    {
        _ = reason;
        if (!_unhandled.Contains(name)) _unhandled.Add(name);
    }

    /// <summary>Flush the printer line buffer exactly once, as harness/dubna.py does after a run.</summary>
    public void Finish()
    {
        if (_finished) return;
        _finished = true;
        if (_lineDirty) EmitLine();
        if (_lineCount > 0)
        {
            _output.Append('\n');
            _lineCount = 0;
        }
    }

    /// <summary>Extracode dispatcher.  A non-null result is a guest jump address.</summary>
    public ulong? Handle(string name, int eff, NativeCpuState cpu)
    {
        ArgumentNullException.ThrowIfNull(name);
        ArgumentNullException.ThrowIfNull(cpu);
        string code = name.StartsWith('*') ? name[1..] : name;
        int sub = eff & 0x7FFF;
        switch (code)
        {
            case "64":
                E64(cpu, eff);
                return null;
            case "50":
                MathService.Execute();
                return null;
            case "51":
            case "52":
            case "53":
            case "54":
            case "55":
            case "56":
                MathService.Execute(code[1] - '0' - 50);
                return null;
            case "57":
                E57(eff);
                return null;
            case "61":
                if (sub == 32767)
                    throw new NotSupportedException("*61 plotter output is not ported");
                cpu.A = 0;
                return null;
            case "63":
            case "65":
                SystemExtracode("*" + code, sub);
                return null;
            case "70":
                E70(cpu, eff);
                return null;
            case "74":
                HaltRequested = true;
                return null;
            case "75":
                if (sub != 0) RawWrite(sub, cpu.A);
                return null;
            case "67":
                // C# E67 arms a debug watch and transfers to xfer.  The native
                // contour has no debug watch; the guest transfer is preserved.
                return (ulong)(uint)((RawRead(eff) >> 24) & 0x7FFF);
            case "20":
            case "21":
            case "73":
                return null;
            case "72":
                if (sub == 4 || sub >= 8) return null;
                throw new NotSupportedException($"*72 subcommand {Convert.ToString(sub, 8)} is not ported");
            case "76":
                if (sub == 0 || sub == 1 || sub >= 10) return null;
                throw new NotSupportedException($"*76 subcommand {Convert.ToString(sub, 8)} is not ported");
            default:
                AddUnhandled(name, "no native service handler");
                return null;
        }
    }

    public IReadOnlyDictionary<int, string> DrumHashes()
    {
        var result = new Dictionary<int, string>();
        foreach ((int unit, MutableImage image) in _drums.OrderBy(item => item.Key))
            result[unit] = Hash(image.Bytes);
        return result;
    }

    // RELEASE removes the mount, but an unchanged read-only fixture disk must
    // still be present in the final media inventory (CBridge exports only changed media).
    public string Disk24Sha256() =>
        _images.TryGetValue(24, out MutableImage? image)
            ? Hash(image.Bytes)
            : _disk24FixtureHash;

    private void AddUnhandled(string name, string reason) =>
        RefuseUnsupported(name, reason);

    private NativeMathService MathService =>
        _math ?? throw new InvalidOperationException("Native *50 service is not attached");

    private ulong RawRead(int address) =>
        _memory.Read((uint)(address & 0x7FFF)) & Mask48;

    private void RawWrite(int address, ulong value)
    {
        _memory.Write((uint)(address & 0x7FFF), value & Mask48);
        MemoryDirty = true;
    }

    private static ulong[] WordsFromBytes(byte[] bytes)
    {
        var words = new ulong[bytes.Length / 6];
        for (int index = 0; index < words.Length; index++)
        {
            ulong word = 0;
            for (int byteIndex = 0; byteIndex < 6; byteIndex++)
                word = (word << 8) | bytes[index * 6 + byteIndex];
            words[index] = word & Mask48;
        }
        return words;
    }

    private void SystemExtracode(string name, int sub)
    {
        ulong? value;
        if (name == "*63")
        {
            value = sub switch
            {
                1 => 206,
                3 => null,
                4 => 206,
                7 => 5UL << 33,
                322 => 1024,
                324 => 0,
                379 => 2048,
                381 => 2560,
                450 => 0,
                452 => 1UL << 43,
                496 => 1536,
                497 => 1536,
                501 => 116888797660524,
                502 => 87149724850530,
                1024 => 342391,
                1536 or 1537 or 1544 or 1545 or 2048 => 0,
                12273 => null,
                _ => throw new NotSupportedException($"*63 subcommand {Convert.ToString(sub, 8)} is not ported"),
            };
        }
        else
        {
            if (sub >= 3072 && sub < 3200)
                throw new NotSupportedException("*65 ALLTOISO table is not ported");
            if (sub >= 4608 && sub < 4624)
            {
                value = 0;
            }
            else if (sub >= 448 && sub < 496)
            {
                value = 1UL << (495 - sub);
            }
            else
            {
                value = sub switch
                {
                    1 or 2 or 3 or 4 or 5 or 6 or 7 => 0,
                    322 => 1024,
                    342 => 3072,
                    368 => 2560,
                    372 => 512,
                    381 => 4608,
                    382 => 3584,
                    496 => 0x800000600,
                    497 => 2048,
                    498 => 4096,
                    500 => 0x82828F5C28F6,
                    502 => 0x4F4320645962,
                    514 => 233475,
                    1024 or 1536 or 1537 or 1541 or 2048 or 2561 => 0,
                    _ => throw new NotSupportedException($"*65 subcommand {Convert.ToString(sub, 8)} is not ported"),
                };
            }
        }
        if (value.HasValue && _cpu is not null) _cpu.A = value.Value & Mask48;
    }

    private static ulong ReadWord(MutableImage? image, int index)
    {
        if (image is null) return 0;
        EnsureCapacity(image, index);
        int offset = index * 6;
        ulong word = 0;
        for (int byteIndex = 0; byteIndex < 6; byteIndex++)
            word = (word << 8) | image.Bytes[offset + byteIndex];
        return word & Mask48;
    }

    private static void WriteWord(MutableImage image, int index, ulong word)
    {
        EnsureCapacity(image, index);
        int offset = index * 6;
        word &= Mask48;
        for (int byteIndex = 0; byteIndex < 6; byteIndex++)
            image.Bytes[offset + byteIndex] = (byte)(word >> (40 - 8 * byteIndex));
    }

    private static void EnsureCapacity(MutableImage image, int index)
    {
        int needed = checked((index + 1) * 6);
        if (image.Bytes.Length < needed)
        {
            byte[] bytes = image.Bytes;
            Array.Resize(ref bytes, needed);
            image.Bytes = bytes;
        }
    }

    private static string Hash(byte[] bytes) =>
        Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    // ── memory and printer buffer ────────────────────────────────────────────

    private ulong Read(NativeCpuState cpu, int address)
    {
        _ = cpu;
        return RawRead(address);
    }

    private void Write(NativeCpuState cpu, int address, ulong value)
    {
        _ = cpu;
        RawWrite(address, value);
    }

    private int GetByte(NativeCpuState cpu, int address, int index) =>
        (int)((Read(cpu, address) >> (40 - 8 * index)) & 0xFF);

    private void PutChar(int ch)
    {
        if (_position >= 128) EmitLine();
        if (ch != GSpace)
        {
            if (_lineDirty && !_overprint)
            {
                int save = _position;
                EmitLine();
                _position = save;
            }
            if (_overprint && _line[_position] != GSpace)
            {
                FlushLine();
                _output.Append('\\');
            }
            _line[_position] = ch & 0xFF;
        }
        _position++;
    }

    private void FlushLine()
    {
        if (_skip < 0) _output.Append('\f');
        else if (_skip > 0) _output.Append('\n', _skip);
        _skip = 1;
        int limit = _line.Length;
        while (limit > 0 && _line[limit - 1] == GSpace) limit--;
        if (limit > 0)
        {
            for (int index = 0; index < limit; index++)
                _output.Append(GostChar(_line[index]));
            _lineCount++;
        }
        _line = Enumerable.Repeat(GSpace, 128).ToArray();
    }

    private void EmitLine()
    {
        FlushLine();
        _position = 0;
        _overprint = false;
        _lineDirty = false;
    }

    private static string GostChar(int code)
    {
        int value = GostToUnicode[code & 0xFF];
        return value == 0 ? " " : char.ConvertFromUtf32(value);
    }

    // ── E64 printer ──────────────────────────────────────────────────────────

    private void E64(NativeCpuState cpu, int aex)
    {
        if (aex == 0 || aex == 1) return;
        ulong ptr = Read(cpu, aex);
        int startReg = (int)((ptr >> 44) & 0xF);
        int startAddr = (int)((ptr >> 24) & 0x7FFF);
        int endReg = (int)((ptr >> 20) & 0xF);
        int endAddr = (int)(ptr & 0x7FFF);
        int flags = (int)((ptr >> 39) & 0x1F);
        int start = (startAddr + Register(cpu, startReg)) & 0x7FFF;
        int end = (endAddr + Register(cpu, endReg)) & 0x7FFF;
        if (start == 0) return;
        if (end <= start) end = 0;
        if ((flags & 8) != 0)
        {
            E64Dubna(cpu, start, end);
            return;
        }

        int ctl = (aex + 1) & 0x7FFF;
        while (ctl != 0)
        {
            ulong info = Read(cpu, ctl);
            ctl = (ctl + 1) & 0x7FFF;
            int fmt = (int)((info >> 44) & 0xF);
            int offset = (int)((info >> 36) & 0x7F);
            int digits = (int)((info >> 24) & 0x7F);
            bool finish = ((info >> 23) & 1) != 0;
            int skip = (int)((info >> 20) & 7);
            int width = (int)((info >> 12) & 0x7F);
            int repeat = (int)(info & 0x7F);
            _position = offset;
            int before = start;
            start = fmt switch
            {
                0 or 8 => E64Gost(cpu, start, end),
                1 or 5 or 9 or 13 => E64Instructions(cpu, start, end, width, repeat),
                2 or 10 => E64Octal(cpu, start, end, digits, width, repeat),
                3 or 11 => E64Real(cpu, start, end, digits, width, repeat),
                4 or 12 => E64Itm(cpu, start, end),
                _ => E64Hex(cpu, start, end, digits, width, repeat),
            };
            if (end != 0 && start != 0 && start == before) break;
            if (finish)
            {
                if (end != 0 && start <= end) continue;
                if (_position != 0)
                {
                    if (!_overprint && (_lineDirty || skip > 0)) EmitLine();
                    else
                    {
                        _lineDirty = true;
                        _overprint = false;
                    }
                }
                if (skip != 0) _skip = skip + 1;
                break;
            }
            if (end != 0 && start > end)
            {
                EmitLine();
                break;
            }
        }
    }

    private int E64Gost(NativeCpuState cpu, int start, int end)
    {
        int addr = start & 0x7FFF;
        int idx = 0;
        int last = GSpace;
        while (addr != 0)
        {
            if (end != 0 && addr == ((end + 1) & 0x7FFF)) return addr;
            int ch = GetByte(cpu, addr, idx);
            idx++;
            if (idx == 6)
            {
                idx = 0;
                addr = (addr + 1) & 0x7FFF;
            }
            if (ch == GEof || ch == GEndOfInfo || ch == 0x99)
            {
                if (idx != 0) addr = (addr + 1) & 0x7FFF;
                return addr;
            }
            if (ch == GCr || ch == GNewline)
            {
                if (_lineDirty && !_overprint) EmitLine();
                EmitLine();
                continue;
            }
            if (ch == GNewPage)
            {
                if (_lineDirty) EmitLine();
                PutChar(GSpace);
                _skip = -1;
                continue;
            }
            if (ch == GNullWidth || ch == GNullWidth2) continue;
            if (ch == GSetPos || ch == GSetPos2)
            {
                int next = GetByte(cpu, addr, idx);
                idx++;
                if (idx == 6)
                {
                    idx = 0;
                    addr = (addr + 1) & 0x7FFF;
                }
                _position = next % 128;
                continue;
            }
            if (ch == GEoln || ch == GRepeat)
            {
                int next = GetByte(cpu, addr, idx);
                idx++;
                if (idx == 6)
                {
                    idx = 0;
                    addr = (addr + 1) & 0x7FFF;
                }
                int count = next;
                while (count != 0)
                {
                    if (_position == 128) EmitLine();
                    if (_line[_position] == GSpace) PutChar(last);
                    else _position++;
                    count--;
                }
                continue;
            }
            if (ch == GOverprint)
            {
                _overprint = true;
                continue;
            }
            if (ch == GSpace || ch == 0x7E || ch == 0xA2)
            {
                PutChar(GSpace);
                continue;
            }
            last = ch;
            PutChar(ch);
        }
        return 0;
    }

    private void E64Dubna(NativeCpuState cpu, int start, int end)
    {
        int addr = start & 0x7FFF;
        int idx = 0;
        while (addr != 0)
        {
            if (end != 0 && addr == ((end + 1) & 0x7FFF)) return;
            int ch = GetByte(cpu, addr, idx);
            idx++;
            if (idx == 6)
            {
                idx = 0;
                addr = (addr + 1) & 0x7FFF;
            }
            if (ch > 0 && _lineDirty) EmitLine();
            if (ch == 0x7E)
            {
                EmitLine();
                return;
            }
            if (ch >= 0x80)
            {
                int count = ch;
                while (count >= 0x80 && _position < 128)
                {
                    PutChar(GSpace);
                    count--;
                }
            }
            else if (ch < 0x60)
            {
                PutChar(ch);
            }
        }
    }

    private int E64Instructions(NativeCpuState cpu, int start, int end, int width, int repeat)
    {
        while (start != 0)
        {
            if (end != 0 && start == ((end + 1) & 0x7FFF)) return start;
            if (_position >= 128) return end == 0 ? 0 : start;
            ulong word = Read(cpu, start);
            start = (start + 1) & 0x7FFF;
            foreach (ulong half in new[] { word >> 24, word & 0xFFFFFF })
            {
                foreach (int digit in new[] { (int)((half >> 23) & 1), (int)((half >> 20) & 7), GSpace })
                    PutChar(digit);
                foreach (int digit in new[]
                         {
                             (int)((half >> 18) & 3), (int)((half >> 15) & 7), GSpace,
                             (int)((half >> 12) & 7),
                         })
                    PutChar(digit);
                foreach (int shift in new[] { 9, 6, 3, 0 })
                    PutChar((int)((half >> shift) & 7));
            }
            if (repeat == 0)
            {
                if (end != 0 && start <= end)
                {
                    EmitLine();
                    repeat = 1;
                }
                else return start;
            }
            repeat--;
            if (width > 23) _position += width - 23;
        }
        return 0;
    }

    private int E64Octal(NativeCpuState cpu, int start, int end, int digits, int width, int repeat)
    {
        digits = Math.Min(digits, 16);
        while (start != 0)
        {
            if (end != 0 && start == ((end + 1) & 0x7FFF)) return start;
            if (_position >= 128) return end == 0 ? 0 : start;
            ulong word = ShiftLeft(Read(cpu, start), 64 - digits * 3);
            start = (start + 1) & 0x7FFF;
            for (int digit = 0; digit < digits; digit++)
            {
                PutChar((int)((word >> 61) & 7));
                word = (word << 3) & ulong.MaxValue;
            }
            if (repeat == 0) return start;
            repeat--;
            if (width > digits) _position += width - digits;
        }
        return 0;
    }

    private int E64Real(NativeCpuState cpu, int start, int end, int digits, int width, int repeat)
    {
        digits = Math.Clamp(digits, 4, 20);
        while (start != 0)
        {
            if (end != 0 && start == ((end + 1) & 0x7FFF)) return start;
            if (_position >= 128) return end == 0 ? 0 : start;
            ulong word = Read(cpu, start);
            start = (start + 1) & 0x7FFF;
            bool negative = (word & (1UL << 40)) != 0;
            double value = Math.Abs(Besm6ToDouble(word));
            int exponent = 0;
            if (value != 0)
            {
                while (value >= 1_000_000)
                {
                    exponent += 6;
                    value /= 1_000_000;
                }
                while (value >= 1)
                {
                    exponent++;
                    value /= 10;
                }
                while (value < 0.0000001)
                {
                    exponent -= 6;
                    value *= 1_000_000;
                }
                while (value < 0.1)
                {
                    exponent--;
                    value *= 10;
                }
            }
            PutChar(GSpace);
            PutChar(negative ? 0x0B : 0x0A);
            value += 0.5 / Math.Pow(10, digits - 4);
            if (value >= 1)
            {
                value /= 10;
                exponent++;
            }
            for (int index = 0; index < digits - 4; index++)
            {
                value *= 10;
                int digit = (int)value;
                PutChar(digit);
                value -= digit;
            }
            PutChar(0x10);
            PutChar(exponent >= 0 ? 0x0A : 0x0B);
            int absExponent = Math.Abs(exponent);
            PutChar(absExponent / 10);
            PutChar(absExponent % 10);
            if (repeat == 0)
            {
                if (end != 0 && start <= end)
                {
                    EmitLine();
                    repeat = 1;
                }
                else return start;
            }
            repeat--;
            if (width > digits + 2) _position += width - digits - 2;
        }
        return 0;
    }

    private static readonly Dictionary<int, int> ItmToGost = new()
    {
        [0x30] = 0x00, [0x31] = 0x01, [0x32] = 0x02, [0x33] = 0x03,
        [0x34] = 0x04, [0x35] = 0x05, [0x36] = 0x06, [0x37] = 0x07,
        [0x38] = 0x08, [0x39] = 0x09, [0x40] = GSpace,
    };

    private int E64Itm(NativeCpuState cpu, int start, int end)
    {
        int addr = start & 0x7FFF;
        int idx = 0;
        int last = GSpace;
        while (addr != 0)
        {
            if (end != 0 && addr == ((end + 1) & 0x7FFF)) return addr;
            int ch = GetByte(cpu, addr, idx);
            if (ch == 0x60)
            {
                if (idx != 0) addr = (addr + 1) & 0x7FFF;
                return addr;
            }
            if (ch == 0x20) PutChar(GSpace);
            else
            {
                last = ItmToGost.TryGetValue(ch, out int mapped) ? mapped : GSpace;
                PutChar(last);
            }
            idx++;
            if (idx == 6)
            {
                idx = 0;
                addr = (addr + 1) & 0x7FFF;
            }
        }
        return 0;
    }

    private int E64Hex(NativeCpuState cpu, int start, int end, int digits, int width, int repeat)
    {
        digits = Math.Min(digits, 12);
        while (start != 0)
        {
            if (end != 0 && start == ((end + 1) & 0x7FFF)) return start;
            if (_position >= 128) return end == 0 ? 0 : start;
            ulong word = ShiftLeft(Read(cpu, start), 64 - digits * 4);
            start = (start + 1) & 0x7FFF;
            for (int digit = 0; digit < digits; digit++)
            {
                int nibble = (int)((word >> 60) & 0xF);
                PutChar(nibble < 10 ? nibble : 0x20 + nibble - 10);
                word = (word << 4) & ulong.MaxValue;
            }
            if (repeat == 0)
            {
                if (end != 0 && start <= end)
                {
                    EmitLine();
                    repeat = 1;
                }
                else return start;
            }
            repeat--;
            if (width > digits) _position += width - digits;
        }
        return 0;
    }

    // ── E57 hosted tape/file service ──────────────────────────────────────────

    private const long E57KeyValue = 0xD38EA0800000;
    private const long E57KeyMask = 0xFFFFE0F00000;
    private const long E57DiscLocal = 0xB2F8E1B00000;
    private const long E57DiscHome = 0xA2FB65000000;
    private const long E57DiscTmp = 0xD2DC00000000;
    private const ulong E57Bit48 = 1UL << 47;
    private const int E57NoAccess = 8;
    private const int E57NotFound = 16;

    private void E57(int eff)
    {
        NativeCpuState cpu = _cpu ?? throw new InvalidOperationException("Native E57 has no CPU");
        int addr = (int)(cpu.M[14] & 0x7FFF);
        if (addr == 0)
        {
            MathService.Floor();
            return;
        }
        if (addr is 2 or 5)
        {
            cpu.A = 0;
            return;
        }
        if (addr == 3) return;
        if (addr == 7) throw new NotSupportedException("*57: task paused waiting for tape");
        if (addr == 32767)
        {
            E57File(cpu.A);
            return;
        }
        if (addr < 8)
            throw new NotSupportedException($"*57 subcommand {Convert.ToString(addr, 8)} is not ported");

        const int assign = 1024, release = 2048, ready = 32, writePermit = 64;
        if ((addr & assign) != 0)
        {
            long tapeId = unchecked((long)cpu.A);
            int unit = (int)(cpu.M[13] & 0x7F);
            if (!MountTape(tapeId, unit, (addr & writePermit) != 0))
                throw new NotSupportedException($"E57 ASSIGN cannot mount tape 0x{tapeId:X} on unit {unit:o}");
            cpu.A = (ulong)unit;
            return;
        }
        if ((addr & release) != 0)
        {
            if ((addr & ready) == 0) ReleaseTapes(cpu.A);
            cpu.A = 0;
            return;
        }
        cpu.A = (ulong)FindTape(unchecked((long)cpu.A));
    }

    private bool MountTape(long tapeId, int unit, bool writePermit)
    {
        if (unit < 24 || unit >= 56)
            throw new NotSupportedException($"E57 ASSIGN: invalid disk unit {unit:o}");
        if (_mounts.ContainsKey(unit) || _scratchDisks.ContainsKey(unit))
            return _volumeByUnit.TryGetValue(unit, out long mounted) && mounted == tapeId;

        if (_mediaByVolume.TryGetValue(tapeId, out MountedMedia? media))
        {
            _mounts[unit] = media;
            _images[unit] = new MutableImage(media.Image.Data.ToArray());
        }
        else
        {
            _images[unit] = new MutableImage(Array.Empty<byte>());
        }
        if (writePermit) _readOnlyUnits.Remove(unit);
        else _readOnlyUnits.Add(unit);
        _volumeByUnit[unit] = tapeId;
        _unitByVolume[tapeId] = unit;
        return true;
    }

    private void ReleaseTapes(ulong mask)
    {
        for (int index = 0; index < 32; index++)
        {
            if ((mask & (1UL << (47 - index))) == 0) continue;
            int unit = 24 + index;
            if (_volumeByUnit.Remove(unit, out long volume)
                && _unitByVolume.TryGetValue(volume, out int owner) && owner == unit)
                _unitByVolume.Remove(volume);
            _mounts.Remove(unit);
            _images.Remove(unit);
            _scratchDisks.Remove(unit);
            _readOnlyUnits.Remove(unit);
        }
        // The private MapDrumToDisk clone survives RELEASE, as in the C# service.
    }

    private int FindTape(long tapeId) =>
        _unitByVolume.TryGetValue(tapeId, out int unit)
        && (_mounts.ContainsKey(unit) || _scratchDisks.ContainsKey(unit)) ? unit : 0;

    private void E57File(ulong request)
    {
        NativeCpuState cpu = _cpu ?? throw new InvalidOperationException("Native E57 has no CPU");
        if ((request & (ulong)E57KeyMask) != (ulong)E57KeyValue)
            throw new NotSupportedException("Wrong access key in *57 77777");
        int info = (int)(request & 0x7FFF);
        int operation = (int)((request >> 15) & 0x1F);
        if (operation == 0)
        {
            ulong disc = RawRead(info + 1) & 0xFFFFFFFFF000;
            if (disc != (ulong)E57DiscLocal && disc != (ulong)E57DiscHome
                && disc != (ulong)E57DiscTmp)
                throw new NotSupportedException($"Unsupported E57 disc name: 0x{disc:X}");
            cpu.A = 0;
            return;
        }
        if (operation == 2)
        {
            int address = (info + 1) & 0x7FFF;
            for (int guard = 0; guard < 0x8000; guard++)
            {
                if (RawRead(address) == E57Bit48) break;
                ulong fileName = RawRead(address + 1);
                ulong reply = RawRead(address + 2);
                bool writeMode = ((reply >> 29) & 1) != 0;
                ulong disc = RawRead(info);
                int offset = FileSearch(disc, fileName, writeMode);
                int error = offset == 0 ? (writeMode ? E57NoAccess : E57NotFound) : 0;
                reply &= ~((1UL << 29) - 1);
                reply &= ~(0x3FUL << 42);
                reply |= (ulong)offset & ((1UL << 29) - 1);
                reply |= (ulong)error << 42;
                RawWrite(address + 2, reply);
                address = (address + 4) & 0x7FFF;
            }
            cpu.A = 0;
            return;
        }
        if (operation == 3)
        {
            int address = (info + 1) & 0x7FFF;
            for (int guard = 0; guard < 0x8000; guard++)
            {
                ulong item = RawRead(address);
                if (item == 0) break;
                int offset = (int)(item & ((1UL << 29) - 1));
                bool writeMode = ((item >> 29) & 1) != 0;
                int unit = (int)((item >> 36) & 0x3F);
                int error = FileMount(unit, offset, writeMode);
                item = (item & ~(0x3FUL << 42)) | ((ulong)error << 42);
                RawWrite(address, item);
                address = (address + 1) & 0x7FFF;
            }
            cpu.A = 0;
            return;
        }
        if (operation == 4)
        {
            int address = info & 0x7FFF;
            for (int guard = 0; guard < 0x8000; guard++)
            {
                ulong item = RawRead(address);
                if (item == 0) break;
                int unit = (int)((item >> 36) & 0x3F);
                ScratchMount(unit);
                address = (address + 1) & 0x7FFF;
            }
            cpu.A = 0;
            return;
        }
        throw new NotSupportedException($"E57 77777: unsupported operation {Convert.ToString(operation, 8)}");
    }

    private int FileSearch(ulong disc, ulong fileName, bool writeMode)
    {
        ulong masked = disc & 0xFFFFFFFFF000;
        string? directory = null;
        if (_hostFileDirectory is not null) directory = _hostFileDirectory;
        else if (masked == (ulong)E57DiscLocal) directory = Directory.GetCurrentDirectory();
        else if (masked == (ulong)E57DiscHome) directory = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        else if (masked == (ulong)E57DiscTmp) directory = Path.GetTempPath();
        if (directory is null || !Directory.Exists(directory)) return 0;

        var chars = new char[6];
        for (int index = 0; index < 6; index++)
        {
            int code = (int)((fileName >> (40 - 8 * index)) & 0x7F);
            chars[index] = code == 0 ? ' ' : char.ToLowerInvariant((char)code);
        }
        string name = new string(chars).TrimEnd();
        if (name.Length == 0 || name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) return 0;
        string stem = Path.Combine(directory, name);
        bool exists = File.Exists(stem + ".bin") || File.Exists(stem + ".txt")
            || File.Exists(stem + ".utxt");
        if ((!writeMode && !exists) || (writeMode && !Directory.Exists(directory))) return 0;
        _hostFilePaths.Add(stem);
        return _hostFilePaths.Count;
    }

    private int FileMount(int unit, int fileIndex, bool writeMode)
    {
        if (unit < 24 || unit >= 56)
            throw new NotSupportedException($"E57 FILE_OPEN: invalid disk unit {unit:o}");
        if (_mounts.ContainsKey(unit) || _scratchDisks.ContainsKey(unit)) return 16;
        if (fileIndex <= 0 || fileIndex > _hostFilePaths.Count) return 8;
        string stem = _hostFilePaths[fileIndex - 1];
        if (!File.Exists(stem + ".bin") && !File.Exists(stem + ".txt")
            && !File.Exists(stem + ".utxt") && !writeMode) return 8;
        if (!File.Exists(stem + ".bin") && !File.Exists(stem + ".txt")
            && !File.Exists(stem + ".utxt") && writeMode)
        {
            _scratchDisks[unit] = new Dictionary<int, ulong>();
        }
        else
        {
            string source = File.Exists(stem + ".bin") ? stem + ".bin"
                : File.Exists(stem + ".txt") ? stem + ".txt" : stem + ".utxt";
            byte[] data = File.ReadAllBytes(source);
            int length = Math.Max(288 * 6, ((data.Length + 5) / 6) * 6);
            Array.Resize(ref data, length);
            var scratch = new Dictionary<int, ulong>();
            ulong[] words = WordsFromBytes(data);
            for (int index = 0; index < words.Length; index++)
                if (words[index] != 0) scratch[index] = words[index];
            _scratchDisks[unit] = scratch;
        }
        _volumeByUnit[unit] = 0;
        if (writeMode) _readOnlyUnits.Remove(unit);
        else _readOnlyUnits.Add(unit);
        return 0;
    }

    private void ScratchMount(int unit)
    {
        if (unit < 24 || unit >= 56)
            throw new NotSupportedException($"E57 SCRATCH_OPEN: invalid disk unit {unit:o}");
        if (_mounts.ContainsKey(unit) || _scratchDisks.ContainsKey(unit))
            throw new NotSupportedException($"E57 SCRATCH_OPEN: disk unit {unit:o} already mounted");
        _scratchDisks[unit] = new Dictionary<int, ulong>();
        _volumeByUnit[unit] = 0;
        _readOnlyUnits.Remove(unit);
    }

    // ── E70 media transfer ───────────────────────────────────────────────────

    private void E70(NativeCpuState cpu, int eff)
    {
        ulong control = eff == 0 ? cpu.A : RawRead(eff);
        int unit = (int)((control >> 12) & 0x3F);
        if (unit >= 24) DiskE70(control, unit);
        else DrumE70(control, unit);
    }

    private void DiskE70(ulong control, int unit)
    {
        bool isRead = (control & (1UL << 39)) != 0;
        int zone = (int)(control & 0xFFF);
        int address = (int)((control >> 30) & 0x1F) << 10;
        if ((control & (1UL << 40)) != 0) return; // seek, not a data transfer

        if (isRead)
        {
            if (_scratchDisks.TryGetValue(unit, out Dictionary<int, ulong>? scratch))
            {
                for (int index = 0; index < 1024; index++)
                {
                    int key = zone * 1024 + index;
                    RawWrite(address + index, scratch.TryGetValue(key, out ulong value) ? value : 0);
                }
                return;
            }
            if (!_mounts.TryGetValue(unit, out MountedMedia? media))
            {
                AddUnhandled("*70", $"unit {Convert.ToString(unit, 8)} has no mounted image to read");
                return;
            }
            MutableImage image = _images[unit];
            for (int index = 0; index < 1024; index++)
                RawWrite(address + index, ReadWord(image, zone * 1024 + index));
            return;
        }

        if (_readOnlyUnits.Contains(unit)) return;
        if (!_scratchDisks.TryGetValue(unit, out Dictionary<int, ulong>? target))
        {
            target = new Dictionary<int, ulong>();
            _scratchDisks[unit] = target;
        }
        for (int index = 0; index < 1024; index++)
            target[zone * 1024 + index] = RawRead(address + index);
    }

    private void DrumE70(ulong control, int unit)
    {
        bool isRead = (control & (1UL << 39)) != 0;
        int tract = (int)(control & 0x1F);
        int sector = (int)((control >> 6) & 3);
        int paragraph = (int)((control >> 24) & 3);
        bool physIo = (control & (1UL << 38)) != 0;
        bool sectIo = (control & (1UL << 47)) != 0;
        bool rawSect = (control & (1UL << 35)) != 0;
        int address = (int)((control >> 30) & 0x1F) << 10;
        if (sectIo) address += paragraph << 8;
        if (rawSect && sectIo)
        {
            ulong raw = control & 0xFFF;
            sector = (int)(raw & 3);
            tract = (int)((raw >> 2) & 0x1F);
        }
        int count = sectIo ? 256 : 1024;

        if (physIo && unit >= 17 && _mappedDiskWords is not null)
        {
            int diskZone = tract + (unit - 17) * 32;
            int offset = diskZone * 1024 + (sectIo ? sector * 256 : 0);
            for (int index = 0; index < count; index++)
            {
                int source = offset + index;
                ulong value = source >= 0 && source < _mappedDiskWords.Length
                    ? _mappedDiskWords[source] : 0;
                if (isRead) RawWrite(address + index, value);
                else if (source >= 0 && source < _mappedDiskWords.Length) _mappedDiskWords[source] = RawRead(address + index);
            }
            return;
        }

        MutableImage drum = GetDrum(unit);
        int drumOffset = tract * 1024 + (sectIo ? sector * 256 : 0);
        if (drumOffset < 0 || drumOffset + count > drum.Bytes.Length / 6)
            throw new NotSupportedException($"*70 drum {Convert.ToString(unit, 8)} transfer is outside the 32K drum");
        for (int index = 0; index < count; index++)
        {
            if (isRead) RawWrite(address + index, ReadWord(drum, drumOffset + index));
            else WriteWord(drum, drumOffset + index, RawRead(address + index));
        }
    }

    private MutableImage GetDrum(int unit)
    {
        if (!_drums.TryGetValue(unit, out MutableImage? drum))
        {
            drum = new MutableImage(new byte[32 * 1024 * 6]);
            _drums[unit] = drum;
        }
        return drum;
    }

    private static ulong ShiftLeft(ulong value, int shift) =>
        shift >= 64 ? 0 : value << shift;

    private static double Besm6ToDouble(ulong word)
    {
        ulong shifted = (word << 23) & ulong.MaxValue;
        long mantissa = unchecked((long)shifted);
        int exponent = (int)((word >> 41) & 0x7F);
        return Math.ScaleB(mantissa, exponent - 64 - 63);
    }

    private static int Register(NativeCpuState cpu, int index) =>
        index == 0 ? 0 : (int)(cpu.M[index] & 0x7FFF);

    private static int[] BuildGostMap()
    {
        var map = new int[256];
        // GOST-10859 -> Unicode, ported from harness/dubna.py (GostToUnicodeLat).
        int[] entries =
        {
            0x0030, 0x0031, 0x0032, 0x0033, 0x0034, 0x0035, 0x0036, 0x0037,
            0x0038, 0x0039, 0x002B, 0x002D, 0x002F, 0x002C, 0x002E, 0x0020,
            0x23E8, 0x2191, 0x0028, 0x0029, 0x00D7, 0x003D, 0x003B, 0x005B,
            0x005D, 0x002A, 0x2018, 0x2019, 0x2260, 0x003C, 0x003E, 0x003A,
            0x0041, 0x0411, 0x0042, 0x0413, 0x0414, 0x0045, 0x0416, 0x0417,
            0x0418, 0x0419, 0x004B, 0x041B, 0x004D, 0x0048, 0x004F, 0x041F,
            0x0050, 0x0043, 0x0054, 0x0059, 0x0424, 0x0058, 0x0426, 0x0427,
            0x0428, 0x0429, 0x042B, 0x042C, 0x042D, 0x042E, 0x042F, 0x0044,
            0x0046, 0x0047, 0x0049, 0x004A, 0x004C, 0x004E, 0x0051, 0x0052,
            0x0053, 0x0055, 0x0056, 0x0057, 0x005A, 0x203E, 0x2A7D, 0x2A7E,
            0x2228, 0x2227, 0x2283, 0x00AC, 0x00F7, 0x2261, 0x0025, 0x25C7,
            0x007C, 0x2015, 0x005F, 0x0021, 0x0022, 0x042A, 0x00B0, 0x2032,
        };
        Array.Copy(entries, map, entries.Length);
        return map;
    }

    private sealed class MutableImage
    {
        public MutableImage(byte[] bytes) => Bytes = bytes;

        public byte[] Bytes { get; set; }
    }
}
