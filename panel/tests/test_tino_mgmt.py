"""Chế độ tino-mgmt, hồ sơ default: mọi việc đi qua hermes-mgmt (đã giả lập)."""

from __future__ import annotations

from dataclasses import replace

import httpx
import pytest

from hermes_panel.envfile import read_env
from tests.conftest import MGMT_KEY

PNG = b"\x89PNG\r\n\x1a\nqr-bot-1"
AUTH = f"Bearer {MGMT_KEY}"


@pytest.fixture
def mgmt_ready(fake_mgmt):
    """Dữ liệu mẫu theo đúng dạng hermes-mgmt trả về (đọc từ mã nguồn của nó)."""
    fake_mgmt.set("GET", "/api/info", {
        "domain": "bot.example.vn", "ip": "103.0.0.1", "hermes_version": "Hermes Agent v0.21.0",
        "mgmt_version": "1.0", "dashboard_url": "https://bot.example.vn/?token=TOKEN-CONG-DASHBOARD",
        "auth_token": "TOKEN-CONG-DASHBOARD",
    })
    fake_mgmt.set("GET", "/api/status", {"services": [
        {"name": "hermes-gateway", "active": True, "sub_state": "running", "since": ""},
        {"name": "hermes-dashboard", "active": False, "sub_state": "failed", "since": ""},
        {"name": "caddy", "active": False, "sub_state": "dead", "since": ""},
    ]})
    fake_mgmt.set("GET", "/api/system", {
        "cpu_percent": 3.0, "memory": {"total": 2000, "available": 500, "used": 1500, "percent": 75.0},
        "disk": {"total": 100, "used": 40, "free": 60, "percent": 40.0},
        "uptime_seconds": 3600.0, "load_avg": [0.5, 0.4, 0.3],
    })
    fake_mgmt.set("GET", "/api/zalo/status", {
        "status": "connected", "bot_uid": "999", "name": "Bot 1", "sidecar": True, "owner_set": True,
    })
    fake_mgmt.set("GET", "/api/zalo/owner", {"owner_uid": "1111", "owner_set": True})
    fake_mgmt.set("GET", "/api/zalo/qr", PNG)
    fake_mgmt.set("GET", "/api/codex/auth/status", {"status": "connected", "model_set": True, "active": True})
    fake_mgmt.set("GET", "/api/config", {"model": {"provider": "openai-codex", "default": "gpt-5.6-luna"}})
    fake_mgmt.set("GET", "/api/channels", [
        {"channel": "telegram", "enabled": True, "env_var": "TELEGRAM_BOT_TOKEN", "value": "sk-****WXYZ"},
        {"channel": "discord", "enabled": False, "env_var": "DISCORD_BOT_TOKEN", "value": ""},
    ])
    fake_mgmt.set("GET", "/api/env", {
        "TELEGRAM_BOT_TOKEN": "sk-****WXYZ", "TELEGRAM_ALLOWED_USERS": "5,6",
        "SLACK_APP_TOKEN": "sk-****APPT", "GEMINI_API_KEY": "sk-****GEMI",
    })
    fake_mgmt.set("GET", "/api/providers", [
        {"file": "openai-codex.json", "config": {
            "provider": "openai-codex", "display_name": "ChatGPT", "auth_mode": "oauth",
            "models": ["gpt-5.6-sol", "gpt-5.6-luna"], "default_model": "gpt-5.6-luna"}},
        {"file": "google.json", "config": {
            "provider": "google", "display_name": "Google Gemini", "env_var": "GEMINI_API_KEY",
            "models": ["google/gemini-3.5-flash"], "default_model": "google/gemini-3.5-flash"}},
    ])
    fake_mgmt.set("GET", "/api/logs", {"service": "hermes-gateway", "lines": "dòng 1\ndòng 2\n"})
    for path in ("/api/restart", "/api/start", "/api/stop"):
        fake_mgmt.set("POST", path, {"hermes-gateway": "ok", "hermes-dashboard": "ok"})
    return fake_mgmt


GET_ENDPOINTS = [
    "/api/info", "/api/status", "/api/zalo/status", "/api/zalo/owner", "/api/codex/status",
    "/api/channels", "/api/providers", "/api/model", "/api/logs", "/api/profiles",
]


def test_can_dang_nhap(make_client, tino_settings, fake_mgmt):
    anonymous = make_client(tino_settings)
    for path in GET_ENDPOINTS:
        assert anonymous.get(path).status_code == 401, path
    assert fake_mgmt.calls == []


