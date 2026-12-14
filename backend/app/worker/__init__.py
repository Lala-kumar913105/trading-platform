"""Background worker module for 24/7 trading operations.

This module provides the infrastructure for a dedicated background worker
that monitors market data and manages paper trading cycles.

IMPORTANT: This is infrastructure-only and does NOT execute any trades.
"""

from app.worker.processor import WorkerProcessor
from app.worker.config import get_worker_settings, WorkerSettings
from app.worker.status_manager import WorkerStatusManager

__all__ = ["WorkerProcessor", "WorkerSettings", "get_worker_settings", "WorkerStatusManager"]
