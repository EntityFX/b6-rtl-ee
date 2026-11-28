using System.Security.Cryptography;
using System.Text.Json;

namespace EntityFX.Besm6.GateSim.Native;

/// <summary>
/// Data-only supervisor ABI contracts ported from chips/native_supervisor.py.
/// No guest instruction is executed here.  An extracted map is never
/// installable: dispatch requires separately supplied installed guest words,
/// and host callbacks are forbidden by construction.
/// </summary>
public static class SupervisorAbi
{
    public const int InternalVector = 0x140;
    public const int ExternalVector = 0x141;
    public const string GuestMapSchema = "besm6-monsys-guest-handler-map-v1";
    public const string ControlBitsAbsent = "absent-in-functional-memory-do-not-invent";
    public const string StatusExtracted = "extracted";
    public const string StatusBlocked = "blocked";
    public const string EntryExtracted = "extracted_not_installable";
    public const string EntryInstalled = "installed_guest_words";
    public const ulong Mask48 = ControlBits50.Mask48;

    public static int ExtracodeVector(int opcode)
    {
        if (opcode >= 0x28 && opcode <= 0x3F) return 0x140 + opcode;
        if (opcode == 0x80) return 0x170;
        if (opcode == 0x88) return 0x171;
        throw new UnsupportedVectorException($"opcode {opcode:#x} has no native vector");
    }

    public static int ExpectedReturnIJ(int vector) =>
        vector is InternalVector or ExternalVector ? 3 : 2;

    private static int CanonicalOpcode(int vector) => vector switch
    {
        0x170 => 0x80,
        0x171 => 0x88,
        _ => vector is >= 0x168 and <= 0x17F ? vector - 0x140 : -1,
    };

