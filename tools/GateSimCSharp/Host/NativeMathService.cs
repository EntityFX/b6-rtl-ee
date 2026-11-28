using System.Globalization;
using EntityFX.Besm6.GateSim.Native;

namespace EntityFX.Besm6.GateSim.Host;

/// <summary>
/// Hosted *50 service, ported from chips/math_service.py.
///
/// This is a host service, not a hardware extracode implementation.  It owns the
/// persistent E50 text parser/formatter position exactly like the Python/C#
/// HostedMathService: parse/format state is preserved across calls.  Clock policy
/// follows HostedClockService: fixed DATE unless wall clock is explicitly enabled,
/// and CTIME/STIME use an explicitly supplied guest-time callback, otherwise zero.
///
/// The service is self-contained for the native GateSim contour and operates
/// directly on <see cref="NativeCpuState"/> A/Y/R/M through raw memory callbacks
/// (physical, no zero shortcut).  Unsupported operations throw
/// <see cref="InvalidOperationException"/>.
/// </summary>
public sealed class NativeMathService
{
    private const ulong Mask48 = 0xFFFF_FFFF_FFFFUL;
    private const int Mask15 = 0x7FFF;

    private static readonly HashSet<int> NoopSubcommands =
    [
        52, 57, 61, 62, 66, 67, 130, 131, 133, 136, 139,
        28815, 28819, 28830, 29331, 29824, 29833, 29836,
        29838, 29840, 29841, 29842, 30848, 31161, 31163, 31872,
    ];

    private readonly NativeCpuState _cpu;
    private readonly Func<int, ulong> _readWord;
    private readonly Action<int, ulong> _writeWord;
    private readonly Func<double>? _guestTimeSeconds;
    private readonly bool _useWallClock;

    private int _e50ParseIndex;
    private int _e50ParseLastWordAddr;
    private int _e50ParseLastByteIndex;
    private int _e50FormatDestination;

    public PlotterState Plotter { get; }

    public NativeMathService(
        NativeCpuState cpu,
        Func<int, ulong> readWord,
        Action<int, ulong> writeWord,
        bool useWallClock = false,
        Func<double>? guestTimeSeconds = null,
        PlotterState? plotter = null)
    {
        ArgumentNullException.ThrowIfNull(cpu);
        ArgumentNullException.ThrowIfNull(readWord);
        ArgumentNullException.ThrowIfNull(writeWord);
        _cpu = cpu;
        _readWord = readWord;
        _writeWord = writeWord;
        _useWallClock = useWallClock;
        _guestTimeSeconds = guestTimeSeconds;
        Plotter = plotter ?? new PlotterState();
    }

    /// <summary>Minimal state needed by E50 066 (C# Plotter.ChangePage).</summary>
    public sealed class PlotterState
    {
        public int PageNumber { get; private set; }

        public void ChangePage() => PageNumber++;
    }

    /// <summary>Byte-in-word pointer from Besm6.Processor.Memory.BytePointer.cs.</summary>
    private sealed class BytePointer(NativeMathService service, int wordAddr, int byteIndex = 0)
    {
        public int WordAddr { get; private set; } = wordAddr & Mask15;
        public int ByteIndex { get; private set; } = byteIndex;

        public int Peek()
        {
            ulong word = service.ReadWord(WordAddr);
            return (int)((word >> (40 - ByteIndex * 8)) & 0xFF);
        }

        public int Get()
        {
            int value = Peek();
            Increment();
            return value;
        }

        public void Put(int value)
        {
            int shift = 40 - ByteIndex * 8;
            ulong mask = 0xFFUL << shift;
            ulong word = (service.ReadWord(WordAddr) & ~mask) | (((ulong)value & 0xFF) << shift);
            service.WriteWord(WordAddr, word & Mask48);
            Increment();
        }

        public void Increment()
        {
            ByteIndex++;
            if (ByteIndex == 6)
            {
                ByteIndex = 0;
                WordAddr = (WordAddr + 1) & Mask15;
            }
        }
    }

