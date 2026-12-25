"""
Agentic-commerce domain logic: the rules that decide whether a purchase can
be proposed and whether an approval can execute.

Kept separate from both the agent tool handlers and the web routes because
both call it, and because it is where the structural defenses live (see
"The one rule" in docs/agentic-commerce.md). Nothing in here trusts model
output for a price, a merchant or a part number: callers pass an offer id
and the catalog is consulted server-side.

The agent can only reach propose_purchase. approve_purchase is reachable
only from the owner's approval route.
"""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.data import diy_triage
from app.models import AgentLogEntry, Equipment, Home, Mandate, PurchaseIntent, RepairRecord
from app.tools import commerce_tools

OPEN_OR_BOUGHT = ("proposed", "purchased")
MONTHLY_WINDOW_DAYS = 30
DECLINE_COOLDOWN_DAYS = 30


def get_or_create_mandate(db: Session, home_id: int) -> Mandate:
    mandate = db.query(Mandate).filter_by(home_id=home_id).first()
    if mandate is None:
        mandate = Mandate(home_id=home_id)
        db.add(mandate)
        db.commit()
        db.refresh(mandate)
    return mandate


def spent_last_30_days(db: Session, home_id: int) -> float:
    cutoff = datetime.utcnow() - timedelta(days=MONTHLY_WINDOW_DAYS)
    rows = (
        db.query(PurchaseIntent)
        .filter(PurchaseIntent.home_id == home_id, PurchaseIntent.status == "purchased", PurchaseIntent.decided_at >= cutoff)
        .all()
    )
    return round(sum(r.total_usd for r in rows), 2)


def _limit_error(db: Session, mandate: Mandate, home_id: int, total_usd: float) -> str | None:
    if total_usd > mandate.per_purchase_limit_usd:
        return (
            f"${total_usd:,.2f} is over the owner's ${mandate.per_purchase_limit_usd:,.2f} per-purchase limit. "
            "Do not propose this; suggest a professional or a cheaper fix."
        )
    spent = spent_last_30_days(db, home_id)
    if spent + total_usd > mandate.monthly_limit_usd:
        return (
            f"This would bring the last 30 days to ${spent + total_usd:,.2f}, over the owner's "
            f"${mandate.monthly_limit_usd:,.2f} monthly limit."
        )
    return None


def propose_purchase(
    db: Session,
    home: Home,
    equipment_id: int,
    offer_id: str,
    failure_description: str,
    rationale: str,
    tick: int,
    flag_id: int | None = None,
    agent_name: str = "equipment_agent",
) -> dict:
    """The only purchase-related action an agent can take. Creates a
    PurchaseIntent in the "proposed" state and stops. Returns
    {"error": ...} for anything refused, with the reason written for the
    model to read and act on."""
    equipment = db.get(Equipment, equipment_id)
    if equipment is None or equipment.home_id != home.id:
        return {"error": f"no equipment {equipment_id} for this home"}

    # 1. Safety gate, re-run here regardless of what the model concluded.
    triage = diy_triage.assess(
        equipment.category, equipment.name, equipment.model, equipment.notes, failure_description
    )
    if triage["verdict"] != "diy_ok":
        return {"error": f"Not a DIY job ({triage['verdict']}): {triage['reason']} Recommend a professional instead."}

    # 2. Price, merchant and part come from the catalog, never the model.
    offer = commerce_tools.get_offer(offer_id)
    if offer is None:
        return {"error": f"unknown offer_id {offer_id!r}; use an offer_id returned by find_replacement_part"}
    if offer["category"] != diy_triage.normalize_category(equipment.category):
        return {"error": "That part is for a different kind of equipment."}

    # 3. Fit, from the equipment record's manufacturer and model.
    fit = commerce_tools.check_compatibility(offer["part_number"], equipment.manufacturer, equipment.model)
    if fit["status"] == "unknown_model":
        return {"error": f"Can't confirm fit: {fit['detail']} Ask the owner for the model number first."}
    if fit["status"] != "confirmed":
        return {"error": f"Part doesn't fit this equipment: {fit['detail']}"}

    # 4. No duplicate proposals, and an owner's "no" sticks for a while so
    # the agent can't re-propose the same part every tick.
    decline_cutoff = datetime.utcnow() - timedelta(days=DECLINE_COOLDOWN_DAYS)
    same_part = db.query(PurchaseIntent).filter(
        PurchaseIntent.equipment_id == equipment.id, PurchaseIntent.part_number == offer["part_number"]
    )
    existing = same_part.filter(PurchaseIntent.status.in_(OPEN_OR_BOUGHT)).first()
    if existing is not None:
        return {"error": f"A purchase of {offer['part_number']} for this equipment is already {existing.status} (intent {existing.id})."}
    recently_declined = same_part.filter(
        PurchaseIntent.status == "declined", PurchaseIntent.decided_at >= decline_cutoff
    ).first()
    if recently_declined is not None:
        return {
            "error": f"The owner declined {offer['part_number']} for this equipment recently (intent {recently_declined.id}). Don't propose it again."
        }

    # 5. The owner's spending limits.
    mandate = get_or_create_mandate(db, home.id)
    limit_error = _limit_error(db, mandate, home.id, offer["total_usd"])
    if limit_error:
        return {"error": limit_error}

    intent = PurchaseIntent(
        home_id=home.id,
        equipment_id=equipment.id,
        flag_id=flag_id,
        status="proposed",
        offer_id=offer["offer_id"],
        part_number=offer["part_number"],
        part_name=offer["name"],
        merchant_name=offer["merchant_name"],
        price_usd=offer["price_usd"],
        shipping_usd=offer["shipping_usd"],
        total_usd=offer["total_usd"],
        compatibility=fit,
        diy_assessment={**triage, "part_difficulty": offer["difficulty"], "part_minutes": offer["minutes"]},
        problem=(failure_description or "")[:500],
        rationale=(rationale or "")[:1000],
        tick_proposed=tick,
    )
    db.add(intent)
    db.add(
        AgentLogEntry(
            home_id=home.id,
            agent_name=agent_name,
            tick=tick,
            entry_type="purchase_proposed",
            content={
                "equipment_name": equipment.name,
                "part_name": offer["name"],
                "merchant_name": offer["merchant_name"],
                "total_usd": offer["total_usd"],
            },
        )
    )
    db.commit()
    db.refresh(intent)
    return {
        "intent_id": intent.id,
        "status": "proposed",
        "part": offer["name"],
        "merchant": offer["merchant_name"],
        "total_usd": offer["total_usd"],
        "note": "Proposed only. Nothing is bought until the homeowner approves it on their dashboard.",
    }


