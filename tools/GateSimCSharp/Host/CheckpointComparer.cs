using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace EntityFX.Besm6.GateSim.Host;

/// <summary>
/// Differential comparison against CSharpBridge reference artifacts.  Only a
/// complete CPU/word/checkpoint/output/memory/media match may set verified.
/// `outputLength` is deliberately excluded: C# StringBuilder.Length counts
/// UTF-16 chars while Python records UTF-8 bytes; content is covered by hash.
/// </summary>
public static class CheckpointComparer
{
    public static CheckpointComparison CompareCheckpoints(string observedPath, string referencePath)
    {
        Dictionary<int, JsonElement> observed = ReadByStep(observedPath);
        Dictionary<int, JsonElement> reference = ReadByStep(referencePath);
        int[] common = observed.Keys.Intersect(reference.Keys).OrderBy(step => step).ToArray();
        var mismatches = new List<string>();
        foreach (int step in common)
        {
            foreach (string field in new[]
            {
                "k", "word", "cpu.k", "cpu.a", "cpu.y", "cpu.r", "cpu.c",
                "cpu.applyC", "cpu.rightHalf", "cpu.m",
                "memorySha256", "outputSha256",
            })
            {
                JsonElement left = Select(observed[step], field);
                JsonElement right = Select(reference[step], field);
                if (Canonical(left) != Canonical(right))
                    mismatches.Add($"step {step}: {field}: observed={Canonical(left)} reference={Canonical(right)}");
            }
        }
        return new CheckpointComparison(
            observed.Count, reference.Count, common.Length, mismatches.ToArray(),
            observed.Keys.Except(reference.Keys).OrderBy(x => x).Take(8).ToArray(),
            reference.Keys.Except(observed.Keys).OrderBy(x => x).Take(8).ToArray());
    }

    public static FinalComparison CompareFinal(
        string observedPath, string referencePath, GateFixture? fixture = null)
    {
        using JsonDocument observedDocument = JsonDocument.Parse(ReadAllShared(observedPath));
        using JsonDocument referenceDocument = JsonDocument.Parse(ReadAllShared(referencePath));
        JsonElement observed = observedDocument.RootElement;
        JsonElement reference = referenceDocument.RootElement;
        var mismatches = new List<string>();

        CompareFlag(mismatches, "result.success", reference, "success", true);
        CompareFlag(mismatches, "result.stopped", reference, "stopped", true);
        CompareFlag(mismatches, "result.limitExceeded", reference, "limitExceeded", false);
        CompareFlag(mismatches, "halted", observed, "halted", true);
        if (observed.TryGetProperty("unhandled", out JsonElement unhandled)
            && unhandled.ValueKind == JsonValueKind.Array && unhandled.GetArrayLength() != 0)
            mismatches.Add($"unhandled: {unhandled.GetArrayLength()} entries");

        foreach (string field in new[]
        {
            "k", "a", "y", "r", "c", "applyC", "rightHalf", "m",
        })
        {
            JsonElement observedCpu = GetRequired(observed, "cpu");
            JsonElement referenceCpu = GetRequired(reference, "cpu");
            if (Canonical(GetRequired(observedCpu, field)) != Canonical(GetRequired(referenceCpu, field)))
                mismatches.Add($"cpu.{field}: observed={Canonical(GetRequired(observedCpu, field))} "
                    + $"reference={Canonical(GetRequired(referenceCpu, field))}");
        }

        string outputHash = Convert.ToHexString(
            SHA256.HashData(Encoding.UTF8.GetBytes(GetRequired(reference, "output").GetString() ?? "")))
            .ToLowerInvariant();
        CompareText(mismatches, "memory_sha256", observed, "memory_sha256",
            GetRequired(GetRequired(reference, "memory"), "sha256").GetString() ?? "");
        CompareText(mismatches, "output_sha256", observed, "output_sha256", outputHash);

        var finalMedia = new Dictionary<(string Kind, int Unit), string>();
        foreach (JsonElement item in GetRequired(reference, "finalMedia").EnumerateArray())
        {
            string kind = GetRequired(item, "kind").GetString() ?? "";
            int unit = GetRequired(item, "unit").GetInt32();
            finalMedia[(kind, unit)] = GetRequired(item, "sha256").GetString() ?? "";
        }
        JsonElement drums = GetRequired(observed, "drums");
        foreach (JsonProperty drum in drums.EnumerateObject())
        {
            int unit = int.Parse(drum.Name);
            string expected = finalMedia.TryGetValue(("Drum", unit), out string? hash) ? hash : "<absent>";
            if (drum.Value.GetString() != expected)
                mismatches.Add($"drum {unit}: observed={drum.Value.GetString()} reference={expected}");
        }
        // C# exports only media that changed.  An unchanged disk is verified
        // against the fixture hash, not against a missing reference entry.
        string? diskExpected = finalMedia.TryGetValue(("Disk", 24), out string? diskHash)
            ? diskHash
            : fixture?.Media.FirstOrDefault(item => item.Kind == "Disk" && item.Unit == 24)?.Sha256;
        if (diskExpected is null)
            mismatches.Add("disk24_sha256: no reference or fixture hash is available");
        else
            CompareText(mismatches, "disk24_sha256", observed, "disk24_sha256", diskExpected);

        return new FinalComparison(mismatches.ToArray(), mismatches.Count == 0);
    }

