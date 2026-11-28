namespace EntityFX.Besm6.GateSim;

/// <summary>
/// Explicit tick boundary. The current graph is combinational; a tick evaluates
/// NAND logic once and then exposes a stable output snapshot. Sequential capture
/// will be attached here when DFF records are added to the export format.
/// </summary>
public sealed class GateClock
{
    private readonly GateEvaluator _evaluator;

    public GateClock(GateEvaluator evaluator)
    {
        _evaluator = evaluator ?? throw new ArgumentNullException(nameof(evaluator));
    }

    public long Ticks { get; private set; }

    public void Tick()
    {
        _evaluator.Evaluate();
        Ticks++;
    }
}
