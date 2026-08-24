"""Điều khiển bot Zalo lúc đang chạy: nhóm, chế độ từng chat, kết bạn, log.

Khác `routes/zalo.py` (lo đăng nhập QR + vòng đời sidecar) và `routes/zalo_config.py`
(lo `.env` + khởi động lại gateway): ở đây là các thao tác tức thời, không phải
khởi động lại gì cả.

Gọi helper qua module `zalo_routes.<tên>` thay vì import thẳng tên: test đang
monkeypatch `hermes_panel.routes.zalo._session_dir`, import theo giá trị sẽ giữ
bản gốc và bỏ qua bản vá.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status

from hermes_panel.config import Settings
from hermes_panel.deps import get_settings_dep, require_session
from hermes_panel.models import ApiResponse, ChatModeRequest, FriendRequest
from hermes_panel.routes import zalo as zalo_routes

logger = logging.getLogger(__name__)

router = APIRouter(tags=["zalo-runtime"], dependencies=[Depends(require_session)])

# Bản sao của _VALID_CHAT_MODES trong adapter.py của plugin. Panel kiểm trước
# để báo lỗi tử tế thay vì ghi một mode lạ mà adapter lặng lẽ bỏ qua.
VALID_CHAT_MODES = ("default", "active", "mention_only", "listen_only", "mute", "sales_active")


def _chat_settings_path(settings: Settings) -> Path:
    """adapter đọc file này ở MỖI tin nhắn → ghi vào là có hiệu lực ngay."""
    return zalo_routes._session_dir(settings) / "chat_settings.json"


def _read_chat_settings(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


async def _call_sidecar(settings: Settings, path: str, payload: dict, timeout: float = 20.0):
    try:
        return await zalo_routes._sidecar(settings, "POST", path, json=payload, timeout=timeout)
    except httpx.RequestError:
        raise zalo_routes._unreachable()


@router.get("/api/zalo/chat-modes", response_model=ApiResponse)
async def list_chat_modes(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    data = _read_chat_settings(_chat_settings_path(settings))
    modes = {
        chat_id: (rec or {}).get("mode", "default")
        for chat_id, rec in data.items()
        if isinstance(rec, dict)
    }
    return ApiResponse(ok=True, data={"chat_modes": modes, "valid_modes": list(VALID_CHAT_MODES)})


@router.post("/api/zalo/chat-mode", response_model=ApiResponse)
async def set_chat_mode(
    body: ChatModeRequest,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    """active = trả lời mọi tin trong chat đó · mention_only = chỉ khi được tag
    · listen_only = chỉ đọc · mute = bỏ qua hẳn."""
    mode = body.mode.strip().lower()
    if mode not in VALID_CHAT_MODES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Chế độ không hợp lệ. Chọn một trong: {', '.join(VALID_CHAT_MODES)}.",
        )

    path = _chat_settings_path(settings)
    data = _read_chat_settings(path)
    record = data.get(body.chat_id)
    if not isinstance(record, dict):
        record = {}
    record["mode"] = mode
    data[body.chat_id] = record

    # Ghi qua file tạm rồi đổi tên: adapter đọc file này liên tục, ghi đè trực
    # tiếp có lúc nó đọc trúng file mới nửa chừng và mất toàn bộ cấu hình chat.
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    logger.info("Đổi chế độ chat Zalo %s -> %s", body.chat_id, mode)
    return ApiResponse(ok=True, data={"chat_id": body.chat_id, "mode": mode})


@router.get("/api/zalo/groups", response_model=ApiResponse)
async def list_groups(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    """Nhóm bot đang tham gia — để chọn nhóm rồi đặt chế độ cho đúng nhóm đó."""
    resp = await _call_sidecar(settings, "/api/call", {"method": "getAllGroups", "args": []})
    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Sidecar không lấy được danh sách nhóm (HTTP {resp.status_code}).",
        )

    grid_ver = (resp.json().get("result") or {}).get("gridVerMap") or {}
    group_ids = [str(g).split("_")[0] for g in grid_ver]
    if not group_ids:
        return ApiResponse(ok=True, data={"count": 0, "groups": []})

    # getGroupInfo nhận cả mảng id một lần → tên + sĩ số. Hỏng thì vẫn trả về
    # danh sách id, còn hơn không trả gì.
    info_map: dict = {}
    try:
        detail = await _call_sidecar(
            settings, "/api/call", {"method": "getGroupInfo", "args": [group_ids]}, timeout=30.0
        )
        if detail.status_code == 200:
            info_map = (detail.json().get("result") or {}).get("gridInfoMap") or {}
    except HTTPException:
        logger.warning("Không lấy được chi tiết nhóm Zalo — chỉ trả về id")

    groups = [
        {
            "group_id": gid,
            "name": (info_map.get(gid) or {}).get("name")
            or (info_map.get(gid) or {}).get("groupName")
            or "",
            "total_member": (info_map.get(gid) or {}).get("totalMember"),
        }
        for gid in group_ids
    ]
    return ApiResponse(ok=True, data={"count": len(groups), "groups": groups})


@router.post("/api/zalo/friend-request", response_model=ApiResponse)
async def send_friend_request(
    body: FriendRequest,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    """Bot chủ động kết bạn — kết bạn xong mới nhắn riêng được."""
    uid = body.uid.strip()
    phone = body.phone.strip()
    message = body.message.strip() or "Xin chào, kết bạn với mình nhé!"

    if not uid and phone:
        lookup = await _call_sidecar(settings, "/users/by-phones", {"phones": [phone]}, timeout=15.0)
        users = (lookup.json().get("users") or []) if lookup.status_code == 200 else []
        if not users or not users[0].get("uid"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy tài khoản Zalo cho số {phone}.",
            )
        uid = str(users[0]["uid"])

    if not uid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cần số điện thoại hoặc uid của người muốn kết bạn.",
        )

    resp = await _call_sidecar(settings, "/friend/request", {"uid": uid, "msg": message})
    if resp.status_code != 200:
        try:
            reason = str(resp.json().get("error") or "")[:200]
        except ValueError:
            reason = resp.text[:200]
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Gửi lời mời thất bại: {reason or f'HTTP {resp.status_code}'}",
        )
    return ApiResponse(ok=True, data={"uid": uid, "message": message})


@router.get("/api/zalo/logs", response_model=ApiResponse)
async def zalo_logs(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    lines: int = Query(default=200, ge=10, le=1000),
) -> ApiResponse:
    """Chỉ những dòng log liên quan Zalo, lọc từ log của Hermes.

    Trang Nhật ký đọc journalctl theo service; ở đây lọc theo nội dung nên tìm
    sự cố Zalo nhanh hơn nhiều so với đọc cả log gateway.
    """
    collected: list[str] = []
    for name in ("agent.log", "gateway.log"):
        path = settings.hermes_home / "logs" / name
        try:
            with open(path, "rb") as handle:
                handle.seek(0, 2)
                size = handle.tell()
                # Chỉ đọc 1MB cuối: log gateway có thể lên hàng trăm MB.
                handle.seek(max(0, size - 1024 * 1024))
                text = handle.read().decode("utf-8", errors="replace")
        except OSError:
            continue
        collected.extend(
            f"[{name}] {line}" for line in text.splitlines() if "zalo" in line.lower()
        )
    return ApiResponse(ok=True, data={"lines": collected[-lines:], "count": len(collected[-lines:])})
