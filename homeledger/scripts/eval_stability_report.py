"""
Reads data/eval_results_history.jsonl (appended by scripts/eval_agents.py on
every real, billed run) and reports each scenario's pass-rate STABILITY
across its full observed history -- not just the one-run-back comparison
eval_agents.py's own "DRIFT VS. PREVIOUS RUN" section prints.

Why this is a separate tool: a single run's pass/fail, or even a
comparison against the immediately previous run, can't distinguish
"chronically flaky" from "regressed once and recovered" from "hasn't been
run enough times to know anything." That distinction is exactly what
"robustly test the golden set to determine what to keep vs. deprecate"
needs an answer to -- a scenario that's flipped pass/fail across multiple
real runs (like the Maintenance agent's "nothing pending" scenario before
its calendar-dependent fixture bug was fixed) needs attention regardless
of what its most recent single run showed.

Coverage caveat -- read this before trusting any "stable" verdict below:
a scenario only accumulates history when a real eval run actually included
it, and homeledger-evals.yml runs are manual and frequently scoped to a
handful of scenarios via its scenario_labels input to control API cost,
not a full sweep of every scenario. A scenario with zero or one recorded
observation isn't "stable," it's unobserved -- reported as its own
category below rather than folded into "stable" where it would overstate
confidence the data doesn't support.

Run: python scripts/eval_stability_report.py
Needs: nothing -- reads the tracked history file, no API key or network.
"""

import json
import os
import sys
from collections import defaultdict
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import eval_agents  # noqa: E402 -- reused only for the canonical SCENARIOS list, not run

HISTORY_FILE = eval_agents.HISTORY_FILE


@dataclass
class Observation:
    timestamp: str
    model: str
    trials: int
    pass_rate: float


def load_history() -> list[dict]:
    if not os.path.exists(HISTORY_FILE):
        return []
    entries = []
    with open(HISTORY_FILE) as f:
        for line in f:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def build_observations(entries: list[dict]) -> dict[str, list[Observation]]:
    by_label: dict[str, list[Observation]] = defaultdict(list)
    for entry in entries:
        for label, rate in entry.get("scenario_pass_rates", {}).items():
            by_label[label].append(
                Observation(entry.get("timestamp", "?"), entry.get("model", "?"), entry.get("trials", 1), rate)
            )
    for obs_list in by_label.values():
        obs_list.sort(key=lambda o: o.timestamp)
    return by_label


def aggregate_rate(observations: list[Observation]) -> float:
    """Trial-weighted pass rate across every observed run -- a 5-trial run
    at 40% counts 5x as much as a 1-trial run at 0%, unlike a naive average
    of the per-run rates."""
    total_trials = sum(o.trials for o in observations)
    total_passes = sum(o.trials * o.pass_rate for o in observations)
    return total_passes / total_trials if total_trials else 0.0


def classify(observations: list[Observation]) -> str:
    if len(observations) < 2:
        return "insufficient data"
    rates = [o.pass_rate for o in observations]
    if min(rates) == max(rates):
        return "stable (always passed)" if rates[0] == 1.0 else (
            "stable (always failed)" if rates[0] == 0.0 else f"stable (steady at {rates[0]:.0%})"
        )
    return "volatile"


def _history_str(observations: list[Observation]) -> str:
    return " -> ".join(f"{o.pass_rate:.0%} ({o.trials} trial{'s' if o.trials != 1 else ''})" for o in observations)


def main() -> None:
    entries = load_history()
    if not entries:
        print(f"No history recorded yet in {HISTORY_FILE} -- run scripts/eval_agents.py at least once.")
        return

    observations_by_label = build_observations(entries)
    all_labels = [s.label for s in eval_agents.SCENARIOS]

    volatile, chronic_fail, stable, insufficient, never_observed = [], [], [], [], []
    for label in all_labels:
        obs = observations_by_label.get(label, [])
        if not obs:
            never_observed.append(label)
            continue
        verdict = classify(obs)
        if verdict == "volatile":
            volatile.append((label, obs))
        elif verdict == "stable (always failed)":
            chronic_fail.append((label, obs))
        elif verdict == "insufficient data":
            insufficient.append((label, obs))
        else:
            stable.append((label, obs, verdict))

    print(f"Pass-rate stability report from {len(entries)} recorded run(s) in {HISTORY_FILE}\n")

    if volatile:
        print(f"=== VOLATILE ({len(volatile)}) -- pass rate has changed across observed runs, most actionable ===")
        for label, obs in volatile:
            print(f"  {label}")
            print(f"    {_history_str(obs)}  (trial-weighted overall: {aggregate_rate(obs):.0%})")
        print()

    if chronic_fail:
        print(f"=== CHRONICALLY FAILING ({len(chronic_fail)}) -- every observed run failed; likely a real, persistent judgment gap or a broken scenario, not flakiness ===")
        for label, obs in chronic_fail:
            print(f"  {label}  ({len(obs)} runs, {_history_str(obs)})")
        print()

    if stable:
        print(f"=== STABLE ({len(stable)}) -- same pass rate across every observed run ===")
        for label, obs, verdict in stable:
            print(f"  {label}  ({verdict}, {len(obs)} runs)")
        print()

    if insufficient:
        print(f"=== INSUFFICIENT DATA ({len(insufficient)}) -- only 1 recorded run, too few to call stable ===")
        for label, obs in insufficient:
            print(f"  {label}  ({_history_str(obs)})")
        print()

    if never_observed:
        print(f"=== NEVER OBSERVED ({len(never_observed)}) -- no recorded run has ever included this scenario ===")
        for label in never_observed:
            print(f"  {label}")
        print()

    print("=" * 60)
    print(
        f"{len(volatile)} volatile, {len(chronic_fail)} chronically failing, {len(stable)} stable, "
        f"{len(insufficient)} with only 1 run, {len(never_observed)} never run, "
        f"out of {len(all_labels)} total scenarios."
    )
    if never_observed or insufficient:
        print(
            "\nMost of the golden set has little or no real-run history yet -- eval runs so far have "
            "mostly been scoped (via EVAL_SCENARIO_LABELS) to whatever was being actively debugged, not "
            "a full sweep. Run scripts/eval_agents.py without scenario_labels periodically to build "
            "real stability data across the whole suite; this report gets more useful every time that happens."
        )


if __name__ == "__main__":
    main()
