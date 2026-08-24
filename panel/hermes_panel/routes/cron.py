"""Lịch chạy tự động của Hermes + lối gọi CLI có kiểm soát.

Cron của Hermes không nằm trong `.env` hay `config.yaml` mà do chính CLI quản lý,
nên panel bọc lại CLI thay vì tự đọc file — tránh việc panel và Hermes hiểu khác
nhau về cùng một job.
"""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from hermes_panel.config import Settings
from hermes_panel.deps import get_settings_dep, require_session
from hermes_panel.hermes_cli import CliError, CliResult, run_hermes
from hermes_panel.models import ApiResponse, CliRequest, CronJobRequest

logger = logging.getLogger(__name__)

router = APIRouter(tags=["cron"], dependencies=[Depends(require_session)])


async def _cron(settings: Settings, args: list[str]) -> CliResult:
    try:
        return await run_hermes(settings.hermes_bin, settings.hermes_home, "cron", args)
    except CliError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


def _as_response(result: CliResult, action: str) -> ApiResponse:
    if not result.ok:
        return ApiResponse(
            ok=False,
            error=result.stderr.strip() or f"'hermes cron {action}' trả về mã {result.exit_code}.",
            data={"stdout": result.stdout, "stderr": result.stderr},
        )
    return ApiResponse(ok=True, data={"output": result.stdout.strip()})


@router.get("/api/cron", response_model=ApiResponse)
async def list_jobs(settings: Annotated[Settings, Depends(get_settings_dep)]) -> ApiResponse:
    result = await _cron(settings, ["list"])
    if not result.ok:
        return _as_response(result, "list")
    jobs = [line for line in result.stdout.splitlines() if line.strip()]
    return ApiResponse(ok=True, data={"jobs": jobs, "raw": result.stdout})


@router.get("/api/cron/status", response_model=ApiResponse)
async def cron_status(settings: Annotated[Settings, Depends(get_settings_dep)]) -> ApiResponse:
    return _as_response(await _cron(settings, ["status"]), "status")


@router.post("/api/cron", response_model=ApiResponse)
async def create_job(
    body: CronJobRequest,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    args = ["create", "--spec", body.spec, "--command", body.command]
    if body.name:
        args += ["--name", body.name]
    return _as_response(await _cron(settings, args), "create")


@router.delete("/api/cron/{job_id}", response_model=ApiResponse)
async def remove_job(
    job_id: str,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    return _as_response(await _cron(settings, ["remove", job_id]), "remove")


@router.post("/api/cron/{job_id}/{action}", response_model=ApiResponse)
async def job_action(
    job_id: str,
    action: str,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    if action not in ("pause", "resume", "run"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chỉ nhận hành động: pause, resume, run.",
        )
    return _as_response(await _cron(settings, [action, job_id]), action)


@router.post("/api/cli", response_model=ApiResponse)
async def run_cli(
    body: CliRequest,
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> ApiResponse:
    """Chạy một subcommand `hermes` trong allowlist.

    Mở ra toàn bộ mảng quản trị mà panel chưa có giao diện riêng (skills,
    sessions, memory, tools, insights…) mà không phải viết endpoint cho từng cái.
    """
    try:
        result = await run_hermes(
            settings.hermes_bin, settings.hermes_home, body.subcommand, body.args
        )
    except CliError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return ApiResponse(
        ok=result.ok,
        data={"stdout": result.stdout, "stderr": result.stderr, "exit_code": result.exit_code},
        error=None if result.ok else result.stderr.strip() or f"Mã thoát {result.exit_code}.",
    )
