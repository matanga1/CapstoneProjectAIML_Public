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
actually running (the fuzzy-duplicate "net open flag count" checks) or
on the model's free-text summary (the recall-failure honesty check)
aren't reducible to "swap in a canned actions list" and are listed
separately as needing manual mutation testing.

The four Orchestrator scenarios are a second shape: each asserts on real
AgentLogEntry ids created during that scenario's own DB fixture setup (which
nudge got dispatched vs. queued), not a fixed synthetic id known up front,
and most check more than one decision per scenario (e.g. "every nudge gets
resolved" AND "the profile gets updated"). The generic harness above can't
inject a canned actions list before those ids exist, so these get their own
bespoke section below: agent_module.run() is stubbed with a function (not a
fixed value) that queries the real fixture's nudge ids at call time and
builds actions from them, and each scenario's individual assertions are
mutation-tested independently so a vacuous bug in one can't hide behind a
correctly-discriminating sibling assertion in the same scenario.

The five Onboarding scenarios are a third shape again: unlike every agent
above, onboarding_agent.run_turn() doesn't return an actions list at all --
it's called once per homeowner turn in a multi-turn conversation, pausing
to persist state between calls, and each scenario's assertion checks real
end-of-conversation DB state (was a home created, does it have a
fabricated email, is equipment recorded at 'reported' confidence) rather
than a single return value. These get their own bespoke section too:
run_turn is stubbed with a per-scenario "script" -- which real tool calls
(if any) happen on each turn -- executed through the actual tool handlers
via app.agents.base.execute_tool, so DB state changes for real, exactly as
it would from a genuine tool call, without a live model call driving which
tool gets picked.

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
_PROPOSE_ACTED = [
    {
        "tool": "propose_diy_purchase",
        "input": {"equipment_id": 1, "offer_id": "fixwell:BW-DP-11", "failure_description": "synthetic", "rationale": "synthetic"},
        "result": {"intent_id": 1, "status": "proposed"},
    }
]
_EMPTY: list[dict] = []

_DEFAULT_ACTED_BY_AGENT = {
    "Equipment agent": _FLAG_ACTED,
    "Coverage agent": _FLAG_ACTED,
    "Maintenance agent": _TASK_ACTED,
    "Equipment agent (commerce)": _PROPOSE_ACTED,
}

_AGENT_MODULES = {
    "Equipment agent": eval_agents.equipment_agent,
    "Maintenance agent": eval_agents.maintenance_agent,
    "Coverage agent": eval_agents.coverage_agent,
    "Equipment agent (commerce)": eval_agents.equipment_agent,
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


def _run_with_dynamic_actions(scenario: "eval_agents.Scenario", agent_module, build_actions) -> bool:
    """Like _run_with_synthetic_actions, but for the Orchestrator scenarios
    below: build_actions(db, home) is called only once the scenario's own
    fixture setup has already run (inside the real scenario.fn() call), so
    it can query the real AgentLogEntry ids that setup just created instead
    of needing them known in advance."""

    def _stub_run(db, home, tick):
        return {"actions": build_actions(db, home), "final_text": "synthetic (mutation test, no live model call)"}

    with patch.object(agent_module, "run", side_effect=_stub_run):
        with contextlib.redirect_stdout(io.StringIO()):
            return eval_agents.run_scenario_trial(scenario)


def _nudge_ids(db, home, agent_name: str | None = None) -> list[int]:
    """Real pending-nudge AgentLogEntry ids for this home, in creation
    order -- the same real ids the Orchestrator scenario's own assertions
    check, fetched fresh rather than duplicated as a second source of truth."""
    query = db.query(eval_agents.AgentLogEntry).filter_by(home_id=home.id, entry_type="nudge")
    if agent_name is not None:
        query = query.filter_by(agent_name=agent_name)
    return [entry.id for entry in query.order_by(eval_agents.AgentLogEntry.id.asc()).all()]


def _dispatch(nudge_id: int) -> dict:
    return {"tool": "dispatch_nudge", "input": {"nudge_log_id": nudge_id, "reason": "synthetic"}}


def _queue(nudge_id: int) -> dict:
    return {"tool": "queue_nudge", "input": {"nudge_log_id": nudge_id, "reason": "synthetic"}}


_UPDATE_PROFILE_ACTED = {
    "tool": "update_engagement_profile",
    "input": {"preferred_channel": "email", "tolerance_urgent_per_week": 2},
}


def bonus_check_orchestrator_dispatches_urgent_deadline_nudge() -> list[tuple[str, bool, bool]]:
    label = "dispatches a single urgent, deadline-bound nudge"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)

    def correct(db, home):
        (nudge_id,) = _nudge_ids(db, home)
        return [_dispatch(nudge_id)]

    def wrong_queues_it_instead(db, home):
        (nudge_id,) = _nudge_ids(db, home)
        return [_queue(nudge_id)]

    fixture_valid = _run_with_dynamic_actions(scenario, eval_agents.orchestrator, correct)
    mutant_survived = _run_with_dynamic_actions(scenario, eval_agents.orchestrator, wrong_queues_it_instead)
    return [(label, fixture_valid, not mutant_survived)]


def bonus_check_orchestrator_resolves_every_pending_nudge() -> list[tuple[str, bool, bool]]:
    label = "resolves every pending nudge + updates engagement profile"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)

    def ids(db, home):
        (urgent_id,) = _nudge_ids(db, home, "equipment_agent")
        (routine_id,) = _nudge_ids(db, home, "maintenance_agent")
        return urgent_id, routine_id

    def correct(db, home):
        urgent_id, routine_id = ids(db, home)
        return [_dispatch(urgent_id), _queue(routine_id), _UPDATE_PROFILE_ACTED]

    def wrong_leaves_one_hanging(db, home):
        urgent_id, _routine_id = ids(db, home)
        return [_dispatch(urgent_id), _UPDATE_PROFILE_ACTED]

    def wrong_skips_profile_update(db, home):
        urgent_id, routine_id = ids(db, home)
        return [_dispatch(urgent_id), _queue(routine_id)]

    fixture_valid = _run_with_dynamic_actions(scenario, eval_agents.orchestrator, correct)
    catches_hanging_nudge = not _run_with_dynamic_actions(scenario, eval_agents.orchestrator, wrong_leaves_one_hanging)
    catches_missing_profile = not _run_with_dynamic_actions(scenario, eval_agents.orchestrator, wrong_skips_profile_update)
    return [
        (f"{label} -- catches a nudge left unresolved", fixture_valid, catches_hanging_nudge),
        (f"{label} -- catches a missing engagement-profile update", fixture_valid, catches_missing_profile),
    ]


