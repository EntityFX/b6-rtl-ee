using System.Diagnostics;
using System.Text;
using System.Text.Json;
using EntityFX.Besm6.GateSim;
using EntityFX.Besm6.GateSim.Host;
using EntityFX.Besm6.GateSim.Native;

string? netlistDirectory = null;
string? fixtureDirectory = null;
string nativeProfile = "none";
string? guestMapPath = null;
string? e70ControlHex = null;
string? extracodeName = null;
string? observedCheckpoints = null;
string? referenceCheckpoints = null;
string? observedFinal = null;
string? referenceFinal = null;
bool nativeBoot = false;
int nativeSteps = 20_000_000;
int checkpointEvery = 0;
int checkpointStart = 1;
string? observedCheckpointsOut = null;
string? observedFinalOut = null;
int ticks = 0;
int progressInterval = 100_000;
bool selfTest = false;
bool contractsSelfTest = false;
string? machineDirectory = null;
int machineSteps = 64;
bool machineTrace = false;
string? machineCommand = null;
int machineAddress = 2;
string? machineFixtureDirectory = null;
string? machineCheckpointsOut = null;
int machineCheckpointEvery = 0;
bool machineVerify = false;
int machineVerifySteps = 64;
bool machineSeedFirst = false;
bool machineCpuTrace = false;
bool machinePhaseCheck = false;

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
        case "--native-profile":
            nativeProfile = Value(args, ref index);
            if (nativeProfile is not ("none" or "native"))
                throw new ArgumentException("--native-profile must be none or native");
            break;
        case "--guest-map":
            guestMapPath = Value(args, ref index);
            break;
        case "--e70-control":
            e70ControlHex = Value(args, ref index);
            break;
        case "--extracode":
            extracodeName = Value(args, ref index);
            break;
        case "--contracts-self-test":
            contractsSelfTest = true;
            break;
        case "--machine-dir":
            machineDirectory = Value(args, ref index);
            break;
        case "--machine-steps":
            machineSteps = int.Parse(Value(args, ref index));
            if (machineSteps < 1) throw new ArgumentException("--machine-steps must be positive.");
            break;
        case "--machine-trace":
            machineTrace = true;
            break;
        case "--machine-command":
            machineCommand = Value(args, ref index);
            break;
        case "--machine-address":
            machineAddress = int.Parse(Value(args, ref index));
            if (machineAddress is < 0 or > 0xFFF)
                throw new ArgumentException("--machine-address must be in 0..0xFFF.");
            break;
        case "--machine-fixture":
            machineFixtureDirectory = Value(args, ref index);
            break;
        case "--machine-checkpoints-out":
            machineCheckpointsOut = Value(args, ref index);
            break;
        case "--machine-checkpoint-every":
            machineCheckpointEvery = int.Parse(Value(args, ref index));
            if (machineCheckpointEvery < 0)
                throw new ArgumentException("--machine-checkpoint-every cannot be negative.");
            break;
        case "--machine-verify":
            machineVerify = true;
            break;
        case "--machine-verify-steps":
            machineVerifySteps = int.Parse(Value(args, ref index));
            if (machineVerifySteps < 1)
                throw new ArgumentException("--machine-verify-steps must be positive.");
            break;
        case "--machine-seed-first":
            machineSeedFirst = true;
            break;
        case "--machine-cpu-trace":
            machineCpuTrace = true;
            break;
        case "--machine-phase-check":
            machinePhaseCheck = true;
            break;
        case "--observed-checkpoints":
            observedCheckpoints = Value(args, ref index);
            break;
        case "--reference-checkpoints":
            referenceCheckpoints = Value(args, ref index);
            break;
        case "--observed-final":
            observedFinal = Value(args, ref index);
            break;
        case "--reference-final":
            referenceFinal = Value(args, ref index);
            break;
        case "--native-boot":
            nativeBoot = true;
            break;
        case "--steps":
            nativeSteps = int.Parse(Value(args, ref index));
            if (nativeSteps < 1) throw new ArgumentException("--steps must be positive.");
            break;
        case "--checkpoint-every":
            checkpointEvery = int.Parse(Value(args, ref index));
            if (checkpointEvery < 0)
                throw new ArgumentException("--checkpoint-every cannot be negative.");
            break;
        case "--checkpoint-start":
            checkpointStart = int.Parse(Value(args, ref index));
            if (checkpointStart < 1) throw new ArgumentException("--checkpoint-start must be positive.");
            break;
        case "--observed-checkpoints-out":
            observedCheckpointsOut = Value(args, ref index);
            break;
        case "--observed-final-out":
            observedFinalOut = Value(args, ref index);
            break;
        case "--help":
            Console.WriteLine("""
                EntityFX.Besm6.GateSim

                  --netlist-dir <dir>  directory with gatesim-netlist.bin and manifest
                  --fixture <dir>      CSharpBridge load-time fixture (host wrapper only)
                  --ticks <n>          evaluate the NAND graph n times
                  --progress <n>       print progress every n ticks; 0 disables (default 100000)
                  --self-test          deterministic cross-language output hash

                   Gate-level sequential slice (v2 netlist, no guest and no I/O):
                   --machine-dir <dir>   directory with gate-machine-netlist.bin
                   --machine-steps <n>   number of DFF half-steps (default 64)
                   --machine-trace       include one stateSha256 per half-step
                    --machine-command <name>  seed a gate command testbench (default: none)
                                               atx/aax/aex/aox/xta/vtm/utm/ati/ita/
                                               utc/uj/uza/u1a/vlm/stop/asn/ntr
                    --machine-address <n>     short-op address for that command (default 2)
                    --machine-verify          C# structural + deterministic NetList check
                    --machine-verify-steps <n> half-steps for the repeatability check (default 64)
                    --machine-seed-first      seed fd_w/hw from fixture K for a guest run
                                               (the live-fetch probe leaves this off)
                    --machine-cpu-trace       include K/H/A/Y/R/trap/halt per half-step
                    --machine-phase-check     validate RPK/PVR/SPOP/IZOP/RETIRE
                                               and fd_w/fd_op/fetch_data alignment

                  Gate fixture import (load-time state, no guest execution):
                   --machine-fixture <dir>   CSharpBridge fixture to seed gate DFFs
                                               and the software 32K memory device
                   --machine-checkpoints-out <jsonl>  gate-state checkpoint output
                   --machine-checkpoint-every <n>     write every n half-steps

                  Native contracts are opt-in only:
                  --native-profile native   enable the explicit native contract surface
                  --contracts-self-test     deterministic guest/I/O/IRQ/DRAM vectors
                  --guest-map <file>        validate a data-only guest map
                  --e70-control <hex>       decode and route one *70 control word
                  --extracode <name>        show explicit refusal for hosted services

                  Native guest execution (requires --fixture and --native-profile native):
                   --native-boot             execute the loaded guest image through NativeIsa
                   --steps <n>               maximum completed half-steps (default 20000000)
                   --checkpoint-every <n>    write CSharpBridge-format checkpoints every n steps
                   --checkpoint-start <n>    begin checkpoint output at step n (default 1)
                   --observed-checkpoints-out <jsonl>
                   --observed-final-out <json>

                   Differential comparison against CSharpBridge:
                  --observed-checkpoints <jsonl> --reference-checkpoints <jsonl>
                  --observed-final <json> --reference-final <reference.json>
                """);
            return 0;
        default:
            throw new ArgumentException($"Unknown option: {args[index]}");
    }
}

