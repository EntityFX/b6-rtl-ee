using System.Security.Cryptography;
using System.Text.Json;

namespace EntityFX.Besm6.GateSim.Host;

/// <summary>Load-time state exported by tools/CSharpBridge/Program.cs.</summary>
public sealed record GateFixture(
    string Directory,
    string LoadKind,
    Memory48 Memory,
    string MemorySha256,
    string JobSha256,
    JsonElement Cpu,
    GateFixtureCpu CpuState,
    IReadOnlyList<MountedMedia> Media);

/// <summary>Validated 48-bit load-time CPU state, without invented control bits.</summary>
public sealed record GateFixtureCpu(
    int K, ulong A, ulong Y, int R, ulong C, bool ApplyC, bool RightHalf,
    IReadOnlyList<int> M);

/// <summary>One mounted tape/disk/drum image from a CSharpBridge fixture.</summary>
public sealed record MountedMedia(
    string Kind,
    int Unit,
    long VolumeId,
    bool ReadOnly,
    int Words,
    string File,
    string Sha256,
    TapeImage Image)
{
    public StorageMountInfo Mount => new(Kind, Unit, VolumeId, ReadOnly, Words);
}

/// <summary>
/// Reads a load-time fixture directory without executing any guest instruction.
/// Every image is hashed and every declared width/policy is checked; a fixture
/// that claims a hardware boot or supplies invented physical control bits is
/// refused before any state reaches a gate runner.
/// </summary>
public static class FixtureLoader
{
    private const string Schema = "besm6-csharp-fixture-v1";
    private const string WordFormat = "word48-be6";
    private const string ControlBitPolicy = "absent-in-functional-memory-do-not-invent";
    private static readonly string[] LoadKinds =
        ["raw-program", "assembler-program", "hosted-monsys-bootstrap"];

