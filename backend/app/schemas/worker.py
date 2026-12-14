"""Pydantic schemas for Worker API endpoints."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class WorkerStatusResponse(BaseModel):
    """Response schema for worker status endpoint."""

    model_config = ConfigDict(from_attributes=True)

    instance_id: Optional[str] = None
    status: str
    heartbeat_at: Optional[datetime] = None
    last_processing_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    stopped_at: Optional[datetime] = None
    error_message: Optional[str] = None


class WorkerControlRequest(BaseModel):
    """Request schema for worker start/stop control."""

    reason: Optional[str] = Field(None, max_length=500, description="Reason for stopping the worker")


class WorkerStartRequest(BaseModel):
    """Request schema for starting the worker."""

    instance_id: Optional[str] = Field(
        None,
        description="Optional instance ID. If not provided, a new UUID will be generated.",
    )
