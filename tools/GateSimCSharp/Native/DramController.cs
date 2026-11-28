namespace EntityFX.Besm6.GateSim.Native;

/// <summary>
/// Logical DRAM request scheduler ported from chips/memory_refresh.py plus an
/// explicit logical RAS/CAS/WE event trace.  Constants are deterministic
/// project assumptions, NOT K565RU5 passport values.  No word is moved here:
/// a grant is permission for a caller-owned data path.  Timing status remains
/// unknown because no electrical durations or pin mapping are implied.
/// </summary>
public sealed record MemoryArbiterConfig(
    int Banks = 8,
    int RowsPerBank = 64,
    int RefreshIntervalTicks = 64,
    int RefreshDurationTicks = 2,
    int CpuDurationTicks = 1,
    int QueueCapacity = 16)
{
    public const int MemoryWords = 32768;

    public int RefreshRows => checked(Banks * RowsPerBank);
    public int RowWords => MemoryWords / RefreshRows;

    public MemoryArbiterConfig Validated()
    {
        foreach ((string name, int value) in new[]
        {
            ("banks", Banks), ("rows_per_bank", RowsPerBank),
            ("refresh_interval_ticks", RefreshIntervalTicks),
            ("refresh_duration_ticks", RefreshDurationTicks),
            ("cpu_duration_ticks", CpuDurationTicks),
            ("queue_capacity", QueueCapacity),
        })
        {
            if (value < 1) throw new ArgumentException($"{name} must be positive");
        }
        if (Banks * RowsPerBank > MemoryWords || MemoryWords % RefreshRows != 0)
            throw new ArgumentException("banks * rows_per_bank must divide 32K words exactly");
        return this;
    }
}

public sealed record RefreshTarget(int Index, int Bank, int Row);
public sealed record MemoryGrant(
    string Kind, int? Address, int Bank, int Row, int StartTick, int DoneTick,
    int? RefreshIndex = null);
public sealed record DramEvent(
    string Signal, int Tick, string Kind, int Bank, int Row, int? Column, bool WriteEnable,
    int? Address);

public sealed class RefreshController
{
    private readonly MemoryArbiterConfig _config;
    public int TicksSinceRefresh { get; private set; }
    public int RefreshIndex { get; private set; }
    public int Epoch { get; private set; }
    public bool ManualRequest { get; private set; }
    public int Grants { get; private set; }

    public RefreshController(MemoryArbiterConfig? config = null)
    {
        _config = (config ?? new MemoryArbiterConfig()).Validated();
    }

    public bool Due => ManualRequest || TicksSinceRefresh >= _config.RefreshIntervalTicks;
    public RefreshTarget NextTarget() =>
        new(RefreshIndex, RefreshIndex % _config.Banks, RefreshIndex / _config.Banks);

    public bool Request()
    {
        bool newly = !ManualRequest;
        ManualRequest = true;
        return newly;
    }

    public void AdvanceTick() => TicksSinceRefresh++;

    public RefreshTarget Take()
    {
        if (!Due) throw new InvalidOperationException("no refresh request is due");
        RefreshTarget target = NextTarget();
        TicksSinceRefresh = 0;
        ManualRequest = false;
        Grants++;
        RefreshIndex++;
        if (RefreshIndex == _config.RefreshRows)
        {
            RefreshIndex = 0;
            Epoch++;
        }
        return target;
    }
}

/// <summary>One FIFO of CPU requests plus a periodic refresh requester.</summary>
public sealed class MemoryArbiter
{
    public const string Read = "read";
    public const string Write = "write";
    public const string RefreshKind = "refresh";
    public const string Cpu = "cpu";

    private static readonly string[] RequestKinds = { Read, Write };

    private readonly MemoryArbiterConfig _config;
    private readonly Queue<(string Kind, int Address)> _queue = new();

    public MemoryArbiter(MemoryArbiterConfig? config = null)
    {
        _config = (config ?? new MemoryArbiterConfig()).Validated();
        Refresh = new RefreshController(_config);
    }

    public RefreshController Refresh { get; }
    public MemoryArbiterConfig Config => _config;
    public int Now { get; private set; }
    public int PendingCpu => _queue.Count;
    public int Pending => PendingCpu + (Refresh.Due ? 1 : 0);
    public bool Busy => Now < _busyUntil;
    public int Grants { get; private set; }
    public int CpuGrants { get; private set; }
    public int ReadGrants { get; private set; }
    public int WriteGrants { get; private set; }
    public int Stalls { get; private set; }
    public int CpuStalls { get; private set; }
    public int RefreshStalls { get; private set; }
    public int RejectedEnqueues { get; private set; }
    public MemoryGrant? LastGrant { get; private set; }

    private int _busyUntil;

