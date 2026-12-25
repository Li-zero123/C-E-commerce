"""Offline identity and SC-T1 job API. No external systems are called."""
from datetime import date, timedelta
import csv
import io
import json
from functools import lru_cache
from secrets import compare_digest
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ecom_agent.jobs.common import MODULE, VERSION, audit
from ecom_agent.persistence import models as m
from ecom_agent.persistence.access import active_roles
from ecom_agent.persistence.database import database_engine
from ecom_agent.shared.config import Settings
from ecom_agent.contexts.supply_chain.decision import inventory_health, inbound_totals, replenishment_health, sales_velocity
from ecom_agent.contexts.supply_chain.supplier_selection import compare_quotes
from ecom_agent.contexts.supply_chain.procurement_plan import procurement_scenarios

router = APIRouter()
prefix = "/platform/v1"
engine = lru_cache(maxsize=1)(database_engine)


def session():
    try:
        with Session(engine(), expire_on_commit=False) as db:
            yield db
    except (RuntimeError, SQLAlchemyError):
        raise HTTPException(503) from None


DB = Annotated[Session, Depends(session)]


def identity(db: DB, auth: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    key = Settings().demo_token
    if not key or len(key.get_secret_value()) < 32:
        raise HTTPException(503)
    if not auth or not compare_digest(auth.credentials.encode(), key.get_secret_value().encode()):
        raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})
    user = db.scalars(select(m.User).where(
        m.User.issuer == "local-demo", m.User.subject == "planner",
        m.User.active)).one_or_none()
    if not user:
        raise HTTPException(401)
    return user.id


Actor = Annotated[UUID, Depends(identity)]


def permit(db, store_id, actor, *required):
    roles = active_roles(db, store_id, actor)
    if not roles:
        raise HTTPException(404)
    if not roles.intersection(required):
        raise HTTPException(403)
    return roles


def fetch(db, actor, run_id, *, lock=False):
    stmt = select(m.Run).where(m.Run.id == run_id, m.Run.module == MODULE)
    run = db.scalar(stmt.with_for_update() if lock else stmt)
    if not run:
        raise HTTPException(404)
    permit(db, run.store_id, actor, "planner", "buyer", "viewer", "approver")
    return run


class Input(BaseModel, extra="forbid"):
    inbound: int = Field(default=15, ge=0, le=100000, strict=True)
    sku: Literal["DEMO-01"] = "DEMO-01"
    warehouse: Literal["WH-01"] = "WH-01"


class Submission(BaseModel, extra="forbid"):
    module: Literal["supply_chain"]
    store_id: UUID
    as_of: date
    inputs: Input


class Resume(BaseModel, extra="forbid"):
    revision: int


