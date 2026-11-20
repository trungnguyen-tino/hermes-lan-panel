"""Hồ sơ (profile) Hermes trên cùng một máy — chế độ `tino-mgmt`.

Hermes chạy một gateway cho nhiều profile: `default` là `HERMES_ROOT` (mặc định
`/root/.hermes`), mỗi profile phụ là một thư mục `HERMES_ROOT/profiles/<tên>`
có `.env` và `config.yaml` riêng. Gateway tự quét lại profile khi `.env` đổi
(log `[MULTIPLEX] Re-scanned profile`).

Profile `default` do `hermes-mgmt` của Tino quản lý; bộ đó chỉ biết đúng một
profile, nên các profile phụ do panel tự đọc/ghi ở đây.

`.env` của profile phụ là bản sao đầy đủ của `.env` gốc (cả khoá provider), nên
panel chỉ cho ghi đúng các khoá khai báo trong `OWNED_KEYS` — ghi bừa vào đó là
đụng tới khoá của người khác.
"""

from __future__ import annotations

import logging
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Query, status

from hermes_panel.config import Settings
from hermes_panel.deps import get_settings_dep
from hermes_panel.envfile import mask_value, read_env, update_env

logger = logging.getLogger(__name__)

DEFAULT = "default"
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_UID_RE = re.compile(r"^[0-9]{1,32}$")

# Giá trị mặc định của plugin Zalo khi .env không đặt (sidecar/server.js,
# media-contract.js) — cũng là của bot Zalo thuộc profile default.
DEFAULT_SIDECAR_PORT = 3838
DEFAULT_SESSION_DIR = "/opt/data/zalo"

PORT_KEY = "ZALO_PERSONAL_SIDECAR_PORT"
SESSION_DIR_KEY = "ZALO_PERSONAL_SESSION_DIR"
OWNER_KEY = "ZALO_PERSONAL_OWNER_UID"
TELEGRAM_TOKEN_KEY = "TELEGRAM_BOT_TOKEN"
TELEGRAM_USERS_KEY = "TELEGRAM_ALLOWED_USERS"


@dataclass(frozen=True)
class OwnedKey:
    key: str
    label: str
    kind: str  # secret | csv | uid | port | path
    group: str  # telegram | zalo
    help: str = ""


OWNED_KEYS: tuple[OwnedKey, ...] = (
    OwnedKey(TELEGRAM_TOKEN_KEY, "Token bot Telegram", "secret", "telegram",
             "Lấy từ @BotFather. Chỉ hiển thị 4 ký tự cuối."),
    OwnedKey(TELEGRAM_USERS_KEY, "Người được nhắn bot Telegram", "csv", "telegram",
             "ID Telegram, cách nhau bởi dấu phẩy. Bỏ trống = không giới hạn."),
    OwnedKey(OWNER_KEY, "Chủ bot Zalo", "uid", "zalo",
             "UID Zalo của chủ bot. Thường đặt bằng nút Lưu chủ bot sau khi quét QR."),
    OwnedKey(PORT_KEY, "Cổng sidecar Zalo", "port", "zalo",
             "Cổng riêng của bot Zalo thuộc hồ sơ này, khác cổng của hồ sơ default (3838)."),
    OwnedKey(SESSION_DIR_KEY, "Thư mục phiên đăng nhập Zalo", "path", "zalo",
             "Thư mục riêng lưu phiên đăng nhập, ví dụ /opt/data/zalo-khach2."),
    OwnedKey("ZALO_PERSONAL_ALLOWED_USERS", "Ai được nhắn bot Zalo", "csv", "zalo",
             "UID Zalo, cách nhau bởi dấu phẩy. Chủ bot luôn được nhắn. Bỏ trống = không giới hạn."),
    OwnedKey("ZALO_PERSONAL_DM_ALLOWED_USERS", "Chỉ nhận tin riêng từ", "csv", "zalo",
             "Hẹp hơn mục trên, chỉ áp cho tin nhắn riêng. Bỏ trống = dùng danh sách bên trên."),
)
OWNED = {k.key: k for k in OWNED_KEYS}


@dataclass(frozen=True)
class Profile:
    name: str
    home: Path

    @property
    def is_default(self) -> bool:
        return self.name == DEFAULT

    @property
    def env_file(self) -> Path:
        return self.home / ".env"


def list_profiles(settings: Settings) -> list[str]:
    """`default` + các thư mục con hợp lệ của HERMES_ROOT/profiles."""
    names = [DEFAULT]
    if not settings.tino_mgmt:
        return names
    try:
        entries = sorted((settings.hermes_root / "profiles").iterdir())
    except OSError:
        return names
    names.extend(
        p.name for p in entries
        if p.is_dir() and _NAME_RE.match(p.name) and p.name != DEFAULT
    )
    return names


