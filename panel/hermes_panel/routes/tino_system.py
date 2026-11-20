"""Chế độ `tino-mgmt`: tổng quan, dịch vụ, nhật ký và ChatGPT — gọi qua hermes-mgmt.

Cùng đường dẫn và cùng dạng dữ liệu với `routes/system.py` + `routes/codex.py`,
để giao diện không phải biết máy đang chạy chế độ nào.

Cố ý KHÔNG có nâng cấp / đặt lại / dựng lại: `POST /api/upgrade-mgmt` của Tino
chạy `git stash` trên plugin Zalo và làm mất các bản vá đang chạy trên máy.
"""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status

from hermes_panel import __version__, mgmt
from hermes_panel.config import Settings
from hermes_panel.deps import get_settings_dep, require_session
from hermes_panel.models import ApiResponse
from hermes_panel.sysctl import ServiceError, journal

router = APIRouter(tags=["tino-system"], dependencies=[Depends(require_session)])

SettingsDep = Annotated[Settings, Depends(get_settings_dep)]

# hermes-mgmt chỉ có restart/start/stop chung cho gateway + dashboard.
_GATEWAY = "hermes-gateway"
_ACTIONS = ("restart", "start", "stop")
_MGMT_LOGS = ("hermes-gateway", "hermes-dashboard")
_PANEL_UNIT = "hermes-panel"


@router.get("/api/info", response_model=ApiResponse)
async def info(settings: SettingsDep) -> ApiResponse:
    data = await mgmt.call(settings, "GET", "/api/info", timeout=mgmt.SLOW_TIMEOUT) or {}
    domain = str(data.get("domain") or "")
    # Bỏ auth_token và dashboard_url: chúng chứa token cổng của dashboard Hermes,
    # panel không chuyển tiếp bí mật nào của hermes-mgmt xuống trình duyệt.
    return ApiResponse(
        ok=True,
        data={
            "hostname": domain or "không rõ",
            "ip": data.get("ip") or "",
            "panel_version": __version__,
            "hermes_version": data.get("hermes_version") or "không rõ",
            "chat_url": f"https://{domain}/" if domain and domain != "localhost" else "",
            "hermes_home": str(settings.hermes_root),
        },
    )


def _state(svc: dict) -> str:
    if svc.get("active"):
        return "active"
    return "failed" if svc.get("sub_state") == "failed" else "inactive"


@router.get("/api/status", response_model=ApiResponse)
async def get_status(settings: SettingsDep) -> ApiResponse:
    status_data, system = await asyncio.gather(
        mgmt.call(settings, "GET", "/api/status"),
        mgmt.call(settings, "GET", "/api/system"),
    )
    services = [
        {"name": svc.get("name", ""), "state": _state(svc), "controllable": svc.get("name") == _GATEWAY}
        for svc in (status_data or {}).get("services", [])
    ]
    system = system or {}
    memory = system.get("memory") or {}
    disk = system.get("disk") or {}
    host = {
        "load_avg": system.get("load_avg") or [],
        "memory": {k: memory[k] for k in ("total", "available", "percent") if k in memory},
        "disk": {k: disk[k] for k in ("total", "used", "percent") if k in disk},
        "uptime_seconds": system.get("uptime_seconds") or 0.0,
    }
    return ApiResponse(ok=True, data={"services": services, "host": host})


@router.post("/api/services/{service}/{action}", response_model=ApiResponse)
async def service_action(service: str, action: str, settings: SettingsDep) -> ApiResponse:
    if service != _GATEWAY or action not in _ACTIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không điều khiển được '{service}' / '{action}' từ panel.",
        )
    results = await mgmt.call(settings, "POST", f"/api/{action}", timeout=mgmt.SLOW_TIMEOUT)
    return ApiResponse(ok=True, data={"service": service, "action": action, "results": results})


@router.get("/api/logs", response_model=ApiResponse)
async def get_logs(
    settings: SettingsDep,
    service: str = Query(default=_GATEWAY),
    lines: int = Query(default=200, ge=10, le=2000),
) -> ApiResponse:
    if service in _MGMT_LOGS:
        data = await mgmt.call(
            settings, "GET", "/api/logs", params={"service": service, "lines": lines},
            timeout=mgmt.SLOW_TIMEOUT,
        ) or {}
        text = data.get("lines") or ""
    elif service == _PANEL_UNIT:
        # Panel không nằm trong danh sách dịch vụ của hermes-mgmt — đọc log của chính nó.
        try:
            text = await journal(_PANEL_UNIT, (_PANEL_UNIT,), lines)
        except ServiceError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không đọc được log của '{service}'.",
        )
    lines_out = text.splitlines() if isinstance(text, str) else list(text)
    return ApiResponse(ok=True, data={"service": service, "lines": lines_out})


# ─── ChatGPT (Codex) — hermes-mgmt có sẵn cả luồng mã thiết bị ──────────────


@router.post("/api/codex/start", response_model=ApiResponse)
async def codex_start(settings: SettingsDep) -> ApiResponse:
    data = await mgmt.call(settings, "POST", "/api/codex/auth/start", timeout=mgmt.SLOW_TIMEOUT)
    return ApiResponse(ok=True, data=data)


@router.get("/api/codex/status", response_model=ApiResponse)
async def codex_status(settings: SettingsDep) -> ApiResponse:
    data = await mgmt.call(settings, "GET", "/api/codex/auth/status") or {}
    if data.get("status") == "connected":
        config = await mgmt.call(settings, "GET", "/api/config") or {}
        model = config.get("model") if isinstance(config.get("model"), dict) else {}
        data = {**data, "model": str(model.get("default") or "")}
    return ApiResponse(ok=True, data=data)


@router.post("/api/codex/import", response_model=ApiResponse)
async def codex_import(settings: SettingsDep, body: dict = Body(...)) -> ApiResponse:
    payload = {"auth_json": body.get("auth_json")}
    data = await mgmt.call(settings, "POST", "/api/codex/auth/import", json=payload)
    return ApiResponse(ok=True, data=data)


@router.post("/api/codex/disable", response_model=ApiResponse)
async def codex_disable(settings: SettingsDep, body: dict = Body(default={})) -> ApiResponse:
    payload = {"to_provider": str(body.get("to_provider") or "")}
    data = await mgmt.call(
        settings, "POST", "/api/codex/auth/disable", json=payload, timeout=mgmt.SLOW_TIMEOUT,
    )
    return ApiResponse(ok=True, data=data)