    public static SortedDictionary<int, GuestVectorEntry> LoadGuestMap(JsonElement root)
    {
        if (root.ValueKind != JsonValueKind.Object)
            throw new GuestMapRefusedException("guest map must be a data object");
        RequireString(root, "schema", GuestMapSchema);
        RequireBool(root, "verified", false);
        RequireBool(root, "installable", false);
        RequireString(root, "control_bits", ControlBitsAbsent);
        RequireString(root, "word_encoding", "hex48-lowercase");
        RequireString(root, "byte_format", "word48-be6");

        if (!root.TryGetProperty("status_vocab", out JsonElement vocab)
            || vocab.ValueKind != JsonValueKind.Array)
            throw new GuestMapRefusedException("unsupported guest map status vocabulary");
        var vocabSet = vocab.EnumerateArray()
            .Select(item => item.ValueKind == JsonValueKind.String ? item.GetString() : null)
            .ToHashSet(StringComparer.Ordinal);
        if (vocabSet.Count != 2 || !vocabSet.Contains(StatusExtracted) || !vocabSet.Contains(StatusBlocked))
            throw new GuestMapRefusedException("unsupported guest map status vocabulary");

        if (!root.TryGetProperty("vectors", out JsonElement vectors)
            || vectors.ValueKind != JsonValueKind.Array)
            throw new GuestMapRefusedException("vectors must be an array");

        var staged = new Dictionary<int, GuestVectorEntry>();
        foreach (JsonElement row in vectors.EnumerateArray())
        {
            if (row.ValueKind != JsonValueKind.Object)
                throw new GuestMapRefusedException("vector record must be a data object");
            string status = RequireString(row, "status");
            if (status == StatusBlocked) continue;
            if (status != StatusExtracted)
                throw new GuestMapRefusedException($"unknown vector status: {status}");

            int vector = ParseJsonInt(GetRequired(row, "vector"), "vector");
            if (!(vector == InternalVector || vector == ExternalVector || vector is >= 0x168 and <= 0x17F))
                throw new GuestMapRefusedException($"vector outside supervisor map: {vector:#x}");

            int? opcode = null;
            JsonElement opcodeElement = GetRequired(row, "opcode");
            if (opcodeElement.ValueKind != JsonValueKind.Null)
            {
                opcode = ParseJsonInt(opcodeElement, "opcode");
                if (ExtracodeVector(opcode.Value) != vector)
                    throw new GuestMapRefusedException("opcode/vector mismatch");
            }
            else if (vector is not (InternalVector or ExternalVector))
                throw new GuestMapRefusedException("extracted extracode row needs an opcode");

            int entry = ParseJsonInt(GetRequired(row, "entry"), "entry");
            if (entry != vector)
                throw new GuestMapRefusedException("entry must equal the supervisor vector");

            JsonElement wordsElement = GetRequired(row, "words");
            if (wordsElement.ValueKind != JsonValueKind.Array)
                throw new GuestMapRefusedException("words must be an array");
            var words = new List<ulong>();
            foreach (JsonElement word in wordsElement.EnumerateArray())
                words.Add(ParseWord48(word));
            string digest = RequireString(row, "sha256");
            if (DigestWords(words) != digest)
                throw new GuestMapRefusedException($"vector {vector:#x}: sha256 mismatch");

            int returnIj = ParseJsonInt(GetRequired(row, "return_ij"), "return_ij");
            if (returnIj != ExpectedReturnIJ(vector))
                throw new GuestMapRefusedException("return_ij must be the ABI selector");
            string evidence = RequireString(row, "evidence");
            if (string.IsNullOrWhiteSpace(evidence))
                throw new GuestMapRefusedException("evidence is required");

            var tapeOffsets = new List<int>();
            if (row.TryGetProperty("tape_offsets", out JsonElement offsets))
            {
                if (offsets.ValueKind != JsonValueKind.Array)
                    throw new GuestMapRefusedException("tape_offsets must be an array");
                foreach (JsonElement offset in offsets.EnumerateArray())
                    tapeOffsets.Add(ParseJsonInt(offset, "tape offset"));
            }
            int? dedupeKey = null;
            if (row.TryGetProperty("dedupe_key", out JsonElement dedupe)
                && dedupe.ValueKind != JsonValueKind.Null)
                dedupeKey = ParseJsonInt(dedupe, "dedupe_key");

            var candidate = new GuestVectorEntry(
                vector, opcode, entry, words.ToArray(), digest, returnIj,
                EntryExtracted, evidence, false, tapeOffsets.ToArray(),
                row.TryGetProperty("role_unverified", out JsonElement role) &&
                role.ValueKind == JsonValueKind.True, dedupeKey);

            if (!staged.TryGetValue(vector, out GuestVectorEntry? prior))
            {
                staged[vector] = candidate;
                continue;
            }
            if (!prior.Words.SequenceEqual(candidate.Words) || prior.Sha256 != candidate.Sha256)
                throw new GuestMapRefusedException($"conflicting duplicate rows for {vector:#x}");
            int preferred = CanonicalOpcode(vector);
            if (candidate.Opcode == preferred && prior.Opcode != preferred)
                staged[vector] = candidate;
        }
        return new SortedDictionary<int, GuestVectorEntry>(staged);
    }

    /// <summary>
    /// Permission record for machine.fetch.  An extracted map is refused: only
    /// entries explicitly marked installed may be dispatched, and even then no
    /// host callback or guest executor is attached by this adapter.
    /// </summary>
    public static GuestDispatch PrepareInstalledDispatch(
        int vector, IReadOnlyDictionary<int, GuestVectorEntry>? guestMap)
    {
        if (guestMap is null)
            throw new GuestVectorUnavailableException("no guest map was supplied");
        if (!guestMap.TryGetValue(vector, out GuestVectorEntry? entry))
            throw new GuestVectorUnavailableException($"no guest map entry for vector {vector:#x}");
        if (entry.Status != EntryInstalled || !entry.GuestWordsInstalled)
            throw new GuestVectorUnavailableException(
                $"vector {vector:#x} has status {entry.Status}; guest words are not installed");
        if (entry.Vector != vector || entry.Entry != vector)
            throw new GuestMapRefusedException("guest entry must equal the vector");
        if (vector is InternalVector or ExternalVector)
        {
            if (entry.Opcode is not (null or 0))
                throw new GuestMapRefusedException("interrupt vector has no opcode");
        }
        else
        {
            if (entry.Opcode is null || ExtracodeVector(entry.Opcode.Value) != vector)
                throw new GuestMapRefusedException("opcode/vector mismatch");
        }
        if (DigestWords(entry.Words) != entry.Sha256)
            throw new GuestMapRefusedException($"installed vector {vector:#x}: sha256 mismatch");
        if (entry.ReturnIj != ExpectedReturnIJ(vector))
            throw new GuestMapRefusedException("return_ij is not the ABI selector");
        if (string.IsNullOrWhiteSpace(entry.Evidence))
            throw new GuestMapRefusedException("guest entry needs evidence");
        return new GuestDispatch(vector, entry);
    }

