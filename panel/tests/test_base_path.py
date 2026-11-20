"""Panel chạy được cả ở gốc domain lẫn dưới tiền tố /panel (Caddy handle_path)."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

from hermes_panel.auth import SESSION_COOKIE
from hermes_panel.config import build_settings, normalize_base_path
from tests.conftest import PASSWORD

STATIC = Path(__file__).resolve().parents[1] / "hermes_panel" / "static"


@pytest.fixture
def prefixed(make_client, settings):
    return make_client(replace(settings, base_path="/panel"))


def test_trang_chu_duoi_tien_to_co_base_href(prefixed):
    resp = prefixed.get("/panel/")
    assert resp.status_code == 200
    assert '<base href="/panel/">' in resp.text
    assert resp.headers["cache-control"] == "no-cache"


def test_thieu_dau_gach_cuoi_thi_chuyen_huong(prefixed):
    resp = prefixed.get("/panel?x=1", follow_redirects=False)
    assert resp.status_code == 308
    assert resp.headers["location"] == "/panel/?x=1"


def test_static_va_api_chay_duoi_tien_to(prefixed):
    assert prefixed.get("/panel/static/app.js").status_code == 200
    assert prefixed.get("/panel/api/me").status_code == 401
    assert prefixed.get("/panel/health").json()["ok"] is True


def test_dang_nhap_duoi_tien_to_cookie_chi_cho_panel(prefixed):
    resp = prefixed.post("/panel/api/login", json={"username": "admin", "password": PASSWORD})
    assert resp.status_code == 200
    assert "Path=/panel/" in resp.headers["set-cookie"]
    assert prefixed.get("/panel/api/me").json()["data"]["username"] == "admin"


def test_caddy_cat_tien_to_van_chay(prefixed):
    """Caddy handle_path gửi vào `/api/...` đã cắt `/panel` — app vẫn phải nhận."""
    login = prefixed.post("/panel/api/login", json={"username": "admin", "password": PASSWORD})
    token = login.cookies[SESSION_COOKIE]
    resp = prefixed.get("/api/me", headers={"Cookie": f"{SESSION_COOKIE}={token}"})
    assert resp.status_code == 200
    assert '<base href="/panel/">' in prefixed.get("/").text


def test_che_do_local_giu_nguyen(client):
    html = client.get("/").text
    assert '<base href="/">' in html
    assert '<meta name="panel-backend" content="local">' in html
    resp = client.post("/api/login", json={"username": "admin", "password": PASSWORD})
    assert "Path=/;" in resp.headers["set-cookie"]
    # Trang và API riêng của tino-mgmt không lộ ra ở chế độ local.
    assert client.get("/api/profiles").status_code == 404
    assert client.get("/api/zalo/settings").status_code == 200  # trang local vẫn còn


@pytest.mark.parametrize("name", ["app.js", "features.js", "features-system.js", "features-profile.js"])
def test_giao_dien_khong_con_duong_dan_tuyet_doi(name):
    """`/api/...` tuyệt đối sẽ bỏ qua <base href> và gọi nhầm API của dashboard Hermes."""
    text = (STATIC / name).read_text(encoding="utf-8")
    assert not re.search(r"""["'`]/(api|static)/""", text), name


def test_index_khong_con_duong_dan_tuyet_doi():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"""(src|href)="/(api|static)/""", html)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("", ""), ("/", ""), ("/panel", "/panel"), ("panel/", "/panel"), ("/a/b/", "/a/b"),
     ('/x"><script>', "")],
)
def test_chuan_hoa_tien_to(raw, expected):
    assert normalize_base_path(raw) == expected


def test_doc_cau_hinh_tu_file(tmp_path, monkeypatch):
    for key in ("PANEL_BASE_PATH", "PANEL_BACKEND", "MGMT_URL", "MGMT_KEY_FILE", "HERMES_ROOT"):
        monkeypatch.delenv(key, raising=False)
    env = tmp_path / "panel.env"
    env.write_text(
        "PANEL_BASE_PATH=/panel/\nPANEL_BACKEND=tino-mgmt\nMGMT_URL=http://127.0.0.1:9997\n"
        "MGMT_KEY_FILE=/opt/hermes/.env\nHERMES_HOME=/root/.hermes\n",
        encoding="utf-8",
    )
    s = build_settings(str(env))
    assert (s.base_path, s.backend, s.tino_mgmt) == ("/panel", "tino-mgmt", True)
    assert str(s.mgmt_key_file) == "/opt/hermes/.env"
    assert str(s.hermes_root) == "/root/.hermes"


def test_mac_dinh_la_local(tmp_path, monkeypatch):
    for key in ("PANEL_BASE_PATH", "PANEL_BACKEND"):
        monkeypatch.delenv(key, raising=False)
    s = build_settings(str(tmp_path / "khong-co.env"))
    assert (s.base_path, s.backend, s.tino_mgmt) == ("", "local", False)
