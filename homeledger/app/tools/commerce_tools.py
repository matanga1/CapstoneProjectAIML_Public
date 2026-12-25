"""
MOCKED agentic-commerce integrations.

Stands in for the merchant, payment and checkout side of agentic commerce:
a part catalog with model-level fit data, an agent-ready checkout session,
and a scoped payment token. Everything here is fictional and deterministic
-- the merchants, brands and part numbers are invented, no network call is
made, and no money moves. Same convention as mock_tools.py: each function is
labeled MOCKED and can be swapped for a real client later without touching
the agents that call it.

The checkout session is SHAPED AFTER the Agentic Commerce Protocol (amounts
in cents, line items, totals, a ready-for-payment status), written from
public descriptions rather than validated against the spec. Check the
official ACP documentation before treating the field names as compatible.
The payment token is shaped after the idea behind ACP's Shared Payment
Token and the card networks' agent tokens: a credential limited to one
merchant and one amount, so the buyer's card never reaches the agent. See
docs/agentic-commerce.md.

Merchant-supplied text (descriptions) goes into an agent's context, so
treat it as untrusted. The structural defense is that nothing here lets
that text change a price, a part, or a merchant: offers are always
re-resolved by id from this catalog (see get_offer), never taken from
model output.
"""

import secrets
from datetime import datetime, timedelta

MOCK_TAX_RATE = 0.07  # flat and fictional

MERCHANTS = {
    "fixwell": {"name": "Fixwell Parts Direct", "protocol": "acp"},
    "hubparts": {"name": "HomeParts Hub", "protocol": "ucp"},
}

# part_number -> catalog row. `fits` lists (manufacturer, model) pairs the
# merchant's fit data says this part works with. `keywords` are what a
# described problem is matched against. Brands, models and part numbers
# are all invented; none of this describes a real product.
# "pro_repair_usd" on each part is a rough, invented (low, high) range for what
# a professional might charge for the same repair, parts and labor. It is a
# MOCKED estimate for the owner's cost comparison, not a quote.
PARTS: dict[str, dict] = {
    "BW-DP-11": {
        "name": "Drain pump",
        "category": "dishwasher",
        "description": "Replacement drain pump for Brightwell BW-D3xx dishwashers.",
        "fits": [("Brightwell", "BW-D320"), ("Brightwell", "BW-D340")],
        "keywords": ["drain", "pump", "pooling", "standing water", "won't drain", "not draining"],
        "difficulty": "easy",
        "minutes": 45,
        "pro_repair_usd": (150, 300),
    },
    "BW-CB-9": {
        "name": "Main control board",
        "category": "dishwasher",
        "description": "Main control and display board for Brightwell BW-D3xx dishwashers.",
        "fits": [("Brightwell", "BW-D320"), ("Brightwell", "BW-D340")],
        "keywords": ["display", "won't start", "not start", "control board", "dead", "no power", "unresponsive"],
        "difficulty": "moderate",
        "minutes": 75,
        "pro_repair_usd": (250, 500),
    },
    "NV-WF-4": {
        "name": "Water filter cartridge",
        "category": "refrigerator",
        "description": "Replacement water filter cartridge for Norvale NV-F2x refrigerators.",
        "fits": [("Norvale", "NV-F26"), ("Norvale", "NV-F28")],
        "keywords": ["filter", "ice", "water dispenser", "slow water", "indicator"],
        "difficulty": "easy",
        "minutes": 10,
        "pro_repair_usd": (80, 150),
    },
    "NV-EL-6": {
        "name": "Surface element, 6 inch",
        "category": "range",
        "description": "6 inch radiant surface element for Norvale electric ranges.",
        "fits": [("Norvale", "NV-R30E")],
        "keywords": ["burner", "element", "doesn't heat", "won't heat", "not heating"],
        "difficulty": "easy",
        "minutes": 20,
        "pro_repair_usd": (120, 230),
    },
    "KD-TF-2": {
        "name": "Thermal fuse",
        "category": "dryer",
        "description": "Thermal fuse for Kestrel electric dryers.",
        "fits": [("Kestrel", "KD-E7"), ("Kestrel", "KD-E9")],
        "keywords": ["no heat", "not heating", "doesn't heat", "won't heat", "cold", "thermal fuse"],
        "difficulty": "easy",
        "minutes": 30,
        "pro_repair_usd": (120, 220),
    },
    "KD-HE-3": {
        "name": "Heating element",
        "category": "dryer",
        "description": "Heating element assembly for Kestrel electric dryers.",
        "fits": [("Kestrel", "KD-E7")],
        "keywords": ["no heat", "not heating", "doesn't heat", "won't heat", "heating element"],
        "difficulty": "moderate",
        "minutes": 60,
        "pro_repair_usd": (180, 350),
    },
    "LS-RU-10": {
        "name": "Hardwired smoke and CO alarm, replacement unit",
        "category": "smoke_detector",
        "description": "Replacement hardwired smoke and CO alarm for Lumen LS-10 units.",
        "fits": [("Lumen", "LS-10")],
        "keywords": ["chirp", "beep", "expired", "end of life", "old", "replace"],
        "difficulty": "easy",
        "minutes": 20,
        "pro_repair_usd": (100, 200),
    },
}