    // �� CPU/memory surface �������������������������������������������������

    private ulong GetA() => _cpu.A & Mask48;

    private void SetA(ulong value) => _cpu.A = value & Mask48;

    private void SetY(ulong value) => _cpu.Y = value & Mask48;

    private int GetM(int index)
    {
        if (index == 0) return 0;
        return (int)(_cpu.M[index] & (ulong)Mask15);
    }

    private void SetM(int index, int value)
    {
        if (index == 0) return;
        _cpu.M[index] = (ulong)(value & Mask15);
    }

    private ulong ReadWord(int address) => _readWord(address & Mask15) & Mask48;

    private void WriteWord(int address, ulong value) => _writeWord(address & Mask15, value & Mask48);

    // �� clock policy ��������������������������������������������������������

    public ulong DateWord()
    {
        int day, month, year, hour, minute, second;
        if (_useWallClock)
        {
            DateTime now = DateTime.Now;
            day = now.Day;
            month = now.Month;
            year = now.Year % 100;
            hour = now.Hour;
            minute = now.Minute;
            second = now.Second;
        }
        else
        {
            // HostedClockService.Date.cs fixed date: 04.07.2024 23:45:56.
            day = 4;
            month = 7;
            year = 24;
            hour = 23;
            minute = 45;
            second = 56;
        }

        return (
            (((ulong)(day / 10) & 0x3) << 46) | ((ulong)(day % 10) << 42)
            | (((ulong)(month / 10) & 0xF) << 38) | ((ulong)(month % 10) << 34)
            | (((ulong)(year / 10) & 0xF) << 30) | ((ulong)(year % 10) << 26)
            | (((ulong)(hour / 10) & 0x3) << 24) | ((ulong)(hour % 10) << 20)
            | (((ulong)(minute / 10) & 0xF) << 16) | ((ulong)(minute % 10) << 12)
            | (((ulong)(second / 10) & 0xF) << 8) | ((ulong)(second % 10) << 4)
        ) & Mask48;
    }

    private double GuestTimeSeconds()
    {
        // C#: GuestTimeSeconds?.Invoke() ?? 0.  No host clock is substituted.
        return _guestTimeSeconds?.Invoke() ?? 0.0;
    }

    // �� numeric functions ���������������������������������������������������

    public void Floor()
    {
        SetA(DoubleToBesm6(Math.Floor(Besm6ToDouble(GetA()))));
    }

    private void Elementary(int fn)
    {
        double value = Besm6ToDouble(GetA());
        double result;
        try
        {
            switch (fn)
            {
                case 0: // sqrt: negative input is clamped to zero
                    result = Math.Sqrt(Math.Max(value, 0.0));
                    break;
                case 1:
                    result = Math.Sin(value);
                    break;
                case 2:
                    result = Math.Cos(value);
                    break;
                case 3:
                    result = Math.Atan(value);
                    break;
                case 4: // asin: C# clamps to [-1, 1]
                    result = Math.Asin(Math.Clamp(value, -1.0, 1.0));
                    break;
                case 5: // ln: non-positive input returns zero
                    if (value <= 0)
                    {
                        SetA(0);
                        return;
                    }
                    result = Math.Log(value);
                    break;
                case 6:
                    result = Math.Exp(value);
                    break;
                case 7:
                    result = Math.Floor(value);
                    break;
                default:
                    throw new InvalidOperationException($"Unimplemented *50 {Convert.ToString(fn, 8)}");
            }
        }
        catch (OverflowException)
        {
            // Word48.FromDouble maps NaN/Inf to zero; overflow of exp is such a case.
            result = double.PositiveInfinity;
        }

        SetA(DoubleToBesm6(result));
    }

    // �� E50 014/017: text parser and formatter �����������������������������

    private static bool IsDigit(int b) => b >= 0x30 && b <= 0x39;

    private static bool IsChar(int b) =>
        // C# HostedMathService.E50.cs: A-Z or `..~.
        (b >= 65 && b <= 90) || (b >= 96 && b <= 126);

