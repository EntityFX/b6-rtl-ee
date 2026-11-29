namespace EntityFX.Besm6.GateSim;

/// <summary>
/// C#-side phase-contract checker for the gate CPU pipeline.
///
/// It does not execute an ISA.  It samples the gate-owned strobes/latches and
/// rejects impossible phase combinations or stale decode latches before they can
/// be mistaken for a working continuous pipeline.  The operand-window checks
/// verify that ``mem_phys`` and ``mem_dout`` follow the gate-latched effective
/// address rather than a host-computed memory read.
/// </summary>
public static class GatePhaseContract
{
    private const ulong Mask48 = 0xFFFF_FFFF_FFFFUL;

    public sealed record Sample(
        int Step, int Stage, bool Rpk, bool Pvr, bool Spop, bool Izop,
        bool Retire, int K, bool H, string FdW, int FdOp, int FdEa,
        int FdReg, string FetchData, int OperandAddr, string MemDout,
        int MemPhys, bool Trap, bool Halted, bool Hold, bool Clear,
        bool Ready, bool Valid, long Retired, string[] MemWords);

    public sealed record Result(
        bool Ok, int Samples, string[] Errors, Sample[] FirstSamples);

    public static Sample Capture(GateMachine machine, int step, long retired)
    {
        ArgumentNullException.ThrowIfNull(machine);
        int stage = (machine.HasDff("us_stage0")
                        ? (machine.GetDff("us_stage0") == LogicLevel.One ? 1 : 0)
                        : 0)
                    | (machine.HasDff("us_stage1")
                        ? (machine.GetDff("us_stage1") == LogicLevel.One ? 2 : 0)
                        : 0);
        string[] memWords = Enumerable.Range(0, 8)
            .Select(word => $"0x{ReadWord(machine, bit => $"mem_word{word}b{bit}", 50):X13}")
            .ToArray();
        return new Sample(
            step,
            stage,
            Strobe(machine, "us_rpk"),
            Strobe(machine, "us_pvr"),
            Strobe(machine, "us_spop"),
            Strobe(machine, "us_izop"),
            Strobe(machine, "us_retire"),
            (int)ReadWord(machine, bit => $"fd_k{bit}", 15),
            machine.GetDff("fd_h") == LogicLevel.One,
            $"0x{ReadWord(machine, bit => $"fd_w{bit}", 24):X6}",
            (int)ReadWord(machine, bit => $"fd_op{bit}", 7),
            (int)ReadWord(machine, bit => $"fd_ea{bit}", 15),
            (int)ReadWord(machine, bit => $"fd_reg{bit}", 4),
            $"0x{(machine.HasInput("root.fetch_data0")
                ? ReadInput(machine, bit => $"root.fetch_data{bit}", 48) : 0UL):X12}",
            (int)ReadWord(machine, bit => $"gate_mem_addr{bit}", 15),
            $"0x{ReadWord(machine, bit => $"mem_dout{bit}", 50):X13}",
            (int)ReadWord(machine, bit => $"mem_phys{bit}", 3),
            Strobe(machine, "gate_trap"),
            Strobe(machine, "gate_halted"),
            Strobe(machine, "us_hold"),
            Strobe(machine, "us_clear"),
            Strobe(machine, "us_ready"),
            Strobe(machine, "us_valid"),
            retired,
            memWords);
    }

    public static Result Validate(IReadOnlyList<Sample> samples)
    {
        ArgumentNullException.ThrowIfNull(samples);
        var errors = new List<string>();
        Sample? previous = null;
        for (int index = 0; index < samples.Count; index++)
        {
            Sample sample = samples[index];
            string at = $"step {sample.Step}";
            // Sample is captured after the edge, so it shows the *next* stage:
            // RPK->prepared(1), SPOP->active(2), IZOP->complete(3), RETIRE->idle(0).
            if (sample.Rpk && sample.Stage != 1)
                errors.Add($"{at}: RPK is not followed by prepared stage (stage={sample.Stage})");
            if (sample.Pvr && !sample.Rpk)
                errors.Add($"{at}: PVR without RPK");
            if (sample.Spop && sample.Stage != 2)
                errors.Add($"{at}: SPOP is not followed by active stage (stage={sample.Stage})");
            if (sample.Izop && sample.Stage != 3)
                errors.Add($"{at}: IZOP is not followed by complete stage (stage={sample.Stage})");
            if (sample.Retire && sample.Stage != 0)
                errors.Add($"{at}: RETIRE is not followed by idle stage (stage={sample.Stage})");
            if (sample.Clear && (sample.Rpk || sample.Spop || sample.Izop || sample.Retire))
                errors.Add($"{at}: general clear must dominate issue strobes");
            if (sample.Hold && (sample.Spop || sample.Izop))
                errors.Add($"{at}: hold suppresses SPOP/IZOP");
            if (sample.Spop && !sample.Ready)
                errors.Add($"{at}: SPOP without gate operand-ready flag");

            if (previous is not null)
            {
                long delta = sample.Retired - previous.Retired;
                if (delta < 0)
                    errors.Add($"{at}: retired count moved backwards");
                else if (sample.Retire && delta != 1)
                    errors.Add($"{at}: RETIRE committed {delta} times, expected 1");
                else if (!sample.Retire && delta != 0)
                    errors.Add($"{at}: retired count changed without RETIRE");
            }

            ulong halfWord = ParseHex(sample.FdW);
            int decodedOpcode = DecodeOpcode(halfWord);
            if (sample.FdOp != decodedOpcode)
                errors.Add($"{at}: fd_op={sample.FdOp} but fd_w decodes to {decodedOpcode}");

            if (sample.Rpk)
            {
                ulong fetchWord = ParseHex(sample.FetchData);
                ulong selected = sample.H ? fetchWord & 0xFFFFFFUL
                    : (fetchWord >> 24) & 0xFFFFFFUL;
                if (halfWord != selected)
                    errors.Add($"{at}: fd_w={sample.FdW} but selected fetch half is 0x{selected:X6}");
                int expectedEa = (int)(selected & 0xFFF);
                if (((selected >> 18) & 1) == 1) expectedEa |= 0x7000;
                if (sample.FdEa != expectedEa)
                    errors.Add($"{at}: fd_ea={sample.FdEa} but fd_w field is {expectedEa}");
                int expectedReg = (int)((selected >> 20) & 0xF);
                if (sample.FdReg != expectedReg)
                    errors.Add($"{at}: fd_reg={sample.FdReg} but fd_w field is {expectedReg}");
            }

            if (sample.Spop)
            {
                // Stack pop forms legitimately replace EA with M15-1 at SPOP.
                if (sample.FdOp is not (1 or 33 or 35) && sample.OperandAddr != sample.FdEa)
                    errors.Add($"{at}: operand address={sample.OperandAddr} but fd_ea={sample.FdEa}");
                int expectedPhys = sample.OperandAddr & 0x7;
                if (sample.MemPhys != expectedPhys)
                    errors.Add($"{at}: mem_phys={sample.MemPhys} but gate EA low bits are {expectedPhys}");
                ulong dout = ParseHex(sample.MemDout);
                if ((dout & ~Mask48) != 0)
                    errors.Add($"{at}: mem_dout has non-functional control bits 0x{dout:X13}");
                if (sample.MemPhys < 0 || sample.MemPhys >= sample.MemWords.Length)
                {
                    errors.Add($"{at}: mem_phys={sample.MemPhys} is outside the 8-word window");
                }
                else
                {
                    ulong expectedDout = ParseHex(sample.MemWords[sample.MemPhys]) & Mask48;
                    if ((dout & Mask48) != expectedDout)
                        errors.Add($"{at}: mem_dout=0x{dout & Mask48:X12} "
                            + $"but window word {sample.MemPhys} is 0x{expectedDout:X12}");
                }
            }
            previous = sample;
        }
        return new Result(errors.Count == 0, samples.Count, errors.ToArray(),
            samples.Take(16).ToArray());
    }

    public static int DecodeOpcode(ulong half)
    {
        half &= 0xFFFFFFUL;
        return ((half >> 19) & 1) == 0
            ? (int)((half >> 12) & 0x3F)
            : 64 + (int)((((half >> 12) & 0xF8) >> 3) & 0xF);
    }

    private static bool Strobe(GateMachine machine, string name) =>
        machine.HasDff(name) && machine.GetDff(name) == LogicLevel.One;

    private static ulong ReadWord(GateMachine machine, Func<int, string> name,
        int width)
    {
        ulong value = 0;
        for (int bit = 0; bit < width; bit++)
            if (machine.GetDff(name(bit)) == LogicLevel.One) value |= 1UL << bit;
        return value;
    }

    private static ulong ReadInput(GateMachine machine, Func<int, string> name,
        int width)
    {
        ulong value = 0;
        for (int bit = 0; bit < width; bit++)
            if (machine.GetInput(name(bit)) == LogicLevel.One) value |= 1UL << bit;
        return value;
    }

    private static ulong ParseHex(string text) =>
        ulong.Parse(text.AsSpan(2), System.Globalization.NumberStyles.HexNumber);
}
