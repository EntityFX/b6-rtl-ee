using System.Diagnostics;
using System.Globalization;
using GeneratedGateSim;

CultureInfo.DefaultThreadCurrentCulture = CultureInfo.InvariantCulture;
int ticks = args.Length > 0 ? int.Parse(args[0], CultureInfo.InvariantCulture) : 100;
byte[] state = new byte[Generated.WireCount];
Generated.Init(state);
string hash = Generated.SelfTest(state, 4);
const string expected = "015a7be01535967e4728d5b9c7d89eda8ac72bf3b0b26c302aff7fb0ab5c3808";
if (hash != expected)
{
    Console.Error.WriteLine($"self-test mismatch: {hash} != {expected}");
    return 1;
}
var watch = Stopwatch.StartNew();
for (int i = 0; i < ticks; i++) Generated.Evaluate(state);
watch.Stop();
Console.WriteLine($"{{\"ticks\":{ticks},\"gates\":{Generated.GateCount},\"selfTest\":\"{hash}\",\"seconds\":{watch.Elapsed.TotalSeconds:F3},\"ticks_per_second\":{ticks / watch.Elapsed.TotalSeconds:F1},\"gate_evaluations_per_second\":{(double)ticks * Generated.GateCount / watch.Elapsed.TotalSeconds:F1}}}");
return 0;
