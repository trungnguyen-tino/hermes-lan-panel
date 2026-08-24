from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from hermes_panel.auth import hash_password
from hermes_panel.config import Settings
from hermes_panel.deps import get_rate_limiter, get_settings_dep
from hermes_panel.main import create_app

PASSWORD = "matkhau-test"
API_KEY = "k" * 64
WIDGET_ADMIN_KEY = "a" * 64
WIDGET_PUBLIC_KEY = "p" * 64
WIDGET_ORIGIN = "https://vina.nz"
# Cổng sidecar cố tình không dùng để test "sidecar không chạy" luôn tất định.
UNUSED_SIDECAR_PORT = 39999


@pytest.fixture
def password() -> str:
    return PASSWORD


@pytest.fixture
def settings(tmp_path) -> Settings:
    home = tmp_path / "hermes"
    home.mkdir()
    env_file = tmp_path / "opt-hermes.env"
    env_file.write_text(
        f"HERMES_HOME={home}\nZALO_PERSONAL_SIDECAR_PORT={UNUSED_SIDECAR_PORT}\n",
        encoding="utf-8",
    )
    return Settings(
        env_file=env_file,
        hermes_home=home,
        hermes_bin=tmp_path / "bin" / "hermes",
        zalo_plugin_dir=home / "plugins" / "zalo-personal",
        panel_port=8088,
        dashboard_port=9119,
        chat_url="",
        admin_user="admin",
        password_hash=hash_password(PASSWORD),
        session_secret="s" * 32,
        api_key=API_KEY,
        widget_admin_key=WIDGET_ADMIN_KEY,
        widget_public_key=WIDGET_PUBLIC_KEY,
        widget_origins=(WIDGET_ORIGIN,),
    )


@pytest.fixture
def client(settings, monkeypatch):
    # Middleware CORS đọc settings toàn cục (không qua dependency), nên phải vá
    # riêng — nếu không nó sẽ đọc /opt/hermes/.env của máy thật.
    monkeypatch.setattr("hermes_panel.main.get_settings", lambda: settings)
    app = create_app()
    app.dependency_overrides[get_settings_dep] = lambda: settings
    get_rate_limiter.cache_clear()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_client(client):
    resp = client.post("/api/login", json={"username": "admin", "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return client


@pytest.fixture
def no_restart(monkeypatch):
    """Chặn systemctl thật trong test — chỉ đếm số lần gọi."""
    calls: list[str] = []

    async def fake_restart(service, allowed):
        calls.append(service)

    for module in ("model", "codex", "zalo_config", "channels"):
        monkeypatch.setattr(f"hermes_panel.routes.{module}.restart", fake_restart)
    return calls
