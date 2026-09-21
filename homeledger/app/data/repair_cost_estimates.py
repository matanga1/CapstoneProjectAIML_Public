"""
Typical residential repair cost reference table, by equipment category.

Source: Angi's 2026 Cost Guide series (angi.com/articles/...), the same
site already identified as the likely implicit source behind this app's
mocked contractor-quote data (see mock_tools.py's CONTRACTOR_RATES, which
predates this table and is noticeably rougher). Angi states its own
methodology as aggregating verified-project cost data submitted by its
contractor network (e.g. the water heater figure below cites "16,111
verified projects"); figures below were pulled via web search snippets of
each category's current page, not a full page fetch -- this sandbox's
network policy blocks direct access to angi.com the same way it blocked
the government APIs in real_data_tools.py. Verify against the live page
before relying on this for anything beyond a sanity-check range; Angi
updates these pages at least annually (they're dated "2026" as of this
writing).

Used for sanity-checking a contractor quote against a real-world prior --
"is this specific quote plausible" -- not as a guarantee of what any given
repair will actually cost. A quote outside the typical range isn't
necessarily wrong (repairs vary by region, part availability, and the
specific failure), just worth a second look.

"roof" was added after every other category here already had one: it's
one of only three categories mock_tools.CONTRACTOR_RATES special-cases
(alongside water_heater and hvac, both already covered above) rather than
falling back to its generic default range, and until this entry existed
lookup_repair_cost_estimate("roof") silently returned no real anchor at
all for the category with the widest, most volatile mock quote range.
CONTRACTOR_RATES' own remaining rough spots (the appliance categories
below that used to fall back to its generic default instead of a
category-tuned range) were tightened to match this table's real ranges
at the same time -- see mock_tools.py's CONTRACTOR_RATES.
"""

REPAIR_COST_ESTIMATES: dict[str, dict] = {
    "water_heater": {
        "typical_low_usd": 228,
        "typical_high_usd": 1017,
        "average_usd": 615,
        "source": "Angi 2026 Cost Guide (16,111 verified projects)",
    },
    "hvac": {
        "typical_low_usd": 100,
        "typical_high_usd": 3000,
        "average_usd": 350,
        "source": "Angi 2026 Cost Guide -- broad HVAC category; furnace repairs alone typically run $125-$480, AC repairs alone $150-$650",
    },
    "refrigerator": {
        "typical_low_usd": 300,
        "typical_high_usd": 1000,
        "average_usd": 650,
        "source": "Angi/HomeGuide 2026 Cost Guide -- the most expensive common single-appliance repair",
    },
    "dishwasher": {
        "typical_low_usd": 75,
        "typical_high_usd": 600,
        "average_usd": 225,
        "source": "Angi 2026 Cost Guide",
    },
    "washing_machine": {
        "typical_low_usd": 75,
        "typical_high_usd": 700,
        "average_usd": 220,
        "source": "Angi 2026 Cost Guide",
    },
    "dryer": {
        "typical_low_usd": 100,
        "typical_high_usd": 300,
        "average_usd": 200,
        "source": "Angi/HomeGuide 2026 Cost Guide",
    },
    "range": {
        "typical_low_usd": 108,
        "typical_high_usd": 310,
        "average_usd": 190,
        "source": "Angi 2026 Cost Guide -- blends oven ($130-$310, avg $200) and stove ($108-$251, avg $179) repair figures",
    },
    "roof": {
        "typical_low_usd": 395,
        "typical_high_usd": 1967,
        "average_usd": 1173,
        # This is patch/leak-repair pricing, not a full roof replacement
        # (which runs far higher, $8k-$25k+, and isn't what get_contractor_
        # quotes' "roof" category is sanity-checking against here) -- Angi's
        # own broader damage-severity range runs $150-$8,000, so a quote
        # near either end of mock_tools.CONTRACTOR_RATES["roof"] isn't
        # necessarily wrong, just worth the same second look every other
        # category gets.
        "source": "Angi 2026 Cost Guide -- roof repair (not replacement)",
    },
}


def lookup_repair_cost_estimate(category: str) -> dict | None:
    """Static table lookup -- Angi 2026 Cost Guide typical repair cost range."""
    return REPAIR_COST_ESTIMATES.get(category)
