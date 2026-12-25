"""
Reads data/eval_results_history.jsonl's scenario_usage field (real token
counts recorded per scenario by eval_agents.py's create_message-tracking
wrapper -- see scenario_usage/_tracking_create_message in that file) and
reports cost-per-signal: which scenarios are worth what they cost to run,
aggregated across every recorded run rather than just the last one.

"Signal" here means two real things this suite already knows about each
scenario, not a guess:
  - whether scripts/mutation_test_eval_assertions.py's harness covers this
    scenario at all (a clean act/no_act decision over the returned actions
    list) -- an assertion whose discriminating power has never even been
    checked is a bigger problem to spend real API money on than one that
    has been confirmed to actually catch wrong behavior
  - how many real runs (the same observation count
    scripts/eval_stability_report.py reports) have actually exercised it
    -- an expensive scenario nobody has ever actually run is money not
    yet spent for zero data collected, worth noticing either way

Token counts below are always real, recorded directly from each API
response's usage field. Dollar costs need a verified per-model price --
PRICING_USD_PER_MTOK in eval_agents.py is intentionally left blank for any
model without a filled-in entry rather than guessing, so a "n/a" $ column
means exactly that: no verified rate configured, not zero cost.

Run: python scripts/eval_cost_report.py
Needs: nothing -- reads the tracked history file, no API key or network.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import eval_agents  # noqa: E402
from eval_stability_report import build_observations, load_history  # noqa: E402

_MUTATION_COVERED_AGENTS = {"Equipment agent", "Maintenance agent", "Coverage agent", "Equipment agent (commerce)"}


def _is_mutation_covered(scenario: "eval_agents.Scenario") -> bool:
    return scenario.expected in ("act", "no_act") and scenario.agent in _MUTATION_COVERED_AGENTS


def aggregate_usage(entries: list[dict]) -> dict[str, dict]:
    usage_by_label: dict[str, dict] = {}
    for entry in entries:
        for label, usage in entry.get("scenario_usage", {}).items():
            bucket = usage_by_label.setdefault(label, {"input_tokens": 0, "output_tokens": 0, "api_calls": 0})
            bucket["input_tokens"] += usage.get("input_tokens", 0)
            bucket["output_tokens"] += usage.get("output_tokens", 0)
            bucket["api_calls"] += usage.get("api_calls", 0)
    return usage_by_label


def main() -> None:
    entries = load_history()
    if not entries:
        print(f"No history recorded yet in {eval_agents.HISTORY_FILE} -- run scripts/eval_agents.py at least once.")
        return

    usage_by_label = aggregate_usage(entries)
    if not usage_by_label:
        print(
            f"No scenario_usage data recorded in {eval_agents.HISTORY_FILE} yet -- this accounting was added "
            "after the run(s) currently in history. Run scripts/eval_agents.py again to start collecting real "
            "per-scenario token/cost data; this report fills in from there."
        )
        return

    observations_by_label = build_observations(entries)
    prices_known = eval_agents.settings.CLAUDE_MODEL in eval_agents.PRICING_USD_PER_MTOK

    rows = []
    for scenario in eval_agents.SCENARIOS:
        usage = usage_by_label.get(scenario.label)
        if usage is None:
            continue
        cost = eval_agents.scenario_cost_usd(usage)
        n_obs = len(observations_by_label.get(scenario.label, []))
        rows.append((scenario, usage, cost, n_obs))

    rows.sort(key=lambda r: r[2] if r[2] is not None else (r[1]["input_tokens"] + r[1]["output_tokens"]), reverse=True)

    print(f"Cost-per-signal report from {len(entries)} recorded run(s) in {eval_agents.HISTORY_FILE}\n")
    if not prices_known:
        print(
            f"No verified $ pricing configured for {eval_agents.settings.CLAUDE_MODEL} in "
            "eval_agents.py's PRICING_USD_PER_MTOK -- showing real token counts only, not a guessed $ figure.\n"
        )

    flagged = []
    for scenario, usage, cost, n_obs in rows:
        covered = _is_mutation_covered(scenario)
        cost_str = f"${cost:.4f}" if cost is not None else "n/a"
        flags = []
        if not covered:
            flags.append("not mutation-covered")
        if n_obs == 0:
            flags.append("never actually observed in history")
        flag_str = f"  <- {', '.join(flags)}" if flags else ""
        if flags:
            flagged.append(scenario.label)
        print(
            f"  {usage['api_calls']:>3} call(s)  {usage['input_tokens']:>6} in / {usage['output_tokens']:>5} out tok  "
            f"{cost_str:>8}  ({n_obs} obs)  {scenario.label}{flag_str}"
        )

    uncounted = len(eval_agents.SCENARIOS) - len(rows)

    print(f"\n{'=' * 60}\nSUMMARY\n{'=' * 60}")
    print(f"  {len(rows)} of {len(eval_agents.SCENARIOS)} scenarios have recorded usage data ({uncounted} not yet run since this accounting shipped).")
    if flagged:
        print(
            f"\n  {len(flagged)} scenario(s) flagged above -- spending real API cost without either a "
            "mutation-confirmed assertion or actual observed run history backing them. Worth a closer look "
            "before assuming they're pulling their weight."
        )
    else:
        print("\n  Every scenario with recorded usage is either mutation-covered or has real observed history.")


if __name__ == "__main__":
    main()
