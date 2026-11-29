using System.Globalization;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace EntityFX.Besm6.GateSim.RetireDiff;

/// <summary>
/// Independent retire-boundary differential for the gate CPU.
///
/// This class is a library/prototype.  It consumes already captured samples; it
/// never steps the gate machine, never interprets an ISA, never calls a host
/// math/device service and never reads a state hash as evidence.  The C# oracle
/// is an external reference: only fields explicitly present on both sides are
/// compared, and a boundary is "verified" only when every required dimension
/// has evidence on both sides and agrees.
///
/// The file also contains an opt-in JSON CLI (<c>GATE_RETIRE_CLI</c>) used by
/// tools/gate_retire_compare.py.  The normal GateSim build is unaffected.
/// </summary>
public static class GateRetireComparer
{
    public const string TraceSchema = "besm6-retire-trace-v1";
    private const ulong Mask48 = 0xFFFF_FFFF_FFFFUL;
    private const ulong Mask50 = (1UL << 50) - 1;
    private const ulong Mask24 = 0xFF_FFFFUL;

    public static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        PropertyNameCaseInsensitive = true,
        WriteIndented = true,
        DefaultIgnoreCondition = JsonIgnoreCondition.Never,
        Converters = { new JsonStringEnumConverter() },
    };

    public static RetireComparison Compare(RetireTrace gate, RetireTrace oracle,
        RetireOptions? options = null)
    {
        ArgumentNullException.ThrowIfNull(gate);
        ArgumentNullException.ThrowIfNull(oracle);
        options ??= new RetireOptions();

        var notes = new List<string>
        {
            "stateSha256/stateTrace/command-boundary seeds are ignored; no hash-based proof",
            "verdict scope is retire-boundary differential only; not OS boot, not timing closure",
        };
        notes.AddRange(gate.Notes ?? new List<string>());
        notes.AddRange(oracle.Notes ?? new List<string>());

        (List<BoundaryPair> pairs, List<string> gateOnly, List<string> oracleOnly) =
            PairBoundaries(gate.Boundaries, oracle.Boundaries, notes);

        var boundaryResults = new List<BoundaryResult>();
        var allMismatches = new List<RetireMismatch>();
        foreach (BoundaryPair pair in pairs)
        {
            var dimensions = new List<DimensionResult>
            {
                CompareBoundary(pair.Gate, pair.Oracle),
                CompareRegisters(pair.Gate.Registers, pair.Oracle.Registers, pair.Gate.Id),
                CompareWord(pair.Gate.Word, pair.Oracle.Word, pair.Gate.Registers, pair.Oracle.Registers, pair.Gate.Id),
                CompareMemory(pair.Gate.Memory, pair.Oracle.Memory, pair.Gate.Id),
                CompareCarry(pair.Gate.Carry, pair.Oracle.Carry, pair.Gate.Id),
                CompareHazards(pair.Gate.Hazards, pair.Oracle.Hazards, pair.Gate.Id),
                CompareEvents(pair.Gate.Events, pair.Oracle.Events, pair.Gate.Id),
            };

            var mismatches = dimensions.SelectMany(dimension => dimension.Mismatches).ToList();
            allMismatches.AddRange(mismatches);
            bool anyUnknown = dimensions.Any(dimension => dimension.Status == "unknown");
            RetireVerdict verdict = mismatches.Count != 0
                ? RetireVerdict.Mismatch
                : anyUnknown
                    ? RetireVerdict.Unknown
                    : dimensions.Any(dimension => dimension.Status == "compared-equal")
                        ? RetireVerdict.Verified
                        : RetireVerdict.Unknown;

            boundaryResults.Add(new BoundaryResult(
                pair.Gate.Id, pair.Gate.Step, pair.Gate.RetireIndex, verdict,
                dimensions, mismatches));
        }

        var boundaryMismatches = new List<RetireMismatch>();
        foreach (string id in gateOnly)
            boundaryMismatches.Add(new RetireMismatch(id, DimensionKind.Boundary, "gateOnly",
                id, "<absent>", "gate boundary has no paired oracle boundary"));
        foreach (string id in oracleOnly)
            boundaryMismatches.Add(new RetireMismatch(id, DimensionKind.Boundary, "oracleOnly",
                "<absent>", id, "oracle boundary has no paired gate boundary"));
        allMismatches.AddRange(boundaryMismatches);

        int verified = boundaryResults.Count(result => result.Verdict == RetireVerdict.Verified);
        int mismatched = boundaryResults.Count(result => result.Verdict == RetireVerdict.Mismatch);
        int unknown = boundaryResults.Count(result => result.Verdict == RetireVerdict.Unknown);

        RetireVerdict overall;
        if (allMismatches.Count != 0)
            overall = RetireVerdict.Mismatch;
        else if (boundaryResults.Count == 0)
            overall = RetireVerdict.Unknown;
        else if (verified == boundaryResults.Count)
            overall = RetireVerdict.Verified;
        else
            overall = RetireVerdict.Executed;

        return new RetireComparison(
            overall, gate.Boundaries.Count, oracle.Boundaries.Count, boundaryResults.Count,
            verified, mismatched, unknown, gateOnly, oracleOnly, boundaryResults,
            allMismatches, notes);
    }

    public static RetireComparison CompareJson(string gateJson, string oracleJson)
    {
        RetireTrace? gate = JsonSerializer.Deserialize<RetireTrace>(gateJson, JsonOptions);
        RetireTrace? oracle = JsonSerializer.Deserialize<RetireTrace>(oracleJson, JsonOptions);
        if (gate is null || oracle is null)
            throw new InvalidDataException("A retire trace must be a JSON object.");
        return Compare(gate, oracle);
    }

    private static (List<BoundaryPair>, List<string>, List<string>) PairBoundaries(
        IReadOnlyList<RetireBoundary> gate, IReadOnlyList<RetireBoundary> oracle,
        List<string> notes)
    {
        var pairs = new List<BoundaryPair>();
        var gateById = new Dictionary<string, RetireBoundary>(StringComparer.Ordinal);
        var oracleById = new Dictionary<string, RetireBoundary>(StringComparer.Ordinal);
        foreach (RetireBoundary boundary in gate)
        {
            if (string.IsNullOrWhiteSpace(boundary.Id))
            {
                notes.Add("a gate boundary has no id and cannot be paired by id");
                continue;
            }
            if (!gateById.TryAdd(boundary.Id, boundary))
                notes.Add($"duplicate gate boundary id {boundary.Id}; first occurrence used");
        }
        foreach (RetireBoundary boundary in oracle)
        {
            if (string.IsNullOrWhiteSpace(boundary.Id))
            {
                notes.Add("an oracle boundary has no id and cannot be paired by id");
                continue;
            }
            if (!oracleById.TryAdd(boundary.Id, boundary))
                notes.Add($"duplicate oracle boundary id {boundary.Id}; first occurrence used");
        }

        var usedOracle = new HashSet<string>(StringComparer.Ordinal);
        foreach ((string id, RetireBoundary gateBoundary) in gateById)
        {
            if (oracleById.TryGetValue(id, out RetireBoundary? oracleBoundary)
                && usedOracle.Add(id))
                pairs.Add(new BoundaryPair(gateBoundary, oracleBoundary));
        }

        List<RetireBoundary> gateLeft = gateById.Values
            .Where(boundary => !pairs.Any(pair => ReferenceEquals(pair.Gate, boundary))).ToList();
        List<RetireBoundary> oracleLeft = oracleById.Values
            .Where(boundary => !usedOracle.Contains(boundary.Id)).ToList();

        // Only retireIndex is safe as a secondary key: half-step numbers and
        // functional instruction numbers are different clocks.
        var gateByRetire = UniqueByRetire(gateLeft, "gate", notes);
        var oracleByRetire = UniqueByRetire(oracleLeft, "oracle", notes);
        foreach ((long retire, RetireBoundary gateBoundary) in gateByRetire)
        {
            if (oracleByRetire.TryGetValue(retire, out RetireBoundary? oracleBoundary))
            {
                pairs.Add(new BoundaryPair(gateBoundary, oracleBoundary));
                usedOracle.Add(oracleBoundary.Id);
            }
        }

        gateLeft = gateLeft.Where(boundary => !pairs.Any(pair => ReferenceEquals(pair.Gate, boundary))).ToList();
        oracleLeft = oracleLeft.Where(boundary => !usedOracle.Contains(boundary.Id)).ToList();
        pairs.Sort((left, right) => (left.Gate.RetireIndex ?? long.MinValue)
            .CompareTo(right.Gate.RetireIndex ?? long.MinValue));
        return (pairs,
            gateLeft.Select(boundary => boundary.Id).OrderBy(id => id, StringComparer.Ordinal).ToList(),
            oracleLeft.Select(boundary => boundary.Id).OrderBy(id => id, StringComparer.Ordinal).ToList());
    }

    private static Dictionary<long, RetireBoundary> UniqueByRetire(
        IEnumerable<RetireBoundary> boundaries, string side, List<string> notes)
    {
        var result = new Dictionary<long, RetireBoundary>();
        foreach (RetireBoundary boundary in boundaries)
        {
            if (boundary.RetireIndex is null)
                continue;
            if (!result.TryAdd(boundary.RetireIndex.Value, boundary))
                notes.Add($"duplicate {side} retireIndex {boundary.RetireIndex.Value}; not used for pairing");
        }
        return result;
    }

    private static DimensionResult CompareBoundary(RetireBoundary gate, RetireBoundary oracle)
    {
        var compared = new List<string>();
        var unknown = new List<string>();
        var mismatches = new List<RetireMismatch>();

        CompareScalar("boundary.retireIndex", gate.RetireIndex, oracle.RetireIndex,
            gate.Id, DimensionKind.Boundary, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("boundary.retired", gate.Retired, oracle.Retired,
            gate.Id, DimensionKind.Boundary, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("boundary.clock", gate.Clock, oracle.Clock,
            gate.Id, DimensionKind.Boundary, compared, unknown, mismatches, Fmt);
        CompareOptionalText("boundary.slice", gate.Slice, oracle.Slice,
            gate.Id, DimensionKind.Boundary, compared, unknown, mismatches);
        CompareOptionalScalar("boundary.half", gate.Half, oracle.Half,
            gate.Id, DimensionKind.Boundary, compared, unknown, mismatches, Fmt);
        // Step is intentionally not compared: gate half-steps and oracle
        // instruction steps are different boundary clocks.
        return Finish(DimensionKind.Boundary, compared, unknown, mismatches);
    }

    private static DimensionResult CompareRegisters(RegisterSample? gate, RegisterSample? oracle,
        string boundaryId)
    {
        var compared = new List<string>();
        var unknown = new List<string>();
        var mismatches = new List<RetireMismatch>();
        if (gate is null || oracle is null)
        {
            unknown.AddRange(new[]
            {
                "registers.k", "registers.a", "registers.y", "registers.r",
                "registers.c", "registers.applyC", "registers.h", "registers.m",
            });
            return Finish(DimensionKind.Registers, compared, unknown, mismatches);
        }

        CompareScalar("registers.k", gate.K, oracle.K, boundaryId, DimensionKind.Registers,
            compared, unknown, mismatches, Fmt);
        CompareScalar("registers.a", gate.A, oracle.A, boundaryId, DimensionKind.Registers,
            compared, unknown, mismatches, Fmt48);
        CompareScalar("registers.y", gate.Y, oracle.Y, boundaryId, DimensionKind.Registers,
            compared, unknown, mismatches, Fmt48);
        CompareScalar("registers.r", gate.R, oracle.R, boundaryId, DimensionKind.Registers,
            compared, unknown, mismatches, Fmt);
        CompareScalar("registers.c", gate.C, oracle.C, boundaryId, DimensionKind.Registers,
            compared, unknown, mismatches, Fmt);
        CompareScalar("registers.applyC", gate.ApplyC, oracle.ApplyC, boundaryId,
            DimensionKind.Registers, compared, unknown, mismatches, Fmt);
        CompareScalar("registers.h", gate.H, oracle.H, boundaryId, DimensionKind.Registers,
            compared, unknown, mismatches, Fmt);

        CheckIntRange("registers.k", gate.K, 0, 0x7FFF, "gate", boundaryId,
            DimensionKind.Registers, mismatches);
        CheckIntRange("registers.k", oracle.K, 0, 0x7FFF, "oracle", boundaryId,
            DimensionKind.Registers, mismatches);
        CheckIntRange("registers.r", gate.R, 0, 63, "gate", boundaryId,
            DimensionKind.Registers, mismatches);
        CheckIntRange("registers.r", oracle.R, 0, 63, "oracle", boundaryId,
            DimensionKind.Registers, mismatches);
        CheckIntRange("registers.c", gate.C, 0, 0x7FFF, "gate", boundaryId,
            DimensionKind.Registers, mismatches);
        CheckIntRange("registers.c", oracle.C, 0, 0x7FFF, "oracle", boundaryId,
            DimensionKind.Registers, mismatches);
        CheckUpper("registers.a", gate.A, Mask48, "gate", boundaryId, compared, mismatches, Fmt48);
        CheckUpper("registers.a", oracle.A, Mask48, "oracle", boundaryId, compared, mismatches, Fmt48);
        CheckUpper("registers.y", gate.Y, Mask48, "gate", boundaryId, compared, mismatches, Fmt48);
        CheckUpper("registers.y", oracle.Y, Mask48, "oracle", boundaryId, compared, mismatches, Fmt48);

        if (gate.M is not null && oracle.M is not null)
        {
            compared.Add("registers.m");
            if (gate.M.Count != 16 || oracle.M.Count != 16)
                mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Registers,
                    "registers.m.length", Fmt(gate.M.Count), Fmt(oracle.M.Count),
                    "M array must have exactly 16 entries"));
            else
            {
                for (int index = 0; index < 16; index++)
                {
                    if (gate.M[index] != oracle.M[index])
                        mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Registers,
                            $"registers.m{index}", Fmt(gate.M[index]), Fmt(oracle.M[index]), ""));
                    if (gate.M[index] is < 0 or > 0x7FFF)
                        mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Registers,
                            $"registers.m{index}.gateRange", Fmt(gate.M[index]), "0..0x7FFF",
                            "invalid gate evidence"));
                    if (oracle.M[index] is < 0 or > 0x7FFF)
                        mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Registers,
                            $"registers.m{index}.oracleRange", Fmt(oracle.M[index]), "0..0x7FFF",
                            "invalid oracle evidence"));
                }
                if (gate.M[0] != 0 || oracle.M[0] != 0)
                    mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Registers,
                        "registers.m0.alias", Fmt(gate.M[0]), Fmt(oracle.M[0]),
                        "M0 is a constant zero alias, never storage"));
            }
        }
        else unknown.Add("registers.m");

        return Finish(DimensionKind.Registers, compared, unknown, mismatches);
    }

    private static DimensionResult CompareWord(WordSample? gate, WordSample? oracle,
        RegisterSample? gateRegisters, RegisterSample? oracleRegisters, string boundaryId)
    {
        var compared = new List<string>();
        var unknown = new List<string>();
        var mismatches = new List<RetireMismatch>();
        if (gate is null || oracle is null)
        {
            unknown.AddRange(new[]
            {
                "word.value50", "word.leftHalf", "word.rightHalf",
                "word.control48", "word.control49", "word.selectedHalf",
            });
            return Finish(DimensionKind.Word, compared, unknown, mismatches);
        }

        if (gate.Value50.HasValue && oracle.Value50.HasValue)
        {
            compared.Add("word.value50");
            if (gate.Value50.Value > Mask50)
                mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Word,
                    "word.value50.gateRange", Fmt(gate.Value50), $"0..{Fmt(Mask50)}",
                    "invalid gate evidence; physical words have 50 bits"));
            if (oracle.Value50.Value > Mask50)
                mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Word,
                    "word.value50.oracleRange", Fmt(oracle.Value50), $"0..{Fmt(Mask50)}",
                    "invalid oracle evidence; physical words have 50 bits"));
            if (gate.Value50 != oracle.Value50)
                mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Word,
                    "word.value50", Fmt(gate.Value50), Fmt(oracle.Value50), ""));

            ulong gateLeft = (gate.Value50.Value >> 24) & Mask24;
            ulong oracleLeft = (oracle.Value50.Value >> 24) & Mask24;
            ulong gateRight = gate.Value50.Value & Mask24;
            ulong oracleRight = oracle.Value50.Value & Mask24;
            bool gate48 = ((gate.Value50.Value >> 48) & 1) == 1;
            bool oracle48 = ((oracle.Value50.Value >> 48) & 1) == 1;
            bool gate49 = ((gate.Value50.Value >> 49) & 1) == 1;
            bool oracle49 = ((oracle.Value50.Value >> 49) & 1) == 1;

            CompareDerived("word.leftHalf", gateLeft, oracleLeft, gate.LeftHalf, oracle.LeftHalf,
                boundaryId, compared, unknown, mismatches);
            CompareDerived("word.rightHalf", gateRight, oracleRight, gate.RightHalf, oracle.RightHalf,
                boundaryId, compared, unknown, mismatches);
            CompareDerived("word.control48", gate48, oracle48, gate.Control48, oracle.Control48,
                boundaryId, compared, unknown, mismatches, Fmt);
            CompareDerived("word.control49", gate49, oracle49, gate.Control49, oracle.Control49,
                boundaryId, compared, unknown, mismatches, Fmt);

            int? gateHalf = gate.Half ?? HalfFrom(gateRegisters?.H);
            int? oracleHalf = oracle.Half ?? HalfFrom(oracleRegisters?.H);
            CompareScalar("word.half", gateHalf, oracleHalf, boundaryId, DimensionKind.Word,
                compared, unknown, mismatches, Fmt);

            ulong gateSelected = gateHalf == 1 ? gateRight : gateLeft;
            ulong oracleSelected = oracleHalf == 1 ? oracleRight : oracleLeft;
            CompareDerived("word.selectedHalf", gateSelected, oracleSelected,
                gate.SelectedHalf, oracle.SelectedHalf, boundaryId, compared, unknown, mismatches);
        }
        else
        {
            unknown.Add("word.value50");
            CompareOptionalScalar("word.leftHalf", gate.LeftHalf, oracle.LeftHalf, boundaryId,
                DimensionKind.Word, compared, unknown, mismatches, Fmt);
            CompareOptionalScalar("word.rightHalf", gate.RightHalf, oracle.RightHalf, boundaryId,
                DimensionKind.Word, compared, unknown, mismatches, Fmt);
            CompareOptionalScalar("word.control48", gate.Control48, oracle.Control48, boundaryId,
                DimensionKind.Word, compared, unknown, mismatches, Fmt);
            CompareOptionalScalar("word.control49", gate.Control49, oracle.Control49, boundaryId,
                DimensionKind.Word, compared, unknown, mismatches, Fmt);
            CompareOptionalScalar("word.selectedHalf", gate.SelectedHalf, oracle.SelectedHalf,
                boundaryId, DimensionKind.Word, compared, unknown, mismatches, Fmt);
        }
        return Finish(DimensionKind.Word, compared, unknown, mismatches);
    }

    /// <summary>
    /// Compare a canonical value derived from value50 with explicit evidence.
    /// An explicit field that disagrees with its own 50-bit word is a mismatch:
    /// it means the exporter and the sampled latch disagree.
    /// </summary>
    private static void CompareDerived<T>(string field, T gateDerived, T oracleDerived,
        T? gateExplicit, T? oracleExplicit, string boundaryId, List<string> compared,
        List<string> unknown, List<RetireMismatch> mismatches, Func<T, string>? format = null)
        where T : struct
    {
        compared.Add(field);
        format ??= value => Convert.ToString(value, CultureInfo.InvariantCulture) ?? "";
        if (!EqualityComparer<T>.Default.Equals(gateDerived, oracleDerived))
            mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Word, field,
                format(gateDerived), format(oracleDerived), "derived from value50"));
        if (gateExplicit.HasValue && !EqualityComparer<T>.Default.Equals(gateExplicit.Value, gateDerived))
            mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Word, field + ".gateConsistency",
                format(gateExplicit.Value), format(gateDerived), "explicit field disagrees with gate value50"));
        if (oracleExplicit.HasValue && !EqualityComparer<T>.Default.Equals(oracleExplicit.Value, oracleDerived))
            mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Word, field + ".oracleConsistency",
                format(oracleExplicit.Value), format(oracleDerived), "explicit field disagrees with oracle value50"));
    }

    private static int? HalfFrom(bool? rightHalf) => rightHalf is null ? null : rightHalf.Value ? 1 : 0;

    private static DimensionResult CompareMemory(MemorySelection? gate, MemorySelection? oracle,
        string boundaryId)
    {
        var compared = new List<string>();
        var unknown = new List<string>();
        var mismatches = new List<RetireMismatch>();
        if (gate is null || oracle is null)
        {
            unknown.AddRange(new[]
            {
                "memory.logicalAddress", "memory.physicalAddress", "memory.bank",
                "memory.page", "memory.offset",
            });
            return Finish(DimensionKind.MemorySelection, compared, unknown, mismatches);
        }

        CompareScalar("memory.logicalAddress", gate.LogicalAddress, oracle.LogicalAddress,
            boundaryId, DimensionKind.MemorySelection, compared, unknown, mismatches, Fmt);
        CompareScalar("memory.physicalAddress", gate.PhysicalAddress, oracle.PhysicalAddress,
            boundaryId, DimensionKind.MemorySelection, compared, unknown, mismatches, Fmt);
        CompareScalar("memory.bank", gate.Bank, oracle.Bank,
            boundaryId, DimensionKind.MemorySelection, compared, unknown, mismatches, Fmt);
        CompareScalar("memory.page", gate.Page, oracle.Page,
            boundaryId, DimensionKind.MemorySelection, compared, unknown, mismatches, Fmt);
        CompareScalar("memory.offset", gate.Offset, oracle.Offset,
            boundaryId, DimensionKind.MemorySelection, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("memory.pageMapEntry", gate.PageMapEntry, oracle.PageMapEntry,
            boundaryId, DimensionKind.MemorySelection, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("memory.crossesBank", gate.CrossesBank, oracle.CrossesBank,
            boundaryId, DimensionKind.MemorySelection, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("memory.crossesPage", gate.CrossesPage, oracle.CrossesPage,
            boundaryId, DimensionKind.MemorySelection, compared, unknown, mismatches, Fmt);

        CheckIntRange("memory.logicalAddress", gate.LogicalAddress, 0, 0x7FFF, "gate", boundaryId,
            DimensionKind.MemorySelection, mismatches);
        CheckIntRange("memory.logicalAddress", oracle.LogicalAddress, 0, 0x7FFF, "oracle", boundaryId,
            DimensionKind.MemorySelection, mismatches);
        CheckIntRange("memory.physicalAddress", gate.PhysicalAddress, 0, int.MaxValue, "gate", boundaryId,
            DimensionKind.MemorySelection, mismatches);
        CheckIntRange("memory.physicalAddress", oracle.PhysicalAddress, 0, int.MaxValue, "oracle", boundaryId,
            DimensionKind.MemorySelection, mismatches);
        // SelectionSource is provenance text, not compared state.
        return Finish(DimensionKind.MemorySelection, compared, unknown, mismatches);
    }

    private static DimensionResult CompareCarry(CarrySample? gate, CarrySample? oracle,
        string boundaryId)
    {
        var compared = new List<string>();
        var unknown = new List<string>();
        var mismatches = new List<RetireMismatch>();
        if (gate is null || oracle is null)
        {
            unknown.AddRange(new[] { "carry.carryIn", "carry.carryOut" });
            return Finish(DimensionKind.Carry, compared, unknown, mismatches);
        }

        CompareScalar("carry.carryIn", gate.CarryIn, oracle.CarryIn, boundaryId,
            DimensionKind.Carry, compared, unknown, mismatches, Fmt);
        CompareScalar("carry.carryOut", gate.CarryOut, oracle.CarryOut, boundaryId,
            DimensionKind.Carry, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("carry.slice", gate.Slice, oracle.Slice, boundaryId,
            DimensionKind.Carry, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("carry.clock", gate.Clock, oracle.Clock, boundaryId,
            DimensionKind.Carry, compared, unknown, mismatches, Fmt);
        // ChainId is provenance text; it identifies a carry chain but is not
        // itself an architectural observation.
        return Finish(DimensionKind.Carry, compared, unknown, mismatches);
    }

    private static DimensionResult CompareHazards(HazardSample? gate, HazardSample? oracle,
        string boundaryId)
    {
        var compared = new List<string>();
        var unknown = new List<string>();
        var mismatches = new List<RetireMismatch>();
        bool gateAvailable = gate is not null && (gate.Available ?? true);
        bool oracleAvailable = oracle is not null && (oracle.Available ?? true);
        if (!gateAvailable && !oracleAvailable)
            return Finish(DimensionKind.Hazards, compared, unknown, mismatches, notApplicable: true);
        if (!gateAvailable || !oracleAvailable || gate is null || oracle is null)
        {
            unknown.Add("hazards.evidence");
            return Finish(DimensionKind.Hazards, compared, unknown, mismatches);
        }

        CompareOptionalScalar("hazards.selfModification", gate.SelfModification,
            oracle.SelfModification, boundaryId, DimensionKind.Hazards, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("hazards.storeToFetchWindow", gate.StoreToFetchWindow,
            oracle.StoreToFetchWindow, boundaryId, DimensionKind.Hazards, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("hazards.interruptPending", gate.InterruptPending,
            oracle.InterruptPending, boundaryId, DimensionKind.Hazards, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("hazards.preempted", gate.Preempted, oracle.Preempted,
            boundaryId, DimensionKind.Hazards, compared, unknown, mismatches, Fmt);
        CompareOptionalScalar("hazards.interruptVector", gate.InterruptVector,
            oracle.InterruptVector, boundaryId, DimensionKind.Hazards, compared, unknown, mismatches, Fmt);
        CompareOptionalText("hazards.boundaryKind", gate.BoundaryKind, oracle.BoundaryKind,
            boundaryId, DimensionKind.Hazards, compared, unknown, mismatches);
        return Finish(DimensionKind.Hazards, compared, unknown, mismatches,
            notApplicable: compared.Count == 0 && unknown.Count == 0);
    }

    private static readonly HashSet<string> KnownEvents = new(StringComparer.Ordinal)
    {
        "RPK", "PVR", "SPOP", "IZOP", "RETIRE", "TRAP", "HALT",
        "BRANCH_CAPTURE", "MEMORY_WRITE", "IRQ", "PREEMPT",
    };

    private static DimensionResult CompareEvents(List<HardwareEvent>? gate,
        List<HardwareEvent>? oracle, string boundaryId)
    {
        var compared = new List<string>();
        var unknown = new List<string>();
        var mismatches = new List<RetireMismatch>();
        if (gate is null || oracle is null)
        {
            unknown.Add("events.evidence");
            return Finish(DimensionKind.Events, compared, unknown, mismatches);
        }

        compared.Add("events.count");
        if (gate.Count != oracle.Count)
            mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Events, "events.count",
                Fmt(gate.Count), Fmt(oracle.Count), "observable event sequences must match in order"));

        for (int index = 0; index < Math.Min(gate.Count, oracle.Count); index++)
        {
            HardwareEvent left = gate[index];
            HardwareEvent right = oracle[index];
            string leftKind = CanonicalEvent(left.Kind);
            string rightKind = CanonicalEvent(right.Kind);
            compared.Add($"events[{index}].kind");
            if (!KnownEvents.Contains(leftKind))
                mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Events,
                    $"events[{index}].gateKind", left.Kind ?? "<null>", "<known strobe>",
                    "unsupported event kind; refusing to silently skip it"));
            if (!KnownEvents.Contains(rightKind))
                mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Events,
                    $"events[{index}].oracleKind", right.Kind ?? "<null>", "<known strobe>",
                    "unsupported event kind; refusing to silently skip it"));
            if (leftKind != rightKind)
                mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Events,
                    $"events[{index}].kind", leftKind, rightKind, "event order matters"));
            CompareOptionalScalar($"events[{index}].step", left.Step, right.Step, boundaryId,
                DimensionKind.Events, compared, unknown, mismatches, Fmt);
            CompareOptionalScalar($"events[{index}].sequence", left.Sequence, right.Sequence,
                boundaryId, DimensionKind.Events, compared, unknown, mismatches, Fmt);
            if (left.Detail is not null && right.Detail is not null && left.Detail != right.Detail)
                mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Events,
                    $"events[{index}].detail", left.Detail, right.Detail, ""));
        }
        return Finish(DimensionKind.Events, compared, unknown, mismatches);
    }

    private static string CanonicalEvent(string? kind) =>
        (kind ?? "").Trim().ToUpperInvariant().Replace('-', '_').Replace(' ', '_');

    private static DimensionResult Finish(DimensionKind dimension, List<string> compared,
        List<string> unknown, List<RetireMismatch> mismatches, bool notApplicable = false)
    {
        string status = notApplicable ? "not-applicable"
            : mismatches.Count != 0 ? "compared-mismatch"
            : unknown.Count != 0 ? "unknown"
            : compared.Count != 0 ? "compared-equal"
            : "unknown";
        return new DimensionResult(dimension, status,
            compared.Distinct(StringComparer.Ordinal).ToArray(),
            unknown.Distinct(StringComparer.Ordinal).ToArray(),
            mismatches.ToArray());
    }

    private static void CompareScalar<T>(string field, T? gate, T? oracle, string boundaryId,
        DimensionKind dimension, List<string> compared, List<string> unknown,
        List<RetireMismatch> mismatches, Func<T, string> format) where T : struct
    {
        if (!gate.HasValue || !oracle.HasValue)
        {
            unknown.Add(field);
            return;
        }
        compared.Add(field);
        if (!EqualityComparer<T>.Default.Equals(gate.Value, oracle.Value))
            mismatches.Add(new RetireMismatch(boundaryId, dimension, field,
                format(gate.Value), format(oracle.Value), ""));
    }

    private static void CompareOptionalScalar<T>(string field, T? gate, T? oracle, string boundaryId,
        DimensionKind dimension, List<string> compared, List<string> unknown,
        List<RetireMismatch> mismatches, Func<T, string> format) where T : struct
    {
        if (gate.HasValue && oracle.HasValue)
        {
            compared.Add(field);
            if (!EqualityComparer<T>.Default.Equals(gate.Value, oracle.Value))
                mismatches.Add(new RetireMismatch(boundaryId, dimension, field,
                    format(gate.Value), format(oracle.Value), ""));
        }
        else if (gate.HasValue || oracle.HasValue)
            unknown.Add(field);
    }

    private static void CompareOptionalText(string field, string? gate, string? oracle,
        string boundaryId, DimensionKind dimension, List<string> compared,
        List<string> unknown, List<RetireMismatch> mismatches)
    {
        if (gate is not null && oracle is not null)
        {
            compared.Add(field);
            if (!string.Equals(gate, oracle, StringComparison.Ordinal))
                mismatches.Add(new RetireMismatch(boundaryId, dimension, field, gate, oracle, ""));
        }
        else if (gate is not null || oracle is not null)
            unknown.Add(field);
    }

    private static void CheckIntRange(string field, int? value, int minimum, int maximum,
        string side, string boundaryId, DimensionKind dimension,
        List<RetireMismatch> mismatches)
    {
        if (!value.HasValue)
            return;
        if (value.Value < minimum || value.Value > maximum)
            mismatches.Add(new RetireMismatch(boundaryId, dimension,
                field + "." + side + "Range", Fmt(value.Value), $"{minimum}..{maximum}",
                "invalid " + side + " evidence"));
    }

    private static void CheckUpper(string field, ulong? value, ulong maximum, string side,
        string boundaryId, List<string> compared, List<RetireMismatch> mismatches,
        Func<ulong, string> format)
    {
        if (value.HasValue && value.Value > maximum)
            mismatches.Add(new RetireMismatch(boundaryId, DimensionKind.Registers,
                field + "." + side + "Range", format(value.Value), $"0..{Fmt(maximum)}",
                "invalid " + side + " evidence"));
    }

    private static string Fmt<T>(T value) =>
        Convert.ToString(value, CultureInfo.InvariantCulture) ?? "<null>";

    private static string Fmt48(ulong value) => "0x" + (value & Mask48).ToString("X12", CultureInfo.InvariantCulture);

    private sealed record BoundaryPair(RetireBoundary Gate, RetireBoundary Oracle);
}