# (merchant_id, part_number) -> price. One part can be listed by more than
# one merchant at different prices.
LISTINGS: dict[tuple[str, str], dict] = {
    ("fixwell", "BW-DP-11"): {"price_usd": 34.50, "shipping_usd": 6.99, "lead_days": 3},
    ("hubparts", "BW-DP-11"): {"price_usd": 38.00, "shipping_usd": 0.0, "lead_days": 5},
    ("fixwell", "BW-CB-9"): {"price_usd": 212.00, "shipping_usd": 0.0, "lead_days": 4},
    ("fixwell", "NV-WF-4"): {"price_usd": 44.00, "shipping_usd": 0.0, "lead_days": 2},
    ("hubparts", "NV-EL-6"): {"price_usd": 24.99, "shipping_usd": 5.99, "lead_days": 4},
    ("fixwell", "KD-TF-2"): {"price_usd": 9.95, "shipping_usd": 4.99, "lead_days": 3},
    ("hubparts", "KD-TF-2"): {"price_usd": 11.50, "shipping_usd": 0.0, "lead_days": 6},
    ("fixwell", "KD-HE-3"): {"price_usd": 38.00, "shipping_usd": 6.99, "lead_days": 3},
    ("hubparts", "LS-RU-10"): {"price_usd": 29.99, "shipping_usd": 0.0, "lead_days": 3},
}

_SOURCE = "MOCKED parts marketplace (fictional merchants)"


def make_offer_id(merchant_id: str, part_number: str) -> str:
    return f"{merchant_id}:{part_number}"


def get_offer(offer_id: str) -> dict | None:
    """MOCKED: merchant.get_offer -- no live API call. Resolves an offer
    id to its canonical price, merchant and part. This is the only place a
    price or merchant ever comes from: callers pass an id, never a price."""
    merchant_id, _, part_number = (offer_id or "").partition(":")
    merchant = MERCHANTS.get(merchant_id)
    part = PARTS.get(part_number)
    listing = LISTINGS.get((merchant_id, part_number))
    if merchant is None or part is None or listing is None:
        return None
    total = round(listing["price_usd"] + listing["shipping_usd"], 2)
    return {
        "offer_id": make_offer_id(merchant_id, part_number),
        "merchant_id": merchant_id,
        "merchant_name": merchant["name"],
        "protocol": merchant["protocol"],
        "part_number": part_number,
        "name": part["name"],
        "description": part["description"],
        "category": part["category"],
        "price_usd": listing["price_usd"],
        "shipping_usd": listing["shipping_usd"],
        "total_usd": total,
        "in_stock": True,
        "lead_days": listing["lead_days"],
        "difficulty": part["difficulty"],
        "minutes": part["minutes"],
        "pro_repair_usd": part.get("pro_repair_usd"),
        "source": _SOURCE,
    }


def check_compatibility(part_number: str, manufacturer: str | None, model: str | None) -> dict:
    """MOCKED: merchant.fit_check -- no live API call. Fit is decided from
    the manufacturer and model the equipment record holds, never from
    free text. `unknown_model` means the record lacks what's needed to say
    either way. That is a data gap, which is different from a no."""
    part = PARTS.get(part_number)
    if part is None:
        return {"status": "incompatible", "detail": "Unknown part."}
    if not (manufacturer and manufacturer.strip()) or not (model and model.strip()):
        return {
            "status": "unknown_model",
            "detail": "The equipment record is missing a manufacturer or model number, so fit can't be confirmed.",
        }
    wanted = (manufacturer.strip().lower(), model.strip().lower())
    for fit_manufacturer, fit_model in part["fits"]:
        if (fit_manufacturer.lower(), fit_model.lower()) == wanted:
            return {"status": "confirmed", "detail": f"Listed as compatible with {fit_manufacturer} {fit_model}."}
    return {"status": "incompatible", "detail": f"Not listed as compatible with {manufacturer} {model}."}


