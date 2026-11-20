"""Client gọi bộ quản lý của Tino (`hermes-mgmt`) — chỉ dùng ở chế độ `tino-mgmt`.

Trên máy Tino cài sẵn, `hermes-mgmt` (FastAPI, `127.0.0.1:9997`) đã làm phần
lớn việc vận hành cho profile `default`. Panel gọi nó thay vì tự làm lại.

Xác thực của hermes-mgmt (đọc từ mã nguồn `hermes_mgmt/deps.py` + `config.py`):
header `Authorization: Bearer <HERMES_MGMT_API_KEY>`; khoá nằm trong
`/opt/hermes/.env` (systemd nạp vào hermes-mgmt bằng `EnvironmentFile=`).
Panel đọc khoá ở phía server mỗi lần gọi, không lưu lại, không bao giờ đưa
xuống trình duyệt và không ghi vào log hay thông báo lỗi.

Mọi phản hồi của hermes-mgmt là `{ok, data, error}` giống panel, nên lỗi của nó
được chuyển nguyên thông điệp lên giao diện; lỗi kết nối thì panel tự viết thông
điệp rõ ràng.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import httpx

from hermes_panel.config import Settings
from hermes_panel.envfile import read_env

logger = logging.getLogger(__name__)

KEY_VAR = "HERMES_MGMT_API_KEY"
DEFAULT_TIMEOUT = 10.0
# Các thao tác chạy systemctl hoặc chờ sidecar Zalo / hermes CLI lâu hơn nhiều.
SLOW_TIMEOUT = 90.0

# Test thay bằng httpx.MockTransport; chạy thật thì để None.
transport: httpx.AsyncBaseTransport | None = None


class MgmtError(Exception):
    """Lỗi đã dịch sẵn sang tiếng Việt, kèm mã HTTP panel sẽ trả về."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def read_key(path: Path) -> str:
    """Khoá lấy từ file dạng KEY=VALUE (`/opt/hermes/.env`) hoặc file chỉ chứa khoá."""
    try:
        env = read_env(path)
        lines = [
            ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ] if path.exists() else []
    except OSError:
        env, lines = {}, []
    key = env.get(KEY_VAR, "").strip()
    if not key and len(lines) == 1 and "=" not in lines[0]:
        key = lines[0]
    if not key:
        raise MgmtError(
            503,
            f"Panel chưa đọc được khoá của hermes-mgmt trong {path} (biến {KEY_VAR}). "
            "Kiểm tra MGMT_KEY_FILE.",
        )
    return key


async def request(
    settings: Settings,
    method: str,
    path: str,
    *,
    params: dict | None = None,
    json: Any = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> httpx.Response:
    """Gọi hermes-mgmt, trả về phản hồi thô (dùng cho ảnh QR)."""
    key = read_key(settings.mgmt_key_file)
    url = settings.mgmt_url.rstrip("/") + path
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            resp = await client.request(
                method, url, params=params, json=json,
                headers={"Authorization": f"Bearer {key}"},
            )
    except httpx.TimeoutException:
        logger.warning("hermes-mgmt quá thời gian chờ: %s %s", method, path)
        raise MgmtError(504, "Bộ quản lý của Tino (hermes-mgmt) không trả lời kịp. Thử lại sau.")
    except httpx.RequestError as exc:
        logger.warning("Không gọi được hermes-mgmt %s %s: %s", method, path, type(exc).__name__)
        raise MgmtError(
            502,
            f"Không kết nối được bộ quản lý của Tino (hermes-mgmt) tại {settings.mgmt_url}.",
        )
    if resp.status_code in (401, 403):
        raise MgmtError(502, "hermes-mgmt từ chối khoá của panel. Kiểm tra MGMT_KEY_FILE.")
    return resp


async def call(
    settings: Settings,
    method: str,
    path: str,
    *,
    params: dict | None = None,
    json: Any = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> Any:
    """Gọi hermes-mgmt và trả về `data`; lỗi thành MgmtError."""
    resp = await request(settings, method, path, params=params, json=json, timeout=timeout)
    return unwrap(resp)


def unwrap(resp: httpx.Response) -> Any:
    """`data` của phong bì {ok, data, error}; phản hồi lỗi thành MgmtError."""
    try:
        payload = resp.json()
    except ValueError:
        payload = None
    if resp.status_code >= 400 or not isinstance(payload, dict) or payload.get("ok") is False:
        message = payload.get("error") if isinstance(payload, dict) else None
        # 4xx là lỗi của yêu cầu (giữ nguyên mã); 5xx là lỗi phía hermes-mgmt.
        code = resp.status_code if 400 <= resp.status_code < 500 else 502
        raise MgmtError(code, message or f"hermes-mgmt báo lỗi (HTTP {resp.status_code}).")
    return payload.get("data")


async def restart_gateway(settings: Settings) -> None:
    """Chạy nền sau khi đổi cấu hình: hermes-mgmt khởi động lại gateway + dashboard."""
    try:
        await call(settings, "POST", "/api/restart", timeout=SLOW_TIMEOUT)
    except MgmtError as exc:
        logger.error("Khởi động lại gateway qua hermes-mgmt thất bại: %s", exc.message)