public enum RetireVerdict
{
    Unknown,
    Executed,
    Mismatch,
    Verified,
}

public enum DimensionKind
{
    Boundary,
    Registers,
    Word,
    MemorySelection,
    Carry,
    Hazards,
    Events,
}

public sealed record RetireMismatch(
    string BoundaryId,
    DimensionKind Dimension,
    string Field,
    string GateValue,
    string OracleValue,
    string Detail);

public sealed record DimensionResult(
    DimensionKind Dimension,
    string Status,
    IReadOnlyList<string> ComparedFields,
    IReadOnlyList<string> UnknownFields,
    IReadOnlyList<RetireMismatch> Mismatches);

public sealed record BoundaryResult(
    string BoundaryId,
    long Step,
    long? RetireIndex,
    RetireVerdict Verdict,
    IReadOnlyList<DimensionResult> Dimensions,
    IReadOnlyList<RetireMismatch> Mismatches);

public sealed record RetireComparison(
    RetireVerdict Verdict,
    int GateBoundaries,
    int OracleBoundaries,
    int PairedBoundaries,
    int VerifiedBoundaries,
    int MismatchBoundaries,
    int UnknownBoundaries,
    IReadOnlyList<string> GateOnly,
    IReadOnlyList<string> OracleOnly,
    IReadOnlyList<BoundaryResult> Boundaries,
    IReadOnlyList<RetireMismatch> Mismatches,
    IReadOnlyList<string> Notes)
{
    public bool Verified => Verdict == RetireVerdict.Verified;
}

