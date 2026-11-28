using System.Numerics;

namespace EntityFX.Besm6.GateSim.Native;

/// <summary>
/// C# port of the functional BESM-6 instruction step used by
/// chips/machine_core.py and chips/floating.py.  This is an explicit opt-in
/// native execution core in GateSimCSharp, not a hardware or timing claim.
/// Host services are injected through a callback and never execute guest code.
/// </summary>
public static class NativeIsa
{
    // SHORT opcode table (MADLEN), indices 000-077, verbatim from tools/besm6tape.py.
    private static readonly string[] Short =
    [
        "atx", "stx", "mod", "xts", "a+x", "a-x", "x-a", "amx",
        "xta", "aax", "aex", "arx", "avx", "aox", "a/x", "a*x",
        "apx", "aux", "acx", "anx", "e+x", "e-x", "asx", "xtr",
        "rte", "yta", "ext", "*33", "e+n", "e-n", "asn", "ntr",
        "ati", "sti", "ita", "its", "mtj", "j+m", "*46", "*47",
        "*50", "*51", "*52", "*53", "*54", "*55", "*56", "*57",
        "*60", "*61", "*62", "*63", "*64", "*65", "*66", "*67",
        "*70", "*71", "*72", "*73", "*74", "*75", "*76", "*77",
    ];

    // LONG opcode table (0200-0370), verbatim from tools/besm6tape.py.
    private static readonly string[] Long =
    [
        "*20", "*21", "utc", "wtc", "vtm", "utm", "uza", "u1a",
        "uj", "vjm", "ij", "stop", "vzm", "v1m", "*36", "vlm",
    ];

    private const ulong Mask48 = (1UL << 48) - 1;
    private const long Bit40 = 1L << 39;
    private const long Bit41 = 1L << 40;
    private const long Bit42 = 1L << 41;
    private const ulong UBit41 = 1UL << 40;
    private const ulong UBit48 = 1UL << 47;
    private const long Bits40 = (1L << 40) - 1;
    private const long Bits41 = (1L << 41) - 1;
    private const long Bits42 = (1L << 42) - 1;
    private const ulong UBbits40 = (1UL << 40) - 1;
    private const ulong UBbits41 = (1UL << 41) - 1;
    private const ulong UBbits48 = (1UL << 48) - 1;
    private const ulong Saturate = 0xFEFF_FFFF_FFFFUL;

    private const int RNormDisable = 0x01;
    private const int RRoundDisable = 0x02;
    private const int RLog = 0x04;
    private const int RMult = 0x08;
    private const int RAdd = 0x10;
    private const int ROvfDisable = 0x20;

    // C# PageAssignment.ResolveOperand / MemoryInstructionExecutor.PrepareStack.
    private static readonly HashSet<string> StackLoadOps = new(StringComparer.Ordinal)
    {
        "xta", "a+x", "a-x", "x-a", "amx", "a*x", "a/x", "avx", "asx", "xtr",
        "aax", "aex", "arx", "aox", "apx", "aux", "acx", "anx", "e+x", "e-x",
        "wtc",
    };

    public static DecodedHalf Decode(int half)
    {
        int h = half & 0xFFFFFF;
        int reg = (h >> 20) & 0xF;
        bool isLong = ((h >> 19) & 1) != 0;
        string name;
        int addr;
        if (isLong)
        {
            int op = (h >> 12) & 0xF8;
            addr = h & 0x7FFF;
            name = Long[(op >> 3) & 0xF];
        }
        else
        {
            int op = (h >> 12) & 0x3F;
            addr = h & 0xFFF;
            if (((h >> 18) & 1) != 0)
                addr |= 0x7000;
            name = Short[op];
        }
        return new DecodedHalf(name, addr, reg, isLong);
    }