    public void Parse()
    {
        ulong inputWord = GetA();
        int srcAddr = (int)(inputWord & 0x7FFF);
        bool starSlashFlag = ((inputWord >> 16) & 1) != 0;
        bool charMode = ((inputWord >> 18) & 1) != 0;
        int srcReg = (int)((inputWord >> 20) & 0xF);

        int wordAddr = _e50ParseLastWordAddr;
        int byteIdx = _e50ParseLastByteIndex;
        int index = _e50ParseIndex;
        if (srcReg != 0)
            srcAddr = (srcAddr + GetM(srcReg)) & Mask15;
        if (srcAddr != 0)
        {
            wordAddr = srcAddr;
            byteIdx = 0;
            index = 0;
        }
        else if (wordAddr == 0)
        {
            SetM(14, 0);
            SetA(0);
            return;
        }

        void Save(BytePointer bp, int count)
        {
            _e50ParseLastWordAddr = bp.WordAddr;
            _e50ParseLastByteIndex = bp.ByteIndex;
            _e50ParseIndex = count;
        }

        void Single(int kind, int b, int count)
        {
            SetM(14, kind);
            SetY(((ulong)count << 24) | (uint)b);
            SetA(((ulong)b << 40) | (0x20UL << 32) | (0x20UL << 24)
                | (0x20UL << 16) | (0x20UL << 8) | 0x20UL);
        }

        if (charMode)
        {
            var bp = new BytePointer(this, wordAddr, byteIdx);
            while (true)
            {
                if (bp.WordAddr == 0)
                {
                    SetM(14, 0);
                    SetY((ulong)index << 24);
                    SetA(0);
                    return;
                }

                int b = bp.Get();
                index++;
                if (b == 0 || b == 0x0A)
                    Single(0, b, index);
                else if (IsDigit(b))
                    Single(1, b, index);
                else if ((b == 0x2A || b == 0x2F) && starSlashFlag)
                    Single(2, b, index);
                else if (IsChar(b))
                    Single(2, b, index);
                else
                    Single(3, b, index);
                Save(bp, index);
                return;
            }
        }

        var ptr = new BytePointer(this, wordAddr, byteIdx);
        while (true)
        {
            if (ptr.WordAddr == 0)
            {
                SetM(14, 0);
                SetA(0);
                return;
            }

            int b = ptr.Get();
            index++;
            if (b == 0 || b == 0x0A)
            {
                SetM(14, 6);
                Save(ptr, index);
                SetA((ulong)b);
                return;
            }

            if (b == 0x20)
                continue;

            if (IsDigit(b))
            {
                long value = b - 0x30;
                while (true)
                {
                    b = ptr.Get();
                    index++;
                    if (!IsDigit(b))
                        break;
                    value = (value << 3) + (b - 0x30);
                }

                SetM(14, 1);
                SetY(((ulong)index << 24) | (uint)b);
                Save(ptr, index);
                SetA((ulong)value & Mask48);
                return;
            }

            if (b == 0x2D) // '-'
            {
                int peek = ptr.Peek();
                if (IsDigit(peek))
                {
                    b = ptr.Get();
                    index++;
                    long value = b - 0x30;
                    while (true)
                    {
                        b = ptr.Get();
                        index++;
                        if (!IsDigit(b))
                            break;
                        value = (value << 3) + (b - 0x30);
                    }

                    SetM(14, 1);
                    SetY(((ulong)index << 24) | (uint)b);
                    Save(ptr, index);
                    SetA(unchecked((ulong)(-value)) & Mask48);
                    return;
                }

                SetM(14, 6);
                Save(ptr, index);
                SetA(0x2D);
                return;
            }

            if (b == 0x2A || b == 0x2F)
            {
                if (starSlashFlag)
                {
                    ParseIdent(ptr, index, starSlashFlag, b);
                    return;
                }

                SetM(14, 6);
                Save(ptr, index);
                SetA((ulong)b);
                return;
            }

            if (!IsChar(b))
            {
                SetM(14, 6);
                Save(ptr, index);
                SetA((ulong)b);
                return;
            }

            ParseIdent(ptr, index, starSlashFlag, b);
            return;
        }
    }

