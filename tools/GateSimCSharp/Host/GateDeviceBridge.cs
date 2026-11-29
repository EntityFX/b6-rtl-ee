using EntityFX.Besm6.GateSim.Native;

namespace EntityFX.Besm6.GateSim.Host;

/// <summary>
/// Software device boundary for gate-CPU extracode traps.
///
/// The gate CPU owns instruction issue, registers and the extracode trap
/// verdict.  Device/media work is explicitly outside that NetList: this bridge
/// runs the already ported hosted device services on the same 32K memory image
/// and returns the CPU to the next word.  It does not execute a guest
/// instruction and does not emulate the processor's arithmetic.
/// </summary>
public sealed class GateDeviceBridge
{
    private readonly GateFixture _fixture;
    private readonly NativeIo _io;
    private readonly List<string> _handled = new();

    public GateDeviceBridge(GateFixture fixture)
    {
        _fixture = fixture ?? throw new ArgumentNullException(nameof(fixture));
        _io = new NativeIo(fixture);
    }

    public IReadOnlyList<string> Handled => _handled;
    public string OutputText => _io.OutputText;
    public IReadOnlyList<string> Unhandled => _io.Unhandled;

    public bool TryHandleTrap(GateMachine machine, GateSoftwareMemory memory)
    {
        ArgumentNullException.ThrowIfNull(machine);
        ArgumentNullException.ThrowIfNull(memory);
        if (machine.GetDff("gate_trap") != LogicLevel.One) return false;

        int opcode = (int)ReadWord(machine, bit => $"fd_op{bit}", 7);
        string name = GateOpcodeTable.Name(opcode);
        // Only device/extracode services cross this boundary.  Arithmetic and
        // floating traps stay explicit until they have gate datapaths.
        if (name is not ("*70" or "*64" or "*74" or "*75" or "*67"
            or "*63" or "*65" or "*57")) return false;

        int eff = (int)ReadWord(machine, bit => $"gate_mem_addr{bit}", 15);
        NativeCpuState state = Snapshot(machine, eff);
        _io.Attach(state);
        ulong? jump = _io.Handle(name, eff, state);
        if (name == "*74") _io.Finish();
        CopyBack(machine, state);
        SetWord(machine, bit => $"arch_m14b{bit}", 15, (ulong)eff);

        // The gate microsequence has already advanced K/H past the extracode
        // half-word.  A long instruction therefore returns to that post-state;
        // only an explicit jump replaces it.
        int nextK = jump.HasValue
            ? (int)(jump.Value & 0x7FFF)
            : state.K & 0x7FFF;
        bool nextH = jump.HasValue ? false : state.Half;
        SeedInstruction(machine, memory, nextK, nextH);
        machine.SetDff("gate_trap", LogicLevel.Zero);
        if (name != "*74") machine.SetDff("gate_halted", LogicLevel.Zero);
        _handled.Add($"{name}@K{state.K}->{nextK}");
        return true;
    }

    private static NativeCpuState Snapshot(GateMachine machine, int eff)
    {
        var state = new NativeCpuState
        {
            A = ReadWord(machine, bit => $"arch_a{bit}", 48),
            Y = ReadWord(machine, bit => $"arch_y{bit}", 48),
            R = ReadWord(machine, bit => $"arch_r{bit}", 6),
            C = ReadWord(machine, bit => $"arch_c{bit}", 15),
            ApplyC = machine.GetDff("arch_applyc") == LogicLevel.One,
            K = (int)ReadWord(machine, bit => $"fd_k{bit}", 15),
            Half = machine.GetDff("fd_h") == LogicLevel.One,
        };
        for (int index = 1; index <= 15; index++)
            state.M[index] = ReadWord(machine, bit => $"arch_m{index}b{bit}", 15);
        state.M[14] = (ulong)eff;
        return state;
    }

    private static void CopyBack(GateMachine machine, NativeCpuState state)
    {
        SetWord(machine, bit => $"arch_a{bit}", 48, state.A);
        SetWord(machine, bit => $"arch_y{bit}", 48, state.Y);
        SetWord(machine, bit => $"arch_r{bit}", 6, state.R);
        SetWord(machine, bit => $"arch_c{bit}", 15, state.C);
        machine.SetDff("arch_applyc",
            state.ApplyC ? LogicLevel.One : LogicLevel.Zero);
        for (int index = 1; index <= 15; index++)
            SetWord(machine, bit => $"arch_m{index}b{bit}", 15, state.M[index]);
    }

    private static void SeedInstruction(GateMachine machine,
        GateSoftwareMemory memory, int k, bool half)
    {
        ulong word = memory.Memory.Read((uint)(k & 0x7FFF));
        ulong halfWord = half ? word & 0xFFFFFFUL : (word >> 24) & 0xFFFFFFUL;
        for (int bit = 0; bit < 15; bit++)
            machine.SetDff($"fd_k{bit}",
                ((k >> bit) & 1) == 1 ? LogicLevel.One : LogicLevel.Zero);
        machine.SetDff("fd_h", half ? LogicLevel.One : LogicLevel.Zero);
        for (int bit = 0; bit < 24; bit++)
        {
            LogicLevel level = ((halfWord >> bit) & 1) == 1
                ? LogicLevel.One : LogicLevel.Zero;
            machine.SetDff($"fd_w{bit}", level);
            machine.SetDff($"hw{bit}", level);
        }
        int opcode = ((halfWord >> 19) & 1) == 0
            ? (int)((halfWord >> 12) & 0x3F)
            : 64 + (int)((((halfWord >> 12) & 0xF8) >> 3) & 0xF);
        for (int bit = 0; bit < 7; bit++)
            machine.SetDff($"fd_op{bit}", ((opcode >> bit) & 1) == 1
                ? LogicLevel.One : LogicLevel.Zero);
    }

    private static void SetWord(GateMachine machine, Func<int, string> name,
        int width, ulong value)
    {
        for (int bit = 0; bit < width; bit++)
            machine.SetDff(name(bit), ((value >> bit) & 1) == 1
                ? LogicLevel.One : LogicLevel.Zero);
    }

    private static ulong ReadWord(GateMachine machine, Func<int, string> name,
        int width)
    {
        ulong value = 0;
        for (int bit = 0; bit < width; bit++)
            if (machine.GetDff(name(bit)) == LogicLevel.One) value |= 1UL << bit;
        return value;
    }
}