def test_moi_lenh_goi_mgmt_deu_kem_khoa(tino_client, mgmt_ready):
    for path in GET_ENDPOINTS:
        assert tino_client.get(path).status_code == 200, path
    assert mgmt_ready.calls
    assert all(call["auth"] == AUTH for call in mgmt_ready.calls)


def test_khoa_mgmt_khong_bao_gio_xuong_trinh_duyet(tino_client, mgmt_ready):
    bodies = [tino_client.get(path).text for path in GET_ENDPOINTS]
    bodies.append(tino_client.get("/").text)
    for body in bodies:
        assert MGMT_KEY not in body
        assert "TOKEN-CONG-DASHBOARD" not in body  # token cổng dashboard Hermes cũng không


def test_info_bo_token_dashboard(tino_client, mgmt_ready):
    data = tino_client.get("/api/info").json()["data"]
    assert data["chat_url"] == "https://bot.example.vn/"
    assert data["hostname"] == "bot.example.vn"
    assert "auth_token" not in data and "dashboard_url" not in data


def test_status_doi_sang_dang_cua_panel(tino_client, mgmt_ready):
    data = tino_client.get("/api/status").json()["data"]
    assert data["services"] == [
        {"name": "hermes-gateway", "state": "active", "controllable": True},
        {"name": "hermes-dashboard", "state": "failed", "controllable": False},
        {"name": "caddy", "state": "inactive", "controllable": False},
    ]
    assert data["host"]["memory"] == {"total": 2000, "available": 500, "percent": 75.0}
    assert data["host"]["load_avg"] == [0.5, 0.4, 0.3]


@pytest.mark.parametrize("action", ["restart", "start", "stop"])
def test_dieu_khien_gateway_qua_mgmt(tino_client, mgmt_ready, action):
    resp = tino_client.post(f"/api/services/hermes-gateway/{action}")
    assert resp.status_code == 200, resp.text
    assert ("POST", f"/api/{action}") in mgmt_ready.paths()


def test_khong_dieu_khien_dich_vu_khac(tino_client, mgmt_ready):
    assert tino_client.post("/api/services/caddy/restart").status_code == 400
    assert tino_client.post("/api/services/hermes-gateway/upgrade").status_code == 400
    assert mgmt_ready.calls == []


@pytest.mark.parametrize("path", [
    "/api/upgrade", "/api/upgrade-mgmt", "/api/reset", "/api/rebuild",
    "/api/services/hermes-gateway/upgrade", "/api/services/hermes-gateway/reset",
])
def test_khong_co_nut_nang_cap_dat_lai_dung_lai(tino_client, mgmt_ready, path):
    """POST /api/upgrade-mgmt của Tino git stash plugin Zalo — panel không bao giờ gọi."""
    assert tino_client.post(path, json={"confirm": "RESET"}).status_code in (400, 404, 405)
    assert not any(p[1] in ("/api/upgrade", "/api/upgrade-mgmt", "/api/reset", "/api/rebuild")
                   for p in mgmt_ready.paths())


@pytest.mark.parametrize("path", ["/api/cron", "/api/zalo/settings", "/api/zalo/chat-modes"])
def test_trang_ngoai_pham_vi_khong_co(tino_client, mgmt_ready, path):
    assert tino_client.get(path).status_code == 404


def test_log_gateway_qua_mgmt(tino_client, mgmt_ready):
    data = tino_client.get("/api/logs?service=hermes-gateway&lines=100").json()["data"]
    assert data["lines"] == ["dòng 1", "dòng 2"]
    assert mgmt_ready.calls[-1]["params"] == {"service": "hermes-gateway", "lines": "100"}
    assert tino_client.get("/api/logs?service=sshd").status_code == 400


def test_zalo_default_chi_xem_khong_ghi_gi(tino_client, mgmt_ready):
    data = tino_client.get("/api/zalo/status").json()["data"]
    assert data["status"] == "connected" and data["owner_set"] is True
    assert tino_client.get("/api/zalo/owner").json()["data"]["owner_uid"] == "1111"
    assert {c["method"] for c in mgmt_ready.calls} == {"GET"}


def test_qr_default_la_anh_tu_mgmt(tino_client, mgmt_ready):
    resp = tino_client.get("/api/zalo/qr")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content == PNG


def test_qr_default_loi_thi_bao_ro(tino_client, mgmt_ready):
    mgmt_ready.set("GET", "/api/zalo/qr", "Mã QR chưa sẵn sàng, thử lại sau 1-2 giây.", status=404)
    resp = tino_client.get("/api/zalo/qr")
    assert resp.status_code == 404
    assert "chưa sẵn sàng" in resp.json()["error"]


