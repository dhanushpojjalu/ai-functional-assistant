from sqlalchemy import create_engine, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import DeclarativeBase

from app.config import Settings


class Base(DeclarativeBase):
    pass


def database_url(settings: Settings):
    value = settings.database_url.get_secret_value()
    if not value:
        raise ValueError("Set DATABASE_URL in the root .env file.")
    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise ValueError("DATABASE_URL is not a valid PostgreSQL URL.") from None
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg" or not url.host:
        raise ValueError("DATABASE_URL must use postgresql+psycopg and include a host.")
    sslmode = url.query.get("sslmode", "require")
    if sslmode not in {"require", "verify-ca", "verify-full"}:
        raise ValueError("DATABASE_URL must require TLS.")
    return url.update_query_dict({"sslmode": sslmode})


def create_database_engine(settings: Settings):
    return create_engine(
        database_url(settings),
        connect_args={"connect_timeout": 5},
        pool_pre_ping=True,
        pool_size=2,
        max_overflow=0,
        hide_parameters=True,
    )
