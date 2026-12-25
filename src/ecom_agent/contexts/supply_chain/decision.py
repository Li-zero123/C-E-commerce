"""Deterministic, read-only replenishment health calculations."""
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_CEILING


def _decimal(value, field):
    try:
        result = Decimal(str(value))
    except Exception as exc:
        raise ValueError(f"invalid_{field}") from exc
    if not result.is_finite() or result < 0:
        raise ValueError(f"invalid_{field}")
    return result


def sales_velocity(lines, *, sku, as_of, windows=(7, 14, 30), coverage_start=None):
    """Return per-window quantity and daily rate; incomplete history is unknown."""
    if not isinstance(as_of, date) or not windows or any(type(n) is not int or n <= 0 for n in windows):
        raise ValueError("invalid_sales_window")
    totals = {n: Decimal(0) for n in windows}
    for line in lines:
        if line.get("sku") != sku or line.get("cancelled"):
            continue
        sold = line.get("sold_at")
        if isinstance(sold, datetime):
            sold = sold.date()
        elif isinstance(sold, str):
            sold = date.fromisoformat(sold[:10])
        else:
            raise ValueError("invalid_sales_date")
        if sold > as_of:
            continue
        qty = _decimal(line.get("qty"), "sales_qty")
        for days in windows:
            if as_of - timedelta(days=days - 1) <= sold <= as_of:
                totals[days] += qty
    output = {}
    for days, qty in totals.items():
        start = as_of - timedelta(days=days - 1)
        complete = coverage_start is not None and coverage_start <= start
        output[days] = {"qty": qty if complete else None,
                        "daily_avg": qty / days if complete else None,
                        "complete": complete}
    return output


def inbound_totals(lines, *, sku, target_arrival_date, complete):
    """Deduplicate movement lines and count confirmed remainder arriving on time."""
    if not complete:
        return None
    unique = {}
    for row in lines:
        if row.get("sku") != sku:
            continue
        key = (str(row.get("movement_key", "")).strip(), str(row.get("line_key", "")).strip())
        if not all(key):
            raise ValueError("missing_inbound_identity")
        current = (row.get("eta"), row.get("sent_qty"), row.get("received_qty"), row.get("state"))
        if key in unique and unique[key] != current:
            raise ValueError("conflicting_inbound_duplicate")
        unique[key] = current
    total = Decimal(0)
    confirmed = {"confirmed", "shipped", "in_transit", "在途", "已发货", "已确认"}
    for eta, sent, received, state in unique.values():
        if state is None or str(state).strip().casefold() not in confirmed:
            continue
        if eta is None:
            continue
        if isinstance(eta, str):
            eta = date.fromisoformat(eta[:10])
        if eta <= target_arrival_date:
            remainder = _decimal(sent, "sent_qty") - _decimal(received, "received_qty")
            if remainder < 0:
                raise ValueError("received_exceeds_sent")
            total += remainder
    return total


def inventory_health(rows, *, sku):
    totals = {"local": Decimal(0), "fba": Decimal(0), "reserved": Decimal(0),
              "unavailable": Decimal(0)}
    found = False
    quality_known = True
    for row in rows:
        if row.get("sku") != sku:
            continue
        found = True
        scope = row.get("scope")
        if scope not in ("local", "fba"):
            raise ValueError("invalid_inventory_scope")
        totals[scope] += _decimal(row.get("available", row.get("on_hand")), "available")
        totals["reserved"] += _decimal(row.get("reserved", 0), "reserved")
        defective, other = row.get("defective"), row.get("unavailable_other")
        if defective is None or other is None:
            quality_known = False
        else:
            totals["unavailable"] += _decimal(defective, "defective") + _decimal(other, "unavailable_other")
    if not found:
        return None
    if not quality_known:
        totals["unavailable"] = None
    totals["available_total"] = totals["local"] + totals["fba"]
    return totals


def replenishment_health(*, sku, as_of, daily_avg, lead_days, safety_days,
                         inventory, inbound, moq, carton_qty, unit_cost=None,
                         currency=None, budget=None):
    """Calculate stockout, reorder timing and a traceable replenishment suggestion."""
    if inventory is None or inbound is None or daily_avg is None:
        return {"status": "blocked", "reason": "incomplete_source_data"}
    daily = _decimal(daily_avg, "daily_avg")
    if daily == 0:
        return {"status": "blocked", "reason": "zero_or_missing_sales_velocity"}
    for name, value in (("lead_days", lead_days), ("safety_days", safety_days),
                        ("moq", moq), ("carton_qty", carton_qty)):
        if type(value) is not int or value < (1 if name == "carton_qty" else 0):
            return {"status": "blocked", "reason": f"invalid_or_missing_{name}"}
    if inventory["available_total"] < 0:
        return {"status": "blocked", "reason": "negative_inventory"}
    target_date = as_of + timedelta(days=lead_days)
    target_qty = daily * (lead_days + safety_days)
    gap = max(Decimal(0), target_qty - inventory["available_total"] - inbound)
    if gap == 0:
        suggested = 0
    else:
        needed = max(gap, Decimal(moq))
        cartons = (needed / Decimal(carton_qty)).to_integral_value(rounding=ROUND_CEILING)
        suggested = int(cartons * carton_qty)
    cover_days = int((inventory["available_total"] / daily).to_integral_value(rounding="ROUND_FLOOR"))
    stockout = as_of + timedelta(days=cover_days)
    latest_order = stockout - timedelta(days=lead_days)
    cargo = _decimal(unit_cost, "unit_cost") * suggested if unit_cost is not None else None
    budget_conflict = budget is not None and cargo is not None and currency == "CNY" and cargo > _decimal(budget, "budget")
    return {"status": "stop" if budget_conflict else "ok", "sku": sku,
            "daily_avg": daily, "target_arrival_date": target_date,
            "target_qty": target_qty, "effective_in_transit": inbound,
            "inventory": inventory, "net_gap": gap, "suggested_qty": suggested,
            "stockout_date": stockout, "latest_order_date": latest_order,
            "pre_arrival_shortage": max(Decimal(0), daily * lead_days - inventory["available_total"]),
            "cargo_value": cargo, "currency": currency,
            "reason": "budget_conflict" if budget_conflict else None}
