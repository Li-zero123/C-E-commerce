"""Collect outside a transaction, then persist one validated batch."""
from datetime import UTC, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ecom_agent.persistence.models import Snapshot, SourceRow, Store
from .erp import ERPError


class Item(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True, str_strip_whitespace=True,
                              allow_inf_nan=False, hide_input_in_errors=True)
    id: str = Field(min_length=1)
    sku: str = Field(min_length=1)
    tenant_id: str


class Inventory(Item):
    store_id: str
    wid: str = Field(min_length=1)
    batch_no: str = Field(min_length=1)
    on_hand: Decimal = Field(alias="quantity", ge=0)
    available: Decimal = Field(ge=0)


class Product(Item):
    unit: str = Field(min_length=1)
    moq: int | None = Field(None, ge=0)
    lead_days: int | None = Field(None, alias="procurement_lead_days", ge=0)
    carton_qty: int | None = Field(None, alias="default_carton_qty", gt=0)
    unit_cost: Decimal | None = Field(None, alias="cost", ge=0)


def collect(reader, dataset, store_key, *, scope="local", size=100):
    if dataset not in ("inventory", "products") or scope not in ("local", "fba"):
        raise ERPError("unsupported_mapping")
    is_stock = dataset == "inventory"
    filters = dict(store_id=store_key, inventory_scope=scope) if is_stock else {}
    started = datetime.now(UTC)
    records = {}
    failure = None
    try:
        for raw in reader.rows(dataset, size=size, **filters):
            item = (Inventory if is_stock else Product).model_validate(raw)
            if item.tenant_id != reader.config.tenant:
                raise ERPError("tenant_mismatch")
            if is_stock and (item.store_id != store_key or item.available > item.on_hand):
                raise ERPError("invalid_inventory")
            if item.id in records:
                raise ERPError("duplicate_source_key")
            records[item.id] = item.model_dump(mode="json")
    except (ERPError, ValidationError) as exc:
        failure = str(exc) if isinstance(exc, ERPError) else "invalid_fields"
        records.clear()
    return dict(dataset=dataset, started_at=started, ended_at=datetime.now(UTC),
                store_key=store_key, is_demo=reader.demo, records=records,
                scope_key=scope if is_stock else "catalog", failure=failure,
                tenant=reader.config.tenant)


def persist(session, store_id, batch):
    store = session.get_one(Store, store_id)
    if (not store.active or store.external_key != batch["store_key"]
            or str(store.tenant_id) != batch["tenant"]):
        raise ERPError("store_mismatch")
    failed = batch["failure"]
    snapshot = Snapshot(
        store_id=store_id, source_kind="erp", dataset=batch["dataset"],
        scope_key=batch["scope_key"], schema_version="1", is_demo=batch["is_demo"],
        started_at=batch["started_at"], ended_at=batch["ended_at"],
        state="rejected" if failed else "ready",
        row_count=None if failed else len(batch["records"]),
        quality={"error": failed} if failed else {},
    )
    session.add(snapshot)
    session.flush()
    if not failed:
        for key, values in batch["records"].items():
            session.add(SourceRow(store_id=store_id, snapshot_id=snapshot.id,
                                  source_key=key, locator=f"{snapshot.dataset}:{key}",
                                  observed_at=snapshot.ended_at, payload=values))
        session.flush()
    return snapshot

