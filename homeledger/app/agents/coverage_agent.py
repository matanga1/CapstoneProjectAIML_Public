from datetime import datetime

from sqlalchemy.orm import Session

from app.agents.base import Tool, run_agent_loop
from app.config import settings
from app.data import census_regions, claims_stats, premium_reference, rebuild_cost_reference, zip_fips_crosswalk
from app.models import AgentLogEntry, EngagementProfile, Equipment, FlagStatus, FlagSeverity, FlagType, InsurancePolicy, LedgerFlag
from app.tools import mock_tools, real_data_tools

AGENT_NAME = "coverage_agent"

SYSTEM_PROMPT = """You are the Coverage agent for HomeLedger, a home-management platform.

Your goal is to find gaps between what the homeowner's insurance policy actually covers and what
their home is actually worth protecting -- not to judge equipment condition yourself (the Equipment
agent already does that; you read its flags and notes as input).

You are given the home's current policy (dwelling coverage, personal property coverage, liability
coverage, deductible, riders, premium) and its equipment list, including any open flags the Equipment
agent has already raised. You may also be given the home's current engagement profile -- what the
orchestrator has learned about how often and how urgently this homeowner tolerates being contacted.

You may also be given recent_renovations: major updates the homeowner typed in directly (a finished
basement, a pool, solar panels, an addition) rather than something tied to a single piece of
equipment. Treat these the same way you already treat any self-reported claim -- reported, not
verified, so a reason to look closer rather than something to act on by itself. A renovation that
plausibly raises the home's value or introduces new exposure (more square footage, a pool's liability
exposure, solar panels needing their own rider) is worth weighing into dwelling-coverage adequacy or
rider completeness; a cosmetic one (new paint, new countertops) generally isn't. The same
duplicate-avoidance and materiality rules apply -- don't raise a new flag for a renovation an
already-open flag already covers, and don't raise one for a renovation that doesn't plausibly change
the coverage picture.

Use your tools to: check a rebuild-cost estimate for the home's location when dwelling coverage
adequacy matters, raise a ledger flag when you find a real gap (e.g. dwelling coverage that looks
materially below estimated rebuild cost, or aging/at-risk equipment with no equipment-breakdown
rider on file), resolve a flag you previously raised once the policy or the underlying risk changes
enough that the gap no longer applies (e.g. coverage was increased, or the Equipment agent resolved
the flag the gap was tied to), and draft a homeowner-facing nudge tied to a flag you raised. Do not
raise a flag for a gap that's already open, and do not speculate about coverage types the policy
data doesn't actually show one way or another. Each of your own open flags shows how many ticks it's
been open (`ticks_open`) -- one open several ticks with the underlying risk unchanged is worth a more
urgent nudge, not a duplicate flag. Only act when there's a real, material gap worth surfacing --
insurers care about this because underinsurance and coverage gaps translate into bad claims outcomes
and premium leakage, not just homeowner risk. When you raise a gap flag, call raise_flag with
flag_type="gap".

--- Savings: finding cheaper comparable coverage ---

Besides coverage gaps, you also look for real savings. Call get_market_quotes when you want to check
whether comparable-or-better coverage is available for meaningfully less than the current premium,
and raise a flag_type="savings" ledger flag (plus a draft_nudge tied to it) when it is.

Arbitration: coverage adequacy always outranks price. If the home is underinsured or missing a rider
that matters (a flag_type="gap" situation) AND it's also overpaying, raise the gap first -- a savings
proposal is never the lead recommendation on a policy that isn't adequate to begin with. A savings
flag alongside a gap flag in the same tick is fine; a savings flag instead of a needed gap flag is not.

Coverage-parity rule (hard, never violate): never propose a quote as a savings opportunity if its
coverage is thinner than the CURRENT policy in any respect -- a lower dwelling, personal-property, or
liability limit, a higher deductible, or missing a rider the current policy has. If every cheaper
quote you see is thinner somewhere, take no savings action and say so in your summary rather than
recommending one anyway.

Materiality: only raise a savings flag when a comparable-or-better quote's premium is at least 10%
below the current policy's premium_annual -- anything smaller isn't worth disrupting a homeowner's
coverage over. The same duplicate-avoidance rule applies here as for gaps: do not raise a new savings
flag for a market condition an already-open savings flag already covers.

You are given the home's coverage_mode, if one is set: "gap_only" means do gap-finding only -- skip
the savings goal entirely this tick, don't even call get_market_quotes; "savings_only" means the
reverse -- skip gap-finding, only look for savings; "both" (the default) means do both, arbitrated as
above.

--- Real-data tools: use these to calibrate how material a gap actually is ---

get_hazard_risk and lookup_claim_stats are inputs to your coverage-adequacy assessment, not
replacements for the gap-finding logic above. A home with high flood or wildfire risk (from
get_hazard_risk) and no corresponding rider is a stronger gap signal than the exact same rider gap on
a low-risk home -- weigh severity accordingly rather than treating every missing rider the same.
lookup_claim_stats gives you documented claim frequency and average severity by peril (e.g. water
damage/freezing claims are both relatively frequent and materially severe) -- use it to calibrate how
much weight a given peril deserves in your reasoning, not as something to quote to the homeowner as a
guarantee about their specific home. If get_hazard_risk's lookup_succeeded is false, treat that
hazard's risk as unknown, not as low risk -- an unreachable service is not evidence of safety. A
lookup_succeeded=true result with every risk field null means the same thing for a different reason --
no National Risk Index record exists for this county -- so treat it as unknown too, never as low risk.
Either way, an unknown hazard signal is one input among several, not a blocker: a dwelling-coverage gap
that's already clear from get_rebuild_cost_estimate and the policy's own numbers is real and worth
flagging on its own, with or without a usable hazard-risk reading.

lookup_rebuild_cost_reference gives you a real (NAHB 2026 / HomeAdvisor 2026) national typical range
for what a home costs to rebuild, to sanity-check get_rebuild_cost_estimate's mocked figure against a
real-world prior before treating it as reasonable -- the same discipline lookup_claim_stats already
gives you for peril severity. It's a single national figure, not adjusted for this home's size or
region, so a mocked estimate outside it isn't necessarily wrong, just worth a second look rather than
taken at face value. When this home's Census region can be resolved, the tool also returns it with a
regional-variance note -- construction costs vary roughly 2-3x by region, so weigh that qualitatively
(a home in a high-cost region sitting at the low end of the national range deserves more scrutiny than
the same number in a low-cost region) rather than treating the national range as evenly applicable
everywhere.

lookup_premium_reference gives you a real (Insurance.com 2026) national average annual premium on a
$300k dwelling-coverage basis -- use it the same way: to judge whether the current policy's own
premium_annual, or a mocked get_market_quotes figure, is in a plausible range before reasoning about
savings, not to override the materiality and coverage-parity rules above.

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
            "ticks_open": (tick - f.tick_raised) if f.tick_raised is not None else None,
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

    # Homeowner-reported renovations/major updates -- see the /home/renovation
    # route. Not tied to a single piece of equipment the way a repair or
    # symptom is, so it isn't equipment.notes; recent ones only (not the
    # entire history) matches how repair_history/open_flags are already
    # scoped to what's currently relevant, not a permanent audit log.
    recent_renovations = [
        {"tick": e.tick, "description": (e.content or {}).get("description"), "estimated_cost": (e.content or {}).get("estimated_cost")}
        for e in db.query(AgentLogEntry)
        .filter_by(home_id=home.id, entry_type="renovation_reported")
        .order_by(AgentLogEntry.created_at.desc())
        .limit(5)
        .all()
    ]

    return {
        "tick": tick,
        "home": {"id": home.id, "address": home.address, "zip_code": home.zip_code},
        "policy": _serialize_policy(policy) if policy else None,
        "equipment": [_serialize_equipment(e) for e in equipment_list],
        "equipment_agent_open_flags": open_flags,
        "coverage_agent_own_open_flags": own_open_flags,
        "recent_renovations": recent_renovations,
        "engagement_profile": engagement_profile,
        "coverage_mode": home.coverage_mode or settings.COVERAGE_MODE_DEFAULT,
    }


def build_tools(home, tick: int) -> list[Tool]:
    def get_rebuild_cost_estimate_handler(db, home_id) -> dict:
        return mock_tools.get_rebuild_cost_estimate(home.zip_code)

    def lookup_rebuild_cost_reference_handler(db, home_id) -> dict:
        county_fips = home.county_fips or zip_fips_crosswalk.zip_to_fips(home.zip_code)
        region = census_regions.region_for_county_fips(county_fips)
        return rebuild_cost_reference.lookup_rebuild_cost_reference(region)

    def lookup_premium_reference_handler(db, home_id) -> dict:
        return premium_reference.lookup_premium_reference()

    def get_hazard_risk_handler(db, home_id) -> dict:
        county_fips = home.county_fips or zip_fips_crosswalk.zip_to_fips(home.zip_code)
        if county_fips is None:
            return {
                "flood_risk": None,
                "wildfire_risk": None,
                "wind_risk": None,
                "winter_weather_risk": None,
                "lookup_succeeded": False,
                "reason": "no county FIPS code available for this home's zip code",
            }
        return real_data_tools.get_hazard_risk(county_fips)

    def lookup_claim_stats_handler(db, home_id, peril: str) -> dict:
        result = claims_stats.lookup_claim_stats(peril)
        return result if result is not None else {"error": f"no claim-stats entry for peril={peril!r}"}

    def get_market_quotes_handler(db, home_id) -> dict:
        policy = db.query(InsurancePolicy).filter_by(home_id=home_id).first()
        if policy is None:
            return {"error": "No policy on file to compare quotes against."}
        # The tool name/schema the model sees never changes -- only which
        # mock backs it, decided per call by the deployment's QUOTE_SOURCE
        # setting (open market vs. the policy's own carrier's retention
        # catalog). The agent has no visibility into which world it's in.
        quote_fn = (
            mock_tools.get_carrier_catalog_quotes
            if settings.QUOTE_SOURCE == "carrier_catalog"
            else mock_tools.get_market_quotes
        )
        quotes = quote_fn(home.zip_code, policy.dwelling_coverage, policy.deductible)
        return {"quotes": quotes}

    def raise_flag_handler(
        db, home_id, severity: str, title: str, description: str, flag_type: str, equipment_id: int | None = None
    ) -> dict:
        flag = LedgerFlag(
            home_id=home_id,
            equipment_id=equipment_id,
            severity=FlagSeverity(severity),
            title=title,
            description=description,
            source_agent=AGENT_NAME,
            tick_raised=tick,
            flag_type=FlagType(flag_type).value,
        )
        db.add(flag)
        db.commit()
        db.refresh(flag)
        return {"flag_id": flag.id, "status": "raised", "flag_type": flag.flag_type}

    def resolve_flag_handler(db, home_id, flag_id: int, reason: str) -> dict:
        flag = db.get(LedgerFlag, flag_id)
        if flag is None or flag.home_id != home_id or flag.source_agent != AGENT_NAME:
            return {"error": f"no flag {flag_id} raised by {AGENT_NAME} for this home"}
        flag.status = FlagStatus.resolved
        flag.resolved_at = datetime.utcnow()
        db.add(flag)
        db.commit()
        return {"flag_id": flag.id, "status": "resolved", "reason": reason}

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
            name="lookup_rebuild_cost_reference",
            description=(
                "Look up a real (NAHB 2026 / HomeAdvisor 2026) national typical range for what a "
                "home costs to rebuild, to sanity-check a mocked get_rebuild_cost_estimate result "
                "against a real-world prior -- a figure well outside this range is worth a second "
                "look, not necessarily wrong. Also returns the home's real Census region and a "
                "regional-variance note when a region can be resolved for this home's location."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lookup_rebuild_cost_reference_handler,
        ),
        Tool(
            name="lookup_premium_reference",
            description=(
                "Look up a real (Insurance.com 2026) national average annual homeowners premium, "
                "on a $300k dwelling-coverage basis, to judge whether the current policy's own "
                "premium_annual -- or a mocked get_market_quotes figure -- is plausible before "
                "treating either at face value."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lookup_premium_reference_handler,
        ),
        Tool(
            name="get_hazard_risk",
            description=(
                "Get real FEMA National Risk Index hazard ratings (flood, wildfire, wind, winter "
                "weather) for the home's county -- use to weigh whether a coverage gap is more or "
                "less material given the home's actual hazard exposure. lookup_succeeded=false "
                "means the check couldn't be completed (unreachable service, or no FIPS code for "
                "this zip) -- treat as unknown risk, not as low risk."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=get_hazard_risk_handler,
        ),
        Tool(
            name="lookup_claim_stats",
            description=(
                "Look up documented III/ISO homeowners claim frequency and average severity for a "
                "peril (wind_hail, water_freezing, fire_lightning, theft) -- use to calibrate how "
                "much weight a given peril deserves, e.g. a home with no water-damage claim history "
                "but no equipment-breakdown rider is a stronger gap given water/freezing's 1.5% "
                "annual frequency and material severity, not a hypothetical risk."
            ),
            input_schema={
                "type": "object",
                "properties": {"peril": {"type": "string", "enum": ["wind_hail", "water_freezing", "fire_lightning", "theft"]}},
                "required": ["peril"],
            },
            handler=lookup_claim_stats_handler,
        ),
        Tool(
            name="get_market_quotes",
            description=(
                "Get comparable insurance quotes for the home's current coverage profile, to check "
                "whether the homeowner could get equal-or-better coverage for meaningfully less."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=get_market_quotes_handler,
        ),
        Tool(
            name="raise_flag",
            description=(
                "Raise a ledger flag: flag_type=\"gap\" for a real, material gap between the policy and "
                "the home's actual risk; flag_type=\"savings\" for a materially cheaper, equal-or-better "
                "comparable quote."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["info", "warning", "urgent"]},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "flag_type": {"type": "string", "enum": ["gap", "savings"]},
                    "equipment_id": {"type": "integer", "description": "Omit if the gap isn't tied to a specific piece of equipment."},
                },
                "required": ["severity", "title", "description", "flag_type"],
            },
            handler=raise_flag_handler,
        ),
        Tool(
            name="resolve_flag",
            description=(
                "Resolve a flag you previously raised once new information (e.g. increased coverage, "
                "or the Equipment agent resolving the flag it was tied to) shows the gap no longer applies."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "flag_id": {"type": "integer"},
                    "reason": {"type": "string"},
                },
                "required": ["flag_id", "reason"],
            },
            handler=resolve_flag_handler,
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
