using System.Security.Cryptography;
using System.Text;

namespace EntityFX.Besm6.GateSim;

/// <summary>
/// Gate-level sequential runner for the v2 CPU-internal slice.
///
/// One StepHalf() is: apply pre links, evaluate the NAND graph in topological
/// order, apply post links, then capture DFF Q from the resolved next-state
/// function.  This is deliberately separate from Host.NativeMachine/NativeIsa:
/// no ISA is interpreted here and no guest or host I/O is available.
/// </summary>
public sealed class GateMachine
{
    private readonly MachineNetlist _netlist;
    private readonly byte[] _state;
    private readonly Dictionary<string, uint> _inputWires = new(StringComparer.Ordinal);
    private readonly Dictionary<string, uint> _dffWires = new(StringComparer.Ordinal);
    private readonly Dictionary<string, uint> _dffInputs = new(StringComparer.Ordinal);
    private readonly Dictionary<string, LogicLevel> _dffInitial = new(StringComparer.Ordinal);
    private readonly (uint Source, uint Target)[] _preLinks;
    private readonly (uint Source, uint Target)[] _earlyLinks;
    private readonly (uint Source, uint Target)[] _midLinks;
    private readonly (uint Source, uint Target)[] _postLinks;
    private readonly uint _firstBlock;
    private readonly uint _frontBlocks;
    private readonly uint _earlyBlocks;

    private const ulong Mask48 = (1UL << 48) - 1;
    private const ulong Mask52 = (1UL << 52) - 1;
    private const ulong AluMix = 0x2545F4914F6CDD1DUL;
    private const ulong AluHash = 0x9E3779B97F4A7C15UL;
    private const ulong AluSecond = 0x5851F42D4C957F2DUL;
    private const ulong ArchMix = 0x2545F4914F6CDD1DUL;
    private const ulong ArchHash = 0x9E3779B97F4A7C15UL;
    private static readonly (ulong A, ulong B)[] AluEdgeOperands =
    [
        (0, 0),
        (Mask52, 0),
        (0, Mask52),
        (Mask52, Mask52),
        (1UL << 51, 0),
        (0, 1UL << 51),
        (1, 0),
        (0, 1),
        (1UL << 51, 1),
        ((1UL << 51) - 1, 1),
        (Mask52, 1),
        (1, Mask52),
    ];
    private static readonly ulong[] GuestVectors = [0x140, 0x141, 0x170, 0x171];
    // Python literals are octal: 0o51..0o54 = 41..44, 0o64/0o50 = 52/40.
    private static readonly ulong[] GuestExtracodes = [41, 42, 43, 44];
    private static readonly ulong[] UnsupportedExtracodes = [52, 40];
    private static readonly ulong[] GuestWords =
    [
        0x140000000001UL, 0x141000000002UL,
        0x170000000003UL, 0x171000000004UL,
    ];

    public GateMachine(MachineNetlist netlist)
    {
        _netlist = netlist;
        _state = new byte[netlist.WireCount];
        Array.Fill(_state, (byte)LogicLevel.X);
        foreach (MachinePortRecord port in netlist.Ports)
        {
            if (port.Kind == 2) _state[port.Wire] = (byte)LogicLevel.Zero;
            else if (port.Kind == 3) _state[port.Wire] = (byte)LogicLevel.One;
            else if (port.Kind == 0) _inputWires[port.Name] = port.Wire;
        }
        _preLinks = netlist.Links.Where(link => link.Kind == LinkKind.Pre)
            .Select(link => (link.Source, link.Target)).ToArray();
        _earlyLinks = netlist.Links.Where(link => link.Kind == LinkKind.Early)
            .Select(link => (link.Source, link.Target)).ToArray();
        _midLinks = netlist.Links.Where(link => link.Kind == LinkKind.Mid)
            .Select(link => (link.Source, link.Target)).ToArray();
        _postLinks = netlist.Links.Where(link => link.Kind == LinkKind.Post)
            .Select(link => (link.Source, link.Target)).ToArray();
        _firstBlock = netlist.GateBlock.Length == 0 ? 0 : netlist.GateBlock[0];
        _frontBlocks = (uint)Math.Clamp(netlist.FrontBlocks, 1,
            Math.Max(1, (int)netlist.BlockCount));
        _earlyBlocks = (uint)Math.Clamp(netlist.EarlyBlocks, 0, (int)_frontBlocks);
        foreach (MachineDffRecord dff in netlist.Dffs)
        {
            if (!_dffWires.TryAdd(dff.Name, dff.Q))
                throw new InvalidDataException($"Duplicate DFF name: {dff.Name}");
            if (!_dffInputs.TryAdd(dff.Name, dff.D))
                throw new InvalidDataException($"Duplicate DFF input: {dff.Name}");
            if (!_dffInitial.TryAdd(dff.Name, (LogicLevel)dff.Initial))
                throw new InvalidDataException($"Duplicate DFF initial level: {dff.Name}");
            _state[dff.Q] = (byte)dff.Initial;
        }
    }

