# Demonstrating WebBench

1. Open the routing table. Explain why 166 correct at 460 units can look
   attractive on cost per win but fail a 90% success requirement.
2. Filter Evidence by search and Verify. Inspect holdout-search-03.
   Count the overlapping terms in the negated distractor. The scorer has an
   independent target list and will not excuse a plausible wrong answer.
3. Compare control and injected runs. Explain why a dataset change must
   invalidate a matched comparison and why self-comparison is a negative control.
4. Show tests/test_queue.py. Killing a worker can duplicate computation. Only
   the current lease owner can commit, with one result per run, case and tool.
   This does not ensure exactly-once billing, hence the separate probe path.
5. Show the rejected penalty. Calibration performance and cost did not improve.
   The tree added complexity without an observed gain. Prefer the lookup for now.

**What would change the conclusion?** If detecting the layout costs an extra
2.5 units on every task, all modeled savings disappear. If the mix shifts to
research-only work, the cheap tools may add no value. Test both before launch.

**How is this different from a live model evaluation?** All reported choices
are deterministic policies or seeded random baselines. The model protocol
requires budgeted runs and repeats across versions before attributing a
preference to an LLM. A null answer from the retrieval system is distinct from
an abstaining evaluator.

**What would you ship next?** Version the failures, add independent labeled
sites and measure downstream harm per missed fact. Test negation and invisible
characters in development before one fresh evaluation on unseen publishers.
Never optimize the headline by fixing the fourteen specific held-out examples.

## Live study demonstration

Open the public study and show the five-second tie. Move the time slider to
1,000 ms. Defuddle has the lower hosted median but misses four deadlines.
Switch to the first trial to show how Markdown.new also varied across runs.
Explain why the second trial was necessary and why a 401 is not evidence of
low extraction quality. Propose measuring deadline success on unseen domains
with repeated requests and a fixed cold-cache policy.