public sealed class RetireOptions
{
    // Reserved for explicit evidence policy.  There is deliberately no
    // "accept hash instead of fields" option.
    public bool RequireEventOrder { get; set; } = true;
}

public sealed class RetireTrace
{
    public string Schema { get; set; } = GateRetireComparer.TraceSchema;
    public string Source { get; set; } = "";
    public List<RetireBoundary> Boundaries { get; set; } = new();
    public List<string>? Notes { get; set; }
}

public sealed class RetireBoundary
{
    public string Id { get; set; } = "";
    public long Step { get; set; }
    public long? RetireIndex { get; set; }
    public long? Clock { get; set; }
    public string? Slice { get; set; }
    public int? Half { get; set; }
    public bool? Retired { get; set; }
    public RegisterSample? Registers { get; set; }
    public WordSample? Word { get; set; }
    public MemorySelection? Memory { get; set; }
    public CarrySample? Carry { get; set; }
    public HazardSample? Hazards { get; set; }
    public List<HardwareEvent>? Events { get; set; }
}

public sealed class RegisterSample
{
    public int? K { get; set; }
    public ulong? A { get; set; }
    public ulong? Y { get; set; }
    public int? R { get; set; }
    public int? C { get; set; }
    public bool? ApplyC { get; set; }
    public bool? H { get; set; }
    public List<int>? M { get; set; }
}

