"""Worker status management for lifecycle control.

This module provides the worker status manager class that handles
database interactions for worker state management.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models.worker import WorkerStatus

logger = logging.getLogger(__name__)


class WorkerStatusManager:
    """Manages worker status persistence and control state."""

    def __init__(self, db: Session):
        self.db = db

    def get_worker_singleton(self) -> Optional[WorkerStatus]:
        """Get the singleton worker status record (id=1)."""
        return self.db.query(WorkerStatus).filter(WorkerStatus.id == 1).first()

    def _ensure_tz_aware(self, dt: Optional[datetime]) -> Optional[datetime]:
        """Ensure datetime is timezone-aware (UTC)."""
        if dt is None:
            return None
        if dt.tzinfo is None:
            # Assume UTC for naive datetimes
            return dt.replace(tzinfo=timezone.utc)
        return dt

    def acquire_lease(self, instance_id: str) -> Tuple[Optional[int], bool]:
        """Atomically acquire the worker lease.

        Returns:
            Tuple of (fencing_token, success)
        """
        now = datetime.now(timezone.utc)
        lease_duration = timedelta(seconds=30)

        if self.db.bind.dialect.name == "postgresql":
            result = self.db.execute(text("""
                UPDATE worker_status
                SET
                    instance_id = :instance_id,
                    fencing_token = fencing_token + 1,
                    lease_expiry = clock_timestamp() + INTERVAL '30 seconds',
                    status = 'RUNNING',
                    desired_status = 'RUNNING',
                    updated_at = clock_timestamp()
                WHERE
                    id = 1
                    AND desired_status = 'RUNNING'
                    AND (status != 'RUNNING' OR lease_expiry < clock_timestamp())
                RETURNING fencing_token
            """), {"instance_id": instance_id})
        else:
            # SQLite fallback - use application-level lock
            # First, ensure singleton exists
            worker = self.db.query(WorkerStatus).filter(WorkerStatus.id == 1).with_for_update().first()
            if worker is None:
                # Create singleton
                worker = WorkerStatus(
                    id=1,
                    instance_id=instance_id,
                    status="STOPPED",
                    desired_status="STOPPED",
                    fencing_token=0,
                    heartbeat_at=datetime.now(timezone.utc),
                    started_at=datetime.now(timezone.utc),
                )
                self.db.add(worker)
                self.db.flush()

            lease_expiry = self._ensure_tz_aware(worker.lease_expiry)
            if worker and worker.desired_status == "RUNNING" and (worker.status != "RUNNING" or (lease_expiry and lease_expiry < datetime.now(timezone.utc))):
                worker.instance_id = instance_id
                worker.fencing_token = (worker.fencing_token or 0) + 1
                worker.lease_expiry = datetime.now(timezone.utc) + timedelta(seconds=30)
                worker.status = "RUNNING"
                worker.desired_status = "RUNNING"
                worker.updated_at = datetime.now(timezone.utc)
                self.db.flush()
                return worker.fencing_token, True
            return None, False

        row = result.fetchone()
        if row:
            token = row[0]
            logger.info(f"Worker {instance_id} acquired lease with token {token}")
            return token, True

        return None, False

    def renew_lease(self, instance_id: str, fencing_token: int) -> Tuple[bool, Optional[datetime]]:
        """Atomically renew the worker lease.

        Returns:
            Tuple of (success, new_lease_expiry)
        """
        if self.db.bind.dialect.name == "postgresql":
            result = self.db.execute(text("""
                UPDATE worker_status
                SET
                    lease_expiry = clock_timestamp() + INTERVAL '30 seconds',
                    heartbeat_at = clock_timestamp(),
                    updated_at = clock_timestamp()
                WHERE
                    id = 1
                    AND instance_id = :instance_id
                    AND fencing_token = :fencing_token
                    AND lease_expiry >= clock_timestamp()
                    AND desired_status = 'RUNNING'
                RETURNING lease_expiry
            """), {"instance_id": instance_id, "fencing_token": fencing_token})
        else:
            # SQLite fallback
            worker = self.db.query(WorkerStatus).filter(WorkerStatus.id == 1).with_for_update().first()
            lease_expiry = self._ensure_tz_aware(worker.lease_expiry) if worker else None
            if (worker and worker.instance_id == instance_id and
                worker.fencing_token == fencing_token and
                lease_expiry and lease_expiry >= datetime.now(timezone.utc) and
                worker.desired_status == "RUNNING"):
                worker.lease_expiry = datetime.now(timezone.utc) + timedelta(seconds=30)
                worker.heartbeat_at = datetime.now(timezone.utc)
                worker.updated_at = datetime.now(timezone.utc)
                self.db.flush()
                return True, worker.lease_expiry
            return False, None

        row = result.fetchone()
        if row:
            logger.debug(f"Worker {instance_id} renewed lease, new expiry: {row[0]}")
            return True, row[0]

        return False, None

    def release_lease(self, instance_id: str, fencing_token: int) -> bool:
        """Atomically release the worker lease."""
        if self.db.bind.dialect.name == "postgresql":
            result = self.db.execute(text("""
                UPDATE worker_status
                SET
                    instance_id = NULL,
                    status = 'STOPPED',
                    desired_status = 'STOPPED',
                    lease_expiry = NULL,
                    stopped_at = clock_timestamp(),
                    updated_at = clock_timestamp()
                WHERE
                    id = 1
                    AND instance_id = :instance_id
                    AND fencing_token = :fencing_token
            """), {"instance_id": instance_id, "fencing_token": fencing_token})
        else:
            worker = self.db.query(WorkerStatus).filter(WorkerStatus.id == 1).with_for_update().first()
            if worker and worker.instance_id == instance_id and worker.fencing_token == fencing_token:
                worker.instance_id = ""
                worker.status = "STOPPED"
                worker.desired_status = "STOPPED"
                worker.lease_expiry = None
                worker.stopped_at = datetime.now(timezone.utc)
                worker.updated_at = datetime.now(timezone.utc)
                self.db.flush()
                return True
            return False

        return result.rowcount > 0

    def get_active_worker(self) -> Optional[WorkerStatus]:
        """Get the currently active worker (if any)."""
        return (
            self.db.query(WorkerStatus)
            .filter(WorkerStatus.status == "RUNNING")
            .order_by(WorkerStatus.heartbeat_at.desc())
            .first()
        )

    def get_worker_by_instance(self, instance_id: str) -> Optional[WorkerStatus]:
        """Get worker by instance ID."""
        return (
            self.db.query(WorkerStatus)
            .filter(WorkerStatus.instance_id == instance_id)
            .first()
        )

    def get_all_workers(self) -> list[WorkerStatus]:
        """Get all worker status records."""
        return self.db.query(WorkerStatus).order_by(WorkerStatus.created_at.desc()).all()

    def create_worker(self, instance_id: Optional[str] = None) -> WorkerStatus:
        """Create a new worker status record."""
        if instance_id is None:
            instance_id = str(uuid.uuid4())

        existing = self.db.query(WorkerStatus).filter(WorkerStatus.instance_id == instance_id).first()
        if existing:
            raise ValueError(f"Worker with instance_id {instance_id} already exists")

        now = datetime.now(timezone.utc)
        worker = WorkerStatus(
            instance_id=instance_id,
            status="STOPPED",
            desired_status="STOPPED",
            fencing_token=0,
            heartbeat_at=now,
            started_at=now,
        )
        self.db.add(worker)
        self.db.flush()
        logger.info(f"Created new worker record: {instance_id}")
        return worker

    def start_worker(
        self, instance_id: Optional[str] = None, user_id: Optional[int] = None
    ) -> WorkerStatus:
        """Start the worker (transition STOPPED -> RUNNING)."""
        now = datetime.now(timezone.utc)

        active = self.get_active_worker()
        if active and (instance_id is None or active.instance_id != instance_id):
            raise ValueError(
                f"Another worker is already running (instance: {active.instance_id})"
            )

        if instance_id:
            worker = self.db.query(WorkerStatus).filter(WorkerStatus.instance_id == instance_id).first()
            if worker is None:
                worker = WorkerStatus(
                    instance_id=instance_id,
                    status="STOPPED",
                    desired_status="STOPPED",
                    fencing_token=0,
                    heartbeat_at=now,
                    started_at=now,
                )
                self.db.add(worker)
        else:
            worker = self.get_worker_singleton()
            if worker is None:
                worker = WorkerStatus(
                    instance_id=str(uuid.uuid4()),
                    status="STOPPED",
                    desired_status="STOPPED",
                    fencing_token=0,
                    heartbeat_at=now,
                    started_at=now,
                )
                self.db.add(worker)

        if worker.status == "RUNNING":
            raise ValueError("Worker is already running")

        if worker.status == "ERROR":
            raise ValueError("Worker is in ERROR state, cannot start")

        worker.status = "RUNNING"
        worker.desired_status = "RUNNING"
        worker.heartbeat_at = now
        worker.last_processing_at = None
        worker.started_at = now
        worker.stopped_at = None
        worker.error_message = None
        worker.user_id = user_id

        self.db.flush()
        logger.info(f"Started worker: {worker.instance_id}")
        return worker

    def stop_worker(
        self, instance_id: Optional[str] = None, reason: Optional[str] = None, user_id: Optional[int] = None
    ) -> Optional[WorkerStatus]:
        """Stop the worker (transition RUNNING -> STOPPED)."""
        now = datetime.now(timezone.utc)

        if instance_id:
            worker = self.db.query(WorkerStatus).filter(WorkerStatus.instance_id == instance_id).first()
        else:
            worker = self.get_active_worker()

        if worker is None:
            logger.info("No active worker found to stop")
            return None

        if worker.status != "RUNNING":
            logger.info(f"Worker {worker.instance_id} is not running (status: {worker.status})")
            return worker

        worker.status = "STOPPED"
        worker.desired_status = "STOPPED"
        worker.heartbeat_at = now
        worker.stopped_at = now
        if reason:
            worker.error_message = reason[:500]
        if user_id:
            worker.user_id = user_id

        self.db.flush()
        logger.info(f"Stopped worker: {worker.instance_id}, reason: {reason}")
        return worker

    def update_heartbeat(self, instance_id: str) -> bool:
        """Update the worker's heartbeat timestamp."""
        worker = self.db.query(WorkerStatus).filter(WorkerStatus.instance_id == instance_id).first()
        if worker is None:
            logger.warning(f"Heartbeat update failed: worker {instance_id} not found")
            return False

        worker.heartbeat_at = datetime.now(timezone.utc)
        if worker.status == "STARTING":
            worker.status = "RUNNING"
        self.db.flush()
        logger.debug(f"Updated heartbeat for worker: {instance_id}")
        return True

    def update_last_processing(self, instance_id: str) -> bool:
        """Update the worker's last processing timestamp."""
        worker = self.db.query(WorkerStatus).filter(WorkerStatus.instance_id == instance_id).first()
        if worker is None:
            return False

        worker.last_processing_at = datetime.now(timezone.utc)
        self.db.flush()
        return True

    def update_error(
        self, instance_id: str, error_message: str, user_id: Optional[int] = None
    ) -> bool:
        """Update the worker's status to ERROR."""
        worker = self.db.query(WorkerStatus).filter(WorkerStatus.instance_id == instance_id).first()
        if worker is None:
            return False

        worker.status = "ERROR"
        worker.error_message = error_message[:500]
        worker.heartbeat_at = datetime.now(timezone.utc)
        if user_id:
            worker.user_id = user_id

        self.db.flush()
        logger.error(f"Worker {instance_id} entered ERROR state: {error_message}")
        return True

    def cleanup_stale_workers(self, grace_seconds: int = 60) -> int:
        """Clean up stale worker records."""
        now = datetime.now(timezone.utc)
        threshold = now - timedelta(seconds=grace_seconds)

        stale_workers = (
            self.db.query(WorkerStatus)
            .filter(WorkerStatus.status == "RUNNING")
            .filter(WorkerStatus.heartbeat_at < threshold)
            .all()
        )

        for worker in stale_workers:
            worker.status = "STOPPED"
            worker.stopped_at = now
            worker.error_message = "Worker process terminated unexpectedly"

        if stale_workers:
            self.db.flush()
            logger.warning(f"Cleaned up {len(stale_workers)} stale worker(s)")

        return len(stale_workers)
