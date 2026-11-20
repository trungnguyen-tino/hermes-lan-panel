"""Router registry — imported by the app factory."""

from hermes_panel.routes.channels import router as channels_router
from hermes_panel.routes.chat import router as chat_router
from hermes_panel.routes.codex import router as codex_router
from hermes_panel.routes.cron import router as cron_router
from hermes_panel.routes.model import router as model_router
from hermes_panel.routes.session import router as session_router
from hermes_panel.routes.system import router as system_router
from hermes_panel.routes.tino_channels import router as tino_channels_router
from hermes_panel.routes.tino_model import router as tino_model_router
from hermes_panel.routes.tino_system import router as tino_system_router
from hermes_panel.routes.tino_zalo import router as tino_zalo_router
from hermes_panel.routes.zalo import router as zalo_router
from hermes_panel.routes.zalo_config import router as zalo_config_router
from hermes_panel.routes.zalo_runtime import router as zalo_runtime_router

all_routers = [
    session_router,
    system_router,
    codex_router,
    channels_router,
    chat_router,
    cron_router,
    zalo_router,
    zalo_config_router,
    zalo_runtime_router,
    model_router,
]

# Chế độ tino-mgmt: chỉ những trang trong phạm vi (tổng quan, ChatGPT, Zalo,
# kênh chat, model, nhật ký). Lịch tự động, lệnh Hermes, Zalo nâng cao và API
# chat không có ở đây — bản local của chúng ghi thẳng vào .env/systemd của máy,
# đụng vào phần hermes-mgmt đang quản lý.
tino_routers = [
    session_router,
    tino_system_router,
    tino_channels_router,
    tino_model_router,
    tino_zalo_router,
]

__all__ = ["all_routers", "tino_routers"]