def test_dat_chu_bot_default_qua_mgmt(tino_client, mgmt_ready):
    mgmt_ready.set("POST", "/api/zalo/set-owner", {"owner_uid": "2222", "owner_set": True})
    resp = tino_client.post("/api/zalo/set-owner", json={"phone": "0900000000"})
    assert resp.json()["data"]["owner_uid"] == "2222"
    assert mgmt_ready.calls[-1]["json"] == {"uid": "", "phone": "0900000000"}


def test_codex_status_kem_model(tino_client, mgmt_ready):
    data = tino_client.get("/api/codex/status").json()["data"]
    assert data["status"] == "connected" and data["model"] == "gpt-5.6-luna"


def test_kenh_chat_default(tino_client, mgmt_ready):
    channels = tino_client.get("/api/channels").json()["data"]["channels"]
    telegram = next(c for c in channels if c["channel"] == "telegram")
    assert telegram["enabled"] is True and telegram["value"] == "sk-****WXYZ"
    assert telegram["extras"]["TELEGRAM_ALLOWED_USERS"] == "5,6"
    slack = next(c for c in channels if c["channel"] == "slack")
    assert slack["extras"]["SLACK_APP_TOKEN"] == "sk-****APPT"  # chỉ dạng che


def test_bat_telegram_default_gui_dung_dang_mgmt(tino_client, mgmt_ready):
    mgmt_ready.set("PUT", "/api/channels/telegram", {"channel": "telegram", "enabled": True})
    resp = tino_client.put("/api/channels/telegram", json={
        "token": "123:MOI", "extras": {"TELEGRAM_ALLOWED_USERS": "7, 8", "TELEGRAM_HOME_CHANNEL": ""},
    })
    assert resp.status_code == 200, resp.text
    put = next(c for c in mgmt_ready.calls if c["method"] == "PUT")
    assert put["json"] == {"token": "123:MOI", "allowed_users": ["7", "8"]}


def test_telegram_default_khong_gui_danh_sach_thi_giu_nguyen(tino_client, mgmt_ready):
    """hermes-mgmt xoá TELEGRAM_ALLOWED_USERS khi không nhận allowed_users."""
    mgmt_ready.set("PUT", "/api/channels/telegram", {"channel": "telegram", "enabled": True})
    tino_client.put("/api/channels/telegram", json={"token": "123:MOI"})
    put = next(c for c in mgmt_ready.calls if c["method"] == "PUT")
    assert put["json"]["allowed_users"] == ["5", "6"]


def test_slack_default_gia_tri_che_gui_lai_la_giu_nguyen(tino_client, mgmt_ready):
    mgmt_ready.set("PUT", "/api/channels/slack", {"channel": "slack", "enabled": True})
    tino_client.put("/api/channels/slack", json={
        "token": "xoxb-1", "extras": {"SLACK_APP_TOKEN": "sk-****APPT"},
    })
    put = next(c for c in mgmt_ready.calls if c["method"] == "PUT")
    assert put["json"] == {"token": "xoxb-1"}
    assert not any(c["method"] == "DELETE" for c in mgmt_ready.calls)


def test_slack_default_de_trong_la_xoa(tino_client, mgmt_ready):
    mgmt_ready.set("PUT", "/api/channels/slack", {"channel": "slack", "enabled": True})
    mgmt_ready.set("DELETE", "/api/env/SLACK_APP_TOKEN", {"key": "SLACK_APP_TOKEN", "removed": True})
    tino_client.put("/api/channels/slack", json={"token": "xoxb-1", "extras": {"SLACK_APP_TOKEN": ""}})
    assert ("DELETE", "/api/env/SLACK_APP_TOKEN") in mgmt_ready.paths()


def test_tat_kenh_default(tino_client, mgmt_ready):
    mgmt_ready.set("DELETE", "/api/channels/telegram",
                   {"channel": "telegram", "removed_keys": ["TELEGRAM_BOT_TOKEN"]})
    data = tino_client.delete("/api/channels/telegram").json()["data"]
    assert data["removed"] == ["TELEGRAM_BOT_TOKEN"]