    public long Steps { get; private set; }
    public MachineNetlist Netlist => _netlist;

    public void SetInput(string name, LogicLevel level)
    {
        if (!_inputWires.TryGetValue(name, out uint wire))
            throw new ArgumentException($"Unknown input port: {name}", nameof(name));
        _state[wire] = (byte)level;
    }

    /// <summary>Seed a DFF Q wire for an explicit diagnostic testbench.</summary>
    public void SetDff(string name, LogicLevel level)
    {
        if (!_dffWires.TryGetValue(name, out uint wire))
            throw new ArgumentException($"Unknown DFF: {name}", nameof(name));
        _state[wire] = (byte)level;
    }

    /// <summary>Read a resolved input-port wire after Evaluate.</summary>
    public bool HasInput(string name) => _inputWires.ContainsKey(name);

    public LogicLevel GetInput(string name)
    {
        if (!_inputWires.TryGetValue(name, out uint wire))
            throw new ArgumentException($"Unknown input port: {name}", nameof(name));
        return (LogicLevel)_state[wire];
    }

    /// <summary>Read a DFF Q wire for an explicit diagnostic testbench.</summary>
    public LogicLevel GetDff(string name)
    {
        if (!_dffWires.TryGetValue(name, out uint wire))
            throw new ArgumentException($"Unknown DFF: {name}", nameof(name));
        return (LogicLevel)_state[wire];
    }

    /// <summary>Drive a DFF D wire for an explicit software-fetch testbench.</summary>
    public void SetDffInput(string name, LogicLevel level)
    {
        if (!_dffInputs.TryGetValue(name, out uint wire))
            throw new ArgumentException($"Unknown DFF input: {name}", nameof(name));
        _state[wire] = (byte)level;
    }

    /// <summary>
    /// Read the resolved D input of a DFF after Evaluate().  This is the
    /// boundary at which a gate-owned readout becomes visible without
    /// clocking unrelated state; it is not an ISA read.
    /// </summary>
    public LogicLevel GetDffInput(string name)
    {
        if (!_dffInputs.TryGetValue(name, out uint wire))
            throw new ArgumentException($"Unknown DFF: {name}", nameof(name));
        return (LogicLevel)_state[wire];
    }

    /// <summary>Exported initial level of a DFF, used to recover wired page maps.</summary>
    public LogicLevel GetDffInitial(string name)
    {
        if (!_dffInitial.TryGetValue(name, out LogicLevel level))
            throw new ArgumentException($"Unknown DFF: {name}", nameof(name));
        return level;
    }

    /// <summary>True when the exported netlist owns a named DFF.</summary>
    public bool HasDff(string name) => _dffWires.ContainsKey(name);