def approve_purchase(db: Session, home: Home, intent: PurchaseIntent) -> tuple[bool, str]:
    """The owner's approval. Re-checks everything that could have changed
    since the proposal, then runs the mocked checkout. Returns (ok,
    message)."""
    if intent.home_id != home.id:
        return False, "No purchase with that id for this home."
    if intent.status != "proposed":
        return False, f"That purchase is already {intent.status}."

    def _fail(reason: str) -> tuple[bool, str]:
        intent.status = "failed"
        intent.failure_reason = reason[:300]
        intent.decided_at = datetime.utcnow()
        db.add(intent)
        db.commit()
        return False, reason

    mandate = get_or_create_mandate(db, home.id)
    limit_error = _limit_error(db, mandate, home.id, intent.total_usd)
    if limit_error:
        return _fail(limit_error)

    offer = commerce_tools.get_offer(intent.offer_id)
    if offer is None or not offer["in_stock"]:
        return _fail("That listing is no longer available.")
    if abs(offer["total_usd"] - intent.total_usd) > 0.005:
        return _fail(
            f"The price changed from ${intent.total_usd:,.2f} to ${offer['total_usd']:,.2f}. Nothing was bought; ask for a new proposal."
        )

    session = commerce_tools.create_checkout_session(intent.offer_id, quantity=1)
    if "error" in session:
        return _fail(session["error"])
    token = commerce_tools.issue_payment_token(session)
    result = commerce_tools.complete_checkout(session, token)
    if result["status"] != "completed":
        return _fail(f"Checkout failed: {result['reason']}")

    now = datetime.utcnow()
    intent.status = "purchased"
    intent.checkout_session = session
    intent.order = result["order"]
    intent.decided_at = now
    db.add(intent)

    equipment = db.get(Equipment, intent.equipment_id)
    if equipment is not None:
        # Labeled so neither a person nor an agent mistakes parts for a fix:
        # the flag stays open until the owner confirms the repair is done.
        db.add(
            RepairRecord(
                equipment_id=equipment.id,
                date=now,
                description=(
                    f"[Parts purchased, repair not yet confirmed] DIY replacement {intent.part_name} "
                    f"({intent.part_number}) ordered from {intent.merchant_name}."
                ),
                cost=intent.total_usd,
                contractor="Homeowner (DIY)",
            )
        )
        equipment.notes = (equipment.notes or "") + (
            f"\n[Tick {home.current_tick}] Homeowner approved and ordered a DIY replacement {intent.part_name} "
            f"({intent.part_number}). Installation not yet confirmed."
        )
        db.add(equipment)
    db.add(
        AgentLogEntry(
            home_id=home.id,
            agent_name="homeowner",
            tick=home.current_tick,
            entry_type="purchase_completed",
            content={
                "part_name": intent.part_name,
                "merchant_name": intent.merchant_name,
                "total_usd": intent.total_usd,
                "order_id": result["order"]["id"],
            },
        )
    )
    db.commit()
    return True, f"Ordered {intent.part_name} from {intent.merchant_name}."


def decline_purchase(db: Session, home: Home, intent: PurchaseIntent) -> tuple[bool, str]:
    if intent.home_id != home.id:
        return False, "No purchase with that id for this home."
    if intent.status != "proposed":
        return False, f"That purchase is already {intent.status}."
    intent.status = "declined"
    intent.decided_at = datetime.utcnow()
    db.add(intent)
    db.add(
        AgentLogEntry(
            home_id=home.id,
            agent_name="homeowner",
            tick=home.current_tick,
            entry_type="purchase_declined",
            content={"part_name": intent.part_name, "merchant_name": intent.merchant_name},
        )
    )
    db.commit()
    return True, "Declined."
