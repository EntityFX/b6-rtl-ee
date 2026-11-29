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
            // xts reads the effective address; stx/its/sti read the stack word.
            if (opcode == 3)
                return (int)ReadWord(machine, bit => $"fd_ea{bit}", 15);
            return (int)ReadWord(machine, bit => $"gate_mem_addr{bit}", 15);
        }
        return (int)ReadWord(machine, bit => $"fd_k{bit}", 15);
    }

    /// <summary>
    /// Refill the gate-owned 8-word window from the page selected by the
    /// current effective address.  The fixture uses an identity page map, so
    /// the logical EA is also the physical window address.
    /// </summary>
    public void SeedWindow(GateMachine machine, int effectiveAddress)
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
        ulong selected = _memory.Read((uint)address) & Mask48;
        for (int bit = 0; bit < 48; bit++)
            machine.SetDff($"mem_dout{bit}",
                ((selected >> bit) & 1) == 1 ? LogicLevel.One : LogicLevel.Zero);
        machine.SetDff("mem_dout48", LogicLevel.Zero);
        machine.SetDff("mem_dout49", LogicLevel.Zero);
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
