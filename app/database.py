from __future__ import annotations

import os
from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def normalize_database_url(url: str) -> str:
    """Aceita o formato postgres:// entregue por alguns provedores."""
    if url.startswith("postgres://"):
        return "postgresql://" + url.removeprefix("postgres://")
    return url


def make_session_factory(database_url: str | None = None):
    url = normalize_database_url(
        database_url or os.getenv("DATABASE_URL", "sqlite:///./app.db")
    )
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """Dependência substituída em create_app(); existe para o OpenAPI."""
    raise RuntimeError("Sessão não configurada")
    yield  # pragma: no cover
