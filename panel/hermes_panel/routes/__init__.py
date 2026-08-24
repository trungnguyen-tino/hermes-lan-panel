"""Router registry — imported by the app factory."""

from hermes_panel.routes.channels import router as channels_router
from hermes_panel.routes.chat import router as chat_router
from hermes_panel.routes.codex import router as codex_router
from hermes_panel.routes.cron import router as cron_router
from hermes_panel.routes.model import router as model_router
from hermes_panel.routes.session import router as session_router
from hermes_panel.routes.system import router as system_router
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

__all__ = ["all_routers"]
