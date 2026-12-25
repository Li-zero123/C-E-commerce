import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from ecom_agent.persistence import models as m
from ecom_agent.persistence.access import active_roles, set_role
from ecom_agent.persistence.database import database_engine
from ecom_agent.persistence.seed import seed
from ecom_agent.shared.config import Settings


@pytest.fixture
def db():
    if not Settings().database_url:
        pytest.skip("Local PostgreSQL not configured")
    engine = database_engine()
    if engine.url.database != "crossr_dev" or engine.url.host not in ("localhost", "127.0.0.1"):
        pytest.skip("Integration fixtures require local crossr_dev")
    with Session(engine) as session:
        seed(session)
        yield session
        session.rollback()
    engine.dispose()


def test_erp_snapshots(db):
    from ecom_agent.adapters.erp_demo import demo
    from ecom_agent.adapters.erp_sync import collect, persist

    store = db.get_one(m.Store, seed(db))
    with demo(str(store.tenant_id), store.external_key) as erp:
        batch = collect(erp, "inventory", store.external_key, size=1)
    snap = persist(db, store.id, batch)
    assert snap.is_demo and snap.state == "ready" and snap.row_count == 2
    rows = db.scalars(sa.select(m.SourceRow).where(m.SourceRow.snapshot_id == snap.id)).all()
    assert len(rows) == 2 and rows[0].payload["available"] == "35"
    failed = persist(db, store.id, dict(batch, failure="incomplete_page"))
    assert failed.state == "rejected" and failed.row_count is None
    assert not db.scalar(sa.select(m.SourceRow).where(m.SourceRow.snapshot_id == failed.id))


def test_schema_and_trace(db):
    assert len(m.Base.metadata.tables) == 25
    assert set(m.Base.metadata.tables) <= set(sa.inspect(db.connection()).get_table_names())
    store = seed(db)
    result, row = db.execute(
        sa.select(m.Result, m.SourceRow)
        .join(m.Evidence, m.Result.id == m.Evidence.result_id)
        .join(m.SourceRow, m.SourceRow.id == m.Evidence.source_row_id)
        .join(m.Run, m.Run.id == m.Result.run_id)
        .where(m.Run.store_id == store, m.Run.request_key == "sc-t1-v1")
    ).one()
    assert result.metrics["suggested_qty"] == 72
    assert row.payload["inbound"] == 15


def test_role_scope(db):
    store = seed(db)
    user = db.scalar(sa.select(m.User.id).where(m.User.issuer == "local-demo"))
    alt = db.scalar(sa.select(m.Store.id).where(m.Store.external_key == "demo-alt"))
    assert active_roles(db, store, user) == {"planner"}
    assert not active_roles(db, alt, user)
    set_role(db, store, user, "planner", active=False)
    assert not active_roles(db, store, user)


def test_cross_store_rejected(db):
    run = db.scalar(sa.select(m.Run).where(m.Run.store_id == seed(db)))
    alt = db.scalar(sa.select(m.Store.id).where(m.Store.external_key == "demo-alt"))
    with pytest.raises(sa.exc.IntegrityError) as error:
        db.add(m.Result(store_id=alt, run_id=run.id, object_key="invalid",
                        status="ok", metrics={}, reason_codes=[], missing_fields=[], review_version=0))
        db.flush()
    assert error.value.orig.sqlstate == "23503"


def test_duplicate_request(db):
    run = db.scalar(sa.select(m.Run).where(m.Run.store_id == seed(db)))
    with pytest.raises(sa.exc.IntegrityError) as error:
        db.add(m.Run(store_id=run.store_id, user_id=run.user_id, module=run.module,
                     rule_version_id=run.rule_version_id, as_of=run.as_of, inputs={},
                     request_key=run.request_key, state="queued", revision=0, attempt=0))
        db.flush()
    assert error.value.orig.sqlstate == "23505"

