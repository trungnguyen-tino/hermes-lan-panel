"""Cron + lối gọi CLI: allowlist là thứ quan trọng nhất phải giữ."""

from __future__ import annotations

import pytest

from hermes_panel.hermes_cli import ALLOWED_SUBCOMMANDS, CliError, CliResult, run_hermes


@pytest.fixture
def fake_cli(monkeypatch):
    """Ghi lại lệnh được gọi, không đụng tiến trình thật."""
    calls: list[tuple] = []

    async def fake_run(binary, home, subcommand, args=None, timeout=30.0):
        calls.append((subcommand, list(args or [])))
        return CliResult(stdout="job-1 * * * * echo hi\n", stderr="", exit_code=0)

    monkeypatch.setattr("hermes_panel.routes.cron.run_hermes", fake_run)
    return calls


def test_can_dang_nhap(client):
    assert client.get("/api/cron").status_code == 401


def test_liet_ke_job(auth_client, fake_cli):
    data = auth_client.get("/api/cron").json()["data"]
    assert data["jobs"] == ["job-1 * * * * echo hi"]
    assert fake_cli == [("cron", ["list"])]


def test_tao_job_truyen_dung_tham_so(auth_client, fake_cli):
    resp = auth_client.post(
        "/api/cron", json={"spec": "0 9 * * *", "command": "báo cáo sáng", "name": "sang"}
    )
    assert resp.status_code == 200, resp.text
    assert fake_cli == [("cron", ["create", "--spec", "0 9 * * *",
                                 "--command", "báo cáo sáng", "--name", "sang"])]


@pytest.mark.parametrize("action", ["pause", "resume", "run"])
def test_hanh_dong_hop_le(auth_client, fake_cli, action):
    assert auth_client.post(f"/api/cron/job-1/{action}").status_code == 200
    assert fake_cli == [("cron", [action, "job-1"])]


def test_hanh_dong_la_bi_chan(auth_client, fake_cli):
    assert auth_client.post("/api/cron/job-1/xoa-sach").status_code == 400
    assert fake_cli == []


def test_cli_chan_subcommand_ngoai_allowlist(auth_client):
    """Panel chạy quyền root — đây là hàng rào chính, không được thủng.

    CỐ Ý không dùng fixture fake_cli: allowlist nằm trong chính run_hermes, stub
    nó đi là test xanh mà hàng rào không hề được kiểm.
    """
    resp = auth_client.post("/api/cli", json={"subcommand": "gateway", "args": ["stop"]})
    assert resp.status_code == 400
    assert "không được phép" in resp.json()["error"]


def test_cli_chay_subcommand_hop_le(auth_client, monkeypatch):
    async def fake_run(binary, home, subcommand, args=None, timeout=30.0):
        return CliResult(stdout="0.20.5\n", stderr="", exit_code=0)

    monkeypatch.setattr("hermes_panel.routes.cron.run_hermes", fake_run)
    data = auth_client.post("/api/cli", json={"subcommand": "version"}).json()["data"]
    assert data["stdout"].strip() == "0.20.5"


@pytest.mark.asyncio
async def test_run_hermes_tu_choi_lenh_la(tmp_path):
    with pytest.raises(CliError):
        await run_hermes(tmp_path / "hermes", tmp_path, "rm", ["-rf", "/"])


def test_allowlist_khong_chua_lenh_nguy_hiem():
    assert "gateway" not in ALLOWED_SUBCOMMANDS
    assert all(" " not in c for c in ALLOWED_SUBCOMMANDS)
