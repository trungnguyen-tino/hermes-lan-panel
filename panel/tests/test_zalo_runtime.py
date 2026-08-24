"""Điều khiển Zalo lúc chạy: chế độ chat, nhóm, kết bạn, log."""

from __future__ import annotations

import json

import pytest

from hermes_panel.routes import zalo_runtime


@pytest.fixture
def session_dir(tmp_path, monkeypatch):
    d = tmp_path / "zalo-session"
    d.mkdir()
    monkeypatch.setattr("hermes_panel.routes.zalo._session_dir", lambda _s: d)
    return d


def test_can_dang_nhap(client):
    assert client.get("/api/zalo/chat-modes").status_code == 401


def test_chua_co_file_thi_tra_rong(auth_client, session_dir):
    data = auth_client.get("/api/zalo/chat-modes").json()["data"]
    assert data["chat_modes"] == {}
    assert "mention_only" in data["valid_modes"]


def test_dat_che_do_ghi_dung_file(auth_client, session_dir):
    resp = auth_client.post("/api/zalo/chat-mode", json={"chat_id": "g1", "mode": "active"})
    assert resp.status_code == 200, resp.text
    saved = json.loads((session_dir / "chat_settings.json").read_text(encoding="utf-8"))
    assert saved["g1"]["mode"] == "active"


def test_doi_che_do_giu_nguyen_chat_khac(auth_client, session_dir):
    (session_dir / "chat_settings.json").write_text(
        json.dumps({"g1": {"mode": "mute", "ghi_chu": "giữ lại"}, "g2": {"mode": "active"}}),
        encoding="utf-8",
    )
    auth_client.post("/api/zalo/chat-mode", json={"chat_id": "g1", "mode": "active"})
    saved = json.loads((session_dir / "chat_settings.json").read_text(encoding="utf-8"))
    assert saved["g1"]["mode"] == "active"
    assert saved["g1"]["ghi_chu"] == "giữ lại"   # không xoá trường khác của chat đó
    assert saved["g2"]["mode"] == "active"       # không đụng chat khác


def test_che_do_la_bi_tu_choi(auth_client, session_dir):
    resp = auth_client.post("/api/zalo/chat-mode", json={"chat_id": "g1", "mode": "bay-bien"})
    assert resp.status_code == 400
    assert not (session_dir / "chat_settings.json").exists()


def test_file_hong_khong_lam_sap_panel(auth_client, session_dir):
    """Adapter cũng ghi file này; hỏng thì panel phải chịu được, không 500."""
    (session_dir / "chat_settings.json").write_text("{ hỏng", encoding="utf-8")
    assert auth_client.get("/api/zalo/chat-modes").json()["data"]["chat_modes"] == {}


def test_sidecar_chet_thi_bao_503_chu_khong_500(auth_client, session_dir):
    assert auth_client.get("/api/zalo/groups").status_code == 503


def test_ket_ban_thieu_thong_tin_thi_400(auth_client, session_dir):
    assert auth_client.post("/api/zalo/friend-request", json={}).status_code == 400


def test_log_loc_dung_dong_zalo(auth_client, settings):
    logs = settings.hermes_home / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "gateway.log").write_text(
        "khởi động xong\nZalo sidecar đã lên\nTelegram nhận tin\nzalo gửi ảnh\n",
        encoding="utf-8",
    )
    lines = auth_client.get("/api/zalo/logs").json()["data"]["lines"]
    assert len(lines) == 2
    assert all("elegram" not in ln for ln in lines)


def test_gioi_han_so_dong(auth_client, settings):
    """Chặn hai đầu giống /api/logs: quá nhỏ vô nghĩa, quá lớn thì ngốn RAM."""
    assert auth_client.get("/api/zalo/logs?lines=10").status_code == 200
    assert auth_client.get("/api/zalo/logs?lines=5").status_code == 422
    assert auth_client.get("/api/zalo/logs?lines=99999").status_code == 422