public sealed class WordSample
{
    public ulong? Value50 { get; set; }
    public ulong? LeftHalf { get; set; }
    public ulong? RightHalf { get; set; }
    public bool? Control48 { get; set; }
    public bool? Control49 { get; set; }
    public int? Half { get; set; }
    public ulong? SelectedHalf { get; set; }
}

public sealed class MemorySelection
{
    public int? LogicalAddress { get; set; }
    public int? PhysicalAddress { get; set; }
    public int? Bank { get; set; }
    public int? Page { get; set; }
    public int? Offset { get; set; }
    public int? PageMapEntry { get; set; }
    public bool? CrossesBank { get; set; }
    public bool? CrossesPage { get; set; }
    public string? SelectionSource { get; set; }
}

public sealed class CarrySample
{
    public bool? CarryIn { get; set; }
    public bool? CarryOut { get; set; }
    public int? Slice { get; set; }
    public int? Clock { get; set; }
    public string? ChainId { get; set; }
}

public sealed class HazardSample
{
    public bool? Available { get; set; }
    public bool? SelfModification { get; set; }
    public bool? StoreToFetchWindow { get; set; }
    public bool? InterruptPending { get; set; }
    public bool? Preempted { get; set; }
    public int? InterruptVector { get; set; }
    public string? BoundaryKind { get; set; }
}

