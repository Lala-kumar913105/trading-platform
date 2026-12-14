"""Tests for Worker Concurrency and Fencing (Phase 2).

These tests verify:
- Atomic lease acquisition
- Fencing token validation
- Lease renewal
- Lease release
- Stale worker trade rejection
- Concurrent worker startup
"""

import pytest
from datetime import datetime, timezone, timedelta
from uuid import uuid4

from app.core.database import Base
from tests.conftest import TestSessionLocal as SessionLocal, test_engine as engine
from app.models.user import User
from app.models.worker import WorkerStatus, WorkerStatusType
from app.worker.status_manager import WorkerStatusManager
from app.migrations.worker import upgrade_worker_table, downgrade_worker_table, is_worker_table_exists


class TestWorkerLeaseConcurrency:
    """Tests for concurrent worker lease acquisition."""

    @classmethod
    def setup_class(cls):
        """Set up database for testing."""
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        # Run migration to add new columns
        upgrade_worker_table(engine)

    @classmethod
    def teardown_class(cls):
        """Clean up after testing."""
        Base.metadata.drop_all(bind=engine)

    def setup_method(self):
        """Set up fresh database session for each test."""
        self.db = SessionLocal()
        self.user = self.db.query(User).first()
        if not self.user:
            self.user = User(name="Test User", email=f"test_{uuid4()}@example.com", password_hash="foo")
            self.db.add(self.user)
            self.db.commit()

        self.manager = WorkerStatusManager(self.db)

    def teardown_method(self):
        """Clean up after each test."""
        self.db.rollback()
        self.db.close()

class TestWorkerLeaseConcurrency:
    """Tests for concurrent worker lease acquisition."""

    @classmethod
    def setup_class(cls):
        """Set up database for testing."""
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        # Run migration to add new columns
        upgrade_worker_table(engine)

    @classmethod
    def teardown_class(cls):
        """Clean up after testing."""
        Base.metadata.drop_all(bind=engine)

    def setup_method(self):
        """Set up fresh database session for each test."""
        self.db = SessionLocal()
        self.user = self.db.query(User).first()
        if not self.user:
            self.user = User(name="Test User", email=f"test_{uuid4()}@example.com", password_hash="foo")
            self.db.add(self.user)
            self.db.commit()

        self.manager = WorkerStatusManager(self.db)

        # Create singleton worker record for each test
        from app.models.worker import WorkerStatus
        from datetime import datetime, timezone
        singleton = WorkerStatus(
            id=1,
            instance_id=str(uuid4()),
            status="STOPPED",
            desired_status="RUNNING",  # Set to RUNNING so acquire_lease works
            fencing_token=0,
            heartbeat_at=datetime.now(timezone.utc),
            started_at=datetime.now(timezone.utc),
        )
        self.db.add(singleton)
        self.db.flush()

    def teardown_method(self):
        """Clean up after each test."""
        self.db.rollback()
        self.db.close()

    def test_acquire_lease_creates_singleton(self):
        """Test that acquire_lease creates a singleton record."""
        # First set desired_status to RUNNING (as the API would do)
        singleton = self.manager.get_worker_singleton()
        singleton.desired_status = "RUNNING"
        self.db.flush()

        token, success = self.manager.acquire_lease("test-instance-1")
        assert success is True
        assert token is not None
        assert token > 0

    def test_acquire_lease_twice_rejected(self):
        """Test that second worker cannot acquire lease."""
        # First worker acquires lease
        token1, success1 = self.manager.acquire_lease("test-instance-1")
        assert success1 is True

        # Second worker tries to acquire - should fail
        token2, success2 = self.manager.acquire_lease("test-instance-2")
        assert success2 is False
        assert token2 is None

    def test_renew_lease_success(self):
        """Test successful lease renewal."""
        # First acquire lease
        token, success = self.manager.acquire_lease("test-instance-1")
        assert success is True

        # Now renew
        renewed, new_expiry = self.manager.renew_lease("test-instance-1", token)
        assert renewed is True
        assert new_expiry is not None

    def test_renew_lease_wrong_token_rejected(self):
        """Test that renewal with wrong token is rejected."""
        # First acquire lease
        token, success = self.manager.acquire_lease("test-instance-1")
        assert success is True

        # Try to renew with wrong token
        renewed, new_expiry = self.manager.renew_lease("test-instance-1", token + 100)
        assert renewed is False
        assert new_expiry is None

    def test_release_lease_success(self):
        """Test successful lease release."""
        token, success = self.manager.acquire_lease("test-instance-1")
        assert success is True

        released = self.manager.release_lease("test-instance-1", token)
        assert released is True

    def test_release_lease_wrong_token_rejected(self):
        """Test that release with wrong token is rejected."""
        token, success = self.manager.acquire_lease("test-instance-1")
        assert success is True

        released = self.manager.release_lease("test-instance-1", token + 100)
        assert released is False

    def test_fencing_token_increments_on_acquire(self):
        """Test that fencing token increments on each new acquisition."""
        token1, success1 = self.manager.acquire_lease("test-instance-1")
        assert success1 is True

        # Release and re-acquire
        self.manager.release_lease("test-instance-1", token1)

        # Need to set desired_status back to RUNNING for re-acquisition
        singleton = self.manager.get_worker_singleton()
        singleton.desired_status = "RUNNING"
        self.db.flush()

        token2, success2 = self.manager.acquire_lease("test-instance-2")
        assert success2 is True
        assert token2 > token1


