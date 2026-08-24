"""Chạy agent một lượt để phục vụ widget chat, chia hai tầng quyền.

Hai tầng vì hai mối đe doạ khác nhau: tầng admin là người nhà đã xác thực, tầng
khách là người lạ trên Internet gõ gì cũng được.

Ba điều về `hermes -z` bắt buộc phải biết trước khi mở ra ngoài (đọc từ
`hermes_cli/oneshot.py` trên máy thật):

1. `-z` chạy với `HERMES_YOLO_MODE=1` — MỌI lệnh gọi tool đều tự động được
   duyệt, không có bước hỏi lại. Tool nào bật là agent dùng được ngay.
2. Không truyền `--toolsets`, hoặc truyền chuỗi rỗng, thì nó **không phải là
   "không có tool"** mà là "dùng đúng bộ tool người dùng đã cấu hình"
   (`_normalize_toolsets` trả None khi rỗng → rơi về mặc định). Đây là fail-open:
   định khoá tool cho khách mà lại mở toàn bộ.
3. Mặc định nó vẫn tiêm memory / AGENTS.md / skill như một lượt chat thường —
   tức là ngữ cảnh nội bộ của chủ sẽ lọt sang phiên của khách.

Nên tầng khách luôn: toolset chỉ định tường minh (mặc định `rag` — tên MCP
server cũng là toolset hợp lệ) + `--ignore-rules`.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

CHAT_TIMEOUT = 180.0

# Mỗi lượt `hermes -z` là một tiến trình Python riêng, đo thực tế ~192MB và
# ~12s. Trên VPS 4GB, chừng 10 lượt đồng thời là hết RAM và cả máy đứng — kể cả
# gateway Zalo. Thà từ chối sớm và lịch sự còn hơn để OOM giết dịch vụ khác.
MAX_CONCURRENT = 3


@dataclass(frozen=True)
class Tier:
    name: str
    toolsets: str          # rỗng = dùng cấu hình sẵn có (CHỈ dành cho tầng admin)
    ignore_rules: bool
    max_chars: int
    per_minute: int


def guest_tier(toolsets: str = "rag") -> Tier:
    return Tier(
        name="guest",
        # Không bao giờ để rỗng: rỗng = mở toàn bộ tool đã cấu hình.
        toolsets=toolsets.strip() or "rag",
        ignore_rules=True,
        max_chars=2000,
        per_minute=6,
    )


def admin_tier(toolsets: str = "") -> Tier:
    return Tier(
        name="admin",
        toolsets=toolsets.strip(),
        ignore_rules=False,
        max_chars=20000,
        per_minute=30,
    )


class RateLimiter:
    """Đếm theo cửa sổ trượt 60 giây cho từng khoá (thường là IP).

    Cố ý giữ trong bộ nhớ tiến trình: panel chạy một worker, và mất bộ đếm khi
    khởi động lại là chấp nhận được — đổi lại không phải thêm Redis.
    """

    def __init__(self, window: float = 60.0) -> None:
        self._window = window
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str, limit: int) -> bool:
        now = time.monotonic()
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] > self._window:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True

    def retry_after(self, key: str) -> int:
        hits = self._hits.get(key)
        if not hits:
            return 0
        return max(1, int(self._window - (time.monotonic() - hits[0])) + 1)


class ChatError(RuntimeError):
    pass


class Busy(RuntimeError):
    """Đã kín chỗ — người gọi nên thử lại sau, không phải lỗi hệ thống."""


@lru_cache(maxsize=1)
def _slots() -> asyncio.Semaphore:
    return asyncio.Semaphore(MAX_CONCURRENT)


async def run_guarded(
    binary: Path, hermes_home: Path, prompt: str, tier: Tier, timeout: float = CHAT_TIMEOUT
) -> str:
    """Như ask_agent nhưng chặn trần số lượt chạy đồng thời.

    Không xếp hàng chờ: khách đợi 12 giây đã là nhiều, đợi thêm cả hàng đợi thì
    họ bấm lại và làm mọi thứ tệ hơn. Từ chối ngay để họ biết mà thử lại sau.
    """
    if _slots().locked():
        raise Busy("Đang có nhiều người hỏi cùng lúc, thử lại sau ít giây nhé.")
    async with _slots():
        return await ask_agent(binary, hermes_home, prompt, tier, timeout)


async def ask_agent(
    binary: Path,
    hermes_home: Path,
    prompt: str,
    tier: Tier,
    timeout: float = CHAT_TIMEOUT,
) -> str:
    """Gửi một câu hỏi, trả về đúng phần trả lời cuối của agent."""
    if not binary.exists():
        raise ChatError(f"Không tìm thấy CLI hermes tại {binary}.")

    args = [str(binary), "-z", prompt]
    if tier.toolsets:
        args += ["--toolsets", tier.toolsets]
    if tier.ignore_rules:
        # Chặn tiêm AGENTS.md / memory / skill của chủ vào phiên của khách lạ.
        args.append("--ignore-rules")

    env = os.environ.copy()
    env["HERMES_HOME"] = str(hermes_home)

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        # Tool đọc/ghi file lấy CWD làm gốc. Panel chạy root nên đừng bao giờ
        # để nó là thư mục cài đặt — trỏ vào HERMES_HOME cho gọn phạm vi.
        cwd=str(hermes_home),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        raise ChatError(f"Agent trả lời quá {timeout:.0f} giây, đã huỷ.")

    if proc.returncode != 0:
        detail = stderr.decode(errors="replace").strip().splitlines()
        reason = detail[-1] if detail else f"mã thoát {proc.returncode}"
        logger.error("hermes -z lỗi (%s): %s", tier.name, reason)
        # Không ném nguyên văn stderr ra ngoài: nó có thể chứa đường dẫn, tên
        # provider, thậm chí một phần khoá API.
        raise ChatError("Agent chưa trả lời được. Kiểm tra cấu hình model trong panel.")

    answer = stdout.decode(errors="replace").strip()
    if not answer:
        raise ChatError("Agent trả về câu rỗng.")
    return answer
