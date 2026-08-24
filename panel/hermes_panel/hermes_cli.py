"""Gọi CLI `hermes` một cách có kiểm soát.

Panel chạy quyền root nên mọi lệnh chạy ra đều là root. Vì vậy chỉ những
subcommand nằm trong allowlist mới được phép — không nhận chuỗi lệnh tự do, và
không bao giờ đi qua shell (dùng exec trực tiếp, tránh mọi trò chèn `;`, `&&`).

Đây là cách rẻ nhất để panel phủ hết chức năng quản trị của Hermes: cron, skills,
sessions, memory, tools, insights… đều là subcommand có sẵn của CLI.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

_TIMEOUT = 30.0

# Chỉ các subcommand đọc/ghi cấu hình của chính Hermes. Cố tình KHÔNG có
# `gateway` (bật/tắt dịch vụ đã có API riêng, đi qua systemd) và tuyệt đối không
# có thứ gì chạy lệnh tuỳ ý của người dùng.
ALLOWED_SUBCOMMANDS: tuple[str, ...] = (
    "version", "status", "doctor", "config", "model", "cron",
    "logs", "skills", "sessions", "memory", "tools", "insights", "auth",
)


class CliError(RuntimeError):
    pass


@dataclass(frozen=True)
class CliResult:
    stdout: str
    stderr: str
    exit_code: int

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


async def run_hermes(
    binary: Path,
    hermes_home: Path,
    subcommand: str,
    args: list[str] | None = None,
    timeout: float = _TIMEOUT,
) -> CliResult:
    if subcommand not in ALLOWED_SUBCOMMANDS:
        raise CliError(
            f"Lệnh '{subcommand}' không được phép. "
            f"Chỉ chấp nhận: {', '.join(ALLOWED_SUBCOMMANDS)}."
        )
    if not binary.exists():
        raise CliError(f"Không tìm thấy CLI hermes tại {binary}.")

    # EnvironmentFile của systemd không phải lúc nào cũng truyền HERMES_HOME
    # xuống tiến trình con; truyền tay để CLI không rơi về ~/.hermes của user
    # khác và đọc nhầm một kho cấu hình hoàn toàn khác.
    env = os.environ.copy()
    env["HERMES_HOME"] = str(hermes_home)

    proc = await asyncio.create_subprocess_exec(
        str(binary), subcommand, *(args or []),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        # Đòi tiến trình dừng tử tế trước, giết hẳn nếu nó lì.
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=5.0)
        except (asyncio.TimeoutError, ProcessLookupError):
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        return CliResult(stdout="", stderr=f"Lệnh quá thời gian chờ ({timeout:.0f}s).", exit_code=124)

    return CliResult(
        stdout=stdout.decode(errors="replace"),
        stderr=stderr.decode(errors="replace"),
        exit_code=proc.returncode if proc.returncode is not None else 1,
    )