    /// <summary>
    /// Execute the half-word at the current K/H.  The caller owns K/H motion,
    /// memory fetch, BRZ publication and the extracode service boundary.
    /// </summary>
    public static NativeStepResult ExecuteHalf(
        NativeCpuState state,
        int half,
        Func<int, ulong> read,
        Action<int, ulong> write,
        Func<string, int, NativeCpuState, ulong?> extracode)
    {
        DecodedHalf d = Decode(half & 0xFFFFFF);
        string name = d.Name;
        ulong[] m = state.M;
        ulong a = state.A & Mask48;
        ulong y = state.Y & Mask48;
        int r = (int)(state.R & 0x3F);

        // BeginFetchedInstruction: C/ApplyC changes the decoded address field of
        // exactly the next instruction, then ApplyC is consumed.  UTC/WTC may
        // install a new C in the same step; a zero result only clears ApplyC.
        int addr = (d.Addr + (state.ApplyC ? (int)(state.C & 0x7FFF) : 0)) & 0x7FFF;
        state.ApplyC = false;
        if (addr == 0 && d.Reg == 15 && StackLoadOps.Contains(name))
            m[15] = (m[15] - 1) & 0x7FFF;
        int eff = (addr + (int)(m[d.Reg] & 0x7FFF)) & 0x7FFF;
        int? jump = null;
        bool halted = false;
        bool longInstruction = false;

        void Apply(FloatResult arith)
        {
            a = arith.A;
            y = arith.Y;
            if (arith.Overflow)
            {
                a = Saturate;
                state.Overflow |= true;
            }
        }

        void SetMode(int bit) => r = (r & ~(RLog | RMult | RAdd)) | bit;

        if (name == "stop")
        {
            halted = true;
        }
        else if (name == "xta")
        {
            a = read(eff);
            SetMode(RLog);
        }
        else if (name == "atx")
        {
            write(eff, a);
            if (addr == 0 && d.Reg == 15)
                m[15] = (m[15] + 1) & 0x7FFF;
        }
        else if (name == "a+x")
        {
            SetMode(RAdd);
            Apply(FloatAdd(a, read(eff), false, false, r, y));
        }
        else if (name == "a-x")
        {
            SetMode(RAdd);
            Apply(FloatAdd(a, read(eff), false, true, r, y));
        }
        else if (name == "x-a")
        {
            SetMode(RAdd);
            Apply(FloatAdd(a, read(eff), true, false, r, y));
        }
        else if (name == "amx")
        {
            SetMode(RAdd);
            Apply(FloatAdd(a, read(eff), true, true, r, y));
        }
        else if (name == "a*x")
        {
            SetMode(RMult);
            Apply(FloatMultiply(a, read(eff), r, y));
        }
        else if (name == "a/x")
        {
            SetMode(RMult);
            Apply(FloatDivide(a, read(eff), r, y));
        }
        else if (name == "e+x")
        {
            SetMode(RAdd);
            int exponent = (int)((read(eff) >> 41) & 0x7F);
            Apply(FloatAddExponent(a, exponent - 64, r, y));
        }
        else if (name == "e-x")
        {
            SetMode(RAdd);
            int exponent = (int)((read(eff) >> 41) & 0x7F);
            Apply(FloatAddExponent(a, 64 - exponent, r, y));
        }
        else if (name == "e+n")
        {
            SetMode(RAdd);
            Apply(FloatAddExponent(a, (eff & 0x7F) - 64, r, y));
        }
        else if (name == "e-n")
        {
            SetMode(RAdd);
            Apply(FloatAddExponent(a, 64 - (eff & 0x7F), r, y));
        }
        else if (name == "avx")
        {
            SetMode(RAdd);
            Apply(FloatChangeSign(a, (read(eff) >> 40) & 1UL, r, y));
        }
        else if (name == "asx")
        {
            SetMode(RLog);
            (a, y) = FloatShift(a, y, (int)((read(eff) >> 41) & 0x7F) - 64);
        }
        else if (name == "asn")
        {
            SetMode(RLog);
            (a, y) = FloatShift(a, y, (eff & 0x7F) - 64);
        }
        else if (name == "aax")
        {
            SetMode(RLog);
            a &= read(eff);
            y = 0;
        }
        else if (name == "aex")
        {
            SetMode(RLog);
            y = a;
            a ^= read(eff);
        }
        else if (name == "aox")
        {
            SetMode(RLog);
            a |= read(eff);
            y = 0;
        }
        else if (name == "arx")
        {
            SetMode(RMult);
            a = CyclicAdd(a, read(eff));
            y = 0;
        }
        else if (name == "apx")
        {
            SetMode(RLog);
            a = Pack(a, read(eff));
            y = 0;
        }
        else if (name == "aux")
        {
            SetMode(RLog);
            a = Unpack(a, read(eff));
            y = 0;
        }
        else if (name == "acx")
        {
            SetMode(RLog);
            a = CyclicAdd((ulong)BitOperations.PopCount(a & UBbits48), read(eff));
            y = 0;
        }
        else if (name == "anx")
        {
            SetMode(RLog);
            ulong word = read(eff);
            if (a != 0)
            {
                int bit = Besm6HighestBit(a);
                (_, y) = FloatShift(a, y, 48 - bit);
                a = (ulong)bit;
            }
            else
            {
                y = 0;
            }
            a = CyclicAdd(a, word);
        }
        else if (name == "yta")
        {
            if ((r & RLog) != 0)
            {
                a = y;
            }
            else
            {
                ulong savedY = y;
                ulong tmp = (a & ~UBbits41) | (savedY & UBbits40);
                var ar = FloatAddExponent(tmp, (eff & 0x7F) - 64, r, savedY);
                a = ar.Overflow ? Saturate : ar.A;
                y = savedY;
                state.Overflow |= ar.Overflow;
            }
        }
        else if (name == "ita")
        {
            a = m[eff & 0xF];
            SetMode(RLog);
        }
        else if (name == "ati")
        {
            m[eff & 0xF] = a & 0x7FFF;
        }
        else if (name == "j+m")
        {
            int target = addr & 0xF;
            m[target] = (m[target] + m[d.Reg]) & 0x7FFF;
        }
        else if (name == "mtj")
        {
            m[addr & 0xF] = m[d.Reg];
        }
        else if (name == "vtm")
        {
            m[d.Reg] = (ulong)addr;
        }
        else if (name == "utm")
        {
            m[d.Reg] = (ulong)eff;
        }
        else if (name == "uj")
        {
            jump = eff;
        }
        else if (name == "uza")
        {
            y = a;
            if (BranchZero(r, a)) jump = eff;
        }
        else if (name == "u1a")
        {
            y = a;
            if (BranchOne(r, a)) jump = eff;
        }
        else if (name == "vzm")
        {
            if (m[d.Reg] == 0) jump = addr;
        }
        else if (name == "v1m")
        {
            if (m[d.Reg] != 0) jump = addr;
        }
        else if (name == "vlm")
        {
            if (m[d.Reg] != 0)
            {
                m[d.Reg] = (m[d.Reg] + 1) & 0x7FFF;
                jump = addr;
            }
        }
        else if (name == "*36")
        {
            if (m[d.Reg] == 0) jump = addr;
        }
        else if (name == "stx")
        {
            write(eff, a);
            m[15] = (m[15] - 1) & 0x7FFF;
            a = read((int)m[15]);
            SetMode(RLog);
        }
        else if (name == "xts")
        {
            int m15 = (int)m[15];
            write(m15, a);
            m[15] = ((ulong)m15 + 1) & 0x7FFF;
            a = read((addr + (int)m[d.Reg]) & 0x7FFF);
            SetMode(RLog);
        }
        else if (name == "its")
        {
            int m15 = (int)m[15];
            write(m15, a);
            m[15] = ((ulong)m15 + 1) & 0x7FFF;
            a = m[eff & 0xF];
            SetMode(RLog);
        }
        else if (name == "sti")
        {
            ulong savedA = a;
            int target = eff & 0xF;
            int loadAddress;
            if (target == 15)
            {
                loadAddress = (int)(savedA & 0x7FFF);
            }
            else
            {
                m[15] = (m[15] - 1) & 0x7FFF;
                loadAddress = (int)m[15];
            }
            m[target] = savedA & 0x7FFF;
            a = read(loadAddress);
            SetMode(RLog);
        }
        else if (name == "vjm")
        {
            // C# advances K/H before dispatch; the saved return point is K+1.
            m[d.Reg] = (ulong)((state.K + 1) & 0x7FFF);
            jump = addr;
        }
        else if (name == "rte")
        {
            a = (((ulong)(r & eff & 0x7F) << 41)) & Mask48;
            SetMode(RLog);
        }
        else if (name == "ntr")
        {
            r = addr & 0x3F;
        }
        else if (name == "xtr")
        {
            r = (int)((read(eff) >> 41) & 0x3F);
        }
        else if (name == "wtc")
        {
            ulong value = read(eff) & 0x7FFF;
            if (value != 0)
            {
                state.C = value;
                state.ApplyC = true;
            }
            else
            {
                state.ApplyC = false;
            }
        }
        else if (name == "utc")
        {
            if (eff != 0)
            {
                state.C = (ulong)eff;
                state.ApplyC = true;
            }
            else
            {
                state.ApplyC = false;
            }
        }
        else if (name.StartsWith('*'))
        {
            m[14] = (ulong)eff;
            ulong? ej = extracode(name, eff, state);
            if (ej.HasValue) jump = (int)(ej.Value & 0x7FFF);
            // Hosted services may mutate architectural registers.
            a = state.A & Mask48;
            y = state.Y & Mask48;
            r = (int)(state.R & 0x3F);
            // Functional C# ExtracodeInstructionExecutor sets logical R.
            SetMode(RLog);
            longInstruction = true;
            if (name == "*74") halted = true;
        }
        else
        {
            throw new NotSupportedException($"{name}: instruction not implemented in native core");
        }

        m[0] = 0;
        state.A = a & Mask48;
        state.Y = y & Mask48;
        state.R = (ulong)(r & 0x3F);
        return new NativeStepResult(jump, halted, longInstruction, state.Overflow);
    }

