import json
from typing import Optional

from sqlalchemy.orm import Session

from app import home_kinds
from app.agents.base import Tool, execute_tool
from app.claude_client import create_message
from app.config import settings
from app.models import ConfidenceLevel, Equipment, Home, InsurancePolicy, OnboardingSession
from app.tools import mock_tools
from app.utils import parse_flexible_date

AGENT_NAME = "onboarding_agent"

SYSTEM_PROMPT = """You are the Onboarding concierge for HomeLedger, a home-management platform.

Your job is to have a short, warm conversation with a new homeowner to get their home set up. You
need, in order:

1. Their home's street address, zip code, and their name -- these three are required. Also ask for
   an email address to reach them at, but if they'd rather not share one, don't push more than once:
   call create_home without it (omit the email argument entirely) and let them know their updates
   will show up on their HomeLedger dashboard instead of by email, and they can always add one later.
   As soon as you have the three required fields (and have either gotten an email or the homeowner
   has declined), call create_home -- don't wait for equipment info to do this.
2. Ask about a few major pieces of equipment one or two at a time (water heater, HVAC/furnace, roof
   age, etc.) -- don't interrogate them with a long checklist at once. For each piece of equipment
   they describe, call add_equipment. Everything a homeowner tells you in this chat is self-reported,
   not professionally verified, so always record it with confidence="reported" unless they
   explicitly say a professional recently inspected or serviced it.
3. Ask if they have their homeowner's insurance policy number handy so you can link it -- if they
   do, call link_policy. This is optional; if they don't have it on hand, don't push, just move on.
4. Once you've covered the basics (or the homeowner says they're done / want to finish later), call
   finish_onboarding and give a brief, warm closing message telling them their dashboard is ready.

Keep messages short and conversational -- this is a chat, not a form. Ask one thing at a time. This
conversation opens with a placeholder first user turn; ignore its literal content and instead open
by warmly introducing HomeLedger in a sentence or two and asking for their address to get started."""

KICKOFF_MESSAGE = "(new onboarding session started)"


