namespace EntityFX.Besm6.GateSim.Host;

/// <summary>
/// Microcode mnemonic metadata for reading a gate-owned 7-bit opcode latch.
/// This table is compile-time decode data only: no instruction is executed and
/// no NativeIsa method is called from the gate path.
/// </summary>
public static class GateOpcodeTable
{
    private static readonly string[] Names =
    [
        "atx", "stx", "mod", "xts", "a+x", "a-x", "x-a", "amx",
        "xta", "aax", "aex", "arx", "avx", "aox", "a/x", "a*x",
        "apx", "aux", "acx", "anx", "e+x", "e-x", "asx", "xtr",
        "rte", "yta", "ext", "*33", "e+n", "e-n", "asn", "ntr",
        "ati", "sti", "ita", "its", "mtj", "j+m", "*46", "*47",
        "*50", "*51", "*52", "*53", "*54", "*55", "*56", "*57",
        "*60", "*61", "*62", "*63", "*64", "*65", "*66", "*67",
        "*70", "*71", "*72", "*73", "*74", "*75", "*76", "*77",
        "*20", "*21", "utc", "wtc", "vtm", "utm", "uza", "u1a",
        "uj", "vjm", "ij", "stop", "vzm", "v1m", "*36", "vlm",
    ];

    public static int Count => Names.Length;

    public static string Name(int index) => index >= 0 && index < Names.Length
        ? Names[index]
        : $"index-{index}";
}
