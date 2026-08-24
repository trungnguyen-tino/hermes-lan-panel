"""Shared response envelope + request schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ApiResponse(BaseModel):
    ok: bool = True
    data: Any | None = None
    error: str | None = None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ModelRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    model: str = Field(default="", max_length=128)


class ApiKeyRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    api_key: str = Field(min_length=1, max_length=512)


class OwnerRequest(BaseModel):
    phone: str = Field(default="", max_length=32)
    uid: str = Field(default="", max_length=64)


class ChatModeRequest(BaseModel):
    chat_id: str = Field(min_length=1, max_length=64)
    mode: str = Field(min_length=1, max_length=32)


class FriendRequest(BaseModel):
    uid: str = Field(default="", max_length=64)
    phone: str = Field(default="", max_length=32)
    message: str = Field(default="", max_length=500)


class CronJobRequest(BaseModel):
    spec: str = Field(min_length=1, max_length=128)
    command: str = Field(min_length=1, max_length=2000)
    name: str = Field(default="", max_length=128)


class CliRequest(BaseModel):
    subcommand: str = Field(min_length=1, max_length=32)
    args: list[str] = Field(default_factory=list, max_length=32)


class ChannelRequest(BaseModel):
    token: str = Field(default="", max_length=512)
    extras: dict[str, str] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
