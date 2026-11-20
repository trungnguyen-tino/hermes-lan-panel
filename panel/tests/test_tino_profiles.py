"""Chế độ tino-mgmt, hồ sơ phụ `khach2`: panel tự đọc/ghi .env + config.yaml của hồ sơ."""

from __future__ import annotations

import stat

import pytest

from hermes_panel.envfile import read_env
from hermes_panel.hermes_config import get_model
from tests.conftest import MGMT_KEY, UNUSED_SIDECAR_PORT, KHACH2_SECRET

PNG = b"\x89PNG\r\n\x1a\nqr-bot-2"


@pytest.fixture
def khach2_env(tino_settings):
    return tino_settings.hermes_root / "profiles" / "khach2" / ".env"


@pytest.fixture
def restart_ok(fake_mgmt):
    fake_mgmt.set("POST", "/api/restart", {"hermes-gateway": "ok", "hermes-dashboard": "ok"})
    return fake_mgmt


def _backups(env_path):
    return sorted(env_path.parent.glob(".env.bak-panel-*"))


def _mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


# ─── Danh sách hồ sơ ─────────────────────────────────────────────────────


def test_liet_ke_ho_so(tino_client):
    data = tino_client.get("/api/profiles").json()["data"]
    assert data["profiles"] == [
        {"name": "default", "managed_by": "hermes-mgmt"},
        {"name": "khach2", "managed_by": "panel"},
    ]  # bỏ qua file lẻ và thư mục tên sai


def test_ho_so_la_thi_404(tino_client):
    assert tino_client.get("/api/zalo/status?profile=khong-co").status_code == 404
    assert tino_client.get("/api/channels?profile=../khach2").status_code == 404


# ─── .env của hồ sơ phụ ──────────────────────────────────────────────────


def test_doc_env_ho_so_che_bi_mat(tino_client):
    resp = tino_client.get("/api/profile-env?profile=khach2")
    items = {i["key"]: i["value"] for i in resp.json()["data"]["items"]}
    assert items["TELEGRAM_BOT_TOKEN"] == "****ABCD"
    assert items["ZALO_PERSONAL_SIDECAR_PORT"] == "3839"
    assert "TOKEN-CU" not in resp.text
    assert KHACH2_SECRET not in resp.text and "OPENAI_API_KEY" not in resp.text  # khoá không thuộc panel


def test_default_khong_sua_qua_profile_env(tino_client):
    assert tino_client.get("/api/profile-env").status_code == 400
    assert tino_client.put("/api/profile-env", json={"values": {"ZALO_PERSONAL_OWNER_UID": "1"}}).status_code == 400


def test_ghi_env_atomic_chmod_600_co_sao_luu(tino_client, khach2_env, restart_ok):
    original = khach2_env.read_text(encoding="utf-8")
    resp = tino_client.put("/api/profile-env?profile=khach2", json={"values": {
        "ZALO_PERSONAL_ALLOWED_USERS": "12, 34",
        "ZALO_PERSONAL_SESSION_DIR": "/opt/data/zalo-khach2-2/",
    }})
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["saved"] == ["ZALO_PERSONAL_ALLOWED_USERS", "ZALO_PERSONAL_SESSION_DIR"]

    env = read_env(khach2_env)
    assert env["ZALO_PERSONAL_ALLOWED_USERS"] == "12,34"
    assert env["ZALO_PERSONAL_SESSION_DIR"] == "/opt/data/zalo-khach2-2"
    assert env["OPENAI_API_KEY"] == KHACH2_SECRET            # khoá khác giữ nguyên
    assert khach2_env.read_text(encoding="utf-8").startswith("# bản sao .env gốc\n")
    assert _mode(khach2_env) == 0o600
    assert not list(khach2_env.parent.glob(".env_tmp_*"))     # không sót file tạm

    backups = _backups(khach2_env)
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == original
    assert _mode(backups[0]) == 0o600
    assert ("POST", "/api/restart") in restart_ok.paths()


