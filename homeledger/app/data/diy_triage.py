"""
DIY triage rules: is a given repair safe for a homeowner to attempt?

This is a product and safety judgment encoded as a plain, versioned table
(same approach as the other app/data files: a static dict an eval or test
can assert exact values against, deliberately not a model's opinion).
It is NOT sourced from a standard or a regulator -- it's a deliberately
conservative first pass, written to be reviewed by someone qualified
before anything like it shipped to real homeowners. See "Rules to review"
in docs/agentic-commerce.md.

The default is "not DIY." Three things can only make a verdict more
conservative, never less:

- Free text (the equipment's notes, the stated problem) can ADD a blocker
  ("smells like gas") but can never remove one, so a homeowner-typed note
  or an injected instruction can't talk the system into a purchase.
- Anything unrecognized comes back "not_assessed", which blocks a
  purchase proposal the same way "pro_only" does.
- Appliances that can run on gas or electricity (ranges, dryers) are only
  DIY when the equipment record says electric; unknown fuel is treated as
  gas.
"""

import re

# Category -> why a professional is required. Checked before DIY_OK.
PRO_ONLY_CATEGORIES: dict[str, str] = {
    "furnace": "Gas furnaces involve combustion, gas lines and carbon monoxide risk.",
    "water_heater": "Water heaters involve gas or high-voltage wiring and scald and pressure risk.",
    "hvac": "HVAC work involves refrigerant handling and high-voltage wiring.",
    "heat_pump": "Heat pumps involve refrigerant handling and high-voltage wiring.",
    "air_conditioner": "Air conditioning involves refrigerant handling and high-voltage wiring.",
    "electrical_panel": "Panels and wiring carry shock and fire risk even with the main off.",
    "roof": "Roof work carries fall risk and can void a roofing warranty.",
    "plumbing": "Main and supply plumbing can cause serious water damage if done wrong.",
    "sewer_line": "Sewer lines require specialist equipment and permits.",
    "gas_line": "Gas lines must only be worked on by a licensed professional.",
    "garage_door_opener": "Garage door springs and cables are under dangerous tension.",
}

# Category -> what a safe DIY job in that category looks like. Parts and
# cautions here are generic to the category; the specific part's own
# difficulty comes from the catalog.
DIY_OK: dict[str, dict] = {
    "dishwasher": {
        "why_ok": "The parts are modular and the repair is easy to undo. There's no gas involved, and both power and water can be shut off.",
        "typical_minutes": 60,
        "tools": ["screwdriver set", "pliers", "towels"],
        "cautions": ["Turn off power at the breaker and shut off the water supply first."],
        "electric_only": False,
    },
    "washing_machine": {
        "why_ok": "The parts are modular and easy to swap. There's no gas involved, and both power and water can be shut off.",
        "typical_minutes": 75,
        "tools": ["screwdriver set", "pliers", "bucket", "towels"],
        "cautions": ["Unplug the machine and shut off both water valves first."],
        "electric_only": False,
    },
    "refrigerator": {
        "why_ok": 'This is a part outside the sealed system, like a filter, gasket or fan, which is safe to swap. The sealed refrigerant side is never a DIY job.',
        "typical_minutes": 20,
        "tools": ["screwdriver set"],
        "cautions": [
            "Unplug the refrigerator first.",
            "Never open or work on the sealed refrigerant system. Parts outside it (filters, gaskets, fans, valves) only.",
        ],
        "electric_only": False,
    },
    "garbage_disposal": {
        "why_ok": "A disposal is a self-contained unit with simple parts, and it's easy to isolate at the breaker.",
        "typical_minutes": 45,
        "tools": ["screwdriver set", "allen key", "bucket"],
        "cautions": ["Turn off power at the breaker. Never put a hand in the disposal, even when it's off."],
        "electric_only": False,
    },
    "dryer": {
        "why_ok": "An electric dryer's heating parts swap out with basic tools once it's unplugged. Gas dryers are excluded.",
        "typical_minutes": 45,
        "tools": ["nut driver set", "multimeter", "screwdriver set"],
        "cautions": ["Unplug the dryer first.", "Electric dryers only. Gas dryers are not a DIY job."],
        "electric_only": True,
    },
    "range": {
        "why_ok": 'Electric range elements plug in and swap with a screwdriver once the breaker is off. Gas ranges are excluded.',
        "typical_minutes": 30,
        "tools": ["screwdriver set"],
        "cautions": ["Turn off the range at the breaker first.", "Electric ranges only. Gas ranges are not a DIY job."],
        "electric_only": True,
    },
    "thermostat": {
        "why_ok": 'Thermostats are low voltage and swap simply once power to the system is off.',
        "typical_minutes": 30,
        "tools": ["screwdriver set"],
        "cautions": ["Turn off power to the heating and cooling system at the breaker first."],
        "electric_only": False,
    },
    "smoke_detector": {
        "why_ok": 'Replacing an alarm is a simple swap with a clear self-test afterward.',
        "typical_minutes": 20,
        "tools": ["screwdriver set", "step ladder"],
        "cautions": ["Turn off the circuit for hardwired units. Test the new unit when done."],
        "electric_only": False,
    },
}