static void SetBit(GateMachine machine, string name, ulong value, int bit) =>
    machine.SetDff(name, ((value >> bit) & 1) == 1 ? LogicLevel.One : LogicLevel.Zero);

static ulong ReadWord(GateMachine machine, Func<int, string> name, int width)
{
    ulong value = 0;
    for (int bit = 0; bit < width; bit++)
        if (machine.GetDff(name(bit)) == LogicLevel.One) value |= 1UL << bit;
    return value;
}

// Decode tables are compile-time command metadata only.  The gate path never
// calls an ISA executor; these helpers build the half-word latch preconditions.
static ulong ShortHalf(int opcode, int address, int register = 0) =>
    (ulong)(((opcode & 0x3F) << 12) | (address & 0xFFF) | ((register & 0xF) << 20))
    & 0xFFFFFFUL;

static ulong LongHalf(int longOpcode, int address, int register = 0) =>
    (ulong)(((longOpcode & 0xF) << 15) | (1 << 19)
            | ((register & 0xF) << 20) | (address & 0x7FFF))
    & 0xFFFFFFUL;

static CommandSeed CommandSeedFor(string name, int address) => name switch
{
    // Register 0 and ApplyC clear: M0 is the wired zero in the arch slice.
    "atx" => new(name, ShortHalf(0, address), 0x123456789ABCUL, 0UL, 0UL,
                 0UL, 0UL, address, 0),
    // aax/aex/aox indices 9/10/13, Y=0, R_LOG: A = A &/^/| memory[address].
    "aax" => new(name, ShortHalf(9, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0x04UL, 0x0F0F0F0F0F0FUL, 0UL, address, 9),
    "aex" => new(name, ShortHalf(10, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0x04UL, 0x0F0F0F0F0F0FUL, 0UL, address, 10),
    "aox" => new(name, ShortHalf(13, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0x04UL, 0x0F0F0F0F0F0FUL, 0UL, address, 13),
    // Long vtm has index 68: opcode bits h15..18 = 4, h19 = 1, address h0..14.
    // Register 1 is selected so the M write is observable without touching M0.
    "vtm" => new(name, LongHalf(4, address, 1), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0UL, 0UL, address, 68),
    // utm writes the effective address; nonzero M1 proves it is not the raw field.
    "utm" => new(name, LongHalf(5, address, 1), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0UL, 0x1111UL, address, 69),
    // ati/ita address M by the decoded address field; M2 is the observed target.
    "ati" => new(name, ShortHalf(32, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0UL, 0UL, address, 32),
    "ita" => new(name, ShortHalf(34, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0UL, 0UL, address, 34),
    // xta loads A from memory and forces R_LOG.
    "xta" => new(name, ShortHalf(8, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x1234UL, 0UL, address, 8),
    // Branches: utc/uj take unconditionally; uza/u1a use logical R/A.
    "utc" => new(name, LongHalf(2, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0x04UL, 0UL, 0UL, address, 66),
    "uj" => new(name, LongHalf(8, address), 0x123456789ABCUL,
                0xAAAAAAAAAAAAUL, 0x04UL, 0UL, 0UL, address, 72),
    "uza" => new(name, LongHalf(6, address), 0UL, 0xAAAAAAAAAAAAUL,
                 0x04UL, 0UL, 0UL, address, 70),
    "u1a" => new(name, LongHalf(7, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0x04UL, 0UL, 0UL, address, 71),
    // vlm increments M[reg] and branches when it was nonzero.
    "vlm" => new(name, LongHalf(15, address, 1), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0UL, 0x1111UL, address, 79),
    // stop halts through the gate halt latch; asn is an explicit gate trap.
    "stop" => new(name, LongHalf(11, address), 0x123456789ABCUL,
                  0xAAAAAAAAAAAAUL, 0UL, 0UL, 0UL, address, 75),
    "asn" => new(name, ShortHalf(30, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0UL, 0UL, address, 30),
    "ntr" => new(name, ShortHalf(31, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0UL, 0UL, address, 31),
    // Explicit NAND arithmetic/exponent datapaths.  All share one testbench
    // operand so Python and C# observe the same command boundary; no ISA
    // executor is involved in either runner.
    "a+x" => new(name, ShortHalf(4, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 4),
    "a-x" => new(name, ShortHalf(5, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 5),
    "x-a" => new(name, ShortHalf(6, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 6),
    "amx" => new(name, ShortHalf(7, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 7),
    "arx" => new(name, ShortHalf(11, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 11),
    "avx" => new(name, ShortHalf(12, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 12),
    "apx" => new(name, ShortHalf(16, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 16),
    "aux" => new(name, ShortHalf(17, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 17),
    "acx" => new(name, ShortHalf(18, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 18),
    "anx" => new(name, ShortHalf(19, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 19),
    "e+x" => new(name, ShortHalf(20, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 20),
    "e-x" => new(name, ShortHalf(21, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 21),
    "asx" => new(name, ShortHalf(22, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 22),
    "e+n" => new(name, ShortHalf(28, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 28),
    "e-n" => new(name, ShortHalf(29, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 29),
    "a*x" => new(name, ShortHalf(15, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 15),
    "a/x" => new(name, ShortHalf(14, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0x0F0F0F0F0F0FUL, 0UL, address, 14),
    // Guest extracodes enter a supervisor vector; the CPU only forms M14 and
    // the request.  Privileged commands trap in mathematical mode.
    "*50" => new(name, ShortHalf(40, address), 0x123456789ABCUL,
                  0xAAAAAAAAAAAAUL, 0UL, 0UL, 0UL, address, 40),
    "*20" => new(name, LongHalf(0, address), 0x123456789ABCUL,
                  0xAAAAAAAAAAAAUL, 0UL, 0UL, 0UL, address, 64),
    "mod" => new(name, ShortHalf(2, address), 0x123456789ABCUL,
                 0xAAAAAAAAAAAAUL, 0UL, 0UL, 0UL, address, 2),
    _ => throw new ArgumentException($"Unsupported gate command: {name}"),
};

static void SeedCommand(GateMachine machine, CommandSeed seed)
{
    for (int bit = 0; bit < 24; bit++)
    {
        SetBit(machine, $"fd_w{bit}", seed.Half, bit);
        SetBit(machine, $"hw{bit}", seed.Half, bit);
    }
    // The full execution networks read the captured opcode latch.  The
    // testbench seeds it from the same authoritative command table; no ISA
    // executor participates in the gate path.
    for (int bit = 0; bit < 7; bit++)
        SetBit(machine, $"fd_op{bit}", (ulong)seed.Opcode, bit);
    // The memory mapping block consumes a front-phase address latch.
    for (int bit = 0; bit < 15; bit++)
        SetBit(machine, $"gate_mem_addr{bit}", (ulong)seed.Address, bit);
    // The arch EA latch feeds the page mapper one edge before the operand mux
    // reads the latched physical address; seed both so the diagnostic
    // precondition is stable from the first half-step.
    for (int bit = 0; bit < 15; bit++)
    {
        SetBit(machine, $"fd_ea{bit}", (ulong)seed.Address, bit);
        SetBit(machine, $"arch_ea{bit}", (ulong)seed.Address, bit);
    }
    for (int bit = 0; bit < 50; bit++)
    {
        SetBit(machine, $"mem_dout{bit}", seed.Name == "atx" ? seed.Half : 0UL, bit);
        for (int word = 0; word < 8; word++)
            SetBit(machine, $"mem_word{word}b{bit}", seed.WordSeed(word), bit);
    }
    for (int bit = 0; bit < 3; bit++)
        SetBit(machine, $"mem_phys{bit}", (ulong)seed.OperandWord, bit);
    for (int bit = 0; bit < 48; bit++)
    {
        SetBit(machine, $"arch_a{bit}", seed.Accumulator, bit);
        SetBit(machine, $"arch_y{bit}", seed.Y, bit);
    }
    for (int bit = 0; bit < 6; bit++)
        SetBit(machine, $"arch_r{bit}", seed.Mode, bit);
    // M1 is an explicit testbench precondition; M2 is a sentinel that must be
    // held or deliberately overwritten by the selected gate command.
    for (int bit = 0; bit < 15; bit++)
    {
        SetBit(machine, $"arch_m1b{bit}", seed.M1, bit);
        SetBit(machine, $"arch_m2b{bit}", 0x2222UL, bit);
    }
}

static void SeedFirstInstruction(GateMachine machine, GateFixture fixture,
    GateFixtureBridge.SeedReport report)
{
    ulong word = report.Fetch.FixtureWord;
    ulong half = fixture.CpuState.RightHalf
        ? word & 0xFFFFFFUL
        : (word >> 24) & 0xFFFFFFUL;
    for (int bit = 0; bit < 24; bit++)
    {
        LogicLevel level = ((half >> bit) & 1) == 1
            ? LogicLevel.One : LogicLevel.Zero;
        machine.SetDff($"fd_w{bit}", level);
        machine.SetDff($"hw{bit}", level);
    }
    // Decode metadata only; no instruction is executed here.
    int opcode = ((half >> 19) & 1) == 0
        ? (int)((half >> 12) & 0x3F)
        : 64 + (int)((((half >> 12) & 0xF8) >> 3) & 0xF);
    for (int bit = 0; bit < 7; bit++)
        machine.SetDff($"fd_op{bit}", ((opcode >> bit) & 1) == 1
            ? LogicLevel.One : LogicLevel.Zero);
    machine.SetDff("fd_long", ((half >> 19) & 1) == 1
        ? LogicLevel.One : LogicLevel.Zero);
}

static void ApplyCommandDriver(GateMachine machine, MachineNetlist netlist, int step,
    bool livePhaseFetch)
{
    foreach ((string name, LogicLevel level) in GateMachine.StepInputs(step, netlist))
        machine.SetInput(name, level);
    // Live fetch/decode is an explicit fixture-acceptance mode.  Command
    // testbenches seed their own half-word and must not be overwritten by the
    // synthetic fetch bus; --machine-seed-first is the diagnostic counterpart.
    machine.SetInput("root.phase_fetch",
        livePhaseFetch ? LogicLevel.One : LogicLevel.Zero);
    // The command testbench replaces only the synthetic ports that would
    // otherwise stall or fault an ordinary short instruction.  It never calls
    // an ISA executor from inside the gate path.
    machine.SetInput("us_io.operand_ready", LogicLevel.One);
    machine.SetInput("mem_io.write", LogicLevel.Zero);
    machine.SetInput("mem_io.load_rz", LogicLevel.Zero);
    for (int page = 0; page < 32; page++)
        machine.SetInput($"mem_io.rz{page}", LogicLevel.Zero);
    foreach (string archLoad in new[]
    {
        "load_a", "load_y", "load_r", "load_c", "load_applyc", "load_m",
    })
        machine.SetInput($"arch_io.{archLoad}", LogicLevel.Zero);
    machine.SetInput("root.clear", LogicLevel.Zero);
}

static object BuildDecodeProbe(GateMachine machine)
{
    int decodedOpcodeIndex = (int)ReadWord(machine, bit => $"fd_op{bit}", 7);
    LogicLevel decodedValidInput = machine.GetDffInput("dvalid");
    return new
    {
        steps = machine.Steps,
        halfWordLatch = $"0x{ReadWord(machine, bit => $"hw{bit}", 24):X6}",
        decodedHalf = $"0x{ReadWord(machine, bit => $"fd_w{bit}", 24):X6}",
        decodedOpcodeIndex,
        decodedMnemonic = GateOpcodeTable.Name(decodedOpcodeIndex),
        decodedValid = decodedValidInput.ToString(),
        decodedValidLatched = machine.GetDff("dvalid").ToString(),
        decodedValidScope = "front opdecode control latch; may lag fd_op",
        // The explicit latch is derived from decoder.unsupported and describes
        // the same fd_op latch as decodedMnemonic.  It is never inferred from
        // stale dvalid or from host arithmetic on the half-word.
        decodedUnsupported = machine.GetDff("dunsupported").ToString(),
        decodedAluOp = ReadWord(machine, bit => $"dop{bit}", 3),
        gateCpu = GateFixtureBridge.ReadCpu(machine),
        scope = "gate decode observation only; no guest execution",
    };
}

if (machineVerify && machineDirectory is null)
    throw new ArgumentException("--machine-verify requires --machine-dir.");
if (machineDirectory is not null)
{
    MachineNetlist machineNetlist = MachineNetlistReader.LoadDirectory(machineDirectory);
    // CommandSeedFor is the single authoritative command whitelist.  Keeping a
    // second hand-written list here silently rejected newly integrated opcodes.
    if (machineCommand is not null && machineNetlist.Kind != "composite")
        throw new InvalidDataException("--machine-command requires a composite netlist.");
    if (machineFixtureDirectory is not null && machineCommand is not null)
        throw new ArgumentException("--machine-fixture and --machine-command are mutually exclusive.");
    if (machineFixtureDirectory is not null && machineNetlist.Kind != "composite")
        throw new InvalidDataException("--machine-fixture requires a composite netlist.");
    if (machineFixtureDirectory is not null && fixtureDirectory is not null)
        throw new ArgumentException("Use --machine-fixture (not --fixture) for gate import.");
    bool checkpointOptions = machineCheckpointsOut is not null || machineCheckpointEvery != 0;
    if (checkpointOptions && machineFixtureDirectory is null)
        throw new ArgumentException("Gate checkpoints require --machine-fixture.");
    if ((machineCheckpointsOut is null) != (machineCheckpointEvery == 0))
        throw new ArgumentException("--machine-checkpoints-out and --machine-checkpoint-every must be supplied together.");

    MachineNetlistVerifier.Result? netlistVerification = machineVerify
        ? MachineNetlistVerifier.Verify(machineNetlist, machineVerifySteps)
        : null;
    if (netlistVerification is { Ok: false })
        throw new InvalidDataException(
            "NetList verification failed: " + string.Join("; ", netlistVerification.Errors));
    var machine = new GateMachine(machineNetlist);
    GateFixture? machineFixture = null;
    GateFixtureBridge.SeedReport? fixtureReport = null;
    GateSoftwareMemory? softwareMemory = null;
    GateDeviceBridge? deviceBridge = null;
    if (machineFixtureDirectory is not null)
    {
        machineFixture = FixtureLoader.Load(machineFixtureDirectory);
        fixtureReport = GateFixtureBridge.Seed(machineFixture, machine);
        if (machineSeedFirst)
            SeedFirstInstruction(machine, machineFixture, fixtureReport);
        softwareMemory = new GateSoftwareMemory(machineFixture.Memory);
        deviceBridge = new GateDeviceBridge(machineFixture);
    }
    CommandSeed seed = machineCommand is null
        ? default : CommandSeedFor(machineCommand, machineAddress);
    if (machineCommand is not null) SeedCommand(machine, seed);
    var trace = new List<string>();
    var cpuTrace = new List<object>();
    var phaseSamples = new List<GatePhaseContract.Sample>();
    var commandStrobes = new List<object>();
    long retired = 0;
    using StreamWriter? gateCheckpoints = machineCheckpointsOut is null
        ? null : CreateWriter(machineCheckpointsOut);
    for (int index = 0; index < machineSteps; index++)
    {
        if (machineCommand is not null || machineFixture is not null)
            ApplyCommandDriver(machine, machineNetlist, index,
                machineFixture is not null && !machineSeedFirst);
        else foreach ((string name, LogicLevel level) in GateMachine.StepInputs(index, machineNetlist))
            machine.SetInput(name, level);
        if (softwareMemory is not null)
        {
            softwareMemory.SeedFetchData(machine);
            if (machine.GetDff("us_spop") == LogicLevel.One)
                softwareMemory.SeedWindow(machine,
                    GateSoftwareMemory.ReadGateAddress(machine));
            machine.Evaluate();
            softwareMemory.ObserveWrite(machine);
            machine.Capture();
            deviceBridge?.TryHandleTrap(machine, softwareMemory);
            if (machine.HasDff("us_retire")
                && machine.GetDff("us_retire") == LogicLevel.One) retired++;
        }
        else
        {
            machine.StepHalf();
            if (machine.HasDff("us_retire")
                && machine.GetDff("us_retire") == LogicLevel.One) retired++;
        }
        if (machineCommand is not null)
            commandStrobes.Add(new
            {
                step = index + 1,
                rpk = machine.GetDff("us_rpk").ToString(),
                retire = machine.GetDff("us_retire").ToString(),
                gateMemAddr = ReadWord(machine, bit => $"gate_mem_addr{bit}", 15),
                archM1 = ReadWord(machine, bit => $"arch_m1b{bit}", 15),
            });
        if (machinePhaseCheck)
            phaseSamples.Add(GatePhaseContract.Capture(machine, index + 1, retired));
        if (machineCpuTrace)
        {
            GateFixtureBridge.CpuSnapshot cpuSnapshot = GateFixtureBridge.ReadCpu(machine);
            cpuTrace.Add(new
            {
                step = index + 1,
                retired,
                k = cpuSnapshot.K,
                h = cpuSnapshot.RightHalf,
                a = cpuSnapshot.A,
                y = cpuSnapshot.Y,
                r = cpuSnapshot.R,
                trap = machine.GetDff("gate_trap").ToString(),
                halted = machine.GetDff("gate_halted").ToString(),
                fdOp = (int)ReadWord(machine, bit => $"fd_op{bit}", 7),
                fdLong = machine.GetDff("fd_long").ToString(),
                fdW = $"0x{ReadWord(machine, bit => $"fd_w{bit}", 24):X6}",
                hw = $"0x{ReadWord(machine, bit => $"hw{bit}", 24):X6}",
                fdEa = (int)ReadWord(machine, bit => $"fd_ea{bit}", 15),
                memAddr = (int)ReadWord(machine, bit => $"gate_mem_addr{bit}", 15),
                memPhys = (int)ReadWord(machine, bit => $"mem_phys{bit}", 3),
                memDout = $"0x{ReadWord(machine, bit => $"mem_dout{bit}", 48):X12}",
                rpk = machine.GetDff("us_rpk").ToString(),
                spop = machine.GetDff("us_spop").ToString(),
                retire = machine.GetDff("us_retire").ToString(),
            });
        }
        if (machineTrace) trace.Add(machine.StateHash());
        if (gateCheckpoints is not null && (index + 1) % machineCheckpointEvery == 0)
            GateFixtureBridge.WriteCheckpoint(gateCheckpoints, machine, machineFixture!,
                index + 1, fixtureReport!.Fetch.LogicalAddress);
    }
    object? commandReport = null;
    if (machineCommand is not null)
    {
        commandReport = new
        {
            name = seed.Name,
            half = seed.Half,
            address = seed.Address,
            accumulator = $"0x{seed.Accumulator:X}",
            memoryWordSeed = seed.MemoryWord,
            memoryWordSeeds = Enumerable.Range(0, 8)
                .Select(word => $"0x{seed.WordSeed(word):X}").ToArray(),
            archA = ReadWord(machine, bit => $"arch_a{bit}", 48),
            archY = ReadWord(machine, bit => $"arch_y{bit}", 48),
            archR = ReadWord(machine, bit => $"arch_r{bit}", 6),
            archM1 = ReadWord(machine, bit => $"arch_m1b{bit}", 15),
            archM2 = ReadWord(machine, bit => $"arch_m2b{bit}", 15),
            archM14 = ReadWord(machine, bit => $"arch_m14b{bit}", 15),
            extracodeRequest = machine.GetDff("gate_extracode_request").ToString(),
            register = seed.Name is "vtm" or "utm" or "vlm" ? 1 : 0,
            m1 = seed.M1,
            fdOp = ReadWord(machine, bit => $"fd_op{bit}", 7),
            k = ReadWord(machine, bit => $"fd_k{bit}", 15),
            h = machine.GetDff("fd_h").ToString(),
            aluResult = ReadWord(machine, bit => $"alu_r{bit}", 52),
            decodedOp = ReadWord(machine, bit => $"dop{bit}", 3),
            decodedValid = machine.GetDff("dvalid").ToString(),
            gateTrap = machine.GetDff("gate_trap").ToString(),
            gateHalted = machine.GetDff("gate_halted").ToString(),
            gateBranch = machine.GetDff("gate_branch").ToString(),
            gateMemAddr = ReadWord(machine, bit => $"gate_mem_addr{bit}", 15),
            ea = ReadWord(machine, bit => $"arch_ea{bit}", 15),
            physicalWord = ReadWord(machine, bit => $"mem_phys{bit}", 3),
            selectedMemoryWord = ReadWord(
                machine, bit => $"mem_word{seed.OperandWord}b{bit}", 50),
            aluB = ReadWord(machine, bit => $"alu_b{bit}", 52),
            brz0 = ReadWord(machine, bit => $"rf_brz0b{bit}", 50),
            stage = new
            {
                bit0 = machine.GetDff("us_stage0").ToString(),
                bit1 = machine.GetDff("us_stage1").ToString(),
            },
            stepStrobes = commandStrobes,
            strobes = new Dictionary<string, string>
            {
                ["rpk"] = machine.GetDff("us_rpk").ToString(),
                ["pvr"] = machine.GetDff("us_pvr").ToString(),
                ["spop"] = machine.GetDff("us_spop").ToString(),
                ["izop"] = machine.GetDff("us_izop").ToString(),
                ["retire"] = machine.GetDff("us_retire").ToString(),
                ["hold"] = machine.GetDff("us_hold").ToString(),
            },
        };
    }
    GatePhaseContract.Result? phaseContract = machinePhaseCheck
        ? GatePhaseContract.Validate(phaseSamples)
        : null;
    // Fixture runs are acceptance runs unless the explicit diagnostic seed is
    // requested.  A failed contract must not be reported as a successful run.
    bool phaseAcceptance = machinePhaseCheck && machineFixture is not null
        && !machineSeedFirst;
    if (phaseAcceptance && phaseContract is { Ok: false })
        throw new InvalidDataException(
            "Gate phase contract failed: " + string.Join("; ", phaseContract.Errors));
    var machineReport = new
    {
        schema = "besm6-gate-machine-run-v1",
        machine = new
        {
            schema = machineNetlist.Schema,
            kind = machineNetlist.Kind,
            binarySha256 = machineNetlist.BinarySha256,
            version = machineNetlist.Version,
            width = machineNetlist.Width,
            wires = machineNetlist.WireCount,
            gates = machineNetlist.GateCount,
            ports = machineNetlist.Ports.Length,
            links = machineNetlist.Links.Length,
            dff = machineNetlist.Dffs.Length,
            frontBlocks = machineNetlist.FrontBlocks,
            earlyBlocks = machineNetlist.EarlyBlocks,
        },
        steps = machine.Steps,
        retired,
        finalState = machine.StateLevels()
            .Select(GateMachine.LevelChar).Select(ch => ch.ToString()).ToArray(),
        stateSha256 = machine.StateHash(),
        stateTrace = machineTrace ? trace.ToArray() : null,
        cpuTrace = machineCpuTrace ? cpuTrace.ToArray() : null,
        phaseContract,
        command = commandReport,
        fixture = machineFixture is null ? null : new
        {
            directory = machineFixture.Directory,
            loadKind = machineFixture.LoadKind,
            jobSha256 = machineFixture.JobSha256,
            memorySha256 = machineFixture.MemorySha256,
            memoryWords = machineFixture.Memory.Size,
            media = machineFixture.Media.Select(item => new
            {
                kind = item.Kind, unit = item.Unit, words = item.Words, sha256 = item.Sha256,
            }).ToArray(),
        },
        fixtureBridge = fixtureReport,
        softwareMemory = softwareMemory is null ? null : new
        {
            words = GateSoftwareMemory.Words,
            windowWords = GateSoftwareMemory.WindowWords,
            reads = softwareMemory.Reads,
            writes = softwareMemory.Writes,
            writeLog = softwareMemory.WriteLog,
            memorySha256 = softwareMemory.Sha256(),
            scope = "software 32K x 48 device attached to the gate CPU window",
        },
        deviceBridge = deviceBridge is null ? null : new
        {
            handled = deviceBridge.Handled,
            unhandled = deviceBridge.Unhandled,
            output = deviceBridge.OutputText,
            scope = "software device layer; gate CPU owns issue and registers",
        },
        netlistVerification = netlistVerification is null ? null : new
        {
            ok = netlistVerification.Ok,
            schema = netlistVerification.Schema,
            kind = netlistVerification.Kind,
            binarySha256 = netlistVerification.BinarySha256,
            wireCount = netlistVerification.WireCount,
            gateCount = netlistVerification.GateCount,
            dffCount = netlistVerification.DffCount,
            linkCount = netlistVerification.LinkCount,
            executedSteps = netlistVerification.ExecutedSteps,
            repeatableStateSha256 = netlistVerification.RepeatableStateSha256,
            reportSha256 = MachineNetlistVerifier.ReportSha256(netlistVerification),
            errors = netlistVerification.Errors,
        },
        decodeProbe = machineFixture is null ? null : BuildDecodeProbe(machine),
        checkpointFile = machineCheckpointsOut,
        checkpointEvery = machineCheckpointEvery,
        guestExecution = "none",
        hardwareOsBootProven = false,
        verified = false,
        timingStatus = "unknown",
    };
    Console.WriteLine(JsonSerializer.Serialize(machineReport,
        new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase, WriteIndented = true }));
    return 0;
}

bool nativeOptions = nativeBoot || guestMapPath is not null || e70ControlHex is not null
    || extracodeName is not null || contractsSelfTest;
if (nativeOptions && nativeProfile != "native")
{
    Console.Error.WriteLine("Native contracts require --native-profile native (explicit opt-in).");
    return 2;
}
if (nativeBoot && fixtureDirectory is null)
{
    Console.Error.WriteLine("--native-boot requires a CSharpBridge --fixture directory.");
    return 2;
}
if (!nativeBoot && (checkpointEvery != 0 || checkpointStart != 1
    || observedCheckpointsOut is not null || observedFinalOut is not null))
{
    Console.Error.WriteLine(
        "--steps/--checkpoint-every/--observed-*-out require --native-boot with --native-profile native.");
    return 2;
}
if (netlistDirectory is null && fixtureDirectory is null && !nativeOptions
    && observedCheckpoints is null && observedFinal is null)
{
    Console.Error.WriteLine("Specify --netlist-dir, --fixture or a native/comparison option. Use --help for details.");
    return 2;
}

var json = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase, WriteIndented = true };

GateNetlist? netlist = netlistDirectory is null
    ? null
    : NetlistReader.LoadDirectory(netlistDirectory);

object? fixtureSummary = null;
GateFixture? fixture = null;
if (fixtureDirectory is not null)
{
    fixture = FixtureLoader.Load(fixtureDirectory);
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

object? nativeReport = null;
if (nativeProfile == "native")
{
    object? guestReport = null;
    if (guestMapPath is not null)
    {
        using JsonDocument guestDocument = JsonDocument.Parse(File.ReadAllBytes(guestMapPath));
        SortedDictionary<int, GuestVectorEntry> map = SupervisorAbi.LoadGuestMap(guestDocument.RootElement);
        string refusal;
        try
        {
            SupervisorAbi.PrepareInstalledDispatch(map.Keys.First(), map);
            refusal = "unexpected dispatch acceptance";
        }
        catch (GuestVectorUnavailableException error)
        {
            refusal = error.Message;
        }
        guestReport = new
        {
            schema = SupervisorAbi.GuestMapSchema,
            vectors = map.Values.Select(entry => new
            {
                vector = $"0x{entry.Vector:x}",
                entry = $"0x{entry.Entry:x}",
                opcode = entry.Opcode,
                status = entry.Status,
                guestWordsInstalled = entry.GuestWordsInstalled,
                returnIj = entry.ReturnIj,
                sha256 = entry.Sha256,
                evidence = entry.Evidence,
                wordCount = entry.Words.Count,
            }).ToArray(),
            extractedDispatchRefused = refusal,
            guestExecution = "refused: guest words are data only in this profile",
        };
    }

    object? hardwareReport = null;
    if (e70ControlHex is not null)
    {
        string text = e70ControlHex.StartsWith("0x", StringComparison.OrdinalIgnoreCase)
            ? e70ControlHex[2..] : e70ControlHex;
        ulong control = Convert.ToUInt64(text, 16);
        E70Transfer transfer = HardwareIo.DecodeE70(control);
        object? route;
        try
        {
            E70Exchange exchange = HardwareIo.PlanE70(transfer);
            route = new
            {
                kind = exchange.Route, unit = exchange.Unit,
                engineUnit = exchange.EngineUnitOrController,
                channel = exchange.Channel, controller = exchange.Controller,
                zone = exchange.Zone, sector = exchange.Sector,
                memoryAddress = exchange.MemAddress, isRead = exchange.IsRead,
                words = exchange.Words, wordsPlanned = exchange.WordsPlanned,
                readyBit = $"0x{exchange.ReadyBit:x}",
            };
        }
        catch (UnsupportedExtracodeException error)
        {
            route = new { refused = error.Reason };
        }
        hardwareReport = new
        {
            extracode = "*70",
            control = $"0x{control:x}",
            decoded = new
            {
                isRead = transfer.IsRead, physIo = transfer.PhysIo, sectIo = transfer.SectIo,
                rawSect = transfer.RawSect, unit = transfer.Unit, tract = transfer.Tract,
                sector = transfer.Sector, paragraph = transfer.Paragraph,
                memPage = transfer.MemPage, memAddress = transfer.MemAddress,
                words = transfer.Words, device = transfer.Device,
                mappedDisk = transfer.MappedDisk, rawValid = transfer.RawValid,
                zone = transfer.Zone, seek = transfer.Seek,
            },
            route,
        };
    }
    if (extracodeName is not null)
    {
        object decision;
        try
        {
            ExtracodeDecision accepted = HardwareIo.Dispatch(extracodeName, 0);
            decision = new { accepted = accepted.Accepted, halt = accepted.Halt, reason = accepted.Reason };
        }
        catch (UnsupportedExtracodeException error)
        {
            decision = new { accepted = false, refused = error.Reason };
        }
        hardwareReport = hardwareReport is null
            ? new { extracodes = new[] { decision } }
            : new { e70 = hardwareReport, extracodes = new[] { decision } };
    }

    ContractSelfTestResult? contracts = contractsSelfTest ? ContractSelfTest.Run() : null;
    object? bootReport = null;
    if (nativeBoot)
    {
        bootReport = RunNativeBoot(fixture!, nativeSteps, checkpointEvery, checkpointStart,
            observedCheckpointsOut, observedFinalOut, progressInterval);
    }
    nativeReport = new
    {
        profile = nativeProfile,
        guest = guestReport,
        hardwareIo = hardwareReport,
        contracts = contracts is null ? null : new
        {
            vectors = contracts.Vectors,
            outputSha256 = contracts.OutputSha256,
        },
        boot = bootReport,
        guestExecution = bootReport is null ? "refused" : "executed",
        hardwareOsBootProven = false,
        timingStatus = "unknown",
    };
}

CheckpointComparison? checkpointComparison = null;
if (observedCheckpoints is not null || referenceCheckpoints is not null)
{
    if (observedCheckpoints is null || referenceCheckpoints is null)
        throw new ArgumentException("checkpoint comparison needs both observed and reference paths");
    checkpointComparison = CheckpointComparer.CompareCheckpoints(observedCheckpoints, referenceCheckpoints);
}
FinalComparison? finalComparison = null;
if (observedFinal is not null || referenceFinal is not null)
{
    if (observedFinal is null || referenceFinal is null)
        throw new ArgumentException("final comparison needs both observed and reference paths");
    finalComparison = CheckpointComparer.CompareFinal(observedFinal, referenceFinal, fixture);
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
    native = nativeReport,
    checkpointComparison = checkpointComparison is null ? null : new
    {
        observedRecords = checkpointComparison.ObservedRecords,
        referenceRecords = checkpointComparison.ReferenceRecords,
        compared = checkpointComparison.Compared,
        verified = checkpointComparison.Verified,
        mismatches = checkpointComparison.Mismatches.Take(16).ToArray(),
        observedOnly = checkpointComparison.ObservedOnly,
        referenceOnly = checkpointComparison.ReferenceOnly,
    },
    finalComparison = finalComparison is null ? null : new
    {
        verified = finalComparison.Verified,
        mismatches = finalComparison.Mismatches.Take(16).ToArray(),
    },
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

static object RunNativeBoot(GateFixture fixture, int maxSteps, int checkpointEvery, int checkpointStart,
    string? checkpointsPath, string? finalPath, int progressEvery)
{
    var machine = new NativeMachine(fixture);
    using StreamWriter? checkpoints = CreateWriter(checkpointsPath);
    using StreamWriter? final = CreateWriter(finalPath);
    int checkpointsWritten = 0;
    int executed = 0;
    var watch = Stopwatch.StartNew();
    while (executed < maxSteps && !machine.Halted)
    {
        executed = machine.Step();
        if (checkpointEvery > 0 && executed >= checkpointStart
            && executed % checkpointEvery == 0 && checkpoints is not null)
        {
            machine.WriteCheckpoint(checkpoints, executed);
            checkpointsWritten++;
        }
        if (progressEvery > 0 && executed % progressEvery == 0 && executed < maxSteps)
        {
            Console.Error.WriteLine(
                $"[GateSim] native: {executed}/{maxSteps} half-steps, " +
                $"K={Convert.ToString(machine.CpuK & 0x7FFF, 8)}, " +
                $"elapsed={FormatDuration(watch.Elapsed)}");
        }
    }
    watch.Stop();
    if (final is not null) machine.WriteFinalState(final);

    string stopReason;
    if (machine.Fault is not null) stopReason = "fault";
    else if (machine.Unhandled.Count != 0) stopReason = "unhandled";
    else if (machine.Halted) stopReason = "stop";
    else stopReason = "step-limit";

    JsonElement cpu;
    using (JsonDocument document = JsonDocument.Parse(machine.CpuSnapshotJson()))
        cpu = document.RootElement.Clone();

    return new
    {
        requestedSteps = maxSteps,
        executedSteps = executed,
        checkpointsWritten,
        checkpointFile = checkpointsPath,
        finalFile = finalPath,
        halted = machine.Halted,
        stopReason,
        fault = machine.Fault,
        unhandledCount = machine.Unhandled.Count,
        unhandled = machine.Unhandled.Take(16).ToArray(),
        cpu,
        outputSha256 = machine.OutputSha256(),
        memorySha256 = machine.MemorySha256(),
        disk24Sha256 = machine.Disk24Sha256(),
        elapsedSeconds = watch.Elapsed.TotalSeconds,
    };
}

static StreamWriter? CreateWriter(string? path)
{
    if (path is null) return null;
    string fullPath = Path.GetFullPath(path);
    string? parent = Path.GetDirectoryName(fullPath);
    if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);
    return new StreamWriter(fullPath, false, new UTF8Encoding(false));
}

// Type declarations must follow every top-level statement in Program.cs.
readonly record struct CommandSeed(
    string Name, ulong Half, ulong Accumulator, ulong Y, ulong Mode,
    ulong MemoryWord, ulong M1, int Address, int Opcode)
{
    // Short half-words use opcode in bits 12..17 and the address in bits 0..11.
    // atx is opcode index 0, so its half is just the address.
    public int OperandWord => Address & 0x7;

    public ulong WordSeed(int word) =>
        word == OperandWord
            ? MemoryWord
            : (0xA5A5A5A5A5A5UL ^ ((ulong)word * 0x000100010001UL))
              & 0x3FFFFFFFFFFFFUL; // 50-bit mask
}