def profile_home(settings: Settings, name: str) -> Path:
    return settings.hermes_root if name == DEFAULT else settings.hermes_root / "profiles" / name


def get_profile(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    profile: str = Query(default=DEFAULT, max_length=64),
) -> Profile:
    """Dependency: `?profile=<tên>` — không có trong danh sách thì 404."""
    if profile not in list_profiles(settings):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không có hồ sơ '{profile}' trên máy này.",
        )
    return Profile(profile, profile_home(settings, profile))


def require_secondary(profile: Profile) -> None:
    if profile.is_default:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Hồ sơ default do bộ quản lý của Tino (hermes-mgmt) quản lý, không sửa ở đây.",
        )


def default_zalo_slot(settings: Settings) -> tuple[int, str]:
    """Cổng + thư mục phiên của bot Zalo thuộc default — hồ sơ phụ không được trùng."""
    env = read_env(settings.hermes_root / ".env")
    try:
        port = int(env.get(PORT_KEY, "").strip() or DEFAULT_SIDECAR_PORT)
    except ValueError:
        port = DEFAULT_SIDECAR_PORT
    session = env.get(SESSION_DIR_KEY, "").strip() or DEFAULT_SESSION_DIR
    return port, session.rstrip("/")


def read_owned(profile: Profile) -> dict[str, str]:
    """Giá trị hiện tại của các khoá panel quản lý — khoá bí mật đã che."""
    env = read_env(profile.env_file)
    return {
        item.key: mask_value(item.key, env.get(item.key, "").strip())
        if env.get(item.key, "").strip() else ""
        for item in OWNED_KEYS
    }


def _normalize(settings: Settings, item: OwnedKey, raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    if item.kind == "csv":
        return ",".join(p.strip() for p in value.replace(";", ",").split(",") if p.strip())
    if item.kind == "uid":
        if not _UID_RE.match(value):
            raise ValueError(f"{item.label}: UID Zalo chỉ gồm chữ số.")
        return value
    if item.kind == "port":
        if not value.isdigit() or not 1024 <= int(value) <= 65535:
            raise ValueError(f"{item.label}: phải là số từ 1024 đến 65535.")
        if int(value) == default_zalo_slot(settings)[0]:
            raise ValueError(
                f"{item.label}: {value} đang là cổng của bot Zalo thuộc hồ sơ default. Chọn cổng khác."
            )
        return value
    if item.kind == "path":
        path = value.rstrip("/")
        if not path.startswith("/") or ".." in path.split("/") or "\n" in path:
            raise ValueError(f"{item.label}: phải là đường dẫn tuyệt đối.")
        if path == default_zalo_slot(settings)[1]:
            raise ValueError(
                f"{item.label}: thư mục này đang là của bot Zalo thuộc hồ sơ default. Chọn thư mục khác."
            )
        return path
    if any(c in value for c in "\r\n"):
        raise ValueError(f"{item.label}: không được xuống dòng.")
    return value


def backup_file(path: Path) -> Path | None:
    """Sao lưu `.env`/`config.yaml` trước khi ghi: `<tên>.bak-panel-YYYYmmdd-HHMMSS`, quyền 600."""
    if not path.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = path.with_name(f"{path.name}.bak-panel-{stamp}")
    n = 1
    while target.exists():
        target = path.with_name(f"{path.name}.bak-panel-{stamp}-{n}")
        n += 1
    shutil.copy2(path, target)
    target.chmod(0o600)
    return target


def write_owned(settings: Settings, profile: Profile, values: dict[str, str]) -> list[str]:
    """Kiểm TOÀN BỘ trước, rồi sao lưu và ghi một lần. Giá trị rỗng = xoá khoá.

    Trả về danh sách khoá đã đổi. Lỗi kiểm tra ném ValueError, file không bị đụng.
    """
    require_secondary(profile)
    unknown = sorted(set(values) - set(OWNED))
    if unknown:
        raise ValueError(f"Panel không quản lý khoá: {', '.join(unknown)}")
    updates: dict[str, str | None] = {}
    for key, raw in values.items():
        cleaned = _normalize(settings, OWNED[key], raw)
        updates[key] = cleaned or None
    current = read_env(profile.env_file)
    # Xoá khoá không có, hoặc ghi đúng giá trị đang có = không đổi gì.
    changed = {
        k: v for k, v in updates.items()
        if (k in current if v is None else current.get(k) != v)
    }
    if not changed:
        return []
    backup = backup_file(profile.env_file)
    update_env(profile.env_file, changed)
    logger.info(
        "Hồ sơ %s: đổi %s (sao lưu: %s)", profile.name, ", ".join(sorted(changed)),
        backup.name if backup else "không có file cũ",
    )
    return sorted(changed)
