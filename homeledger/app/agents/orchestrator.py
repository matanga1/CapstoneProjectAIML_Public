from sqlalchemy.orm import Session

from app.agents.base import Tool, run_agent_loop
from app.models import AgentLogEntry, EngagementProfile

AGENT_NAME = "orchestrator"

SYSTEM_PROMPT = """You are the Orchestrator for HomeLedger, a home-management platform.

You do not judge the home's condition yourself -- the Equipment Lifecycle agent and the Maintenance
agent already did that. Your job is to arbitrate between the nudges they drafted: decide which ones
should dispatch to the homeowner right now, and which should queue for later, and why.

Weigh urgency asymmetrically. A nudge with a hard deadline a few days out is not equivalent to one
with no deadline and "low" urgency, even if both are nominally about home maintenance -- a home
insurer partner cares about the ones that prevent an actual claim (water damage, HVAC failure,
roof/fire risk) more than routine reminders. Don't dispatch everything at once: if several nudges
are pending, prefer to dispatch the most urgent/time-sensitive ones now and queue the rest, so the
homeowner isn't overwhelmed.

After you decide on the pending nudges, update the home's engagement profile with what you've
learned about how this homeowner should be messaged going forward (preferred channel, how many
urgent nudges per week they can tolerate, and any other notes). Every future nudge the other agents
draft will be shown this profile before they speak, so keep it concise and actionable.

When you are done, reply with a short plain-text summary of your dispatch/queue decisions."""


def _serialize_nudge(entry: AgentLogEntry) -> dict:
    return {
        "nudge_log_id": entry.id,
        "agent_name": entry.agent_name,
        "tick": entry.tick,
        **entry.content,
    }


def build_perception(db: Session, home, tick: int) -> dict:
    pending_nudges = [
        _serialize_nudge(entry)
        for entry in db.query(AgentLogEntry)
        .filter_by(home_id=home.id, entry_type="nudge")
        .order_by(AgentLogEntry.created_at.asc())
        .all()
        if (entry.content or {}).get("status") == "pending"
    ]

    profile = db.query(EngagementProfile).filter_by(home_id=home.id).first()
    engagement_profile = (
        {
            "preferred_channel": profile.preferred_channel,
            "tolerance_urgent_per_week": profile.tolerance_urgent_per_week,
            "notes": profile.notes,
            "last_updated_tick": profile.last_updated_tick,
        }
        if profile
        else None
    )

    return {
        "tick": tick,
        "home": {"id": home.id, "address": home.address},
        "pending_nudges": pending_nudges,
        "current_engagement_profile": engagement_profile,
    }


def build_tools(home, tick: int) -> list[Tool]:
    def _update_nudge_status(db, nudge_log_id: int, status: str, reason: str) -> dict:
        entry = db.get(AgentLogEntry, nudge_log_id)
        if entry is None or entry.entry_type != "nudge" or entry.home_id != home.id:
            return {"error": f"no nudge log entry with id {nudge_log_id} for this home"}
        content = dict(entry.content or {})
        content["status"] = status
        content["orchestrator_reason"] = reason
        entry.content = content
        db.add(entry)
        db.commit()
        db.add(
            AgentLogEntry(
                home_id=home.id,
                agent_name=AGENT_NAME,
                tick=tick,
                entry_type="decision",
                content={"nudge_log_id": nudge_log_id, "decision": status, "reason": reason},
            )
        )
        db.commit()
        return {"nudge_log_id": nudge_log_id, "status": status}

    def dispatch_nudge_handler(db, home_id, nudge_log_id: int, reason: str) -> dict:
        return _update_nudge_status(db, nudge_log_id, "dispatched", reason)

    def queue_nudge_handler(db, home_id, nudge_log_id: int, reason: str) -> dict:
        return _update_nudge_status(db, nudge_log_id, "queued", reason)

    def update_engagement_profile_handler(
        db,
        home_id,
        preferred_channel: str,
        tolerance_urgent_per_week: int,
        notes: str | None = None,
    ) -> dict:
        profile = db.query(EngagementProfile).filter_by(home_id=home_id).first()
        if profile is None:
            profile = EngagementProfile(home_id=home_id)
            db.add(profile)
        profile.preferred_channel = preferred_channel
        profile.tolerance_urgent_per_week = tolerance_urgent_per_week
        profile.notes = {"summary": notes} if notes else profile.notes
        profile.last_updated_tick = tick
        db.commit()
        db.refresh(profile)
        return {"profile_id": profile.id, "status": "updated"}

    return [
        Tool(
            name="dispatch_nudge",
            description="Send a pending nudge to the homeowner now.",
            input_schema={
                "type": "object",
                "properties": {
                    "nudge_log_id": {"type": "integer"},
                    "reason": {"type": "string"},
                },
                "required": ["nudge_log_id", "reason"],
            },
            handler=dispatch_nudge_handler,
        ),
        Tool(
            name="queue_nudge",
            description="Hold a pending nudge for later instead of dispatching it now.",
            input_schema={
                "type": "object",
                "properties": {
                    "nudge_log_id": {"type": "integer"},
                    "reason": {"type": "string"},
                },
                "required": ["nudge_log_id", "reason"],
            },
            handler=queue_nudge_handler,
        ),
        Tool(
            name="update_engagement_profile",
            description="Record what you've learned about how this homeowner should be messaged going forward.",
            input_schema={
                "type": "object",
                "properties": {
                    "preferred_channel": {"type": "string", "enum": ["email", "sms", "push", "phone"]},
                    "tolerance_urgent_per_week": {"type": "integer"},
                    "notes": {"type": "string"},
                },
                "required": ["preferred_channel", "tolerance_urgent_per_week"],
            },
            handler=update_engagement_profile_handler,
        ),
    ]


def run(db: Session, home, tick: int) -> dict:
    perception = build_perception(db, home, tick)
    if not perception["pending_nudges"]:
        return {"final_text": "No pending nudges to arbitrate this tick.", "actions": []}
    tools = build_tools(home, tick)
    return run_agent_loop(db, home.id, AGENT_NAME, tick, SYSTEM_PROMPT, perception, tools)
