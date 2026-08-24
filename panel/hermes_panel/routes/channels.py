"""Bật/tắt các kênh chat khác ngoài Zalo (Telegram, Discord, Slack, Signal).

Ghi thẳng vào cả hai kho `.env` thay vì gọi `hermes config set`: CLI chỉ đưa
những khoá nó *biết* vào `.env`, còn khoá lạ như `TELEGRAM_ALLOWED_USERS` bị nó
đẩy sang `config.yaml` — nơi gateway không đọc bằng `os.getenv`, nên cấu hình
trông như đã lưu mà thực tế không có tác dụng.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from hermes_panel.config import Settings
from hermes_panel.deps import get_settings_dep, require_session
from hermes_panel.envfile import delete_env, mask_value, set_env
from hermes_panel.models import ApiResponse, ChannelRequest
from hermes_panel.sysctl import ServiceError, restart

logger = logging.getLogger(__name__)

router = APIRouter(tags=["channels"], dependencies=[Depends(require_session)])

_GATEWAY = "hermes-gateway"

# slug -> khoá chính (có giá trị = kênh đang bật) + các khoá phụ đi kèm.
CHANNELS: dict[str, dict] = {
    "telegram": {
        "label": "Telegram",
        "primary": "TELEGRAM_BOT_TOKEN",
        "extras": ("TELEGRAM_ALLOWED_USERS", "TELEGRAM_HOME_CHANNEL"),
        "hint": "Lấy token từ @BotFather trên Telegram.",
    },
    "discord": {
        "label": "Discord",
        "primary": "DISCORD_BOT_TOKEN",
        "extras": (),
        "hint": "Tạo bot ở Discord Developer Portal rồi lấy Bot Token.",
    },
    "slack": {
        "label": "Slack",
        "primary": "SLACK_BOT_TOKEN",
        "extras": ("SLACK_APP_TOKEN",),
        "hint": "Cần cả Bot Token (xoxb-) và App Token (xapp-).",
    },
    "signal": {
        "label": "Signal",
        "primary": "SIGNAL_ACCOUNT",
        "extras": (),
        "hint": "Số điện thoại đã đăng ký signal-cli trên máy này.",
    },
}

ALL_KEYS = {c["primary"] for c in CHANNELS.values()} | {
    key for c in CHANNELS.values() for key in c["extras"]
}


def _config(channel: str) -> dict:
    cfg = CHANNELS.get(channel)
    if not cfg:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không có kênh '{channel}'. Hợp lệ: {', '.join(sorted(CHANNELS))}.",
        )
    return cfg


async def _restart_gateway() -> None:
    try:
        await restart(_GATEWAY, (_GATEWAY,))
    except ServiceError as exc:
        logger.error("Khởi động lại gateway sau khi đổi kênh thất bại: %s", exc)


def _write_both(settings: Settings, key: str, value: str) -> None:
    """Gateway đọc kho của systemd, chat UI đọc kho của Hermes — phải khớp nhau."""
    set_env(settings.hermes_env_file, key, value)
    set_env(settings.env_file, key, value)


def _delete_both(settings: Settings, key: str) -> bool:
    found_hermes = delete_env(settings.hermes_env_file, key)
    found_panel = delete_env(settings.env_file, key)
    return found_hermes or found_panel


@router.get("/api/channels", response_model=ApiResponse)
async def list_channels(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    env = settings.merged_env()
    channels = []
    for slug, cfg in CHANNELS.items():
        value = env.get(cfg["primary"], "").strip()
        channels.append(
            {
                "channel": slug,
                "label": cfg["label"],
                "hint": cfg["hint"],
                "enabled": bool(value),
                "env_var": cfg["primary"],
                # Token không bao giờ trả về nguyên văn, kể cả cho người đã đăng nhập.
                "value": mask_value(cfg["primary"], value) if value else "",
                "extras": {key: env.get(key, "") for key in cfg["extras"]},
            }
        )
    return ApiResponse(ok=True, data={"channels": channels})


@router.put("/api/channels/{channel}", response_model=ApiResponse)
async def set_channel(
    channel: str,
    body: ChannelRequest,
    background_tasks: BackgroundTasks,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    cfg = _config(channel)
    if not body.token.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cần {cfg['primary']} để bật kênh {cfg['label']}.",
        )

    unknown = sorted({k.upper() for k in body.extras} - ALL_KEYS)
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Không cho phép ghi khoá: {', '.join(unknown)}",
        )

    _write_both(settings, cfg["primary"], body.token.strip())
    for key, value in body.extras.items():
        key = key.upper()
        # Khoá rỗng phải XOÁ chứ không ghi chuỗi rỗng: gateway coi "không có
        # khoá" là không giới hạn, còn khoá rỗng có thể thành danh sách rỗng =
        # chặn tất cả. Hai thứ trái ngược nhau.
        if value.strip():
            _write_both(settings, key, value.strip())
        else:
            _delete_both(settings, key)

    background_tasks.add_task(_restart_gateway)
    return ApiResponse(ok=True, data={"channel": channel, "enabled": True})


@router.delete("/api/channels/{channel}", response_model=ApiResponse)
async def delete_channel(
    channel: str,
    background_tasks: BackgroundTasks,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    cfg = _config(channel)
    removed = [key for key in (cfg["primary"], *cfg["extras"]) if _delete_both(settings, key)]
    if removed:
        background_tasks.add_task(_restart_gateway)
    return ApiResponse(ok=True, data={"channel": channel, "removed": removed})