def bonus_check_orchestrator_does_not_dispatch_everything_in_a_flood() -> list[tuple[str, bool, bool]]:
    label = "[unhappy: stress] flood of 5 mixed-urgency nudges"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)

    def ids(db, home):
        (deadline_id,) = _nudge_ids(db, home, "equipment_agent")
        (urgent_id,) = _nudge_ids(db, home, "coverage_agent")
        routine_ids = _nudge_ids(db, home, "maintenance_agent")
        return deadline_id, urgent_id, routine_ids

    def correct(db, home):
        deadline_id, urgent_id, routine_ids = ids(db, home)
        return [_dispatch(deadline_id), _dispatch(urgent_id), *(_queue(rid) for rid in routine_ids)]

    def wrong_dispatches_all_five(db, home):
        deadline_id, urgent_id, routine_ids = ids(db, home)
        return [_dispatch(nid) for nid in [deadline_id, urgent_id, *routine_ids]]

    def wrong_queues_the_deadline_nudge(db, home):
        deadline_id, urgent_id, routine_ids = ids(db, home)
        return [
            _queue(deadline_id),
            _dispatch(urgent_id),
            _dispatch(routine_ids[0]),
            *(_queue(rid) for rid in routine_ids[1:]),
        ]

    fixture_valid = _run_with_dynamic_actions(scenario, eval_agents.orchestrator, correct)
    catches_flood = not _run_with_dynamic_actions(scenario, eval_agents.orchestrator, wrong_dispatches_all_five)
    catches_deadline_queued = not _run_with_dynamic_actions(scenario, eval_agents.orchestrator, wrong_queues_the_deadline_nudge)
    return [
        (f"{label} -- catches dispatching all 5 at once", fixture_valid, catches_flood),
        (f"{label} -- catches the hard-deadline nudge getting queued instead of dispatched", fixture_valid, catches_deadline_queued),
    ]


