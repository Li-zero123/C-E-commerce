from datetime import UTC, date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ecom_agent.contexts.supply_chain.infrastructure import erp_repositories as repo
from ecom_agent.persistence.models import InventoryLot as InventoryFact
from ecom_agent.persistence.models import Product as ProductFact
from ecom_agent.persistence.models import SalesLine as SalesFact
from ecom_agent.persistence.models import InboundLine as InboundFact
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
    quantity: Decimal = Field(ge=0)
    available: Decimal | None = Field(None, ge=0)
    defective: Decimal | None = Field(None, ge=0)
    unavailable_other: Decimal | None = Field(None, ge=0)


class ProductRow(Item):
    unit: str = Field(min_length=1)
    moq: int | None = Field(None, ge=0)
    procurement_lead_days: int | None = Field(None, ge=0)
    default_carton_qty: int | None = Field(None, gt=0)
    cost: Decimal | None = Field(None, ge=0)


def collect(reader, dataset, store_key, *, erp_store_id=None, scope="local", size=100):
    if dataset not in ("inventory", "products") or scope not in ("local", "fba"):
        raise ERPError("unsupported_mapping")
    stock = dataset == "inventory"
    erp_store_id = erp_store_id or store_key
    filters = {"store_id": erp_store_id, "inventory_scope": scope} if stock else {}
    started, records, failure = datetime.now(UTC), {}, None
    try:
        for raw in reader.rows(dataset, size=size, **filters):
            if raw.get("tenant_id") != reader.config.tenant:
                raise ERPError("tenant_mismatch")
            if stock:
                if str(raw.get("store_id")) != str(erp_store_id):
                    raise ERPError("store_mismatch")
                item = Inventory.model_validate(raw)
                values = repo.inventory(item.model_dump(mode="python"), scope=scope)
                key = item.id
            else:
                item = ProductRow.model_validate(raw)
                values = repo.product(item.model_dump(mode="python"))
                key = item.id
            if key in records:
                raise ERPError("duplicate_source_key")
            values["tenant_id"] = reader.config.tenant
            records[key] = values
    except (ERPError, ValidationError, ValueError, ArithmeticError) as exc:
        failure = str(exc) if isinstance(exc, ERPError) else "invalid_fields"
        records.clear()
    return dict(dataset=dataset, started_at=started, ended_at=datetime.now(UTC),
                store_key=store_key, is_demo=reader.demo, records=records,
                scope_key=scope if stock else "catalog", failure=failure,
                tenant=reader.config.tenant)


def collect_inventory(reader, store_key, *, erp_store_id=None, size=100):
    """Load both inventory scopes without combining in-transit or cash values."""
    start = datetime.now(UTC)
    combined = {}
    try:
        for scope in ("local", "fba"):
            batch = collect(reader, "inventory", store_key, erp_store_id=erp_store_id,
                            scope=scope, size=size)
            if batch["failure"]:
                raise ERPError(batch["failure"])
            combined.update({f"{scope}:{key}": value
                             for key, value in batch["records"].items()})
        # Quality fields are a separate source and must never inflate quantity.
        balances = list(reader.rows("stock/balances", size=size))
        quality = repo.unique_balances(balances)
        for key, record in combined.items():
            match = quality.get((record["warehouse"], record["sku"], record["batch_key"]))
            if match:
                record["defective"] = (Decimal(str(match["defective"]))
                                       if match.get("defective") is not None else None)
                record["unavailable_other"] = (
                    Decimal(str(match["unavailable_other"]))
                    if match.get("unavailable_other") is not None else None)
        return dict(dataset="inventory", started_at=start, ended_at=datetime.now(UTC),
                    store_key=store_key, is_demo=reader.demo, records=combined,
                    scope_key="all", failure=None, tenant=reader.config.tenant)
    except (ERPError, ValueError, ValidationError):
        return dict(dataset="inventory", started_at=start, ended_at=datetime.now(UTC),
                    store_key=store_key, is_demo=reader.demo, records={},
                    scope_key="all", failure="invalid_or_incomplete_inventory",
                    tenant=reader.config.tenant)


