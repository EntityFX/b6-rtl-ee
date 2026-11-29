using System.Security.Cryptography;
using System.Text.Json;

namespace EntityFX.Besm6.GateSim.Host;

/// <summary>
/// Explicit boundary between a CSharpBridge load-time fixture and gate-owned
/// state.  Importing a fixture is not executing a guest instruction: this class
/// only seeds named DFFs and observes NAND-resolved readout inputs.  It never
/// computes guest arithmetic, prints guest output or calls an ISA executor.
/// </summary>
public static class GateFixtureBridge
{
    public const string CheckpointSchema = "besm6-gate-checkpoint-v1";
    public const string Scope = "gate-window-only";
    private const ulong Mask48 = 0xFFFF_FFFF_FFFFUL;
    private const int MemoryWords = 8;
    private const int MemoryWordBits = 50;
    private const int PageWords = 1024;

    /// <summary>NAND-observed first instruction half-word from the seeded window.</summary>
    public sealed record FetchProbe(
        int LogicalAddress, int PhysicalAddress, int WindowBase,
        ulong FixtureWord, ulong GateWord, bool Match,
        int NonBinaryBits, IReadOnlyList<int> PageMap,
        IReadOnlyList<int> ExportedInitialPageMap,
        string FixtureWindowSha256, string GateWindowSha256)
    {
        public bool PhysicalControlBitsPresent => false;
    }

    public sealed record SeedReport(
        string Schema, string LoadKind, string JobSha256, string MemorySha256,
        GateFixtureCpu Cpu, IReadOnlyList<string> MappedFields,
        FetchProbe Fetch, string ControlDriver)
    {
        public bool GuestExecution => false;
        public bool HardwareOsBootProven => false;
        public bool Verified => false;
    }

    public sealed record CpuSnapshot(
        int K, ulong A, ulong Y, int R, ulong C, bool ApplyC, bool RightHalf,
        IReadOnlyList<int> M);

