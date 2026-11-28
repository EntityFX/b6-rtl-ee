using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using EntityFX.Besm6.GateSim.Native;

namespace EntityFX.Besm6.GateSim.Host;

/// <summary>
/// Native, host-free execution of an already-loaded CSharpBridge fixture.
/// One Step() is one half-step of chips/machine_core.py.  The fixture supplies
/// the compiled guest image, initial CPU registers and mounted media; this class
/// performs no loading, Fortran compilation or guest math.  Every completed
/// step can be traced in the exact JSON shape emitted by tools/CSharpBridge.
/// This is an explicitly opted-in diagnostic contour, not a hardware boot.
/// </summary>
public sealed class NativeMachine
{
    private const ulong Mask48 = 0xFFFF_FFFF_FFFFUL;
    private const int Mask15 = 0x7FFF;

    private static readonly JsonSerializerOptions CheckpointJson = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        WriteIndented = true,
    };

    private static readonly JsonSerializerOptions FinalJson = new()
    {
        WriteIndented = true,
    };

    private readonly GateFixture _fixture;
    private readonly Memory48 _memory;
    private readonly NativeIo _io;
    private readonly NativeStoreBuffer _brz;
    private readonly NativeCpuState _cpu;

    private bool _halted;
    private bool _finalized;
    private bool _memoryDirty;
    private string? _memoryHashCache;
    private int _completedSteps;
    private string? _fault;
    private string? _lastInstruction;

    public NativeMachine(GateFixture fixture)
    {
        ArgumentNullException.ThrowIfNull(fixture);
        _fixture = fixture;
        _memory = fixture.Memory;
        _brz = new NativeStoreBuffer();

        JsonElement cpuJson = fixture.Cpu;
        ulong[] registers = new ulong[16];
        if (cpuJson.TryGetProperty("m", out JsonElement mJson)
            && mJson.ValueKind == JsonValueKind.Array)
        {
            int count = Math.Min(16, mJson.GetArrayLength());
            for (int index = 0; index < count; index++)
                registers[index] = mJson[index].GetUInt64() & Mask15;
        }
        registers[0] = 0; // M0 is wiring; aliases never add storage.

        _cpu = new NativeCpuState
        {
            A = GetUInt64(cpuJson, "a") & Mask48,
            Y = GetUInt64(cpuJson, "y") & Mask48,
            R = GetUInt64(cpuJson, "r") & 0x3F,
            C = GetUInt64(cpuJson, "c") & Mask48,
            ApplyC = GetBool(cpuJson, "applyC"),
            M = registers,
            K = GetInt(cpuJson, "k") & Mask15,
            Half = GetBool(cpuJson, "rightHalf"),
        };
        _io = new NativeIo(fixture);
        _io.Attach(_cpu);
    }

    /// <summary>True after STOP, *74, or an explicit fault at the ISA/service boundary.</summary>
    public bool Halted => _halted || _io.HaltRequested;

    /// <summary>Extracodes with no native handler; unsupported services never report success.</summary>
    public IReadOnlyList<string> Unhandled => _io.Unhandled;

    /// <summary>First explicit ISA or service fault, or null.</summary>
    public string? Fault => _fault;

    /// <summary>Current instruction counter, for progress reporting only.</summary>
    public int CpuK => _cpu.K & Mask15;

    /// <summary>
    /// Execute exactly one fetched half-word.  K/H motion, BRZ publication and
    /// the raw-memory extracode boundary follow chips/machine_core.py.
    /// </summary>
    public int Step()
    {
        if (Halted) return _completedSteps;
        _completedSteps++;
        try
        {
            NativeStepResult result = ExecuteCurrentHalf();
            int currentK = _cpu.K & Mask15;
            bool currentHalf = _cpu.Half;

            if (result.Halted)
            {
                FlushBrz();
                _halted = true;
                // C# advances the half before dispatch.  STOP stops on the
                // advanced half; a long *74 stops at K+1, half=0.
                if (result.LongInstruction) Branch((currentK + 1) & Mask15);
                else Advance(currentHalf);
            }
            else if (result.Jump is int jump)
            {
                Branch(jump);
            }
            else if (result.LongInstruction)
            {
                Branch((currentK + 1) & Mask15);
            }
            else
            {
                Advance(currentHalf);
            }
        }
        catch (Exception error)
        {
            _fault = $"step {_completedSteps} K={Convert.ToString(_cpu.K & Mask15, 8)} "
                + $"H={(int)(_cpu.Half ? 1 : 0)} {_lastInstruction}: {error.Message}";
            _halted = true;
            try
            {
                FlushBrz();
            }
            catch
            {
                // The original fault remains the diagnostic.
            }
        }
        return _completedSteps;
    }

    public string CpuSnapshotJson() => JsonSerializer.Serialize(CpuObject(), CheckpointJson);

    /// <summary>
    /// Physical memory hash with accepted BRZ values overlaid, matching the
    /// IHostMemory observation used by the CSharpBridge checkpoint exporter.
    /// </summary>
    public string MemorySha256()
    {
        if (_memoryHashCache is null || _memoryDirty || _io.ConsumeMemoryDirty())
        {
            byte[] bytes = _memory.ToBytes();
            foreach ((int address, ulong value) in _brz.Overlay())
            {
                int offset = (address & Mask15) * 6;
                ulong word = value & Mask48;
                for (int index = 0; index < 6; index++)
                    bytes[offset + index] = (byte)(word >> (40 - 8 * index));
            }
            _memoryHashCache = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
            _memoryDirty = false;
        }
        return _memoryHashCache;
    }

    public string OutputSha256() =>
        Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(_io.OutputText)))
            .ToLowerInvariant();

    /// <summary>C# StringBuilder.Length counts UTF-16 chars; the comparer ignores this field.</summary>
    public int OutputLength => _io.OutputText.Length;

    public IReadOnlyDictionary<int, string> DrumHashes() => _io.DrumHashes();

    public string Disk24Sha256() => _io.Disk24Sha256();

    /// <summary>Append one CSharpBridge-format checkpoint object to the writer.</summary>
    public void WriteCheckpoint(TextWriter writer, int completedSteps)
    {
        ArgumentNullException.ThrowIfNull(writer);
        object record = new
        {
            step = completedSteps,
            k = _cpu.K & Mask15,
            word = _memory.Read((uint)(_cpu.K & Mask15)) & Mask48,
            cpu = CpuObject(),
            memorySha256 = MemorySha256(),
            outputSha256 = OutputSha256(),
            outputLength = OutputLength,
        };
        writer.WriteLine(JsonSerializer.Serialize(record, CheckpointJson));
    }

    /// <summary>Flush the printer buffer once and write the final comparison JSON.</summary>
    public void WriteFinalState(TextWriter writer)
    {
        ArgumentNullException.ThrowIfNull(writer);
        if (!_finalized)
        {
            _finalized = true;
            _io.Finish();
        }
        object record = new
        {
            steps = _completedSteps,
            halted = Halted,
            fault = _fault,
            unhandled = _io.Unhandled.ToArray(),
            cpu = CpuObject(),
            output_sha256 = OutputSha256(),
            memory_sha256 = MemorySha256(),
            drums = DrumHashes().ToDictionary(item => item.Key.ToString(), item => item.Value),
            disk24_sha256 = Disk24Sha256(),
        };
        writer.WriteLine(JsonSerializer.Serialize(record, FinalJson));
    }

    private object CpuObject() => new
    {
        k = _cpu.K & Mask15,
        a = _cpu.A & Mask48,
        y = _cpu.Y & Mask48,
        r = _cpu.R & 0x3F,
        c = _cpu.C & Mask48,
        applyC = _cpu.ApplyC,
        rightHalf = _cpu.Half,
        m = Enumerable.Range(0, 16).Select(index => _cpu.M[index] & Mask15).ToArray(),
    };

    /// <summary>Execute the half at K/H and return the ISA outcome.</summary>
    private NativeStepResult ExecuteCurrentHalf()
    {
        ulong word = _memory.Read((uint)(_cpu.K & Mask15)) & Mask48;
        int half = (int)((_cpu.Half ? word : word >> 24) & 0xFFFFFF);
        DecodedHalf decoded = NativeIsa.Decode(half);
        _lastInstruction = $"{decoded.Name} {Convert.ToString(half, 8)}";
        if (decoded.Name.StartsWith('*') && !HasNativeHandler(decoded.Name))
            _io.RefuseUnsupported(decoded.Name, "no native service handler");

        return NativeIsa.ExecuteHalf(_cpu, half, ReadOperand, WriteOperand,
            (name, eff, cpu) =>
            {
                // Hosted services read raw guest RAM, so accepted BRZ stores
                // must be published at this explicit boundary first.
                FlushBrz();
                return _io.Handle(name, eff, cpu);
            });
    }

    private static bool HasNativeHandler(string name)
    {
        string code = name.StartsWith('*') ? name[1..] : name;
        return code is "20" or "21" or "50" or "51" or "52" or "53" or "54"
            or "55" or "56" or "57" or "60" or "61" or "62" or "63" or "64"
            or "65" or "66" or "67" or "70" or "71" or "72" or "73" or "74"
            or "75" or "76" or "77";
    }

    private void Advance(bool half)
    {
        if (!half) _cpu.Half = true;
        else
        {
            _cpu.Half = false;
            _cpu.K = (_cpu.K + 1) & Mask15;
        }
    }

    private void Branch(int address)
    {
        _cpu.K = address & Mask15;
        _cpu.Half = false;
    }

    /// <summary>Operand path: address zero is the zero operand; BRZ hits precede RAM.</summary>
    private ulong ReadOperand(int address)
    {
        address &= Mask15;
        if (address == 0) return 0;
        ulong? buffered = _brz.Read(address);
        if (buffered.HasValue) return buffered.Value & Mask48;
        return _memory.Read((uint)address) & Mask48;
    }

    /// <summary>Accepted stores live in BRZ; a full buffer publishes its oldest entry.</summary>
    private void WriteOperand(int address, ulong value)
    {
        address &= Mask15;
        if (address == 0) return;
        if (!_brz.Enqueue(address, value))
        {
            if (!_brz.FlushOldest(_memory))
                throw new InvalidOperationException("BRZ could not make room for a store");
            if (!_brz.Enqueue(address, value))
                throw new InvalidOperationException("BRZ did not accept a store after flush");
        }
        _memoryDirty = true;
    }

    private void FlushBrz()
    {
        if (_brz.Count == 0) return;
        _brz.FlushAll(_memory);
        _memoryDirty = true;
    }

    private static ulong GetUInt64(JsonElement element, string name) =>
        element.TryGetProperty(name, out JsonElement value)
            ? value.GetUInt64()
            : throw new InvalidDataException($"Fixture CPU has no '{name}' field.");

    private static int GetInt(JsonElement element, string name) =>
        element.TryGetProperty(name, out JsonElement value)
            ? value.GetInt32()
            : throw new InvalidDataException($"Fixture CPU has no '{name}' field.");

    private static bool GetBool(JsonElement element, string name) =>
        element.TryGetProperty(name, out JsonElement value) && value.ValueKind == JsonValueKind.True;
}
