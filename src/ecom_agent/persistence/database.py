from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from ecom_agent.shared.config import Settings


def database_engine():
    secret = Settings().database_url
    if not secret:
        raise RuntimeError("Set CROSSR_DATABASE_URL to the platform PostgreSQL database")
    url = make_url(secret.get_secret_value())
    if url.drivername != "postgresql+psycopg":
        raise ValueError("Expected postgresql+psycopg")
    return create_engine(url, pool_pre_ping=True, hide_parameters=True)

