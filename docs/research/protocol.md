# Protocol, before execution

Decision: which retrieval path can meet a catalog team's accuracy target at
least modeled resource cost? A failed or unsupported answer costs a task,
including an unnecessary abstention. Compare a cheap selector/keyword baseline,
semantic markup plus field parsing, and a more expensive reconciliation path.
Use fixed hypothetical costs 1, 3, 6 units. No conversion to money.

H1: In a mix of simple pages and exceptions, a calibrated router can save at
least 20% of units vs always using reconciliation with at most 5 percentage
points lower observed task success. Report paired outcomes and uncertainty.
H2: First-listed routing will change with order. Evidence-based routing should
be invariant to order and pseudonyms when scores are tied by cost.
H3: Removing a supported markup family will trigger a regression on matched tasks.

Optimize only a scalar penalty on development data, guard against calibration
loss, then freeze before scoring holdout. Compare with random, fixed, rules and
a lightweight classifier of tool success. Never present simulation as LLM behavior.
Seeds, splits and the test design are public. Template overlap limits generalization.
