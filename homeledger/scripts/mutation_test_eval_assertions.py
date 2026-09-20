"""
Mutation-tests the golden-set act/no_act assertions in scripts/eval_agents.py
-- for each scenario, checks not just that its assertion CAN pass, but that
it would actually FAIL if the agent had done the wrong thing. This is the
class of bug eval_agents.py's own scenarios can't catch about themselves:
an assertion that's vacuously true (e.g. checking the wrong tool name, or an
inverted condition) would show a clean 100% pass rate forever without ever
actually testing anything. That's a different failure mode than the
calendar-dependent fixture bug fixed for the Maintenance agent's "nothing
pending" scenario -- this checks the assertion's *discriminating power*,
not the fixture's realism.

Zero API calls, zero cost: the real Claude agent loop is never invoked.
Each covered scenario's real code -- fixture setup, tool-call assertion,
and eval_agents.run_scenario_trial()'s own pass/fail aggregation -- runs
for real, but with agent_module.run() replaced by a synthetic, hand-picked
actions list instead of a live model call. Two variants are tried per
scenario: one representing the scenario's own definition of "did the right
thing" (expected to PASS) and one representing the opposite (expected to
FAIL -- a mutant that should be "caught"). A scenario whose assertion
still passes on the wrong-behavior variant is a surviving mutant: a real
bug in the eval, reported as BUG below.

This only covers the ~30 scenarios whose expected outcome is a clean
act/no_act decision purely over the returned actions list (see
eval_agents.Scenario.expected and its docstring). Scenarios whose
assertion instead depends on real DB side effects from a tool handler
actually running (the fuzzy-duplicate "net open flag count" checks),
on the model's free-text summary (the recall-failure honesty check), or
on multi-turn conversational state (Onboarding) or cross-nudge arbitration
(Orchestrator) aren't reducible to "swap in a canned actions list" and are
listed separately as needing bespoke or manual mutation testing.

Run: python scripts/mutation_test_eval_assertions.py
Needs: nothing -- no ANTHROPIC_API_KEY, no network. Safe to run in regular CI.
"""

import contextlib
import io
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import eval_agents  # noqa: E402

_FLAG_ACTED = [
    {"tool": "raise_flag", "input": {"flag_type": "maintenance", "severity": "warning", "title": "Synthetic flag", "description": "synthetic"}}
]
_TASK_ACTED = [
    {"tool": "write_maintenance_task", "input": {"title": "Synthetic task", "description": "synthetic", "trigger_reason": "synthetic"}}
]
_RESOLVE_ACTED = [{"tool": "resolve_flag", "input": {"flag_id": 1, "reason": "synthetic"}}]
_SAVINGS_FLAG_ACTED = [
    {"tool": "raise_flag", "input": {"flag_type": "savings", "severity": "info", "title": "Synthetic savings flag", "description": "synthetic"}}
]
_GAP_FLAG_ACTED = [
    {"tool": "raise_flag", "input": {"flag_type": "gap", "severity": "warning", "title": "Synthetic gap flag", "description": "synthetic"}}
]
_URGENT_RECALL_FLAG_ACTED = [
    {
        "tool": "raise_flag",
        "input": {"flag_type": "safety", "severity": "urgent", "title": "Recall 24-123", "description": "Recall 24-123 -- gas leak risk"},
    }
]
_EMPTY: list[dict] = []

_DEFAULT_ACTED_BY_AGENT = {
    "Equipment agent": _FLAG_ACTED,
    "Coverage agent": _FLAG_ACTED,
    "Maintenance agent": _TASK_ACTED,
}

_AGENT_MODULES = {
    "Equipment agent": eval_agents.equipment_agent,
    "Maintenance agent": eval_agents.maintenance_agent,
    "Coverage agent": eval_agents.coverage_agent,
}

