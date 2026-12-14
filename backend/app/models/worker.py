"""Worker status model for 24/7 background worker lifecycle management.

This model tracks the state of an independent background worker process
that monitors the platform for trading opportunities.

IMPORTANT: This is infrastructure-only and does NOT execute any trades.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, BigInteger, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class WorkerStatus(Base):
    """Persistent worker status for lifecycle management.

    This table tracks the state of a background worker process.
    Only one worker can be active at a time (enforced at application level).
    """

    __tablename__ = "worker_status"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)

    # Unique identifier for this worker instance (UUID)
    instance_id: Mapped[str] = mapped_column(
        String(36), unique=True, nullable=False, index=True
    )

    # Current status of the worker
    status: Mapped[str] = mapped_column(String(20), default="STOPPED", nullable=False)

    # Desired status of the worker (requested via API)
    desired_status: Mapped[str] = mapped_column(String(20), default="STOPPED", nullable=False)

    # Monotonically increasing token for fencing
    fencing_token: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    # Last time heartbeat was updated
    heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    # Lease expiry time
    lease_expiry: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Last time a processing cycle completed successfully
    last_processing_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # When the worker was started
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # When the worker was stopped
    stopped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Error message if worker is in ERROR state
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # User who initiated control (for audit)
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Database timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Relationship to user (optional)
    user = relationship("User", backref="worker_status")


# Worker status enum values
class WorkerStatusType:
    """Valid worker status values."""

    STOPPED = "STOPPED"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    ERROR = "ERROR"

    @classmethod
    def valid_values(cls) -> set[str]:
        """Return all valid status values."""
        return {cls.STOPPED, cls.STARTING, cls.RUNNING, cls.STOPPING, cls.ERROR}
