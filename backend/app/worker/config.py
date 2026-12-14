"""Worker-specific configuration.

This module provides configuration for the background worker process.
"""

from pydantic import Field
from pydantic_settings import BaseSettings


class WorkerSettings(BaseSettings):
    """Configuration for the background worker process."""

    # Polling interval in seconds (how often worker checks for work)
    worker_interval_seconds: int = Field(
        default=30,
        description="Interval in seconds between worker processing cycles",
    )

    # Heartbeat interval in seconds (how often worker updates its status)
    heartbeat_interval_seconds: int = Field(
        default=10,
        description="Interval in seconds between heartbeat updates",
    )

    # Stale threshold in seconds (market data staleness detection)
    stale_threshold_seconds: int = Field(
        default=120,
        description="Market data is considered stale if older than this",
    )

    # Heartbeat grace period in seconds
    # Worker is considered stopped if no heartbeat for this long
    heartbeat_grace_seconds: int = Field(
        default=60,
        description="Seconds without heartbeat before considering worker stopped",
    )

    # Maximum number of cycles to process per run
    max_cycles_per_run: int = Field(
        default=10,
        description="Maximum martingale cycles to process in one worker iteration",
    )

    # Enable verbose logging
    verbose_logging: bool = Field(
        default=False,
        description="Enable verbose debug logging for the worker",
    )


# Singleton instance
_worker_settings: WorkerSettings | None = None


def get_worker_settings() -> WorkerSettings:
    """Get the worker settings singleton."""
    global _worker_settings
    if _worker_settings is None:
        _worker_settings = WorkerSettings()
    return _worker_settings
