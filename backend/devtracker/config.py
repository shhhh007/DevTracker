"""Configuration loading for the DevTracker backend."""
import os
from pathlib import Path

_FALSY = {"0", "false", "no", "off"}


class Config:
    """Runtime configuration, populated from environment variables."""

    def __init__(self, env=None):
        if env is None:
            merged = {}
            dotenv = Path(__file__).resolve().parents[2] / ".env"
            if dotenv.is_file():
                try:
                    for line in dotenv.read_text(encoding="utf-8-sig").splitlines():
                        s = line.strip()
                        if not s or s.startswith("#") or "=" not in s:
                            continue
                        k, v = s.split("=", 1)
                        merged[k.strip()] = v.strip()
                except Exception:
                    pass
            merged.update(os.environ)
            source = merged
        else:
            source = env

        self.host = source.get("BACKEND_HOST", "127.0.0.1")
        port = source.get("BACKEND_PORT", "8765")
        try:
            self.port = int(str(port))
        except (TypeError, ValueError):
            self.port = 8765

        tracking = source.get("TRACKING_ENABLED", "true")
        self.tracking_enabled = str(tracking).strip().lower() not in _FALSY

        idle = source.get("IDLE_TIMEOUT_SECONDS", "600")
        try:
            self.idle_timeout_seconds = float(idle)
        except (TypeError, ValueError):
            self.idle_timeout_seconds = 600.0

        db = source.get("DEVTRACKER_DB")
        if not db:
            db = str(Path.home() / ".devtracker" / "devtracker.db")
        self.db_path = Path(db)

        self.local_api_token = source.get("LOCAL_API_TOKEN", "devtracker-local-token")
        self.telegram_bot_token = source.get("TELEGRAM_BOT_TOKEN", "")
        self.telegram_chat_id = source.get("TELEGRAM_CHAT_ID", "")
        self.miniapp_url = str(source.get("MINIAPP_URL", "") or "").strip()
        ttl_raw = source.get("MINIAPP_AUTH_TTL_SECONDS", "86400")
        try:
            ttl_val = int(str(ttl_raw))
            self.miniapp_auth_ttl_seconds = ttl_val if ttl_val >= 60 else 86400
        except (TypeError, ValueError):
            self.miniapp_auth_ttl_seconds = 86400
        self.nvidia_api_key = source.get("NVIDIA_API_KEY", "")
        daily = source.get("DAILY_GOAL_HOURS", "2")
        try:
            self.daily_goal_hours = float(str(daily))
        except (TypeError, ValueError):
            self.daily_goal_hours = 2.0

    # Uppercase aliases (env var names) for convenience.
    @property
    def BACKEND_HOST(self):
        return self.host

    @property
    def BACKEND_PORT(self):
        return self.port

    @property
    def TRACKING_ENABLED(self):
        return self.tracking_enabled

    @property
    def IDLE_TIMEOUT_SECONDS(self):
        return self.idle_timeout_seconds

    @property
    def DEVTRACKER_DB(self):
        return str(self.db_path)

    @property
    def LOCAL_API_TOKEN(self):
        return self.local_api_token


_config = None


def get_config(env=None):
    """Return the process-wide config singleton (or build one from ``env``)."""
    global _config
    if env is not None:
        cfg = Config(env=env)
        _config = cfg
        return cfg
    if _config is None:
        _config = Config()
    return _config


def reset_config():
    """Drop the cached config so the next call re-reads the environment."""
    global _config
    _config = None


def effective_config():
    """Config merged with DB overrides (falls back to env config)."""
    cfg = get_config()
    try:
        from devtracker.config_store import load_overrides
        ov = load_overrides()
    except Exception:
        ov = {}
    # return a shallow copy-like object
    merged = Config.__new__(Config)
    merged.host = cfg.host
    merged.port = cfg.port
    merged.db_path = cfg.db_path
    merged.local_api_token = cfg.local_api_token
    merged.tracking_enabled = bool(ov.get("tracking_enabled", cfg.tracking_enabled))
    merged.idle_timeout_seconds = float(ov.get("idle_timeout_seconds", cfg.idle_timeout_seconds))
    merged.daily_goal_hours = float(ov.get("daily_goal_hours", cfg.daily_goal_hours))
    merged.telegram_bot_token = str(ov.get("telegram_bot_token", cfg.telegram_bot_token) or "")
    merged.telegram_chat_id = str(ov.get("telegram_chat_id", cfg.telegram_chat_id) or "")
    merged.miniapp_url = str(ov.get("miniapp_url", getattr(cfg, "miniapp_url", "")) or "").strip()
    merged.miniapp_auth_ttl_seconds = int(getattr(cfg, "miniapp_auth_ttl_seconds", 86400) or 86400)
    merged.nvidia_api_key = str(ov.get("nvidia_api_key", cfg.nvidia_api_key) or "")
    return merged