class Review(BaseModel, extra="forbid"):
    result_id: UUID
    review_version: int = Field(ge=0)
    decision: Literal["accept", "reject"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class HealthInput(BaseModel, extra="forbid"):
    sku: str = Field(min_length=1)
    as_of: date
    coverage_start: date | None = None
    sales_lines: list[dict] = Field(default_factory=list)
    inventory_rows: list[dict] = Field(default_factory=list)
    inbound_rows: list[dict] = Field(default_factory=list)
    lead_days: int | None = Field(default=None, ge=0)
    safety_days: int | None = Field(default=None, ge=0)
    moq: int | None = Field(default=None, ge=0)
    carton_qty: int | None = Field(default=None, gt=0)
    unit_cost: float | None = Field(default=None, ge=0)
    currency: str | None = None
    budget: float | None = Field(default=None, gt=0)


class QuoteInput(BaseModel, extra="forbid"):
    quote_key: str | None = None
    supplier_key: str | None = None
    sku: str
    unit_price: float | None = Field(default=None, ge=0)
    currency: str | None = None
    moq: int | None = Field(default=None, ge=0)
    lead_days: int | None = Field(default=None, ge=0)
    valid_from: date | None = None
    valid_to: date | None = None
    enabled: bool | None = None
    compliance: str | None = None
    quality_note: str | None = None
    quality_verified: bool = False


class QuoteComparison(BaseModel, extra="forbid"):
    store_id: UUID
    as_of: date
    currency: Literal["CNY"] = "CNY"
    quotes: list[QuoteInput]


class ProcurementScenarioInput(BaseModel, extra="forbid"):
    store_id: UUID
    sku: str = Field(min_length=1)
    as_of: date
    daily_avg: float = Field(gt=0)
    safety_days: int = Field(ge=0)
    inventory_rows: list[dict] = Field(default_factory=list)
    inbound_rows: list[dict] = Field(default_factory=list)
    carton_qty: int = Field(gt=0)
    budget: float = Field(gt=0)
    quotes: list[QuoteInput]


def summary(run):
    return {k: getattr(run, k) for k in (
        "id", "module", "store_id", "as_of", "state", "revision", "attempt",
        "rule_version_id", "error_code", "created_at", "finished_at", "inputs")}


@router.get("/health/ready")
def ready(db: DB):
    if db.scalar(text("SELECT version_num FROM alembic_version")) != "0003":
        raise HTTPException(503)
    return {"database": "ready", "worker": "not_monitored"}


@router.get(prefix + "/me")
def me(db: DB, actor: Actor):
    stores = db.scalars(select(m.Store).join(m.Membership, m.Membership.store_id == m.Store.id)
                        .where(m.Membership.user_id == actor, m.Membership.active, m.Store.active)
                        .distinct())
    return {"user_id": actor, "stores": [
        {"id": s.id, "name": s.name, "roles": sorted(active_roles(db, s.id, actor))}
        for s in stores]}


@router.post(prefix + "/supply-chain/health")
def supply_chain_health(body: HealthInput, db: DB, actor: Actor):
    """Read-only health calculation from normalized facts or offline fixtures."""
    stores = db.scalars(select(m.Store).join(m.Membership, m.Membership.store_id == m.Store.id)
                        .where(m.Membership.user_id == actor, m.Membership.active, m.Store.active)).all()
    if not stores:
        raise HTTPException(404)
    velocity = sales_velocity(body.sales_lines, sku=body.sku, as_of=body.as_of,
                              coverage_start=body.coverage_start)
    daily = velocity[30]["daily_avg"]
    required = (body.lead_days, body.safety_days, body.moq, body.carton_qty)
    if any(value is None for value in required):
        return {"status": "blocked", "reason": "missing_replenishment_parameters", "sales": velocity}
    inbound = inbound_totals(body.inbound_rows, sku=body.sku,
                             target_arrival_date=body.as_of + timedelta(days=body.lead_days), complete=True)
    inventory = inventory_health(body.inventory_rows, sku=body.sku)
    result = replenishment_health(sku=body.sku, as_of=body.as_of, daily_avg=daily,
                                  lead_days=body.lead_days, safety_days=body.safety_days,
                                  inventory=inventory, inbound=inbound, moq=body.moq,
                                  carton_qty=body.carton_qty, unit_cost=body.unit_cost,
                                  currency=body.currency, budget=body.budget)
    return {"sales": velocity, "result": result}


@router.post(prefix + "/supply-chain/suppliers/compare")
def supplier_comparison(body: QuoteComparison, db: DB, actor: Actor):
    permit(db, body.store_id, actor, "planner", "buyer", "viewer", "approver")
    return compare_quotes([quote.model_dump() for quote in body.quotes],
                          as_of=body.as_of, currency=body.currency)


@router.post(prefix + "/supply-chain/procurement-scenarios")
def procurement_scenario_view(body: ProcurementScenarioInput, db: DB, actor: Actor):
    permit(db, body.store_id, actor, "planner", "buyer", "viewer", "approver")
    inventory = inventory_health(body.inventory_rows, sku=body.sku)
    return procurement_scenarios(
        as_of=body.as_of, sku=body.sku, daily_avg=body.daily_avg,
        safety_days=body.safety_days, inventory=inventory,
        inbound_rows=body.inbound_rows, carton_qty=body.carton_qty,
        quotes=[quote.model_dump() for quote in body.quotes], budget=body.budget,
    )


@router.post(prefix + "/runs", status_code=202)
def submit(body: Submission, db: DB, actor: Actor,
           idempotency_key: Annotated[str, Header(min_length=1, max_length=100,
                                                   pattern=r"^[A-Za-z0-9._:-]+$")]):
    store = body.store_id
    permit(db, store, actor, "buyer", "planner")
    rule = db.scalar(select(m.RuleVersion).where(
        m.RuleVersion.store_id == store, m.RuleVersion.module == MODULE,
        m.RuleVersion.version == "demo-1"))
    snapshot = db.scalars(select(m.Snapshot).where(
        m.Snapshot.store_id == store, m.Snapshot.is_demo, m.Snapshot.state == "ready",
        m.Snapshot.source_kind == "fixture", m.Snapshot.dataset == "SC-T1"
    ).order_by(m.Snapshot.created_at.desc())).first()
    if not rule or not snapshot:
        raise HTTPException(503)
    key = dict(store_id=store, user_id=actor, module=MODULE, request_key=idempotency_key)
    inputs = body.inputs.model_dump() | {"workflow": VERSION}
    run = db.scalar(insert(m.Run).values(
        **key, as_of=body.as_of, inputs=inputs, state="queued", revision=0,
        attempt=0, rule_version_id=rule.id
    ).on_conflict_do_nothing(index_elements=list(key)).returning(m.Run))
    if run is None:
        run = db.scalar(select(m.Run).filter_by(**key))
        if run.inputs != inputs or run.as_of != body.as_of:
            raise HTTPException(409)
    else:
        db.add(m.RunInput(store_id=store, run_id=run.id, snapshot_id=snapshot.id,
                          input_role="scenario"))
        audit(db, run, "submit", actor=actor)
    db.commit()
    return summary(run)


@router.get(prefix + "/runs")
def listing(store_id: UUID, db: DB, actor: Actor, limit: int = Query(50, ge=1, le=100),
            offset: int = Query(0, ge=0)):
    permit(db, store_id, actor, "planner", "buyer", "viewer", "approver")
    return [summary(r) for r in db.scalars(select(m.Run).where(
        m.Run.store_id == store_id, m.Run.module == MODULE
    ).order_by(m.Run.created_at.desc(), m.Run.id.desc()).limit(limit).offset(offset))]


@router.get(prefix + "/runs/{run_id}")
def detail(run_id: UUID, db: DB, actor: Actor):
    return summary(fetch(db, actor, run_id))


@router.get(prefix + "/runs/{run_id}/results")
def results(run_id: UUID, db: DB, actor: Actor):
    run = fetch(db, actor, run_id)
    return [dict(id=r.id, object_key=r.object_key, status=r.status, metrics=r.metrics,
                 review_version=r.review_version, next_action=r.next_action,
                 evidence=list(db.scalars(select(m.Evidence.id).where(m.Evidence.result_id == r.id))))
            for r in db.scalars(select(m.Result).where(m.Result.run_id == run.id))]


@router.get(prefix + "/runs/{run_id}/results/export")
def export_results(run_id: UUID, db: DB, actor: Actor):
    run = fetch(db, actor, run_id)
    if run.state != "finished":
        raise HTTPException(409)
    rows = db.scalars(select(m.Result).where(
        m.Result.store_id == run.store_id, m.Result.run_id == run.id
    ).order_by(m.Result.object_key, m.Result.id)).all()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["run_id", "as_of", "object_key", "status", "metrics_json",
                     "reason_codes", "missing_fields", "next_action", "explanation"])
    for result in rows:
        writer.writerow([str(run.id), run.as_of.isoformat(), result.object_key, result.status,
                         json.dumps(result.metrics, ensure_ascii=False, sort_keys=True),
                         "|".join(result.reason_codes or []), "|".join(result.missing_fields or []),
                         result.next_action or "", result.explanation or ""])
    db.add(m.AuditEvent(store_id=run.store_id, run_id=run.id, actor=str(actor),
                        action="export_results", request_id=uuid4().hex, outcome="ok",
                        details={"format": "csv", "row_count": len(rows)}))
    db.commit()
    content = "\ufeff" + output.getvalue()
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="supply-chain-{run.id}.csv"'})


