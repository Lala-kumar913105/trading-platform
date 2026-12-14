"""Shared test fixtures with isolated in-memory SQLite database.

Phase 3B Stage 0a: Ensures tests NEVER touch trading_platform.db.
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base

TEST_DATABASE_URL = "sqlite://"

test_engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


@pytest.fixture(autouse=True)
def isolated_db():
    """Create fresh in-memory database for each test.

    This fixture runs automatically for every test in the tests/ directory,
    ensuring complete isolation from trading_platform.db.
    """
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)
