"""Background worker processor for 24/7 trading operations.

IMPORTANT: This is infrastructure-only and does NOT execute any trades.
This worker only manages lifecycle and status updates.
"""

import logging
import signal
import sys
import time
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.config import settings
from app.models.worker import WorkerStatus, WorkerStatusType
from app.worker.config import get_worker_settings
from app.worker.status_manager import WorkerStatusManager

logger = logging.getLogger(__name__)


class WorkerProcessor:
    """Background worker processor for 24/7 operations.

    This class implements the main worker loop that:
    - Manages worker lifecycle
    - Updates heartbeat
    - Handles graceful shutdown
    - Cleans up stale workers

    IMPORTANT: This does NOT execute any paper trades or connect to exchanges.
    """

    def __init__(self, db: Session):
        """Initialize the worker processor."""
        self.db = db
        self.status_manager = WorkerStatusManager(db)
        self.settings = get_worker_settings()
        self.instance_id: Optional[str] = None
        self.running = False
        self._shutdown_requested = False

        # Set up signal handlers for graceful shutdown
        signal.signal(signal.SIGTERM, self._signal_handler)
        signal.signal(signal.SIGINT, self._signal_handler)

    def _signal_handler(self, signum, frame):
        """Handle shutdown signals gracefully."""
        sig_name = signal.Signals(signum).name
        logger.info(f"Received {sig_name}, initiating graceful shutdown...")
        self._shutdown_requested = True

    def _check_database_ready(self) -> bool:
        """Check if the worker_status table exists.

        IMPORTANT: This does NOT create the table. It only verifies existence.
        The table must be created via the migration CLI before starting the worker.

        Returns:
            True if table exists, False otherwise
        """
        from app.core.database import engine
        from app.migrations.worker import is_worker_table_exists

        if not is_worker_table_exists(engine):
            logger.error("=" * 60)
            logger.error("CRITICAL: worker_status table does not exist!")
            logger.error("")
            logger.error("Please run the migration before starting the worker:")
            logger.error("  python -m app.migrations.cli upgrade")
            logger.error("")
            logger.error("For production deployments, ensure migrations are")
            logger.error("applied before the worker process starts.")
            logger.error("=" * 60)
            return False
        return True

    def initialize(self) -> Optional[WorkerStatus]:
        """Initialize the worker.

        Returns:
            WorkerStatus if initialization successful, None otherwise

        Raises:
            SystemExit: If database is not ready (table missing)
        """
        logger.info("Initializing worker...")

        # Check if database is ready - do NOT auto-create tables
        if not self._check_database_ready():
            logger.error("Database not ready - worker cannot start")
            return None

        try:
            cleaned = self.status_manager.cleanup_stale_workers(
                grace_seconds=self.settings.heartbeat_grace_seconds
            )
            if cleaned > 0:
                logger.warning(f"Cleaned up {cleaned} stale worker(s)")
        except Exception as e:
            logger.warning(f"Error during stale worker cleanup: {e}")

        existing_active = self.status_manager.get_active_worker()
        if existing_active:
            logger.error(
                f"Another worker is already running (instance: {existing_active.instance_id})"
            )
            return None

        try:
            worker = self.status_manager.create_worker()
            self.instance_id = worker.instance_id
            logger.info(f"Created worker with instance_id: {self.instance_id}")
            return worker
        except ValueError as e:
            if "already exists" in str(e):
                all_workers = self.status_manager.get_all_workers()
                for w in all_workers:
                    if w.status == WorkerStatusType.STOPPED:
                        self.instance_id = w.instance_id
                        logger.info(f"Found existing stopped worker: {self.instance_id}")
                        return w
            raise

    def start(self) -> WorkerStatus:
        """Start the worker processing loop."""
        logger.info("Starting worker...")

        if self.instance_id is None:
            worker = self.initialize()
        else:
            worker = self.status_manager.get_worker_by_instance(self.instance_id)
            if worker is None:
                raise ValueError(f"Worker {self.instance_id} not found")

        worker = self.status_manager.start_worker(self.instance_id)

        if worker.status != WorkerStatusType.RUNNING:
            raise ValueError(f"Worker failed to start, status: {worker.status}")

        self.running = True
        logger.info(f"Worker started successfully: {self.instance_id}")
        return worker

    def stop(self, reason: Optional[str] = None) -> Optional[WorkerStatus]:
        """Stop the worker processing loop."""
        logger.info("Stopping worker...")
        self._shutdown_requested = True
        return self.status_manager.stop_worker(self.instance_id, reason)

    def _process_cycle(self):
        """Process one cycle of the worker loop.

        IMPORTANT: This does NOT execute any trades.
        This method only updates heartbeat and logs status.
        """
        if not self.running or self._shutdown_requested:
            return

        # Update heartbeat
        self.status_manager.update_heartbeat(self.instance_id)

        # Log worker status (infrastructure-only - no trade execution)
        active_cycles = 0  # Will be populated by future phases
        logger.debug(
            f"Worker {self.instance_id}: heartbeat updated, "
            f"active cycles: {active_cycles}, "
            f"running: {self.running}"
        )

        # Update last processing time
        self.status_manager.update_last_processing(self.instance_id)

    def run(self):
        """Run the main worker loop.

        This is the main entry point for the background worker process.
        It runs until shutdown is requested.
        """
        logger.info("Starting worker process loop")

        try:
            worker = self.start()
        except ValueError as e:
            logger.error(f"Failed to start worker: {e}")
            sys.exit(1)

        logger.info(f"Worker {self.instance_id} entering main loop")

        try:
            while self.running and not self._shutdown_requested:
                try:
                    self._process_cycle()

                    if self._shutdown_requested:
                        break

                    interval = self.settings.worker_interval_seconds
                    time.sleep(interval)

                except Exception as e:
                    logger.exception(f"Error in worker cycle: {e}")
                    self.status_manager.update_error(self.instance_id, str(e))
                    time.sleep(5)

        except KeyboardInterrupt:
            logger.info("Keyboard interrupt received")

        finally:
            self.running = False
            logger.info("Shutting down worker...")

            try:
                if self.instance_id:
                    self.status_manager.stop_worker(self.instance_id, reason="Shutdown requested")
                    logger.info(f"Worker {self.instance_id} stopped")
            except Exception as e:
                logger.exception(f"Error during shutdown: {e}")

            try:
                self.db.close()
                logger.debug("Database session closed")
            except Exception as e:
                logger.warning(f"Error closing database session: {e}")

        logger.info("Worker shutdown complete")


def run_worker():
    """Entry point for running the worker as a standalone process.

    Usage:
        python -m app.worker.processor
        or
        python -c "from app.worker.processor import run_worker; run_worker()"
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    db = SessionLocal()

    try:
        processor = WorkerProcessor(db)
        processor.run()
    except Exception as e:
        logger.exception(f"Fatal error in worker: {e}")
        sys.exit(1)
    finally:
        db.close()
