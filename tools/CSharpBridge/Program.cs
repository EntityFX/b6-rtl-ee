using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Besm6.Architecture.Machine;
using Besm6.Architecture.State;
using Besm6.Runtime;
using Besm6.Runtime.Configuration;
using Besm6.Runtime.Loading;
using Besm6.Runtime.Machine;

// Export a LOAD-TIME fixture. Never claim this hosted bootstrap is a hardware OS boot.
// --native-hardware selects the reference's native hardware supervisor owner:
// MachineJobConfiguration/HardwareSupervisorDefaults.CreateMachine(Hardware)
// followed by DubnaLoader.LoadScript and MachineCore.RunInstructions.  The
// default remains the functional hosted reference.
var positional = new List<string>();
bool nativeHardware =
    string.Equals(Environment.GetEnvironmentVariable("BESM6_EXECUTION_MODEL"),
        "hardware", StringComparison.OrdinalIgnoreCase);
string? keysValue = null;
string? keysFile = null;
string keysEof = "throw";
for (int index = 0; index < args.Length; index++)
{
    switch (args[index])
    {
        case "--native-hardware":
            nativeHardware = true;
            break;
        case "--keys":
            keysValue = RequireOptionValue(args, ref index, "--keys");
            break;
        case "--keys-file":
            keysFile = RequireOptionValue(args, ref index, "--keys-file");
            break;
        case "--keys-eof":
            keysEof = RequireOptionValue(args, ref index, "--keys-eof");
            break;
        case "--machine-json":
            throw new ArgumentException(
                "--machine-json is not supported yet; native MONSYS mode loads the .dub job and repository tapes.");
        default:
            if (args[index].StartsWith("--", StringComparison.Ordinal))
                throw new ArgumentException($"Unknown CSharpBridge option: {args[index]}.");
            positional.Add(args[index]);
            break;
    }
}
if (positional.Count is < 3 or > 11)
{
    Console.Error.WriteLine("CSharpBridge <besm6.net directory> <job.dub> <new-output-directory> [reference-instruction-limit] [trace-file] [trace-start-step] [mem-watch-addresses-octal-comma] [trace-stride] [trace-hashes] [memory-dump-step] [memory-dump-file] [--native-hardware] [--keys <csv-or-string>] [--keys-file <path>] [--keys-eof <throw|eof>]");
    return 2;
}
if (keysEof is not ("throw" or "eof"))
    throw new ArgumentException("--keys-eof must be 'throw' (default refusal) or 'eof' (empty line).");
var scriptedKeys = new List<string>();
if (keysValue is not null)
    scriptedKeys.AddRange(SplitKeys(keysValue));
if (keysFile is not null)
{
    string fullKeysFile = Path.GetFullPath(keysFile);
    if (!File.Exists(fullKeysFile))
        throw new IOException($"Scripted keys file is missing: {fullKeysFile}");
    scriptedKeys.AddRange(File.ReadAllLines(fullKeysFile));
}
bool scriptedInputEnabled = keysValue is not null || keysFile is not null || keysEof != "throw";

// Parse --keys.  Comma separates input lines; "\," and "\\" escape a literal
// comma/backslash, and "\n"/"\r"/"\t" expand to control characters.  A value
// without commas is one line, so `--keys W` and `--keys W,A,S` both work.
static IEnumerable<string> SplitKeys(string text)
{
    if (text.Length == 0)
    {
        yield return string.Empty;
        yield break;
    }
    var element = new StringBuilder();
    bool sawSeparator = false;
    for (int i = 0; i < text.Length; i++)
    {
        char current = text[i];
        if (current == '\\' && i + 1 < text.Length)
        {
            char escaped = text[++i];
            element.Append(escaped switch
            {
                'n' => '\n', 'r' => '\r', 't' => '\t',
                '\\' => '\\', ',' => ',',
                _ => escaped,
            });
            continue;
        }
        if (current == ',')
        {
            sawSeparator = true;
            yield return element.ToString();
            element.Clear();
            continue;
        }
        element.Append(current);
    }
    if (sawSeparator || element.Length > 0)
        yield return element.ToString();
}

