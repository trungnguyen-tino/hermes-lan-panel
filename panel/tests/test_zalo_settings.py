"""Tuỳ chọn nâng cao của Zalo — allowlist, chuẩn hoá, và bẫy tiền tố zalo:."""

from __future__ import annotations

import pytest

from hermes_panel.envfile import read_env
from hermes_panel.zalo_settings import BY_KEY, normalize


def test_can_dang_nhap(client):
    assert client.get("/api/zalo/settings").status_code == 401


def test_liet_ke_du_nhom_va_khoa(auth_client):
    data = auth_client.get("/api/zalo/settings").json()["data"]
    assert "Phân quyền" in data["groups"]
    keys = {s["key"] for s in data["settings"]}
    assert "ZALO_PERSONAL_ALLOW_ALL_USERS" in keys
    assert "ZALO_PERSONAL_ALLOWED_USER_IDS" in keys


def test_ghi_duoc_va_luu_vao_ca_hai_kho(auth_client, settings, no_restart):
    resp = auth_client.put(
        "/api/zalo/settings",
        json={"values": {"ZALO_OWNER_NICKNAME": "sếp", "ZALO_PERSONAL_REQUIRE_MENTION": "1"}},
    )
    assert resp.status_code == 200, resp.text
    for store in (settings.env_file, settings.hermes_env_file):
        env = read_env(store)
        assert env["ZALO_OWNER_NICKNAME"] == "sếp"
        assert env["ZALO_PERSONAL_REQUIRE_MENTION"] == "true"


def test_tu_them_tien_to_zalo_cho_allowed_user_ids(auth_client, settings, no_restart):
    """Bẫy đã làm bot VPS khác im lặng: core so với user_id = 'zalo:<uid>'."""
    auth_client.put(
        "/api/zalo/settings",
        json={"values": {"ZALO_PERSONAL_ALLOWED_USER_IDS": "5678, 9012"}},
    )
    assert read_env(settings.hermes_env_file)["ZALO_PERSONAL_ALLOWED_USER_IDS"] == \
        "zalo:5678,zalo:9012"


def test_khong_nhan_doi_tien_to(auth_client, settings, no_restart):
    auth_client.put(
        "/api/zalo/settings",
        json={"values": {"ZALO_PERSONAL_ALLOWED_USER_IDS": "zalo:5678"}},
    )
    assert read_env(settings.hermes_env_file)["ZALO_PERSONAL_ALLOWED_USER_IDS"] == "zalo:5678"


def test_khoa_ngoai_allowlist_bi_tu_choi(auth_client, settings, no_restart):
    resp = auth_client.put(
        "/api/zalo/settings",
        json={"values": {"HERMES_PANEL_PASSWORD_HASH": "hacked"}},
    )
    assert resp.status_code == 400
    assert "HERMES_PANEL_PASSWORD_HASH" not in read_env(settings.env_file)


def test_gia_tri_sai_thi_khong_ghi_gi_ca(auth_client, settings, no_restart):
    """Một giá trị hỏng phải huỷ cả lô, không được ghi nửa chừng."""
    resp = auth_client.put(
        "/api/zalo/settings",
        json={
            "values": {
                "ZALO_OWNER_NICKNAME": "sếp",
                "ZALO_PERSONAL_BACKFILL_COUNT": "không-phải-số",
            }
        },
    )
    assert resp.status_code == 400
    assert "ZALO_OWNER_NICKNAME" not in read_env(settings.env_file)


@pytest.mark.parametrize("raw,mong_doi", [("on", "true"), ("TRUE", "true"), ("0", "false"), ("", "false")])
def test_chuan_hoa_bool(raw, mong_doi):
    assert normalize(BY_KEY["ZALO_PERSONAL_ALLOW_ALL_USERS"], raw) == mong_doi