    public static string DigestWords(IEnumerable<ulong> words)
    {
        Span<byte> bytes = stackalloc byte[6];
        using var stream = new MemoryStream();
        foreach (ulong word in words)
        {
            if (word > Mask48)
                throw new GuestMapRefusedException("word48 exceeds 48 bits");
            ulong value = word;
            for (int index = 5; index >= 0; index--)
            {
                bytes[index] = (byte)(value & 0xFF);
                value >>= 8;
            }
            stream.Write(bytes);
        }
        return Convert.ToHexString(SHA256.HashData(stream.ToArray())).ToLowerInvariant();
    }

    private static ulong ParseWord48(JsonElement element)
    {
        if (element.ValueKind != JsonValueKind.String)
            throw new GuestMapRefusedException("bad word48 value");
        string text = element.GetString() ?? "";
        if (text.Length != 12 || text.Any(ch => !"0123456789abcdef".Contains(ch)))
            throw new GuestMapRefusedException($"bad word48 value: {text}");
        return ulong.Parse(text, System.Globalization.NumberStyles.HexNumber);
    }

    private static JsonElement GetRequired(JsonElement row, string name) =>
        row.TryGetProperty(name, out JsonElement value)
            ? value : throw new GuestMapRefusedException($"missing {name}");

    private static string RequireString(JsonElement row, string name, string? expected = null)
    {
        JsonElement value = GetRequired(row, name);
        if (value.ValueKind != JsonValueKind.String)
            throw new GuestMapRefusedException($"{name} must be a string");
        string text = value.GetString() ?? "";
        if (expected is not null && text != expected)
            throw new GuestMapRefusedException($"bad {name}: {text}");
        return text;
    }

    private static void RequireBool(JsonElement row, string name, bool expected)
    {
        JsonElement value = GetRequired(row, name);
        if (value.ValueKind != (expected ? JsonValueKind.True : JsonValueKind.False))
            throw new GuestMapRefusedException($"{name} must be {expected.ToString().ToLowerInvariant()}");
    }

    private static int ParseJsonInt(JsonElement element, string name)
    {
        if (element.ValueKind == JsonValueKind.Number && element.TryGetInt64(out long number)
            && number is >= int.MinValue and <= int.MaxValue)
            return (int)number;
        if (element.ValueKind != JsonValueKind.String)
            throw new GuestMapRefusedException($"bad {name}: {element}");
        string text = element.GetString() ?? "";
        try
        {
            if (text.StartsWith("0x", StringComparison.OrdinalIgnoreCase))
                return Convert.ToInt32(text[2..], 16);
            if (text.StartsWith("0o", StringComparison.OrdinalIgnoreCase))
                return Convert.ToInt32(text[2..], 8);
            if (text.StartsWith("0b", StringComparison.OrdinalIgnoreCase))
                return Convert.ToInt32(text[2..], 2);
            return int.Parse(text);
        }
        catch (Exception error) when (error is FormatException or OverflowException)
        {
            throw new GuestMapRefusedException($"bad {name}: {text}");
        }
    }
}

public class GuestMapRefusedException : Exception
{
    public GuestMapRefusedException(string message) : base(message) { }
}

public sealed class GuestVectorUnavailableException : GuestMapRefusedException
{
    public GuestVectorUnavailableException(string message) : base(message) { }
}

public sealed class UnsupportedVectorException : Exception
{
    public UnsupportedVectorException(string message) : base(message) { }
}

public sealed record GuestVectorEntry(
    int Vector,
    int? Opcode,
    int Entry,
    IReadOnlyList<ulong> Words,
    string Sha256,
    int ReturnIj,
    string Status,
    string Evidence,
    bool GuestWordsInstalled,
    IReadOnlyList<int> TapeOffsets,
    bool RoleUnverified,
    int? DedupeKey);

public sealed record GuestDispatch(
    int Vector,
    GuestVectorEntry Entry,
    string Executor = "machine.fetch",
    bool HostCallback = false);
