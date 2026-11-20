"""Chế độ `tino-mgmt`: danh sách hồ sơ, khoá `.env` của hồ sơ phụ, kênh chat theo hồ sơ.

- Hồ sơ `default`: kênh chat đi qua `/api/channels` của hermes-mgmt.
- Hồ sơ phụ: panel tự ghi `.env` của hồ sơ (chỉ các khoá trong
  `profiles.OWNED_KEYS`, có sao lưu), rồi nhờ hermes-mgmt khởi động lại gateway.
  Hồ sơ phụ hiện chỉ có Telegram.

Dạng dữ liệu trả về giống `routes/channels.py` để giao diện dùng chung.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field

from hermes_panel import mgmt, profiles
from hermes_panel.config import Settings
from hermes_panel.deps import get_settings_dep, require_session
from hermes_panel.envfile import mask_value, read_env
from hermes_panel.models import ApiResponse, ChannelRequest
from hermes_panel.profiles import Profile, get_profile
from hermes_panel.routes.channels import CHANNELS

router = APIRouter(tags=["tino-channels"], dependencies=[Depends(require_session)])

SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
ProfileDep = Annotated[Profile, Depends(get_profile)]

_SECONDARY_CHANNELS = ("telegram",)


class ProfileEnvRequest(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)


def _bad_request(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)


def _channel(channel: str) -> dict:
    cfg = CHANNELS.get(channel)
    if not cfg:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không có kênh '{channel}'. Hợp lệ: {', '.join(sorted(CHANNELS))}.",
        )
    return cfg


def _write(settings: Settings, profile: Profile, values: dict[str, str]) -> list[str]:
    try:
        return profiles.write_owned(settings, profile, values)
    except ValueError as exc:
        raise _bad_request(str(exc))


# ─── Hồ sơ ───────────────────────────────────────────────────────────────


@router.get("/api/profiles", response_model=ApiResponse)
async def list_profiles(settings: SettingsDep) -> ApiResponse:
    items = [
        {"name": name, "managed_by": "hermes-mgmt" if name == profiles.DEFAULT else "panel"}
        for name in profiles.list_profiles(settings)
    ]
    return ApiResponse(ok=True, data={"profiles": items, "default": profiles.DEFAULT})


@router.get("/api/profile-env", response_model=ApiResponse)
async def get_profile_env(profile: ProfileDep) -> ApiResponse:
    profiles.require_secondary(profile)
    values = profiles.read_owned(profile)
    items = [
        {"key": k.key, "label": k.label, "kind": k.kind, "group": k.group, "help": k.help,
         "value": values[k.key]}
        for k in profiles.OWNED_KEYS
    ]
    return ApiResponse(ok=True, data={"profile": profile.name, "items": items})


@router.put("/api/profile-env", response_model=ApiResponse)
async def put_profile_env(
    body: ProfileEnvRequest,
    background_tasks: BackgroundTasks,
    settings: SettingsDep,
    profile: ProfileDep,
) -> ApiResponse:
    profiles.require_secondary(profile)
    if not body.values:
        raise _bad_request("Không có giá trị nào được gửi lên.")
    # Khoá bí mật hiển thị dạng che; gửi lại nguyên giá trị che = giữ nguyên.
    shown = profiles.read_owned(profile)
    values = {k: v for k, v in body.values.items() if not (v and v == shown.get(k))}
    changed = _write(settings, profile, values)
    if changed:
        background_tasks.add_task(mgmt.restart_gateway, settings)
    return ApiResponse(ok=True, data={"profile": profile.name, "saved": changed,
                                      "restarting": bool(changed)})


# ─── Kênh chat ───────────────────────────────────────────────────────────


async def _mgmt_env(settings: Settings) -> dict[str, str]:
    """Env đã che của hermes-mgmt (gộp /opt/hermes/.env + HERMES_HOME/.env)."""
    data = await mgmt.call(settings, "GET", "/api/env")
    return {str(k): str(v) for k, v in (data or {}).items()}


@router.get("/api/channels", response_model=ApiResponse)
async def list_channels(settings: SettingsDep, profile: ProfileDep) -> ApiResponse:
    if profile.is_default:
        listed = {c.get("channel"): c for c in await mgmt.call(settings, "GET", "/api/channels") or []}
        env = await _mgmt_env(settings)
        channels = []
        for slug, cfg in CHANNELS.items():
            item = listed.get(slug) or {}
            channels.append({
                "channel": slug, "label": cfg["label"], "hint": cfg["hint"],
                "enabled": bool(item.get("enabled")), "env_var": cfg["primary"],
                "value": item.get("value") or "",
                # hermes-mgmt đã che khoá bí mật; gửi ngược giá trị che = giữ nguyên.
                "extras": {k: env.get(k, "") for k in cfg["extras"]},
            })
        return ApiResponse(ok=True, data={"channels": channels})

    env = read_env(profile.env_file)
    token = env.get(profiles.TELEGRAM_TOKEN_KEY, "").strip()
    cfg = CHANNELS["telegram"]
    return ApiResponse(ok=True, data={"channels": [{
        "channel": "telegram", "label": cfg["label"], "hint": cfg["hint"],
        "enabled": bool(token), "env_var": profiles.TELEGRAM_TOKEN_KEY,
        "value": mask_value(profiles.TELEGRAM_TOKEN_KEY, token) if token else "",
        "extras": {profiles.TELEGRAM_USERS_KEY: env.get(profiles.TELEGRAM_USERS_KEY, "")},
    }]})


async def _set_default_channel(settings: Settings, channel: str, cfg: dict, body: ChannelRequest) -> None:
    extras = {k.upper(): v.strip() for k, v in body.extras.items()}
    unknown = sorted(set(extras) - set(cfg["extras"]))
    if unknown:
        raise _bad_request(f"Không cho phép ghi khoá: {', '.join(unknown)}")
    current = await _mgmt_env(settings)
    payload: dict = {"token": body.token.strip()}
    if channel == "telegram":
        # hermes-mgmt XOÁ danh sách người được nhắn khi không gửi allowed_users,
        # nên luôn gửi: giá trị mới nếu có, không thì giá trị đang có.
        raw = extras.pop(profiles.TELEGRAM_USERS_KEY, current.get(profiles.TELEGRAM_USERS_KEY, ""))
        payload["allowed_users"] = [u.strip() for u in raw.split(",") if u.strip()]
    extra, to_delete = {}, []
    for key, value in extras.items():
        if value == current.get(key, ""):
            continue  # không đổi (gồm cả giá trị che gửi ngược lại)
        if value:
            extra[key] = value
        elif key in current:
            to_delete.append(key)  # để trống = xoá hẳn khoá, giống chế độ local
    if extra:
        payload["extra"] = extra
    await mgmt.call(settings, "PUT", f"/api/channels/{channel}", json=payload)
    for key in to_delete:
        await mgmt.call(settings, "DELETE", f"/api/env/{key}")


@router.put("/api/channels/{channel}", response_model=ApiResponse)
async def set_channel(
    channel: str,
    body: ChannelRequest,
    background_tasks: BackgroundTasks,
    settings: SettingsDep,
    profile: ProfileDep,
) -> ApiResponse:
    cfg = _channel(channel)
    if not body.token.strip():
        raise _bad_request(f"Cần {cfg['primary']} để bật kênh {cfg['label']}.")

    if profile.is_default:
        await _set_default_channel(settings, channel, cfg, body)
        return ApiResponse(ok=True, data={"channel": channel, "enabled": True})

    if channel not in _SECONDARY_CHANNELS:
        raise _bad_request(f"Hồ sơ {profile.name} hiện chỉ cấu hình được Telegram.")
    extras = {k.upper(): v for k, v in body.extras.items()}
    unknown = sorted(set(extras) - {profiles.TELEGRAM_USERS_KEY})
    if unknown:
        raise _bad_request(f"Không cho phép ghi khoá: {', '.join(unknown)}")
    values = {profiles.TELEGRAM_TOKEN_KEY: body.token.strip(), **extras}
    if _write(settings, profile, values):
        background_tasks.add_task(mgmt.restart_gateway, settings)
    return ApiResponse(ok=True, data={"channel": channel, "enabled": True, "profile": profile.name})


@router.delete("/api/channels/{channel}", response_model=ApiResponse)
async def delete_channel(
    channel: str,
    background_tasks: BackgroundTasks,
    settings: SettingsDep,
    profile: ProfileDep,
) -> ApiResponse:
    _channel(channel)
    if profile.is_default:
        data = await mgmt.call(settings, "DELETE", f"/api/channels/{channel}") or {}
        return ApiResponse(ok=True, data={"channel": channel, "removed": data.get("removed_keys", [])})

    if channel not in _SECONDARY_CHANNELS:
        raise _bad_request(f"Hồ sơ {profile.name} hiện chỉ cấu hình được Telegram.")
    removed = _write(settings, profile, {profiles.TELEGRAM_TOKEN_KEY: "", profiles.TELEGRAM_USERS_KEY: ""})
    if removed:
        background_tasks.add_task(mgmt.restart_gateway, settings)
    return ApiResponse(ok=True, data={"channel": channel, "removed": removed, "profile": profile.name})