def test_gia_tri_che_gui_lai_la_giu_nguyen(tino_client, khach2_env, restart_ok):
    resp = tino_client.put("/api/profile-env?profile=khach2",
                           json={"values": {"TELEGRAM_BOT_TOKEN": "****ABCD"}})
    assert resp.json()["data"]["saved"] == []
    assert read_env(khach2_env)["TELEGRAM_BOT_TOKEN"] == "111111:TOKEN-CU-ABCD"
    assert _backups(khach2_env) == []
    assert restart_ok.calls == []


@pytest.mark.parametrize("values", [
    {"OPENAI_API_KEY": "sk-cuop"},                         # khoá không thuộc panel
    {"ZALO_PERSONAL_SIDECAR_PORT": "3838"},                # trùng cổng bot 1
    {"ZALO_PERSONAL_SIDECAR_PORT": "80"},
    {"ZALO_PERSONAL_SESSION_DIR": "/opt/data/zalo"},       # trùng thư mục phiên bot 1
    {"ZALO_PERSONAL_SESSION_DIR": "tuong-doi"},
    {"ZALO_PERSONAL_OWNER_UID": "abc"},
    {"ZALO_PERSONAL_ALLOWED_USERS": "1", "ZALO_PERSONAL_SIDECAR_PORT": "3838"},  # một sai = không ghi gì
])
def test_gia_tri_sai_thi_khong_dung_file(tino_client, khach2_env, restart_ok, values):
    before = khach2_env.read_text(encoding="utf-8")
    resp = tino_client.put("/api/profile-env?profile=khach2", json={"values": values})
    assert resp.status_code == 400
    assert khach2_env.read_text(encoding="utf-8") == before
    assert _backups(khach2_env) == []
    assert restart_ok.calls == []


# ─── Telegram của hồ sơ khach2 ─────────────────────────────────────────────


def test_dat_telegram_cho_khach2(tino_client, tino_settings, khach2_env, restart_ok):
    root_before = (tino_settings.hermes_root / ".env").read_text(encoding="utf-8")
    resp = tino_client.put("/api/channels/telegram?profile=khach2", json={
        "token": "222222:TOKEN-MOI-WXYZ", "extras": {"TELEGRAM_ALLOWED_USERS": "123, 456"},
    })
    assert resp.status_code == 200, resp.text
    env = read_env(khach2_env)
    assert env["TELEGRAM_BOT_TOKEN"] == "222222:TOKEN-MOI-WXYZ"
    assert env["TELEGRAM_ALLOWED_USERS"] == "123,456"
    assert (tino_settings.hermes_root / ".env").read_text(encoding="utf-8") == root_before
    assert len(_backups(khach2_env)) == 1
    # Ghi xong nhờ hermes-mgmt khởi động lại gateway; không gọi gì khác của nó.
    assert restart_ok.paths() == [("POST", "/api/restart")]
    assert restart_ok.calls[0]["auth"] == f"Bearer {MGMT_KEY}"

    channels = tino_client.get("/api/channels?profile=khach2").json()["data"]["channels"]
    assert [c["channel"] for c in channels] == ["telegram"]
    assert channels[0]["enabled"] is True
    assert channels[0]["value"] == "****WXYZ"
    assert channels[0]["extras"] == {"TELEGRAM_ALLOWED_USERS": "123,456"}


def test_bo_trong_danh_sach_thi_xoa_khoa(tino_client, khach2_env, restart_ok):
    tino_client.put("/api/channels/telegram?profile=khach2",
                    json={"token": "2:A", "extras": {"TELEGRAM_ALLOWED_USERS": "1"}})
    tino_client.put("/api/channels/telegram?profile=khach2",
                    json={"token": "2:A", "extras": {"TELEGRAM_ALLOWED_USERS": ""}})
    assert "TELEGRAM_ALLOWED_USERS" not in read_env(khach2_env)