public sealed class HardwareEvent
{
    public string? Kind { get; set; }
    public long? Step { get; set; }
    public int? Sequence { get; set; }
    public string? Detail { get; set; }
}

#if GATE_RETIRE_CLI
/// <summary>
/// JSON entry point used only by tools/gate_retire_compare.py.  Compiled out of
/// the ordinary GateSim executable, which already has its own top-level Main.
/// </summary>
public static class GateRetireComparerCli
{
    public static int Main(string[] args)
    {
        string? gatePath = null;
        string? oraclePath = null;
        string? outputPath = null;
        bool selfTest = false;
        for (int index = 0; index < args.Length; index++)
        {
            switch (args[index])
            {
                case "--gate": gatePath = Value(args, ref index); break;
                case "--oracle": oraclePath = Value(args, ref index); break;
                case "--out": outputPath = Value(args, ref index); break;
                case "--self-test": selfTest = true; break;
                default:
                    Console.Error.WriteLine($"Unknown argument: {args[index]}");
                    return 2;
            }
        }

        string json;
        if (selfTest)
        {
            json = JsonSerializer.Serialize(new
            {
                selfTest = true,
                pass = GateRetireComparer.Compare(MakeTrace(gate: true), MakeTrace(gate: false)),
                mismatch = GateRetireComparer.Compare(MakeTrace(gate: true, mismatch: true), MakeTrace(gate: false)),
            }, GateRetireComparer.JsonOptions);
        }
        else
        {
            if (gatePath is null || oraclePath is null)
            {
                Console.Error.WriteLine("Usage: --gate <json> --oracle <json> [--out <json>] | --self-test");
                return 2;
            }
            string gateJson = File.ReadAllText(gatePath);
            string oracleJson = File.ReadAllText(oraclePath);
            RetireComparison comparison = GateRetireComparer.CompareJson(gateJson, oracleJson);
            json = JsonSerializer.Serialize(comparison, GateRetireComparer.JsonOptions);
        }

        if (outputPath is not null)
            File.WriteAllText(outputPath, json);
        else
            Console.WriteLine(json);
        return 0;
    }