    private void ParseIdent(BytePointer bp, int index, bool starSlashFlag, int firstByte)
    {
        var ident = new List<int>(16) { firstByte };
        while (ident.Count < 16)
        {
            int b = bp.Get();
            index++;
            if (!IsChar(b) && !IsDigit(b) && !(starSlashFlag && (b == 0x2A || b == 0x2F)))
                break;
            ident.Add(b);
        }

        while (ident.Count < 16)
            ident.Add(0x20);

        SetM(14, 4);
        ulong y = 0;
        for (int i = 6; i < 12; i++)
            y |= (ulong)ident[i] << ((11 - i) * 8);
        SetY(y);
        _e50ParseLastWordAddr = bp.WordAddr;
        _e50ParseLastByteIndex = bp.ByteIndex;
        _e50ParseIndex = index;
        ulong a = 0;
        for (int i = 0; i < 6; i++)
            a |= (ulong)ident[i] << ((5 - i) * 8);
        SetA(a);
    }

    public void Format()
    {
        ulong inputWord = GetA();
        int destAddr = (int)(inputWord & 0x7FFF);
        int precision = (int)((inputWord >> 15) & 0xF);
        bool rightAlign = ((inputWord >> 19) & 1) != 0;
        int destReg = (int)((inputWord >> 20) & 0xF);
        int srcAddr = (int)((inputWord >> 24) & 0x7FFF);
        int width = (int)((inputWord >> 39) & 0x1F);
        int srcReg = (int)((inputWord >> 44) & 0xF);

        int actualSrc = srcReg != 0 ? (srcAddr + GetM(srcReg)) & Mask15 : srcAddr;
        double value = Besm6ToDouble(ReadWord(actualSrc));
        if (destAddr != 0 || destReg != 0)
            _e50FormatDestination = (destAddr + GetM(destReg)) & Mask15;
        if (width == 0)
        {
            SetM(14, 0);
            SetA(0);
            return;
        }

        string scientific = DotNetScientific(value, precision);
        string result;
        if (GoodForFixedFormat(value, precision))
        {
            string fixedText = value.ToString("F" + precision, CultureInfo.InvariantCulture);
            result = fixedText.Length <= scientific.Length ? fixedText : scientific;
        }
        else
        {
            result = scientific;
        }

        bool overflow = result.Length > width;
        if (!rightAlign)
        {
            if (result.Length < width)
                result = result.PadRight(width);
            else if (overflow)
                result = result[..width];
        }
        else if (overflow)
        {
            result = result[^width..];
        }
        else if (result.Length < width)
        {
            result = result.PadLeft(width);
        }

        var bp = new BytePointer(this, _e50FormatDestination, 0);
        foreach (char ch in result)
            bp.Put(ch);
        while (bp.ByteIndex != 0)
            bp.Put(0x20);
        SetM(14, overflow ? 1 : 0);
        SetA((ulong)width);
    }

    private static string DotNetScientific(double value, int precision)
    {
        // Match ToString("E<precision>", InvariantCulture).ToUpperInvariant().
        return value.ToString("E" + precision, CultureInfo.InvariantCulture).ToUpperInvariant();
    }

    private static bool GoodForFixedFormat(double value, int precision)
    {
        value = Math.Abs(value);
        if (value == 0 || value >= 1)
            return true;
        return value * Math.Pow(10, precision) >= 1;
    }

    // �� subcommand dispatch �������������������������������������������������

