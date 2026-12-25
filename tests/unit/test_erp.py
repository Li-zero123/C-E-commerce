import httpx
import pytest
from decimal import Decimal

from ecom_agent.adapters.erp import Connection, ERPError, connect
from ecom_agent.adapters.erp_demo import demo
from ecom_agent.adapters.erp_sync import collect


CONFIG = Connection(tenant="A", app_id="example", app_secret="fixture")


def server(calls, reply):
    def respond(request):
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("access-token"):
            return httpx.Response(200, json={"data": {"access_token": "mock", "expires_in": 600}})
        assert request.headers["authorization"] == "Bearer mock"
        if request.url.path == "/api/v1/me":
            return httpx.Response(200, json={"data": {"tenant_id": "A"}})
        return reply(request)
    return respond


def test_offline_and_deny():
    with pytest.raises(ERPError, match="offline_only"), connect(CONFIG):
        pass
    with connect(CONFIG, mock=lambda r: pytest.fail("unexpected request")) as erp:
        for resource in ("auth", "audit-logs", "warehouse-export", "https://example.org"):
            with pytest.raises(ERPError, match="resource_denied"):
                erp.read(resource)
        with pytest.raises(ERPError, match="filter_denied"):
            erp.read("inventory", method="POST")


def test_demo_pages():
    with demo("A", "shop") as erp:
        stock = collect(erp, "inventory", "shop", size=1)
        products = collect(erp, "products", "shop", size=1)
    assert stock["is_demo"] and len(stock["records"]) == 2
    assert stock["records"]["1"]["on_hand"] == Decimal("35")
    assert products["records"]["2"]["carton_qty"] == 12


def test_retry_and_cache(monkeypatch):
    monkeypatch.setattr("ecom_agent.adapters.erp.time.sleep", lambda delay: None)
    calls = []
    replies = iter([503, 502, 200, 200])
    with connect(CONFIG, mock=server(calls, lambda r: httpx.Response(next(replies), json={}))) as erp:
        erp.read("products")
        erp.read("products")
    assert calls == [("POST", "/api/auth-server/oauth/access-token"),
                     ("GET", "/api/v1/me")] + [("GET", "/api/v1/products")] * 4


@pytest.mark.parametrize("status", [301, 401, 403])
def test_no_redirect_or_auth_retry(status):
    calls = []
    with connect(CONFIG, mock=server(calls, lambda r: httpx.Response(
            status, headers={"location": "/elsewhere"}))) as erp:
        with pytest.raises(ERPError, match=f"http_{status}"):
            erp.read("inventory")
    assert len(calls) == 3


@pytest.mark.parametrize(("second", "error"), [
    ([], "incomplete_page"), ([{}], "duplicate_source_key"),
    ([{"tenant_id": "B"}], "tenant_mismatch"), ([{"carton": 0}], "invalid_fields"),
])
def test_no_partial_results(second, error):
    def reply(req):
        offset = int(req.url.params["offset"])
        items = [dict(id=1, sku="SKU", unit="pcs", tenant_id="A",
                      default_carton_qty=x.get("carton", 12)) | x
                 for x in (second if offset else [{}])]
        return httpx.Response(200, json={"items": items, "total": 2, "offset": offset})

    with connect(CONFIG, mock=server([], reply)) as erp:
        batch = collect(erp, "products", "shop", size=1)
    assert batch["failure"] == error
    assert not batch["records"]