def test_model_default_qua_mgmt(tino_client, mgmt_ready, tino_settings):
    mgmt_ready.set("PUT", "/api/config/provider", {"provider": "openai-codex", "model": "gpt-5.6-sol"})
    before = (tino_settings.hermes_root / "config.yaml").read_text(encoding="utf-8")
    resp = tino_client.put("/api/model", json={"provider": "openai-codex", "model": "gpt-5.6-sol"})
    assert resp.json()["data"] == {"provider": "openai-codex", "model": "gpt-5.6-sol"}
    assert mgmt_ready.calls[-1]["json"] == {"provider": "openai-codex", "model": "gpt-5.6-sol"}
    # Panel không tự ghi config.yaml của default — đó là việc của hermes-mgmt.
    assert (tino_settings.hermes_root / "config.yaml").read_text(encoding="utf-8") == before


def test_danh_muc_provider_tu_file_mau_cua_tino(tino_client, mgmt_ready):
    data = tino_client.get("/api/providers").json()["data"]
    google = next(p for p in data["providers"] if p["id"] == "google")
    assert google["env_key"] == "GEMINI_API_KEY" and google["key_set"] is True
    assert google["key_masked"] == "sk-****GEMI"
    codex = next(p for p in data["providers"] if p["id"] == "openai-codex")
    assert codex["tab"] == "accounts" and codex["env_key"] == ""
    assert data["current"] == {"provider": "openai-codex", "model": "gpt-5.6-luna"}
    models = tino_client.get("/api/models?provider=google").json()["data"]
    assert models["models"] == ["google/gemini-3.5-flash"]


def test_api_key_default_dung_ten_bien_cua_file_mau(tino_client, mgmt_ready):
    mgmt_ready.set("PUT", "/api/env/GEMINI_API_KEY", {"key": "GEMINI_API_KEY", "set": True})
    resp = tino_client.put("/api/api-key", json={"provider": "google", "api_key": "AIza-moi"})
    assert resp.json()["data"]["key"] == "GEMINI_API_KEY"
    assert mgmt_ready.calls[-1]["json"] == {"value": "AIza-moi"}


def test_mgmt_tat_thi_bao_loi_ro_rang(make_client, tino_settings, monkeypatch):
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    monkeypatch.setattr("hermes_panel.mgmt.transport", httpx.MockTransport(down))
    test_client = make_client(tino_settings)
    test_client.post("/api/login", json={"username": "admin", "password": "matkhau-test"})
    resp = test_client.get("/api/status")
    assert resp.status_code == 502
    assert "hermes-mgmt" in resp.json()["error"]
    assert MGMT_KEY not in resp.text


def test_mgmt_tu_choi_khoa(tino_client, fake_mgmt):
    fake_mgmt.set("GET", "/api/zalo/status", "Not authenticated", status=401)
    resp = tino_client.get("/api/zalo/status")
    assert resp.status_code == 502
    assert "MGMT_KEY_FILE" in resp.json()["error"]


def test_thieu_file_khoa(make_client, tino_settings, fake_mgmt, tmp_path):
    test_client = make_client(replace(tino_settings, mgmt_key_file=tmp_path / "khong-co.env"))
    test_client.post("/api/login", json={"username": "admin", "password": "matkhau-test"})
    resp = test_client.get("/api/zalo/status")
    assert resp.status_code == 503
    assert "MGMT_KEY_FILE" in resp.json()["error"]
    assert fake_mgmt.calls == []


def test_file_chi_chua_khoa_cung_doc_duoc(make_client, tino_settings, mgmt_ready, tmp_path):
    bare = tmp_path / "mgmt.key"
    bare.write_text(MGMT_KEY + "\n", encoding="utf-8")
    test_client = make_client(replace(tino_settings, mgmt_key_file=bare))
    test_client.post("/api/login", json={"username": "admin", "password": "matkhau-test"})
    assert test_client.get("/api/zalo/status").status_code == 200
    assert mgmt_ready.calls[-1]["auth"] == AUTH


def test_trang_chu_bao_che_do_tino(tino_client):
    html = tino_client.get("/").text
    assert '<meta name="panel-backend" content="tino-mgmt">' in html
    assert "Nâng cấp" in html and "git stash" in html  # cảnh báo trên trang Tổng quan


def test_default_khong_ghi_env_cua_may(tino_client, mgmt_ready, tino_settings):
    """Ở chế độ tino-mgmt panel không đụng .env của default."""
    before = read_env(tino_settings.hermes_root / ".env")
    mgmt_ready.set("PUT", "/api/channels/telegram", {"channel": "telegram", "enabled": True})
    tino_client.put("/api/channels/telegram", json={"token": "123:MOI"})
    assert read_env(tino_settings.hermes_root / ".env") == before
