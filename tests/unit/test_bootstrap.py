import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ecom_agent.api.main import app
from ecom_agent.shared.config import Settings

client = TestClient(app)


def test_live():
    assert client.get("/health/live").json() == {"status": "ok", "mode": "offline"}


def test_registry():
    items = client.get("/platform/v1/modules").json()
    assert [item["key"] for item in items] == [
        "supply_chain", "product_research", "finance", "ads", "after_sales"
    ]


def test_errors():
    response = client.post("/platform/v1/modules")
    assert response.status_code == 405
    assert response.json()["request_id"]


def test_offline_only():
    with pytest.raises(ValidationError):
        Settings(data_mode="live")

