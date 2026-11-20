"""Chế độ `tino-mgmt`: bot Zalo theo hồ sơ.

- Hồ sơ `default` (Zalo bot 1): mọi thứ đi qua `/api/zalo/*` của hermes-mgmt.
  Xem trạng thái không làm thay đổi gì: hermes-mgmt chỉ hỏi `/health` của
  sidecar, không tự bật lại sidecar như bản local của panel.
- Hồ sơ phụ: panel nói chuyện thẳng với sidecar của hồ sơ đó, cổng lấy từ
  `ZALO_PERSONAL_SIDECAR_PORT` trong `.env` của hồ sơ. Cổng phải được đặt rõ và
  khác cổng của default — nếu không, "Ngắt kết nối" của hồ sơ phụ sẽ đăng xuất
  nhầm Zalo bot 1.

Vòng gà-trứng giống bot 1: plugin chỉ tự chạy sidecar khi đã có
`ZALO_PERSONAL_OWNER_UID`, mà UID chỉ có sau khi quét QR. Nên bước QR của hồ
sơ phụ do panel tự bật sidecar (scope systemd riêng `hermes-zalo-sidecar-<hồ sơ>`,
sống độc lập với panel và gateway), dùng mã sidecar của plugin gốc.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import socket
from typing import Annotated

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import Response

from hermes_panel import mgmt, profiles
from hermes_panel.config import Settings
from hermes_panel.deps import get_settings_dep, require_session
from hermes_panel.envfile import read_env
from hermes_panel.models import ApiResponse, OwnerRequest
from hermes_panel.profiles import Profile, get_profile

logger = logging.getLogger(__name__)

router = APIRouter(tags=["tino-zalo"], dependencies=[Depends(require_session)])

SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
ProfileDep = Annotated[Profile, Depends(get_profile)]

SIDECAR_TIMEOUT = 8.0
# Test thay bằng httpx.MockTransport; chạy thật thì để None.
sidecar_transport: httpx.AsyncBaseTransport | None = None


# ─── Sidecar của hồ sơ phụ ───────────────────────────────────────────────


def _slot(settings: Settings, profile: Profile) -> tuple[int | None, str]:
    """(cổng, thư mục phiên) riêng của hồ sơ; cổng None = chưa đặt hoặc trùng default."""
    env = read_env(profile.env_file)
    raw = env.get(profiles.PORT_KEY, "").strip()
    session = env.get(profiles.SESSION_DIR_KEY, "").strip().rstrip("/")
    default_port, _ = profiles.default_zalo_slot(settings)
    if not raw.isdigit() or int(raw) == default_port:
        return None, session
    return int(raw), session


def _not_configured(profile: Profile) -> str:
    return (
        f"Hồ sơ {profile.name} chưa có cổng sidecar Zalo riêng. Đặt "
        f"{profiles.PORT_KEY} (khác 3838) và {profiles.SESSION_DIR_KEY} ở mục "
        "Cấu hình bot Zalo của hồ sơ này."
    )


def _port(settings: Settings, profile: Profile) -> int:
    port, _ = _slot(settings, profile)
    if port is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_not_configured(profile))
    return port


async def _sidecar(port: int, method: str, path: str, **kwargs) -> httpx.Response:
    timeout = kwargs.pop("timeout", SIDECAR_TIMEOUT)
    async with httpx.AsyncClient(timeout=timeout, transport=sidecar_transport) as client:
        return await client.request(method, f"http://127.0.0.1:{port}{path}", **kwargs)


def _unreachable(profile: Profile) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"Sidecar Zalo của hồ sơ {profile.name} chưa sẵn sàng. Bấm Kết nối Zalo rồi thử lại sau vài giây.",
    )


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


async def _ensure_sidecar(settings: Settings, profile: Profile, port: int) -> bool:
    """Bật sidecar cho bước QR của hồ sơ phụ khi chưa có gì nghe cổng của nó."""
    if _port_open(port):
        return True
    _, session = _slot(settings, profile)
    if not session or session == profiles.default_zalo_slot(settings)[1]:
        logger.error("Hồ sơ %s chưa có thư mục phiên Zalo riêng — không bật sidecar", profile.name)
        return False
    server_js = settings.hermes_root / "plugins" / "zalo-personal" / "sidecar" / "server.js"
    if not server_js.exists():
        logger.error("Không tìm thấy sidecar Zalo tại %s", server_js)
        return False

    env = os.environ.copy()
    profile_env = read_env(profile.env_file)
    env.update({profiles.PORT_KEY: str(port), profiles.SESSION_DIR_KEY: session})
    if profile_env.get("ZALO_PERSONAL_PROXY"):
        env["ZALO_PERSONAL_PROXY"] = profile_env["ZALO_PERSONAL_PROXY"]
    env.setdefault("HOME", "/root")

    command = ["node", str(server_js)]
    if shutil.which("systemd-run"):
        command = ["systemd-run", "--scope", "--quiet", "--collect",
                   "--unit", f"hermes-zalo-sidecar-{profile.name}", *command]
    try:
        os.makedirs(session, exist_ok=True)
        log_file = open(os.path.join(session, "sidecar.log"), "ab")
    except OSError:
        log_file = None
    try:
        await asyncio.create_subprocess_exec(
            *command, cwd=str(server_js.parent), env=env,
            stdout=log_file or asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.STDOUT if log_file else asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        logger.error("Không bật được sidecar Zalo của hồ sơ %s: %s", profile.name, exc)
        return False
    finally:
        if log_file is not None:
            log_file.close()
    for _ in range(20):
        if _port_open(port):
            return True
        await asyncio.sleep(0.5)
    return _port_open(port)


def _owner_uid(profile: Profile) -> str:
    return read_env(profile.env_file).get(profiles.OWNER_KEY, "").strip()


def _write(settings: Settings, profile: Profile, values: dict[str, str]) -> list[str]:
    try:
        return profiles.write_owned(settings, profile, values)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


# ─── Endpoint ────────────────────────────────────────────────────────────


@router.get("/api/zalo/status", response_model=ApiResponse)
async def zalo_status(settings: SettingsDep, profile: ProfileDep) -> ApiResponse:
    """status ∈ disconnected | pending | scanned | connected | error."""
    if profile.is_default:
        return ApiResponse(ok=True, data=await mgmt.call(settings, "GET", "/api/zalo/status"))

    owner_set = bool(_owner_uid(profile))
    port, _ = _slot(settings, profile)
    base = {"status": "disconnected", "bot_uid": None, "name": None, "sidecar": False,
            "owner_set": owner_set, "configured": port is not None}
    if port is None:
        return ApiResponse(ok=True, data={**base, "error": _not_configured(profile)})
    try:
        resp = await _sidecar(port, "GET", "/health")
    except httpx.RequestError:
        return ApiResponse(ok=True, data=base)
    if resp.status_code != 200:
        return ApiResponse(ok=True, data={**base, "sidecar": True})
    health = resp.json()
    return ApiResponse(ok=True, data={
        **base, "status": health.get("status", "disconnected"), "bot_uid": health.get("uid"),
        "name": health.get("name"), "error": health.get("error"), "sidecar": True,
    })


@router.post("/api/zalo/connect", response_model=ApiResponse)
async def zalo_connect(settings: SettingsDep, profile: ProfileDep) -> ApiResponse:
    if profile.is_default:
        data = await mgmt.call(settings, "POST", "/api/zalo/connect", timeout=mgmt.SLOW_TIMEOUT)
        return ApiResponse(ok=True, data=data)

    port = _port(settings, profile)
    if not await _ensure_sidecar(settings, profile, port):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Không khởi động được sidecar Zalo của hồ sơ {profile.name}. "
                   "Kiểm tra cổng, thư mục phiên và plugin Zalo.",
        )
    try:
        resp = await _sidecar(port, "POST", "/login/qr")
    except httpx.RequestError:
        raise _unreachable(profile)
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Sidecar lỗi khi bắt đầu đăng nhập QR (HTTP {resp.status_code}).",
        )
    body = resp.json()
    if body.get("status") == "already_connected":
        return ApiResponse(ok=True, data={"status": "connected", "bot_uid": body.get("uid")})
    return ApiResponse(ok=True, data={"status": "pending"})


@router.get("/api/zalo/qr")
async def zalo_qr(settings: SettingsDep, profile: ProfileDep) -> Response:
    """Ảnh QR thô để giao diện dùng làm <img src>."""
    if profile.is_default:
        resp = await mgmt.request(settings, "GET", "/api/zalo/qr")
        if resp.status_code != 200:
            mgmt.unwrap(resp)  # lỗi của hermes-mgmt là JSON {ok, error}: chuyển nguyên thông điệp
    else:
        try:
            resp = await _sidecar(_port(settings, profile), "GET", "/qr.png")
        except httpx.RequestError:
            raise _unreachable(profile)
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Mã QR chưa sẵn sàng, thử lại sau 1-2 giây.",
        )
    return Response(content=resp.content, media_type="image/png",
                    headers={"Cache-Control": "no-store"})


@router.get("/api/zalo/owner", response_model=ApiResponse)
async def zalo_owner(settings: SettingsDep, profile: ProfileDep) -> ApiResponse:
    if profile.is_default:
        return ApiResponse(ok=True, data=await mgmt.call(settings, "GET", "/api/zalo/owner"))
    uid = _owner_uid(profile)
    return ApiResponse(ok=True, data={"owner_uid": uid or None, "owner_set": bool(uid)})


@router.post("/api/zalo/set-owner", response_model=ApiResponse)
async def zalo_set_owner(
    body: OwnerRequest,
    background_tasks: BackgroundTasks,
    settings: SettingsDep,
    profile: ProfileDep,
) -> ApiResponse:
    """Chủ bot = tài khoản Zalo của sếp (khác tài khoản bot vừa quét QR)."""
    uid, phone = body.uid.strip(), body.phone.strip()
    if profile.is_default:
        data = await mgmt.call(
            settings, "POST", "/api/zalo/set-owner", json={"uid": uid, "phone": phone},
            timeout=mgmt.SLOW_TIMEOUT,
        )
        return ApiResponse(ok=True, data=data)

    if not uid and phone:
        try:
            resp = await _sidecar(
                _port(settings, profile), "POST", "/users/by-phones",
                json={"phones": [phone]}, timeout=15.0,
            )
        except httpx.RequestError:
            raise _unreachable(profile)
        if resp.status_code == 503:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Bot Zalo chưa đăng nhập — quét QR trước rồi mới tra số của sếp.",
            )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Không tra được số điện thoại (HTTP {resp.status_code}).",
            )
        users = resp.json().get("users") or []
        if not users or not users[0].get("uid"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy tài khoản Zalo cho số {phone}.",
            )
        uid = str(users[0]["uid"])
    if not uid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần số Zalo của sếp (phone) hoặc uid.",
        )
    # Chỉ ghi chủ bot rồi nạp lại gateway. Bật nền tảng Zalo cho hồ sơ phụ là việc
    # của bước sau, khi bản vá plugin đa hồ sơ đã lên máy.
    if _write(settings, profile, {profiles.OWNER_KEY: uid}):
        background_tasks.add_task(mgmt.restart_gateway, settings)
    return ApiResponse(ok=True, data={"owner_uid": uid, "owner_set": True, "profile": profile.name})


@router.post("/api/zalo/disconnect", response_model=ApiResponse)
async def zalo_disconnect(settings: SettingsDep, profile: ProfileDep) -> ApiResponse:
    if profile.is_default:
        return ApiResponse(ok=True, data=await mgmt.call(settings, "POST", "/api/zalo/disconnect"))
    try:
        resp = await _sidecar(_port(settings, profile), "POST", "/logout")
    except httpx.RequestError:
        raise _unreachable(profile)
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Sidecar lỗi khi đăng xuất (HTTP {resp.status_code}).",
        )
    return ApiResponse(ok=True, data={"status": "disconnected"})
