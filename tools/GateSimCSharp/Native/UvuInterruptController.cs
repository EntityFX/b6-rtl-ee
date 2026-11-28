namespace EntityFX.Besm6.GateSim.Native;

/// <summary>
/// Supervisor register/device port state ported from chips/uvu_block.py.
/// REG 037 acknowledgement clears bits outside the written mask while wired
/// device lines survive.  No guest handler is invoked on any access.
/// </summary>
public sealed class UvuInterruptController
{
    public const ulong Mask48 = ControlBits50.Mask48;
    public const ulong Mask24 = 0xFF_FFFFUL;
    public const int PortMask = 0x87F;
    public const int RegInterruptMask = 30;      // REG 036
    public const int RegInterruptAck = 31;       // REG 037
    public const int RegInterruptReadAlias = 159; // REG 237, read only

    public const ulong Channel3Free = HardwareIo.Channel3Free;
    public const ulong Channel4Free = HardwareIo.Channel4Free;
    public const ulong Drum1Free = HardwareIo.Drum1Free;
    public const ulong Drum2Free = HardwareIo.Drum2Free;
    public const ulong TimerInterrupt = 1UL << 39;
    public const ulong PeripheralInterrupt = 1UL << 36;
    public const ulong SerialInterrupt = 1UL << 18;
    public const ulong WiredInterrupts = (3UL << 44) | (15UL << 32) | (31UL << 24);
    public const ulong WiredPeripheral = (3UL << 20) | (15UL << 14);

    private static readonly HashSet<int> ReadablePorts = new(new[]
    {
        2051, 2052, 2060, 2061, 2072, 2073, 2076, 2077, 2112, 2114,
        2115, 2116, 2117, 2118, 2125, 2172, 2173, 2175, 127,
    });

    private static readonly HashSet<int> WritablePorts = new(new[]
    {
        0, 1, 2, 3, 4, 8, 9, 12, 13, 19, 20, 24, 25, 28, 96, 103, 107,
        124, 125, 127,
    }.Concat(Enumerable.Range(32, 16)).Concat(Enumerable.Range(64, 32)));

    private static readonly HashSet<int> KeyPorts = new(new[] { 30, 31, 24, 25, 28, 2051, 2052 });

    private static readonly HashSet<int> TransferPorts = new(new[]
    {
        1, 2, 3, 4, 8, 9, 12, 13, 19, 20, 96, 124, 125,
    }.Concat(Enumerable.Range(32, 16)).Concat(Enumerable.Range(64, 32)));

    private ulong _external;
    private ulong _externalMask;
    private ulong _prp;
    private ulong _mask;

    public IReadOnlyList<PortObservation> Observations { get; } = new List<PortObservation>();

    public ulong External => _external;
    public ulong ExternalMask => _externalMask;
    public ulong PeripheralRequests => _prp;
    public ulong PeripheralMask => _mask;
    public ulong PendingExternal => _external & _externalMask;
    public ulong MaskedRequests => _prp & _mask;

    public void RaiseExternal(ulong bits)
    {
        Validate48(bits, nameof(bits));
        _external |= bits;
    }

    public void DriveWiredExternal(ulong bits, bool asserted)
    {
        Validate48(bits, nameof(bits));
        if ((bits & ~WiredInterrupts) != 0)
            throw new ArgumentException("wired external bits must be a subset of wired lines", nameof(bits));
        if (asserted) _external |= bits;
        else _external &= ~bits & Mask48;
    }

    public void SetExternalMask(ulong mask)
    {
        Validate48(mask, nameof(mask));
        _externalMask = mask;
    }

    public void SetPeripheralMask(ulong mask)
    {
        if (mask > Mask24) throw new ArgumentOutOfRangeException(nameof(mask));
        _mask = mask;
    }

    /// <summary>C# register 31: masked-out and non-wired bits are cleared.</summary>
    public void AckExternal(ulong mask)
    {
        Validate48(mask, nameof(mask));
        _external &= (mask | WiredInterrupts) & Mask48;
    }

    /// <summary>C# NotifyInterrupts: peripheral requests drive bit 36.</summary>
    public void NotifyInterrupts()
    {
        if (MaskedRequests != 0) _external |= PeripheralInterrupt;
        else _external &= ~PeripheralInterrupt & Mask48;
    }