def test_tat_telegram_cua_khach2(tino_client, khach2_env, restart_ok):
    tino_client.put("/api/channels/telegram?profile=khach2",
                    json={"token": "2:A", "extras": {"TELEGRAM_ALLOWED_USERS": "1"}})
    data = tino_client.delete("/api/channels/telegram?profile=khach2").json()["data"]
    assert sorted(data["removed"]) == ["TELEGRAM_ALLOWED_USERS", "TELEGRAM_BOT_TOKEN"]
    env = read_env(khach2_env)
    assert "TELEGRAM_BOT_TOKEN" not in env and "TELEGRAM_ALLOWED_USERS" not in env
    assert env["OPENAI_API_KEY"] == KHACH2_SECRET


def test_khach2_chi_co_telegram(tino_client, khach2_env, restart_ok):
    assert tino_client.put("/api/channels/discord?profile=khach2", json={"token": "x"}).status_code == 400
    resp = tino_client.put("/api/channels/telegram?profile=khach2",
                           json={"token": "2:A", "extras": {"TELEGRAM_HOME_CHANNEL": "9"}})
    assert resp.status_code == 400


# ─── Zalo bot 2 qua sidecar riêng ────────────────────────────────────────


def test_qr_cua_khach2_goi_dung_cong_rieng(tino_client, fake_sidecar, fake_mgmt):
    fake_sidecar.set("GET", "/qr.png", PNG)
    resp = tino_client.get("/api/zalo/qr?profile=khach2")
    assert resp.status_code == 200 and resp.content == PNG
    assert [(c["port"], c["path"]) for c in fake_sidecar.calls] == [(3839, "/qr.png")]
    assert fake_mgmt.calls == []  # không đụng bot 1


def test_trang_thai_khach2_doc_health_cong_rieng(tino_client, fake_sidecar):
    fake_sidecar.set("GET", "/health", {"status": "pending", "uid": None, "name": None})
    data = tino_client.get("/api/zalo/status?profile=khach2").json()["data"]
    assert data["status"] == "pending" and data["configured"] is True
    assert fake_sidecar.calls[0]["port"] == 3839


def test_ket_noi_khach2_bat_qr_tren_cong_rieng(tino_client, fake_sidecar, monkeypatch):
    started: list[int] = []

    async def fake_ensure(_settings, profile, port):
        started.append(port)
        return True

    monkeypatch.setattr("hermes_panel.routes.tino_zalo._ensure_sidecar", fake_ensure)
    fake_sidecar.set("POST", "/login/qr", {"status": "pending"})
    data = tino_client.post("/api/zalo/connect?profile=khach2").json()["data"]
    assert data["status"] == "pending"
    assert started == [3839]
    assert [(c["port"], c["method"], c["path"]) for c in fake_sidecar.calls] == [(3839, "POST", "/login/qr")]


def test_khach2_chua_co_cong_rieng_thi_khong_dung_bot_1(tino_client, khach2_env, fake_sidecar):
    """Thiếu cổng riêng thì KHÔNG được rơi về 3838 — Ngắt kết nối sẽ đăng xuất nhầm bot 1."""
    khach2_env.write_text("ZALO_PERSONAL_SIDECAR_PORT=3838\n", encoding="utf-8")
    data = tino_client.get("/api/zalo/status?profile=khach2").json()["data"]
    assert data["configured"] is False and "cổng sidecar" in data["error"]
    assert tino_client.post("/api/zalo/connect?profile=khach2").status_code == 409
    assert tino_client.post("/api/zalo/disconnect?profile=khach2").status_code == 409
    assert tino_client.get("/api/zalo/qr?profile=khach2").status_code == 409
    assert fake_sidecar.calls == []