# Phrases that block a DIY verdict in ANY category when they show up in the
# equipment's notes or the stated problem. Substring match, lowercase.
SYMPTOM_BLOCKERS: tuple[str, ...] = (
    "gas smell",
    "smell of gas",
    "smells like gas",
    "smell gas",
    "gas leak",
    "carbon monoxide",
    "sparking",
    "sparks",
    "burning smell",
    "burnt smell",
    "smoke",
    "scorch",
    "melted",
    "electric shock",
    "shocked",
    "refrigerant",
    "mold",
    "structural",
)

# Aliases so "Washer" or "fridge" resolve to a rule. Anything that still
# doesn't resolve is "not_assessed".
_ALIASES = {
    "washer": "washing_machine",
    "clothes_washer": "washing_machine",
    "fridge": "refrigerator",
    "disposal": "garbage_disposal",
    "cooktop": "range",
    "oven": "range",
    "stove": "range",
    "ac": "air_conditioner",
    "central_air": "air_conditioner",
    "central_air_conditioner": "air_conditioner",
    "boiler": "furnace",
    "electrical": "electrical_panel",
    "breaker_panel": "electrical_panel",
    "smoke_co_detector": "smoke_detector",
    "co_detector": "smoke_detector",
}


def normalize_category(category: str | None) -> str:
    key = re.sub(r"[\s\-/]+", "_", (category or "").strip().lower())
    return _ALIASES.get(key, key)


def assess(
    category: str | None,
    name: str | None = None,
    model: str | None = None,
    notes: str | None = None,
    failure_description: str | None = None,
) -> dict:
    """Returns {"verdict": "diy_ok" | "pro_only" | "not_assessed", "reason",
    "blockers": [...], "cautions": [...], "typical_minutes", "tools"}.

    Only `notes` and `failure_description` are scanned for symptom blockers
    (not `name`, so a "Smoke Detector" isn't blocked by its own name).
    Everything that reaches a DIY verdict has passed every check below;
    any one failing check is enough to refuse."""
    key = normalize_category(category)
    free_text = f"{notes or ''} {failure_description or ''}".lower()

    blockers = [phrase for phrase in SYMPTOM_BLOCKERS if phrase in free_text]
    if blockers:
        return {
            "verdict": "pro_only",
            "reason": "Reported symptoms point to a safety hazard: " + ", ".join(f"'{b}'" for b in blockers) + ".",
            "blockers": blockers,
            "cautions": [],
            "typical_minutes": None,
            "tools": [],
        }

    if key in PRO_ONLY_CATEGORIES:
        return {
            "verdict": "pro_only",
            "reason": PRO_ONLY_CATEGORIES[key],
            "blockers": [],
            "cautions": [],
            "typical_minutes": None,
            "tools": [],
        }

    rule = DIY_OK.get(key)
    if rule is None:
        return {
            "verdict": "not_assessed",
            "reason": f"No DIY rule exists for category {category!r}, so it isn't treated as DIY.",
            "blockers": [],
            "cautions": [],
            "typical_minutes": None,
            "tools": [],
        }

    if rule["electric_only"]:
        identity_text = f"{name or ''} {model or ''} {notes or ''} {failure_description or ''}".lower()
        if re.search(r"\bgas\b", identity_text) or not re.search(r"\belectric", identity_text):
            return {
                "verdict": "pro_only",
                "reason": f"A {key.replace('_', ' ')} is only DIY when the record says it's electric. This one is gas or its fuel isn't recorded.",
                "blockers": [],
                "cautions": [],
                "typical_minutes": None,
                "tools": [],
            }

    return {
        "verdict": "diy_ok",
        "reason": rule["why_ok"] + " Nothing in the notes or the problem description points to a hazard.",
        "blockers": [],
        "cautions": list(rule["cautions"]),
        "typical_minutes": rule["typical_minutes"],
        "tools": list(rule["tools"]),
    }