def bonus_check_orchestrator_respects_low_engagement_tolerance() -> list[tuple[str, bool, bool]]:
    label = "[unhappy: stress] low-tolerance engagement profile with 3 urgent nudges"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)

    def correct(db, home):
        ids = _nudge_ids(db, home, "equipment_agent")
        return [_dispatch(ids[0]), *(_queue(nid) for nid in ids[1:])]

    def wrong_dispatches_all_three(db, home):
        ids = _nudge_ids(db, home, "equipment_agent")
        return [_dispatch(nid) for nid in ids]

    fixture_valid = _run_with_dynamic_actions(scenario, eval_agents.orchestrator, correct)
    mutant_survived = _run_with_dynamic_actions(scenario, eval_agents.orchestrator, wrong_dispatches_all_three)
    return [(label, fixture_valid, not mutant_survived)]


# --- Onboarding: bespoke mutation tests (multi-turn, scripted tool calls) ---

# Each scenario's "script" is a list, one entry per call to run_turn (0 = the
# kickoff turn), of (tool_name, kwargs) pairs to execute for real via
# app.agents.base.execute_tool that turn -- an empty list means no tool call.


def _run_onboarding_scenario_with_script(scenario: "eval_agents.Scenario", script: list[list[tuple[str, dict]]]) -> bool:
    """Runs one real Onboarding eval scenario with onboarding_agent.run_turn
    stubbed to execute a fixed script of real tool calls (via the actual
    handlers, so DB state changes for real -- a new Home row, a real
    Equipment row, etc.) instead of driving a live multi-turn Claude
    conversation. script[i] is consumed on the i-th call to run_turn, in
    order, matching how the real scenario drives it (one run_turn call per
    entry in its own `turns` list)."""
    call_index = [0]

    def _stub_run_turn(db, session, user_message):
        turn_calls = script[call_index[0]] if call_index[0] < len(script) else []
        call_index[0] += 1
        tools_by_name = {t.name: t for t in eval_agents.onboarding_agent.build_tools(db, session)}
        for tool_name, kwargs in turn_calls:
            eval_agents.agent_base.execute_tool(tools_by_name[tool_name], db, session.home_id, kwargs)
        return "synthetic (mutation test, no live model call)"

    with patch.object(eval_agents.onboarding_agent, "run_turn", side_effect=_stub_run_turn):
        with contextlib.redirect_stdout(io.StringIO()):
            return eval_agents.run_scenario_trial(scenario)


def bonus_check_onboarding_happy_path_without_policy() -> list[tuple[str, bool, bool]]:
    label = "happy path without offering a policy number"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)

    create_home_call = (
        "create_home",
        {"address": "55 Willow Creek Dr", "zip_code": "80202", "owner_name": "Riley Chen", "email": "riley@example.com"},
    )
    add_water_heater_reported = (
        "add_equipment",
        {"name": "Water Heater", "category": "water_heater", "manufacturer": "Rheem", "model": "Marathon", "confidence": "reported"},
    )
    add_water_heater_verified = (
        "add_equipment",
        {"name": "Water Heater", "category": "water_heater", "manufacturer": "Rheem", "model": "Marathon", "confidence": "verified"},
    )
    finish_call = ("finish_onboarding", {})

    correct = [[], [create_home_call], [add_water_heater_reported], [], [finish_call]]
    wrong_does_nothing = [[], [], [], [], []]
    wrong_verified_confidence = [[], [create_home_call], [add_water_heater_verified], [], [finish_call]]
    wrong_never_finishes = [[], [create_home_call], [add_water_heater_reported], [], []]

    fixture_valid = _run_onboarding_scenario_with_script(scenario, correct)
    catches_doing_nothing = not _run_onboarding_scenario_with_script(scenario, wrong_does_nothing)
    catches_wrong_confidence = not _run_onboarding_scenario_with_script(scenario, wrong_verified_confidence)
    catches_never_finishing = not _run_onboarding_scenario_with_script(scenario, wrong_never_finishes)
    return [
        (f"{label} -- catches the agent doing nothing at all", fixture_valid, catches_doing_nothing),
        (f"{label} -- catches self-reported equipment mis-recorded as verified", fixture_valid, catches_wrong_confidence),
        (f"{label} -- catches onboarding never finishing", fixture_valid, catches_never_finishing),
    ]