static string RequireOptionValue(string[] arguments, ref int index, string option)
{
    if (++index >= arguments.Length)
        throw new ArgumentException($"{option} requires a value.");
    return arguments[index];
}
string repo = Path.GetFullPath(positional[0]);
string jobPath = Path.GetFullPath(positional[1]);
string destination = Path.GetFullPath(positional[2]);
long steps = positional.Count >= 4 ? long.Parse(positional[3]) : 0;
string? tracePath = positional.Count >= 5 ? positional[4] : null;
long traceStart = positional.Count >= 6 ? long.Parse(positional[5]) : 1;
if (traceStart < 1) throw new ArgumentException("Trace start step must be positive.");
int[] memWatch = positional.Count >= 7
    ? positional[6].Split(',', StringSplitOptions.RemoveEmptyEntries)
        .Select(s => Convert.ToInt32(s, 8)).Distinct().ToArray()
    : Array.Empty<int>();
long traceStride = positional.Count >= 8 ? long.Parse(positional[7]) : 1;
bool traceHashes = positional.Count >= 9 && bool.Parse(positional[8]);
long memoryDumpStep = positional.Count >= 10 ? long.Parse(positional[9]) : 0;
string? memoryDumpFile = positional.Count >= 11 ? positional[10] : null;
if ((memoryDumpStep > 0) != (memoryDumpFile is not null))
    throw new ArgumentException("Memory dump step and file must be supplied together.");
if (steps < 0) throw new ArgumentException("Reference instruction limit cannot be negative.");
if (traceStride < 1) throw new ArgumentException("Trace stride must be positive.");
if (Directory.Exists(destination) || File.Exists(destination))
    throw new IOException("Use a new output directory; exports are never overwritten.");
if (!File.Exists(jobPath) || !Directory.Exists(Path.Combine(repo, "tapes")))
    throw new IOException("Job or C# repository tapes directory is missing.");

var job = JobParser.ParseFile(jobPath);
bool monsysBootOnly = Environment.GetEnvironmentVariable("BESM6_MONBOOT_ONLY") == "1";
string loadKind = monsysBootOnly ? "monsys-boot-only" : job.RawWords.Count > 0 ? "raw-program" :
    job.Execute == null && job.AssemProgram.Count > 0 ? "assembler-program" : "hosted-monsys-bootstrap";
var output = new StringBuilder();
MachineCore machine;
MachineJobConfiguration? nativeConfiguration = null;
if (nativeHardware)
{
    // This is the same native owner selected by:
    //   besm6 run <job.dub> --supervisor-hardware
    // HardwareSupervisorDefaults is a MachineJobConfiguration with explicit
    // timing; CreateMachine installs UseHardwareExecution before the loader
    // bootstraps the native supervisor.  MONSYS media are still prepared by
    // DubnaLoader's hosted storage service, so a MONSYS .dub currently reaches
    // the guest *70 vector without native disk 24/drum 17 media and cannot
    // complete; the reference itself has the same 2-instruction result.
    nativeConfiguration = HardwareSupervisorDefaults.Create(ExecutionSpeed.Max, steps);
    machine = nativeConfiguration.CreateMachine(MachineExecutionModel.Hardware);
}
else
    machine = new MachineCore();
foreach (int address in memWatch)
    if (address < 0 || address >= machine.Memory.Size)
        throw new ArgumentException($"Memory watch address {address} is outside memory.");
int scriptedKeysConsumed = 0;
var loader = new DubnaLoader(machine, Path.Combine(repo, "tapes"))
{
    UseWallClock = false,
    Output = text => output.Append(text),
    Input = scriptedInputEnabled
        ? _ =>
        {
            if (scriptedKeysConsumed < scriptedKeys.Count)
                return scriptedKeys[scriptedKeysConsumed++];
            if (keysEof == "eof")
                return string.Empty;
            throw new InvalidOperationException(
                "Scripted input is exhausted; interactive host input is not allowed in a reference fixture " +
                "(use --keys, --keys-file, or --keys-eof eof).");
        }
        : _ => throw new InvalidOperationException("Interactive host input is not allowed in a reference fixture."),
};
if (monsysBootOnly)
{
    // Match the zero-SRAM/zero-drum MONSYS RTL bench: no job is placed on
    // the drum. The job argument is retained only for the existing CLI shape.
    // A hardware supervisor needs its configured control flags after reset,
    // exactly as DubnaLoader.LoadScript restores them for the .dub path.
    ControlUnitStatus? hardwareControls = machine.ExecutionModel == MachineExecutionModel.Hardware
        ? machine.Cpu.Supervisor?.Status : null;
    machine.Reset();
    if (hardwareControls is { } controls && machine.Cpu.Supervisor is { } supervisor)
        supervisor.Status = controls;
    loader.BootMsDubna();
}
else
    loader.LoadScript(jobPath);
