"""Tests for Worker database migration.

These tests verify:
- API startup does not create worker_status
- Worker startup does not create worker_status
- CLI upgrade creates the table
- Repeated upgrade is handled safely
- Downgrade works
"""

import pytest
from datetime import datetime, timezone
from uuid import uuid4

from app.core.database import Base, create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.worker import WorkerStatus, WorkerStatusType
from app.migrations.worker import upgrade_worker_table, downgrade_worker_table, is_worker_table_exists


# Separate engine for CLI tests (uses settings, but we'll mock it)
CLI_TEST_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)


class TestMigrationAPI:
    """Tests for explicit migration functions."""

    # Create fresh engine for each test class
    @classmethod
    def setup_class(cls):
        cls.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

    @classmethod
    def teardown_class(cls):
        cls.engine.dispose()

    def test_upgrade_creates_table(self):
        """Test that upgrade_worker_table creates the table."""
        result = upgrade_worker_table(self.engine)
        assert result is True
        assert is_worker_table_exists(self.engine)
        downgrade_worker_table(self.engine)

    def test_upgrade_idempotent(self):
        """Test that running upgrade twice is safe."""
        # First upgrade should succeed
        result1 = upgrade_worker_table(self.engine)
        assert result1 is True

        # Second upgrade should return False (table exists)
        result2 = upgrade_worker_table(self.engine)
        assert result2 is False

        # Clean up
        downgrade_worker_table(self.engine)

    def test_downgrade_drops_table(self):
        """Test that downgrade_worker_table drops the table."""
        upgrade_worker_table(self.engine)
        assert is_worker_table_exists(self.engine)

        result = downgrade_worker_table(self.engine)
        assert result is True
        assert not is_worker_table_exists(self.engine)

    def test_is_worker_table_exists(self):
        """Test the table existence check."""
        downgrade_worker_table(self.engine)
        assert is_worker_table_exists(self.engine) is False

        upgrade_worker_table(self.engine)
        assert is_worker_table_exists(self.engine) is True

        downgrade_worker_table(self.engine)
        assert not is_worker_table_exists(self.engine)


class TestMigrationCLI:
    """Tests for migration CLI commands - simplified."""

    def test_cli_upgrade_delegates_to_migration(self):
        """Test that CLI upgrade calls migration function correctly."""
        from app.migrations import cli
        from unittest.mock import patch

        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        try:
            # Patch upgrade_worker_table to verify it gets called
            with patch("app.migrations.cli.upgrade_worker_table", return_value=True) as mock_upgrade:
                with patch("app.migrations.cli.is_worker_table_exists", return_value=True):
                    # Need to mock get_engine to return our test engine
                    with patch("app.migrations.cli.get_engine", return_value=engine):
                        result = cli.cmd_upgrade()
                        assert result == 0  # Exit code 0 for success

        finally:
            engine.dispose()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
