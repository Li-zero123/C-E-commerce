"""Run one short, deterministic supply scenario per lease."""
import logging
import time
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select, func, or_, and_
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ecom_agent.persistence import models as m
from ecom_agent.persistence.database import database_engine
from ecom_agent.persistence.access import active_roles
from .common import MODULE, VERSION, audit


def claim(db):
    job = db.scalar(select(m.Run).where(
        m.Run.module == MODULE, m.Run.inputs["workflow"].astext == VERSION,
        or_(m.Run.state == "queued", and_(m.Run.state == "running",
                                        m.Run.lease_until < func.now()))
    ).order_by(m.Run.created_at, m.Run.id).limit(1).with_for_update(skip_locked=True))
    if not job:
        return None
    job.attempt += 1
    job.revision += 1
    job.state = "running"
    job.lease_owner = uuid4().hex
    job.lease_until = db.scalar(select(func.now())) + timedelta(seconds=60)
    audit(db, job, "claim")
    return job.id, job.lease_owner, job.attempt


def calculate(db, run):
    source = db.scalar(select(m.SourceRow)
                       .join(m.RunInput, m.RunInput.snapshot_id == m.SourceRow.snapshot_id)
                       .join(m.Snapshot, m.Snapshot.id == m.SourceRow.snapshot_id)
                       .where(m.RunInput.run_id == run.id, m.Snapshot.state == "ready",
                              m.Snapshot.is_demo, m.Snapshot.dataset == "SC-T1",
                              m.SourceRow.source_key == run.inputs["sku"]))
    if source is None:
        raise ValueError("missing_source")
    values = source.payload
    safety = db.get(m.RuleVersion, run.rule_version_id).params["safety_days"]
    target = values["daily_sales"] * (values["lead_days"] + safety)
    gap = max(0, target - values["available"] - values["fba"] - run.inputs["inbound"])
    carton = values["carton_qty"]
    if carton <= 0:
        raise ValueError("invalid_carton")
    qty = ((max(gap, values["moq"]) + carton - 1) // carton) * carton if gap else 0
    return source, dict(target_qty=target, gap_qty=gap, suggested_qty=qty)


def finish(db, lease):
    run_id, owner, attempt = lease
    run = db.scalar(select(m.Run).where(
        m.Run.id == run_id, m.Run.lease_owner == owner, m.Run.attempt == attempt,
        m.Run.state == "running", m.Run.lease_until > func.clock_timestamp()
    ).with_for_update())
    if not run:
        return False
    now = db.scalar(select(func.clock_timestamp()))
    try:
        if not active_roles(db, run.store_id, run.user_id).intersection({"planner", "buyer"}):
            raise PermissionError
        source, metrics = calculate(db, run)
    except TimeoutError:
        run.error_code = "transient"
    except PermissionError:
        run.error_code = "access_revoked"
    except (ValueError, KeyError, TypeError):
        run.error_code = "invalid_input"
    else:
        result = m.Result(store_id=run.store_id, run_id=run.id,
                          object_key="WH-01:DEMO-01:quantity", status="ok", metrics=metrics,
                          reason_codes=[], missing_fields=[], review_version=0,
                          next_action="review_supplier")
        db.add(result)
        db.flush()
        db.add(m.Evidence(store_id=run.store_id, run_id=run.id, result_id=result.id,
                          source_row_id=source.id, snapshot_id=source.snapshot_id,
                          field_path="$", metric="suggested_qty"))
    run.state = "failed" if run.error_code else "finished"
    run.finished_at = now
    run.lease_owner = run.lease_until = None
    run.revision += 1
    audit(db, run, "complete", outcome=run.state)
    return True


def main():
    engine = database_engine()
    while True:
        try:
            with Session(engine) as db, db.begin():
                lease = claim(db)
            if lease:
                with Session(engine) as db, db.begin():
                    finish(db, lease)
                continue
        except OperationalError:
            logging.warning("Database unavailable; retrying")
        time.sleep(1)


if __name__ == "__main__":
    main()