    public static SeedReport Seed(GateFixture fixture, GateMachine machine, int? addressOverride = null)
    {
        ArgumentNullException.ThrowIfNull(fixture);
        ArgumentNullException.ThrowIfNull(machine);
        if (machine.Netlist.Kind != "composite")
            throw new InvalidDataException(
                $"A gate fixture needs a composite netlist, got {machine.Netlist.Kind}.");
        int address = addressOverride ?? fixture.CpuState.K;
        if (address is < 0 or > 0x7FFF)
            throw new InvalidDataException($"Fixture K is outside 15 bits: {address}.");

        int[] exportedPageMap = ReadPageMap(machine);
        // The functional fixture has no physical page map or protection bits.
        // The composite's diagnostic RP initial values exist only to exercise
        // the NAND mux; they must not remap a real guest image.  Override RP
        // with the identity map before seeding memory.
        int[] pageMap = Enumerable.Range(0, 32).ToArray();
        for (int page = 0; page < pageMap.Length; page++)
            for (int bit = 0; bit < 5; bit++)
                machine.SetDff($"mem_rp{page}b{bit}",
                    ((pageMap[page] >> bit) & 1) == 1 ? LogicLevel.One : LogicLevel.Zero);
        int physical = pageMap[address / PageWords] * PageWords + address % PageWords;

        var mapped = new List<string>();
        mapped.Add("RP -> identity page map (fixture has no physical page map)");
        SetWord(machine, bit => $"fd_k{bit}", 15, (ulong)address);
        mapped.Add("K -> fd_k0..14");
        machine.SetDff("fd_h", Level(fixture.CpuState.RightHalf));
        mapped.Add("H -> fd_h");
        SetWord(machine, bit => $"arch_a{bit}", 48, fixture.CpuState.A);
        mapped.Add("A -> arch_a0..47");
        SetWord(machine, bit => $"arch_y{bit}", 48, fixture.CpuState.Y);
        mapped.Add("Y -> arch_y0..47");
        SetWord(machine, bit => $"arch_r{bit}", 6, (ulong)fixture.CpuState.R);
        mapped.Add("R -> arch_r0..5");
        SetWord(machine, bit => $"arch_c{bit}", 15, fixture.CpuState.C);
        mapped.Add("C -> arch_c0..14");
        machine.SetDff("arch_applyc", Level(fixture.CpuState.ApplyC));
        mapped.Add("ApplyC -> arch_applyc");
        for (int index = 1; index <= 15; index++)
        {
            SetWord(machine, bit => $"arch_m{index}b{bit}", 15, (ulong)fixture.CpuState.M[index]);
            mapped.Add($"M{index} -> arch_m{index}b0..14");
        }

        // The 8-word slice is addressed by the low physical bits.  Seed the
        // logical K into the EA latches as an explicit probe precondition so
        // the NAND page mapper selects the same physical word as the boot word.
        SetWord(machine, bit => $"fd_ea{bit}", 15, (ulong)address);
        SetWord(machine, bit => $"arch_ea{bit}", 15, (ulong)address);
        SetWord(machine, bit => $"gate_mem_addr{bit}", 15, (ulong)address);
        mapped.Add("probe EA -> fd_ea0..14/arch_ea0..14/gate_mem_addr0..14");

        int windowBase = physical & ~(MemoryWords - 1);
        ulong fixtureWord = fixture.Memory.Read((uint)physical) & Mask48;
        var windowBytes = new byte[MemoryWords * 6];
        for (int word = 0; word < MemoryWords; word++)
        {
            ulong value = fixture.Memory.Read((uint)(windowBase + word)) & Mask48;
            for (int byteIndex = 0; byteIndex < 6; byteIndex++)
                windowBytes[word * 6 + byteIndex] = (byte)(value >> (40 - 8 * byteIndex));
            SetWord(machine, bit => $"mem_word{word}b{bit}", MemoryWordBits, value);
            // Bits 48/49 are deliberately zero: the 48-bit functional dump has
            // no passport-grade physical control bits.
            machine.SetDff($"mem_word{word}b48", LogicLevel.Zero);
            machine.SetDff($"mem_word{word}b49", LogicLevel.Zero);
        }
        mapped.Add($"memory window {windowBase}..{windowBase + MemoryWords - 1} "
            + "-> mem_word0..7b0..47 (control bits zero)");

        // Do not seed hw/fd_w.  The composite's explicit half-word latch must
        // select the fixture word through NAND logic from mem_dout and fd_h;
        // pre-seeding those DFFs would hide a broken live fetch path.

        string fixtureWindowHash = Convert.ToHexString(SHA256.HashData(windowBytes)).ToLowerInvariant();
        var gateWindowBytes = new byte[windowBytes.Length];
        for (int word = 0; word < MemoryWords; word++)
        {
            ulong value = ReadWord(machine, bit => $"mem_word{word}b{bit}", MemoryWordBits) & Mask48;
            for (int byteIndex = 0; byteIndex < 6; byteIndex++)
                gateWindowBytes[word * 6 + byteIndex] = (byte)(value >> (40 - 8 * byteIndex));
        }
        string gateWindowHash = Convert.ToHexString(SHA256.HashData(gateWindowBytes)).ToLowerInvariant();

        // Evaluate the NAND graph only far enough to resolve readout inputs.
        // No Capture() here: unrelated DFFs must not advance for a probe.
        machine.Evaluate();
        (ulong gateWord, int nonBinary) = ReadBinaryWord(
            bit => machine.GetDffInput($"mem_dout{bit}"), 48);

        var fetch = new FetchProbe(address, physical, windowBase, fixtureWord, gateWord,
            nonBinary == 0 && gateWord == fixtureWord, nonBinary, pageMap,
            exportedPageMap, fixtureWindowHash, gateWindowHash);
        return new SeedReport(
            "besm6-gate-fixture-seed-v1", fixture.LoadKind, fixture.JobSha256,
            fixture.MemorySha256, fixture.CpuState, mapped, fetch,
            "synthetic-composite-inputs-no-guest-execution");
    }