    public (int Bank, int Row) Locate(int address)
    {
        if (address is < 0 or > 0x7FFF)
            throw new ArgumentOutOfRangeException(nameof(address));
        return (address % _config.Banks, address / _config.Banks / _config.RowWords);
    }

    public bool Enqueue(string kind, int address)
    {
        if (!RequestKinds.Contains(kind))
            throw new ArgumentException($"unknown request kind: {kind}", nameof(kind));
        _ = Locate(address);
        if (_queue.Count >= _config.QueueCapacity)
        {
            RejectedEnqueues++;
            return false;
        }
        _queue.Enqueue((kind, address));
        return true;
    }

    public bool EnqueueRead(int address) => Enqueue(Read, address);
    public bool EnqueueWrite(int address) => Enqueue(Write, address);

    public MemoryGrant? Tick()
    {
        Refresh.AdvanceTick();
        bool cpuWaiting = _queue.Count > 0;
        bool refreshWaiting = Refresh.Due;

        if (Now < _busyUntil)
        {
            if (cpuWaiting) CpuStalls++;
            if (refreshWaiting) RefreshStalls++;
            if (cpuWaiting || refreshWaiting) Stalls++;
            Now++;
            return null;
        }

        if (refreshWaiting)
        {
            RefreshTarget target = Refresh.Take();
            var grant = new MemoryGrant(RefreshKind, null, target.Bank, target.Row,
                Now, Now + _config.RefreshDurationTicks, target.Index);
            _busyUntil = grant.DoneTick;
            Grants++;
            LastGrant = grant;
            if (cpuWaiting)
            {
                CpuStalls++;
                Stalls++;
            }
            Now++;
            return grant;
        }

        if (cpuWaiting)
        {
            (string kind, int address) = _queue.Dequeue();
            (int bank, int row) = Locate(address);
            var grant = new MemoryGrant(kind, address, bank, row,
                Now, Now + _config.CpuDurationTicks);
            _busyUntil = grant.DoneTick;
            Grants++;
            CpuGrants++;
            if (kind == Read) ReadGrants++;
            else WriteGrants++;
            LastGrant = grant;
            Now++;
            return grant;
        }

        Now++;
        return null;
    }

    public IReadOnlyList<MemoryGrant> Drain(int maxTicks = 100_000)
    {
        if (maxTicks < 0) throw new ArgumentOutOfRangeException(nameof(maxTicks));
        var grants = new List<MemoryGrant>();
        int executed = 0;
        while (PendingCpu > 0 || Busy)
        {
            if (executed >= maxTicks)
                throw new InvalidOperationException("arbitration tick limit exceeded");
            MemoryGrant? grant = Tick();
            executed++;
            if (grant is not null) grants.Add(grant);
        }
        return grants;
    }
}

/// <summary>
/// Logical RAS/CAS/WE trace around the canonical arbiter.  RAS is emitted on
/// the grant tick; CAS is emitted at the grant's logical done tick.  Column is
/// a project-level interleave, not a DRAM pin mapping.
/// </summary>
public sealed class DramController
{
    private readonly MemoryArbiter _arbiter;
    private readonly List<DramEvent> _events = new();

    public DramController(MemoryArbiterConfig? config = null)
    {
        _arbiter = new MemoryArbiter(config);
    }

    public MemoryArbiter Arbiter => _arbiter;
    public IReadOnlyList<DramEvent> Events => _events;

    public bool EnqueueRead(int address) => _arbiter.EnqueueRead(address);
    public bool EnqueueWrite(int address) => _arbiter.EnqueueWrite(address);
    public bool RequestRefresh() => _arbiter.Refresh.Request();

    public MemoryGrant? Tick()
    {
        MemoryGrant? grant = _arbiter.Tick();
        if (grant is null) return null;
        int column = grant.Address is int address
            ? address % _arbiter.Config.RowWords
            : (grant.RefreshIndex ?? 0) % _arbiter.Config.RowWords;
        bool writeEnable = grant.Kind == MemoryArbiter.Write;
        _events.Add(new DramEvent("ras", grant.StartTick, grant.Kind,
            grant.Bank, grant.Row, null, writeEnable, grant.Address));
        _events.Add(new DramEvent("cas", grant.DoneTick, grant.Kind,
            grant.Bank, grant.Row, column, writeEnable, grant.Address));
        return grant;
    }

    public IReadOnlyList<MemoryGrant> Drain(int maxTicks = 100_000)
    {
        var grants = new List<MemoryGrant>();
        int executed = 0;
        while (_arbiter.PendingCpu > 0 || _arbiter.Busy)
        {
            if (executed >= maxTicks)
                throw new InvalidOperationException("arbitration tick limit exceeded");
            MemoryGrant? grant = Tick();
            executed++;
            if (grant is not null) grants.Add(grant);
        }
        return grants;
    }
}
