using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Besm6.Architecture.Machine;
using Besm6.Runtime;
using Besm6.Runtime.Loading;

// Export a LOAD-TIME fixture. Never claim this hosted bootstrap is a hardware OS boot.
if (args.Length is < 3 or > 11)
{
    Console.Error.WriteLine("CSharpBridge <besm6.net directory> <job.dub> <new-output-directory> [reference-instruction-limit] [trace-file] [trace-start-step] [mem-watch-addresses-octal-comma] [trace-stride] [trace-hashes] [memory-dump-step] [memory-dump-file]");
    return 2;
}
string repo = Path.GetFullPath(args[0]);
string jobPath = Path.GetFullPath(args[1]);
string destination = Path.GetFullPath(args[2]);
long steps = args.Length >= 4 ? long.Parse(args[3]) : 0;
string? tracePath = args.Length >= 5 ? args[4] : null;
long traceStart = args.Length >= 6 ? long.Parse(args[5]) : 1;
if (traceStart < 1) throw new ArgumentException("Trace start step must be positive.");
int[] memWatch = args.Length >= 7
    ? args[6].Split(',', StringSplitOptions.RemoveEmptyEntries)
        .Select(s => Convert.ToInt32(s, 8)).Distinct().ToArray()
    : Array.Empty<int>();
long traceStride = args.Length >= 8 ? long.Parse(args[7]) : 1;
bool traceHashes = args.Length >= 9 && bool.Parse(args[8]);
long memoryDumpStep = args.Length >= 10 ? long.Parse(args[9]) : 0;
string? memoryDumpFile = args.Length >= 11 ? args[10] : null;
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
var machine = new MachineCore();
foreach (int address in memWatch)
    if (address < 0 || address >= machine.Memory.Size)
        throw new ArgumentException($"Memory watch address {address} is outside memory.");
var output = new StringBuilder();
var loader = new DubnaLoader(machine, Path.Combine(repo, "tapes"))
{
    UseWallClock = false,
    Output = text => output.Append(text),
    Input = _ => throw new InvalidOperationException("Interactive host input is not allowed in a reference fixture."),
};
if (monsysBootOnly)
{
    // Match the zero-SRAM/zero-drum MONSYS RTL bench: no job is placed on
    // the drum. The job argument is retained only for the existing CLI shape.
    machine.Reset();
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
var initialState = CpuState();
var initialMemory = SaveMemory("initial-memory.bin");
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
var manifest = new {
    schema = "besm6-csharp-fixture-v1", loadKind,
    source = new { job = jobPath, jobSha256 = Hash(File.ReadAllBytes(jobPath)),
        runtimeSha256 = Hash(File.ReadAllBytes(typeof(MachineCore).Assembly.Location)),
        processorSha256 = Hash(File.ReadAllBytes(machine.Cpu.GetType().Assembly.Location)) },
    memory = initialMemory, cpu = initialState, media,
    physicalControlBits = "absent-in-functional-memory-do-not-invent",
    execution = "not-executed", hardwareOsBootProven = false,
};
File.WriteAllText(Path.Combine(destination, "fixture.json"), JsonSerializer.Serialize(manifest, json));
if (steps > 0)
{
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
    var reference = new { mode = "csharp-functional-hosted-reference", requestedInstructionLimit = steps,
        result, cpu = CpuState(), memory = SaveMemory("reference-memory.bin"),
        output = output.ToString(), finalMedia, hardwareOsBootProven = false };
    File.WriteAllText(Path.Combine(destination, "reference.json"), JsonSerializer.Serialize(reference, json));
    Console.WriteLine(JsonSerializer.Serialize(reference, json));
    if (result.ErrorMessage is not null) return 1;
}
Console.WriteLine($"Exported {loadKind}: {destination}");
return 0;
