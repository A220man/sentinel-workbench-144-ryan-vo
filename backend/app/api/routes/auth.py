"""Authentication API routes."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from httpx import AsyncClient
from typing import Optional
from jose import jwt, JWTError
from datetime import datetime, timezone, timedelta
import secrets
from app.core.config import get_settings
from app.core.database import get_db
from app.models.user import User, Role
from app.api.deps import get_current_user, get_user_from_token, verify_token

router = APIRouter(prefix="/auth", tags=["auth"])


class TokenResponse(BaseModel):
    """Token response."""
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserResponse(BaseModel):
    """User response."""
    id: int
    email: str
    username: Optional[str]
    full_name: Optional[str]
    role: Role
    is_active: bool


class LoginRequest(BaseModel):
    """Login request for demo mode."""
    email: str
    password: str


def create_access_token(user: User) -> str:
    """Create JWT access token."""
    s = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(minutes=s.access_token_expire_minutes)
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role.value,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, s.secret_key, algorithm=s.algorithm)


@router.post("/login", response_model=TokenResponse)
async def login(
    request: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    """Demo login endpoint (only works when OIDC disabled)."""
    s = get_settings()
    if s.oidc_enabled:
        raise HTTPException(status_code=400, detail="OIDC enabled - use /auth/oidc/login")
    
    # Demo mode: find or create user
    stmt = select(User).where(User.email == request.email)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()
    
    if not user:
        user = User(email=request.email, username=request.email.split("@")[0], role=Role.OPERATOR)
        db.add(user)
        await db.commit()
        await db.refresh(user)
    
    user.last_login_at = datetime.now(timezone.utc)
    await db.commit()
    
    token = create_access_token(user)
    
    # Set HttpOnly cookie
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=False,  # True in production with HTTPS
        samesite="lax",
        max_age=s.access_token_expire_minutes * 60,
    )
    
    return TokenResponse(
        access_token=token,
        expires_in=s.access_token_expire_minutes * 60,
    )


@router.post("/logout")
async def logout(response: Response) -> dict:
    """Logout endpoint."""
    response.delete_cookie("access_token")
    return {"message": "Logged out"}


@router.get("/me", response_model=UserResponse)
async def get_current_user_info(
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    """Get current user info."""
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        username=current_user.username,
        full_name=current_user.full_name,
        role=current_user.role,
        is_active=current_user.is_active,
    )


@router.get("/oidc/login")
async def oidc_login(request: Request) -> dict:
    """Initiate OIDC login flow."""
    s = get_settings()
    if not s.oidc_enabled:
        raise HTTPException(status_code=400, detail="OIDC not enabled")
    
    # Generate state and nonce for PKCE
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    
    # Store in session (in production, use proper session store)
    request.session["oidc_state"] = state
    request.session["oidc_nonce"] = nonce
    
    # Build authorization URL
    auth_url = (
        f"{s.oidc_issuer_url}/protocol/openid-connect/auth"
        f"?client_id={s.oidc_client_id}"
        f"&redirect_uri={s.oidc_redirect_uri}"
        f"&response_type=code"
        f"&scope={s.oidc_scopes}"
        f"&state={state}"
        f"&nonce={nonce}"
    )
    
    return {"authorization_url": auth_url, "state": state}


@router.get("/oidc/callback")
async def oidc_callback(
    request: Request,
    code: str,
    state: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Handle OIDC callback."""
    s = get_settings()
    if not s.oidc_enabled:
        raise HTTPException(status_code=400, detail="OIDC not enabled")
    
    # Verify state
    stored_state = request.session.get("oidc_state")
    if not stored_state or stored_state != state:
        raise HTTPException(status_code=400, detail="Invalid state")
    
    # Exchange code for tokens with Keycloak
    token_endpoint = f"{s.oidc_issuer_url}/protocol/openid-connect/token"
    async with AsyncClient() as client:
        token_response = await client.post(
            token_endpoint,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": s.oidc_redirect_uri,
                "client_id": s.oidc_client_id,
            },
            timeout=30.0,
        )
        if token_response.status_code != 200:
            raise HTTPException(status_code=400, detail="Failed to exchange code for token")
        token_data = token_response.json()

    # Validate ID token and get userinfo
    id_token = token_data.get("id_token")
    if not id_token:
        raise HTTPException(status_code=400, detail="No ID token received")

    # Decode ID token without verification for user info extraction
    # In production, verify signature using Keycloak JWKS
    try:
        id_token_payload = jwt.decode(
            id_token,
            options={"verify_signature": False},
        )
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid ID token")

    # Get userinfo from userinfo endpoint
    userinfo_response = await client.get(
        f"{s.oidc_issuer_url}/protocol/openid-connect/userinfo",
        headers={"Authorization": f"Bearer {token_data['access_token']}"},
        timeout=30.0,
    )
    if userinfo_response.status_code != 200:
        raise HTTPException(status_code=400, detail="Failed to fetch userinfo")
    userinfo = userinfo_response.json()

    # Extract user info
    oidc_sub = id_token_payload.get("sub") or userinfo.get("sub")
    email = userinfo.get("email")
    full_name = userinfo.get("name", "")

    # Find or create user
    stmt = select(User).where(User.oidc_sub == oidc_sub)
    result = await db.execute(stmt)
    user = result.scalar_one_or_none()

    if not user:
        user = User(
            email=email or f"{oidc_sub}@keycloak.local",
            username=oidc_sub,
            role=Role.OPERATOR,
            full_name=full_name,
            oidc_sub=oidc_sub,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)

    token = create_access_token(user)

    response = Response(content="Login successful", media_type="text/html")
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=s.access_token_expire_minutes * 60,
    )
    return response


@router.get("/oidc/logout")
async def oidc_logout(request: Request) -> dict:
    """OIDC logout."""
    s = get_settings()
    request.session.clear()
    return {"logout_url": f"{s.oidc_issuer_url}/protocol/openid-connect/logout"}
