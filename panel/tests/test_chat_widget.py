"""API chat cho widget — endpoint duy nhất người lạ chạm được, nên soi kỹ."""

from __future__ import annotations

import pytest

from hermes_panel.chat_service import RateLimiter, admin_tier, guest_tier
from tests.conftest import API_KEY, WIDGET_ADMIN_KEY, WIDGET_ORIGIN, WIDGET_PUBLIC_KEY


@pytest.fixture(autouse=True)
def limiter_sach():
    """Limiter là singleton toàn tiến trình — không dọn thì test này ăn hạn
    mức của test kia và hỏng ngẫu nhiên theo thứ tự chạy."""
    from hermes_panel.routes.chat import get_chat_limiter

    get_chat_limiter.cache_clear()
    yield
    get_chat_limiter.cache_clear()


@pytest.fixture
def proxied_client(settings, monkeypatch):
    """TestClient báo peer là 'testclient'; giả lập đúng hình dạng thật:
    request tới từ Caddy ở 127.0.0.1 kèm X-Forwarded-For."""
    from fastapi.testclient import TestClient

    from hermes_panel.deps import get_settings_dep
    from hermes_panel.main import create_app

    monkeypatch.setattr("hermes_panel.main.get_settings", lambda: settings)
    app = create_app()
    app.dependency_overrides[get_settings_dep] = lambda: settings
    with TestClient(app, client=("127.0.0.1", 45678)) as c:
        yield c


@pytest.fixture
def fake_agent(monkeypatch):
    """Không gọi model thật; ghi lại tier để kiểm quyền."""
    seen: list = []

    async def fake_ask(binary, home, prompt, tier, timeout=180.0):
        seen.append({"prompt": prompt, "tier": tier})
        return "chào anh/chị"

    monkeypatch.setattr("hermes_panel.routes.chat.run_guarded", fake_ask)
    return seen


def _post(client, key, message="xin chào", origin=None):
    headers = {"Authorization": f"Bearer {key}"}
    if origin:
        headers["Origin"] = origin
    return client.post("/api/chat", json={"message": message}, headers=headers)


def test_khong_khoa_thi_401(client):
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401


def test_khoa_quan_tri_KHONG_dung_duoc_cho_chat(client, fake_agent):
    """Khoá panel và khoá widget phải tách bạch — lộ widget không mất cả máy."""
    assert _post(client, API_KEY).status_code == 401
    assert fake_agent == []


def test_khach_hoi_duoc(client, fake_agent):
    resp = _post(client, WIDGET_PUBLIC_KEY)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["tier"] == "guest"


def test_khach_bi_khoa_tool(client, fake_agent):
    """Bẫy fail-open: toolset rỗng nghĩa là MỞ hết, nên phải luôn có giá trị."""
    _post(client, WIDGET_PUBLIC_KEY)
    tier = fake_agent[0]["tier"]
    assert tier.toolsets, "tầng khách không bao giờ được để toolset rỗng"
    assert tier.ignore_rules is True   # không tiêm memory của chủ sang khách


def test_admin_giu_nguyen_cau_hinh(client, fake_agent):
    _post(client, WIDGET_ADMIN_KEY)
    tier = fake_agent[0]["tier"]
    assert tier.name == "admin"
    assert tier.ignore_rules is False


def test_cau_qua_dai_bi_chan(client, fake_agent):
    resp = _post(client, WIDGET_PUBLIC_KEY, message="x" * 3000)
    assert resp.status_code == 413
    assert fake_agent == []


def test_gioi_han_tan_suat(client, fake_agent):
    codes = [_post(client, WIDGET_PUBLIC_KEY).status_code for _ in range(guest_tier().per_minute + 2)]
    assert 429 in codes
    assert codes.count(200) == guest_tier().per_minute


def test_cors_chi_mo_cho_origin_khai_bao(client, fake_agent):
    ok = _post(client, WIDGET_PUBLIC_KEY, origin=WIDGET_ORIGIN)
    assert ok.headers.get("Access-Control-Allow-Origin") == WIDGET_ORIGIN
    la = _post(client, WIDGET_PUBLIC_KEY, origin="https://ke-gia-mao.com")
    assert "Access-Control-Allow-Origin" not in la.headers


def test_cors_khong_bao_gio_gan_vao_endpoint_quan_tri(auth_client):
    resp = auth_client.get("/api/status", headers={"Origin": WIDGET_ORIGIN})
    assert "Access-Control-Allow-Origin" not in resp.headers


def test_preflight(client):
    resp = client.options(
        "/api/chat",
        headers={"Origin": WIDGET_ORIGIN, "Access-Control-Request-Method": "POST"},
    )
    assert resp.status_code == 204
    assert resp.headers["Access-Control-Allow-Origin"] == WIDGET_ORIGIN


def test_guest_tier_khong_bao_gio_rong_toolset():
    assert guest_tier("").toolsets == "rag"
    assert guest_tier("   ").toolsets == "rag"


def test_rate_limiter_dem_theo_tung_khoa():
    limiter = RateLimiter()
    assert limiter.allow("a", 1) is True
    assert limiter.allow("a", 1) is False
    assert limiter.allow("b", 1) is True   # khoá khác không bị vạ lây


def test_kin_cho_thi_tra_503_chu_khong_xep_hang(client, monkeypatch):
    """Trần đồng thời: mỗi lượt tốn ~192MB, để chạy tự do là OOM cả máy."""
    from hermes_panel.chat_service import Busy

    async def busy(*a, **kw):
        raise Busy("đang kín chỗ")

    monkeypatch.setattr("hermes_panel.routes.chat.run_guarded", busy)
    resp = _post(client, WIDGET_PUBLIC_KEY)
    assert resp.status_code == 503
    assert resp.headers.get("Retry-After") == "15"


def test_dem_theo_ip_that_khi_qua_proxy_noi_bo(proxied_client, fake_agent):
    """Sau Caddy mọi request đều từ 127.0.0.1; không tách theo XFF thì một
    khách phá là chặn hết mọi khách."""
    limit = guest_tier().per_minute
    for _ in range(limit):
        assert _post_xff(proxied_client, "1.1.1.1").status_code == 200
    assert _post_xff(proxied_client, "1.1.1.1").status_code == 429
    # Khách khác vẫn hỏi được bình thường.
    assert _post_xff(proxied_client, "2.2.2.2").status_code == 200


def test_khong_tin_xff_khi_khong_qua_proxy(client, fake_agent):
    """Gọi thẳng (không qua proxy nội bộ) thì XFF là do client bịa — bỏ qua."""
    limit = guest_tier().per_minute
    for _ in range(limit):
        assert _post_xff(client, "1.1.1.1").status_code == 200
    # Đổi XFF cũng không thoát được giới hạn.
    assert _post_xff(client, "9.9.9.9").status_code == 429


def _post_xff(client, ip):
    return client.post(
        "/api/chat",
        json={"message": "hi"},
        headers={"Authorization": f"Bearer {WIDGET_PUBLIC_KEY}", "X-Forwarded-For": ip},
    )
