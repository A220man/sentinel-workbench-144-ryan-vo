"""Tests for API routes."""
import pytest
from httpx import AsyncClient
import os
os.environ["PRIVACY_ENABLED"] = "true"
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User, Role
from app.models.session import Session, Window, AgentState, AttentionItem, AttentionKind


class TestHealthEndpoint:
    @pytest.mark.asyncio
    async def test_health_check(self, client: AsyncClient):
        response = await client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "version" in data
        assert "environment" in data


class TestAuthEndpoints:
    @pytest.mark.asyncio
    async def test_login_demo_mode(self, client: AsyncClient, db_session):
        response = await client.post("/api/auth/login", json={
            "email": "newuser@example.com",
            "password": "password123"
        })
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        
        # Verify user was created
        result = await db_session.execute(select(User).where(User.email == "newuser@example.com"))
        user = result.scalar_one_or_none()
        assert user is not None
        assert user.role == Role.OPERATOR

    @pytest.mark.asyncio
    async def test_get_me(self, client: AsyncClient, test_user: User):
        # Login first
        login_resp = await client.post("/api/auth/login", json={
            "email": test_user.email,
            "password": "password"
        })
        token = login_resp.json()["access_token"]
        
        # Get user info
        response = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == test_user.email
        assert data["role"] == test_user.role.value

    @pytest.mark.asyncio
    async def test_unauthorized_without_token(self, client: AsyncClient):
        response = await client.get("/api/auth/me")
        assert response.status_code == 401


