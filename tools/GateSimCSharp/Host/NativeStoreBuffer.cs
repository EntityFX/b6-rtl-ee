namespace EntityFX.Besm6.GateSim.Host;

/// <summary>
/// Explicit BRZ deferred-store model matching chips/pipeline_block.py and the
/// C# IHostMemory observation boundary.  This is a functional store buffer,
/// not a timing or electrical model.
/// </summary>
public sealed class NativeStoreBuffer
{
    private const int Capacity = 8;
    private const ulong Mask48 = 0xFFFF_FFFF_FFFFUL;
    private const ulong Mask50 = (1UL << 50) - 1;

    private readonly ulong[] _words = new ulong[Capacity];
    private readonly int[] _physical = new int[Capacity];
    private readonly int[] _versions = new int[Capacity];

    // MRU-first (slot, request tag), as in BakBrzBlock._recency.
    private readonly List<(int Slot, int Tag)> _recency = new();

    public int Count => _recency.Count;

    public ulong? Read(int address)
    {
        address &= 0x7FFF;
        int index = Find(address);
        if (index < 0) return null;
        (int slot, int tag) = _recency[index];
        if (index != 0)
        {
            _recency.RemoveAt(index);
            _recency.Insert(0, (slot, tag));
        }
        return _words[slot] & Mask48;
    }

    /// <summary>Accept a store; false means all slots are occupied.</summary>
    public bool Enqueue(int address, ulong raw)
    {
        address &= 0x7FFF;
        raw &= Mask50;
        int index = Find(address);
        if (index < 0 && _recency.Count >= Capacity) return false;
        int slot;
        if (index < 0)
        {
            var used = new bool[Capacity];
            foreach ((int occupied, _) in _recency) used[occupied] = true;
            slot = Array.FindIndex(used, value => !value);
            if (slot < 0) return false;
            _recency.Insert(0, (slot, address));
        }
        else
        {
            slot = _recency[index].Slot;
            _recency.RemoveAt(index);
            _recency.Insert(0, (slot, address));
        }
        _versions[slot]++;
        _words[slot] = raw;
        _physical[slot] = address;
        return true;
    }

    public bool FlushOldest(Memory48 memory)
    {
        if (_recency.Count == 0) return false;
        (int slot, int _) = _recency[^1];
        int physical = _physical[slot];
        ulong raw = _words[slot];
        int version = _versions[slot];
        memory.Write((uint)physical, raw);
        if (_versions[slot] != version) return false;
        int index = _recency.FindIndex(item => item.Slot == slot);
        if (index < 0) return false;
        _recency.RemoveAt(index);
        return true;
    }

    public void FlushAll(Memory48 memory)
    {
        while (FlushOldest(memory))
        {
        }
    }

    /// <summary>
    /// IHostMemory view used for checkpoints: physical words overlaid with the
    /// currently accepted BRZ values, keyed by request tag.
    /// </summary>
    public IReadOnlyDictionary<int, ulong> Overlay()
    {
        var result = new Dictionary<int, ulong>();
        foreach ((int slot, int tag) in _recency)
            result[tag & 0x7FFF] = _words[slot] & Mask48;
        return result;
    }

    private int Find(int address)
    {
        for (int index = 0; index < _recency.Count; index++)
            if (_recency[index].Tag == address) return index;
        return -1;
    }
}
