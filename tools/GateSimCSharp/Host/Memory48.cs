using System.Security.Cryptography;

namespace EntityFX.Besm6.GateSim.Host;

/// <summary>Minimal 48-bit word memory used only by the gate-simulator testbench.</summary>
public interface IMemory48
{
    uint Size { get; }
    ulong Read(uint address);
    void Write(uint address, ulong value);
}

/// <summary>Flat 32K x 48-bit host memory loaded from a CSharpBridge fixture.</summary>
public sealed class Memory48 : IMemory48
{
    private readonly ulong[] _words;

    public uint Size => (uint)_words.Length;

    public Memory48(uint size)
    {
        _words = new ulong[checked((int)size)];
    }

    public ulong Read(uint address)
    {
        if (address >= Size) throw new ArgumentOutOfRangeException(nameof(address));
        return _words[address] & 0xFFFFFFFFFFFFUL;
    }

    public void Write(uint address, ulong value)
    {
        if (address >= Size) throw new ArgumentOutOfRangeException(nameof(address));
        _words[address] = value & 0xFFFFFFFFFFFFUL;
    }

    /// <summary>Load the word48-be6 dump produced by CSharpBridge.</summary>
    public static Memory48 Load(ReadOnlySpan<byte> bytes, uint size)
    {
        if (bytes.Length != checked((int)size) * 6)
            throw new InvalidDataException(
                $"Memory dump has {bytes.Length} bytes; expected {size * 6}.");
        var memory = new Memory48(size);
        for (uint address = 0; address < size; address++)
        {
            int offset = checked((int)address * 6);
            ulong word = 0;
            for (int byteIndex = 0; byteIndex < 6; byteIndex++)
                word = (word << 8) | bytes[offset + byteIndex];
            memory.Write(address, word);
        }
        return memory;
    }

    public byte[] ToBytes()
    {
        var bytes = new byte[checked((int)Size) * 6];
        for (uint address = 0; address < Size; address++)
        {
            ulong word = Read(address);
            int offset = checked((int)address * 6);
            for (int byteIndex = 0; byteIndex < 6; byteIndex++)
                bytes[offset + byteIndex] = (byte)(word >> (40 - 8 * byteIndex));
        }
        return bytes;
    }

    public string Sha256() => Convert.ToHexString(SHA256.HashData(ToBytes())).ToLowerInvariant();
}