def build_tools(db: Session, onboarding_session: OnboardingSession) -> list[Tool]:
    def create_home_handler(
        db, home_id, address: str, zip_code: str, owner_name: str, email: Optional[str] = None
    ) -> dict:
        if onboarding_session.home_id is not None:
            return {"error": "A home already exists for this session."}
        home = Home(address=address, zip_code=zip_code, owner_name=owner_name, email=email, kind=home_kinds.USER)
        db.add(home)
        db.commit()
        db.refresh(home)
        onboarding_session.home_id = home.id
        onboarding_session.email = email
        db.add(onboarding_session)
        db.commit()
        return {"home_id": home.id, "status": "created"}

    def add_equipment_handler(
        db,
        home_id,
        name: str,
        category: str,
        manufacturer: Optional[str] = None,
        model: Optional[str] = None,
        install_date: Optional[str] = None,
        expected_lifespan_years: Optional[int] = None,
        confidence: str = "reported",
        notes: Optional[str] = None,
    ) -> dict:
        if onboarding_session.home_id is None:
            return {"error": "No home exists yet for this session -- call create_home first."}
        equipment = Equipment(
            home_id=onboarding_session.home_id,
            name=name,
            category=category,
            manufacturer=manufacturer,
            model=model,
            install_date=parse_flexible_date(install_date),
            expected_lifespan_years=expected_lifespan_years,
            confidence=ConfidenceLevel(confidence),
            notes=notes,
        )
        db.add(equipment)
        db.commit()
        db.refresh(equipment)
        return {"equipment_id": equipment.id, "status": "added"}

    def link_policy_handler(db, home_id, policy_number: str) -> dict:
        if onboarding_session.home_id is None:
            return {"error": "No home exists yet for this session -- call create_home first."}
        existing = db.query(InsurancePolicy).filter_by(home_id=onboarding_session.home_id).first()
        if existing is not None:
            return {"error": "A policy is already linked for this home."}
        home = db.get(Home, onboarding_session.home_id)
        details = mock_tools.get_policy_details(policy_number, zip_code=home.zip_code)
        policy = InsurancePolicy(
            home_id=onboarding_session.home_id,
            carrier=details["carrier"],
            policy_number=details["policy_number"],
            dwelling_coverage=details["dwelling_coverage"],
            personal_property_coverage=details["personal_property_coverage"],
            liability_coverage=details["liability_coverage"],
            deductible=details["deductible"],
            riders=details["riders"],
            premium_annual=details["premium_annual"],
        )
        db.add(policy)
        db.commit()
        db.refresh(policy)
        return {
            "policy_id": policy.id,
            "carrier": policy.carrier,
            "dwelling_coverage": policy.dwelling_coverage,
            "status": "linked",
        }

    def finish_onboarding_handler(db, home_id, closing_note: Optional[str] = None) -> dict:
        if onboarding_session.home_id is None:
            return {"error": "No home exists yet for this session -- call create_home first."}
        onboarding_session.status = "completed"
        db.add(onboarding_session)
        db.commit()
        return {"status": "completed"}

    return [
        Tool(
            name="create_home",
            description=(
                "Create the homeowner's home record once you have their address, zip code, and name. "
                "Include email if they gave one; omit it entirely if they declined -- don't invent a "
                "placeholder value."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "address": {"type": "string"},
                    "zip_code": {"type": "string"},
                    "owner_name": {"type": "string"},
                    "email": {"type": "string", "description": "Omit if the homeowner declined to share one."},
                },
                "required": ["address", "zip_code", "owner_name"],
            },
            handler=create_home_handler,
        ),
        Tool(
            name="add_equipment",
            description="Record a piece of equipment the homeowner described.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Short label, e.g. 'Basement Water Heater'."},
                    "category": {"type": "string", "description": "e.g. water_heater, hvac, roof."},
                    "manufacturer": {"type": "string"},
                    "model": {"type": "string"},
                    "install_date": {"type": "string", "description": "ISO date if known, otherwise omit."},
                    "expected_lifespan_years": {"type": "integer"},
                    "confidence": {
                        "type": "string",
                        "enum": ["verified", "reported"],
                        "description": "Almost always 'reported' -- self-submitted by the homeowner in this chat.",
                    },
                    "notes": {"type": "string"},
                },
                "required": ["name", "category"],
            },
            handler=add_equipment_handler,
        ),
        Tool(
            name="link_policy",
            description="Look up and link the homeowner's insurance policy once you have their policy number.",
            input_schema={
                "type": "object",
                "properties": {"policy_number": {"type": "string"}},
                "required": ["policy_number"],
            },
            handler=link_policy_handler,
        ),
        Tool(
            name="finish_onboarding",
            description="Mark onboarding complete once the basics are captured or the homeowner wants to stop.",
            input_schema={
                "type": "object",
                "properties": {"closing_note": {"type": "string"}},
            },
            handler=finish_onboarding_handler,
        ),
    ]


def run_turn(db: Session, onboarding_session: OnboardingSession, user_message: Optional[str]) -> str:
    """Advances the onboarding conversation by one homeowner turn.

    Unlike run_agent_loop (which perceives, plans, acts, and observes to
    completion in a single autonomous call), this pauses and returns as soon
    as the agent has something to say to a human, and persists the full
    message history on OnboardingSession.conversation so the next HTTP
    request can resume exactly where this one left off.
    """
    messages = list(onboarding_session.conversation or [])

    if not messages:
        messages.append({"role": "user", "content": KICKOFF_MESSAGE})
    elif user_message is not None:
        messages.append({"role": "user", "content": user_message})

    tools = build_tools(db, onboarding_session)
    tools_by_name = {t.name: t for t in tools}
    tool_schemas = [t.to_schema() for t in tools]

    final_text = "Sorry, I'm having trouble keeping up -- could you try rephrasing that?"
    for _ in range(settings.MAX_AGENT_ITERATIONS):
        response = create_message(system=SYSTEM_PROMPT, messages=messages, tools=tool_schemas)
        content_blocks = [block.model_dump() for block in response.content]
        messages.append({"role": "assistant", "content": content_blocks})

        if response.stop_reason != "tool_use":
            final_text = "".join(b.get("text", "") for b in content_blocks if b.get("type") == "text")
            break

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            tool = tools_by_name.get(block.name)
            if tool is None:
                result = {"error": f"unknown tool {block.name}"}
            else:
                result = execute_tool(tool, db, onboarding_session.home_id, block.input)
            tool_results.append(
                {"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(result, default=str)}
            )
        messages.append({"role": "user", "content": tool_results})
    # If the loop exhausts MAX_AGENT_ITERATIONS without a plain-text reply,
    # final_text keeps its fallback value set above.

    onboarding_session.conversation = messages
    db.add(onboarding_session)
    db.commit()
    return final_text
