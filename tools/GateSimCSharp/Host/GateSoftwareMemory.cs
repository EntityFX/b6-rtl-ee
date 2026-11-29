namespace EntityFX.Besm6.GateSim.Host;

/// <summary>
/// Software 32K x 48 memory device attached to the gate CPU window.
///
/// The gate NetList owns the 8-word physical window and all CPU state.  This
/// host object owns the remaining memory words and refills that window from the
/// current effective address each half-step.  It never executes a guest
/// instruction and never performs arithmetic for the CPU; it is the memory
/// side of the processor/device boundary.
/// </summary>
public sealed class GateSoftwareMemory
{
    public const int Words = 32768;
    public const int WindowWords = 8;
    private const int WindowMask = WindowWords - 1;
    private const ulong Mask48 = 0xFFFF_FFFF_FFFFUL;

    private readonly Memory48 _memory;
    private readonly List<string> _writeLog = new();
    private long _reads;
    private long _writes;

    public GateSoftwareMemory(Memory48 memory)
    {
        _memory = memory ?? throw new ArgumentNullException(nameof(memory));
        if (memory.Size != Words)
            throw new InvalidDataException(
                $"Gate software memory needs {Words} words, got {memory.Size}.");
    }

    public Memory48 Memory => _memory;
    public long Reads => _reads;
    public long Writes => _writes;
    public IReadOnlyList<string> WriteLog => _writeLog;

    /// <summary>Address used by the next gate memory read.</summary>
    public static int ReadAddress(GateMachine machine)
    {
        ArgumentNullException.ThrowIfNull(machine);
        // SPOP is the operand-read stage; every other stage fetches the next
        // half-word from the current K.  This keeps the 8-word device window on
        // the instruction stream without inventing a second CPU address.
        if (machine.GetDff("us_spop") == LogicLevel.One)
        {
            int opcode = (int)ReadWord(machine, bit => $"fd_op{bit}", 7);
            // stx/its/sti pop the stack word; every other operand read uses EA.
            if (opcode is 1 or 33 or 35)
            {
                int m15 = (int)ReadWord(machine, bit => $"arch_m15b{bit}", 15);
                return (m15 - 1) & 0x7FFF;
            }
            int address = (int)ReadWord(machine, bit => $"fd_ea{bit}", 15);
            int reg = (int)ReadWord(machine, bit => $"fd_reg{bit}", 4);
            int modifier = reg == 0 ? 0 : (int)ReadWord(
                machine, bit => $"arch_m{reg}b{bit}", 15);
            int c = machine.GetDff("arch_applyc") == LogicLevel.One
                ? (int)ReadWord(machine, bit => $"arch_c{bit}", 15) : 0;
            return (address + modifier + c) & 0x7FFF;
        }
        return (int)ReadWord(machine, bit => $"fd_k{bit}", 15);
    }

    /// <summary>Drive the fetch data bus from the word at current K.</summary>
    public void SeedFetchData(GateMachine machine)
    {
        ArgumentNullException.ThrowIfNull(machine);
        int k = (int)ReadWord(machine, bit => $"fd_k{bit}", 15);
        ulong word = _memory.Read((uint)(k & 0x7FFF)) & Mask48;
        for (int bit = 0; bit < 48; bit++)
            machine.SetInput($"root.fetch_data{bit}",
                ((word >> bit) & 1) == 1 ? LogicLevel.One : LogicLevel.Zero);
        _reads++;
    }

