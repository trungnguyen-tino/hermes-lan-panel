from __future__ import annotations

import json
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from hermes_panel.auth import hash_password
from hermes_panel.config import BACKEND_TINO, Settings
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


# ─── Chế độ tino-mgmt ────────────────────────────────────────────────────

MGMT_KEY = "mgmt-key-" + "z" * 40
KHACH2_SECRET = "sk-khach2-khoa-rieng-9999"


class FakeService:
    """Giả lập một dịch vụ HTTP (hermes-mgmt hoặc sidecar Zalo) cho httpx.MockTransport.

    routes[(method, path)] = (mã HTTP, JSON) hoặc (mã HTTP, bytes). Mọi request
    được ghi lại để test kiểm đường đi, header và thân request.
    """

    def __init__(self, envelope: bool) -> None:
        self.envelope = envelope
        self.routes: dict[tuple[str, str], tuple[int, object]] = {}
        self.calls: list[dict] = []

    def set(self, method: str, path: str, data: object = None, status: int = 200) -> None:
        self.routes[(method, path)] = (status, data)

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.calls.append({
            "method": request.method, "path": request.url.path, "port": request.url.port,
            "params": dict(request.url.params), "auth": request.headers.get("authorization"),
            "json": body,
        })
        status, data = self.routes.get((request.method, request.url.path), (404, None))
        if isinstance(data, bytes):
            return httpx.Response(status, content=data, headers={"content-type": "image/png"})
        if not self.envelope:
            return httpx.Response(status, json=data if data is not None else {})
        if status >= 400:
            return httpx.Response(status, json={"ok": False, "data": None, "error": data or "Not found"})
        return httpx.Response(status, json={"ok": True, "data": data, "error": None})

    def paths(self) -> list[tuple[str, str]]:
        return [(c["method"], c["path"]) for c in self.calls]


@pytest.fixture
def fake_mgmt(monkeypatch) -> FakeService:
    fake = FakeService(envelope=True)
    monkeypatch.setattr("hermes_panel.mgmt.transport", httpx.MockTransport(fake.handler))
    return fake


@pytest.fixture
def fake_sidecar(monkeypatch) -> FakeService:
    fake = FakeService(envelope=False)
    monkeypatch.setattr(
        "hermes_panel.routes.tino_zalo.sidecar_transport", httpx.MockTransport(fake.handler)
    )
    return fake


@pytest.fixture
def tino_settings(settings, tmp_path) -> Settings:
    """Máy Tino: HERMES_ROOT có profile default + profile phụ `khach2`."""
    root = tmp_path / "root-hermes"
    khach2 = root / "profiles" / "khach2"
    khach2.mkdir(parents=True)
    (root / "profiles" / "khong-phai-thu-muc.txt").write_text("x", encoding="utf-8")
    (root / "profiles" / "Ten Sai").mkdir()
    (root / ".env").write_text("ZALO_PERSONAL_OWNER_UID=1111\n", encoding="utf-8")
    (root / "config.yaml").write_text(
        "model:\n  provider: openai-codex\n  default: gpt-5.6-luna\n", encoding="utf-8"
    )
    env = khach2 / ".env"
    env.write_text(
        "# bản sao .env gốc\n"
        f"OPENAI_API_KEY={KHACH2_SECRET}\n"
        "TELEGRAM_BOT_TOKEN=111111:TOKEN-CU-ABCD\n"
        "ZALO_PERSONAL_SIDECAR_PORT=3839\n"
        "ZALO_PERSONAL_SESSION_DIR=/opt/data/zalo-khach2\n",
        encoding="utf-8",
    )
    env.chmod(0o600)
    (khach2 / "config.yaml").write_text(
        "model:\n  provider: openai-codex\n  default: gpt-5.6-luna\n", encoding="utf-8"
    )
    key_file = tmp_path / "tino-opt-hermes.env"
    key_file.write_text(f"DOMAIN=bot.example.vn\nHERMES_MGMT_API_KEY={MGMT_KEY}\n", encoding="utf-8")
    return replace(
        settings,
        backend=BACKEND_TINO,
        mgmt_url="http://127.0.0.1:9997",
        mgmt_key_file=key_file,
        hermes_root=root,
        hermes_home=root,
    )


@pytest.fixture
def make_client(monkeypatch):
    """Dựng app với một Settings bất kỳ (chế độ, tiền tố…)."""
    opened: list[TestClient] = []

    def factory(current: Settings) -> TestClient:
        monkeypatch.setattr("hermes_panel.main.get_settings", lambda: current)
        app = create_app()
        app.dependency_overrides[get_settings_dep] = lambda: current
        get_rate_limiter.cache_clear()
        test_client = TestClient(app)
        test_client.__enter__()
        opened.append(test_client)
        return test_client

    yield factory
    for test_client in opened:
        test_client.__exit__(None, None, None)


@pytest.fixture
def tino_client(make_client, tino_settings, fake_mgmt):
    test_client = make_client(tino_settings)
    resp = test_client.post("/api/login", json={"username": "admin", "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return test_client
