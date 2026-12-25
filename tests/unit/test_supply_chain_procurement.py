from datetime import date

from ecom_agent.contexts.supply_chain.procurement_plan import procurement_scenarios


def quote(key, supplier, price, lead):
    return {
        "quote_key": key, "supplier_key": supplier, "sku": "DEMO-01",
        "unit_price": price, "currency": "CNY", "moq": 60,
        "lead_days": lead, "valid_from": date(2026, 1, 1), "valid_to": None,
        "enabled": True, "compliance": "ok", "quality_note": None,
        "quality_verified": True,
    }


def test_supplier_lead_time_changes_replenishment_scenario():
    result = procurement_scenarios(
        as_of=date(2026, 12, 1), sku="DEMO-01", daily_avg=10, safety_days=2,
        inventory={"local": 35, "fba": 0, "reserved": 0, "unavailable": 0,
                   "available_total": 35}, inbound_rows=[], carton_qty=12,
        quotes=[quote("A", "SUP-A", 8.5, 10), quote("B", "SUP-B", 9, 8)],
        budget=10000,
    )
    by_supplier = {row["supplier_key"]: row for row in result["scenarios"]}
    assert by_supplier["SUP-A"]["suggested_qty"] == 96
    assert by_supplier["SUP-B"]["suggested_qty"] == 72
    assert by_supplier["SUP-A"]["approval_route"] == "auto"


def test_duplicate_quote_is_not_silently_merged():
    result = procurement_scenarios(
        as_of=date(2026, 12, 1), sku="DEMO-01", daily_avg=10, safety_days=2,
        inventory={"local": 35, "fba": 0, "reserved": 0, "unavailable": 0,
                   "available_total": 35}, inbound_rows=[], carton_qty=12,
        quotes=[quote("A", "SUP-A", 8.5, 10), quote("A", "SUP-B", 9, 8)],
        budget=10000,
    )
    assert result["status"] == "needs_review"
    assert result["scenarios"] == []