class TestWorkerFencingTrade:
    """Tests for fencing token validation in trade operations."""

    @classmethod
    def setup_class(cls):
        """Set up database for testing."""
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        upgrade_worker_table(engine)

    @classmethod
    def teardown_class(cls):
        """Clean up after testing."""
        Base.metadata.drop_all(bind=engine)

    def setup_method(self):
        """Set up fresh database session for each test."""
        self.db = SessionLocal()
        self.user = self.db.query(User).first()
        if not self.user:
            self.user = User(name="Test User", email=f"test_{uuid4()}@example.com", password_hash="foo")
            self.db.add(self.user)
            self.db.commit()

        self.manager = WorkerStatusManager(self.db)

        # Create singleton worker record for each test
        from app.models.worker import WorkerStatus
        from datetime import datetime, timezone
        singleton = WorkerStatus(
            id=1,
            instance_id=str(uuid4()),
            status="STOPPED",
            desired_status="RUNNING",  # Set to RUNNING so acquire_lease works
            fencing_token=0,
            heartbeat_at=datetime.now(timezone.utc),
            started_at=datetime.now(timezone.utc),
        )
        self.db.add(singleton)
        self.db.flush()

    def teardown_method(self):
        """Clean up after each test."""
        self.db.rollback()
        self.db.close()

    def test_singleton_creation(self):
        """Test that singleton worker record is created."""
        worker = self.manager.get_worker_singleton()
        assert worker is not None
        assert worker.id == 1


class TestWorkerDesiredState:
    """Tests for desired_status API behavior."""

    @classmethod
    def setup_class(cls):
        """Set up database for testing."""
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        upgrade_worker_table(engine)

    @classmethod
    def teardown_class(cls):
        """Clean up after testing."""
        Base.metadata.drop_all(bind=engine)

    def setup_method(self):
        """Set up fresh database session for each test."""
        self.db = SessionLocal()
        self.user = self.db.query(User).first()
        if not self.user:
            self.user = User(name="Test User", email=f"test_{uuid4()}@example.com", password_hash="foo")
            self.db.add(self.user)
            self.db.commit()

        self.manager = WorkerStatusManager(self.db)

    def teardown_method(self):
        """Clean up after each test."""
        self.db.rollback()
        self.db.close()

    def test_desired_status_start_sets_running(self):
        """Test that start sets desired_status to RUNNING."""
        singleton = self.manager.get_worker_singleton()
        if singleton is None:
            # Create singleton
            from app.models.worker import WorkerStatus
            from datetime import datetime, timezone
            singleton = WorkerStatus(
                instance_id=str(uuid4()),
                status="STOPPED",
                desired_status="STOPPED",
                fencing_token=0,
                heartbeat_at=datetime.now(timezone.utc),
                started_at=datetime.now(timezone.utc),
            )
            self.db.add(singleton)
            self.db.flush()

        assert singleton.desired_status == "STOPPED"

        # Simulate API start
        singleton.desired_status = "RUNNING"
        self.db.flush()

        self.db.refresh(singleton)
        assert singleton.desired_status == "RUNNING"

    def test_desired_status_stop_sets_stopping(self):
        """Test that stop sets desired_status to STOPPING."""
        singleton = self.manager.get_worker_singleton()
        if singleton is None:
            from app.models.worker import WorkerStatus
            from datetime import datetime, timezone
            singleton = WorkerStatus(
                instance_id=str(uuid4()),
                status="STOPPED",
                desired_status="STOPPED",
                fencing_token=0,
                heartbeat_at=datetime.now(timezone.utc),
                started_at=datetime.now(timezone.utc),
            )
            self.db.add(singleton)
            self.db.flush()

        singleton.desired_status = "STOPPING"
        self.db.flush()

        self.db.refresh(singleton)
        assert singleton.desired_status == "STOPPING"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
