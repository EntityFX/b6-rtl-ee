using System.Security.Cryptography;

namespace EntityFX.Besm6.GateSim;

/// <summary>Flat levelized evaluator for the zero-delay NAND graph.</summary>
public sealed class GateEvaluator
{
    private readonly GateNetlist _netlist;
    private readonly byte[] _state;

    public GateNetlist Netlist => _netlist;
    public long Evaluations { get; private set; }

    public GateEvaluator(GateNetlist netlist)
    {
        _netlist = netlist ?? throw new ArgumentNullException(nameof(netlist));
        _state = new byte[netlist.WireCount];
        Array.Fill(_state, (byte)LogicLevel.X);
        foreach (PortRecord port in netlist.Constants)
            _state[port.Wire] = (byte)(port.Kind == GateFormat.KindZero
                ? LogicLevel.Zero : LogicLevel.One);
    }

    public void SetInput(uint wire, LogicLevel level)
    {
        if (wire >= _netlist.WireCount) throw new ArgumentOutOfRangeException(nameof(wire));
        _state[wire] = (byte)level;
    }

    public void SetInput(string qualifiedName, LogicLevel level)
    {
        PortRecord port = _netlist.Inputs.FirstOrDefault(
            item => item.QualifiedName == qualifiedName)
            ?? throw new KeyNotFoundException($"Unknown input: {qualifiedName}");
        SetInput(port.Wire, level);
    }

    public LogicLevel ReadWire(uint wire)
    {
        if (wire >= _netlist.WireCount) throw new ArgumentOutOfRangeException(nameof(wire));
        return (LogicLevel)_state[wire];
    }

    public LogicLevel ReadOutput(PortRecord port)
    {
        if (!port.IsOutput) throw new ArgumentException("Port is not an output", nameof(port));
        return ReadWire(port.Wire);
    }

    /// <summary>Evaluate every NAND once in exporter order (a and b precede y).</summary>
    public void Evaluate()
    {
        uint[] a = _netlist.A;
        uint[] b = _netlist.B;
        uint[] y = _netlist.Y;
        byte[] state = _state;
        for (uint index = 0; index < y.Length; index++)
        {
            var left = (LogicLevel)state[a[index]];
            var right = (LogicLevel)state[b[index]];
            state[y[index]] = (byte)GateFormat.Nand(left, right);
        }
        Evaluations++;
    }

    /// <summary>
    /// Deterministic cross-language vector hash. The Python self-check applies
    /// level = (input_index + vector_index) % 2 in binary port order.
    /// </summary>
    public string SelfTestHash(int vectors = 4)
    {
        if (vectors < 1) throw new ArgumentOutOfRangeException(nameof(vectors));
        PortRecord[] inputs = _netlist.Inputs.ToArray();
        PortRecord[] outputs = _netlist.Outputs.ToArray();
        var bytes = new List<byte>(vectors * outputs.Length);
        for (int vector = 0; vector < vectors; vector++)
        {
            for (int index = 0; index < inputs.Length; index++)
                SetInput(inputs[index].Wire,
                    (LogicLevel)((index + vector) % 2));
            Evaluate();
            foreach (PortRecord output in outputs)
                bytes.Add(_state[output.Wire]);
        }
        return Convert.ToHexString(SHA256.HashData(bytes.ToArray())).ToLowerInvariant();
    }
}