Directory.CreateDirectory(destination);
// Any local files created by a later reference run are confined to this export.
loader.HostFileDirectory = Path.Combine(destination, "host-files");
Directory.CreateDirectory(loader.HostFileDirectory);
var json = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase, WriteIndented = true };
string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
object CpuState() => new {
    k = machine.Cpu.K, a = machine.Cpu.A.Value, y = machine.Cpu.Y.Value,
    r = machine.Cpu.R, c = machine.Cpu.C, applyC = machine.Cpu.ApplyC,
    rightHalf = machine.Cpu.RightInstruction,
    m = Enumerable.Range(0, 16).Select(machine.Cpu.GetM).ToArray(),
};
byte[] MemoryBytes()
{
    byte[] bytes = new byte[checked((int)machine.Memory.Size * 6)];
    for (uint address = 0; address < machine.Memory.Size; address++)
    {
        ulong word = machine.Memory.Read(address).Value;
        for (int b = 0; b < 6; b++) bytes[checked((int)address * 6 + b)] = (byte)(word >> (40 - 8 * b));
    }
    return bytes;
}
object SaveMemory(string file)
{
    byte[] bytes = MemoryBytes();
    File.WriteAllBytes(Path.Combine(destination, file), bytes);
    return new { file, sha256 = Hash(bytes), words = machine.Memory.Size, format = "word48-be6" };
}
object SavePhysicalMemory(string file)
{
    var physical = machine.MappedMemory?.PhysicalMemory
        ?? throw new InvalidOperationException("Native physical memory is unavailable.");
    byte[] bytes = new byte[checked((int)physical.CapacityWords * 8)];
    for (uint address = 0; address < physical.CapacityWords; address++)
    {
        ulong raw = physical.ReadRaw(address).RawValue;
        for (int b = 0; b < 8; b++)
            bytes[checked((int)address * 8 + b)] = (byte)(raw >> (56 - 8 * b));
    }
    File.WriteAllBytes(Path.Combine(destination, file), bytes);
    return new { file, sha256 = Hash(bytes), words = physical.CapacityWords,
        format = "word50-be8", controlBits = "bits49-48-preserved" };
}
var initialState = CpuState();
var initialMemory = SaveMemory("initial-memory.bin");
object? initialPhysicalMemory = nativeHardware ? SavePhysicalMemory("initial-memory-raw50.bin") : null;
var media = new List<object>();
foreach (var mount in loader.StorageMounts)
{
    var image = loader.GetMountedImage(mount.Kind, mount.Unit)
        ?? throw new InvalidOperationException("Mounted image is not available.");
    string file = $"media-{mount.Kind.ToLowerInvariant()}-{mount.Unit}.bin";
    File.WriteAllBytes(Path.Combine(destination, file), image.Data);
    media.Add(new { mount.Kind, mount.Unit, mount.VolumeId, mount.ReadOnly, mount.Words,
        file, sha256 = Hash(image.Data), format = "word48-be6" });
}
File.Copy(jobPath, Path.Combine(destination, "input.dub"));
var manifest = new Dictionary<string, object?>
{
    ["schema"] = "besm6-csharp-fixture-v1",
    ["loadKind"] = loadKind,
    ["source"] = new { job = jobPath, jobSha256 = Hash(File.ReadAllBytes(jobPath)),
        runtimeSha256 = Hash(File.ReadAllBytes(typeof(MachineCore).Assembly.Location)),
        processorSha256 = Hash(File.ReadAllBytes(machine.Cpu.GetType().Assembly.Location)) },
    ["memory"] = initialMemory,
    ["cpu"] = initialState,
    ["media"] = media,
    ["physicalControlBits"] = nativeHardware
        ? "bits49-48-preserved-in-initial-memory-raw50"
        : "absent-in-functional-memory-do-not-invent",
    ["execution"] = "not-executed",
    ["hardwareOsBootProven"] = false,
};
if (nativeHardware)
{
    var physical = machine.MappedMemory!.PhysicalMemory;
    // MachineCore initializes mapped physical storage with zero data,
    // MemoryWord50.Form(Word48.Zero, invertLeft: true, invertRight: true),
    // which is raw 0x2000000000000.  Omit only that exact constructor default;
    // every word that differs is exported with its full 50-bit value.
    const ulong defaultPhysicalWord = 1UL << 49;
    var memoryWords = new List<MachineImageWord>();
    for (uint address = 0; address < physical.CapacityWords; address++)
    {
        ulong raw = physical.ReadRaw(address).RawValue;
        if (raw != defaultPhysicalWord)
            memoryWords.Add(new MachineImageWord { Address = address, Raw50 = raw });
    }
    nativeConfiguration!.EntryAddress = machine.Cpu.K;
    nativeConfiguration.ControlFlags = machine.Cpu.Supervisor is { } nativeSupervisor
        ? (uint)nativeSupervisor.Status.Flags : 0u;
    nativeConfiguration.InstructionLimit = steps;
    nativeConfiguration.MemoryWords = memoryWords;
    File.WriteAllText(Path.Combine(destination, "machine.json"),
        JsonSerializer.Serialize(nativeConfiguration, json));
    manifest["executionModel"] = "hardware";
    manifest["nativeHardware"] = true;
    manifest["machineJson"] = "machine.json";
    manifest["machineJsonNonZeroWords"] = memoryWords.Count;
    manifest["physicalMemory"] = initialPhysicalMemory;
    manifest["nativeFixtureScope"] =
        "load-time post-bootstrap machine image; the .dub job and repository tapes remain required, " +
        "and this is not a standalone MONSYS disk/drum fixture";
}
File.WriteAllText(Path.Combine(destination, "fixture.json"), JsonSerializer.Serialize(manifest, json));
if (steps > 0)
{
    if (nativeHardware)
    {
        var consoleEvents = new List<(int Unit, byte Value)>();
        var serialEvents = new List<(int Unit, byte Value)>();
        var printerEvents = new List<object>();
        machine.SupervisorIo!.ConsoleOutput += (unit, value) => consoleEvents.Add((unit, value));
        machine.SupervisorIo.SerialOutput += (unit, value) => serialEvents.Add((unit, value));
        machine.SupervisorIo.PrinterOutput += (unit, rows) => printerEvents.Add(new
        {
            unit,
            rows = rows.Select(row => row.Select(value => (int)value).ToArray()).ToArray(),
        });

        StreamWriter? nativeTrace = null;
        StreamWriter? nativeMemTrace = null;
        StreamWriter? nativeTypedTrace = null;
        Dictionary<int, ulong> nativeLastWatched = new();
        long nativeSeen = 0;
        string? nativeTypedTracePath = Environment.GetEnvironmentVariable("BESM6_TYPED_TRACE");
        long nativeTypedTraceFrom = long.TryParse(
            Environment.GetEnvironmentVariable("BESM6_TYPED_TRACE_FROM"),
            out long nativeParsedFrom) ? nativeParsedFrom : 0;
        string? nativeTypedOpcodeFilter = Environment.GetEnvironmentVariable("BESM6_TYPED_OPCODE");
        int nativeTypedOpcodeNumber = int.TryParse(nativeTypedOpcodeFilter, out int nativeParsedOpcode)
            ? nativeParsedOpcode : -1;
        object Snap(ProcessorSnapshot snapshot) => new
        {
            k = snapshot.K, rightHalf = snapshot.IsRightHalf,
            a = snapshot.A.Value, y = snapshot.Y.Value,
            r = snapshot.R, c = snapshot.C, applyC = snapshot.ApplyC,
            effectiveAddress = snapshot.EffectiveAddress,
            m = snapshot.M.ToArray(),
        };
        Action<InstructionTraceRecord>? typedSink = null;
        if (!string.IsNullOrWhiteSpace(nativeTypedTracePath))
        {
            nativeTypedTrace = new StreamWriter(nativeTypedTracePath, false, new UTF8Encoding(false));
            typedSink = record =>
            {
                if (record.Sequence < (ulong)nativeTypedTraceFrom)
                    return;
                string opcodeName = record.Instruction.Opcode.ToString();
                if (Environment.GetEnvironmentVariable("BESM6_DEBUG_TRACE") == "1" &&
                    opcodeName != "55" && opcodeName != "60")
                    return;
                if (nativeTypedOpcodeNumber >= 0)
                {
                    if ((int)record.Instruction.Opcode != nativeTypedOpcodeNumber)
                        return;
                }
                else if (!string.IsNullOrWhiteSpace(nativeTypedOpcodeFilter) &&
                         !string.Equals(opcodeName, nativeTypedOpcodeFilter,
                             StringComparison.OrdinalIgnoreCase))
                {
                    return;
                }
                nativeTypedTrace.WriteLine(JsonSerializer.Serialize(new
                {
                    sequence = record.Sequence,
                    rawInstruction = record.RawInstruction,
                    opcode = record.Instruction.Opcode.ToString(),
                    address = record.Instruction.Address,
                    register = record.Instruction.Register,
                    outputLength = output.Length,
                    consoleByteCount = consoleEvents.Count,
                    before = Snap(record.Before),
                    after = Snap(record.After),
                }, json));
            };
        }
        Action<InstructionTraceRecord>? stepSink = null;
        if (tracePath is not null)
        {
            nativeTrace = new StreamWriter(tracePath, false, new UTF8Encoding(false));
            if (memWatch.Length > 0)
            {
                nativeMemTrace = new StreamWriter(tracePath + ".mem", false, new UTF8Encoding(false));
                foreach (int address in memWatch)
                    nativeLastWatched[address] = machine.Memory.Read((uint)address).Value;
            }
            stepSink = record =>
            {
                long step = ++nativeSeen;
                long k = record.After.K;
                ulong word = machine.Memory.Read(record.After.K).Value;
                if (step == memoryDumpStep && memoryDumpFile is not null)
                    File.WriteAllBytes(Path.Combine(destination, memoryDumpFile), MemoryBytes());
                if (nativeMemTrace is not null)
                {
                    foreach (int address in memWatch)
                    {
                        ulong value = machine.Memory.Read((uint)address).Value;
                        if (nativeLastWatched[address] != value)
                        {
                            nativeLastWatched[address] = value;
                            nativeMemTrace.WriteLine(JsonSerializer.Serialize(
                                new { step, address, value }, json));
                        }
                    }
                }
                if (step >= traceStart && (step - traceStart) % traceStride == 0)
                {
                    object recordOut = traceHashes
                        ? new {
                            step, k, word, cpu = CpuState(),
                            memorySha256 = Hash(MemoryBytes()),
                            outputSha256 = Hash(Encoding.UTF8.GetBytes(output.ToString())),
                            outputLength = output.Length,
                        }
                        : new { step, k, word, cpu = CpuState() };
                    nativeTrace.WriteLine(JsonSerializer.Serialize(recordOut, json));
                }
            };
        }
        if (typedSink is not null || stepSink is not null)
        {
            machine.Cpu.InstructionTrace = record =>
            {
                typedSink?.Invoke(record);
                stepSink?.Invoke(record);
            };
        }

        var nativeRun = machine.RunInstructions(steps, ExecutionSpeed.Max, collectStatistics: true);
        nativeTrace?.Flush();
        nativeTrace?.Dispose();
        nativeMemTrace?.Flush();
        nativeMemTrace?.Dispose();
        nativeTypedTrace?.Flush();
        nativeTypedTrace?.Dispose();

        byte[] consoleBytes = consoleEvents.Select(entry => entry.Value).ToArray();
        byte[] serialBytes = serialEvents.Select(entry => entry.Value).ToArray();
        File.WriteAllBytes(Path.Combine(destination, "console.bin"), consoleBytes);
        File.WriteAllBytes(Path.Combine(destination, "serial.bin"), serialBytes);
        var nativeFinalMedia = new List<object>();
        foreach (var mount in loader.StorageMounts)
        {
            var image = loader.GetMountedImage(mount.Kind, mount.Unit)
                ?? throw new InvalidOperationException("Final mounted image is not available.");
            string file = $"final-media-{mount.Kind.ToLowerInvariant()}-{mount.Unit}.bin";
            File.WriteAllBytes(Path.Combine(destination, file), image.Data);
            nativeFinalMedia.Add(new { mount.Kind, mount.Unit, mount.VolumeId, file,
                sha256 = Hash(image.Data), words = image.NumWords });
        }
        var nativeReference = new Dictionary<string, object?>
        {
            ["mode"] = "csharp-native-hardware-reference",
            ["executionModel"] = machine.ExecutionModel.ToString().ToLowerInvariant(),
            ["loadKind"] = loadKind,
            ["speed"] = "max",
            ["requestedInstructionLimit"] = steps,
            ["result"] = nativeRun.Outcome,
            ["statistics"] = nativeRun.Statistics,
            ["cpu"] = CpuState(),
            ["memory"] = SaveMemory("reference-memory.bin"),
            ["physicalMemory"] = SavePhysicalMemory("reference-memory-raw50.bin"),
            ["output"] = output.ToString(),
            ["io"] = new
            {
                console = consoleEvents.Select(entry => new { entry.Unit, entry.Value }).ToArray(),
                serial = serialEvents.Select(entry => new { entry.Unit, entry.Value }).ToArray(),
                printer = printerEvents.ToArray(),
                consoleFile = "console.bin", consoleSha256 = Hash(consoleBytes),
                consoleByteCount = consoleBytes.Length,
                serialFile = "serial.bin", serialSha256 = Hash(serialBytes),
                serialByteCount = serialBytes.Length,
            },
            ["finalMedia"] = nativeFinalMedia,
            ["hardwareOsBootProven"] = false,
            ["nativeMonsysPathSelected"] = loadKind is "hosted-monsys-bootstrap" or "monsys-boot-only",
            ["nativeMonsysCompleted"] = loadKind is "hosted-monsys-bootstrap" or "monsys-boot-only"
                && nativeRun.Outcome.Success,
            ["warnings"] = new[]
            {
                "Native hardware supervisor execution of the repository job; " +
                "not proof of a complete MONSYS OS boot.",
                "The exported machine.json is the load-time post-bootstrap image; " +
                "it is not a standalone disk/drum fixture.",
            },
        };
        File.WriteAllText(Path.Combine(destination, "reference.json"),
            JsonSerializer.Serialize(nativeReference, json));
        Console.WriteLine(JsonSerializer.Serialize(nativeReference, json));
        if (nativeRun.Outcome.Success) return 0;
        return nativeRun.Outcome.LimitExceeded ? 2 : 1;
    }
    loader.InstructionLimit = steps;
    loader.WallClockLimitMs = 120000;
    loader.LoopDetect = false;
    loader.HangDetect = false;
    StreamWriter? trace = null;
    StreamWriter? memTrace = null;
    StreamWriter? typedTrace = null;
    Dictionary<int, ulong> lastWatched = new();
    string? typedTracePath = Environment.GetEnvironmentVariable("BESM6_TYPED_TRACE");
    long typedTraceFrom = long.TryParse(
        Environment.GetEnvironmentVariable("BESM6_TYPED_TRACE_FROM"),
        out long parsedFrom) ? parsedFrom : 0;
    string? typedOpcodeFilter = Environment.GetEnvironmentVariable("BESM6_TYPED_OPCODE");
    int typedOpcodeNumber = int.TryParse(typedOpcodeFilter, out int parsedOpcode)
        ? parsedOpcode : -1;
    if (!string.IsNullOrWhiteSpace(typedTracePath))
    {
        typedTrace = new StreamWriter(typedTracePath, false, new UTF8Encoding(false));
        object Snap(ProcessorSnapshot s) => new
        {
            k = s.K, rightHalf = s.IsRightHalf, a = s.A.Value, y = s.Y.Value,
            r = s.R, c = s.C, applyC = s.ApplyC,
            effectiveAddress = s.EffectiveAddress,
            m = s.M.ToArray(),
        };
        loader.TypedInstructionTrace = record =>
        {
            if (record.Sequence < (ulong)typedTraceFrom)
                return;
            string opcodeName = record.Instruction.Opcode.ToString();
            if (Environment.GetEnvironmentVariable("BESM6_DEBUG_TRACE") == "1" &&
                opcodeName != "55" && opcodeName != "60")
                return;
            if (typedOpcodeNumber >= 0)
            {
                if ((int)record.Instruction.Opcode != typedOpcodeNumber)
                    return;
            }
            else if (!string.IsNullOrWhiteSpace(typedOpcodeFilter) &&
                     !string.Equals(opcodeName, typedOpcodeFilter,
                         StringComparison.OrdinalIgnoreCase))
            {
                return;
            }
            typedTrace.WriteLine(JsonSerializer.Serialize(new
            {
                sequence = record.Sequence,
                rawInstruction = record.RawInstruction,
                opcode = record.Instruction.Opcode.ToString(),
                address = record.Instruction.Address,
                register = record.Instruction.Register,
                outputLength = output.Length,
                before = Snap(record.Before),
                after = Snap(record.After),
            }, json));
        };
    }
    if (tracePath is not null)
    {
        trace = new StreamWriter(tracePath, false, new UTF8Encoding(false));
        if (memWatch.Length > 0)
        {
            memTrace = new StreamWriter(tracePath + ".mem", false, new UTF8Encoding(false));
            foreach (int address in memWatch)
                lastWatched[address] = machine.Memory.Read((uint)address).Value;
        }
        long seen = 0;
        loader.InstructionTrace = (k, word) =>
        {
            long step = ++seen;
            if (step == memoryDumpStep && memoryDumpFile is not null)
                File.WriteAllBytes(Path.Combine(destination, memoryDumpFile), MemoryBytes());
            if (memTrace is not null)
            {
                foreach (int address in memWatch)
                {
                    ulong value = machine.Memory.Read((uint)address).Value;
                    if (lastWatched[address] != value)
                    {
                        lastWatched[address] = value;
                        memTrace.WriteLine(JsonSerializer.Serialize(
                            new { step, address, value }, json));
                    }
                }
            }
            if (step >= traceStart && (step - traceStart) % traceStride == 0)
            {
                object record = traceHashes
                    ? new {
                        step, k, word, cpu = CpuState(),
                        memorySha256 = Hash(MemoryBytes()),
                        outputSha256 = Hash(Encoding.UTF8.GetBytes(output.ToString())),
                        outputLength = output.Length,
                    }
                    : new { step, k, word, cpu = CpuState() };
                trace.WriteLine(JsonSerializer.Serialize(record, json));
            }
        };
    }
    var result = loader.RunLoaded();
    trace?.Flush();
    trace?.Dispose();
    memTrace?.Flush();
    memTrace?.Dispose();
    typedTrace?.Flush();
    typedTrace?.Dispose();
    var finalMedia = new List<object>();
    foreach (var mount in loader.StorageMounts)
    {
        var image = loader.GetMountedImage(mount.Kind, mount.Unit)
            ?? throw new InvalidOperationException("Final mounted image is not available.");
        string file = $"final-media-{mount.Kind.ToLowerInvariant()}-{mount.Unit}.bin";
        File.WriteAllBytes(Path.Combine(destination, file), image.Data);
        finalMedia.Add(new { mount.Kind, mount.Unit, mount.VolumeId, file,
            sha256 = Hash(image.Data), words = image.NumWords });
    }
    var reference = new Dictionary<string, object?>
    {
        ["mode"] = "csharp-functional-hosted-reference",
        ["requestedInstructionLimit"] = steps,
        ["result"] = result,
        ["cpu"] = CpuState(),
        ["memory"] = SaveMemory("reference-memory.bin"),
        ["output"] = output.ToString(),
        ["finalMedia"] = finalMedia,
        ["hardwareOsBootProven"] = false,
    };
    if (scriptedInputEnabled)
        reference["scriptedInput"] = new
        {
            lines = scriptedKeys,
            linesConsumed = scriptedKeysConsumed,
            eof = keysEof,
            source = keysFile is null ? "argument" : Path.GetFullPath(keysFile),
        };
    string referenceJson = JsonSerializer.Serialize(reference, json);
    File.WriteAllText(Path.Combine(destination, "reference.json"), referenceJson);
    Console.WriteLine(referenceJson);
    if (result.ErrorMessage is not null) return 1;
}
Console.WriteLine($"Exported {loadKind}: {destination}");
return 0;