def test_dat_chu_bot_khach2_theo_so_dien_thoai(tino_client, tino_settings, khach2_env, fake_sidecar, restart_ok):
    fake_sidecar.set("POST", "/users/by-phones", {"users": [{"uid": "777000"}]})
    resp = tino_client.post("/api/zalo/set-owner?profile=khach2", json={"phone": "0911111111"})
    assert resp.json()["data"]["owner_uid"] == "777000"
    assert fake_sidecar.calls[0]["port"] == 3839
    assert fake_sidecar.calls[0]["json"] == {"phones": ["0911111111"]}
    assert read_env(khach2_env)["ZALO_PERSONAL_OWNER_UID"] == "777000"
    # Chủ bot 1 (default) giữ nguyên.
    assert read_env(tino_settings.hermes_root / ".env")["ZALO_PERSONAL_OWNER_UID"] == "1111"
    assert restart_ok.paths() == [("POST", "/api/restart")]
    assert tino_client.get("/api/zalo/owner?profile=khach2").json()["data"]["owner_uid"] == "777000"


def test_ngat_ket_noi_khach2_chi_dang_xuat_bot_2(tino_client, fake_sidecar, fake_mgmt):
    fake_sidecar.set("POST", "/logout", {"ok": True})
    assert tino_client.post("/api/zalo/disconnect?profile=khach2").status_code == 200
    assert [(c["port"], c["path"]) for c in fake_sidecar.calls] == [(3839, "/logout")]
    assert fake_mgmt.calls == []


def test_sidecar_khach2_tat_thi_bao_chua_ket_noi(tino_client, khach2_env, monkeypatch):
    # Kết nối thật tới một cổng không ai nghe, để chắc lỗi mạng không thành 500.
    khach2_env.write_text(
        f"ZALO_PERSONAL_SIDECAR_PORT={UNUSED_SIDECAR_PORT}\nZALO_PERSONAL_SESSION_DIR=/opt/data/zalo-khach2\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("hermes_panel.routes.tino_zalo.sidecar_transport", None)
    data = tino_client.get("/api/zalo/status?profile=khach2").json()["data"]
    assert data["sidecar"] is False and data["status"] == "disconnected"
    assert tino_client.get("/api/zalo/qr?profile=khach2").status_code == 503


# ─── Model của hồ sơ khach2 ────────────────────────────────────────────────


def test_doi_model_khach2_ghi_config_cua_ho_so(tino_client, tino_settings, restart_ok):
    root_home = tino_settings.hermes_root
    khach2_home = root_home / "profiles" / "khach2"
    resp = tino_client.put("/api/model?profile=khach2", json={"provider": "deepseek", "model": "deepseek-v4-pro"})
    assert resp.json()["data"] == {"provider": "deepseek", "model": "deepseek-v4-pro"}
    assert get_model(khach2_home) == {"provider": "deepseek", "model": "deepseek-v4-pro"}
    assert get_model(root_home) == {"provider": "openai-codex", "model": "gpt-5.6-luna"}
    assert len(list(khach2_home.glob("config.yaml.bak-panel-*"))) == 1
    assert ("POST", "/api/restart") in restart_ok.paths()
    assert ("PUT", "/api/config/provider") not in restart_ok.paths()
    assert tino_client.get("/api/model?profile=khach2").json()["data"]["provider"] == "deepseek"


def test_api_key_cua_khach2_khong_sua_tu_panel(tino_client, fake_mgmt):
    resp = tino_client.put("/api/api-key?profile=khach2", json={"provider": "google", "api_key": "x"})
    assert resp.status_code == 400
    assert fake_mgmt.calls == []


def test_provider_cua_khach2_che_khoa(tino_client, fake_mgmt):
    fake_mgmt.set("GET", "/api/providers", [{"file": "openai.json", "config": {
        "provider": "openai", "display_name": "OpenAI", "env_var": "OPENAI_API_KEY",
        "models": ["gpt-5"], "default_model": "gpt-5"}}])
    resp = tino_client.get("/api/providers?profile=khach2")
    openai = resp.json()["data"]["providers"][0]
    assert openai["key_set"] is True and openai["key_masked"] == "****9999"
    assert KHACH2_SECRET not in resp.text
    assert ("GET", "/api/env") not in fake_mgmt.paths()  # khoá của khach2 đọc từ .env của khach2
