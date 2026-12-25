from datetime import datetime, UTC, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from ecom_agent.api.main import app
from ecom_agent.api.runs import session
from ecom_agent.jobs import worker
from ecom_agent.persistence import models as m
from ecom_agent.persistence.access import set_role
from ecom_agent.persistence.database import database_engine
from ecom_agent.persistence.seed import seed
from ecom_agent.shared.config import Settings


@pytest.fixture
def api(monkeypatch):
    if not Settings().database_url:
        pytest.skip("No test database")
    engine = database_engine()
    if engine.url.database != "crossr_dev" or engine.url.host not in ("localhost", "127.0.0.1"):
        pytest.skip("Only run against local dev")
    token = uuid4().hex
    monkeypatch.setenv("CROSSR_DEMO_TOKEN", token)
    with engine.connect() as conn:
        tx = conn.begin()
        with Session(conn, expire_on_commit=False, join_transaction_mode="create_savepoint") as db:
            store = seed(db)
            db.commit()
            app.dependency_overrides[session] = lambda: db
            try:
                with TestClient(app) as client:
                    assert client.get("/platform/v1/me").status_code == 401
                    client.headers["Authorization"] = "Bearer " + token
                    client.headers["Idempotency-Key"] = uuid4().hex
                    yield client, db, store
            finally:
                app.dependency_overrides.pop(session)
        tx.rollback()


path = "/platform/v1/runs"


@pytest.mark.parametrize("qty,expected", [(15, 72), (0, 96)])
def test_flow(api, qty, expected):
    client, db, store = api
    body = dict(store_id=str(store), module="supply_chain", as_of="2026-12-01",
                inputs={"inbound": qty})
    assert client.get(path, params={"store_id": str(uuid4())}).status_code == 404
    resp = client.post(path, json=body)
    assert resp.status_code == 202, resp.text
    rid = resp.json()["id"]
    url = path + "/" + rid
    assert client.post(path, json=body).json()["id"] == rid
    body["inputs"]["inbound"] += 1
    assert client.post(path, json=body).status_code == 409
    lease = worker.claim(db)
    assert str(lease[0]) == rid
    db.commit()
    assert worker.finish(db, lease)
    db.commit()
    assert not worker.finish(db, lease)
    result = client.get(url + "/results").json()[0]
    assert result["metrics"]["suggested_qty"] == expected
    evidence = client.get(url + "/evidence/" + result["evidence"][0]).json()
    assert evidence["inputs"]["inbound"] == qty
    review = dict(result_id=result["id"], review_version=0, decision="accept", reason="checked")
    assert client.post(url + "/reviews", json=review).status_code == 403
    set_role(db, store, db.get(m.Run, lease[0]).user_id, "approver", active=True)
    db.commit()
    assert client.post(url + "/reviews", json=review).status_code == 200
    assert client.post(url + "/reviews", json=review).status_code == 409
    history = client.get(url + "/reviews").json()
    assert len(history) == 1 and history[0]["reason"] == "checked"
    assert set(db.scalars(select(m.AuditEvent.action).where(m.AuditEvent.run_id == lease[0]))) == {
        "submit", "claim", "complete", "review"}


def test_reclaim_resume(api, monkeypatch):
    client, db, store = api
    body = dict(store_id=str(store), module="supply_chain", as_of="2026-12-01", inputs={})
    url = path + "/" + client.post(path, json=body).json()["id"]
    old = worker.claim(db)
    db.get(m.Run, old[0]).lease_until = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    fresh = worker.claim(db)
    assert not worker.finish(db, old)
    with monkeypatch.context() as patch:
        def timeout(*args):
            raise TimeoutError
        patch.setattr(worker, "calculate", timeout)
        assert worker.finish(db, fresh)
        db.commit()
    state = client.get(url).json()
    assert state["state"] == "failed"
    resp = client.post(url + "/resume", json={"revision": state["revision"]})
    assert resp.status_code == 202
    assert worker.finish(db, worker.claim(db))
    db.commit()
    assert client.get(url).json()["state"] == "finished"

