"""Chế độ `tino-mgmt`: nhà cung cấp, model và API key theo hồ sơ.

- Danh mục provider/model: lấy từ `/api/providers` của hermes-mgmt (các file
  mẫu `/etc/hermes/config/*.json` Tino cài sẵn). Bản Hermes do Tino cài không có
  venv `python` cạnh lệnh `hermes`, nên cách đọc danh mục của `hermes_catalog`
  không chạy được trên máy này.
- Hồ sơ `default`: đọc/ghi model và API key qua hermes-mgmt.
- Hồ sơ phụ: panel tự ghi `config.yaml` của hồ sơ (dùng lại `hermes_config`,
  có sao lưu). API key của hồ sơ phụ không sửa từ panel.

Dạng dữ liệu giống `routes/model.py` để giao diện dùng chung.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from hermes_panel import mgmt, profiles
from hermes_panel.codex_auth import sync_active_provider
from hermes_panel.config import Settings
from hermes_panel.deps import get_settings_dep, require_session
from hermes_panel.envfile import mask_value, read_env
from hermes_panel.hermes_config import config_path, get_model, set_model
from hermes_panel.models import ApiKeyRequest, ApiResponse, ModelRequest
from hermes_panel.profiles import Profile, get_profile

router = APIRouter(tags=["tino-model"], dependencies=[Depends(require_session)])

SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
ProfileDep = Annotated[Profile, Depends(get_profile)]

_ENV_KEY_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")


async def _catalog(settings: Settings) -> list[dict]:
    """File mẫu của Tino → cùng dạng danh mục mà giao diện đang dùng."""
    entries = []
    for template in await mgmt.call(settings, "GET", "/api/providers") or []:
        cfg = template.get("config") if isinstance(template, dict) else None
        if not isinstance(cfg, dict) or not cfg.get("provider"):
            continue
        oauth = bool(cfg.get("auth_mode"))
        entries.append({
            "id": str(cfg["provider"]),
            "label": str(cfg.get("display_name") or cfg["provider"]),
            "description": "",
            "auth_type": str(cfg.get("auth_mode") or "api_key"),
            "tab": "accounts" if oauth else "keys",
            "env_key": "" if oauth else str(cfg.get("env_var") or ""),
            "signup_url": "",
            "models": [str(m) for m in cfg.get("models") or [] if isinstance(m, str)],
            "default_model": str(cfg.get("default_model") or ""),
        })
    return entries


async def _current(settings: Settings, profile: Profile) -> dict:
    if not profile.is_default:
        return get_model(profile.home)
    config = await mgmt.call(settings, "GET", "/api/config") or {}
    model = config.get("model") if isinstance(config.get("model"), dict) else {}
    return {"provider": str(model.get("provider") or ""), "model": str(model.get("default") or "")}


async def _masked_env(settings: Settings, profile: Profile) -> dict[str, str]:
    if profile.is_default:
        return {str(k): str(v) for k, v in (await mgmt.call(settings, "GET", "/api/env") or {}).items()}
    return {k: mask_value(k, v) for k, v in read_env(profile.env_file).items()}


def _secondary_key_error(profile: Profile) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"API key của hồ sơ {profile.name} nằm trong .env của hồ sơ đó; panel chưa sửa được.",
    )


async def _env_key(settings: Settings, provider: str) -> str:
    """Biến chứa API key theo đúng file mẫu của Tino (google → GEMINI_API_KEY)."""
    for entry in await _catalog(settings):
        if entry["id"] == provider and entry["env_key"]:
            return entry["env_key"]
    key = f"{provider.upper().replace('-', '_')}_API_KEY"
    if not _ENV_KEY_RE.match(key):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tên nhà cung cấp không hợp lệ.")
    return key


@router.get("/api/providers", response_model=ApiResponse)
async def list_providers(settings: SettingsDep, profile: ProfileDep) -> ApiResponse:
    env = await _masked_env(settings, profile)
    providers = []
    for entry in await _catalog(settings):
        value = env.get(entry["env_key"], "") if entry["env_key"] else ""
        providers.append({
            **{k: v for k, v in entry.items() if k not in ("models", "default_model")},
            "key_set": bool(value),
            "key_masked": value,
        })
    return ApiResponse(ok=True, data={"providers": providers, "current": await _current(settings, profile)})


@router.get("/api/models", response_model=ApiResponse)
async def list_models(
    settings: SettingsDep,
    provider: str = Query(...),
    refresh: bool = Query(default=False),
) -> ApiResponse:
    for entry in await _catalog(settings):
        if entry["id"] == provider.strip():
            return ApiResponse(ok=True, data={
                "provider": provider, "models": entry["models"], "default": entry["default_model"],
            })
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Không có nhà cung cấp '{provider}' trong danh mục của Tino.",
    )


@router.get("/api/model", response_model=ApiResponse)
async def read_model(settings: SettingsDep, profile: ProfileDep) -> ApiResponse:
    return ApiResponse(ok=True, data=await _current(settings, profile))


@router.put("/api/model", response_model=ApiResponse)
async def update_model(
    body: ModelRequest,
    background_tasks: BackgroundTasks,
    settings: SettingsDep,
    profile: ProfileDep,
) -> ApiResponse:
    provider, model = body.provider.strip(), body.model.strip()
    if profile.is_default:
        data = await mgmt.call(
            settings, "PUT", "/api/config/provider", json={"provider": provider, "model": model},
            timeout=mgmt.SLOW_TIMEOUT,
        )
        return ApiResponse(ok=True, data=data)

    profiles.backup_file(config_path(profile.home))
    result = set_model(profile.home, provider, model)
    # auth.json của hồ sơ (nếu có) được Hermes ưu tiên hơn config.yaml.
    sync_active_provider(profile.home, result["provider"])
    background_tasks.add_task(mgmt.restart_gateway, settings)
    return ApiResponse(ok=True, data=result)


@router.put("/api/api-key", response_model=ApiResponse)
async def save_api_key(body: ApiKeyRequest, settings: SettingsDep, profile: ProfileDep) -> ApiResponse:
    if not profile.is_default:
        raise _secondary_key_error(profile)
    provider = body.provider.strip()
    key = await _env_key(settings, provider)
    # /api/env/{key} của hermes-mgmt ghi cả hai kho .env rồi tự khởi động lại gateway.
    await mgmt.call(
        settings, "PUT", f"/api/env/{key}", json={"value": body.api_key.strip()},
        timeout=mgmt.SLOW_TIMEOUT,
    )
    return ApiResponse(ok=True, data={"provider": provider, "key": key})


@router.delete("/api/api-key", response_model=ApiResponse)
async def remove_api_key(
    settings: SettingsDep,
    profile: ProfileDep,
    provider: str = Query(...),
) -> ApiResponse:
    if not profile.is_default:
        raise _secondary_key_error(profile)
    key = await _env_key(settings, provider.strip())
    data = await mgmt.call(settings, "DELETE", f"/api/env/{key}") or {}
    return ApiResponse(ok=True, data={"removed": bool(data.get("removed")), "key": key})