    public void Evaluate()
    {
        foreach ((uint source, uint target) in _preLinks)
            _state[target] = _state[source];
        for (uint block = _firstBlock; block < _firstBlock + _earlyBlocks; block++)
            EvaluateGates(block);
        foreach ((uint source, uint target) in _earlyLinks)
            _state[target] = _state[source];
        for (uint block = _firstBlock + _earlyBlocks;
             block < _firstBlock + _frontBlocks; block++)
            EvaluateGates(block);
        foreach ((uint source, uint target) in _midLinks)
            _state[target] = _state[source];
        for (uint block = _firstBlock + _frontBlocks; block <= _netlist.BlockCount; block++)
            EvaluateGates(block);
        foreach ((uint source, uint target) in _postLinks)
            _state[target] = _state[source];
    }

    public void Capture()
    {
        var next = new byte[_netlist.Dffs.Length];
        for (int index = 0; index < _netlist.Dffs.Length; index++)
        {
            MachineDffRecord dff = _netlist.Dffs[index];
            next[index] = ResolveNext(
                (LogicLevel)_state[dff.D],
                (LogicLevel)_state[dff.Load],
                (LogicLevel)_state[dff.Hold],
                (LogicLevel)_state[dff.Clear],
                (LogicLevel)_state[dff.Q]);
        }
        for (int index = 0; index < _netlist.Dffs.Length; index++)
            _state[_netlist.Dffs[index].Q] = next[index];
        Steps++;
    }

    public void StepHalf()
    {
        Evaluate();
        Capture();
    }

    public IReadOnlyList<LogicLevel> StateLevels() =>
        _netlist.Dffs.Select(dff => (LogicLevel)_state[dff.Q]).ToArray();

    public string StateHash()
    {
        var text = new StringBuilder();
        foreach (LogicLevel level in StateLevels())
            text.Append(LevelChar(level));
        return Convert.ToHexString(SHA256.HashData(Encoding.ASCII.GetBytes(text.ToString())))
            .ToLowerInvariant();
    }

