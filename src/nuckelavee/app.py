from __future__ import annotations

import asyncio
import base64
import html
import hmac
import logging
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import FastAPI, Form, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import __version__
from .config import Settings
from .dp_mapper import DPMapper
from .poller import StateSyncWorker
from .st_schema import SmartThingsSchemaService
from .store import SQLiteStore
from .tuya_client import TuyaCloudClient

logger = logging.getLogger(__name__)


def _validate_redirect_uri(redirect_uri: str, allowed_hosts: set[str]) -> bool:
    try:
        parsed = urlparse(redirect_uri)
    except Exception:
        return False
    if parsed.scheme not in ("https", "http"):
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "http" and host not in ("127.0.0.1", "localhost"):
        return False
    if host in allowed_hosts:
        return True
    if host.endswith(".smartthings.com") or host.endswith(".samsungiotcloud.com"):
        return True
    return False


def _extract_basic_auth(authorization: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    if not authorization or not authorization.lower().startswith("basic "):
        return None, None
    try:
        raw = base64.b64decode(authorization[6:].strip()).decode("utf-8")
        if ":" not in raw:
            return None, None
        cid, csec = raw.split(":", 1)
        return cid, csec
    except Exception:
        return None, None


def _render_authorize_html(
    client_id: str,
    redirect_uri: str,
    state: str,
    scope: str,
    error_msg: str = "",
) -> str:
    err_block = (
        f'<div class="err">{html.escape(error_msg)}</div>' if error_msg else ""
    )
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>ZEROWELL SmartThings 계정 연결</title>
<style>
  :root {{ color-scheme: light dark; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans KR", sans-serif;
    background: #0f172a; color: #f8fafc; padding: 20px;
  }}
  .box {{
    width: 100%; max-width: 400px; background: #1e293b; border: 1px solid #334155;
    border-radius: 14px; padding: 26px; box-shadow: 0 18px 40px rgba(0,0,0,0.35);
  }}
  h1 {{ margin: 0 0 6px; font-size: 19px; }}
  p {{ margin: 0 0 18px; font-size: 13.5px; color: #94a3b8; line-height: 1.5; }}
  label {{ display: block; font-size: 12.5px; font-weight: 600; margin-bottom: 6px; color: #cbd5e1; }}
  input[type="password"] {{
    width: 100%; padding: 12px; border-radius: 8px; border: 1px solid #475569;
    background: #0f172a; color: #f8fafc; font-size: 15px; margin-bottom: 16px;
  }}
  button {{
    width: 100%; padding: 12px; border: none; border-radius: 8px; cursor: pointer;
    background: #2563eb; color: #ffffff; font-size: 14.5px; font-weight: 700;
  }}
  button:hover {{ background: #1d4ed8; }}
  .err {{
    margin-bottom: 14px; padding: 10px 12px; border-radius: 8px;
    background: rgba(220,38,38,0.18); border: 1px solid #dc2626; color: #fca5a5; font-size: 13px;
  }}
  .meta {{ margin-top: 14px; font-size: 11.5px; color: #64748b; text-align: center; }}
</style>
</head>
<body>
  <div class="box">
    <h1>ZEROWELL 가습기 연결</h1>
    <p><strong>ZWH-820WI_V3</strong> 클라우드 브릿지를 Samsung SmartThings에 연결합니다.</p>
    {err_block}
    <form method="post" action="/oauth/authorize">
      <input type="hidden" name="client_id" value="{html.escape(client_id)}" />
      <input type="hidden" name="redirect_uri" value="{html.escape(redirect_uri)}" />
      <input type="hidden" name="state" value="{html.escape(state)}" />
      <input type="hidden" name="scope" value="{html.escape(scope)}" />
      <label for="pin">관리자 인증 PIN (ADMIN_PIN)</label>
      <input id="pin" name="pin" type="password" autocomplete="current-password" required autofocus />
      <button type="submit">SmartThings 연동 승인</button>
    </form>
    <div class="meta">Nuckelavee v{html.escape(__version__)} · SmartThings Schema v1.0</div>
  </div>
</body>
</html>"""


def create_app(
    settings: Optional[Settings] = None,
    tuya_client: Optional[TuyaCloudClient] = None,
    st_http_client: Optional[httpx.AsyncClient] = None,
    enable_poller: bool = True,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    logging.basicConfig(level=getattr(logging, cfg.log_level, logging.INFO))

    mapper = DPMapper.from_file(cfg.dp_map_path)
    store = SQLiteStore(cfg.db_path)
    tuya = tuya_client or TuyaCloudClient(
        access_id=cfg.tuya_access_id,
        access_secret=cfg.tuya_access_secret,
        endpoint=cfg.tuya_endpoint,
    )
    schema_service = SmartThingsSchemaService(
        settings=cfg,
        tuya=tuya,
        mapper=mapper,
        store=store,
        http_client=st_http_client,
    )
    poller = StateSyncWorker(schema_service, interval_seconds=cfg.poll_interval_seconds)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if enable_poller:
            poller.start()
        try:
            yield
        finally:
            await poller.stop()
            await schema_service.aclose()
            await tuya.aclose()
            store.close()

    app = FastAPI(
        title="Nuckelavee (ZEROWELL ZWH-820WI_V3 SmartThings Schema Connector)",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.store = store
    app.state.tuya = tuya
    app.state.schema_service = schema_service
    app.state.poller = poller
    failed_pin_attempts: Dict[str, list[float]] = {}

    @app.get("/healthz")
    async def healthz() -> Dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "model": mapper.profile.get("model", "ZWH-820WI_V3"),
            "tuya_region": cfg.tuya_region,
            "tuya_endpoint": cfg.tuya_endpoint,
            "tuya_configured": bool(
                cfg.tuya_access_id
                and cfg.tuya_access_secret
                and not cfg.tuya_access_id.startswith("your_")
            ),
            "profile_mode": (
                f"custom:{cfg.st_device_profile_id}"
                if cfg.st_device_profile_id
                else "fallback:c2c-dimmer"
            ),
            "active_st_callbacks": len(store.list_st_callbacks()),
        }

    @app.get("/oauth/authorize", response_class=HTMLResponse)
    async def oauth_authorize_get(
        client_id: str = Query(...),
        redirect_uri: str = Query(...),
        response_type: str = Query("code"),
        state: str = Query(""),
        scope: str = Query(""),
    ) -> HTMLResponse:
        if response_type != "code":
            raise HTTPException(status_code=400, detail="Unsupported response_type")
        if client_id != cfg.oauth_client_id:
            raise HTTPException(status_code=401, detail="Invalid OAuth client_id")
        if not _validate_redirect_uri(redirect_uri, cfg.allowed_redirect_hosts):
            raise HTTPException(status_code=400, detail="Disallowed redirect_uri")
        return HTMLResponse(_render_authorize_html(client_id, redirect_uri, state, scope))

    @app.post("/oauth/authorize")
    async def oauth_authorize_post(
        request: Request,
        client_id: str = Form(...),
        redirect_uri: str = Form(...),
        state: str = Form(""),
        scope: str = Form(""),
        pin: str = Form(...),
    ):
        if client_id != cfg.oauth_client_id:
            raise HTTPException(status_code=401, detail="Invalid OAuth client_id")
        if not _validate_redirect_uri(redirect_uri, cfg.allowed_redirect_hosts):
            raise HTTPException(status_code=400, detail="Disallowed redirect_uri")

        client_ip = (
            request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else "unknown")
        )
        now_ts = time.time()
        recent_fails = [t for t in failed_pin_attempts.get(client_ip, []) if now_ts - t < 900]
        failed_pin_attempts[client_ip] = recent_fails
        if len(recent_fails) >= 5:
            return HTMLResponse(
                _render_authorize_html(
                    client_id,
                    redirect_uri,
                    state,
                    scope,
                    "인증 실패 횟수 초과로 15분간 잠금되었습니다. 잠시 후 다시 시도하세요.",
                ),
                status_code=429,
            )

        if not cfg.admin_pin:
            return HTMLResponse(
                _render_authorize_html(
                    client_id,
                    redirect_uri,
                    state,
                    scope,
                    "서버에 ADMIN_PIN 환경변수가 아직 설정되지 않았습니다.",
                ),
                status_code=503,
            )
        if not hmac.compare_digest(pin.encode("utf-8"), cfg.admin_pin.encode("utf-8")):
            failed_pin_attempts.setdefault(client_ip, []).append(now_ts)
            await asyncio.sleep(1.0)
            return HTMLResponse(
                _render_authorize_html(
                    client_id, redirect_uri, state, scope, "인증 PIN이 일치하지 않습니다."
                ),
                status_code=401,
            )
        failed_pin_attempts.pop(client_ip, None)

        code = store.create_auth_code(client_id=client_id, redirect_uri=redirect_uri)
        sep = "&" if "?" in redirect_uri else "?"
        qs_params = {"code": code}
        if state:
            qs_params["state"] = state
        target = f"{redirect_uri}{sep}{urlencode(qs_params)}"
        return RedirectResponse(url=target, status_code=302)

    @app.post("/oauth/token")
    async def oauth_token(
        grant_type: str = Form(...),
        code: Optional[str] = Form(None),
        redirect_uri: Optional[str] = Form(None),
        refresh_token: Optional[str] = Form(None),
        client_id: Optional[str] = Form(None),
        client_secret: Optional[str] = Form(None),
        authorization: Optional[str] = Header(None),
    ) -> JSONResponse:
        basic_id, basic_secret = _extract_basic_auth(authorization)
        eff_id = basic_id or client_id or ""
        eff_secret = basic_secret or client_secret or ""

        if eff_id != cfg.oauth_client_id or not cfg.oauth_client_secret:
            return JSONResponse(
                status_code=401,
                content={"error": "invalid_client", "error_description": "Invalid client credentials"},
            )
        if not hmac.compare_digest(
            eff_secret.encode("utf-8"), cfg.oauth_client_secret.encode("utf-8")
        ):
            return JSONResponse(
                status_code=401,
                content={"error": "invalid_client", "error_description": "Invalid client secret"},
            )

        ttl_sec = 30 * 24 * 3600
        if grant_type == "authorization_code":
            if not code or not store.consume_auth_code(code, eff_id, redirect_uri or ""):
                return JSONResponse(
                    status_code=400,
                    content={"error": "invalid_grant", "error_description": "Invalid or expired code"},
                )
            rec = store.issue_oauth_tokens(client_id=eff_id, ttl_sec=ttl_sec)
            return JSONResponse(
                content={
                    "access_token": rec.access_token,
                    "token_type": "Bearer",
                    "expires_in": ttl_sec,
                    "refresh_token": rec.refresh_token,
                }
            )

        if grant_type == "refresh_token":
            if not refresh_token:
                return JSONResponse(
                    status_code=400,
                    content={"error": "invalid_request", "error_description": "Missing refresh_token"},
                )
            rec = store.refresh_oauth_tokens(
                refresh_token=refresh_token, client_id=eff_id, ttl_sec=ttl_sec
            )
            if not rec:
                return JSONResponse(
                    status_code=400,
                    content={"error": "invalid_grant", "error_description": "Invalid refresh_token"},
                )
            return JSONResponse(
                content={
                    "access_token": rec.access_token,
                    "token_type": "Bearer",
                    "expires_in": ttl_sec,
                    "refresh_token": rec.refresh_token,
                }
            )

        return JSONResponse(
            status_code=400,
            content={"error": "unsupported_grant_type", "error_description": grant_type},
        )

    @app.post("/st/schema")
    async def st_schema_webhook(request: Request) -> JSONResponse:
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse(
                status_code=400,
                content={"error": "Invalid JSON body"},
            )
        result = await schema_service.handle_webhook(payload)
        return JSONResponse(status_code=200, content=result)

    return app