@router.get(prefix + "/runs/{run_id}/evidence/{evidence_id}")
def evidence(run_id: UUID, evidence_id: UUID, db: DB, actor: Actor):
    run = fetch(db, actor, run_id)
    row = db.scalar(select(m.SourceRow).join(m.Evidence, m.Evidence.source_row_id == m.SourceRow.id)
                    .where(m.Evidence.id == evidence_id, m.Evidence.run_id == run.id))
    if not row:
        raise HTTPException(404)
    allowed = {"daily_sales", "lead_days", "available", "fba", "inbound", "moq", "carton_qty"}
    return {"snapshot_id": row.snapshot_id, "observed_at": row.observed_at,
            "source": {k: v for k, v in row.payload.items() if k in allowed},
            "inputs": run.inputs, "rule": db.get(m.RuleVersion, run.rule_version_id).version}


@router.post(prefix + "/runs/{run_id}/resume", status_code=202)
def resume(run_id: UUID, body: Resume, db: DB, actor: Actor):
    run = fetch(db, actor, run_id, lock=True)
    permit(db, run.store_id, actor, "planner")
    if (run.revision != body.revision or run.state != "failed"
            or run.error_code != "transient" or run.inputs.get("workflow") != VERSION):
        raise HTTPException(409)
    run.revision += 1
    run.state, run.error_code, run.finished_at = "queued", None, None
    audit(db, run, "resume", actor=actor)
    db.commit()
    return summary(run)


@router.get(prefix + "/runs/{run_id}/reviews")
def history(run_id: UUID, db: DB, actor: Actor):
    run = fetch(db, actor, run_id)
    rows = db.scalars(select(m.Review).join(m.Result, m.Review.result_id == m.Result.id)
                      .where(m.Result.run_id == run.id, m.Review.store_id == run.store_id)
                      .order_by(m.Review.created_at.desc()))
    return [dict(version=r.version, decision=r.decision, reason=r.reason,
                 created_at=r.created_at, result_id=r.result_id) for r in rows]


@router.post(prefix + "/runs/{run_id}/reviews")
def review(run_id: UUID, body: Review, db: DB, actor: Actor):
    run = fetch(db, actor, run_id)
    permit(db, run.store_id, actor, "approver")
    result = db.scalar(select(m.Result).where(
        m.Result.id == body.result_id, m.Result.run_id == run.id).with_for_update())
    if not result:
        raise HTTPException(404)
    if result.review_version != body.review_version or run.state != "finished":
        raise HTTPException(409)
    result.review_version += 1
    db.add(m.Review(store_id=run.store_id, result_id=result.id, user_id=actor,
                    role="approver", version=result.review_version, decision=body.decision,
                    reason=body.reason))
    audit(db, run, "review", actor=actor, result_id=result.id)
    db.commit()
    return {"review_version": result.review_version}

