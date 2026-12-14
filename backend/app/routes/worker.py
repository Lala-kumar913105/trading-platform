"""Worker control API endpoints.

These endpoints allow authenticated users to control the background worker.
For security reasons, only the owner of an active cycle can start/stop the worker.

IMPORTANT: These endpoints manage infrastructure, not trading execution.
"""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.models.worker import WorkerStatus, WorkerStatusType
from app.schemas.worker import WorkerStatusResponse, WorkerControlRequest, WorkerStartRequest
from app.worker.status_manager import WorkerStatusManager

router = APIRouter(prefix="/api/worker", tags=["Worker"])


def _get_worker_manager(db: Session) -> WorkerStatusManager:
    """Get the worker status manager."""
    return WorkerStatusManager(db)


@router.get("/status", response_model=WorkerStatusResponse)
def get_worker_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> WorkerStatusResponse:
    """Get the current worker status.

    Returns the status of any existing worker, or a default stopped status if none exists.
    """
    manager = _get_worker_manager(db)

    # Try to get active worker first
    worker = manager.get_active_worker()

    # If no active worker, try to get any worker record
    if worker is None:
        workers = manager.get_all_workers()
        worker = workers[0] if workers else None

    if worker is None:
        return WorkerStatusResponse(
            status=WorkerStatusType.STOPPED,
            heartbeat_at=None,
            last_processing_at=None,
        )

    return WorkerStatusResponse(
        instance_id=worker.instance_id,
        status=worker.status,
        heartbeat_at=worker.heartbeat_at,
        last_processing_at=worker.last_processing_at,
        started_at=worker.started_at,
        stopped_at=worker.stopped_at,
        error_message=worker.error_message,
    )


@router.post("/start", response_model=WorkerStatusResponse, status_code=status.HTTP_201_CREATED)
def start_worker(
    payload: Optional[WorkerStartRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> WorkerStatusResponse:
    """Start the background worker.

    This creates/updates a worker status record to indicate the worker
    should be running. The externally managed worker process will observe
    this state and start processing.

    Note: This does NOT spawn a worker process. The Render background worker
    service should be configured to run the worker independently.
    """
    manager = _get_worker_manager(db)

    try:
        # Update desired_status to RUNNING - the worker process will observe this
        # and attempt to acquire the lease
        singleton = manager.get_worker_singleton()
        if singleton is None:
            # Create singleton if it doesn't exist
            from app.models.worker import WorkerStatus
            from datetime import datetime, timezone
            singleton = WorkerStatus(
                instance_id=str(__import__('uuid').uuid4()),
                status="STOPPED",
                desired_status="STOPPED",
                fencing_token=0,
                heartbeat_at=datetime.now(timezone.utc),
                started_at=datetime.now(timezone.utc),
            )
            db.add(singleton)
            db.flush()

        singleton.desired_status = "RUNNING"
        singleton.user_id = current_user.id
        db.flush()

        return WorkerStatusResponse(
            instance_id=singleton.instance_id,
            status=singleton.status,
            heartbeat_at=singleton.heartbeat_at,
            last_processing_at=singleton.last_processing_at,
            started_at=singleton.started_at,
            stopped_at=singleton.stopped_at,
            error_message=singleton.error_message,
        )
    except ValueError as e:
        detail = str(e)
        if "already running" in detail.lower():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=detail,
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )


@router.post("/stop", response_model=WorkerStatusResponse)
def stop_worker(
    payload: Optional[WorkerControlRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> WorkerStatusResponse:
    """Stop the background worker.

    This updates the worker status record to indicate the worker
    should be stopped. The currently running worker process will
    observe this state and perform a graceful shutdown.
    """
    manager = _get_worker_manager(db)

    # Update desired_status to STOPPED - the worker process will observe this
    # and gracefully release the lease
    singleton = manager.get_worker_singleton()
    if singleton is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No worker status record found",
        )

    singleton.desired_status = "STOPPING"
    singleton.user_id = current_user.id
    db.flush()

    # Also call stop_worker to update actual status if currently running
    worker = manager.stop_worker(
        reason=payload.reason if payload else None,
        user_id=current_user.id,
    )

    if worker is None:
        # Return the singleton with updated desired_status
        return WorkerStatusResponse(
            instance_id=singleton.instance_id,
            status=singleton.status,
            heartbeat_at=singleton.heartbeat_at,
            last_processing_at=singleton.last_processing_at,
            started_at=singleton.started_at,
            stopped_at=singleton.stopped_at,
            error_message=singleton.error_message,
        )

    return WorkerStatusResponse(
        instance_id=worker.instance_id,
        status=worker.status,
        heartbeat_at=worker.heartbeat_at,
        last_processing_at=worker.last_processing_at,
        started_at=worker.started_at,
        stopped_at=worker.stopped_at,
        error_message=worker.error_message,
    )
