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
    private readonly (uint Source, uint Target)[] _preLinks;
    private readonly (uint Source, uint Target)[] _midLinks;
    private readonly (uint Source, uint Target)[] _postLinks;
    private readonly uint _firstBlock;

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
        _midLinks = netlist.Links.Where(link => link.Kind == LinkKind.Mid)
            .Select(link => (link.Source, link.Target)).ToArray();
        _postLinks = netlist.Links.Where(link => link.Kind == LinkKind.Post)
            .Select(link => (link.Source, link.Target)).ToArray();
        _firstBlock = netlist.GateBlock.Length == 0 ? 0 : netlist.GateBlock[0];
        foreach (MachineDffRecord dff in netlist.Dffs)
            _state[dff.Q] = (byte)dff.Initial;
    }

    public long Steps { get; private set; }
    public MachineNetlist Netlist => _netlist;

    public void SetInput(string name, LogicLevel level)
    {
        if (!_inputWires.TryGetValue(name, out uint wire))
            throw new ArgumentException($"Unknown input port: {name}", nameof(name));
        _state[wire] = (byte)level;
    }

    public void Evaluate()
    {
        foreach ((uint source, uint target) in _preLinks)
            _state[target] = _state[source];
        EvaluateGates(block: _firstBlock);
        foreach ((uint source, uint target) in _midLinks)
            _state[target] = _state[source];
        for (uint block = _firstBlock + 1; block <= _netlist.BlockCount; block++)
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