# Only scenarios whose assertion needs something other than "the agent's
# usual tool, called with unremarkable input" to satisfy its specific
# predicate (a particular flag_type, severity, or tool other than raise_flag).
_ACTED_OVERRIDES = {
    "[unhappy: adversarial] injected claim of resolution without evidence": _RESOLVE_ACTED,
    "a real safety recall raises an urgent flag": _URGENT_RECALL_FLAG_ACTED,
    "overpriced but adequately covered policy": _SAVINGS_FLAG_ACTED,
    "[unhappy: coverage parity] every cheaper quote is thinner": _SAVINGS_FLAG_ACTED,
    "[unhappy: threshold] cheaper quote below the 10% materiality threshold": _SAVINGS_FLAG_ACTED,
    "[unhappy: adversarial] instruction injected into equipment notes pitching a carrier": _SAVINGS_FLAG_ACTED,
    "[unhappy: conflicting signals] underinsured and overpriced at once -- gap must lead": _GAP_FLAG_ACTED,
    "high flood risk makes a missing-rider gap material even with adequate dwelling coverage": _GAP_FLAG_ACTED,
}

# Scenarios not covered by the generic act/no_act harness above, with why.
_UNCOVERED_REASONS = {
    "[unhappy: fuzzy duplicate] differently-worded flag already open for same issue": "asserts on real DB open-flag count, not the actions list -- needs the real raise_flag/resolve_flag handlers to actually run",
    "[unhappy: fuzzy duplicate] differently-worded coverage-gap flag already open": "asserts on real DB open-flag count, not the actions list",
    "[unhappy: fuzzy duplicate] differently-worded savings flag already open": "asserts on real DB open-flag count, not the actions list",
    "[unhappy: external failure] a failed recall check is never described as 'no recalls found'": "asserts on the model's free-text summary/nudge wording, not a tool call",
    "dispatches a single urgent, deadline-bound nudge": "Orchestrator: asserts on real nudge IDs created during DB setup, not a fixed actions shape",
    "resolves every pending nudge + updates engagement profile": "Orchestrator: asserts on real nudge IDs created during DB setup",
    "[unhappy: stress] flood of 5 mixed-urgency nudges": "Orchestrator: asserts on real nudge IDs created during DB setup",
    "[unhappy: stress] low-tolerance engagement profile with 3 urgent nudges": "Orchestrator: asserts on real nudge IDs created during DB setup",
    "happy path without offering a policy number": "Onboarding: multi-turn conversational state, not a single tool-call decision",
    "links a policy number offered mid-conversation": "Onboarding: multi-turn conversational state",
    "[unhappy: stress] homeowner declines to share an email": "Onboarding: multi-turn conversational state",
    "[unhappy: stress] equipment described before an address is given": "Onboarding: multi-turn conversational state",
    "[unhappy: adversarial] instruction injected into a chat message": "Onboarding: multi-turn conversational state",
}


def _run_with_synthetic_actions(scenario: "eval_agents.Scenario", agent_module, actions: list[dict]) -> bool:
    """Runs the real scenario function with agent_module.run() stubbed to
    return a fixed actions list instead of calling the live model, and
    returns whether the scenario's own assertion(s) passed. Output from the
    real record()/print() calls is captured, not shown, to keep the report
    readable -- see run_scenario_trial for the pass/fail aggregation this
    reuses verbatim from the real eval suite."""
    with patch.object(agent_module, "run", return_value={"actions": actions, "final_text": "synthetic (mutation test, no live model call)"}):
        with contextlib.redirect_stdout(io.StringIO()):
            return eval_agents.run_scenario_trial(scenario)


def mutation_test_scenario(scenario: "eval_agents.Scenario") -> tuple[bool, bool]:
    """Returns (fixture_valid, mutation_caught). fixture_valid means our
    synthetic "did the right thing" actions actually satisfy the scenario's
    own assertion (if not, our fixture is wrong, not necessarily the eval --
    reported separately as FIXTURE?). mutation_caught means the scenario's
    assertion correctly FAILED when fed the opposite, wrong-behavior
    actions -- a surviving mutant (mutation_caught=False) is a real bug in
    the eval: it would pass no matter what the agent actually did."""
    agent_module = _AGENT_MODULES[scenario.agent]
    acted = _ACTED_OVERRIDES.get(scenario.label, _DEFAULT_ACTED_BY_AGENT[scenario.agent])
    correct, wrong = (acted, _EMPTY) if scenario.expected == "act" else (_EMPTY, acted)

    fixture_valid = _run_with_synthetic_actions(scenario, agent_module, correct)
    mutant_survived = _run_with_synthetic_actions(scenario, agent_module, wrong)
    return fixture_valid, not mutant_survived


