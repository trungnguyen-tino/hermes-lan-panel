"""Kênh chat khác: bật/tắt bằng .env, che token, xoá đúng nghĩa."""

from __future__ import annotations

import pytest

from hermes_panel.envfile import read_env, set_env


def test_can_dang_nhap(client):
    assert client.get("/api/channels").status_code == 401


def test_liet_ke_mac_dinh_deu_tat(auth_client):
    channels = auth_client.get("/api/channels").json()["data"]["channels"]
    assert {c["channel"] for c in channels} >= {"telegram", "discord", "slack", "signal"}
    assert all(c["enabled"] is False for c in channels)


def test_bat_telegram_ghi_ca_hai_kho(auth_client, settings, no_restart):
    resp = auth_client.put(
        "/api/channels/telegram",
        json={"token": "123:ABC", "extras": {"TELEGRAM_ALLOWED_USERS": "111,222"}},
    )
    assert resp.status_code == 200, resp.text
    for store in (settings.env_file, settings.hermes_env_file):
        env = read_env(store)
        assert env["TELEGRAM_BOT_TOKEN"] == "123:ABC"
        assert env["TELEGRAM_ALLOWED_USERS"] == "111,222"


def test_token_khong_bao_gio_tra_ve_nguyen_van(auth_client, settings, no_restart):
    auth_client.put("/api/channels/telegram", json={"token": "123456:SIEU-BI-MAT"})
    channels = auth_client.get("/api/channels").json()["data"]["channels"]
    telegram = next(c for c in channels if c["channel"] == "telegram")
    assert telegram["enabled"] is True
    assert "SIEU-BI-MAT" not in telegram["value"]


def test_extras_rong_thi_xoa_han_chu_khong_ghi_rong(auth_client, settings, no_restart):
    """Thiếu khoá = không giới hạn; khoá rỗng có thể bị hiểu là chặn tất cả."""
    set_env(settings.hermes_env_file, "TELEGRAM_ALLOWED_USERS", "111")
    auth_client.put(
        "/api/channels/telegram", json={"token": "123:ABC", "extras": {"TELEGRAM_ALLOWED_USERS": ""}}
    )
    assert "TELEGRAM_ALLOWED_USERS" not in read_env(settings.hermes_env_file)


def test_khong_ghi_duoc_khoa_ngoai_danh_sach(auth_client, settings, no_restart):
    resp = auth_client.put(
        "/api/channels/telegram",
        json={"token": "123:ABC", "extras": {"HERMES_PANEL_API_KEY": "cướp"}},
    )
    assert resp.status_code == 400
    assert "HERMES_PANEL_API_KEY" not in read_env(settings.env_file)


def test_bat_ma_thieu_token_thi_400(auth_client, no_restart):
    assert auth_client.put("/api/channels/discord", json={"token": "  "}).status_code == 400


def test_kenh_la_thi_404(auth_client, no_restart):
    assert auth_client.put("/api/channels/zalo", json={"token": "x"}).status_code == 404
    assert auth_client.delete("/api/channels/zalo").status_code == 404


def test_xoa_kenh_go_het_khoa_lien_quan(auth_client, settings, no_restart):
    auth_client.put(
        "/api/channels/slack", json={"token": "xoxb-1", "extras": {"SLACK_APP_TOKEN": "xapp-1"}}
    )
    removed = auth_client.delete("/api/channels/slack").json()["data"]["removed"]
    assert set(removed) == {"SLACK_BOT_TOKEN", "SLACK_APP_TOKEN"}
    env = read_env(settings.hermes_env_file)
    assert "SLACK_BOT_TOKEN" not in env and "SLACK_APP_TOKEN" not in env