    public static Dictionary<string, LogicLevel> StepInputs(int step, MachineNetlist netlist)
    {
        if (step < 0) throw new ArgumentOutOfRangeException(nameof(step));
        ArgumentNullException.ThrowIfNull(netlist);
        var inputs = new Dictionary<string, LogicLevel>(StringComparer.Ordinal);
        switch (netlist.Kind)
        {
            case "adder":
                for (int index = 0; index < netlist.Width; index++)
                    inputs[$"adder.b{index}"] = ((step + index) & 1) == 0
                        ? LogicLevel.Zero : LogicLevel.One;
                inputs["adder.cin"] = (step & 1) == 0 ? LogicLevel.Zero : LogicLevel.One;
                break;
            case "kh":
            case "fetch_decode":
                if (netlist.Kind == "kh" && netlist.Width != 16)
                    throw new InvalidDataException($"KH slices must be 16 bits wide, got {netlist.Width}.");
                if (netlist.Kind == "fetch_decode" && netlist.Width != 67)
                    throw new InvalidDataException(
                        $"fetch_decode slices must expose 67 state bits, got {netlist.Width}.");
                inputs["kh.branch"] = step % 5 == 3 ? LogicLevel.One : LogicLevel.Zero;
                for (int index = 0; index < 15; index++)
                {
                    bool bit = step % 13 == 0 || ((step + 3 * index) & 1) == 1;
                    inputs[$"kh.branch_addr{index}"] = bit ? LogicLevel.One : LogicLevel.Zero;
                }
                if (netlist.Kind == "fetch_decode")
                {
                    for (int index = 0; index < 24; index++)
                    {
                        bool bit = ((step * 3 + index * 5) & 3) != 0;
                        inputs[$"fetch_input.w{index}"] = bit ? LogicLevel.One : LogicLevel.Zero;
                    }
                }
                break;
            case "memory":
                if (netlist.Width != 673)
                    throw new InvalidDataException(
                        $"memory slices must expose 673 state bits, got {netlist.Width}.");
                int memoryAddress = ((step / 8) % 32) * 1024 + ((step * 37) & 0x3FF);
                ulong memoryData = (unchecked((ulong)(long)step) * 0x2545F4914F6CDD1DUL)
                    & ((1UL << 50) - 1);
                for (int bit = 0; bit < 15; bit++)
                    inputs[$"io.a{bit}"] = ((memoryAddress >> bit) & 1) == 1
                        ? LogicLevel.One : LogicLevel.Zero;
                for (int bit = 0; bit < 50; bit++)
                    inputs[$"io.d{bit}"] = ((memoryData >> bit) & 1) == 1
                        ? LogicLevel.One : LogicLevel.Zero;
                for (int page = 0; page < 32; page++)
                    inputs[$"io.rz{page}"] = (step / 4 + page) % 7 == 0
                        ? LogicLevel.One : LogicLevel.Zero;
                inputs["io.write"] = step % 3 == 0 ? LogicLevel.Zero : LogicLevel.One;
                inputs["io.load_addr"] = LogicLevel.One;
                inputs["io.load_rz"] = LogicLevel.One;
                inputs["io.clear"] = LogicLevel.Zero;
                return inputs;
            case "address_bridge":
                if (netlist.Width != 223)
                    throw new InvalidDataException(
                        $"address_bridge slices must expose 223 state bits, got {netlist.Width}.");
                int bridgeAddress = (step * 37) & 0x7FFF;
                for (int bit = 0; bit < 15; bit++)
                    inputs[$"io.ea{bit}"] = ((bridgeAddress >> bit) & 1) == 1
                        ? LogicLevel.One : LogicLevel.Zero;
                for (int page = 0; page < 32; page++)
                    inputs[$"io.rz{page}"] = (step / 3 + page) % 5 == 0
                        ? LogicLevel.One : LogicLevel.Zero;
                inputs["io.clear"] = LogicLevel.Zero;
                inputs["io.load_ea"] = LogicLevel.One;
                inputs["io.load_rz"] = LogicLevel.One;
                return inputs;
            case "register_file":
                if (netlist.Width != 450)
                    throw new InvalidDataException(
                        $"register_file slices must expose 450 state bits, got {netlist.Width}.");
                int fileAddress = step & 7;
                ulong fileData = (unchecked((ulong)(long)step) * 0x9E3779B97F4A7C15UL)
                    & ((1UL << 50) - 1);
                for (int bit = 0; bit < 3; bit++)
                {
                    LogicLevel addressBit = ((fileAddress >> bit) & 1) == 1
                        ? LogicLevel.One : LogicLevel.Zero;
                    inputs[$"io.addr{bit}"] = addressBit;
                    // Block 0 is evaluated before mid links, so the decoder
                    // port carries the same address as io.addr.
                    inputs[$"write_decode.a{bit}"] = addressBit;
                }
                for (int bit = 0; bit < 50; bit++)
                    inputs[$"io.data{bit}"] = ((fileData >> bit) & 1) == 1
                        ? LogicLevel.One : LogicLevel.Zero;
                inputs["io.write"] = step % 4 == 0 ? LogicLevel.Zero : LogicLevel.One;
                inputs["io.clear"] = LogicLevel.Zero;
                return inputs;
            case "microsequence":
                if (netlist.Width != 71)
                    throw new InvalidDataException(
                        $"microsequence slices must expose 71 state bits, got {netlist.Width}.");
                int opcode = step & 0x7F;
                for (int index = 0; index < 7; index++)
                    inputs[$"io.opcode{index}"] = BitLevel((ulong)opcode, index);
                inputs["io.valid"] = LogicLevel.One;
                inputs["io.operand_ready"] = Level(step % 3 != 0);
                inputs["io.fault"] = Level(step % 17 == 0);
                inputs["io.completion_held"] = Level(step % 11 == 0);
                inputs["io.general_clear"] = Level(step % 19 == 0);
                inputs["io.clear"] = LogicLevel.Zero;
                return inputs;
            case "alu52":
                if (netlist.Width != 165)
                    throw new InvalidDataException(
                        $"alu52 slices must expose 165 state bits, got {netlist.Width}.");
                ulong a, b;
                if (step < AluEdgeOperands.Length)
                {
                    a = AluEdgeOperands[step].A;
                    b = AluEdgeOperands[step].B;
                }
                else
                {
                    ulong s = (ulong)step;
                    a = unchecked((s * AluMix) ^ ((s >> 3) * AluHash)) & Mask52;
                    b = unchecked(((s + 1) * AluSecond) ^ (s << 17)) & Mask52;
                }
                for (int bit = 0; bit < 52; bit++)
                {
                    inputs[$"io.a{bit}"] = BitLevel(a, bit);
                    inputs[$"io.b{bit}"] = BitLevel(b, bit);
                }
                int aluOp = step % 8;
                for (int bit = 0; bit < 3; bit++)
                    inputs[$"io.op{bit}"] = BitLevel((ulong)aluOp, bit);
                inputs["io.carry_in"] = Level(((step / 8) & 1) == 1);
                inputs["io.load"] = LogicLevel.One;
                inputs["io.clear"] = LogicLevel.Zero;
                inputs["io.start"] = Level(step % 3 != 0);
                return inputs;
            case "dram_control":
                if (netlist.Width != 148)
                    throw new InvalidDataException(
                        $"dram_control slices must expose 148 state bits, got {netlist.Width}.");
                int dramPage = (step / 8) % 32;
                int dramPhase = step % 8;
                int offset = dramPhase switch
                {
                    0 => 0,
                    7 => 1023,
                    _ => unchecked(step * 137 + 3) & 1023,
                };
                int dramAddress = dramPage * 1024 + offset;
                ulong dramData = unchecked(((ulong)step * AluMix) + 0x123456789ABCUL)
                    & ((1UL << 50) - 1);
                for (int bit = 0; bit < 15; bit++)
                    inputs[$"io.addr{bit}"] = BitLevel((ulong)dramAddress, bit);
                for (int bit = 0; bit < 50; bit++)
                    inputs[$"io.data{bit}"] = BitLevel(dramData, bit);
                int cycle = step % 32;
                int cpu, dma, refresh, we, load, clear;
                switch (cycle)
                {
                    case 0: cpu = dma = refresh = we = 0; load = 0; clear = 1; break;
                    case 1: cpu = dma = refresh = we = 1; load = 1; clear = 0; break;
                    case 2: cpu = 0; dma = 1; refresh = 0; we = 1; load = 1; clear = 0; break;
                    case 3: cpu = 0; dma = 0; refresh = 1; we = 0; load = 1; clear = 0; break;
                    case 4: cpu = 1; dma = 0; refresh = 0; we = 1; load = 1; clear = 0; break;
                    case 5: cpu = 1; dma = 1; refresh = 0; we = 0; load = 1; clear = 0; break;
                    case 6: cpu = 0; dma = 1; refresh = 0; we = 0; load = 1; clear = 0; break;
                    case 7: cpu = 1; dma = 0; refresh = 1; we = 0; load = 1; clear = 0; break;
                    default:
                        cpu = cycle % 2 == 1 ? 1 : 0;
                        dma = cycle % 3 == 0 ? 1 : 0;
                        refresh = cycle % 5 == 0 ? 1 : 0;
                        we = cycle % 4 is 1 or 2 ? 1 : 0;
                        load = 1; clear = 0; break;
                }
                inputs["io.we"] = Level(we == 1);
                inputs["io.cpu_req"] = Level(cpu == 1);
                inputs["io.dma_req"] = Level(dma == 1);
                inputs["io.refresh_req"] = Level(refresh == 1);
                inputs["io.load"] = Level(load == 1);
                inputs["io.clear"] = Level(clear == 1);
                return inputs;
            case "guest_io":
                if (netlist.Width != 165)
                    throw new InvalidDataException(
                        $"guest_io slices must expose 165 state bits, got {netlist.Width}.");
                int guestPhase = step % 6;
                int guestClass = guestPhase % GuestVectors.Length;
                ulong vector = GuestVectors[guestClass];
                ulong extracode = guestPhase < GuestVectors.Length
                    ? GuestExtracodes[guestPhase]
                    : UnsupportedExtracodes[guestPhase - GuestVectors.Length];
                ulong guestWord = GuestWords[guestClass];
                for (int bit = 0; bit < 48; bit++)
                {
                    inputs[$"io.vector{bit}"] = BitLevel(vector, bit);
                    inputs[$"io.command{bit}"] = BitLevel(guestWord, bit);
                    inputs[$"io.guest_word{bit}"] = BitLevel(guestWord, bit);
                }
                for (int bit = 0; bit < 7; bit++)
                    inputs[$"io.extracode{bit}"] = BitLevel(extracode, bit);
                inputs["io.valid"] = LogicLevel.One;
                inputs["io.ready"] = Level(step % 4 != 0);
                inputs["io.install"] = Level(step % 8 == 0);
                inputs["io.clear"] = LogicLevel.Zero;
                return inputs;
            case "arch_address":
                if (netlist.Width != 358)
                    throw new InvalidDataException(
                        $"arch_address slices must expose 358 state bits, got {netlist.Width}.");
                ulong archStep = (ulong)step;
                int archAddress = (int)((archStep * 37) & 0x7FFFUL);
                int archIndex = step % 16;
                int archR = (int)((archStep * 11) & 0x3FUL);
                ulong archC = unchecked((archStep * ArchMix)
                    ^ ((archStep >> 2) * ArchHash)) & 0x7FFFUL;
                bool archApply = (step / 3 & 1) == 1;
                ulong archA = unchecked((archStep + 1) * ArchHash) & Mask48;
                ulong archY = unchecked((archStep + 3) * ArchMix) & Mask48;
                for (int bit = 0; bit < 15; bit++)
                    inputs[$"io.addr{bit}"] = BitLevel((ulong)archAddress, bit);
                for (int bit = 0; bit < 4; bit++)
                    inputs[$"io.reg{bit}"] = BitLevel((ulong)archIndex, bit);
                for (int bit = 0; bit < 48; bit++)
                {
                    inputs[$"io.w_a{bit}"] = BitLevel(archA, bit);
                    inputs[$"io.w_y{bit}"] = BitLevel(archY, bit);
                }
                for (int bit = 0; bit < 6; bit++)
                    inputs[$"io.w_r{bit}"] = BitLevel((ulong)archR, bit);
                for (int bit = 0; bit < 15; bit++)
                    inputs[$"io.w_c{bit}"] = BitLevel(archC, bit);
                inputs["io.w_applyc"] = Level(archApply);
                for (int mIndex = 1; mIndex <= 15; mIndex++)
                {
                    ulong mValue = unchecked((archStep * (ulong)(mIndex + 3) * ArchHash)
                        ^ ((ulong)mIndex * ArchMix)) & 0x7FFFUL;
                    for (int bit = 0; bit < 15; bit++)
                        inputs[$"io.w_m{mIndex}b{bit}"] = BitLevel(mValue, bit);
                }
                foreach (string archLoad in new[]
                {
                    "load_a", "load_y", "load_r", "load_c", "load_applyc",
                    "load_m", "load_ea",
                })
                    inputs[$"io.{archLoad}"] = LogicLevel.One;
                inputs["io.clear"] = LogicLevel.Zero;
                return inputs;
            case "composite":
                // A composite owns many prefixed children.  Every child port is
                // driven here first; explicit inter-block links then override
                // the ports that have a real source.  The name-based driver is
                // mirrored byte for byte in chips/gate_composite.py.
                foreach (string name in netlist.ExternalInputs)
                    inputs[name] = CompositeInput(name, step);
                return inputs;
            default:
                throw new InvalidDataException($"Unsupported machine slice kind: {netlist.Kind}");
        }
        bool fetchDecode = netlist.Kind == "fetch_decode";
        string loadName = fetchDecode ? "control.load" : "reg.load";
        string clearName = fetchDecode ? "control.clear" : "reg.clear";
        inputs[loadName] = step % 7 == 0 ? LogicLevel.Zero : LogicLevel.One;
        inputs[clearName] = step % 11 == 0 ? LogicLevel.One : LogicLevel.Zero;
        return inputs;
    }