    public void Execute(int? fn = null)
    {
        int command = fn ?? (GetM(14) & 0x7FFF);
        if (command <= 7)
        {
            Elementary(command);
        }
        else if (command == 12)
        {
            Parse();
        }
        else if (command == 15)
        {
            Format();
        }
        else if (command == 54)
        {
            Plotter.ChangePage();
            SetA(0);
        }
        else if (command == 55)
        {
            SetA(DateWord());
        }
        else if (command == 137)
        {
            throw new InvalidOperationException("Task paused waiting for tape");
        }
        else if (command == 28735 || command == 28808) // 070077 CTIME, 070210 CPU seconds
        {
            SetA(DoubleToBesm6(GuestTimeSeconds()));
        }
        else if (command == 28800)
        {
            SetA(0x8000);
        }
        else if (command == 28812)
        {
            SetA(Convert.ToUInt64("1234567012345670", 8));
        }
        else if (NoopSubcommands.Contains(command))
        {
            return;
        }
        else
        {
            throw new InvalidOperationException(
                $"Unimplemented extracode *50 {Convert.ToString(command, 8)}");
        }
    }

    // �� BESM-6 float conversion ���������������������������������������������
    // Faithful port of harness/harness.py besm6_to_double/double_to_besm6.

    public static double Besm6ToDouble(ulong word)
    {
        word &= Mask48;
        ulong shifted = (word << 23) & ulong.MaxValue;
        if ((shifted & (1UL << 63)) != 0)
        {
            // Interpret as signed 64-bit.
            long signed = unchecked((long)shifted);
            int exponent = (int)((word >> 41) & 0x7F);
            return Math.ScaleB((double)signed, exponent - 64 - 63);
        }
        else
        {
            int exponent = (int)((word >> 41) & 0x7F);
            return Math.ScaleB((double)(long)shifted, exponent - 64 - 63);
        }
    }

    public static ulong DoubleToBesm6(double value)
    {
        if (!double.IsFinite(value) || value == 0.0)
            return 0;

        (double mantissa, int exponent) = Frexp(value);
        double m = Math.ScaleB(mantissa, 40);
        ulong word;
        if (m > 0)
        {
            word = (ulong)(long)m;
            if (m - (long)word >= 0.5)
            {
                word += 1;
                if (word == (1UL << 40))
                {
                    word >>= 1;
                    exponent += 1;
                }
            }

            if (exponent > 63)
                return 0xFEFFFFFFFFFFUL;
        }
        else
        {
            if (m == -(1L << 39))
            {
                if (exponent == -64)
                    return 0x0BFFFFFFFFFFUL;
                m *= 2;
                exponent -= 1;
            }

            m += 1UL << 40;
            word = (ulong)(long)m;
            if (m - (long)word > 0.5)
            {
                word += 1;
                if (word == (1UL << 40))
                {
                    word >>= 1;
                    exponent += 1;
                }
            }

            if (exponent > 63)
                return 0xFF0000000000UL;
            word |= 1UL << 40;
        }

        if (exponent < -64)
            return 0;
        word |= ((ulong)(exponent + 64) & 0x7F) << 41;
        return word & Mask48;
    }

    private static (double Mantissa, int Exponent) Frexp(double value)
    {
        // Equivalent to Python math.frexp: value == mantissa * 2**exponent,
        // with mantissa in [0.5, 1) or (-1, -0.5], or (0, 0) for zero.
        if (value == 0.0)
            return (0.0, 0);

        long bits = BitConverter.DoubleToInt64Bits(value);
        int exp = (int)((bits >> 52) & 0x7FF);
        long mantissaBits = bits & 0xFFFFFFFFFFFFFL;
        long signBit = bits & unchecked((long)0x8000000000000000UL);

        if (exp == 0)
        {
            // Subnormal: normalize.
            while ((mantissaBits & 0x10000000000000L) == 0)
            {
                mantissaBits <<= 1;
                exp--;
            }
            exp++;
        }

        exp -= 1022;
        // Build mantissa in [0.5, 1) by setting exponent to 1022 (biased -1).
        long mantissaRaw = signBit | (1022L << 52) | mantissaBits;
        double mantissa = BitConverter.Int64BitsToDouble(mantissaRaw);
        return (mantissa, exp);
    }
}
