namespace EntityFX.Besm6.GateSim.Native;

/// <summary>
/// Source-backed 50-bit word policy ported from chips/memory_control_policy.py.
/// Bits 49/48 are half control bits derived from payload parity.  This is a
/// logical policy only: no electrical timing or 48-bit-dump invention is
/// implied, so inversion flags must be supplied explicitly by the caller.
/// </summary>
public static class ControlBits50
{
    public const ulong Mask48 = 0xFFFF_FFFF_FFFFUL;
    public const ulong Mask50 = 0x3_FFFF_FFFF_FFFFUL;
    public const ulong HalfMask = 0xFF_FFFFUL;
    public const ulong LeftControl = 1UL << 49;
    public const ulong RightControl = 1UL << 48;

    public static ulong ValidateData(ulong data)
    {
        if (data > Mask48)
            throw new ArgumentOutOfRangeException(nameof(data), "48-bit payload must fit 48 bits");
        return data;
    }

    public static ulong ValidateRaw(ulong raw)
    {
        if (raw > Mask50)
            throw new ArgumentOutOfRangeException(nameof(raw), "raw50 must fit 50 bits");
        return raw;
    }

    public static ulong Form(ulong data, bool invertLeft, bool invertRight)
    {
        ValidateData(data);
        int left = (int)((data >> 24) & HalfMask);
        int right = (int)(data & HalfMask);
        int leftBit = System.Numerics.BitOperations.PopCount((uint)left) & 1;
        int rightBit = 1 ^ (System.Numerics.BitOperations.PopCount((uint)right) & 1);
        if (invertLeft) leftBit ^= 1;
        if (invertRight) rightBit ^= 1;
        return data | ((ulong)leftBit << 49) | ((ulong)rightBit << 48);
    }

    public static bool LeftControlBit(ulong raw) => (ValidateRaw(raw) & LeftControl) != 0;
    public static bool RightControlBit(ulong raw) => (ValidateRaw(raw) & RightControl) != 0;

    public static bool ValidInstruction(ulong raw, bool right)
    {
        ValidateRaw(raw);
        if (right)
            return ((System.Numerics.BitOperations.PopCount((uint)(raw & HalfMask))
                     + (int)((raw & RightControl) >> 48)) & 1) == 1;
        return ((System.Numerics.BitOperations.PopCount((uint)((raw & Mask48) >> 24))
                 + (int)((raw & LeftControl) >> 49)) & 1) == 0;
    }

    public static bool ValidOperand(ulong raw) =>
        System.Numerics.BitOperations.PopCount(ValidateRaw(raw)) % 2 == 1;

    public static IReadOnlyDictionary<string, object> Describe(ulong raw)
    {
        ValidateRaw(raw);
        return new Dictionary<string, object>
        {
            ["raw"] = raw,
            ["data"] = raw & Mask48,
            ["left_control"] = LeftControlBit(raw),
            ["right_control"] = RightControlBit(raw),
            ["valid_instruction_left"] = ValidInstruction(raw, false),
            ["valid_instruction_right"] = ValidInstruction(raw, true),
            ["valid_operand"] = ValidOperand(raw),
        };
    }
}
