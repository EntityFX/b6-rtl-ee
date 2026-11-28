using System.Diagnostics;
using System.Text.Json;
using EntityFX.Besm6.GateSim;
using EntityFX.Besm6.GateSim.Host;

string? netlistDirectory = null;
string? fixtureDirectory = null;
int ticks = 0;
int progressInterval = 100_000;
bool selfTest = false;

for (int index = 0; index < args.Length; index++)
{
    switch (args[index])
    {
        case "--netlist-dir":
            netlistDirectory = Value(args, ref index);
            break;
        case "--fixture":
            fixtureDirectory = Value(args, ref index);
            break;
        case "--ticks":
            ticks = int.Parse(Value(args, ref index));
            if (ticks < 0) throw new ArgumentException("--ticks cannot be negative.");
            break;
        case "--progress":
            progressInterval = int.Parse(Value(args, ref index));
            if (progressInterval < 0)
                throw new ArgumentException("--progress cannot be negative; 0 disables progress.");
            break;
        case "--self-test":
            selfTest = true;
            break;
        case "--help":
            Console.WriteLine("""
                EntityFX.Besm6.GateSim

                  --netlist-dir <dir>  directory with gatesim-netlist.bin and manifest
                  --fixture <dir>      CSharpBridge load-time fixture (host wrapper only)
                  --ticks <n>          evaluate the NAND graph n times
                  --progress <n>       print progress every n ticks; 0 disables (default 100000)
                  --self-test          deterministic cross-language output hash
                """);
            return 0;
        default:
            throw new ArgumentException($"Unknown option: {args[index]}");
    }
}

if (netlistDirectory is null && fixtureDirectory is null)
{
    Console.Error.WriteLine("Specify --netlist-dir or --fixture. Use --help for details.");
    return 2;
}

var json = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase, WriteIndented = true };

GateNetlist? netlist = netlistDirectory is null
    ? null
    : NetlistReader.LoadDirectory(netlistDirectory);

object? fixtureSummary = null;
if (fixtureDirectory is not null)
{
    GateFixture fixture = FixtureLoader.Load(fixtureDirectory);
    fixtureSummary = new
    {
        directory = fixture.Directory,
        loadKind = fixture.LoadKind,
        jobSha256 = fixture.JobSha256,
        memorySha256 = fixture.MemorySha256,
        memoryWords = fixture.Memory.Size,
        hardwareOsBootProven = false,
        media = fixture.Media.Select(item => new
        {
            kind = item.Kind,
            unit = item.Unit,
            volumeId = item.VolumeId,
            words = item.Words,
            sha256 = item.Sha256,
        }).ToArray(),
    };
}

string? selfTestHash = null;
long tickEvaluations = 0;
long gateEvaluations = 0;
double? ticksPerSecond = null;
double? gatesPerSecond = null;
if (netlist is not null)
{
    if (selfTest)
        selfTestHash = new GateEvaluator(netlist).SelfTestHash();
    if (ticks > 0)
    {
        var evaluator = new GateEvaluator(netlist);
        var clock = new GateClock(evaluator);
        long gateCount = netlist.GateCount;
        if (progressInterval > 0)
            Console.Error.WriteLine(
                $"[GateSim] start: ticks={ticks}, gates={gateCount}, progress_every={progressInterval}");
        var watch = Stopwatch.StartNew();
        for (int index = 0; index < ticks; index++)
        {
            clock.Tick();
            if (progressInterval > 0 && (index + 1) % progressInterval == 0 && index + 1 < ticks)
                WriteProgress(index + 1, ticks, gateCount, watch.Elapsed);
        }
        watch.Stop();
        if (progressInterval > 0)
            WriteProgress(ticks, ticks, gateCount, watch.Elapsed, final: true);
        tickEvaluations = evaluator.Evaluations;
        gateEvaluations = checked(tickEvaluations * gateCount);
        ticksPerSecond = watch.Elapsed.TotalSeconds > 0
            ? tickEvaluations / watch.Elapsed.TotalSeconds
            : null;
        gatesPerSecond = watch.Elapsed.TotalSeconds > 0
            ? gateEvaluations / watch.Elapsed.TotalSeconds
            : null;
    }
}

var report = new
{
    schema = "besm6-gatesim-run-v1",
    gateSim = netlist is null ? null : new
    {
        schema = netlist.Schema,
        binarySha256 = netlist.BinarySha256,
        blocks = netlist.BlockCount,
        circuits = netlist.CircuitCount,
        wires = netlist.WireCount,
        gates = netlist.GateCount,
        packages = netlist.PackageCount,
        inputs = netlist.InputCount,
        outputs = netlist.OutputCount,
        verified = false,
        timingStatus = "unknown",
    },
    fixture = fixtureSummary,
    selfTest = selfTestHash is null ? null : new { vectors = 4, outputSha256 = selfTestHash },
    ticks = ticks == 0 ? null : new
    {
        requested = ticks,
        tickEvaluations,
        gateEvaluations,
        ticksPerSecond,
        gatesPerSecond,
    },
};

Console.WriteLine(JsonSerializer.Serialize(report, json));
return 0;

static string Value(string[] args, ref int index)
{
    if (++index >= args.Length)
        throw new ArgumentException($"Option {args[index - 1]} requires a value.");
    return args[index];
}

static void WriteProgress(long done, long total, long gateCount, TimeSpan elapsed, bool final = false)
{
    double ticksPerSecond = elapsed.TotalSeconds > 0 ? done / elapsed.TotalSeconds : 0;
    long gateEvaluations = checked(done * gateCount);
    double gatesPerSecond = elapsed.TotalSeconds > 0 ? gateEvaluations / elapsed.TotalSeconds : 0;
    string eta = final
        ? "00:00"
        : ticksPerSecond <= 0
            ? "unknown"
            : FormatDuration(TimeSpan.FromSeconds((total - done) / ticksPerSecond));
    double percent = total > 0 ? 100.0 * done / total : 100.0;
    Console.Error.WriteLine(
        $"[GateSim] {done}/{total} ticks ({percent:F1}%) | " +
        $"{ticksPerSecond:N0} ticks/s | {gatesPerSecond:N0} gates/s | " +
        $"elapsed {FormatDuration(elapsed)} | ETA {eta}");
}

static string FormatDuration(TimeSpan value)
{
    if (value.TotalHours >= 1)
        return $"{(int)value.TotalHours:D2}:{value.Minutes:D2}:{value.Seconds:D2}";
    return $"{value.Minutes:D2}:{value.Seconds:D2}";
}