def search_parts(category: str, manufacturer: str | None, model: str | None, need: str) -> list[dict]:
    """MOCKED: merchant.search -- no live API call. Returns offers whose
    part is in the equipment's category and whose keywords match the
    described need, each with a fit result for this exact equipment.
    Parts that don't fit are still returned (flagged incompatible), the way
    a real marketplace search mixes in listings that don't fit, so the
    caller has to read the fit result rather than assume. Cheapest
    confirmed-fit offers first."""
    need_text = (need or "").lower()
    offers = []
    for (merchant_id, part_number), _listing in LISTINGS.items():
        part = PARTS[part_number]
        if part["category"] != category:
            continue
        if not any(keyword in need_text for keyword in part["keywords"]):
            continue
        offer = get_offer(make_offer_id(merchant_id, part_number))
        offer["compatibility"] = check_compatibility(part_number, manufacturer, model)
        offers.append(offer)

    status_rank = {"confirmed": 0, "unknown_model": 1, "incompatible": 2}
    offers.sort(key=lambda o: (status_rank[o["compatibility"]["status"]], o["total_usd"]))
    return offers


def _cents(amount_usd: float) -> int:
    return int(round(amount_usd * 100))


def create_checkout_session(offer_id: str, quantity: int = 1) -> dict:
    """MOCKED: merchant.create_checkout_session -- no live API call.
    ACP-shaped (see module docstring). Returns {"error": ...} for an
    unknown offer rather than raising."""
    offer = get_offer(offer_id)
    if offer is None:
        return {"error": f"unknown offer {offer_id!r}"}
    quantity = max(1, int(quantity))
    subtotal = _cents(offer["price_usd"]) * quantity
    tax = _cents(subtotal / 100 * MOCK_TAX_RATE)
    shipping = _cents(offer["shipping_usd"])
    line_total = subtotal + tax
    return {
        "id": f"cs_mock_{secrets.token_hex(6)}",
        "protocol": offer["protocol"],
        "status": "ready_for_payment",
        "currency": "usd",
        "merchant": {"id": offer["merchant_id"], "name": offer["merchant_name"]},
        "line_items": [
            {
                "id": "li_1",
                "item": {"id": offer["part_number"], "quantity": quantity},
                "base_amount": subtotal,
                "discount": 0,
                "subtotal": subtotal,
                "tax": tax,
                "total": line_total,
            }
        ],
        "fulfillment_options": [
            {"id": "standard", "type": "shipping", "title": "Standard", "subtotal": shipping, "tax": 0, "total": shipping}
        ],
        "totals": [
            {"type": "subtotal", "amount": subtotal},
            {"type": "tax", "amount": tax},
            {"type": "fulfillment", "amount": shipping},
            {"type": "total", "amount": line_total + shipping},
        ],
        "lead_days": offer["lead_days"],
        "messages": [],
        "source": _SOURCE,
    }


def session_total_cents(session: dict) -> int:
    return next(t["amount"] for t in session["totals"] if t["type"] == "total")


def issue_payment_token(session: dict) -> dict:
    """MOCKED: payment_provider.issue_token -- no live API call. A
    credential limited to one merchant, one amount and a short window,
    shaped after the idea behind ACP's Shared Payment Token and the card
    networks' agent tokens. The buyer's card never appears anywhere."""
    return {
        "id": f"spt_mock_{secrets.token_hex(6)}",
        "merchant_id": session["merchant"]["id"],
        "max_amount_cents": session_total_cents(session),
        "currency": session["currency"],
        "expires_at": (datetime.utcnow() + timedelta(minutes=15)).isoformat(),
    }


def complete_checkout(session: dict, token: dict) -> dict:
    """MOCKED: merchant.complete_checkout -- no live API call. Refuses a
    token scoped to a different merchant, one that doesn't cover the
    session total, or one that has expired -- the scoping a real token
    exists to enforce. Returns {"status": "completed", "order": {...}} or
    {"status": "failed", "reason": ...}."""
    if session.get("status") != "ready_for_payment":
        return {"status": "failed", "reason": "checkout session is not ready for payment"}
    if token.get("merchant_id") != session["merchant"]["id"]:
        return {"status": "failed", "reason": "payment token is scoped to a different merchant"}
    if token.get("max_amount_cents", 0) < session_total_cents(session):
        return {"status": "failed", "reason": "payment token does not cover the checkout total"}
    if datetime.fromisoformat(token["expires_at"]) < datetime.utcnow():
        return {"status": "failed", "reason": "payment token has expired"}
    return {
        "status": "completed",
        "order": {
            "id": f"ord_mock_{secrets.token_hex(5)}",
            "checkout_session_id": session["id"],
            "merchant": session["merchant"],
            "total_cents": session_total_cents(session),
            "currency": session["currency"],
            "estimated_delivery_days": session["lead_days"],
            "source": _SOURCE,
        },
    }
