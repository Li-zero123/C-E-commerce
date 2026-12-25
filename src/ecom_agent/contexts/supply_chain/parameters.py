"""Explicit CNY and safety-day inputs for deterministic supply rules."""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SupplyParameters(BaseModel):
    model_config = ConfigDict(frozen=True)
    budget_currency: Literal["CNY"] = "CNY"
    replenishment_budget: Decimal = Field(gt=0)
    fallback_safety_days: int | None = Field(default=None, ge=0)


def safety_days(erp_value, configured_fallback):
    if erp_value is not None:
        if type(erp_value) is not int or erp_value < 0:
            return None, "invalid_safety_days"
        return erp_value, None
    if configured_fallback is None:
        return None, "missing_safety_days"
    if type(configured_fallback) is not int or configured_fallback < 0:
        return None, "invalid_safety_fallback"
    return configured_fallback, "configured_fallback"


def budget_status(unit_cost, qty, currency, budget):
    if currency != "CNY" or unit_cost is None or qty < 0:
        return {"status": "blocked", "reason": "missing_or_non_cny_cost"}
    cargo = Decimal(str(unit_cost)) * qty
    return {"status": "ok" if cargo <= budget else "stop",
            "reason": None if cargo <= budget else "budget_conflict",
            "currency": "CNY", "cargo_value": cargo, "budget": budget}


def approval_route(cargo, currency):
    if currency != "CNY":
        return None, "budget_currency_mismatch"
    if cargo < Decimal("10000"):
        return "auto", None
    if cargo <= Decimal("500000"):
        return "approval", None
    return "multi_approval", None