    private static string Hash(byte[] bytes) =>
        Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    private static string ResolveFile(string root, string name)
    {
        string full = Path.GetFullPath(Path.Combine(root, name));
        string prefix = root.EndsWith(Path.DirectorySeparatorChar)
            ? root : root + Path.DirectorySeparatorChar;
        if (!full.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException($"Fixture file escapes its directory: {name}");
        if (!File.Exists(full))
            throw new FileNotFoundException("Fixture image is missing", full);
        return full;
    }

    private static string RequiredString(JsonElement element, string property) =>
        element.TryGetProperty(property, out JsonElement value)
        && value.ValueKind == JsonValueKind.String
            ? value.GetString() ?? ""
            : throw new InvalidDataException($"Fixture property {property} is missing or not a string.");

    private static ulong RequiredUInt(JsonElement element, string property, ulong max)
    {
        if (!element.TryGetProperty(property, out JsonElement value)
            || value.ValueKind != JsonValueKind.Number
            || !value.TryGetUInt64(out ulong number) || number > max)
            throw new InvalidDataException($"Invalid fixture {property}: expected 0..{max}.");
        return number;
    }

    private static bool RequiredBool(JsonElement element, string property)
    {
        if (!element.TryGetProperty(property, out JsonElement value)
            || value.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
            throw new InvalidDataException($"Fixture property {property} must be a boolean.");
        return value.GetBoolean();
    }

    private static GateFixtureCpu ParseCpu(JsonElement cpuJson)
    {
        if (cpuJson.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException("Fixture CPU state must be an object.");
        if (!cpuJson.TryGetProperty("m", out JsonElement mJson)
            || mJson.ValueKind != JsonValueKind.Array || mJson.GetArrayLength() != 16)
            throw new InvalidDataException("Fixture M register bank must contain 16 entries.");
        var m = new int[16];
        for (int index = 0; index < m.Length; index++)
        {
            if (mJson[index].ValueKind != JsonValueKind.Number
                || !mJson[index].TryGetInt32(out m[index]) || m[index] < 0 || m[index] > 0x7FFF)
                throw new InvalidDataException($"Fixture M{index} must fit 15 bits.");
        }
        if (m[0] != 0)
            throw new InvalidDataException("Fixture M0 must be the wired zero register.");
        return new GateFixtureCpu(
            (int)RequiredUInt(cpuJson, "k", 0x7FFF),
            RequiredUInt(cpuJson, "a", 0xFFFF_FFFF_FFFFUL),
            RequiredUInt(cpuJson, "y", 0xFFFF_FFFF_FFFFUL),
            (int)RequiredUInt(cpuJson, "r", 0x3F),
            RequiredUInt(cpuJson, "c", 0xFFFF_FFFF_FFFFUL),
            RequiredBool(cpuJson, "applyC"),
            RequiredBool(cpuJson, "rightHalf"),
            m);
    }

    public static GateFixture Load(string directory)
    {
        string root = Path.GetFullPath(directory);
        string manifestPath = Path.Combine(root, "fixture.json");
        if (!File.Exists(manifestPath))
            throw new FileNotFoundException("fixture.json is missing", manifestPath);

        using JsonDocument document = JsonDocument.Parse(File.ReadAllText(manifestPath));
        JsonElement rootJson = document.RootElement;
        string schema = RequiredString(rootJson, "schema");
        if (schema != Schema)
            throw new InvalidDataException($"Unsupported fixture schema: {schema}");
        if (RequiredBool(rootJson, "hardwareOsBootProven"))
            throw new InvalidDataException("A C# fixture must not claim a proven hardware boot.");
        string controlPolicy = RequiredString(rootJson, "physicalControlBits");
        if (controlPolicy != ControlBitPolicy)
            throw new InvalidDataException($"Unrecognised control-bit policy: {controlPolicy}");
        string execution = RequiredString(rootJson, "execution");
        if (execution != "not-executed")
            throw new InvalidDataException($"Expected a load-time fixture, got execution={execution}.");
        string loadKind = RequiredString(rootJson, "loadKind");
        if (!LoadKinds.Contains(loadKind, StringComparer.Ordinal))
            throw new InvalidDataException($"Unknown loader route: {loadKind}");

        JsonElement memoryJson = rootJson.GetProperty("memory");
        string memoryFormat = RequiredString(memoryJson, "format");
        if (memoryFormat != WordFormat)
            throw new InvalidDataException($"Unsupported memory format: {memoryFormat}");
        uint words = (uint)RequiredUInt(memoryJson, "words", uint.MaxValue);
        if (words != 32768)
            throw new InvalidDataException($"Only the 32K functional fixture is supported, got {words}.");
        byte[] memoryBytes = File.ReadAllBytes(ResolveFile(root, RequiredString(memoryJson, "file")));
        if (memoryBytes.Length != checked((int)words) * 6)
            throw new InvalidDataException("Memory word count differs from the image length.");
        string memoryHash = Hash(memoryBytes);
        string expectedMemoryHash = RequiredString(memoryJson, "sha256");
        if (memoryHash != expectedMemoryHash)
            throw new InvalidDataException($"Memory hash mismatch: {memoryHash} != {expectedMemoryHash}");
        Memory48 memory = Memory48.Load(memoryBytes, words);
        if (memory.Sha256() != memoryHash)
            throw new InvalidDataException("Loaded memory readback differs from the source image.");

        string jobSha256 = RequiredString(rootJson.GetProperty("source"), "jobSha256");
        string jobPath = ResolveFile(root, "input.dub");
        if (Hash(File.ReadAllBytes(jobPath)) != jobSha256)
            throw new InvalidDataException("Fixture job hash mismatch.");

        var media = new List<MountedMedia>();
        var mounted = new HashSet<(string, int)>();
        foreach (JsonElement item in rootJson.GetProperty("media").EnumerateArray())
        {
            string format = RequiredString(item, "format");
            if (format != WordFormat)
                throw new InvalidDataException($"Unsupported media format: {format}");
            string file = RequiredString(item, "file");
            string kind = RequiredString(item, "kind");
            int unit = item.GetProperty("unit").GetInt32();
            if (!mounted.Add((kind, unit)))
                throw new InvalidDataException($"Duplicate media unit: {kind}/{unit}.");
            byte[] bytes = File.ReadAllBytes(ResolveFile(root, file));
            string actualHash = Hash(bytes);
            string expectedHash = RequiredString(item, "sha256");
            if (actualHash != expectedHash)
                throw new InvalidDataException($"Media hash mismatch for {file}: {actualHash} != {expectedHash}");
            long volumeId = item.GetProperty("volumeId").GetInt64();
            bool readOnly = RequiredBool(item, "readOnly");
            int mediaWords = item.GetProperty("words").GetInt32();
            if (bytes.Length != checked(mediaWords) * 6)
                throw new InvalidDataException($"Media word count mismatch for {file}.");
            media.Add(new MountedMedia(kind, unit, volumeId, readOnly, mediaWords,
                file, actualHash, new TapeImage(volumeId, bytes, readOnly)));
        }

        JsonElement cpu = rootJson.GetProperty("cpu").Clone();
        GateFixtureCpu cpuState = ParseCpu(cpu);
        return new GateFixture(root, loadKind, memory, memoryHash, jobSha256, cpu, cpuState, media);
    }
}
