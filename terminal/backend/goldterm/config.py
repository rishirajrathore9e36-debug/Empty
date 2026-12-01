"""Settings from the environment, with the safe choice as every default.

Nothing here can turn live trading on by itself. GT_ALLOW_LIVE only makes the live-capable
modes selectable. Arming (see safety.kernel) is a separate, expiring, per-session step.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional, Tuple

from .safety.modes import LIVE_CAPABLE, Mode, parse_mode

MIN_ADMIN_TOKEN_LENGTH = 16
DEFAULT_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


class ConfigError(ValueError):
    """An invalid setting. The server refuses to start instead of guessing."""


def _flag(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError("%s must be true or false, got %r" % (name, raw))


def _number(env: Mapping[str, str], name: str, default, cast):
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return cast(raw.strip())
    except ValueError:
        raise ConfigError("%s must be a number, got %r" % (name, raw)) from None


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./goldterm.db"
    default_mode: Mode = Mode.PAPER
    allow_live: bool = False
    allow_real_account: bool = False
    admin_token: Optional[str] = field(default=None, repr=False)
    arm_ttl_seconds: int = 900
    arm_code_ttl_seconds: int = 120
    arm_max_attempts: int = 5
    allowed_origins: Tuple[str, ...] = DEFAULT_ORIGINS
    ws_heartbeat_seconds: float = 15.0
    legacy_root: Optional[Path] = None

    def __post_init__(self) -> None:
        if self.default_mode in LIVE_CAPABLE:
            raise ConfigError("the default mode may not be live-capable; live trading must be selected explicitly")
        if self.admin_token is not None and len(self.admin_token) < MIN_ADMIN_TOKEN_LENGTH:
            raise ConfigError("GT_ADMIN_TOKEN must be at least %d characters" % MIN_ADMIN_TOKEN_LENGTH)
        if not 1 <= self.arm_ttl_seconds <= 86400:
            raise ConfigError("GT_ARM_TTL_SECONDS must be between 1 and 86400")
        if not 10 <= self.arm_code_ttl_seconds <= 3600:
            raise ConfigError("GT_ARM_CODE_TTL_SECONDS must be between 10 and 3600")
        if not 1 <= self.arm_max_attempts <= 20:
            raise ConfigError("GT_ARM_MAX_ATTEMPTS must be between 1 and 20")
        if not 0.05 <= self.ws_heartbeat_seconds <= 300:
            raise ConfigError("GT_WS_HEARTBEAT_SECONDS must be between 0.05 and 300")
        for origin in self.allowed_origins:
            if not origin.startswith(("http://", "https://")) or origin.endswith("/"):
                raise ConfigError("GT_ALLOWED_ORIGINS entries must look like http://host:port, got %r" % origin)

    @classmethod
    def from_env(cls, environ: Optional[Mapping[str, str]] = None) -> "Settings":
        env = os.environ if environ is None else environ
        d = cls()
        raw_mode = (env.get("GT_DEFAULT_MODE") or "").strip().lower()
        try:
            mode = parse_mode(raw_mode) if raw_mode else d.default_mode
        except ValueError as exc:
            raise ConfigError("GT_DEFAULT_MODE: %s" % exc) from None
        raw_origins = (env.get("GT_ALLOWED_ORIGINS") or "").strip()
        origins = tuple(o.strip() for o in raw_origins.split(",") if o.strip()) if raw_origins else d.allowed_origins
        raw_legacy = (env.get("GT_LEGACY_ROOT") or "").strip()
        return cls(
            database_url=(env.get("GT_DATABASE_URL") or d.database_url).strip(),
            default_mode=mode,
            allow_live=_flag(env, "GT_ALLOW_LIVE", d.allow_live),
            allow_real_account=_flag(env, "GT_ALLOW_REAL_ACCOUNT", d.allow_real_account),
            admin_token=(env.get("GT_ADMIN_TOKEN") or "").strip() or None,
            arm_ttl_seconds=_number(env, "GT_ARM_TTL_SECONDS", d.arm_ttl_seconds, int),
            arm_code_ttl_seconds=_number(env, "GT_ARM_CODE_TTL_SECONDS", d.arm_code_ttl_seconds, int),
            arm_max_attempts=_number(env, "GT_ARM_MAX_ATTEMPTS", d.arm_max_attempts, int),
            allowed_origins=origins,
            ws_heartbeat_seconds=_number(env, "GT_WS_HEARTBEAT_SECONDS", d.ws_heartbeat_seconds, float),
            legacy_root=Path(raw_legacy) if raw_legacy else None,
        )
