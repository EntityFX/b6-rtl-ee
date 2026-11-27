using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Besm6.Runtime;
using Besm6.Runtime.Loading;

// Export a LOAD-TIME fixture. Never claim this hosted bootstrap is a hardware OS boot.
if (args.Length is < 3 or > 7)
{
    Console.Error.WriteLine("CSharpBridge <besm6.net directory> <job.dub> <new-output-directory> [reference-instruction-limit] [trace-file] [trace-start-step] [mem-watch-addresses-octal-comma]");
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
if (steps < 0) throw new ArgumentException("Reference instruction limit cannot be negative.");
if (Directory.Exists(destination) || File.Exists(destination))
    throw new IOException("Use a new output directory; exports are never overwritten.");
if (!File.Exists(jobPath) || !Directory.Exists(Path.Combine(repo, "tapes")))
    throw new IOException("Job or C# repository tapes directory is missing.");

var job = JobParser.ParseFile(jobPath);
string loadKind = job.RawWords.Count > 0 ? "raw-program" :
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
object SaveMemory(string file)
{
    byte[] bytes = new byte[checked((int)machine.Memory.Size * 6)];
    for (uint address = 0; address < machine.Memory.Size; address++)
    {
        ulong word = machine.Memory.Read(address).Value;
        for (int b = 0; b < 6; b++) bytes[checked((int)address * 6 + b)] = (byte)(word >> (40 - 8 * b));
    }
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
    Dictionary<int, ulong> lastWatched = new();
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
            if (step >= traceStart)
                trace.WriteLine(JsonSerializer.Serialize(new { step, k, word, cpu = CpuState() }, json));
        };
    }
    var result = loader.RunLoaded();
    trace?.Flush();
    trace?.Dispose();
    memTrace?.Flush();
    memTrace?.Dispose();
    var reference = new { mode = "csharp-functional-hosted-reference", requestedInstructionLimit = steps,
        result, cpu = CpuState(), memory = SaveMemory("reference-memory.bin"),
        output = output.ToString(), hardwareOsBootProven = false };
    File.WriteAllText(Path.Combine(destination, "reference.json"), JsonSerializer.Serialize(reference, json));
    Console.WriteLine(JsonSerializer.Serialize(reference, json));
    if (result.ErrorMessage is not null) return 1;
}
Console.WriteLine($"Exported {loadKind}: {destination}");
return 0;
