"""Restore missing peak demand on a single validated January demo per workspace."""
import argparse

from sqlalchemy import select

from app.database.session import SessionLocal
from app.models.roster import Roster
from app.services.roster_service import evaluate_roster, log_audit
from app.services.simulation_service import run_partial_repair
from scripts.seed import ensure_demo_overrides


def restore(db, workspace):
    roster = db.scalars(select(Roster).where(
        Roster.workspace_id == workspace, Roster.month == "2027-01"
    ).with_for_update()).one()
    if roster.status != "VALIDATED":
        raise ValueError("Expected one validated January demo")
    dates = ensure_demo_overrides(db, workspace)
    if dates:
        log_audit(db, roster.id, "RESTORE_DEMO_OVERRIDES", "Roster", roster.id,
                  {"dates": sorted(map(str, dates)), "config": "URBAN/CS", "minimum": 3},
                  actor="demo_maintenance", workspace_id=workspace)
        result = run_partial_repair(db, roster.id, target_dates=dates, commit=False)
        print(workspace, result)
        db.expire_all()
    summary = evaluate_roster(db, roster)
    print(workspace, len(dates), "added", summary.coverage_metrics(), summary.error_count, "errors")
    if not summary.is_publishable or summary.covered_slots != 1467 or summary.total_required_slots != 1467:
        raise ValueError("Unexpected demo coverage, rolling back")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", action="append", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as db:
        for workspace in args.workspace:
            restore(db, workspace)
        if args.apply:
            db.commit()
            print("Committed")
        else:
            db.rollback()
            print("Dry run rolled back")
