"""Bảng khai báo các tuỳ chọn Zalo mà panel cho phép sửa.

Cố tình dùng allowlist thay vì một endpoint `/api/env` mở tự do: `.env` còn chứa
`HERMES_PANEL_PASSWORD_HASH`, `HERMES_PANEL_API_KEY`, khoá provider… cho ghi
bừa vào đó là tự mở đường chiếm panel.

Mỗi mục khai báo kiểu dữ liệu để panel tự kiểm tra trước khi ghi, và phần mô tả
tiếng Việt để GUI hiển thị thẳng, khỏi phải tra tài liệu plugin.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Người không phải chủ được adapter đặt user_id = "zalo:<uid>" (adapter.py:2088),
# còn Hermes core so khớp allowlist với chính user_id đó và chỉ tách theo "@",
# không xử lý ":" (gateway/authz_mixin.py:759-761). Ghi uid trần vào biến này là
# bot im lặng mà không báo lỗi gì — nên panel tự thêm tiền tố hộ.
ZALO_UID_PREFIX = "zalo:"


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    help: str
    kind: str = "text"  # text | bool | int | csv | csv_uid
    group: str = "Khác"
    placeholder: str = ""
    choices: tuple[str, ...] = field(default_factory=tuple)


SETTINGS: tuple[Setting, ...] = (
    # ---- Phân quyền ------------------------------------------------------
    Setting(
        key="ZALO_PERSONAL_ALLOW_ALL_USERS",
        label="Cho tất cả dùng tool",
        help="BẬT = bất kỳ ai nhắn bot đều gọi được mọi tool. Chỉ bật khi bot "
             "chạy trong mạng kín. Trên máy công khai luôn để tắt.",
        kind="bool",
        group="Phân quyền",
    ),
    Setting(
        key="ZALO_PERSONAL_ALLOWED_USER_IDS",
        label="Nhân viên được dùng tool",
        help="Danh sách UID Zalo được gọi tool, cách nhau bởi dấu phẩy. "
             "Panel tự thêm tiền tố 'zalo:' — nhập uid trần là được.",
        kind="csv_uid",
        group="Phân quyền",
        placeholder="5678, 9012",
    ),
    Setting(
        key="ZALO_PERSONAL_ALLOWED_USERS",
        label="Ai được nhắn bot",
        help="UID được phép nhắn tin riêng cho bot (chủ luôn được). "
             "Bỏ trống = không giới hạn ở tầng này.",
        kind="csv",
        group="Phân quyền",
        placeholder="5678, 9012",
    ),
    Setting(
        key="ZALO_PERSONAL_DM_ALLOWED_USERS",
        label="Chỉ nhận tin riêng từ",
        help="Hẹp hơn mục trên, chỉ áp cho tin nhắn riêng. Bỏ trống = dùng "
             "danh sách bên trên.",
        kind="csv",
        group="Phân quyền",
    ),
    Setting(
        key="ZALO_PERSONAL_GROUP_ALLOWED",
        label="Nhóm được phép",
        help="ID các nhóm bot được hoạt động. Bỏ trống = mọi nhóm bot có mặt.",
        kind="csv",
        group="Phân quyền",
    ),
    # ---- Hành vi trong nhóm ---------------------------------------------
    Setting(
        key="ZALO_PERSONAL_REQUIRE_MENTION",
        label="Chỉ trả lời khi được nhắc tên",
        help="BẬT = trong nhóm bot chỉ nói khi bị @tag hoặc được trả lời. "
             "TẮT = bot trả lời mọi tin trong nhóm (rất dễ loạn).",
        kind="bool",
        group="Trong nhóm",
    ),
    Setting(
        key="ZALO_PERSONAL_NAME_TRIGGERS",
        label="Tên gọi kích hoạt bot",
        help="Nhắn có chứa một trong các tên này thì bot coi như được gọi, "
             "dù không @tag. Ví dụ: ông bụt, bụt",
        kind="csv",
        group="Trong nhóm",
        placeholder="ông bụt, bụt",
    ),
    Setting(
        key="ZALO_PERSONAL_GROUP_GREETING",
        label="Lời chào khi vào nhóm",
        help="Câu bot tự nhắn khi được thêm vào nhóm. Bỏ trống = không chào.",
        group="Trong nhóm",
    ),
    Setting(
        key="ZALO_PERSONAL_GROUP_CONTEXT_LIMIT",
        label="Số tin ngữ cảnh trong nhóm",
        help="Bot đọc lại bao nhiêu tin gần nhất của nhóm để hiểu ngữ cảnh. "
             "Càng lớn càng hiểu chuyện nhưng càng tốn token.",
        kind="int",
        group="Trong nhóm",
        placeholder="20",
    ),
    Setting(
        key="ZALO_PERSONAL_GROUP_CONTEXT_CHARS",
        label="Giới hạn ký tự ngữ cảnh nhóm",
        help="Chặn trên theo số ký tự cho phần ngữ cảnh nhóm.",
        kind="int",
        group="Trong nhóm",
    ),
    # ---- Xưng hô ---------------------------------------------------------
    Setting(
        key="ZALO_OWNER_NICKNAME",
        label="Bot gọi chủ là",
        help="Cách bot xưng hô với chủ tài khoản. Mặc định: sếp",
        group="Xưng hô",
        placeholder="sếp",
    ),
    Setting(
        key="ZALO_OWNER_NAME",
        label="Tên thật cần che",
        help="Nếu bot lỡ nhắc tên thật của chủ thì tự che đi. Bỏ trống = không che.",
        group="Xưng hô",
    ),
    # ---- Vận hành --------------------------------------------------------
    Setting(
        key="ZALO_PERSONAL_INBOUND_DEBOUNCE_SECONDS",
        label="Gộp tin nhắn liên tiếp (giây)",
        help="Người dùng nhắn liền mấy tin ngắn thì bot chờ ngần này giây rồi "
             "trả lời một lần, thay vì trả lời từng tin.",
        kind="int",
        group="Vận hành",
        placeholder="3",
    ),
    Setting(
        key="ZALO_PERSONAL_WATCHDOG_INTERVAL",
        label="Chu kỳ tự kiểm tra (giây)",
        help="Bao lâu kiểm tra sidecar một lần để phát hiện mất kết nối.",
        kind="int",
        group="Vận hành",
    ),
    Setting(
        key="ZALO_PERSONAL_WATCHDOG_FAILS",
        label="Số lần lỗi thì khởi động lại",
        help="Quá số lần kiểm tra thất bại này thì tự bật lại sidecar.",
        kind="int",
        group="Vận hành",
    ),
    Setting(
        key="ZALO_PERSONAL_BACKFILL_ON_START",
        label="Đọc tin cũ khi khởi động",
        help="BẬT = lúc bot vừa lên sẽ đọc lại các tin nhắn lỡ trong lúc tắt.",
        kind="bool",
        group="Vận hành",
    ),
    Setting(
        key="ZALO_PERSONAL_BACKFILL_COUNT",
        label="Số tin cũ đọc lại",
        help="Đọc tối đa bao nhiêu tin mỗi hội thoại khi bật mục trên.",
        kind="int",
        group="Vận hành",
    ),
    Setting(
        key="ZALO_PERSONAL_SIDECAR_PORT",
        label="Cổng sidecar",
        help="Cổng Node.js của sidecar Zalo. Chỉ đổi khi bị trùng cổng.",
        kind="int",
        group="Vận hành",
        placeholder="3838",
    ),
)

BY_KEY = {s.key: s for s in SETTINGS}
GROUPS = tuple(dict.fromkeys(s.group for s in SETTINGS))


def normalize(setting: Setting, raw: str) -> str:
    """Chuẩn hoá giá trị người dùng nhập về đúng dạng plugin mong đợi."""
    value = (raw or "").strip()
    if setting.kind == "bool":
        return "true" if value.lower() in ("true", "1", "yes", "on") else "false"
    if setting.kind == "int":
        if not value:
            return ""
        if not value.lstrip("-").isdigit():
            raise ValueError(f"{setting.label}: phải là số nguyên.")
        return value
    if setting.kind in ("csv", "csv_uid"):
        parts = [p.strip() for p in value.replace(";", ",").split(",") if p.strip()]
        if setting.kind == "csv_uid":
            parts = [p if p.startswith(ZALO_UID_PREFIX) else ZALO_UID_PREFIX + p for p in parts]
        return ",".join(parts)
    return value


def display(setting: Setting, stored: str) -> str:
    """Bỏ tiền tố kỹ thuật khi đưa lên GUI cho đỡ rối mắt."""
    if setting.kind == "csv_uid" and stored:
        return ",".join(p[len(ZALO_UID_PREFIX):] if p.startswith(ZALO_UID_PREFIX) else p
                        for p in stored.split(","))
    return stored