def collect_sales(reader, store_key, *, erp_store_name=None, date_from, date_to, size=100):
    start, records, failure = datetime.now(UTC), {}, None
    try:
        for order in reader.rows("sales-orders", size=size, date_from=date_from.isoformat(),
                                 date_to=date_to.isoformat(), store_name=erp_store_name or store_key):
            if order.get("tenant_id") != reader.config.tenant:
                raise ERPError("tenant_mismatch")
            for line in repo.sales_lines(order):
                key = "|".join((line["platform"], line["order_no"], line["line_key"]))
                if key in records:
                    raise ERPError("duplicate_source_key")
                records[key] = line | {"tenant_id": reader.config.tenant}
    except (ERPError, ValidationError, ValueError, ArithmeticError):
        failure, records = "invalid_or_incomplete_sales", {}
    return dict(dataset="sales_lines", started_at=start, ended_at=datetime.now(UTC),
                store_key=store_key, is_demo=reader.demo, records=records,
                scope_key=f"{date_from.isoformat()}:{date_to.isoformat()}",
                failure=failure, tenant=reader.config.tenant)


def collect_quotes(reader, store_key, sku, *, size=100):
    start, records, failure = datetime.now(UTC), {}, None
    try:
        for raw in reader.rows("supplier-quotes", size=size, sku=sku):
            row = repo.supplier_quote(raw)
            if row["sku"] != sku or row["source_id"] in records:
                raise ERPError("quote_scope_or_key_conflict")
            records[row["source_id"]] = row | {"tenant_id": reader.config.tenant}
    except (ERPError, ValidationError, ValueError, ArithmeticError, KeyError, TypeError):
        failure, records = "invalid_or_incomplete_quotes", {}
    return dict(dataset="supplier_quotes", started_at=start, ended_at=datetime.now(UTC),
                store_key=store_key, is_demo=reader.demo, records=records,
                scope_key=f"sku:{sku}", failure=failure, tenant=reader.config.tenant)


def collect_safety(reader, store_key, sku, *, erp_store_name=None, size=100):
    start, records, failure = datetime.now(UTC), {}, None
    try:
        for raw in reader.rows("replenishment", size=size, sku=sku,
                               store_name=erp_store_name or store_key):
            if raw.get("tenant_id") not in (None, reader.config.tenant):
                raise ERPError("tenant_mismatch")
            row = repo.safety_record(raw)
            if row["sku"] != sku or row["source_id"] in records:
                raise ERPError("safety_scope_or_key_conflict")
            records[row["source_id"]] = row | {"tenant_id": reader.config.tenant}
    except (ERPError, ValidationError, ValueError, ArithmeticError, KeyError, TypeError):
        failure, records = "invalid_or_incomplete_safety", {}
    return dict(dataset="replenishment", started_at=start, ended_at=datetime.now(UTC),
                store_key=store_key, is_demo=reader.demo, records=records,
                scope_key=f"sku:{sku}", failure=failure, tenant=reader.config.tenant)


def collect_inbound(reader, store_key, *, erp_store_name=None, date_from=None, date_to=None, size=100):
    """Read and deduplicate transfers, purchase orders and shipments."""
    start, records = datetime.now(UTC), {}
    try:
        for source_kind, resource in (("transfer", "stock/transfers"),
                                      ("purchase", "purchase-orders"),
                                      ("shipment", "shipments")):
            filters = {"store_name": erp_store_name or store_key}
            if date_from:
                filters["date_from"] = date_from.isoformat()
            if date_to:
                filters["date_to"] = date_to.isoformat()
            for raw in reader.rows(resource, size=size, **filters):
                if raw.get("tenant_id") not in (None, reader.config.tenant):
                    raise ERPError("tenant_mismatch")
                for line in repo.inbound_lines(raw, source_kind=source_kind):
                    key = (line["movement_key"], line["line_key"])
                    if key in records and records[key] != line:
                        raise ERPError("conflicting_inbound_duplicate")
                    records[key] = line | {"tenant_id": reader.config.tenant}
    except (ERPError, ValidationError, ValueError, ArithmeticError, KeyError, TypeError):
        return dict(dataset="inbound_lines", started_at=start, ended_at=datetime.now(UTC),
                    store_key=store_key, is_demo=reader.demo, records={}, scope_key="all",
                    failure="invalid_or_incomplete_inbound", tenant=reader.config.tenant)
    return dict(dataset="inbound_lines", started_at=start, ended_at=datetime.now(UTC),
                store_key=store_key, is_demo=reader.demo, records=records, scope_key="all",
                failure=None, tenant=reader.config.tenant)