    private static void CompareFlag(List<string> mismatches, string label,
        JsonElement element, string property, bool expected)
    {
        JsonElement source = label.StartsWith("result.") ? GetRequired(element, "result") : element;
        JsonElement actual = GetRequired(source, property);
        if (actual.ValueKind != (expected ? JsonValueKind.True : JsonValueKind.False))
            mismatches.Add($"{label}: expected {expected.ToString().ToLowerInvariant()}");
    }

    private static void CompareText(List<string> mismatches, string property,
        JsonElement observed, string observedProperty, string expected)
    {
        string actual = observed.TryGetProperty(observedProperty, out JsonElement value)
            && value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : "<absent>";
        if (actual != expected)
            mismatches.Add($"{property}: observed={actual} reference={expected}");
    }

    private static Dictionary<int, JsonElement> ReadByStep(string path)
    {
        var result = new Dictionary<int, JsonElement>();
        foreach (JsonElement element in ReadConcatenated(path))
            result[GetRequired(element, "step").GetInt32()] = element.Clone();
        return result;
    }

    private static byte[] ReadAllShared(string path)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
        using var memory = new MemoryStream();
        stream.CopyTo(memory);
        return memory.ToArray();
    }

    /// <summary>
    /// CSharpBridge writes pretty-printed JSON objects back to back without a
    /// wrapper array.  Split on top-level braces while respecting strings.
    /// </summary>
    public static IReadOnlyList<JsonElement> ReadConcatenated(string path)
    {
        byte[] bytes = ReadAllShared(path);
        var records = new List<JsonElement>();
        int depth = 0;
        int start = -1;
        bool inString = false;
        bool escape = false;
        for (int index = 0; index < bytes.Length; index++)
        {
            byte value = bytes[index];
            if (inString)
            {
                if (escape) escape = false;
                else if (value == (byte)'\\') escape = true;
                else if (value == (byte)'"') inString = false;
                continue;
            }
            if (value == (byte)'"') inString = true;
            else if (value == (byte)'{')
            {
                if (depth == 0) start = index;
                depth++;
            }
            else if (value == (byte)'}')
            {
                depth--;
                if (depth == 0 && start >= 0)
                {
                    using JsonDocument document = JsonDocument.Parse(
                        bytes.AsMemory(start, index - start + 1));
                    records.Add(document.RootElement.Clone());
                    start = -1;
                }
            }
        }
        if (depth != 0)
            throw new InvalidDataException($"Incomplete JSON object at end of {path}");
        return records;
    }

    private static JsonElement GetRequired(JsonElement element, string property)
    {
        if (element.ValueKind != JsonValueKind.Object || !element.TryGetProperty(property, out JsonElement value))
            throw new InvalidDataException($"JSON object has no property {property}");
        return value;
    }

    private static JsonElement Select(JsonElement element, string dotted)
    {
        JsonElement current = element;
        foreach (string part in dotted.Split('.'))
            current = GetRequired(current, part);
        return current;
    }

    private static string Canonical(JsonElement element)
    {
        var builder = new StringBuilder();
        AppendCanonical(builder, element);
        return builder.ToString();
    }

    private static void AppendCanonical(StringBuilder builder, JsonElement element)
    {
        switch (element.ValueKind)
        {
            case JsonValueKind.Object:
                builder.Append('{');
                foreach (JsonProperty property in element.EnumerateObject()
                    .OrderBy(item => item.Name, StringComparer.Ordinal))
                {
                    builder.Append('"').Append(property.Name).Append("\":");
                    AppendCanonical(builder, property.Value);
                    builder.Append(',');
                }
                builder.Append('}');
                break;
            case JsonValueKind.Array:
                builder.Append('[');
                foreach (JsonElement item in element.EnumerateArray())
                {
                    AppendCanonical(builder, item);
                    builder.Append(',');
                }
                builder.Append(']');
                break;
            case JsonValueKind.String:
                builder.Append('"').Append(element.GetString()).Append('"');
                break;
            default:
                builder.Append(element.GetRawText());
                break;
        }
    }
}

public sealed record CheckpointComparison(
    int ObservedRecords, int ReferenceRecords, int Compared,
    IReadOnlyList<string> Mismatches,
    IReadOnlyList<int> ObservedOnly, IReadOnlyList<int> ReferenceOnly)
{
    public bool Verified => Compared > 0 && Mismatches.Count == 0
        && ObservedOnly.Count == 0 && ReferenceOnly.Count == 0;
}

public sealed record FinalComparison(IReadOnlyList<string> Mismatches, bool Verified);