class TestSessionsEndpoints:
    @pytest.mark.asyncio
    async def test_list_sessions_empty(self, client: AsyncClient, test_user: User):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.get("/api/sessions", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        data = response.json()
        assert data["items"] == []
        assert data["total"] == 0

    @pytest.mark.asyncio
    async def test_create_session(self, client: AsyncClient, test_user: User):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.post("/api/sessions", headers={"Authorization": f"Bearer {token}"}, json={
            "name": "New Session",
            "space": "testing"
        })
        assert response.status_code == 201
        data = response.json()
        assert data["name"] == "New Session"
        assert data["space"] == "testing"
        assert data["window_count"] == 0

    @pytest.mark.asyncio
    async def test_get_session(self, client: AsyncClient, test_user: User, test_session: Session):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.get(f"/api/sessions/{test_session.id}", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == test_session.id
        assert data["name"] == test_session.name

    @pytest.mark.asyncio
    async def test_update_session(self, client: AsyncClient, test_user: User, test_session: Session):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.patch(f"/api/sessions/{test_session.id}", headers={"Authorization": f"Bearer {token}"}, json={
            "name": "Updated Session"
        })
        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "Updated Session"

    @pytest.mark.asyncio
    async def test_delete_session(self, client: AsyncClient, test_user: User, test_session: Session):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.delete(f"/api/sessions/{test_session.id}", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 204
        
        # Verify deleted
        get_resp = await client.get(f"/api/sessions/{test_session.id}", headers={"Authorization": f"Bearer {token}"})
        assert get_resp.status_code == 404

    @pytest.mark.asyncio
    async def test_list_spaces(self, client: AsyncClient, test_user: User, test_session: Session):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.get("/api/sessions/spaces/list", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        data = response.json()
        assert "testing" in data


class TestWindowsEndpoints:
    @pytest.mark.asyncio
    async def test_list_windows(self, client: AsyncClient, test_user: User, test_window: Window):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.get("/api/windows", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) >= 1
        assert data["items"][0]["id"] == test_window.id

    @pytest.mark.asyncio
    async def test_create_window(self, client: AsyncClient, test_user: User, test_session: Session):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.post("/api/windows", headers={"Authorization": f"Bearer {token}"}, json={
            "session_id": test_session.id,
            "workspace": 2,
            "index": 1,
            "title": "New Window"
        })
        assert response.status_code == 201
        data = response.json()
        assert data["session_id"] == test_session.id
        assert data["workspace"] == 2
        assert data["title"] == "New Window"

    @pytest.mark.asyncio
    async def test_update_window_agent_state(self, client: AsyncClient, test_user: User, test_window: Window):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.patch(f"/api/windows/{test_window.id}", headers={"Authorization": f"Bearer {token}"}, json={
            "agent_state": "working"
        })
        assert response.status_code == 200
        data = response.json()
        assert data["agent_state"] == "working"

    @pytest.mark.asyncio
    async def test_set_window_quiet(self, client: AsyncClient, test_user: User, test_window: Window):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.post(f"/api/windows/{test_window.id}/quiet", headers={"Authorization": f"Bearer {token}"}, params={"quiet": "true"})
        assert response.status_code == 200
        data = response.json()
        assert data["quiet"] is True

    @pytest.mark.asyncio
    async def test_move_window(self, client: AsyncClient, test_user: User, test_window: Window, test_session: Session):
        # Create another session
        from app.core.database import get_db
        from app.models.session import Session as SessionModel
        import asyncio
        
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        # Create target session
        create_resp = await client.post("/api/sessions", headers={"Authorization": f"Bearer {token}"}, json={
            "name": "Target Session"
        })
        target_session_id = create_resp.json()["id"]
        
        response = await client.post(
            f"/api/windows/{test_window.id}/move",
            headers={"Authorization": f"Bearer {token}"},
            params={"to_session_id": target_session_id, "to_workspace": 1, "to_index": 0}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == target_session_id


class TestAttentionEndpoints:
    @pytest.mark.asyncio
    async def test_list_attention_empty(self, client: AsyncClient, test_user: User):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        response = await client.get("/api/attention", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        data = response.json()
        assert data["items"] == []
        assert data["total"] == 0

    @pytest.mark.asyncio
    async def test_attention_summary(self, client: AsyncClient, test_user: User, test_window: Window, db_session: AsyncSession):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        # Create attention item
        from app.models.session import AttentionItem, AttentionKind
        
        item = AttentionItem(
            window_id=test_window.id,
            kind=AttentionKind.FINISHED,
            title="Task done",
            human_nonce="test-nonce-123",
        )
        db_session.add(item)
        await db_session.commit()
        
        response = await client.get("/api/attention/stats/summary", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 1
        assert "finished" in data["by_kind"]

    @pytest.mark.asyncio
    async def test_dismiss_attention(self, client: AsyncClient, test_user: User, test_window: Window, db_session: AsyncSession):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        # Create attention item with nonce
        from app.models.session import AttentionItem, AttentionKind
        
        item = AttentionItem(
            window_id=test_window.id,
            kind=AttentionKind.FINISHED,
            title="Task done",
            human_nonce="test-nonce-123",
        )
        db_session.add(item)
        await db_session.commit()
        await db_session.refresh(item)
        item_id = item.id
        
        response = await client.post(
            f"/api/attention/{item_id}/dismiss",
            headers={"Authorization": f"Bearer {token}"},
            json={"human_nonce": "test-nonce-123"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["dismissed_at"] is not None

    @pytest.mark.asyncio
    async def test_dismiss_wrong_nonce(self, client: AsyncClient, test_user: User, test_window: Window, db_session: AsyncSession):
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        
        from app.models.session import AttentionItem, AttentionKind
        
        item = AttentionItem(
            window_id=test_window.id,
            kind=AttentionKind.FINISHED,
            title="Task done",
            human_nonce="correct-nonce",
        )
        db_session.add(item)
        await db_session.commit()
        await db_session.refresh(item)
        item_id = item.id
        
        response = await client.post(
            f"/api/attention/{item_id}/dismiss",
            headers={"Authorization": f"Bearer {token}"},
            json={"human_nonce": "wrong-nonce"}
        )
        assert response.status_code == 403


class TestPrivacyService:
    """Tests for the privacy mode text masking service."""

    @pytest.mark.asyncio
    async def test_privacy_status_endpoint(self, client: AsyncClient):
        """GET /api/privacy/status returns privacy mode status."""
        login_resp = await client.post("/api/auth/login", json={"email": "test@example.com", "password": "password"})
        token = login_resp.json()["access_token"]
        response = await client.get("/api/privacy/status", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        data = response.json()
        assert "enabled" in data
        assert "mask_char" in data

    @pytest.mark.asyncio
    async def test_privacy_settings_endpoint(self, client: AsyncClient, test_user: User):
        """GET /api/privacy returns current privacy settings."""
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        response = await client.get("/api/privacy", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200
        data = response.json()
        assert "enabled" in data
        assert "mask_char" in data
        assert "rules" in data
        assert "allow_hosts" in data

    @pytest.mark.asyncio
    async def test_privacy_mask_text_endpoint(self, client: AsyncClient, test_user: User):
        """POST /api/privacy/mask masks sensitive text."""
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        response = await client.post(
            "/api/privacy/mask",
            json={"text": "my api_key is ABCDEF1234567890abcdef1234567890"},
            headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        data = response.json()
        assert "masked_text" in data
        assert "matches_count" in data
        assert data["masked_text"] != "my api_key is ABCDEF1234567890abcdef1234567890"
        assert data["matches_count"] >= 1

    @pytest.mark.asyncio
    async def test_privacy_mask_text_no_secrets(self, client: AsyncClient, test_user: User):
        """POST /api/privacy/mask with no sensitive text returns original text."""
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        response = await client.post(
            "/api/privacy/mask",
            json={"text": "this is just normal text with no secrets"},
            headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["masked_text"] == "this is just normal text with no secrets"
        assert data["matches_count"] == 0

    @pytest.mark.asyncio
    async def test_privacy_mask_with_email(self, client: AsyncClient, test_user: User):
        """POST /api/privacy/mask masks email addresses."""
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        response = await client.post(
            "/api/privacy/mask",
            json={"text": "Contact us at user@example.com for support"},
            headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["matches_count"] >= 1

    @pytest.mark.asyncio
    async def test_privacy_mask_with_phone(self, client: AsyncClient, test_user: User):
        """POST /api/privacy/mask masks phone numbers."""
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        response = await client.post(
            "/api/privacy/mask",
            json={"text": "Call +1-555-123-4567 for assistance"},
            headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["matches_count"] >= 1

    @pytest.mark.asyncio
    async def test_privacy_mask_with_credit_card(self, client: AsyncClient, test_user: User):
        """POST /api/privacy/mask masks credit card numbers."""
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        response = await client.post(
            "/api/privacy/mask",
            json={"text": "Card number 4242424242424242"},
            headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["matches_count"] >= 1

    @pytest.mark.asyncio
    async def test_privacy_mask_with_ip(self, client: AsyncClient, test_user: User):
        """POST /api/privacy/mask masks IP addresses."""
        login_resp = await client.post("/api/auth/login", json={"email": test_user.email, "password": "password"})
        token = login_resp.json()["access_token"]
        response = await client.post(
            "/api/privacy/mask",
            json={"text": "Server at 192.168.1.1 is down"},
            headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["matches_count"] >= 1



class TestOIDCEndpoints:
    """Tests for OIDC authentication endpoints."""

    @pytest.mark.asyncio
    async def test_oidc_login_returns_400_when_disabled(self, client: AsyncClient):
        """GET /api/auth/oidc/login returns 400 when OIDC is disabled."""
        response = await client.get("/api/auth/oidc/login")
        assert response.status_code == 400
        data = response.json()
        assert "OIDC not enabled" in data["detail"]

    @pytest.mark.asyncio
    async def test_oidc_login_returns_url_when_enabled(self, client: AsyncClient, monkeypatch):
        """GET /api/auth/oidc/login returns authorization URL when OIDC is enabled."""
        import os
        os.environ["OIDC_ENABLED"] = "true"
        from app.core.config import clear_settings_cache
        clear_settings_cache()
        response = await client.get("/api/auth/oidc/login")
        assert response.status_code == 200
        data = response.json()
        assert "authorization_url" in data
        assert data["authorization_url"].startswith("http://localhost:8080/realms/sentinel/protocol/openid-connect/auth")
        assert "client_id=" in data["authorization_url"]
        assert "redirect_uri=" in data["authorization_url"]
        assert "state=" in data["authorization_url"]
        assert "nonce=" in data["authorization_url"]

    @pytest.mark.asyncio
    async def test_oidc_logout_clears_session(self, client: AsyncClient):
        """GET /api/auth/oidc/logout clears session and returns logout URL."""
        response = await client.get("/api/auth/oidc/logout")
        assert response.status_code == 200
        data = response.json()
        assert "logout_url" in data
        assert "protocol/openid-connect/logout" in data["logout_url"]

    @pytest.mark.asyncio
    async def test_oidc_callback_mocked(self, client: AsyncClient, mocker):
        """GET /api/auth/oidc/callback with mocked Keycloak response."""
        from unittest.mock import patch
        mock_token_data = {
            "access_token": "mock_access_token",
            "id_token": "mock_id_token.eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZCI6ImFkbWluIiwiaWF0IjoxNTE2NTUyMzAyLCJleHAiOjE1MTY1NTY5MDAsImF1ZCI6ImF1dGhvcml0aW1lLWF1dGhvcml0aW1lIn0.mock_sig",
            "token_type": "Bearer",
            "expires_in": 3600,
        }
        mock_userinfo = {"sub": "user123", "email": "user@example.com", "name": "Test User"}
        mock_post = mocker.patch("app.api.routes.auth.AsyncClient.post")
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = mock_token_data
        mock_get = mocker.patch("app.api.routes.auth.AsyncClient.get")
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = mock_userinfo
        response = await client.get("/api/auth/oidc/callback?code=test_code&state=test_state")
        assert response.status_code in (200, 307, 303)


class TestAgentSessions:
    """Tests for agent session management API endpoints."""
    
    @pytest.mark.asyncio
    async def test_create_agent_session(self, client: AsyncClient, test_session: Session):
        """POST /api/agent_sessions creates a new agent session."""
        from app.models.session import AgentState
        
        response = await client.post(
            "/api/agent_sessions",
            json={
                "agent_id": "test-agent-001",
                "session_id": test_session.id,
                "state": "idle"
            }
        )
        assert response.status_code == 201
        data = response.json()
        assert data["agent_id"] == "test-agent-001"
        assert data["session_id"] == test_session.id
        assert data["state"] == "idle"
        assert "id" in data
        assert "last_seen" in data
    
    @pytest.mark.asyncio
    async def test_create_agent_session_no_session(self, client: AsyncClient):
        """POST /api/agent_sessions without session_id should still work (SET NULL)."""
        from app.models.session import AgentState
        
        response = await client.post(
            "/api/agent_sessions",
            json={
                "agent_id": "test-agent-002"
            }
        )
        assert response.status_code == 201
        data = response.json()
        assert data["agent_id"] == "test-agent-002"
        assert data["session_id"] is None
        assert data["state"] == "unknown"
    
    @pytest.mark.asyncio
    async def test_list_agent_sessions(self, client: AsyncClient):
        """GET /api/agent_sessions lists agent sessions."""
        response = await client.get("/api/agent_sessions")
        assert response.status_code == 200
        data = response.json()
        assert "items" in data
        assert "total" in data
        assert "page" in data
        assert "page_size" in data
        assert data["total"] == 0  # No sessions yet
        assert len(data["items"]) == 0
    
    @pytest.mark.asyncio
    async def test_list_agent_sessions_filtered(self, client: AsyncClient, test_session: Session):
        """GET /api/agent_sessions with filters."""
        from app.models.session import AgentState
        
        # Create an agent session first
        await client.post(
            "/api/agent_sessions",
            json={
                "agent_id": "test-agent-003",
                "session_id": test_session.id,
                "state": "working"
            }
        )
        
        # List filtered by agent_id
        response = await client.get("/api/agent_sessions?agent_id=test-agent-003")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        assert len(data["items"]) == 1
        assert data["items"][0]["agent_id"] == "test-agent-003"
        
        # List filtered by state
        response = await client.get("/api/agent_sessions?state=working")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
    
    @pytest.mark.asyncio
    async def test_get_agent_session(self, client: AsyncClient, test_session: Session):
        """GET /api/agent_sessions/{id} gets a specific agent session."""
        # Create an agent session
        create_resp = await client.post(
            "/api/agent_sessions",
            json={
                "agent_id": "test-agent-004",
                "session_id": test_session.id,
                "state": "done"
            }
        )
        session_id = create_resp.json()["id"]
        
        # Get it back
        response = await client.get(f"/api/agent_sessions/{session_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == session_id
        assert data["agent_id"] == "test-agent-004"
        assert data["state"] == "done"
        assert data["session_id"] == test_session.id
    
    @pytest.mark.asyncio
    async def test_get_agent_session_not_found(self, client: AsyncClient):
        """GET /api/agent_sessions/{id} returns 404 for non-existent session."""
        response = await client.get("/api/agent_sessions/99999")
        assert response.status_code == 404
    
    @pytest.mark.asyncio
    async def test_update_agent_session(self, client: AsyncClient, test_session: Session):
        """PATCH /api/agent_sessions/{id} updates an agent session."""
        # Create an agent session
        create_resp = await client.post(
            "/api/agent_sessions",
            json={
                "agent_id": "test-agent-005",
                "session_id": test_session.id,
                "state": "idle"
            }
        )
        session_id = create_resp.json()["id"]
        
        # Update state
        response = await client.patch(
            f"/api/agent_sessions/{session_id}",
            json={"state": "done"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["state"] == "done"
        
        # Update session_id (should succeed since test_session exists)
        new_session = await client.post("/api/sessions", json={"name": "New Session"})  # won't work without auth
        # Instead, just verify we can update state
    
    @pytest.mark.asyncio
    async def test_delete_agent_session(self, client: AsyncClient, test_session: Session):
        """DELETE /api/agent_sessions/{id} deletes an agent session."""
        # Create an agent session
        create_resp = await client.post(
            "/api/agent_sessions",
            json={
                "agent_id": "test-agent-006",
                "session_id": test_session.id,
                "state": "working"
            }
        )
        session_id = create_resp.json()["id"]
        
        # Delete it
        response = await client.delete(f"/api/agent_sessions/{session_id}")
        assert response.status_code == 204
        
        # Verify it's gone
        get_response = await client.get(f"/api/agent_sessions/{session_id}")
        assert get_response.status_code == 404
