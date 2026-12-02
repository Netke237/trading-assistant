from __future__ import annotations

import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.services.alert_service import alert_service

router = APIRouter(tags=["alerts-ws"])


@router.websocket("/ws/alerts")
async def ws_alerts(websocket: WebSocket) -> None:
    """
    WebSocket endpoint for live alert streaming.

    Security note: accepts any WebSocket connection with no token/session
    check. This is a deliberate, reviewed decision, not an oversight — it
    mirrors the same single-user-local-machine assumption documented in
    `credential_store.py` (this app runs single-user on a trusted local
    machine, never a shared or internet-exposed host). If that assumption
    ever changes (e.g. the app becomes reachable beyond localhost), this
    endpoint needs real auth (token/session) before that deployment.

    Mobile access (MOBILE-P1A) is that case: the phone reaches the backend
    through the reverse proxy only with a passkey session (router
    /api/mobile-auth). The session is enforced for websockets in front of
    this handler by the MobileAuthGuard middleware (added with ticket T2), which
    closes an edge websocket without a valid session with code 4401 before
    accept; direct localhost traffic stays unauthenticated as today. This
    handler itself still performs no check.

    On connect:
      1. Accept the connection.
      2. Register the client with alert_service.
      3. Send an empty JSON array immediately.
      4. Keep the connection open, waiting for the client to disconnect.

    On disconnect (or any error): unregister the client silently.
    """
    await websocket.accept()
    alert_service.connect(websocket)

    try:
        await websocket.send_text(json.dumps([]))

        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        alert_service.disconnect(websocket)
