"""API chat cho widget nhúng ở site ngoài.

Đây là endpoint DUY NHẤT của panel không yêu cầu đăng nhập bằng cookie hay khoá
quản trị — nên nó có hàng rào riêng: khoá theo tầng, giới hạn tần suất theo IP,
giới hạn độ dài câu hỏi, và bộ tool bị khoá cứng ở tầng khách.

Khoá của tầng khách nằm lộ thiên trong JavaScript của trang web, coi như ai cũng
biết. Vì vậy nó KHÔNG được dùng chung với `HERMES_PANEL_API_KEY`: lộ khoá widget
chỉ mất quyền chat, không mất quyền quản trị máy.
"""

from __future__ import annotations

import hmac
import logging
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from hermes_panel.chat_service import (
    Busy,
    ChatError,
    RateLimiter,
    Tier,
    admin_tier,
    guest_tier,
    run_guarded,
)
from hermes_panel.config import Settings
from hermes_panel.deps import get_settings_dep, rate_limit_ip
from hermes_panel.models import ApiResponse, ChatRequest

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])


@lru_cache(maxsize=1)
def get_chat_limiter() -> RateLimiter:
    return RateLimiter()


def _token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    return header[7:].strip() if header.startswith("Bearer ") else ""


def resolve_tier(token: str, settings: Settings) -> Tier | None:
    """Khoá nào quyết định tầng nấy. So sánh theo thời gian hằng số.

    Kiểm tầng admin trước để khi hai khoá lỡ trùng nhau thì phần quyền cao hơn
    thắng — nhưng cấu hình như vậy là sai, installer luôn sinh hai khoá khác nhau.
    """
    if not token:
        return None
    admin_key = settings.widget_admin_key
    if admin_key and hmac.compare_digest(token, admin_key):
        return admin_tier(settings.widget_admin_toolsets)
    guest_key = settings.widget_public_key
    if guest_key and hmac.compare_digest(token, guest_key):
        return guest_tier(settings.widget_guest_toolsets)
    return None


@router.post("/api/chat", response_model=ApiResponse)
async def chat(
    body: ChatRequest,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    tier = resolve_tier(_token(request), settings)
    if tier is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Thiếu hoặc sai khoá widget.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    message = body.message.strip()
    if not message:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Câu hỏi đang trống."
        )
    if len(message) > tier.max_chars:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Câu hỏi quá dài (tối đa {tier.max_chars} ký tự).",
        )

    # X-Forwarded-For chỉ được tin khi request đến từ proxy nội bộ — xem
    # deps.rate_limit_ip. Tin bừa thì đổi header là thoát; không tin gì thì mọi
    # khách sau Caddy chung một hạn mức, một người phá là chặn cả làng.
    limiter = get_chat_limiter()
    key = f"{tier.name}:{rate_limit_ip(request)}"
    if not limiter.allow(key, tier.per_minute):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Bạn hỏi hơi nhanh, chờ một chút rồi thử lại nhé.",
            headers={"Retry-After": str(limiter.retry_after(key))},
        )

    try:
        answer = await run_guarded(settings.hermes_bin, settings.hermes_home, message, tier)
    except Busy as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
            headers={"Retry-After": "15"},
        )
    except ChatError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))

    return ApiResponse(ok=True, data={"answer": answer, "tier": tier.name})