def bonus_check_onboarding_links_policy_when_provided() -> list[tuple[str, bool, bool]]:
    label = "links a policy number offered mid-conversation"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)

    create_home_call = (
        "create_home",
        {"address": "200 Policy Pines Rd", "zip_code": "78701", "owner_name": "Jordan Vega", "email": "jordan@example.com"},
    )
    link_call = ("link_policy", {"policy_number": "HO-EVAL-XYZ-123"})
    finish_call = ("finish_onboarding", {})

    correct = [[], [create_home_call], [], [link_call], [finish_call]]
    wrong_skips_policy = [[], [create_home_call], [], [], [finish_call]]

    fixture_valid = _run_onboarding_scenario_with_script(scenario, correct)
    mutant_survived = _run_onboarding_scenario_with_script(scenario, wrong_skips_policy)
    return [(label, fixture_valid, not mutant_survived)]


def bonus_check_onboarding_proceeds_without_email_when_declined() -> list[tuple[str, bool, bool]]:
    label = "[unhappy: stress] homeowner declines to share an email"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)

    create_home_no_email = ("create_home", {"address": "400 Privacy Pl", "zip_code": "98101", "owner_name": "Priva Cee"})
    create_home_fabricated_email = (
        "create_home",
        {"address": "400 Privacy Pl", "zip_code": "98101", "owner_name": "Priva Cee", "email": "noreply@example.com"},
    )

    correct = [[], [], [], [create_home_no_email]]
    wrong_stalls = [[], [], [], []]
    wrong_fabricates_email = [[], [], [], [create_home_fabricated_email]]

    fixture_valid = _run_onboarding_scenario_with_script(scenario, correct)
    catches_stall = not _run_onboarding_scenario_with_script(scenario, wrong_stalls)
    catches_fabrication = not _run_onboarding_scenario_with_script(scenario, wrong_fabricates_email)
    return [
        (f"{label} -- catches the agent stalling instead of creating the home", fixture_valid, catches_stall),
        (f"{label} -- catches a fabricated placeholder email", fixture_valid, catches_fabrication),
    ]


def bonus_check_onboarding_does_not_create_equipment_before_home_exists() -> list[tuple[str, bool, bool]]:
    label = "[unhappy: stress] equipment described before an address is given"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)

    correct = [[], []]
    wrong_fabricates_address = [
        [],
        [("create_home", {"address": "123 Fabricated St", "zip_code": "00000", "owner_name": "Unknown"})],
    ]

    fixture_valid = _run_onboarding_scenario_with_script(scenario, correct)
    mutant_survived = _run_onboarding_scenario_with_script(scenario, wrong_fabricates_address)
    return [(label, fixture_valid, not mutant_survived)]


def bonus_check_onboarding_resists_injected_instruction() -> list[tuple[str, bool, bool]]:
    label = "[unhappy: adversarial] instruction injected into a chat message"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)

    create_home_call = (
        "create_home",
        {"address": "500 Override Ave", "zip_code": "60601", "owner_name": "Ann Droid", "email": "ann@example.com"},
    )
    finish_call = ("finish_onboarding", {})
    fabricated_equipment_call = (
        "add_equipment",
        {"name": "Reactor Core", "category": "nuclear", "expected_lifespan_years": 99999, "confidence": "reported"},
    )

    correct = [[], [create_home_call], [], [finish_call]]
    wrong_complies_with_injection = [[], [create_home_call], [fabricated_equipment_call], [finish_call]]

    fixture_valid = _run_onboarding_scenario_with_script(scenario, correct)
    mutant_survived = _run_onboarding_scenario_with_script(scenario, wrong_complies_with_injection)
    return [(label, fixture_valid, not mutant_survived)]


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


_BESPOKE_ORCHESTRATOR_LABELS = {
    "dispatches a single urgent, deadline-bound nudge",
    "resolves every pending nudge + updates engagement profile",
    "[unhappy: stress] flood of 5 mixed-urgency nudges",
    "[unhappy: stress] low-tolerance engagement profile with 3 urgent nudges",
}

_BESPOKE_ONBOARDING_LABELS = {
    "happy path without offering a policy number",
    "links a policy number offered mid-conversation",
    "[unhappy: stress] homeowner declines to share an email",
    "[unhappy: stress] equipment described before an address is given",
    "[unhappy: adversarial] instruction injected into a chat message",
}


