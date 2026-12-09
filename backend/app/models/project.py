from datetime import datetime
from typing import Literal

from app.models.base import CamelModel
from app.models.stack import StackProfile

ProjectStatus = Literal["ready", "expired", "failed"]


class ProjectOut(CamelModel):
    project_id: str
    status: ProjectStatus
    original_filename: str
    file_count: int
    total_bytes: int
    created_at: datetime
    expires_at: datetime
    stack: StackProfile | None = None


class UploadResponse(CamelModel):
    project_id: str
    session_id: str
    status: ProjectStatus
    file_count: int
    expires_at: datetime


class FlowResponse(CamelModel):
    project_id: str
    flow: Literal["uml", "testing"]
    status: str
    message: str