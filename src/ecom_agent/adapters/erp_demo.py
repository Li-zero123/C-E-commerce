"""Synthetic HTTP responses; no network access."""
import httpx

from .erp import Connection, connect


def demo(tenant, store_key):
    def respond(request):
        path = request.url.path
        if path == "/api/auth-server/oauth/access-token":
            return httpx.Response(200, json={"data": {"access_token": "demo", "expires_in": 3600}})
        if path == "/api/v1/me":
            return httpx.Response(200, json={"data": {"tenant_id": tenant}})
        rows = []
        for idx in (1, 2):
            item = dict(id=idx, tenant_id=tenant, sku=f"DEMO-{idx:02}")
            if path == "/api/v1/inventory":
                qty = 35 if request.url.params["inventory_scope"] == "local" else 0
                item.update(store_id=store_key, wid="WH-01", batch_no=str(idx),
                            quantity=qty, available=qty)
            elif path == "/api/v1/products":
                item.update(unit="pcs", moq=60, procurement_lead_days=10,
                            default_carton_qty=12, cost="8.50")
            else:
                return httpx.Response(404)
            rows.append(item)
        start = int(request.url.params["offset"])
        end = start + int(request.url.params["limit"])
        return httpx.Response(200, json={"offset": start, "total": 2, "items": rows[start:end]})

    return connect(Connection(tenant=tenant, app_id="demo", app_secret="demo"), mock=respond)

