"""Local synthetic SC-T1 fixture. Does not run a forecasting engine."""
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from .access import set_role
from .database import database_engine
from . import models as m


def seed(session):
    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    tenant = UUID("16ad25df-31c0-4a02-bce8-415cf1534dc1")
    store_id = UUID("86b472ec-4ac2-4906-a911-e4bceae01711")
    existing = session.get(m.Store, store_id)
    if existing:
        if existing.tenant_id != tenant or existing.external_key != "demo-us":
            raise ValueError("Unexpected store identity")
        return store_id

    def add(model, **values):
        row = model(**values)
        session.add(row)
        session.flush()
        return row.id

    add(m.Store, id=store_id, tenant_id=tenant, external_key="demo-us",
        name="Demo US", timezone="America/Los_Angeles", active=True)
    add(m.Store, tenant_id=tenant, external_key="demo-alt", name="Demo Alt",
        timezone="UTC", active=True)
    user = add(m.User, issuer="local-demo", subject="planner", tenant_id=tenant, active=True)
    set_role(session, store_id, user, "planner", active=True)
    rule = add(m.RuleVersion, store_id=store_id, module="supply_chain", version="demo-1",
               params={"safety_days": 2}, code_version="fixture", effective_at=stamp)
    run = add(m.Run, store_id=store_id, module="supply_chain", user_id=user,
              rule_version_id=rule, as_of=stamp.date(), request_key="sc-t1-v1",
              inputs={"sku": "DEMO-01", "warehouse": "WH-01"}, state="finished",
              revision=1, attempt=1, finished_at=stamp)
    snapshot = add(m.Snapshot, store_id=store_id, dataset="SC-T1", source_kind="fixture",
                   scope_key="demo-us", schema_version="1", started_at=stamp, ended_at=stamp,
                   state="ready", row_count=1, is_demo=True, quality={"synthetic": True})
    add(m.RunInput, store_id=store_id, run_id=run, snapshot_id=snapshot, input_role="scenario")
    row = add(m.SourceRow, store_id=store_id, snapshot_id=snapshot, source_key="DEMO-01",
              locator="SC-T1", observed_at=stamp,
              payload={"daily_sales": 10, "lead_days": 10, "available": 35,
                       "fba": 0, "inbound": 15, "moq": 60, "carton_qty": 12})
    result = add(m.Result, store_id=store_id, run_id=run, object_key="WH-01:DEMO-01:quantity",
                 status="ok", metrics={"target_qty": 120, "gap_qty": 70, "suggested_qty": 72},
                 reason_codes=[], missing_fields=[], review_version=0)
    add(m.Evidence, store_id=store_id, run_id=run, snapshot_id=snapshot, result_id=result,
        source_row_id=row, metric="suggested_qty", field_path="$")
    add(m.AuditEvent, store_id=store_id, run_id=run, result_id=result, actor="fixture",
        action="seed", request_id="sc-t1-v1", outcome="ok", details={})
    return store_id


if __name__ == "__main__":
    engine = database_engine()
    if engine.url.database != "crossr_dev" or engine.url.host not in ("localhost", "127.0.0.1"):
        raise SystemExit("Demo requires a local crossr_dev database")
    with Session(engine) as session, session.begin():
        print("Demo store:", seed(session))

