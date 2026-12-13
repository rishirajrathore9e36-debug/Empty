"""Settings from the environment, with the safe choice as every default.

Nothing here can turn live trading on by itself. GT_ALLOW_LIVE only makes the live-capable
modes selectable. Arming (see safety.kernel) is a separate, expiring, per-session step.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from .safety.modes import LIVE_CAPABLE, Mode, parse_mode

MIN_ADMIN_TOKEN_LENGTH = 16
# 5173 is the Vite dev server. 8000 is the backend itself, which serves the built dashboard when
# GT_FRONTEND_DIR is set. A page from any other origin cannot read the activity stream.
DEFAULT_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000")

MIN_BRIDGE_KEY_LENGTH = 32
TIMEFRAMES = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")
_SYMBOL_RE = re.compile(r"^[A-Za-z0-9._#@-]{1,32}$")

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
    # Folder with the built dashboard (index.html). None: the backend serves the API only.
    frontend_dir: Optional[Path] = None
    # --- market data (Stage 3). Both bridge settings are needed together; with neither, the market
    # data layer reports "not_configured" and nothing is shown or estimated.
    bridge_url: Optional[str] = None
    bridge_key: Optional[str] = field(default=None, repr=False)
    symbol: str = "XAUUSD"
    tick_fresh_seconds: float = 10.0
    tick_stale_seconds: float = 60.0
    bridge_timeout_seconds: float = 5.0
    market_poll_seconds: float = 5.0
    candle_sync_seconds: float = 60.0
    candle_timeframes: Tuple[str, ...] = ("M1", "M5", "M15", "H1", "H4", "D1")
    candle_backfill: int = 1000
    # --- technical analysis (Stage 5). How much each timeframe counts in the overall bias, written like
    # "D1:0.30,H4:0.25,H1:0.20,M15:0.15,M5:0.10". Empty means those defaults. Only the ratio matters.
    mtf_weights: str = ""
    # --- macro intelligence (Stage 6). "none" means no data provider: every macro value shows as unavailable.
    # "fred" reads the FRED web API and needs the person's own free key. The key stays in the local settings.
    macro_provider: str = "none"
    fred_api_key: Optional[str] = field(default=None, repr=False)
    # a CSV the person supplies (columns in terminal/docs/macro.md). Nothing is built in and nothing is guessed.
    calendar_file: Optional[Path] = None
    macro_refresh_seconds: float = 900.0
    calendar_max_age_days: float = 7.0
    # the window around scheduled releases in which trading is restricted
    news_before_minutes: int = 30
    news_after_minutes: int = 30
    news_impacts: Tuple[str, ...] = ("high",)
    news_categories: Tuple[str, ...] = ()
    news_horizon_hours: int = 24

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
        if self.frontend_dir is not None and not (self.frontend_dir / "index.html").is_file():
            raise ConfigError("GT_FRONTEND_DIR must be a folder that contains index.html "
                              "(build it with: npm run build, in terminal/frontend)")
        self._check_market()
        self._check_analysis()
        self._check_macro()
        for origin in self.allowed_origins:
            if not origin.startswith(("http://", "https://")) or origin.endswith("/"):
                raise ConfigError("GT_ALLOWED_ORIGINS entries must look like http://host:port, got %r" % origin)

    def _check_market(self) -> None:
        if (self.bridge_url is None) != (self.bridge_key is None):
            raise ConfigError("GT_BRIDGE_URL and GT_BRIDGE_READ_KEY must be set together")
        if self.bridge_url is not None:
            parts = urlsplit(self.bridge_url)
            if (parts.scheme not in ("http", "https") or not parts.hostname or parts.path not in ("", "/")
                    or parts.query or parts.fragment or parts.username):
                raise ConfigError("GT_BRIDGE_URL must look like http://192.168.1.10:8765")
            if len(self.bridge_key or "") < MIN_BRIDGE_KEY_LENGTH:
                raise ConfigError("GT_BRIDGE_READ_KEY must be at least %d characters" % MIN_BRIDGE_KEY_LENGTH)
        if not _SYMBOL_RE.match(self.symbol):
            raise ConfigError("GT_SYMBOL must be a broker symbol name such as XAUUSD-VIP")
        if not 1 <= self.tick_fresh_seconds <= 600:
            raise ConfigError("GT_TICK_FRESH_SECONDS must be between 1 and 600")
        if not self.tick_fresh_seconds < self.tick_stale_seconds <= 3600:
            raise ConfigError("GT_TICK_STALE_SECONDS must be larger than GT_TICK_FRESH_SECONDS and at most 3600")
        if not 0.5 <= self.bridge_timeout_seconds <= 60:
            raise ConfigError("GT_BRIDGE_TIMEOUT_SECONDS must be between 0.5 and 60")
        if self.market_poll_seconds != 0 and not 0.05 <= self.market_poll_seconds <= 3600:
            raise ConfigError("GT_MARKET_POLL_SECONDS must be 0 (off) or between 0.05 and 3600")
        if self.candle_sync_seconds != 0 and not 1 <= self.candle_sync_seconds <= 86400:
            raise ConfigError("GT_CANDLE_SYNC_SECONDS must be 0 (off) or between 1 and 86400")
        if len(set(self.candle_timeframes)) != len(self.candle_timeframes) or \
                any(tf not in TIMEFRAMES for tf in self.candle_timeframes):
            raise ConfigError("GT_CANDLE_TIMEFRAMES must be a list without repeats from %s" % ", ".join(TIMEFRAMES))
        if not 1 <= self.candle_backfill <= 5000:
            raise ConfigError("GT_CANDLE_BACKFILL must be between 1 and 5000")

    def _check_analysis(self) -> None:
        if self.mtf_weights.strip():
            self.mtf_weight_map()

    def _check_macro(self) -> None:
        # imported here for the same reason as in _check_analysis
        from .macro.providers.fred import KEY_RE
        from .macro.types import EVENT_CATEGORIES
        if self.macro_provider not in ("none", "fred"):
            raise ConfigError("GT_MACRO_PROVIDER must be none or fred")
        if self.macro_provider == "fred":
            if not self.fred_api_key:
                raise ConfigError("GT_MACRO_PROVIDER=fred needs GT_FRED_API_KEY (a free key, made on the FRED website)")
            if not KEY_RE.match(self.fred_api_key):
                raise ConfigError("GT_FRED_API_KEY must be 32 lowercase letters and digits")
        elif self.fred_api_key:
            raise ConfigError("GT_FRED_API_KEY is set but GT_MACRO_PROVIDER is not fred")
        if not 60 <= self.macro_refresh_seconds <= 3600:
            raise ConfigError("GT_MACRO_REFRESH_SECONDS must be between 60 and 3600")
        if not 1 <= self.calendar_max_age_days <= 60:
            raise ConfigError("GT_CALENDAR_MAX_AGE_DAYS must be between 1 and 60")
        if not 0 <= self.news_before_minutes <= 720:
            raise ConfigError("GT_NEWS_BEFORE_MINUTES must be between 0 and 720")
        if not 0 <= self.news_after_minutes <= 720:
            raise ConfigError("GT_NEWS_AFTER_MINUTES must be between 0 and 720")
        if not self.news_impacts or len(set(self.news_impacts)) != len(self.news_impacts) \
                or any(i not in ("high", "medium", "low") for i in self.news_impacts):
            raise ConfigError("GT_NEWS_IMPACTS must be a list without repeats from: high, medium, low")
        if len(set(self.news_categories)) != len(self.news_categories) \
                or any(c not in EVENT_CATEGORIES for c in self.news_categories):
            raise ConfigError("GT_NEWS_CATEGORIES must be a list without repeats from: %s" % ", ".join(EVENT_CATEGORIES))
        if not 1 <= self.news_horizon_hours <= 168:
            raise ConfigError("GT_NEWS_HORIZON_HOURS must be between 1 and 168")

    def mtf_weight_map(self) -> Dict[str, float]:
        """The timeframe weights to use: the configured ones, or the built-in defaults."""
        # imported here so that loading the settings does not load the analysis package until it is needed
        from .analysis.bars import AnalysisError
        from .analysis.mtf import DEFAULT_WEIGHTS, parse_weights
        if not self.mtf_weights.strip():
            return dict(DEFAULT_WEIGHTS)
        try:
            return parse_weights(self.mtf_weights)
        except AnalysisError as exc:
            raise ConfigError("GT_MTF_WEIGHTS: %s" % exc) from None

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
        raw_frontend = (env.get("GT_FRONTEND_DIR") or "").strip()
        raw_calendar = (env.get("GT_CALENDAR_FILE") or "").strip()
        raw_impacts = (env.get("GT_NEWS_IMPACTS") or "").strip().lower()
        raw_categories = (env.get("GT_NEWS_CATEGORIES") or "").strip().lower()
        raw_tfs = (env.get("GT_CANDLE_TIMEFRAMES") or "").strip()
        timeframes = tuple(t.strip().upper() for t in raw_tfs.split(",") if t.strip()) if raw_tfs else d.candle_timeframes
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
            frontend_dir=Path(raw_frontend).expanduser().resolve() if raw_frontend else None,
            bridge_url=(env.get("GT_BRIDGE_URL") or "").strip() or None,
            bridge_key=(env.get("GT_BRIDGE_READ_KEY") or "").strip() or None,
            symbol=(env.get("GT_SYMBOL") or d.symbol).strip(),
            tick_fresh_seconds=_number(env, "GT_TICK_FRESH_SECONDS", d.tick_fresh_seconds, float),
            tick_stale_seconds=_number(env, "GT_TICK_STALE_SECONDS", d.tick_stale_seconds, float),
            bridge_timeout_seconds=_number(env, "GT_BRIDGE_TIMEOUT_SECONDS", d.bridge_timeout_seconds, float),
            market_poll_seconds=_number(env, "GT_MARKET_POLL_SECONDS", d.market_poll_seconds, float),
            candle_sync_seconds=_number(env, "GT_CANDLE_SYNC_SECONDS", d.candle_sync_seconds, float),
            candle_timeframes=timeframes,
            candle_backfill=_number(env, "GT_CANDLE_BACKFILL", d.candle_backfill, int),
            mtf_weights=(env.get("GT_MTF_WEIGHTS") or "").strip(),
            macro_provider=(env.get("GT_MACRO_PROVIDER") or d.macro_provider).strip().lower(),
            fred_api_key=(env.get("GT_FRED_API_KEY") or "").strip() or None,
            calendar_file=Path(raw_calendar).expanduser().resolve() if raw_calendar else None,
            macro_refresh_seconds=_number(env, "GT_MACRO_REFRESH_SECONDS", d.macro_refresh_seconds, float),
            calendar_max_age_days=_number(env, "GT_CALENDAR_MAX_AGE_DAYS", d.calendar_max_age_days, float),
            news_before_minutes=_number(env, "GT_NEWS_BEFORE_MINUTES", d.news_before_minutes, int),
            news_after_minutes=_number(env, "GT_NEWS_AFTER_MINUTES", d.news_after_minutes, int),
            news_impacts=tuple(i.strip() for i in raw_impacts.split(",") if i.strip()) if raw_impacts else d.news_impacts,
            news_categories=tuple(c.strip() for c in raw_categories.split(",") if c.strip()),
            news_horizon_hours=_number(env, "GT_NEWS_HORIZON_HOURS", d.news_horizon_hours, int),
        )
