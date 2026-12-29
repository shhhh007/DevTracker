from devtracker.config import Config, get_config, reset_config


def test_defaults():
    c = Config(env={})
    assert c.host == "127.0.0.1"
    assert c.port == 8765
    assert c.tracking_enabled is True
    assert c.idle_timeout_seconds == 600.0
    assert c.local_api_token == "devtracker-local-token"
    assert c.daily_goal_hours == 2
    assert str(c.db_path).endswith("devtracker.db")


def test_env_overrides(monkeypatch):
    monkeypatch.setenv("BACKEND_PORT", "9000")
    monkeypatch.setenv("TRACKING_ENABLED", "false")
    reset_config()
    c = get_config()
    assert c.port == 9000
    assert c.tracking_enabled is False
