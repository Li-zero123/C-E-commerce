"""Read-only procurement scenarios combining replenishment and quote terms."""
from datetime import timedelta

from .decision import inbound_totals, replenishment_health
from .parameters import approval_route
from .supplier_selection import compare_quotes


def procurement_scenarios(*, as_of, sku, daily_avg, safety_days, inventory,
                          inbound_rows, carton_qty, quotes, budget):
    """Build comparable supplier scenarios; never creates or submits a PO."""
    quote_keys = [str(q.get("quote_key")) for q in quotes]
    if len(quote_keys) != len(set(quote_keys)):
        return {"status": "needs_review", "currency": "CNY", "scenarios": [],
                "excluded": [{"quote_key": key, "reasons": ["duplicate_quote_key"]}
                             for key in quote_keys], "execution": "not_performed"}
    comparison = compare_quotes(quotes, as_of=as_of, currency="CNY")
    by_key = {str(q.get("quote_key")): q for q in quotes}
    scenarios = []
    for ranked in comparison["ranked"]:
        quote = by_key.get(str(ranked["quote_key"]))
        if quote is None:
            continue
        lead_days = int(ranked["lead_days"])
        inbound = inbound_totals(
            inbound_rows, sku=sku,
            target_arrival_date=as_of + timedelta(days=lead_days),
            complete=True,
        )
        result = replenishment_health(
            sku=sku, as_of=as_of, daily_avg=daily_avg,
            lead_days=lead_days, safety_days=safety_days, inventory=inventory,
            inbound=inbound, moq=int(ranked["moq"]), carton_qty=carton_qty,
            unit_cost=ranked["unit_price"], currency="CNY", budget=budget,
        )
        route, route_reason = (approval_route(result["cargo_value"], "CNY")
                               if result.get("cargo_value") is not None
                               else (None, "missing_cargo_value"))
        result["approval_route"] = route
        result["approval_route_reason"] = route_reason
        result["supplier_score"] = ranked["score"]
        result["supplier_key"] = ranked["supplier_key"]
        result["quote_key"] = ranked["quote_key"]
        result["recommendation"] = (
            "blocked_budget" if result["status"] == "stop" else
            "review_before_manual_purchase" if route in {"approval", "multi_approval"}
            else "manual_purchase_review"
        )
        scenarios.append(result)
    return {"status": "ok" if scenarios else comparison["status"],
            "currency": "CNY", "scenarios": scenarios,
            "excluded": comparison["excluded"],
            "execution": "not_performed"}
