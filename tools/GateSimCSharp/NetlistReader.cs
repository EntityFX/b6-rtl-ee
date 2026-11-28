using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace EntityFX.Besm6.GateSim;

/// <summary>Reads and validates the binary netlist produced by export_gatesim_netlist.py.</summary>
public static class NetlistReader
{
    public static GateNetlist LoadDirectory(string directory)
    {
        string root = Path.GetFullPath(directory);
        string binaryPath = Path.Combine(root, "gatesim-netlist.bin");
        string manifestPath = Path.Combine(root, "gatesim-netlist.manifest.json");
        if (!File.Exists(binaryPath)) throw new FileNotFoundException("Binary netlist is missing", binaryPath);
        if (!File.Exists(manifestPath)) throw new FileNotFoundException("Netlist manifest is missing", manifestPath);
        return Load(File.ReadAllBytes(binaryPath), File.ReadAllText(manifestPath));
    }

    public static GateNetlist Load(byte[] bytes, string manifestText)
    {
        if (bytes.Length < GateFormat.HeaderSize)
            throw new InvalidDataException("Netlist is shorter than its header.");

        string magic = Encoding.ASCII.GetString(bytes, 0, 8);
        if (magic != GateFormat.Magic)
            throw new InvalidDataException($"Unexpected netlist magic: {magic}");
        uint version = GateFormat.ReadUInt32(bytes, 8);
        if (version != GateFormat.Version)
            throw new InvalidDataException($"Unsupported netlist version: {version}");

        uint wireCount = GateFormat.ReadUInt32(bytes, 12);
        uint gateCount = GateFormat.ReadUInt32(bytes, 16);
        uint blockCount = GateFormat.ReadUInt32(bytes, 20);
        uint circuitCount = GateFormat.ReadUInt32(bytes, 24);
        uint inputCount = GateFormat.ReadUInt32(bytes, 28);
        uint outputCount = GateFormat.ReadUInt32(bytes, 32);
        uint constantCount = GateFormat.ReadUInt32(bytes, 36);
        uint packageCount = GateFormat.ReadUInt32(bytes, 40);
        uint portCount = inputCount + outputCount + constantCount;

        long expectedLength = GateFormat.HeaderSize
            + (long)gateCount * GateFormat.GateSize
            + (long)portCount * GateFormat.PortSize;
        if (bytes.Length < expectedLength)
            throw new InvalidDataException(
                $"Netlist has {bytes.Length} bytes; at least {expectedLength} are required.");

        var a = new uint[gateCount];
        var b = new uint[gateCount];
        var y = new uint[gateCount];
        var gateBlock = new uint[gateCount];
        var gateCircuit = new uint[gateCount];
        var gatePackage = new uint[gateCount];
        var gateSection = new byte[gateCount];
        int gateOffset = GateFormat.HeaderSize;
        for (uint index = 0; index < gateCount; index++)
        {
            int offset = gateOffset + checked((int)index * GateFormat.GateSize);
            a[index] = GateFormat.ReadUInt32(bytes, offset);
            b[index] = GateFormat.ReadUInt32(bytes, offset + 4);
            y[index] = GateFormat.ReadUInt32(bytes, offset + 8);
            gateBlock[index] = GateFormat.ReadUInt32(bytes, offset + 12);
            gateCircuit[index] = GateFormat.ReadUInt32(bytes, offset + 16);
            gatePackage[index] = GateFormat.ReadUInt32(bytes, offset + 20);
            gateSection[index] = (byte)GateFormat.ReadUInt32(bytes, offset + 24);
            if (a[index] >= y[index] || b[index] >= y[index])
                throw new InvalidDataException($"Gate {index} is not in topological order.");
            if (y[index] >= wireCount)
                throw new InvalidDataException($"Gate {index} writes wire {y[index]} outside the netlist.");
            if (gatePackage[index] >= packageCount || gateSection[index] is < 1 or > 4)
                throw new InvalidDataException($"Gate {index} has an invalid package section.");
        }

        int portOffset = gateOffset + checked((int)gateCount * GateFormat.GateSize);
        var ports = new PortRecord[portCount];
        for (uint index = 0; index < portCount; index++)
        {
            int offset = portOffset + checked((int)index * GateFormat.PortSize);
            uint kind = GateFormat.ReadUInt32(bytes, offset);
            uint wire = GateFormat.ReadUInt32(bytes, offset + 4);
            uint blockId = GateFormat.ReadUInt32(bytes, offset + 8);
            uint circuitId = GateFormat.ReadUInt32(bytes, offset + 12);
            uint nameOffset = GateFormat.ReadUInt32(bytes, offset + 16);
            uint nameLength = GateFormat.ReadUInt32(bytes, offset + 20);
            if (kind is not (GateFormat.KindInput or GateFormat.KindOutput
                or GateFormat.KindZero or GateFormat.KindOne))
                throw new InvalidDataException($"Port {index} has unknown kind {kind}.");
            if (wire >= wireCount)
                throw new InvalidDataException($"Port {index} points outside the wire array.");
            int stringStart = portOffset + checked((int)portCount * GateFormat.PortSize);
            long nameStart = stringStart + nameOffset;
            if (nameStart < stringStart || nameStart + nameLength > bytes.Length)
                throw new InvalidDataException($"Port {index} has an invalid name range.");
            string name = Encoding.UTF8.GetString(bytes, checked((int)nameStart), checked((int)nameLength));
            ports[index] = new PortRecord(kind, wire, blockId, circuitId, name);
        }

        using JsonDocument manifest = JsonDocument.Parse(manifestText);
        JsonElement format = manifest.RootElement.GetProperty("format");
        string expectedHash = format.GetProperty("binary_sha256").GetString() ?? "";
        string actualHash = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
        if (actualHash != expectedHash)
            throw new InvalidDataException($"Netlist hash mismatch: {actualHash} != {expectedHash}");
        if (format.GetProperty("version").GetUInt32() != version)
            throw new InvalidDataException("Manifest version differs from the binary header.");
        if (format.GetProperty("wire_count").GetUInt32() != wireCount ||
            format.GetProperty("gate_count").GetUInt32() != gateCount ||
            format.GetProperty("input_count").GetUInt32() != inputCount ||
            format.GetProperty("output_count").GetUInt32() != outputCount ||
            format.GetProperty("constant_count").GetUInt32() != constantCount ||
            format.GetProperty("package_count").GetUInt32() != packageCount)
            throw new InvalidDataException("Manifest counts differ from the binary header.");

        string schema = manifest.RootElement.GetProperty("schema").GetString() ?? "";
        if (schema != "besm6-gatesim-netlist-v1")
            throw new InvalidDataException($"Unsupported netlist schema: {schema}");
        string[] labels = manifest.RootElement.GetProperty("wire_labels")
            .EnumerateArray().Select(item => item.GetString() ?? "").ToArray();
        if (labels.Length != wireCount)
            throw new InvalidDataException("Manifest wire_labels length differs from wire_count.");

        return new GateNetlist
        {
            WireCount = wireCount,
            GateCount = gateCount,
            BlockCount = blockCount,
            CircuitCount = circuitCount,
            InputCount = inputCount,
            OutputCount = outputCount,
            ConstantCount = constantCount,
            PackageCount = packageCount,
            A = a,
            B = b,
            Y = y,
            GateBlock = gateBlock,
            GateCircuit = gateCircuit,
            GatePackage = gatePackage,
            GateSection = gateSection,
            Ports = ports,
            WireLabels = labels,
            BinarySha256 = actualHash,
            Schema = schema,
        };
    }
}