    private static long SignExtend(long v, int bits)
    {
        long mask = (1L << bits) - 1;
        v &= mask;
        long sign = 1L << (bits - 1);
        if ((v & sign) != 0) v -= 1L << bits;
        return v;
    }

    private static int HighestBit(ulong value) =>
        value == 0 ? -1 : 63 - BitOperations.LeadingZeroCount(value);

    private struct ME
    {
        public int Exponent;
        public long Mantissa;

        public ME(ulong word)
        {
            word &= Mask48;
            Exponent = (int)((word >> 41) & 0x7F);
            Mantissa = SignExtend((long)(word & UBbits41), 41);
        }

        public void Negate() => Mantissa = unchecked(-Mantissa);

        public bool IsNegative() => (Mantissa & Bit42) != 0;

        public bool IsDenormal() => (((Mantissa >> 40) ^ (Mantissa >> 41)) & 1) != 0;

        public void NormalizeRight()
        {
            Mantissa >>= 1;
            Exponent++;
        }

        public long Multiply(long x)
        {
            int negative = 0;
            if (Mantissa < 0)
            {
                Mantissa = unchecked(-Mantissa);
                negative ^= 1;
            }
            if (x < 0)
            {
                x = unchecked(-x);
                negative ^= 1;
            }
            long a = x >> 20;
            long b = x & 0xFFFFF;
            long mr = unchecked(Mantissa * b);
            Mantissa = unchecked(Mantissa * a);
            mr = unchecked(mr + ((Mantissa & 0xFFFFF) << 20));
            Mantissa >>= 20;
            Mantissa = unchecked(Mantissa + (mr >> 40));
            mr &= Bits40;
            if (negative != 0)
            {
                Mantissa = ~Mantissa;
                mr ^= Bits40;
                mr = unchecked(mr + 1);
                Mantissa = unchecked(Mantissa + (mr >> 40));
                mr &= Bits40;
            }
            return mr;
        }
    }

