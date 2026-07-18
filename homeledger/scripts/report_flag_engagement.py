"""
Per-flag_type engagement report -- the A/B verdict artifact for the
Coverage agent's gap-vs-savings split.

Reads whatever database DATABASE_URL points at (the same demo/dev DB the
app itself uses -- unlike verify_wiring.py and eval_agents.py, this does
NOT spin up a throwaway temp DB, since the whole point is to report on
real accumulated activity) and prints, per flag_type: how many flags were
raised, how many nudges tied to them were drafted, how many of those were
dispatched vs. queued, and of the dispatched ones, how many the homeowner
engaged with ("I'm on it") vs. dismissed, plus the resulting engagement
rate (engaged / dispatched).

Run some ticks, click a few nudge-response buttons on the dashboard, then:
    python scripts/report_flag_engagement.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import SessionLocal, init_db  # noqa: E402
from app.models import AgentLogEntry, LedgerFlag  # noqa: E402

UNCLASSIFIED = "unclassified"


def _flag_type_for_nudge(nudge_content: dict, flags_by_id: dict[int, LedgerFlag]) -> str:
    related_flag_id = nudge_content.get("related_flag_id")
    flag = flags_by_id.get(related_flag_id) if related_flag_id else None
    if flag is None or not flag.flag_type:
        return UNCLASSIFIED
    return flag.flag_type


def main() -> None:
    init_db()
    db = SessionLocal()
    try:
        flags = db.query(LedgerFlag).all()
        flags_by_id = {f.id: f for f in flags}

        raised: dict[str, int] = {}
        for f in flags:
            key = f.flag_type or UNCLASSIFIED
            raised[key] = raised.get(key, 0) + 1

        drafted: dict[str, int] = {}
        dispatched: dict[str, int] = {}
        queued: dict[str, int] = {}
        for n in db.query(AgentLogEntry).filter_by(entry_type="nudge").all():
            ftype = _flag_type_for_nudge(n.content or {}, flags_by_id)
            drafted[ftype] = drafted.get(ftype, 0) + 1
            status = (n.content or {}).get("status")
            if status == "dispatched":
                dispatched[ftype] = dispatched.get(ftype, 0) + 1
            elif status == "queued":
                queued[ftype] = queued.get(ftype, 0) + 1

        # A homeowner could click a response button more than once (there's
        # no de-dup at write time -- keeping the write path trivial per the
        # spec's "minimal loop"), so count distinct nudge_log_ids per
        # response rather than raw response rows, or the engagement rate
        # could read above 100%.
        engaged_nudge_ids: dict[str, set] = {}
        dismissed_nudge_ids: dict[str, set] = {}
        for r in db.query(AgentLogEntry).filter_by(entry_type="nudge_response").all():
            content = r.content or {}
            ftype = content.get("flag_type") or UNCLASSIFIED
            nudge_log_id = content.get("nudge_log_id")
            if content.get("response") == "engaged":
                engaged_nudge_ids.setdefault(ftype, set()).add(nudge_log_id)
            elif content.get("response") == "dismissed":
                dismissed_nudge_ids.setdefault(ftype, set()).add(nudge_log_id)

        all_types = sorted(
            set(raised) | set(drafted) | set(dispatched) | set(queued) | set(engaged_nudge_ids) | set(dismissed_nudge_ids)
        )

        columns = ["flag_type", "raised", "drafted", "dispatched", "queued", "engaged", "dismissed", "engage_rate"]
        widths = [14, 8, 9, 12, 8, 9, 11, 13]
        header = "".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(columns, widths)))
        print(header)
        print("-" * len(header))

        if not all_types:
            print("(no flags raised yet -- run a few ticks first)")
            return

        for ftype in all_types:
            r = raised.get(ftype, 0)
            d = drafted.get(ftype, 0)
            disp = dispatched.get(ftype, 0)
            q = queued.get(ftype, 0)
            e = len(engaged_nudge_ids.get(ftype, ()))
            dm = len(dismissed_nudge_ids.get(ftype, ()))
            rate = f"{e / disp:.0%}" if disp else "n/a"
            row = [ftype, str(r), str(d), str(disp), str(q), str(e), str(dm), rate]
            print("".join(c.ljust(w) if i == 0 else c.rjust(w) for i, (c, w) in enumerate(zip(row, widths))))
    finally:
        db.close()


if __name__ == "__main__":
    main()
