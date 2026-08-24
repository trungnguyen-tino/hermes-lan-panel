"""Đọc/ghi các tuỳ chọn nâng cao của plugin Zalo.

Tách khỏi `routes/zalo.py` (vốn lo luồng QR + sidecar) vì đây là việc khác hẳn:
chỉ đụng `.env` rồi khởi động lại gateway, không nói chuyện với sidecar.

Chỉ những khoá khai báo trong `zalo_settings.SETTINGS` mới ghi được — xem lý do
ở docstring của module đó.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field

from hermes_panel.config import Settings
from hermes_panel.deps import get_settings_dep, require_session
from hermes_panel.envfile import set_env
from hermes_panel.models import ApiResponse
from hermes_panel.sysctl import ServiceError, restart
from hermes_panel.zalo_settings import BY_KEY, GROUPS, SETTINGS, display, normalize

logger = logging.getLogger(__name__)

router = APIRouter(tags=["zalo-config"], dependencies=[Depends(require_session)])

_GATEWAY = "hermes-gateway"


class ZaloSettingsRequest(BaseModel):
    # Chỉ nhận các khoá có trong allowlist; kiểm ở handler để báo lỗi rõ ràng
    # thay vì để pydantic ném ra thông báo khó hiểu.
    values: dict[str, str] = Field(default_factory=dict)


async def _restart_gateway() -> None:
    """Gateway đọc .env lúc khởi động nên phải nạp lại thì thay đổi mới có hiệu lực."""
    try:
        await restart(_GATEWAY, (_GATEWAY,))
    except ServiceError as exc:
        logger.error("Khởi động lại gateway sau khi đổi cấu hình Zalo thất bại: %s", exc)


@router.get("/api/zalo/settings", response_model=ApiResponse)
async def get_zalo_settings(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    env = settings.merged_env()
    items = [
        {
            "key": s.key,
            "label": s.label,
            "help": s.help,
            "kind": s.kind,
            "group": s.group,
            "placeholder": s.placeholder,
            "value": display(s, env.get(s.key, "").strip()),
        }
        for s in SETTINGS
    ]
    return ApiResponse(ok=True, data={"groups": list(GROUPS), "settings": items})


@router.put("/api/zalo/settings", response_model=ApiResponse)
async def put_zalo_settings(
    body: ZaloSettingsRequest,
    background_tasks: BackgroundTasks,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    if not body.values:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không có tuỳ chọn nào được gửi lên.",
        )

    unknown = sorted(set(body.values) - set(BY_KEY))
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không cho phép sửa khoá: {', '.join(unknown)}",
        )

    # Chuẩn hoá TOÀN BỘ trước khi ghi bất cứ thứ gì: một giá trị sai mà đã ghi
    # được nửa chừng sẽ để lại cấu hình dở dang, khó lần ra vì sao bot đổi nết.
    cleaned: dict[str, str] = {}
    for key, raw in body.values.items():
        try:
            cleaned[key] = normalize(BY_KEY[key], raw)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    for key, value in cleaned.items():
        # Ghi cả hai kho: gateway nạp .env của Hermes, panel đọc kho của mình.
        set_env(settings.hermes_env_file, key, value)
        set_env(settings.env_file, key, value)

    background_tasks.add_task(_restart_gateway)
    return ApiResponse(ok=True, data={"saved": sorted(cleaned), "restarting": _GATEWAY})
