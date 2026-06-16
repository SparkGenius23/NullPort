from __future__ import annotations

from fastapi import APIRouter, status

from app.api.deps import SessionDep
from app.domain.schemas import ApplicationCreate, ApplicationRead
from app.services import applications as service

router = APIRouter(prefix="/applications", tags=["applications"])


@router.post("", response_model=ApplicationRead, status_code=status.HTTP_201_CREATED)
async def create_application(data: ApplicationCreate, session: SessionDep):
    return await service.create_application(session, data)


@router.get("", response_model=list[ApplicationRead])
async def list_applications(session: SessionDep):
    return await service.list_applications(session)


@router.get("/{application_id}", response_model=ApplicationRead)
async def get_application(application_id: str, session: SessionDep):
    return await service.get_application(session, application_id)

