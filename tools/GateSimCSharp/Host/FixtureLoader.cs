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
    IReadOnlyList<MountedMedia> Media);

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

/// <summary>Reads a fixture directory without executing any guest instruction.</summary>
public static class FixtureLoader
{
    private static string Hash(byte[] bytes) =>
        Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    public static GateFixture Load(string directory)
    {
        string root = Path.GetFullPath(directory);
        string manifestPath = Path.Combine(root, "fixture.json");
        if (!File.Exists(manifestPath))
            throw new FileNotFoundException("fixture.json is missing", manifestPath);

        using JsonDocument document = JsonDocument.Parse(File.ReadAllText(manifestPath));
        JsonElement rootJson = document.RootElement;
        string schema = rootJson.GetProperty("schema").GetString() ?? "";
        if (schema != "besm6-csharp-fixture-v1")
            throw new InvalidDataException($"Unsupported fixture schema: {schema}");
        if (rootJson.TryGetProperty("hardwareOsBootProven", out JsonElement boot) &&
            boot.ValueKind == JsonValueKind.True)
            throw new InvalidDataException("A C# fixture must not claim a proven hardware boot.");

        JsonElement memoryJson = rootJson.GetProperty("memory");
        string memoryFile = memoryJson.GetProperty("file").GetString() ?? "initial-memory.bin";
        uint words = memoryJson.GetProperty("words").GetUInt32();
        byte[] memoryBytes = File.ReadAllBytes(Path.Combine(root, memoryFile));
        string memoryHash = Hash(memoryBytes);
        string expectedMemoryHash = memoryJson.GetProperty("sha256").GetString() ?? "";
        if (memoryHash != expectedMemoryHash)
            throw new InvalidDataException($"Memory hash mismatch: {memoryHash} != {expectedMemoryHash}");
        Memory48 memory = Memory48.Load(memoryBytes, words);

        var media = new List<MountedMedia>();
        foreach (JsonElement item in rootJson.GetProperty("media").EnumerateArray())
        {
            string file = item.GetProperty("file").GetString()
                ?? throw new InvalidDataException("Media record has no file.");
            byte[] bytes = File.ReadAllBytes(Path.Combine(root, file));
            string actualHash = Hash(bytes);
            string expectedHash = item.GetProperty("sha256").GetString() ?? "";
            if (actualHash != expectedHash)
                throw new InvalidDataException($"Media hash mismatch for {file}: {actualHash} != {expectedHash}");
            string kind = item.GetProperty("kind").GetString() ?? "unknown";
            int unit = item.GetProperty("unit").GetInt32();
            long volumeId = item.GetProperty("volumeId").GetInt64();
            bool readOnly = item.GetProperty("readOnly").GetBoolean();
            int mediaWords = item.GetProperty("words").GetInt32();
            if (bytes.Length != mediaWords * 6)
                throw new InvalidDataException($"Media word count mismatch for {file}.");
            media.Add(new MountedMedia(kind, unit, volumeId, readOnly, mediaWords,
                file, actualHash, new TapeImage(volumeId, bytes, readOnly)));
        }

        string jobSha256 = rootJson.GetProperty("source")
            .GetProperty("jobSha256").GetString() ?? "";
        string loadKind = rootJson.GetProperty("loadKind").GetString() ?? "unknown";
        JsonElement cpu = rootJson.GetProperty("cpu").Clone();
        return new GateFixture(root, loadKind, memory, memoryHash, jobSha256, cpu, media);
    }
}