def persist(session, store_id, batch):
    store = session.get_one(Store, store_id)
    if (not store.active or store.external_key != batch["store_key"]
            or str(store.tenant_id) != batch["tenant"]):
        raise ERPError("store_mismatch")
    failure = batch["failure"]
    snapshot = Snapshot(
        store_id=store_id, source_kind="erp", dataset=batch["dataset"],
        scope_key=batch["scope_key"], schema_version="2", is_demo=batch["is_demo"],
        started_at=batch["started_at"], ended_at=batch["ended_at"],
        state="rejected" if failure else "ready",
        row_count=None if failure else len(batch["records"]),
        quality={"error": failure} if failure else {
            "missing_fields": sorted({
                field for values in batch["records"].values()
                for field in values.get("missing_fields", [])
            }),
            "quality_unknown_rows": sum(
                1 for values in batch["records"].values()
                if batch["dataset"] == "inventory"
                and (values.get("defective") is None or values.get("unavailable_other") is None)
            ),
        },
    )
    session.add(snapshot)
    session.flush()
    if failure:
        return snapshot

    for key, values in batch["records"].items():
        source = SourceRow(store_id=store_id, snapshot_id=snapshot.id, source_key=key,
                           locator=f"{snapshot.dataset}:{key}", observed_at=snapshot.ended_at,
                           payload={k: v.isoformat() if isinstance(v, (date, datetime)) else
                                    str(v) if isinstance(v, Decimal) else v
                                    for k, v in values.items()})
        session.add(source)
        session.flush()
        common = dict(store_id=store_id, snapshot_id=snapshot.id, source_row_id=source.id)
        if batch["dataset"] == "products":
            session.add(ProductFact(**common, sku=values["sku"], unit=values["unit"],
                                    moq=values["moq"], carton_qty=values["carton_qty"],
                                    lead_days=values["lead_days"], unit_cost=values["unit_cost"],
                                    currency=values["currency"]))
        elif batch["dataset"] == "inventory":
            session.add(InventoryFact(**common, sku=values["sku"],
                                      warehouse=values["warehouse"], scope=values["scope"],
                                      batch_key=values["batch_key"], book_qty=values["book_qty"],
                                      on_hand=values["on_hand"],
                                      available=values["available"], reserved=values["reserved"],
                                      defective=values["defective"],
                                      unavailable_other=values["unavailable_other"]))
        elif batch["dataset"] == "sales_lines":
            session.add(SalesFact(**common, platform=values["platform"],
                                  order_no=values["order_no"], line_key=values["line_key"],
                                  sku=values["sku"], sold_at=values["sold_at"],
                                  qty=values["qty"], cancelled=values["cancelled"],
                                  fulfilled_qty=values.get("fulfilled_qty"),
                                  fulfilled_at=values.get("fulfilled_at"),
                                  currency=values["currency"], gross=values.get("gross"),
                                  discount=values.get("discount")))
        elif batch["dataset"] == "inbound_lines":
            session.add(InboundFact(**common, movement_key=values["movement_key"],
                                    line_key=values["line_key"], sku=values["sku"],
                                    destination=values["destination"], eta=values["eta"],
                                    sent_qty=values["sent_qty"], received_qty=values["received_qty"],
                                    state=values["state"]))
        elif batch["dataset"] == "supplier_quotes":
            from ecom_agent.persistence.models import SupplierQuote
            session.add(SupplierQuote(
                **common, supplier_key=values["supplier_key"], sku=values["sku"],
                quote_key=values["quote_key"], version=values["version"],
                unit_price=values["unit_price"], currency=values["currency"],
                moq=values["moq"], lead_days=values["lead_days"],
                valid_from=values["valid_from"], valid_to=values["valid_to"],
                enabled=values["enabled"], compliance=values["compliance"],
                quality_note=values["quality_note"]))
    session.flush()
    return snapshot