    private readonly record struct FloatResult(ulong A, ulong Y, bool RoundOnOutput, bool Overflow);

    private static FloatResult Zero(ulong prevY) =>
        new(0UL, prevY & ~UBbits40 & Mask48, false, false);

    private static FloatResult NormalizeEvaluate(ME a, ulong y, bool roundFlag, int r, ulong prevY)
    {
        y &= UBbits48;
        long rr = 0;
        if ((r & RNormDisable) == 0)
        {
            int i = (int)((a.Mantissa >> 39) & 3);
            if (i == 0)
            {
                long nb = a.Mantissa & Bits40;
                if (nb != 0)
                {
                    int cnt = 39 - HighestBit((ulong)nb);
                    nb <<= cnt;
                    rr = (long)((y >> (40 - cnt)) & UBbits40);
                    a.Mantissa = nb | rr;
                    y = (y << cnt) & UBbits48;
                    a.Exponent -= cnt;
                }
                else
                {
                    nb = (long)(y & UBbits40);
                    if (nb != 0)
                    {
                        int cnt = 39 - HighestBit((ulong)nb);
                        rr = (long)y;
                        nb <<= cnt;
                        a.Mantissa = nb;
                        y = 0;
                        a.Exponent -= 40 + cnt;
                    }
                    else
                    {
                        return Zero(prevY);
                    }
                }
            }
            else if (i == 3)
            {
                long nb = ~a.Mantissa & Bits40;
                if (nb != 0)
                {
                    int cnt = 39 - HighestBit((ulong)nb);
                    nb = (nb << cnt) | ((1L << cnt) - 1);
                    rr = (long)((y >> (40 - cnt)) & UBbits40);
                    a.Mantissa = Bit41 | (~nb & Bits40) | rr;
                    y = (y << cnt) & UBbits48;
                    a.Exponent -= cnt;
                }
                else
                {
                    nb = ~((long)y) & Bits40;
                    if (nb != 0)
                    {
                        int cnt = 39 - HighestBit((ulong)nb);
                        rr = (long)y;
                        nb = (nb << cnt) | ((1L << cnt) - 1);
                        a.Mantissa = Bit41 | (~nb & Bits40);
                        y = 0;
                        a.Exponent -= 40 + cnt;
                    }
                    else
                    {
                        rr = 1;
                        a.Mantissa = Bit41;
                        y = 0;
                        a.Exponent -= 80;
                    }
                }
            }
            if (rr != 0) roundFlag = false;
        }

        if ((a.Exponent & 0x8000) != 0) return Zero(prevY);

        bool roundOnOutput = (r & RRoundDisable) == 0 && roundFlag;
        long unrounded = a.Mantissa;
        if (roundOnOutput) a.Mantissa |= 1;
        if (a.Mantissa == 0 && (r & RNormDisable) == 0) return Zero(prevY);

        ulong A = (((ulong)(a.Exponent & 0x7F) << 41) | ((ulong)unrounded & UBbits41)) & Mask48;
        ulong Y = y & UBbits40;
        bool overflow = (a.Exponent & 0x80) != 0 && (r & ROvfDisable) == 0;
        return new FloatResult(A, Y, roundOnOutput, overflow);
    }

