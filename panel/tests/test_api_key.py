"""Khoá API bearer — lối vào cho script/widget, song song với cookie phiên."""

from __future__ import annotations

import pytest

from hermes_panel.deps import bearer_matches
from tests.conftest import API_KEY

PROTECTED = "/api/status"


def test_bearer_dung_thi_vao_duoc(client):
    resp = client.get(PROTECTED, headers={"Authorization": f"Bearer {API_KEY}"})
    assert resp.status_code == 200, resp.text


def test_khong_co_gi_thi_401(client):
    resp = client.get(PROTECTED)
    assert resp.status_code == 401
    # Client biết đường thử lại bằng bearer.
    assert resp.headers.get("WWW-Authenticate") == "Bearer"


@pytest.mark.parametrize(
    "header",
    [
        "",
        "Bearer",
        "Bearer ",
        f"Bearer {API_KEY}x",          # thừa ký tự
        f"Bearer {API_KEY[:-1]}",      # thiếu ký tự
        f"Basic {API_KEY}",            # sai scheme
        API_KEY,                       # thiếu hẳn scheme
    ],
)
def test_bearer_sai_thi_401(client, header):
    resp = client.get(PROTECTED, headers={"Authorization": header} if header else {})
    assert resp.status_code == 401


def test_khong_cau_hinh_key_thi_bearer_vo_hieu():
    """Chưa đặt HERMES_PANEL_API_KEY thì mọi bearer đều trượt.

    Nếu không chặn, chuỗi rỗng so với chuỗi rỗng sẽ thành 'khớp' và panel mở
    toang cho ai gửi `Authorization: Bearer `.
    """
    assert bearer_matches("Bearer ", "") is False
    assert bearer_matches("Bearer abc", "") is False
