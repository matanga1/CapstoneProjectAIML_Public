"""
What kind of home a row is. The app has no accounts, so without this a home
made by a visitor, a throwaway sample home and the seeded demo home are
indistinguishable in the database. The kind drives the daily tick's cost
rules (see POST /internal/tick-all) and the "sample home" label on the
dashboard.
"""

SEED = "seed"  # the one demo home created by app/seed.py
SAMPLE = "sample"  # made by the "Explore a sample home" button
USER = "user"  # made through the onboarding chat
KINDS = (SEED, SAMPLE, USER)

SEED_ADDRESS = "142 Maple Grove Ct, Springfield, IL"
SAMPLE_ADDRESS = "12 Maple Court (sample home)"
SAMPLE_ADDRESS_SUFFIX = "(sample home)"


def kind_of(home) -> str:
    """A home with no recorded kind (or an unknown one) counts as a user home:
    the safe reading, since it gets the normal rules and no special label."""
    return home.kind if home.kind in KINDS else USER
