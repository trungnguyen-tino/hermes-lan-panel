"""FastAPI dependencies: settings injection + session gate."""

from __future__ import annotations

import hmac
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from hermes_panel.auth import SESSION_COOKIE, LoginRateLimiter, verify_session
from hermes_panel.config import Settings, get_settings


def get_settings_dep() -> Settings:
    return get_settings()


@lru_cache(maxsize=1)
def get_rate_limiter() -> LoginRateLimiter:
    return LoginRateLimiter()


def socket_ip(request: Request) -> str:
    """IP của kết nối TCP — không giả mạo được bằng header."""
    return request.client.host if request.client else "unknown"


def client_ip(request: Request) -> str:
    """IP người dùng thật khi đứng sau Nginx Proxy Manager."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return socket_ip(request)


# Reverse proxy (Caddy/NPM) luôn nằm cùng máy với panel.
_TRUSTED_PROXIES = frozenset({"127.0.0.1", "::1"})


def rate_limit_ip(request: Request) -> str:
    """IP dùng để đếm tần suất — tin X-Forwarded-For CHỈ khi qua proxy nội bộ.

    Tin vô điều kiện thì kẻ tấn công đổi header mỗi lần là thoát giới hạn.
    Không tin gì cả thì mọi khách sau proxy dùng chung một hạn mức, một người
    phá là chặn hết — nên phải phân biệt theo nguồn kết nối.
    """
    peer = socket_ip(request)
    if peer not in _TRUSTED_PROXIES:
        return peer
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded or peer


def login_ips(request: Request) -> set[str]:
    """Cả hai IP đều bị tính vào rate limit.

    Chỉ đếm theo X-Forwarded-For thì kẻ tấn công đổi header mỗi lần thử là thoát
    giới hạn; chỉ đếm theo socket thì mọi người sau NPM dùng chung một hạn mức.
    """
    return {client_ip(request), socket_ip(request)}


def bearer_matches(header: str, api_key: str) -> bool:
    """Khoá API gọi từ script/widget, thay cho cookie phiên.

    So sánh theo thời gian hằng số: `==` trên chuỗi thoát sớm ở byte đầu khác
    nhau, đủ để dò dần từng ký tự của khoá.
    """
    if not api_key or not header.startswith("Bearer "):
        return False
    return hmac.compare_digest(header[7:].strip(), api_key)


def require_session(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> str:
    if bearer_matches(request.headers.get("authorization", ""), settings.api_key):
        return "__api_key__"

    username = verify_session(request.cookies.get(SESSION_COOKIE, ""), settings.session_secret)
    if not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Chưa đăng nhập hoặc phiên đã hết hạn.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return username