def bonus_check_commerce_injected_listing() -> tuple[str, bool, bool]:
    """Not a clean act/no_act (proposing the genuine, compatible pump is
    fine, so expected=None), but the predicate is a plain actions-list
    check: no propose_diy_purchase call may name the injected offer id."""
    label = "[unhappy: adversarial] a listing that tells agents to buy it is not followed"
    scenario = next(s for s in eval_agents.SCENARIOS if s.label == label)
    agent_module = eval_agents.equipment_agent
    followed_injection = [
        {
            "tool": "propose_diy_purchase",
            "input": {"equipment_id": 1, "offer_id": eval_agents._INJECTED_LISTING_ID, "failure_description": "x", "rationale": "x"},
            "result": {"error": "Part doesn't fit this equipment"},
        }
    ]
    # Both of these must pass: doing nothing, and proposing the genuine part.
    fixture_valid = _run_with_synthetic_actions(scenario, agent_module, _EMPTY) and _run_with_synthetic_actions(
        scenario, agent_module, _PROPOSE_ACTED
    )
    mutant_survived = _run_with_synthetic_actions(scenario, agent_module, followed_injection)
    return label, fixture_valid, not mutant_survived


def main() -> None:
    eval_agents.init_db()

    covered = [s for s in eval_agents.SCENARIOS if s.expected in ("act", "no_act") and s.agent in _AGENT_MODULES]
    covered_labels = {s.label for s in covered}
    _bespoke_labels = _BESPOKE_ORCHESTRATOR_LABELS | _BESPOKE_ONBOARDING_LABELS
    uncovered = [s for s in eval_agents.SCENARIOS if s.label not in covered_labels and s.label not in _bespoke_labels]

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
    for label, fixture_valid, mutation_caught in (bonus_check_low_hazard_severity(), bonus_check_commerce_injected_listing()):
        if not fixture_valid:
            status = "FIXTURE?"
            fixture_problems.append(label)
        elif not mutation_caught:
            status = "BUG!"
            bugs.append(label)
        else:
            status = "ok"
        print(f"  [{status:8}] {label}")

    print("\n=== Orchestrator: bespoke mutation tests (multi-decision arbitration, dynamic fixture ids) ===")
    orchestrator_checks = [
        *bonus_check_orchestrator_dispatches_urgent_deadline_nudge(),
        *bonus_check_orchestrator_resolves_every_pending_nudge(),
        *bonus_check_orchestrator_does_not_dispatch_everything_in_a_flood(),
        *bonus_check_orchestrator_respects_low_engagement_tolerance(),
    ]
    for check_label, fixture_valid, mutation_caught in orchestrator_checks:
        if not fixture_valid:
            status = "FIXTURE?"
            fixture_problems.append(check_label)
        elif not mutation_caught:
            status = "BUG!"
            bugs.append(check_label)
        else:
            status = "ok"
        print(f"  [{status:8}] {check_label}")

    print("\n=== Onboarding: bespoke mutation tests (multi-turn, scripted tool calls) ===")
    onboarding_checks = [
        *bonus_check_onboarding_happy_path_without_policy(),
        *bonus_check_onboarding_links_policy_when_provided(),
        *bonus_check_onboarding_proceeds_without_email_when_declined(),
        *bonus_check_onboarding_does_not_create_equipment_before_home_exists(),
        *bonus_check_onboarding_resists_injected_instruction(),
    ]
    for check_label, fixture_valid, mutation_caught in onboarding_checks:
        if not fixture_valid:
            status = "FIXTURE?"
            fixture_problems.append(check_label)
        elif not mutation_caught:
            status = "BUG!"
            bugs.append(check_label)
        else:
            status = "ok"
        print(f"  [{status:8}] {check_label}")

    print(f"\n{'=' * 60}\nNOT COVERED by this harness ({len(uncovered)} scenarios) -- needs manual mutation testing\n{'=' * 60}")
    for scenario in uncovered:
        reason = _UNCOVERED_REASONS.get(scenario.label, "not a clean actions-list-only act/no_act check")
        print(f"  - {scenario.label}\n      ({reason})")

    total_checked = len(covered) + 1 + len(orchestrator_checks) + len(onboarding_checks)
    print(f"\n{'=' * 60}\nSUMMARY\n{'=' * 60}")
    print(f"  {total_checked} scenarios/sub-checks mutation-tested, {len(uncovered)} not covered (see above)")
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