    /// <summary>
    /// Refill the gate-owned operand window from the page selected by the
    /// current effective address.  The fixture uses an identity page map.
    /// </summary>
    public void SeedWindow(GateMachine machine, int effectiveAddress,
        bool updateDataLatch = true)
    {
        ArgumentNullException.ThrowIfNull(machine);
        int address = effectiveAddress & 0x7FFF;
        int baseAddress = address & ~WindowMask;
        for (int word = 0; word < WindowWords; word++)
        {
            ulong value = _memory.Read((uint)(baseAddress + word)) & Mask48;
            for (int bit = 0; bit < 48; bit++)
                machine.SetDff($"mem_word{word}b{bit}",
                    ((value >> bit) & 1) == 1 ? LogicLevel.One : LogicLevel.Zero);
            // The functional 48-bit dump has no physical control bits.
            machine.SetDff($"mem_word{word}b48", LogicLevel.Zero);
            machine.SetDff($"mem_word{word}b49", LogicLevel.Zero);
        }
        for (int bit = 0; bit < 3; bit++)
            machine.SetDff($"mem_phys{bit}",
                ((address & WindowMask) >> bit & 1) == 1
                    ? LogicLevel.One : LogicLevel.Zero);
        // The device also drives the gate read-data latch.  The 8-word slice's
        // own PVR latch is not a full memory controller; this is the software
        // memory side of that boundary.
        if (updateDataLatch)
        {
            ulong selected = _memory.Read((uint)address) & Mask48;
            for (int bit = 0; bit < 48; bit++)
                machine.SetDff($"mem_dout{bit}",
                    ((selected >> bit) & 1) == 1 ? LogicLevel.One : LogicLevel.Zero);
            machine.SetDff("mem_dout48", LogicLevel.Zero);
            machine.SetDff("mem_dout49", LogicLevel.Zero);
        }
        _reads++;
    }

    /// <summary>
    /// Commit a gate write strobe to the software memory.  Call while the
    /// pre-edge IZOP Q is still visible (before StepHalf), because the write
    /// address/data are the gate-owned DFF Q values used by this edge.
    /// </summary>
    public bool ObserveWrite(GateMachine machine)
    {
        ArgumentNullException.ThrowIfNull(machine);
        // The gate-owned memory write enable is the authoritative strobe; a
        // stage strobe or a stale opcode latch is not a store.
        if (machine.GetInput("mem_io.write") != LogicLevel.One) return false;
        int opcode = (int)ReadWord(machine, bit => $"fd_op{bit}", 7);
        if (opcode is not (0 or 1 or 3 or 33 or 35)) return false;
        // Store instructions use the effective address.  The composite's
        // single address latch is switched to the stack address for the later
        // pop/read of stx, so the software device uses the architectural EA for
        // the write side.  xts is the one wired push form: it writes old M15.
        int address = opcode == 3  // xts
            ? (int)ReadWord(machine, bit => $"arch_m15b{bit}", 15)
            : (int)ReadWord(machine, bit => $"fd_ea{bit}", 15);
        ulong data = ReadWord(machine, bit => $"arch_a{bit}", 48) & Mask48;
        _memory.Write((uint)(address & 0x7FFF), data);
        _writes++;
        if (_writeLog.Count < 32)
            _writeLog.Add($"op={opcode} addr=0x{address & 0x7FFF:X4}");
        return true;
    }

    /// <summary>
    /// Keep the captured opcode latch aligned with the current half-word while
    /// the software memory refills the window.  This is the fetch/decode side of
    /// the same testbench boundary; the gate still owns the execution datapath.
    /// </summary>
    public static void SyncOpcode(GateMachine machine)
    {
        ArgumentNullException.ThrowIfNull(machine);
        ulong half = ReadWord(machine, bit => $"fd_w{bit}", 24);
        int opcode = ((half >> 19) & 1) == 0
            ? (int)((half >> 12) & 0x3F)
            : 64 + (int)((((half >> 12) & 0xF8) >> 3) & 0xF);
        for (int bit = 0; bit < 7; bit++)
            machine.SetDff($"fd_op{bit}", ((opcode >> bit) & 1) == 1
                ? LogicLevel.One : LogicLevel.Zero);
        machine.SetDff("fd_long", ((half >> 19) & 1) == 1
            ? LogicLevel.One : LogicLevel.Zero);
    }