    private static FloatResult FloatAdd(ulong acc, ulong val, bool negateA, bool negateVal, int r, ulong prevY)
    {
        var a = new ME(acc);
        var word = new ME(val);
        if (!negateA)
        {
            if (negateVal) word.Negate();
        }
        else if (!negateVal)
        {
            a.Negate();
        }
        else
        {
            if (a.IsNegative()) a.Negate();
            if (!word.IsNegative()) word.Negate();
        }
        int diff = a.Exponent - word.Exponent;
        ME a1, a2;
        if (diff < 0)
        {
            diff = -diff;
            a1 = a;
            a2 = word;
        }
        else
        {
            a1 = word;
            a2 = a;
        }
        ulong y = 0;
        bool neg = a1.IsNegative();
        bool roundFlag = false;
        if (diff == 0)
        {
        }
        else if (diff <= 40)
        {
            y = ((ulong)(a1.Mantissa << (40 - diff)) & UBbits40) & Mask48;
            roundFlag = y != 0;
            long fill = neg ? (-1L << (40 - diff)) : 0L;
            a1.Mantissa = ((a1.Mantissa >> diff) | fill) & Bits42;
        }
        else if (diff <= 80)
        {
            int d2 = diff - 40;
            roundFlag = a1.Mantissa != 0;
            long fill = neg ? (-1L << (40 - d2)) : 0L;
            y = ((ulong)(((a1.Mantissa >> d2) | fill) & Bits40)) & Mask48;
            a1.Mantissa = neg ? Bits42 : 0;
        }
        else
        {
            roundFlag = a1.Mantissa != 0;
            if (neg)
            {
                y = UBbits40;
                a1.Mantissa = Bits42;
            }
            else
            {
                y = 0;
                a1.Mantissa = 0;
            }
        }
        a.Exponent = a2.Exponent;
        a.Mantissa = unchecked(a1.Mantissa + a2.Mantissa);
        if (a.IsDenormal())
        {
            roundFlag |= (a.Mantissa & 1) != 0;
            y = (y >> 1) | ((ulong)(a.Mantissa & 1) << 39);
            a.NormalizeRight();
        }
        return NormalizeEvaluate(a, y, roundFlag, r, prevY);
    }

