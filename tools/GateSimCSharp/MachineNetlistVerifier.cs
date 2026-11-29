using System.Security.Cryptography;
using System.Text;

namespace EntityFX.Besm6.GateSim;

/// <summary>
/// C#-owned structural and deterministic verification of a loaded NetList.
///
/// The Python toolchain may emit the binary, but it is not part of this check:
/// every rule below is evaluated by the C# NetList reader and GateMachine.
/// This is gate execution evidence, not a guest ISA run and not a hardware
/// qualification.
/// </summary>
public static class MachineNetlistVerifier
{
    public sealed record Result(
        bool Ok,
        string Schema,
        string Kind,
        string BinarySha256,
        int WireCount,
        int GateCount,
        int DffCount,
        int LinkCount,
        int ExecutedSteps,
        string RepeatableStateSha256,
        string[] Errors);

    public static Result Verify(MachineNetlist netlist, int steps = 64)
    {
        if (steps < 0) throw new ArgumentOutOfRangeException(nameof(steps));
        var errors = new List<string>();

        if (string.IsNullOrWhiteSpace(netlist.Schema))
            errors.Add("schema is empty");
        if (string.IsNullOrWhiteSpace(netlist.Kind))
            errors.Add("slice kind is empty");
        if (netlist.WireCount == 0)
            errors.Add("wire count is zero");
        if (netlist.GateCount == 0)
            errors.Add("gate count is zero");
        if (netlist.WireCount != netlist.WireLabels.Length)
            errors.Add("wire labels do not match wire count");
        if (netlist.GateCount != netlist.A.Length
            || netlist.GateCount != netlist.B.Length
            || netlist.GateCount != netlist.Y.Length
            || netlist.GateCount != netlist.GateBlock.Length
            || netlist.GateCount != netlist.GatePackage.Length
            || netlist.GateCount != netlist.GateSection.Length)
            errors.Add("gate arrays have inconsistent lengths");

        var gateDrivers = new HashSet<uint>();
        for (int index = 0; index < netlist.GateCount; index++)
        {
            uint a = netlist.A[index];
            uint b = netlist.B[index];
            uint y = netlist.Y[index];
            if (a >= y || b >= y)
                errors.Add($"gate {index} is not topologically ordered");
            if (y >= netlist.WireCount)
                errors.Add($"gate {index} writes outside the wire array");
            if (netlist.GateBlock[index] >= netlist.BlockCount)
                errors.Add($"gate {index} has an invalid block id");
            if (netlist.GatePackage[index] >= netlist.PackageCount)
                errors.Add($"gate {index} has an invalid package id");
            if (netlist.GateSection[index] is < 1 or > 4)
                errors.Add($"gate {index} has an invalid package section");
            if (!gateDrivers.Add(y))
                errors.Add($"gate {index} has a multiply driven output");
        }

        var portNames = new HashSet<string>(StringComparer.Ordinal);
        var inputNames = new HashSet<string>(StringComparer.Ordinal);
        var constantWires = new HashSet<uint>();
        foreach (MachinePortRecord port in netlist.Ports)
        {
            if (port.Wire >= netlist.WireCount)
                errors.Add($"port {port.Name} points outside the wire array");
            // An input and an output may deliberately share a circuit-local
            // name; C# wires are still distinct.  Only an exact kind+name
            // duplicate is a modelled port collision.
            if (!portNames.Add($"{port.Kind}:{port.Name}"))
                errors.Add($"duplicate port {port.Kind}:{port.Name}");
            if (port.Kind == 0 && !inputNames.Add(port.Name))
                errors.Add($"duplicate input port {port.Name}");
            if (port.Kind is 2 or 3 && !constantWires.Add(port.Wire))
                errors.Add($"duplicate constant wire {port.Wire}");
        }
        foreach (string name in netlist.ExternalInputs)
            if (!inputNames.Contains(name))
                errors.Add($"external input {name} is not a declared input port");

        var linkTargets = new HashSet<uint>();
        foreach (MachineLinkRecord link in netlist.Links)
        {
            if (link.Source >= netlist.WireCount || link.Target >= netlist.WireCount)
                errors.Add($"link {link.Name} points outside the wire array");
            if (gateDrivers.Contains(link.Target) || constantWires.Contains(link.Target))
                errors.Add($"link {link.Name} targets a driven wire");
            if (!linkTargets.Add(link.Target))
                errors.Add($"link {link.Name} has a multiply driven target");
        }

        var dffNames = new HashSet<string>(StringComparer.Ordinal);
        var qWires = new HashSet<uint>();
        foreach (MachineDffRecord dff in netlist.Dffs)
        {
            if (dff.D >= netlist.WireCount || dff.Q >= netlist.WireCount
                || dff.Load >= netlist.WireCount || dff.Hold >= netlist.WireCount
                || dff.Clear >= netlist.WireCount)
                errors.Add($"DFF {dff.Name} has an out-of-range wire");
            if (!dffNames.Add(dff.Name))
                errors.Add($"duplicate DFF name {dff.Name}");
            if (!linkTargets.Contains(dff.D))
                errors.Add($"DFF {dff.Name} D wire is not driven by a link");
            if (!qWires.Add(dff.Q) || gateDrivers.Contains(dff.Q)
                || linkTargets.Contains(dff.Q))
                errors.Add($"DFF {dff.Name} Q wire is multiply driven");
            if (dff.Initial > 2)
                errors.Add($"DFF {dff.Name} has an invalid initial level");
        }

        string repeatableHash = "";
        int executed = 0;
        if (errors.Count == 0)
        {
            try
            {
                GateMachine first = new(netlist);
                GateMachine second = new(netlist);
                for (int step = 0; step < steps; step++)
                {
                    foreach ((string name, LogicLevel level) in GateMachine.StepInputs(step, netlist))
                    {
                        first.SetInput(name, level);
                        second.SetInput(name, level);
                    }
                    first.StepHalf();
                    second.StepHalf();
                    if (first.StateHash() != second.StateHash())
                    {
                        errors.Add($"non-deterministic state hash at step {step + 1}");
                        break;
                    }
                }
                executed = (int)first.Steps;
                repeatableHash = first.StateHash();
            }
            catch (Exception exception) when (exception is ArgumentException
                or InvalidDataException or InvalidOperationException)
            {
                errors.Add($"execution failed: {exception.Message}");
            }
        }

        return new Result(
            errors.Count == 0,
            netlist.Schema,
            netlist.Kind,
            netlist.BinarySha256,
            checked((int)netlist.WireCount),
            checked((int)netlist.GateCount),
            netlist.Dffs.Length,
            netlist.Links.Length,
            executed,
            repeatableHash,
            errors.ToArray());
    }

    /// <summary>Stable SHA-256 over the verified structural report.</summary>
    public static string ReportSha256(Result result)
    {
        var text = new StringBuilder();
        text.Append(result.Schema).Append('\n');
        text.Append(result.Kind).Append('\n');
        text.Append(result.BinarySha256).Append('\n');
        text.Append(result.WireCount).Append('\n');
        text.Append(result.GateCount).Append('\n');
        text.Append(result.DffCount).Append('\n');
        text.Append(result.LinkCount).Append('\n');
        text.Append(result.ExecutedSteps).Append('\n');
        text.Append(result.RepeatableStateSha256).Append('\n');
        foreach (string error in result.Errors) text.Append(error).Append('\n');
        return Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(text.ToString())))
            .ToLowerInvariant();
    }
}
