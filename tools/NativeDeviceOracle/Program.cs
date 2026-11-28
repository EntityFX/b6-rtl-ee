using System.Text.Json;
using Besm6.Architecture.Machine;
using Besm6.Architecture.Memory;
using Besm6.Architecture.Numerics;
using Besm6.Architecture.State;
using Besm6.Architecture.Supervisor;
using Besm6.Runtime;

// Independent C# oracle for the explicit synthetic native-device differential.
// It is not a guest OS handler and never proves an OS boot.
if (args.Length != 2)
{
    Console.Error.WriteLine("NativeDeviceOracle <input.json> <output.json>");
    return 2;
}
string inputPath = Path.GetFullPath(args[0]);
string outputPath = Path.GetFullPath(args[1]);
Directory.CreateDirectory(Path.GetDirectoryName(outputPath)!);

var input = JsonDocument.Parse(File.ReadAllText(inputPath)).RootElement;
var machine = new MachineCore(ProcessorProfile.Supervisor);
var mem = machine.MappedMemory!.PhysicalMemory;
for (uint i = 0; i < 32768; i++)
{
    machine.MappedMemory.SetPhysicalPage(i / 1024, i / 1024);
    mem.WriteRaw(i, MemoryWord50.Form(Word48.Zero, false, false));
}
foreach (var item in input.GetProperty("image").EnumerateObject())
    mem.WriteRaw(uint.Parse(item.Name), new MemoryWord50(item.Value.GetUInt64()));
var media = input.GetProperty("media").EnumerateArray()
    .Select(x => new MemoryWord50(x.GetUInt64())).ToArray();
machine.SupervisorIo!.AttachDisk(0, media, readOnly: true);
machine.Cpu.Supervisor!.Mode = SupervisorMode.Mathematical;
machine.Cpu.Supervisor.Status = new((ControlUnitFlags)0x00f);
machine.Cpu.StartAt(Convert.ToUInt32("2000", 8));

object Snapshot(string tag)
{
    var s = machine.Cpu.Supervisor.Snapshot();
    return new
    {
        tag,
        k = machine.Cpu.K,
        h = machine.Cpu.RightInstruction ? 1 : 0,
        a = machine.Cpu.A.Value,
        y = machine.Cpu.Y.Value,
        r = machine.Cpu.R,
        c = machine.Cpu.C,
        applyC = machine.Cpu.ApplyC,
        m = Enumerable.Range(0, 16).Select(machine.Cpu.GetM).ToArray(),
        mode = (int)s.Mode,
        status = s.Status.EncodedControls,
        m23 = s.SpecialRegisters[7],
        m26 = s.SpecialRegisters[10],
        m27 = s.SpecialRegisters[11],
        ioExt = machine.SupervisorIo.ExternalInterrupts,
        ioMask = machine.SupervisorIo.ExternalInterruptMask,
        ioPending = machine.SupervisorIo.PendingExternalInterrupts,
        ioDone = machine.SupervisorIo.CompletedTransfers,
    };
}

var records = new List<object>();
object Payload(bool ok, string? error = null, ulong[]? memory = null, ulong[]? finalMedia = null)
    => new
    {
        ok,
        error,
        boundary = "C# Cpu.Step enters 0x141 and executes the first guest instruction; Python is compared after its separate <external-entry> and ij steps",
        records,
        memory,
        media = finalMedia,
    };
try
{
    for (int i = 0; i < 16; i++)
    {
        machine.Cpu.Step();
        records.Add(Snapshot($"pre:{i + 1}"));
    }
    machine.Scheduler.AdvanceTo(20);
    records.Add(Snapshot("dma"));
    for (int i = 0; i < 6; i++)
    {
        machine.Cpu.Step();
        records.Add(Snapshot($"post:{i + 1}"));
    }
    machine.Cpu.Step();
    records.Add(Snapshot("irq"));
    ulong[] raw = Enumerable.Range(0, 32768).Select(i => mem.ReadRaw((uint)i).RawValue).ToArray();
    ulong[] finalMedia = machine.SupervisorIo.SnapshotDisk(0).Select(x => x.RawValue).ToArray();
    File.WriteAllText(outputPath, JsonSerializer.Serialize(Payload(true, memory: raw, finalMedia: finalMedia)));
    return 0;
}
catch (Exception ex)
{
    File.WriteAllText(outputPath, JsonSerializer.Serialize(Payload(false, ex.ToString())));
    return 1;
}
