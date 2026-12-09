from typing import Any

from fastapi import APIRouter, Depends

from app.api.deps import require_project
from app.models.project import FlowResponse

router = APIRouter(prefix="/api/projects/{project_id}", tags=["flows"])


@router.post("/uml", response_model=FlowResponse)
async def start_uml(project: dict[str, Any] = Depends(require_project)) -> FlowResponse:
    return FlowResponse(
        project_id=project["_id"],
        flow="uml",
        status="not_implemented",
        message="UML flow is a placeholder (Week 2: functionality detection).",
    )


@router.post("/testing", response_model=FlowResponse)
async def start_testing(project: dict[str, Any] = Depends(require_project)) -> FlowResponse:
    return FlowResponse(
        project_id=project["_id"],
        flow="testing",
        status="not_implemented",
        message="Testing flow is a placeholder (Week 3: Master Agent).",
    )