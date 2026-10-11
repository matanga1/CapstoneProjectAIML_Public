"""
AgentLogEntry retention tool -- opt-in, not run automatically.

AgentLogEntry is by far the highest-volume table in this app: every tick
writes several rows per agent (perceive/plan/tool_call/tool_result), with
no retention policy, so it grows forever. That's fine for a demo, but a
real deployment running for months across many homes needs a way to prune
old internal-reasoning rows without losing the homeowner-visible history.

Reads whatever database DATABASE_URL points at (the real app DB, same as
report_flag_engagement.py -- this is an operational tool, not a test, so
it deliberately does NOT spin up a throwaway temp DB). Defaults to a dry
run that only reports what it would delete; pass --apply to actually
delete.

Only prunes internal-reasoning entry types (perceive, plan, tool_call,
tool_result, decision, tick_timing, tick_agent_error) older than
--days (default 90) -- the same types _humanize_entry() in main.py
already hides from the homeowner-facing feed, so pruning them never
removes anything a homeowner could see on the dashboard. Homeowner-visible
entry types (nudge, world_event, flag_addressed, renovation_reported,
etc.) are never pruned by this tool; if you need a retention policy for
those too, that's a product decision, not something to default into an
ops script.

Usage:
    python scripts/prune_agent_log.py                 # dry run, 90-day default
    python scripts/prune_agent_log.py --days 30        # dry run, 30-day cutoff
    python scripts/prune_agent_log.py --days 30 --apply # actually delete
"""

import argparse
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import SessionLocal, init_db  # noqa: E402
from app.models import AgentLogEntry  # noqa: E402

# Internal-reasoning types only -- see _humanize_entry() in app/main.py,
# which already treats exactly this set (plus "decision") as content that
# never surfaces on the homeowner-facing dashboard.
PRUNABLE_ENTRY_TYPES = ["perceive", "plan", "tool_call", "tool_result", "decision", "tick_timing", "tick_agent_error"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=90, help="Delete prunable entries older than this many days (default 90).")
    parser.add_argument("--apply", action="store_true", help="Actually delete rows. Without this, only reports what would be deleted.")
    args = parser.parse_args()

    init_db()
    db = SessionLocal()
    try:
        cutoff = datetime.utcnow() - timedelta(days=args.days)
        query = db.query(AgentLogEntry).filter(
            AgentLogEntry.entry_type.in_(PRUNABLE_ENTRY_TYPES),
            AgentLogEntry.created_at < cutoff,
        )
        count = query.count()
        print(f"{count} internal-reasoning AgentLogEntry row(s) older than {args.days} days ({cutoff.isoformat()}Z).")
        if count == 0:
            return
        if not args.apply:
            print("Dry run -- re-run with --apply to actually delete these rows.")
            return
        query.delete(synchronize_session=False)
        db.commit()
        print(f"Deleted {count} row(s).")
    finally:
        db.close()


if __name__ == "__main__":
    main()