    private static LogicLevel CompositeInput(string name, int step)
    {
        if (name.EndsWith(".clear", StringComparison.Ordinal)) return LogicLevel.Zero;
        if (name.EndsWith(".privileged", StringComparison.Ordinal)) return LogicLevel.Zero;
        if (name == "root.phase_fetch") return LogicLevel.Zero;
        if (name.Contains(".load", StringComparison.Ordinal)
            || name.EndsWith(".valid", StringComparison.Ordinal)
            || name.EndsWith(".install", StringComparison.Ordinal)
            || name.EndsWith(".start", StringComparison.Ordinal))
            return LogicLevel.One;
        if (name.EndsWith(".ready", StringComparison.Ordinal))
            return step % 4 == 0 ? LogicLevel.Zero : LogicLevel.One;
        if (name.EndsWith(".write", StringComparison.Ordinal))
            return step % 3 == 0 ? LogicLevel.Zero : LogicLevel.One;
        if (name.Contains(".rz", StringComparison.Ordinal))
        {
            int tail = name.Length - 1;
            while (tail >= 0 && char.IsDigit(name[tail])) tail--;
            int index = tail + 1 < name.Length && int.TryParse(name.AsSpan(tail + 1), out int parsed)
                ? parsed : 0;
            return (step / 4 + index) % 7 == 0 ? LogicLevel.One : LogicLevel.Zero;
        }
        if (name.EndsWith(".branch", StringComparison.Ordinal))
            return step % 5 == 3 ? LogicLevel.One : LogicLevel.Zero;
        byte digest = SHA256.HashData(Encoding.UTF8.GetBytes($"{step}:{name}"))[0];
        return (digest & 1) == 1 ? LogicLevel.One : LogicLevel.Zero;
    }