    public static CpuSnapshot ReadCpu(GateMachine machine)
    {
        ArgumentNullException.ThrowIfNull(machine);
        int k = (int)ReadWord(machine, bit => $"fd_k{bit}", 15);
        ulong a = ReadWord(machine, bit => $"arch_a{bit}", 48);
        ulong y = ReadWord(machine, bit => $"arch_y{bit}", 48);
        int r = (int)ReadWord(machine, bit => $"arch_r{bit}", 6);
        ulong c = ReadWord(machine, bit => $"arch_c{bit}", 15);
        bool applyC = machine.GetDff("arch_applyc") == LogicLevel.One;
        bool rightHalf = machine.GetDff("fd_h") == LogicLevel.One;
        var m = new int[16];
        for (int index = 1; index <= 15; index++)
            m[index] = (int)ReadWord(machine, bit => $"arch_m{index}b{bit}", 15);
        return new CpuSnapshot(k, a, y, r, c, applyC, rightHalf, m);
    }

    /// <summary>
    /// Append a gate-state checkpoint with the CSharpBridge field names.  Its
    /// schema and scope deliberately differ: a 5-word window is not a full
    /// memory hash and must never be used to claim an OS boot.
    /// </summary>
    public static void WriteCheckpoint(TextWriter writer, GateMachine machine,
        GateFixture fixture, int step, int logicalAddress)
    {
        ArgumentNullException.ThrowIfNull(writer);
        CpuSnapshot cpu = ReadCpu(machine);
        (ulong word, _) = ReadBinaryWord(bit => machine.GetDffInput($"mem_dout{bit}"), 48);
        var record = new
        {
            schema = CheckpointSchema,
            scope = Scope,
            step,
            k = logicalAddress & 0x7FFF,
            word,
            cpu = new
            {
                k = cpu.K, a = cpu.A, y = cpu.Y, r = cpu.R, c = cpu.C,
                applyC = cpu.ApplyC, rightHalf = cpu.RightHalf, m = cpu.M,
            },
            fixtureMemorySha256 = fixture.MemorySha256,
            guestExecution = "none",
            hardwareOsBootProven = false,
            verified = false,
        };
        writer.WriteLine(JsonSerializer.Serialize(record, new JsonSerializerOptions
        {
            PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        }));
    }

    private static int[] ReadPageMap(GateMachine machine)
    {
        var pages = new int[32];
        for (int page = 0; page < pages.Length; page++)
        {
            int physical = 0;
            for (int bit = 0; bit < 5; bit++)
            {
                LogicLevel level = machine.GetDffInitial($"mem_rp{page}b{bit}");
                if (level is not (LogicLevel.Zero or LogicLevel.One))
                    throw new InvalidDataException($"Gate page map RP{page}/{bit} is not binary.");
                if (level == LogicLevel.One) physical |= 1 << bit;
            }
            pages[page] = physical;
        }
        return pages;
    }

    private static void SetWord(GateMachine machine, Func<int, string> name, int width, ulong value)
    {
        for (int bit = 0; bit < width; bit++)
            machine.SetDff(name(bit), ((value >> bit) & 1) == 1 ? LogicLevel.One : LogicLevel.Zero);
    }

    private static ulong ReadWord(GateMachine machine, Func<int, string> name, int width)
    {
        ulong value = 0;
        for (int bit = 0; bit < width; bit++)
            if (machine.GetDff(name(bit)) == LogicLevel.One) value |= 1UL << bit;
        return value;
    }

    private static (ulong Value, int NonBinary) ReadBinaryWord(Func<int, LogicLevel> level, int width)
    {
        ulong value = 0;
        int nonBinary = 0;
        for (int bit = 0; bit < width; bit++)
        {
            switch (level(bit))
            {
                case LogicLevel.One: value |= 1UL << bit; break;
                case LogicLevel.Zero: break;
                default: nonBinary++; break;
            }
        }
        return (value, nonBinary);
    }

    private static LogicLevel Level(bool one) =>
        one ? LogicLevel.One : LogicLevel.Zero;
}
