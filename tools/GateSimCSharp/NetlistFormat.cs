using System.Buffers.Binary;

namespace EntityFX.Besm6.GateSim;

/// <summary>Four-state value used by the explicit NAND evaluator.</summary>
public enum LogicLevel : byte
{
    Zero = 0,
    One = 1,
    X = 2,
    Z = 3,
}

public static class GateFormat
{
    public const string Magic = "BESMGATE";
    public const uint Version = 1;
    public const int HeaderSize = 44;
    public const int GateSize = 28;
    public const int PortSize = 24;

    public const uint KindInput = 0;
    public const uint KindOutput = 1;
    public const uint KindZero = 2;
    public const uint KindOne = 3;

    public static LogicLevel Nand(LogicLevel a, LogicLevel b)
    {
        if (a == LogicLevel.Zero || b == LogicLevel.Zero) return LogicLevel.One;
        if (a == LogicLevel.One && b == LogicLevel.One) return LogicLevel.Zero;
        return LogicLevel.X;
    }

    public static uint ReadUInt32(ReadOnlySpan<byte> bytes, int offset) =>
        BinaryPrimitives.ReadUInt32LittleEndian(bytes.Slice(offset, 4));
}

public sealed record PortRecord(
    uint Kind, uint Wire, uint BlockId, uint CircuitId, string Name)
{
    public bool IsInput => Kind == GateFormat.KindInput;
    public bool IsOutput => Kind == GateFormat.KindOutput;
    public bool IsConstant => Kind is GateFormat.KindZero or GateFormat.KindOne;
    public string QualifiedName => $"{BlockId}:{CircuitId}:{Name}";
}

/// <summary>Flat, validated gate graph loaded from the Python exporter.</summary>
public sealed class GateNetlist
{
    public required uint WireCount { get; init; }
    public required uint GateCount { get; init; }
    public required uint BlockCount { get; init; }
    public required uint CircuitCount { get; init; }
    public required uint InputCount { get; init; }
    public required uint OutputCount { get; init; }
    public required uint ConstantCount { get; init; }
    public required uint PackageCount { get; init; }

    public required uint[] A { get; init; }
    public required uint[] B { get; init; }
    public required uint[] Y { get; init; }
    public required uint[] GateBlock { get; init; }
    public required uint[] GateCircuit { get; init; }
    public required uint[] GatePackage { get; init; }
    public required byte[] GateSection { get; init; }
    public required PortRecord[] Ports { get; init; }
    public required string[] WireLabels { get; init; }
    public required string BinarySha256 { get; init; }
    public required string Schema { get; init; }

    public IEnumerable<PortRecord> Inputs => Ports.Where(port => port.IsInput);
    public IEnumerable<PortRecord> Outputs => Ports.Where(port => port.IsOutput);
    public IEnumerable<PortRecord> Constants => Ports.Where(port => port.IsConstant);
}
