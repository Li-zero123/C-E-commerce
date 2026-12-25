"""Canonical ERP mappings for supply decisions; no business writes."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class CleanModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore", hide_input_in_errors=True)


class ProductRecord(CleanModel):
    source_id: str = Field(alias="id", min_length=1)
    tenant_id: str = Field(min_length=1)
    sku: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    moq: int | None = Field(None, ge=0)
    lead_days: int | None = Field(None, alias="procurement_lead_days", ge=0)
    carton_qty: int | None = Field(None, alias="default_carton_qty", gt=0)
    unit_cost: Decimal | None = Field(None, alias="cost", ge=0)


def product(raw):
    row = ProductRecord.model_validate(raw)
    return {
        "source_id": row.source_id,
        "sku": row.sku,
        "unit": row.unit,
        "moq": row.moq,
        "lead_days": row.lead_days,
        "carton_qty": row.carton_qty,
        "unit_cost": row.unit_cost,
        # The replenishment parameter contract defines products.cost as CNY.
        "currency": "CNY" if row.unit_cost is not None else None,
        "missing_fields": [key for key in ("moq", "lead_days", "carton_qty", "unit_cost")
                           if getattr(row, key) is None],
    }


def supplier_quote(raw):
    for key in ("id", "quote_no", "supplier_id", "sku", "currency", "valid_from"):
        if raw.get(key) is None or not str(raw[key]).strip():
            raise ValueError("missing_quote_field")
    if type(raw.get("enabled")) is not bool:
        raise ValueError("invalid_quote_enabled")
    unit_price = Decimal(str(raw["unit_price"]))
    if not unit_price.is_finite() or unit_price < 0:
        raise ValueError("invalid_quote_price")
    valid_from = date.fromisoformat(str(raw["valid_from"])[:10])
    valid_to = date.fromisoformat(str(raw["valid_to"])[:10]) if raw.get("valid_to") else None
    if valid_to is not None and valid_to < valid_from:
        raise ValueError("invalid_quote_period")
    version = raw.get("version")
    if version is None:
        raise ValueError("missing_quote_version")
    currency = str(raw["currency"]).upper()
    if len(currency) != 3:
        raise ValueError("invalid_quote_currency")
    moq, lead_days = int(raw["minimum_quantity"]), int(raw["lead_days"])
    if moq < 0 or lead_days < 0:
        raise ValueError("invalid_quote_terms")
    return {
        "source_id": str(raw["id"]), "quote_key": str(raw["quote_no"]),
        "supplier_key": str(raw["supplier_id"]), "sku": str(raw["sku"]).strip(),
        "version": str(version), "unit_price": unit_price,
        "currency": currency, "moq": moq, "lead_days": lead_days,
        "valid_from": valid_from, "valid_to": valid_to,
        "enabled": raw["enabled"] is True, "compliance": None,
        "quality_note": None,
    }


def safety_record(raw):
    value = raw.get("safety_days")
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError("invalid_safety_days")
    if not raw.get("sku") or not raw.get("id"):
        raise ValueError("invalid_safety_record")
    return {"source_id": str(raw["id"]), "sku": str(raw["sku"]).strip(),
            "safety_days": value}


def inventory(raw, *, scope, balance=None):
    if scope not in ("local", "fba"):
        raise ValueError("invalid_scope")
    source_id = str(raw["id"]).strip()
    sku = str(raw["sku"]).strip()
    warehouse = str(raw.get("warehouse_name") or raw.get("wid") or "").strip()
    batch = str(raw.get("batch_no") or "").strip()
    if not all((source_id, sku, warehouse, batch, raw.get("tenant_id"), raw.get("store_id"))):
        raise ValueError("incomplete_inventory_key")
    quantity = Decimal(str(raw["quantity"]))
    available_raw = raw.get("available")
    available = Decimal(str(raw["quantity"] if available_raw is None else available_raw))
    if not quantity.is_finite() or not available.is_finite() or quantity < 0 or available < 0:
        raise ValueError("invalid_inventory")
    if available > quantity:
        raise ValueError("available_exceeds_quantity")
    defective, unavailable_other = None, None
    if balance is not None and balance.get("defective") is not None:
        defective = Decimal(str(balance["defective"]))
    if balance is not None and balance.get("unavailable_other") is not None:
        unavailable_other = Decimal(str(balance["unavailable_other"]))
    if ((defective is not None and defective < 0)
            or (unavailable_other is not None and unavailable_other < 0)):
        raise ValueError("invalid_unavailable")
    return {
        "source_id": source_id, "sku": sku, "warehouse": warehouse,
        "scope": scope, "batch_key": batch, "book_qty": quantity,
        "on_hand": available,
        "available": available, "reserved": quantity - available,
        "defective": defective, "unavailable_other": unavailable_other,
    }


def sales_lines(order):
    """Split only explicit item_list rows; omit buyer/contact/shipping fields."""
    items = order.get("item_list")
    if not isinstance(items, list):
        raise ValueError("missing_item_list")
    platform, order_no = str(order.get("platform") or "").strip(), str(order.get("order_sn") or "").strip()
    if not platform or not order_no:
        raise ValueError("missing_order_key")
    raw_time = order.get("order_time")
    if not raw_time:
        raise ValueError("missing_order_time")
    sold_at = raw_time if isinstance(raw_time, datetime) else datetime.fromisoformat(str(raw_time).replace("Z", "+00:00"))
    if sold_at.tzinfo is None:
        raise ValueError("order_time_without_timezone")
    currency = str(order.get("currency") or "").upper()
    if len(currency) != 3:
        raise ValueError("missing_order_currency")
    status = str(order.get("status_text") or "").casefold()
    cancelled = any(term in status for term in ("cancel", "void", "取消", "作废"))
    output = []
    for index, item in enumerate(items):
        if not isinstance(item, dict) or not item.get("sku"):
            raise ValueError("invalid_order_line")
        qty_raw = item.get("quantity", item.get("qty"))
        qty = Decimal(str(qty_raw))
        if not qty.is_finite() or qty < 0:
            raise ValueError("invalid_order_quantity")
        line_key = str(item.get("id") or item.get("line_id") or index).strip()
        if not line_key:
            raise ValueError("missing_line_key")
        output.append({
            "platform": platform, "order_no": order_no, "line_key": line_key,
            "sku": str(item["sku"]).strip(), "sold_at": sold_at,
            "qty": qty, "cancelled": cancelled, "currency": currency,
            "gross": Decimal(str(item["amount"])) if item.get("amount") is not None else None,
            "discount": Decimal(str(item["discount"])) if item.get("discount") is not None else None,
        })
    return output


def inbound_lines(raw, *, source_kind):
    """Normalize transfer, purchase and shipment rows to one read-only inbound grain."""
    movement = raw.get("movement_key") or raw.get("order_sn") or raw.get("shipment_id") or raw.get("record_id") or raw.get("id")
    if not movement:
        raise ValueError("missing_inbound_movement")
    items = raw.get("item_list") or raw.get("items") or [raw]
    if not isinstance(items, list) or not items:
        raise ValueError("missing_inbound_items")
    eta_raw = (raw.get("expected_arrival_date") or raw.get("planned_arrival")
               or raw.get("eta") or raw.get("estimated_arrival"))
    eta = date.fromisoformat(str(eta_raw)[:10]) if eta_raw else None
    state = str(raw.get("state") or raw.get("status") or "").strip()
    destination = str(raw.get("destination_name") or raw.get("warehouse_name")
                      or raw.get("destination_id") or "").strip()
    result = []
    for index, item in enumerate(items):
        if not isinstance(item, dict) or not item.get("sku"):
            raise ValueError("invalid_inbound_line")
        line_key = str(item.get("line_key") or item.get("id") or index).strip()
        sent = item.get("sent_qty", item.get("in_transit_quantity", item.get("quantity", item.get("qty"))))
        received = item.get("received_qty", item.get("received_quantity", 0))
        if not line_key or sent is None:
            raise ValueError("missing_inbound_quantity")
        sent, received = Decimal(str(sent)), Decimal(str(received))
        if not sent.is_finite() or not received.is_finite() or sent < 0 or received < 0 or received > sent:
            raise ValueError("invalid_inbound_quantity")
        result.append({"movement_key": f"{source_kind}:{movement}", "line_key": line_key,
                       "sku": str(item["sku"]).strip(), "destination": destination,
                       "eta": eta, "sent_qty": sent, "received_qty": received,
                       "state": state or "unknown", "source_kind": source_kind})
    return result


def unique_balances(rows):
    """Index quality balances by warehouse/SKU/batch without merging quantities."""
    index = {}
    for row in rows:
        key = (str(row.get("warehouse_name") or "").strip(),
               str(row.get("sku") or "").strip(), str(row.get("batch_no") or "").strip())
        if not all(key) or key in index:
            raise ValueError("ambiguous_balance")
        index[key] = row
    return index


def inventory_totals(rows):
    """Keep unavailable unknown when quality balances were not returned."""
    totals = {}
    for row in rows:
        sku, scope = row["sku"], row["scope"]
        item = totals.setdefault(sku, {}).setdefault(scope, {
            "book_qty": Decimal(0), "on_hand": Decimal(0),
            "available": Decimal(0), "reserved": Decimal(0),
            "defective": Decimal(0), "unavailable_other": Decimal(0),
            "quality_complete": True,
        })
        for key in ("book_qty", "on_hand", "available", "reserved"):
            item[key] += row[key]
        if row["defective"] is None or row["unavailable_other"] is None:
            item["quality_complete"] = False
        else:
            item["defective"] += row["defective"]
            item["unavailable_other"] += row["unavailable_other"]
    for scopes in totals.values():
        for item in scopes.values():
            if not item.pop("quality_complete"):
                item["defective"] = item["unavailable_other"] = None
            item["unavailable"] = None
        else:
            item["unavailable"] = item["defective"] + item["unavailable_other"]
    return totals

