namespace EntityFX.Besm6.GateSim;

/// <summary>Direction of an explicit inter-block link in the v2 netlist.</summary>
public enum LinkKind : uint
{
    Pre = 0,   // applied before any gate evaluation (captured state -> block 0)
    Mid = 1,   // applied after block 0 gates, before block 1 gates
    Post = 2,  // applied after all gate evaluation (result -> DFF inputs)
    Early = 3, // applied after the leading early_blocks front circuits
}

public sealed record MachinePortRecord(
    uint Kind, uint Wire, uint BlockId, uint CircuitId, string Name);

public sealed record MachineLinkRecord(
    LinkKind Kind, uint Source, uint Target, uint BlockId, uint CircuitId, string Name);

public sealed record MachineDffRecord(
    uint D, uint Q, uint Load, uint Hold, uint Clear,
    string Name, uint BlockId, uint CircuitId, uint Initial);

/// <summary>Validated v2 machine netlist: NAND graph plus links and DFFs.</summary>
public sealed class MachineNetlist
{
    public required string Schema { get; init; }
    public required string Kind { get; init; }
    public required string BinarySha256 { get; init; }
    public required uint Version { get; init; }
    public required uint WireCount { get; init; }
    public required uint GateCount { get; init; }
    public required uint BlockCount { get; init; }
    public required uint CircuitCount { get; init; }
    public required uint PackageCount { get; init; }
    public required uint[] A { get; init; }
    public required uint[] B { get; init; }
    public required uint[] Y { get; init; }
    public required uint[] GateBlock { get; init; }
    public required uint[] GatePackage { get; init; }
    public required byte[] GateSection { get; init; }
    public required MachinePortRecord[] Ports { get; init; }
    public required MachineLinkRecord[] Links { get; init; }
    public required MachineDffRecord[] Dffs { get; init; }
    public required string[] WireLabels { get; init; }
    public required string[] ExternalInputs { get; init; }
    public required int Width { get; init; }

    /// <summary>Number of leading circuits evaluated before the mid link phase.</summary>
    public int FrontBlocks { get; init; } = 1;

    /// <summary>Number of front circuits evaluated before the early link phase.</summary>
    public int EarlyBlocks { get; init; } = 0;
}