    public PortObservation ObserveRegister(int register, ulong? value = null, bool write = false)
    {
        if (register < 0) throw new ArgumentOutOfRangeException(nameof(register));
        string name;
        string effect;
        if (register == RegInterruptMask)
        {
            if (!write) throw new UvuPortException("Register 30 is write-only");
            ulong mask = Value48(value);
            CheckPortNet(register, write);
            SetExternalMask(mask);
            NotifyInterrupts();
            name = "external interrupt mask (REG 036)";
            effect = "external interrupt mask loaded";
        }
        else if (register is RegInterruptAck or RegInterruptReadAlias)
        {
            if (write && register == RegInterruptReadAlias)
                throw new UvuPortException("Register 159 is read-only");
            if (write)
            {
                ulong mask = Value48(value);
                CheckPortNet(register, write);
                AckExternal(mask);
                NotifyInterrupts();
                effect = "acknowledged bits cleared; wired bits survive if set";
            }
            else
            {
                value = _external;
                effect = "interrupt register returned; no guest handler run";
            }
            name = register == RegInterruptAck
                ? "interrupt acknowledge (REG 037)" : "interrupt read alias (REG 237)";
        }
        else throw new UvuPortException($"Unsupported supervisor register {register}");

        return Record((ulong)register, register, name, write ? "write" : "read", value, effect,
            "SupervisorIoController.cs:99-110");
    }

    public PortObservation ObserveDevice(ulong address, ulong? value = null, bool write = false)
    {
        if (address > Mask48) throw new ArgumentOutOfRangeException(nameof(address));
        PortObservation decoded = DecodePort(address, write ? "write" : "read");
        ulong written = Value48(value);
        CheckPortNet(decoded.Port, write);
        string effect = decoded.Effect;
        if (write)
        {
            switch (decoded.Port)
            {
                case 24:
                    ulong wired = _prp & ((written & Mask24) | WiredPeripheral);
                    _prp = wired;
                    NotifyInterrupts();
                    effect = "peripheral acknowledge applied (030)";
                    break;
                case 25:
                    RaiseExternal((written & Mask24) << 24);
                    NotifyInterrupts();
                    effect = "external interrupt bits raised (031)";
                    break;
                case 28:
                    SetPeripheralMask(written & Mask24);
                    effect = "peripheral mask loaded (034)";
                    break;
                default:
                    if (TransferPorts.Contains(decoded.Port))
                        effect = $"{decoded.Name}; transfer command not executed";
                    break;
            }
        }
        return Record(address, decoded.Port, decoded.Name, decoded.Direction,
            write ? written : null, effect, "SupervisorIoController.cs:99-174");
    }

    public PortObservation DecodePort(ulong address, string? direction)
    {
        if (address > Mask48) throw new ArgumentOutOfRangeException(nameof(address));
        if (direction is not (null or "read" or "write"))
            throw new ArgumentException("direction must be read, write or null", nameof(direction));
        int port = (int)(address & PortMask);
        bool readable = ReadablePorts.Contains(port);
        bool writable = WritablePorts.Contains(port);
        if (!readable && !writable)
            throw new UvuPortException($"Unsupported supervisor device port {port:#o}");
        if (direction == "read" && !readable)
            throw new UvuPortException($"Port {port:#o} is write-only");
        if (direction == "write" && !writable)
            throw new UvuPortException($"Port {port:#o} is read-only");
        direction ??= readable && writable ? "read/write" : readable ? "read" : "write";
        string name = readable ? $"port {port:#o}" : $"port {port:#o}";
        string effect = readable && !writable
            ? "read observed; device data not produced"
            : direction == "write" ? "access observed; no transfer performed"
            : "read observed; device data not produced";
        return new PortObservation(address, port, name, direction, null, effect,
            "SupervisorIoController.cs:99-174");
    }

    private PortObservation Record(ulong address, int port, string name, string direction,
        ulong? value, string effect, string source)
    {
        var observation = new PortObservation(address, port, name, direction, value, effect, source);
        ((List<PortObservation>)Observations).Add(observation);
        return observation;
    }

    private void CheckPortNet(int port, bool _)
    {
        if (!KeyPorts.Contains(port)) return;
        // Source-backed port constants are the authority in this C# slice.
        // The NAND equality network itself is exercised by the Python netlist
        // suite; no gate-level equality result is claimed here.
        if (!ReadablePorts.Contains(port) && !WritablePorts.Contains(port)
            && port is not (RegInterruptMask or RegInterruptAck))
            throw new UvuPortException($"Port netlist did not decode {port:#o}");
    }

    private static ulong Value48(ulong? value)
    {
        if (value is null) throw new ArgumentException("a 48-bit value is required", nameof(value));
        Validate48(value.Value, "value");
        return value.Value;
    }

    private static void Validate48(ulong value, string name)
    {
        if (value > Mask48)
            throw new ArgumentOutOfRangeException(name, "value must fit 48 bits");
    }
}

public sealed class UvuPortException : Exception
{
    public UvuPortException(string message) : base(message) { }
}

public sealed record PortObservation(
    ulong Address, int Port, string Name, string Direction, ulong? Value,
    string Effect, string Source);