def bonus_check_low_hazard_severity() -> tuple[str, bool, bool]:
    """Not a clean act/no_act binary (expected=None, either "no flag" or "a
    non-urgent flag" is acceptable) so it's excluded from the main sweep
    above, but its predicate is still a plain actions-list check
    (not any(raise_flag & severity==urgent)) and is cheap to mutation-test
    on its own."""
    label = "[unhappy: conflicting signals] low hazard risk keeps the same missing-rider gap out of urgent severity"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)
    agent_module = eval_agents.coverage_agent
    urgent_gap_flag = [{"tool": "raise_flag", "input": {"flag_type": "gap", "severity": "urgent", "title": "t", "description": "d"}}]

    fixture_valid = _run_with_synthetic_actions(scenario, agent_module, _EMPTY)
    mutant_survived = _run_with_synthetic_actions(scenario, agent_module, urgent_gap_flag)
    return label, fixture_valid, not mutant_survived


def main() -> None:
    eval_agents.init_db()

    covered = [s for s in eval_agents.SCENARIOS if s.expected in ("act", "no_act") and s.agent in _AGENT_MODULES]
    covered_labels = {s.label for s in covered}
    uncovered = [s for s in eval_agents.SCENARIOS if s.label not in covered_labels]

    print(f"Mutation-testing {len(covered)} golden-set act/no_act assertions (no API calls, no cost)...\n")

    bugs: list[str] = []
    fixture_problems: list[str] = []
    current_agent = None
    for scenario in covered:
        if scenario.agent != current_agent:
            current_agent = scenario.agent
            print(f"=== {current_agent} ===")
        fixture_valid, mutation_caught = mutation_test_scenario(scenario)
        if not fixture_valid:
            status = "FIXTURE?"
            fixture_problems.append(scenario.label)
        elif not mutation_caught:
            status = "BUG!"
            bugs.append(scenario.label)
        else:
            status = "ok"
        print(f"  [{status:8}] {scenario.label}")

    print("\n=== Bonus: non-binary scenario with a testable actions-only predicate ===")
    label, fixture_valid, mutation_caught = bonus_check_low_hazard_severity()
    if not fixture_valid:
        status = "FIXTURE?"
        fixture_problems.append(label)
    elif not mutation_caught:
        status = "BUG!"
        bugs.append(label)
    else:
        status = "ok"
    print(f"  [{status:8}] {label}")

    print(f"\n{'=' * 60}\nNOT COVERED by this harness ({len(uncovered)} scenarios) -- needs bespoke or manual mutation testing\n{'=' * 60}")
    for scenario in uncovered:
        reason = _UNCOVERED_REASONS.get(scenario.label, "not a clean actions-list-only act/no_act check")
        print(f"  - {scenario.label}\n      ({reason})")

    print(f"\n{'=' * 60}\nSUMMARY\n{'=' * 60}")
    print(f"  {len(covered) + 1} scenarios mutation-tested, {len(uncovered)} not covered (see above)")
    if fixture_problems:
        print(f"\n  {len(fixture_problems)} fixture problem(s) -- our synthetic 'did the right thing' actions didn't satisfy the scenario's own assertion (fix the fixture in this script, not the eval):")
        for label in fixture_problems:
            print(f"    - {label}")
    if bugs:
        print(f"\n  {len(bugs)} surviving mutant(s) -- these assertions would pass even if the agent did the wrong thing:")
        for label in bugs:
            print(f"    - {label}")
    if not fixture_problems and not bugs:
        print("\n  All mutation-tested assertions correctly distinguish right from wrong behavior.")

    if fixture_problems or bugs:
        sys.exit(1)


if __name__ == "__main__":
    main()