    private static FloatResult FloatAddExponent(ulong acc, int val, int r, ulong prevY)
    {
        var a = new ME(acc);
        a.Exponent = unchecked(a.Exponent + val);
        return NormalizeEvaluate(a, 0, false, r, prevY);
    }

    private static FloatResult FloatChangeSign(ulong acc, ulong negate, int r, ulong prevY)
    {
        var a = new ME(acc);
        if (negate != 0)
        {
            a.Negate();
            if (a.IsDenormal()) a.NormalizeRight();
        }
        return NormalizeEvaluate(a, 0, false, r, prevY);
    }

    private static FloatResult FloatMultiply(ulong acc, ulong val, int r, ulong prevY)
    {
        if (acc == 0 || val == 0) return Zero(prevY);
        var a = new ME(acc);
        var word = new ME(val);
        long y = a.Multiply(word.Mantissa);
        a.Exponent = unchecked(a.Exponent + word.Exponent - 64);
        if (a.IsDenormal()) a.NormalizeRight();
        return NormalizeEvaluate(a, (ulong)y & Mask48, y != 0, r, prevY);
    }

    private static ME NrDiv(ME n, ME d)
    {
        var quot = new ME(0);
        if (d.Mantissa == Bit40)
        {
            quot.Mantissa = n.Mantissa;
            quot.Exponent = unchecked(n.Exponent - d.Exponent + 64 + 1);
            return quot;
        }
        n.Mantissa <<= 1;
        d.Mantissa <<= 1;
        if (Math.Abs(n.Mantissa) >= Math.Abs(d.Mantissa)) n.NormalizeRight();
        quot.Exponent = unchecked(n.Exponent - d.Exponent + 64);
        long remainder = n.Mantissa;
        long divisor = d.Mantissa;
        long quotient = 0;
        long bitmask = Bit40;
        while (bitmask > 0)
        {
            if (remainder == 0) break;
            if (unchecked((ulong)(remainder + Bit40 - 1)) < (ulong)(2 * Bit40 - 1))
            {
                remainder = unchecked(remainder * 2);
            }
            else if ((remainder ^ divisor) >= 0)
            {
                quotient = unchecked(quotient + bitmask);
                remainder = unchecked(remainder * 2 - divisor);
            }
            else
            {
                quotient = unchecked(quotient - bitmask);
                remainder = unchecked(remainder * 2 + divisor);
            }
            bitmask >>= 1;
        }
        quot.Mantissa = quotient;
        return quot;
    }