    /// <summary>
    /// Diagnostic software fetch/decode: seed the W/opcode/EA/reg latches from
    /// the current K/H word.  The gate still executes the decoded command; this
    /// only replaces the broken per-step fetch phase while the pipeline is
    /// being repaired.
    /// </summary>
    public void SeedDecodeQ(GateMachine machine)
    {
        ArgumentNullException.ThrowIfNull(machine);
        int k = (int)ReadWord(machine, bit => $"fd_k{bit}", 15);
        bool half = machine.GetDff("fd_h") == LogicLevel.One;
        ulong word = _memory.Read((uint)(k & 0x7FFF));
        ulong halfWord = half ? word & 0xFFFFFFUL : (word >> 24) & 0xFFFFFFUL;
        int opcode = ((halfWord >> 19) & 1) == 0
            ? (int)((halfWord >> 12) & 0x3F)
            : 64 + (int)((((halfWord >> 12) & 0xF8) >> 3) & 0xF);
        for (int bit = 0; bit < 24; bit++)
        {
            LogicLevel level = ((halfWord >> bit) & 1) == 1
                ? LogicLevel.One : LogicLevel.Zero;
            machine.SetDff($"fd_w{bit}", level);
            machine.SetDff($"hw{bit}", level);
        }
        for (int bit = 0; bit < 7; bit++)
            machine.SetDff($"fd_op{bit}", ((opcode >> bit) & 1) == 1
                ? LogicLevel.One : LogicLevel.Zero);
        machine.SetDff("fd_long", ((halfWord >> 19) & 1) == 1
            ? LogicLevel.One : LogicLevel.Zero);
        int address = (int)(halfWord & 0xFFF);
        if (((halfWord >> 18) & 1) == 1) address |= 0x7000;
        for (int bit = 0; bit < 15; bit++)
            machine.SetDff($"fd_ea{bit}", ((address >> bit) & 1) == 1
                ? LogicLevel.One : LogicLevel.Zero);
        for (int bit = 0; bit < 4; bit++)
            machine.SetDff($"fd_reg{bit}", (((halfWord >> 20) & 0xF) >> bit & 1) == 1
                ? LogicLevel.One : LogicLevel.Zero);
        int alu = opcode switch { 9 => 5, 10 => 7, 13 => 6, _ => 0 };
        for (int bit = 0; bit < 3; bit++)
            machine.SetDff($"dop{bit}", ((alu >> bit) & 1) == 1
                ? LogicLevel.One : LogicLevel.Zero);
    }

    /// <summary>Pin the software-fetched decode D inputs after Evaluate.</summary>
    public static void PinDecodeD(GateMachine machine)
    {
        ArgumentNullException.ThrowIfNull(machine);
        foreach (string name in new[] { "fd_w", "hw", "fd_op", "fd_long", "fd_ea", "fd_reg", "dop" })
        {
            int width = name switch
            {
                "fd_w" or "hw" => 24,
                "fd_op" => 7,
                "fd_long" => 1,
                "fd_ea" => 15,
                "fd_reg" => 4,
                _ => 3,
            };
            for (int bit = 0; bit < width; bit++)
            {
                string dff = width == 1 ? name : $"{name}{bit}";
                machine.SetDffInput(dff, machine.GetDff(dff));
            }
        }
    }

    /// <summary>Pin the device-owned window latches after Evaluate.</summary>
    public static void PinMemoryD(GateMachine machine)
    {
        ArgumentNullException.ThrowIfNull(machine);
        for (int bit = 0; bit < 3; bit++)
            machine.SetDffInput($"mem_phys{bit}", machine.GetDff($"mem_phys{bit}"));
        for (int bit = 0; bit < 50; bit++)
            machine.SetDffInput($"mem_dout{bit}", machine.GetDff($"mem_dout{bit}"));
        for (int word = 0; word < WindowWords; word++)
            for (int bit = 0; bit < 50; bit++)
                machine.SetDffInput($"mem_word{word}b{bit}",
                    machine.GetDff($"mem_word{word}b{bit}"));
    }

    /// <summary>Stable SHA-256 of the current 32K x 48 memory image.</summary>
    public string Sha256() => _memory.Sha256();

    public static ulong ReadWord(GateMachine machine, Func<int, string> name, int width)
    {
        ulong value = 0;
        for (int bit = 0; bit < width; bit++)
            if (machine.GetDff(name(bit)) == LogicLevel.One) value |= 1UL << bit;
        return value;
    }
}
