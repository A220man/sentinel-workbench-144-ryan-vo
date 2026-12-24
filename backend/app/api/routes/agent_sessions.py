"""Agent session management API routes."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, List

from app.api.deps import get_db
from app.models.session import AgentSession, Session, AgentState


router = APIRouter(prefix="/agent_sessions", tags=["agent_sessions"])


class AgentSessionCreate(BaseModel):
    """Agent session creation request."""
    agent_id: str = Field(..., min_length=1, max_length=255)
    session_id: Optional[int] = Field(None, ge=1)
    state: Optional[AgentState] = None


class AgentSessionUpdate(BaseModel):
    """Agent session update request."""
    state: Optional[AgentState] = None
    session_id: Optional[int] = Field(None, ge=1)


class AgentSessionResponse(BaseModel):
    """Agent session response."""
    id: int
    agent_id: str
    session_id: Optional[int]
    state: AgentState
    last_seen: datetime
    version: Optional[str] = "1.0"
    
    class Config:
        from_attributes = True


class AgentSessionListResponse(BaseModel):
    """Paginated agent session list response."""
    items: List[AgentSessionResponse]
    total: int
    page: int = 1
    page_size: int = 50


@router.post("", response_model=AgentSessionResponse, status_code=status.HTTP_201_CREATED)
async def create_agent_session(
    session_data: AgentSessionCreate,
    db: AsyncSession = Depends(get_db),
) -> AgentSessionResponse:
    """Create a new agent session."""
    # Verify session exists if session_id provided
    if session_data.session_id is not None:
        result = await db.execute(select(Session).where(Session.id == session_data.session_id))
        session = result.scalar_one_or_none()
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session {session_data.session_id} not found",
            )
    
    db_agent_session = AgentSession(
        agent_id=session_data.agent_id,
        session_id=session_data.session_id,
        state=session_data.state or AgentState.UNKNOWN,
    )
    db.add(db_agent_session)
    await db.commit()
    await db.refresh(db_agent_session)
    return AgentSessionResponse.from_orm(db_agent_session)  # type: ignore[return-value]


@router.get("", response_model=AgentSessionListResponse)
async def list_agent_sessions(
    agent_id: Optional[str] = Query(None, min_length=1, max_length=255),
    session_id: Optional[int] = Query(None, ge=1),
    state: Optional[AgentState] = Query(None),
    db: AsyncSession = Depends(get_db),
) -> AgentSessionListResponse:
    """List agent sessions with optional filters."""
    stmt = select(AgentSession)
    
    filters = []
    if agent_id is not None:
        filters.append(AgentSession.agent_id == agent_id)
    if session_id is not None:
        filters.append(AgentSession.session_id == session_id)
    if state is not None:
        filters.append(AgentSession.state == state)
    
    if filters:
        stmt = stmt.where(*filters)
    
    # Count total
    count_stmt = select(func.count()).select_from(AgentSession)
    if filters:
        count_stmt = count_stmt.where(*filters)
    total = (await db.execute(count_stmt)).scalar_one()
    
    # Paginate
    page = 1
    page_size = 50
    offset = (page - 1) * page_size
    stmt = stmt.offset(offset).limit(page_size).order_by(AgentSession.last_seen.desc())
    
    result = await db.execute(stmt)
    items = result.scalars().all()
    
    return AgentSessionListResponse(
        items=[AgentSessionResponse.from_orm(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{session_id}", response_model=AgentSessionResponse)
async def get_agent_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
) -> AgentSessionResponse:
    """Get an agent session by ID."""
    result = await db.execute(select(AgentSession).where(AgentSession.id == session_id))
    agent_session = result.scalar_one_or_none()
    if not agent_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent session {session_id} not found",
        )
    return AgentSessionResponse.from_orm(agent_session)  # type: ignore[return-value]


@router.patch("/{session_id}", response_model=AgentSessionResponse)
async def update_agent_session(
    session_id: int,
    session_data: AgentSessionUpdate,
    db: AsyncSession = Depends(get_db),
) -> AgentSessionResponse:
    """Update an agent session."""
    result = await db.execute(select(AgentSession).where(AgentSession.id == session_id))
    agent_session = result.scalar_one_or_none()
    if not agent_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent session {session_id} not found",
        )
    
    if session_data.state is not None:
        agent_session.state = session_data.state
    if session_data.session_id is not None:
        # Verify session exists if session_id provided
        result2 = await db.execute(select(Session).where(Session.id == session_data.session_id))
        session = result2.scalar_one_or_none()
        if not session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Session {session_data.session_id} not found",
            )
        agent_session.session_id = session_data.session_id
    
    await db.commit()
    await db.refresh(agent_session)
    return AgentSessionResponse.from_orm(agent_session)  # type: ignore[return-value]


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete an agent session."""
    result = await db.execute(select(AgentSession).where(AgentSession.id == session_id))
    agent_session = result.scalar_one_or_none()
    if not agent_session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent session {session_id} not found",
        )
    await db.delete(agent_session)
    await db.commit()