    private static string Value(string[] args, ref int index)
    {
        if (++index >= args.Length)
            throw new ArgumentException($"Missing value for {args[index - 1]}");
        return args[index];
    }

    private static RetireTrace MakeTrace(bool gate, bool mismatch = false)
    {
        ulong word = (0xABCDEFUL << 24) | 0x123456UL | (1UL << 48);
        var boundary = new RetireBoundary
        {
            Id = "retire:7",
            Step = 140,
            RetireIndex = 7,
            Clock = 2,
            Slice = "retire",
            Half = 0,
            Retired = true,
            Registers = new RegisterSample
            {
                K = 0x53,   // 0o123
                A = mismatch && gate ? 0x112233445568UL : 0x112233445566UL,
                Y = 0x665544332211UL,
                R = 5,
                C = 0x0F,   // 0o17
                ApplyC = true,
                H = false,
                M = new List<int> { 0, 11, 22, 33, 44, 55, 66, 77, 88, 99, 110, 121, 132, 143, 154, 165 },
            },
            Word = new WordSample { Value50 = word, Half = 0 },
            Memory = new MemorySelection
            {
                LogicalAddress = 0x53,   // 0o123
                PhysicalAddress = 0x2345,
                Bank = 1,
                Page = 2,
                Offset = 3,
                PageMapEntry = 2,
                CrossesBank = false,
                CrossesPage = false,
                SelectionSource = "identity-page-map",
            },
            Carry = new CarrySample { CarryIn = true, CarryOut = false, Slice = 0, Clock = 2 },
            Hazards = new HazardSample
            {
                Available = true,
                SelfModification = false,
                StoreToFetchWindow = false,
                InterruptPending = false,
                Preempted = false,
                InterruptVector = null,
                BoundaryKind = "ordinary",
            },
            Events = mismatch && gate
                ? new List<HardwareEvent>
                {
                    new() { Kind = "IZOP", Sequence = 0 },
                    new() { Kind = "RPK", Sequence = 1 },
                }
                : new List<HardwareEvent>
                {
                    new() { Kind = "RPK", Sequence = 0 },
                    new() { Kind = "IZOP", Sequence = 1 },
                },
        };
        return new RetireTrace
        {
            Schema = GateRetireComparer.TraceSchema,
            Source = gate ? "synthetic-gate" : "synthetic-oracle",
            Boundaries = new List<RetireBoundary> { boundary },
        };
    }
}
#endif
