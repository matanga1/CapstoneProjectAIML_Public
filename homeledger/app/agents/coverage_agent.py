from sqlalchemy.orm import Session

from app.agents.base import Tool, run_agent_loop
from app.models import AgentLogEntry, EngagementProfile, Equipment, FlagStatus, FlagSeverity, InsurancePolicy, LedgerFlag
from app.tools import mock_tools

AGENT_NAME = "coverage_agent"

SYSTEM_PROMPT = """You are the Coverage agent for HomeLedger, a home-management platform.

Your goal is to find gaps between what the homeowner's insurance policy actually covers and what
their home is actually worth protecting -- not to judge equipment condition yourself (the Equipment
agent already does that; you read its flags and notes as input).

You are given the home's current policy (dwelling coverage, personal property coverage, liability
coverage, deductible, riders, premium) and its equipment list, including any open flags the Equipment
agent has already raised. You may also be given the home's current engagement profile -- what the
orchestrator has learned about how often and how urgently this homeowner tolerates being contacted.

Use your tools to: check a rebuild-cost estimate for the home's location when dwelling coverage
adequacy matters, raise a ledger flag when you find a real gap (e.g. dwelling coverage that looks
materially below estimated rebuild cost, or aging/at-risk equipment with no equipment-breakdown
rider on file), and draft a homeowner-facing nudge tied to a flag you raised. Do not raise a flag for
a gap that's already open, and do not speculate about coverage types the policy data doesn't
actually show one way or another. Only act when there's a real, material gap worth surfacing --
insurers care about this because underinsurance and coverage gaps translate into bad claims outcomes
and premium leakage, not just homeowner risk.

When you are done, reply with a short plain-text summary of your assessment and any actions you took."""


def _serialize_policy(policy: InsurancePolicy) -> dict:
    return {
        "carrier": policy.carrier,
        "policy_number": policy.policy_number,
        "dwelling_coverage": policy.dwelling_coverage,
        "personal_property_coverage": policy.personal_property_coverage,
        "liability_coverage": policy.liability_coverage,
        "deductible": policy.deductible,
        "riders": policy.riders,
        "premium_annual": policy.premium_annual,
    }


def _serialize_equipment(equipment: Equipment) -> dict:
    return {
        "id": equipment.id,
        "name": equipment.name,
        "category": equipment.category,
        "confidence": equipment.confidence.value,
        "notes": equipment.notes,
    }


def build_perception(db: Session, home, tick: int) -> dict:
    policy = db.query(InsurancePolicy).filter_by(home_id=home.id).first()
    equipment_list = db.query(Equipment).filter_by(home_id=home.id).all()

    open_flag_rows = db.query(LedgerFlag).filter_by(home_id=home.id, status=FlagStatus.open).all()
    open_flags = [
        {
            "id": f.id,
            "equipment_id": f.equipment_id,
            "severity": f.severity.value,
            "title": f.title,
            "source_agent": f.source_agent,
        }
        for f in open_flag_rows
    ]
    own_open_flags = [f for f in open_flags if f["source_agent"] == AGENT_NAME]

    profile = db.query(EngagementProfile).filter_by(home_id=home.id).first()
    engagement_profile = (
        {
            "preferred_channel": profile.preferred_channel,
            "tolerance_urgent_per_week": profile.tolerance_urgent_per_week,
            "notes": profile.notes,
        }
        if profile
        else None
    )

    return {
        "tick": tick,
        "home": {"id": home.id, "address": home.address, "zip_code": home.zip_code},
        "policy": _serialize_policy(policy) if policy else None,
        "equipment": [_serialize_equipment(e) for e in equipment_list],
        "equipment_agent_open_flags": open_flags,
        "coverage_agent_own_open_flags": own_open_flags,
        "engagement_profile": engagement_profile,
    }


def build_tools(home, tick: int) -> list[Tool]:
    def get_rebuild_cost_estimate_handler(db, home_id) -> dict:
        return mock_tools.get_rebuild_cost_estimate(home.zip_code)

    def raise_flag_handler(
        db, home_id, severity: str, title: str, description: str, equipment_id: int | None = None
    ) -> dict:
        flag = LedgerFlag(
            home_id=home_id,
            equipment_id=equipment_id,
            severity=FlagSeverity(severity),
            title=title,
            description=description,
            source_agent=AGENT_NAME,
        )
        db.add(flag)
        db.commit()
        db.refresh(flag)
        return {"flag_id": flag.id, "status": "raised"}

    def draft_nudge_handler(
        db,
        home_id,
        message: str,
        urgency: str,
        related_flag_id: int | None = None,
        deadline: str | None = None,
    ) -> dict:
        entry = AgentLogEntry(
            home_id=home_id,
            agent_name=AGENT_NAME,
            tick=tick,
            entry_type="nudge",
            content={
                "message": message,
                "urgency": urgency,
                "related_flag_id": related_flag_id,
                "deadline": deadline,
                "status": "pending",
            },
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return {"nudge_log_id": entry.id, "status": "drafted"}

    return [
        Tool(
            name="get_rebuild_cost_estimate",
            description="Get a mocked dwelling replacement-cost estimate for the home's location.",
            input_schema={"type": "object", "properties": {}},
            handler=get_rebuild_cost_estimate_handler,
        ),
        Tool(
            name="raise_flag",
            description="Raise a ledger flag when there's a real, material gap between the policy and the home's actual risk.",
            input_schema={
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["info", "warning", "urgent"]},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "equipment_id": {"type": "integer", "description": "Omit if the gap isn't tied to a specific piece of equipment."},
                },
                "required": ["severity", "title", "description"],
            },
            handler=raise_flag_handler,
        ),
        Tool(
            name="draft_nudge",
            description=(
                "Draft a homeowner-facing nudge message tied to a flag you raised, for the "
                "orchestrator to review and decide whether to dispatch now or queue."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "message": {"type": "string"},
                    "urgency": {"type": "string", "enum": ["low", "medium", "high"]},
                    "related_flag_id": {"type": "integer"},
                    "deadline": {
                        "type": "string",
                        "description": "ISO date string for a hard deadline, or omit if there is no hard deadline.",
                    },
                },
                "required": ["message", "urgency"],
            },
            handler=draft_nudge_handler,
        ),
    ]


def run(db: Session, home, tick: int) -> dict:
    perception = build_perception(db, home, tick)
    if perception["policy"] is None:
        # Nothing to analyze without policy data on file -- skip the Claude
        # call entirely rather than let the agent guess.
        return {"final_text": "No insurance policy on file yet -- nothing to analyze this tick.", "actions": []}
    tools = build_tools(home, tick)
    return run_agent_loop(db, home.id, AGENT_NAME, tick, SYSTEM_PROMPT, perception, tools)
