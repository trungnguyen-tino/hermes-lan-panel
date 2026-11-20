"""Panel settings — resolved from /opt/hermes/.env + process environment.

systemd injects the same file via EnvironmentFile=, but we re-read it on every
Settings build so values edited by the panel itself (owner uid, API keys) are
visible without restarting the service.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from hermes_panel.envfile import read_env

logger = logging.getLogger(__name__)

DEFAULT_ENV_FILE = "/opt/hermes/.env"

# PANEL_BACKEND: "local" = panel tự điều khiển systemd/.env (chế độ lan và vps);
# "tino-mgmt" = máy do Tino cài sẵn bộ quản lý hermes-mgmt, panel gọi qua nó.
BACKEND_LOCAL = "local"
BACKEND_TINO = "tino-mgmt"
# Giá trị này được chèn vào <base href> của trang — chỉ nhận ký tự an toàn.
_BASE_PATH_RE = re.compile(r"^(/[A-Za-z0-9._-]+)+$")

# systemctl actions are only ever run against this allowlist.
ALLOWED_SERVICES = ("hermes-gateway", "hermes-dashboard", "hermes-panel", "hermes.target")


@dataclass(frozen=True)
class Settings:
    env_file: Path
    hermes_home: Path
    hermes_bin: Path
    zalo_plugin_dir: Path
    panel_port: int
    dashboard_port: int
    chat_url: str
    admin_user: str
    password_hash: str
    session_secret: str
    api_key: str = ""
    widget_admin_key: str = ""
    widget_public_key: str = ""
    widget_admin_toolsets: str = ""
    widget_guest_toolsets: str = "rag"
    widget_origins: tuple[str, ...] = ()
    session_ttl: int = 7 * 86400
    base_path: str = ""
    backend: str = BACKEND_LOCAL
    mgmt_url: str = "http://127.0.0.1:9997"
    mgmt_key_file: Path = Path(DEFAULT_ENV_FILE)
    hermes_root: Path = Path("/root/.hermes")

    @property
    def tino_mgmt(self) -> bool:
        return self.backend == BACKEND_TINO

    @property
    def hermes_env_file(self) -> Path:
        """Hermes' own .env — where provider API keys must also land."""
        return self.hermes_home / ".env"

    def merged_env(self) -> dict[str, str]:
        """Both env stores merged; Hermes' own store wins on conflict."""
        merged = read_env(self.env_file)
        merged.update(read_env(self.hermes_env_file))
        return merged


def _value(env: dict[str, str], key: str, default: str = "") -> str:
    """Process env wins (systemd injected it), then the file, then default."""
    return os.environ.get(key) or env.get(key, "") or default


def normalize_base_path(raw: str) -> str:
    """Chuẩn hoá tiền tố: `/panel/` thành `/panel`; rỗng hoặc `/` thành "" (gốc domain)."""
    trimmed = (raw or "").strip().strip("/")
    if not trimmed:
        return ""
    candidate = "/" + trimmed
    if not _BASE_PATH_RE.match(candidate):
        logger.warning("PANEL_BASE_PATH không hợp lệ (%r) — dùng gốc domain", raw)
        return ""
    return candidate


def build_settings(env_file: str | None = None) -> Settings:
    path = Path(env_file or os.environ.get("HERMES_PANEL_ENV_FILE") or DEFAULT_ENV_FILE)
    env = read_env(path)
    hermes_home = Path(_value(env, "HERMES_HOME", "/root/.hermes"))
    try:
        panel_port = int(_value(env, "HERMES_PANEL_PORT", "8088"))
    except ValueError:
        panel_port = 8088
    try:
        dashboard_port = int(_value(env, "HERMES_DASHBOARD_PORT", "9119"))
    except ValueError:
        dashboard_port = 9119
    return Settings(
        env_file=path,
        hermes_home=hermes_home,
        hermes_bin=Path(_value(env, "HERMES_BIN", "/usr/local/bin/hermes")),
        zalo_plugin_dir=hermes_home / "plugins" / "zalo-personal",
        panel_port=panel_port,
        dashboard_port=dashboard_port,
        chat_url=_value(env, "HERMES_CHAT_URL"),
        admin_user=_value(env, "HERMES_PANEL_USER", "admin"),
        password_hash=_value(env, "HERMES_PANEL_PASSWORD_HASH"),
        session_secret=_value(env, "HERMES_PANEL_SESSION_SECRET"),
        api_key=_value(env, "HERMES_PANEL_API_KEY"),
        widget_admin_key=_value(env, "HERMES_WIDGET_ADMIN_KEY"),
        widget_public_key=_value(env, "HERMES_WIDGET_PUBLIC_KEY"),
        widget_admin_toolsets=_value(env, "HERMES_WIDGET_ADMIN_TOOLSETS"),
        widget_guest_toolsets=_value(env, "HERMES_WIDGET_GUEST_TOOLSETS", "rag"),
        widget_origins=tuple(
            o.strip() for o in _value(env, "HERMES_WIDGET_ORIGINS").split(",") if o.strip()
        ),
        base_path=normalize_base_path(_value(env, "PANEL_BASE_PATH")),
        backend=BACKEND_TINO if _value(env, "PANEL_BACKEND") == BACKEND_TINO else BACKEND_LOCAL,
        mgmt_url=_value(env, "MGMT_URL", "http://127.0.0.1:9997"),
        mgmt_key_file=Path(_value(env, "MGMT_KEY_FILE", DEFAULT_ENV_FILE)),
        hermes_root=Path(_value(env, "HERMES_ROOT", str(hermes_home))),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return build_settings()
