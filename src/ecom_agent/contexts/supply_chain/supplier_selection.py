"""Deterministic supplier quote screening and ranking."""
from datetime import date
from decimal import Decimal


def _positive(value):
    try:
        result = Decimal(str(value))
    except Exception:
        return None
    return result if result.is_finite() and result > 0 else None


def compare_quotes(quotes, *, as_of, currency="CNY"):
    """Rank only enabled, in-date, explicitly compliant quotes in one currency."""
    if not isinstance(as_of, date):
        raise ValueError("invalid_as_of")
    rows = []
    for quote in quotes:
        reasons = []
        quote_currency = str(quote.get("currency") or "").upper()
        if quote.get("enabled") is not True:
            reasons.append("quote_disabled")
        if quote.get("compliance") != "ok":
            reasons.append("compliance_unverified_or_failed")
        if quote_currency != currency:
            reasons.append("currency_mismatch")
        start, end = quote.get("valid_from"), quote.get("valid_to")
        if isinstance(start, str):
            start = date.fromisoformat(start[:10])
        if isinstance(end, str):
            end = date.fromisoformat(end[:10])
        if start is None or start > as_of or (end is not None and end < as_of):
            reasons.append("quote_out_of_date_or_unknown")
        price = _positive(quote.get("unit_price"))
        lead = _positive(quote.get("lead_days"))
        moq = _positive(quote.get("moq"))
        if price is None:
            reasons.append("invalid_or_missing_price")
        if lead is None:
            reasons.append("invalid_or_missing_lead_days")
        if moq is None:
            reasons.append("invalid_or_missing_moq")
        note = quote.get("quality_note")
        quality_known = quote.get("quality_verified") is True
        if not quality_known:
            quality_score = None
            reasons.append("quality_unverified")
        elif note is not None:
            quality_score = Decimal(60)
        else:
            quality_score = Decimal(100)
        rows.append({"quote": quote, "reasons": reasons, "price": price,
                     "lead": lead, "moq": moq, "quality_score": quality_score})

    eligible = [row for row in rows if not row["reasons"]]
    if not eligible:
        return {"status": "needs_review", "currency": currency, "ranked": [],
                "excluded": [{"quote_key": row["quote"].get("quote_key"),
                              "supplier_key": row["quote"].get("supplier_key"),
                              "reasons": row["reasons"]} for row in rows]}
    minima = {key: min(row[key] for row in eligible) for key in ("price", "lead", "moq")}
    ranked = []
    for row in eligible:
        components = {
            "price": minima["price"] / row["price"] * 100,
            "lead": minima["lead"] / row["lead"] * 100,
            "quality": row["quality_score"],
            "moq": minima["moq"] / row["moq"] * 100,
        }
        score = (components["price"] * Decimal("0.4")
                 + components["lead"] * Decimal("0.3")
                 + components["quality"] * Decimal("0.2")
                 + components["moq"] * Decimal("0.1"))
        ranked.append({"quote_key": row["quote"].get("quote_key"),
                       "supplier_key": row["quote"].get("supplier_key"),
                       "sku": row["quote"].get("sku"), "currency": currency,
                       "unit_price": row["price"], "lead_days": int(row["lead"]),
                       "moq": int(row["moq"]), "quality_score": row["quality_score"],
                       "component_scores": components, "score": score,
                       "valid_from": row["quote"].get("valid_from"),
                       "valid_to": row["quote"].get("valid_to")})
    ranked.sort(key=lambda item: (-item["score"], item["unit_price"], item["lead_days"], item["supplier_key"] or ""))
    return {"status": "ok", "currency": currency, "ranked": ranked, "excluded": []}