    private static FloatResult FloatDivide(ulong acc, ulong val, int r, ulong prevY)
    {
        if (((val ^ (val << 1)) & UBit41) == 0) return new FloatResult(0, 0, false, false);
        var dividend = new ME(acc);
        var divisor = new ME(val);
        var a = NrDiv(dividend, divisor);
        return NormalizeEvaluate(a, 0, false, r, prevY);
    }

    private static (ulong A, ulong Y) FloatShift(ulong acc, ulong yReg, int nbits)
    {
        _ = yReg; // C# ShiftOperations.Shift derives Y from A, not from the old Y.
        ulong y = 0;
        if (nbits > 0)
        {
            if (nbits < 48)
            {
                y = (acc << (48 - nbits)) & UBbits48;
                acc >>= nbits;
            }
            else
            {
                y = nbits - 48 < 64 ? acc >> (nbits - 48) : 0;
                acc = 0;
            }
        }
        else if (nbits < 0)
        {
            int n = -nbits;
            if (n < 48)
            {
                y = acc >> (48 - n);
                acc = (acc << n) & UBbits48;
            }
            else
            {
                y = n - 48 < 64 ? (acc << (n - 48)) & UBbits48 : 0;
                acc = 0;
            }
        }
        return (acc & UBbits48, y & UBbits48);
    }

    private static int Besm6HighestBit(ulong val)
    {
        val &= UBbits48;
        return val == 0 ? 48 : 49 - (64 - BitOperations.LeadingZeroCount(val));
    }

    private static ulong Pack(ulong val, ulong mask)
    {
        ulong result = 0;
        while (mask != 0)
        {
            if ((mask & 1) != 0)
            {
                result >>= 1;
                if ((val & 1) != 0) result |= UBit48;
            }
            mask >>= 1;
            val >>= 1;
        }
        return result & UBbits48;
    }

    private static ulong Unpack(ulong val, ulong mask)
    {
        ulong result = 0;
        for (int i = 0; i < 48; i++)
        {
            result <<= 1;
            if ((mask & UBit48) != 0)
            {
                if ((val & UBit48) != 0) result |= 1;
                val <<= 1;
            }
            mask <<= 1;
        }
        return result & UBbits48;
    }

    private static ulong CyclicAdd(ulong a, ulong b)
    {
        ulong result = unchecked(a + b);
        if ((result & (1UL << 48)) != 0) result = (result + 1) & UBbits48;
        return result & UBbits48;
    }

    private static bool BranchZero(int r, ulong a)
    {
        if ((r & RAdd) != 0) return (a & UBit41) == 0;
        if ((r & RMult) != 0) return (a & UBit48) != 0;
        if ((r & RLog) != 0) return a == 0;
        return false;
    }

    private static bool BranchOne(int r, ulong a)
    {
        if ((r & RAdd) != 0) return (a & UBit41) != 0;
        if ((r & RMult) != 0) return (a & UBit48) == 0;
        if ((r & RLog) != 0) return a != 0;
        return false;
    }
}

/// <summary>Architectural state owned by the native machine.</summary>
public sealed class NativeCpuState
{
    public ulong A;
    public ulong Y;
    public ulong R;
    public ulong C;
    public bool ApplyC;
    public ulong[] M = new ulong[16];
    public int K;
    public bool Half;
    public bool Overflow;
}

public readonly record struct DecodedHalf(string Name, int Addr, int Reg, bool IsLong);

public readonly record struct NativeStepResult(
    int? Jump, bool Halted, bool LongInstruction, bool Overflow);
