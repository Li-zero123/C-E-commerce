"""Read-only ERP transport. A client belongs to one job and one tenant."""
import ssl
import time
from contextlib import contextmanager

import httpx
from pydantic import BaseModel, SecretStr

RESOURCES = frozenset("""
me inventory stock/balances stock/transfers products suppliers supplier-quotes
replenishment sales-orders sales-report dashboard shipments purchase-orders approvals
exchange-rates exchange-rates/history commercial-invoices accounts-receivable
accounts-payable ad-traffic ad-report sales-returns inventory-aging
""".split())
PAGED = RESOURCES - {
    "me", "sales-report", "dashboard", "exchange-rates", "exchange-rates/history",
    "commercial-invoices", "accounts-receivable", "accounts-payable",
    "ad-traffic", "ad-report", "sales-returns", "inventory-aging",
}


class ERPError(Exception):
    pass


class Connection(BaseModel):
    tenant: str
    app_id: SecretStr
    app_secret: SecretStr


class Reader:
    def __init__(self, client, config, *, demo):
        self.client = client
        self.config = config
        self.demo = demo
        self._token = None
        self._expires = 0

    def _request(self, resource, params=None):
        auth = resource == "auth"
        if auth:
            path = "api/auth-server/oauth/access-token"
            body = {"appId": self.config.app_id.get_secret_value(),
                    "appSecret": self.config.app_secret.get_secret_value()}
        elif resource == "health":
            path = "api/health"
        elif resource in RESOURCES:
            path = "api/v1/" + resource
        else:
            raise ERPError("resource_denied")

        for attempt in range(3):
            try:
                if auth:
                    response = self.client.post(path, json=body)
                else:
                    headers = {} if resource == "health" else {
                        "Authorization": "Bearer " + self._token.get_secret_value()
                    }
                    response = self.client.get(path, params=params, headers=headers)
                if response.status_code == 200:
                    data = response.json()
                    if not isinstance(data, dict) or data.get("code", 0) not in (0, 200, "0", "200"):
                        raise ERPError("invalid_response")
                    return data
                if auth or response.status_code not in (502, 503, 504):
                    self._expires = 0
                    raise ERPError(f"http_{response.status_code}")
            except httpx.TimeoutException:
                if auth:
                    raise ERPError("auth_timeout") from None
            except (httpx.HTTPError, ValueError):
                raise ERPError("invalid_transport_or_json") from None
            if attempt < 2:
                time.sleep(0.1 * 2**attempt)
        raise ERPError("retry_exhausted")

    def _authenticate(self):
        if time.monotonic() < self._expires:
            return
        data = self._request("auth").get("data")
        if not isinstance(data, dict):
            raise ERPError("invalid_auth")
        token, ttl = data.get("access_token"), data.get("expires_in")
        if not isinstance(token, str) or not token or type(ttl) is not int or ttl <= 0:
            raise ERPError("invalid_auth")
        self._token = SecretStr(token)
        identity = self._request("me").get("data")
        if not isinstance(identity, dict) or str(identity.get("tenant_id", "")) != self.config.tenant:
            self._token = None
            raise ERPError("tenant_mismatch")
        self._expires = time.monotonic() + max(0, ttl - 30)

    def read(self, resource, **params):
        if resource == "health" and not params:
            return self._request(resource)
        if resource not in RESOURCES:
            raise ERPError("resource_denied")
        allowed = {"limit", "offset"} if resource in PAGED else set()
        if resource == "inventory":
            allowed |= {"inventory_scope", "store_id"}
        if resource == "stock/balances":
            allowed |= {"warehouse_name"}
        if resource == "products":
            allowed |= {"sku"}
        if resource == "sales-orders":
            allowed |= {"date_from", "date_to", "store_name", "site"}
        if resource == "supplier-quotes":
            allowed |= {"sku", "supplier_code", "quote_no", "history"}
        if resource == "replenishment":
            allowed |= {"sku", "store_name", "date_from", "date_to"}
        if resource in {"stock/transfers", "purchase-orders", "shipments"}:
            allowed |= {"store_id", "store_name", "date_from", "date_to", "status"}
        if resource == "sales-report":
            allowed |= {"kind", "granularity", "site", "date_from", "date_to"}
        if params.keys() - allowed:
            raise ERPError("filter_denied")
        self._authenticate()
        return self._request(resource, params)

    def rows(self, resource, *, size=100, **filters):
        if resource not in PAGED or not 1 <= size <= 500:
            raise ERPError("invalid_page_request")
        offset, expected = 0, None
        for _ in range(1000):
            page = self.read(resource, limit=size, offset=offset, **filters)
            data = page.get("data", page)
            if not isinstance(data, dict):
                raise ERPError("invalid_page")
            total, items = data.get("total"), data.get("items")
            if (type(total) is not int or total < 0 or not isinstance(items, list)
                    or data.get("offset", offset) != offset or len(items) > size
                    or expected not in (None, total) or offset + len(items) > total
                    or (not items and offset < total)):
                raise ERPError("incomplete_page")
            expected = total
            yield from items
            offset += len(items)
            if offset == total:
                return
        raise ERPError("page_cap")


@contextmanager
def connect(config, *, mock=None, trusted_root=None, ca_file=None):
    """Only the server supplies trusted_root. No automatic fallback to live."""
    if mock is not None:
        transport = httpx.MockTransport(mock)
        root = "https://offline.invalid/"
    else:
        if not trusted_root:
            raise ERPError("offline_only")
        root = httpx.URL(trusted_root)
        if (root.scheme != "https" or not root.host or root.userinfo
                or root.query or root.fragment):
            raise ERPError("invalid_root")
        transport = httpx.HTTPTransport(verify=ssl.create_default_context(cafile=ca_file))
    with httpx.Client(base_url=root, transport=transport, timeout=10,
                      follow_redirects=False, trust_env=False) as client:
        yield Reader(client, config, demo=mock is not None)

