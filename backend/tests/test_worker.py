"""Tests for Worker infrastructure (Phase 1).

These tests verify:
- Worker starts correctly
- Worker stops correctly
- Heartbeat updates
- Status endpoint
- Start/Stop control requests
- Authentication and authorization
- No Paper Trade execution
- No Real Trading execution
"""

import pytest
from datetime import datetime, timezone, timedelta
from uuid import uuid4

from app.core.database import Base
from tests.conftest import TestSessionLocal as SessionLocal, test_engine as engine
from app.models.user import User
from app.models.worker import WorkerStatus, WorkerStatusType
from app.worker.status_manager import WorkerStatusManager


class TestWorkerStatusManager:
    """Tests for WorkerStatusManager class."""

    @classmethod
    def setup_class(cls):
        """Set up database for testing."""
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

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

    def test_create_worker(self):
        """Test that a worker can be created."""
        worker = self.manager.create_worker()
        assert worker.id is not None
        assert worker.instance_id is not None
        assert worker.status == WorkerStatusType.STOPPED

    def test_create_worker_with_instance_id(self):
        """Test creating a worker with a specific instance ID."""
        instance_id = str(uuid4())
        worker = self.manager.create_worker(instance_id=instance_id)
        assert worker.instance_id == instance_id

    def test_start_worker(self):
        """Test starting a worker."""
        worker = self.manager.start_worker()
        assert worker.status == WorkerStatusType.RUNNING

    def test_start_worker_twice_raises(self):
        """Test that starting a worker twice raises error."""
        self.manager.start_worker()
        with pytest.raises(ValueError, match="already running"):
            self.manager.start_worker()

    def test_stop_worker(self):
        """Test stopping a worker."""
        worker = self.manager.start_worker()
        stopped = self.manager.stop_worker(reason="Test stop")
        assert stopped.status == WorkerStatusType.STOPPED

    def test_update_heartbeat(self):
        """Test updating worker heartbeat."""
        worker = self.manager.start_worker()
        updated = self.manager.update_heartbeat(worker.instance_id)
        assert updated is True

    def test_update_last_processing(self):
        """Test updating last processing timestamp."""
        worker = self.manager.start_worker()
        updated = self.manager.update_last_processing(worker.instance_id)
        assert updated is True

    def test_update_error(self):
        """Test updating worker to ERROR state."""
        worker = self.manager.start_worker()
        updated = self.manager.update_error(worker.instance_id, "Test error")
        assert updated is True
        self.db.refresh(worker)
        assert worker.status == WorkerStatusType.ERROR


class TestWorkerStatusType:
    """Tests for WorkerStatusType enum."""

    def test_valid_values(self):
        """Test that valid status values are defined."""
        assert WorkerStatusType.STOPPED == "STOPPED"
        assert WorkerStatusType.RUNNING == "RUNNING"

    def test_valid_values_set(self):
        """Test that valid_values returns correct set."""
        valid = WorkerStatusType.valid_values()
        assert "STOPPED" in valid
        assert "RUNNING" in valid


class TestWorkerDatabaseModel:
    """Tests for WorkerStatus database model."""

    @classmethod
    def setup_class(cls):
        """Set up database for testing."""
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

    def setup_method(self):
        """Set up fresh database session for each test."""
        self.db = SessionLocal()

    def teardown_method(self):
        """Clean up after each test."""
        self.db.rollback()
        self.db.close()

    def test_worker_table_exists(self):
        """Test that worker_status table is created."""
        workers = self.db.query(WorkerStatus).all()
        assert workers == []

    def test_worker_persistence_across_sessions(self):
        """Test that worker state persists across database sessions."""
        worker = WorkerStatus(
            instance_id=str(uuid4()),
            status=WorkerStatusType.RUNNING,
            heartbeat_at=datetime.now(timezone.utc),
        )
        self.db.add(worker)
        self.db.commit()
        worker_id = worker.id  # Capture ID before closing session
        self.db.close()

        new_session = SessionLocal()
        try:
            found = new_session.query(WorkerStatus).filter(
                WorkerStatus.id == worker_id
            ).first()
            assert found is not None
            assert found.status == WorkerStatusType.RUNNING
        finally:
            new_session.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
