using System.Buffers.Binary;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace EntityFX.Besm6.GateSim;

/// <summary>Reads and validates the v2 binary produced by export_gate_machine.py.</summary>
public static class MachineNetlistReader
{
    public const uint Version = 3;
    private const string Magic = "BESMGATE";
    private const int HeaderSize = 52;
    private const int GateSize = 28;
    private const int PortSize = 24;
    private const int LinkSize = 28;
    private const int DffSize = 40;

    public static MachineNetlist LoadDirectory(string directory)
    {
        string root = Path.GetFullPath(directory);
        string binaryPath = Path.Combine(root, "gate-machine-netlist.bin");
        string manifestPath = Path.Combine(root, "gate-machine-netlist.manifest.json");
        if (!File.Exists(binaryPath)) throw new FileNotFoundException("Machine netlist is missing", binaryPath);
        if (!File.Exists(manifestPath)) throw new FileNotFoundException("Machine manifest is missing", manifestPath);
        return Load(File.ReadAllBytes(binaryPath), File.ReadAllText(manifestPath));
    }

    public static MachineNetlist Load(byte[] bytes, string manifestText)
    {
        if (bytes.Length < HeaderSize)
            throw new InvalidDataException("Machine netlist is shorter than its header.");
        if (Encoding.ASCII.GetString(bytes, 0, 8) != Magic)
            throw new InvalidDataException("Unexpected machine netlist magic.");
        uint version = U32(bytes, 8);
        if (version != Version)
            throw new InvalidDataException($"Unsupported machine netlist version: {version}");

        uint wireCount = U32(bytes, 12);
        uint gateCount = U32(bytes, 16);
        uint blockCount = U32(bytes, 20);
        uint circuitCount = U32(bytes, 24);
        uint inputCount = U32(bytes, 28);
        uint outputCount = U32(bytes, 32);
        uint constantCount = U32(bytes, 36);
        uint packageCount = U32(bytes, 40);
        uint dffCount = U32(bytes, 44);
        uint linkCount = U32(bytes, 48);
        uint portCount = checked(inputCount + outputCount + constantCount);

        long fixedLength = HeaderSize
            + (long)gateCount * GateSize
            + (long)portCount * PortSize
            + (long)linkCount * LinkSize
            + (long)dffCount * DffSize;
        if (bytes.Length <= fixedLength)
            throw new InvalidDataException("Machine netlist has no string table.");

        var a = new uint[gateCount];
        var b = new uint[gateCount];
        var y = new uint[gateCount];
        var gateBlock = new uint[gateCount];
        var gatePackage = new uint[gateCount];
        var gateSection = new byte[gateCount];
        var gateDrivers = new HashSet<uint>();
        int gateOffset = HeaderSize;
        for (uint i = 0; i < gateCount; i++)
        {
            int o = gateOffset + checked((int)i * GateSize);
            a[i] = U32(bytes, o);
            b[i] = U32(bytes, o + 4);
            y[i] = U32(bytes, o + 8);
            gateBlock[i] = U32(bytes, o + 12);
            gatePackage[i] = U32(bytes, o + 20);
            gateSection[i] = (byte)U32(bytes, o + 24);
            if (a[i] >= y[i] || b[i] >= y[i])
                throw new InvalidDataException($"Machine gate {i} is not in topological order.");
            if (y[i] >= wireCount)
                throw new InvalidDataException($"Machine gate {i} writes outside the wire array.");
            if (gateBlock[i] >= blockCount)
                throw new InvalidDataException($"Machine gate {i} has an out-of-range block id.");
            if (gatePackage[i] >= packageCount || gateSection[i] is < 1 or > 4)
                throw new InvalidDataException($"Machine gate {i} has an invalid package section.");
            gateDrivers.Add(y[i]);
        }

        int portOffset = gateOffset + checked((int)gateCount * GateSize);
        int stringStart = checked(portOffset + (int)portCount * PortSize
            + (int)linkCount * LinkSize + (int)dffCount * DffSize);
        var ports = new MachinePortRecord[portCount];
        for (uint i = 0; i < portCount; i++)
        {
            int o = portOffset + checked((int)i * PortSize);
            uint kind = U32(bytes, o);
            uint wire = U32(bytes, o + 4);
            if (kind is not (0 or 1 or 2 or 3))
                throw new InvalidDataException($"Machine port {i} has unknown kind {kind}.");
            if (wire >= wireCount)
                throw new InvalidDataException($"Machine port {i} points outside the wire array.");
            string name = ReadName(bytes, stringStart,
                U32(bytes, o + 16), U32(bytes, o + 20));
            ports[i] = new MachinePortRecord(kind, wire, U32(bytes, o + 8),
                U32(bytes, o + 12), name);
        }

        int linkOffset = portOffset + checked((int)portCount * PortSize);
        var links = new MachineLinkRecord[linkCount];
        var linkTargets = new HashSet<uint>();
        for (uint i = 0; i < linkCount; i++)
        {
            int o = linkOffset + checked((int)i * LinkSize);
            uint rawKind = U32(bytes, o);
            if (rawKind > 3)
                throw new InvalidDataException($"Machine link {i} has unknown kind {rawKind}.");
            var kind = (LinkKind)rawKind;
            uint source = U32(bytes, o + 4);
            uint target = U32(bytes, o + 8);
            if (source >= wireCount || target >= wireCount)
                throw new InvalidDataException($"Machine link {i} points outside the wire array.");
            if (gateDrivers.Contains(target) || !linkTargets.Add(target))
                throw new InvalidDataException($"Machine link {i} targets a multiply driven wire.");
            string name = ReadName(bytes, stringStart,
                U32(bytes, o + 20), U32(bytes, o + 24));
            links[i] = new MachineLinkRecord(kind, source, target, U32(bytes, o + 12),
                U32(bytes, o + 16), name);
        }

        int dffOffset = linkOffset + checked((int)linkCount * LinkSize);
        var dffs = new MachineDffRecord[dffCount];
        var qWires = new HashSet<uint>();
        for (uint i = 0; i < dffCount; i++)
        {
            int o = dffOffset + checked((int)i * DffSize);
            uint d = U32(bytes, o);
            uint q = U32(bytes, o + 4);
            if (d >= wireCount || q >= wireCount || U32(bytes, o + 8) >= wireCount
                || U32(bytes, o + 12) >= wireCount || U32(bytes, o + 16) >= wireCount)
                throw new InvalidDataException($"Machine DFF {i} has an out-of-range wire.");
            if (!linkTargets.Contains(d))
                throw new InvalidDataException($"Machine DFF {i} D wire is not driven by a link.");
            if (!qWires.Add(q) || gateDrivers.Contains(q) || linkTargets.Contains(q))
                throw new InvalidDataException($"Machine DFF {i} Q wire is multiply driven.");
            uint initial = U32(bytes, o + 36);
            if (initial > 2)
                throw new InvalidDataException($"Machine DFF {i} has invalid initial level {initial}.");
            string name = ReadName(bytes, stringStart,
                U32(bytes, o + 20), U32(bytes, o + 24));
            dffs[i] = new MachineDffRecord(d, q, U32(bytes, o + 8), U32(bytes, o + 12),
                U32(bytes, o + 16), name, U32(bytes, o + 28), U32(bytes, o + 32), initial);
        }

        foreach (MachinePortRecord port in ports)
        {
            if (port.Kind is 2 or 3 && (gateDrivers.Contains(port.Wire) || linkTargets.Contains(port.Wire)))
                throw new InvalidDataException("A constant port has another driver.");
        }

        using JsonDocument manifest = JsonDocument.Parse(manifestText);
        JsonElement root = manifest.RootElement;
        JsonElement format = root.GetProperty("format");
        string expectedHash = format.GetProperty("binary_sha256").GetString() ?? "";
        string actualHash = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
        if (actualHash != expectedHash)
            throw new InvalidDataException($"Machine netlist hash mismatch: {actualHash} != {expectedHash}");
        if (format.GetProperty("version").GetUInt32() != version)
            throw new InvalidDataException("Manifest version differs from the binary header.");
        if (format.GetProperty("wire_count").GetUInt32() != wireCount ||
            format.GetProperty("gate_count").GetUInt32() != gateCount ||
            format.GetProperty("dff_count").GetUInt32() != dffCount ||
            format.GetProperty("link_count").GetUInt32() != linkCount ||
            format.GetProperty("input_count").GetUInt32() != inputCount ||
            format.GetProperty("output_count").GetUInt32() != outputCount ||
            format.GetProperty("constant_count").GetUInt32() != constantCount ||
            format.GetProperty("package_count").GetUInt32() != packageCount)
            throw new InvalidDataException("Manifest counts differ from the binary header.");

        string schema = root.GetProperty("schema").GetString() ?? "";
        if (schema != "besm6-gate-machine-netlist-v3")
            throw new InvalidDataException($"Unsupported machine netlist schema: {schema}");
        string[] labels = root.GetProperty("wire_labels")
            .EnumerateArray().Select(item => item.GetString() ?? "").ToArray();
        if (labels.Length != wireCount)
            throw new InvalidDataException("wire_labels length differs from wire_count.");
        JsonElement slice = root.GetProperty("slice");
        // v2 exports before the KH slice had no explicit kind; they were all
        // adder slices.  Keep reading those manifests instead of bumping the
        // binary format version.
        string sliceKind = "adder";
        if (slice.TryGetProperty("kind", out JsonElement kindElement))
            sliceKind = kindElement.GetString() ?? "";
        if (sliceKind is not ("adder" or "kh" or "fetch_decode" or "memory"
                              or "address_bridge" or "register_file"
                              or "microsequence" or "alu52" or "dram_control"
                              or "guest_io" or "arch_address" or "composite"))
            throw new InvalidDataException($"Unsupported machine slice kind: {sliceKind}");
        string[] external = slice.GetProperty("external_inputs")
            .EnumerateArray().Select(item => item.GetString() ?? "").ToArray();
        int width = slice.GetProperty("width").GetInt32();
        int frontBlocks = 1;
        if (slice.TryGetProperty("front_blocks", out JsonElement frontElement))
            frontBlocks = frontElement.GetInt32();
        if (frontBlocks < 1 || frontBlocks > blockCount)
            throw new InvalidDataException($"Invalid front_blocks {frontBlocks} for {blockCount} circuits.");
        int earlyBlocks = 0;
        if (slice.TryGetProperty("early_blocks", out JsonElement earlyElement))
            earlyBlocks = earlyElement.GetInt32();
        if (earlyBlocks < 0 || earlyBlocks > frontBlocks)
            throw new InvalidDataException(
                $"Invalid early_blocks {earlyBlocks} for {frontBlocks} front circuits.");
        if (sliceKind == "kh" && width != 16)
            throw new InvalidDataException($"KH slices must be 16 bits wide, got {width}.");
        if (sliceKind == "fetch_decode" && width != 67)
            throw new InvalidDataException(
                $"fetch_decode slices must expose 67 state bits, got {width}.");
        if (sliceKind == "memory" && width != 673)
            throw new InvalidDataException(
                $"memory slices must expose 673 state bits, got {width}.");
        if (sliceKind == "address_bridge" && width != 223)
            throw new InvalidDataException(
                $"address_bridge slices must expose 223 state bits, got {width}.");
        if (sliceKind == "register_file" && width != 450)
            throw new InvalidDataException(
                $"register_file slices must expose 450 state bits, got {width}.");
        if (sliceKind == "arch_address" && width != 358)
            throw new InvalidDataException(
                $"arch_address slices must expose 358 state bits, got {width}.");
        if (sliceKind == "adder" && width < 1)
            throw new InvalidDataException($"Adder slices must have a positive width, got {width}.");
        var inputNames = ports.Where(p => p.Kind == 0).Select(p => p.Name).ToHashSet();
        foreach (string name in external)
        {
            if (!inputNames.Contains(name))
                throw new InvalidDataException($"External input {name} is not a declared port.");
        }

        return new MachineNetlist
        {
            Schema = schema,
            Kind = sliceKind,
            BinarySha256 = actualHash,
            Version = version,
            WireCount = wireCount,
            GateCount = gateCount,
            BlockCount = blockCount,
            CircuitCount = circuitCount,
            PackageCount = packageCount,
            A = a,
            B = b,
            Y = y,
            GateBlock = gateBlock,
            GatePackage = gatePackage,
            GateSection = gateSection,
            Ports = ports,
            Links = links,
            Dffs = dffs,
            WireLabels = labels,
            ExternalInputs = external,
            Width = width,
            FrontBlocks = frontBlocks,
            EarlyBlocks = earlyBlocks,
        };
    }

    private static uint U32(byte[] bytes, int offset) =>
        BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(offset, 4));

    private static string ReadName(byte[] bytes, int stringStart, uint offset, uint length)
    {
        long start = stringStart + offset;
        if (start < stringStart || start + length > bytes.Length)
            throw new InvalidDataException("Invalid machine string-table range.");
        return Encoding.UTF8.GetString(bytes, checked((int)start), checked((int)length));
    }
}