    private static LogicLevel Level(bool one) =>
        one ? LogicLevel.One : LogicLevel.Zero;

    private static LogicLevel BitLevel(ulong value, int index) =>
        ((value >> index) & 1) == 1 ? LogicLevel.One : LogicLevel.Zero;

    public static char LevelChar(LogicLevel level) => level switch
    {
        LogicLevel.Zero => '0',
        LogicLevel.One => '1',
        LogicLevel.X => 'X',
        LogicLevel.Z => 'Z',
        _ => '?',
    };

    private void EvaluateGates(uint block)
    {
        for (int index = 0; index < _netlist.GateCount; index++)
        {
            if (_netlist.GateBlock[index] != block) continue;
            _state[_netlist.Y[index]] = Nand(_state[_netlist.A[index]], _state[_netlist.B[index]]);
        }
    }

    private static byte Nand(byte a, byte b)
    {
        if (a == (byte)LogicLevel.Zero || b == (byte)LogicLevel.Zero)
            return (byte)LogicLevel.One;
        if (a == (byte)LogicLevel.One && b == (byte)LogicLevel.One)
            return (byte)LogicLevel.Zero;
        return (byte)LogicLevel.X;
    }

    private static int[] Options(LogicLevel level) => level is LogicLevel.X or LogicLevel.Z
        ? new[] { 0, 1 }
        : new[] { (int)level };

    private static byte ResolveNext(
        LogicLevel d, LogicLevel load, LogicLevel hold, LogicLevel clear, LogicLevel old)
    {
        var outcomes = new HashSet<int>();
        foreach (int clearBit in Options(clear))
        foreach (int holdBit in Options(hold))
        foreach (int loadBit in Options(load))
        foreach (int dataBit in Options(d))
        foreach (int oldBit in Options(old))
        {
            outcomes.Add(clearBit == 1 ? 0
                : holdBit == 1 ? oldBit
                : loadBit == 1 ? dataBit
                : oldBit);
        }
        if (outcomes.SetEquals(new[] { 0 })) return (byte)LogicLevel.Zero;
        if (outcomes.SetEquals(new[] { 1 })) return (byte)LogicLevel.One;
        return (byte)LogicLevel.X;
    }
}
