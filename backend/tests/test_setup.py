"""Phase 1 tests: config loading, database init, health endpoint, error format."""

import pytest

from blackbox import create_app
from blackbox.config import ConfigError, load_config


@pytest.fixture
def app(tmp_path):
    config = load_config()
    config["database"]["path"] = str(tmp_path / "test.db")
    config["logging"]["file"] = str(tmp_path / "test.log")
    return create_app(config)


@pytest.fixture
def client(app):
    return app.test_client()


def test_config_loads_with_defaults():
    config = load_config()
    assert config["server"]["host"] == "127.0.0.1"
    assert config["logging"]["level"] in {"DEBUG", "INFO", "WARNING", "ERROR"}


def test_env_override_rejects_bad_port(monkeypatch):
    monkeypatch.setenv("BLACKBOX_PORT", "99999")
    with pytest.raises(ConfigError):
        load_config()


def test_missing_config_file_raises(tmp_path):
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nope.yaml")


def test_health_ok(client):
    res = client.get("/api/health")
    body = res.get_json()
    assert res.status_code == 200
    assert body["ok"] is True
    assert body["data"]["status"] == "ok"
    assert body["data"]["database"]["journal_mode"] == "wal"


def test_unknown_route_returns_json_error(client):
    res = client.get("/api/does-not-exist")
    body = res.get_json()
    assert res.status_code == 404
    assert body == {"ok": False, "error": {"code": "not_found", "message": body["error"]["message"]}}


def test_wrong_method_returns_json_error(client):
    res = client.post("/api/health")
    assert res.status_code == 405
    assert res.get_json()["ok"] is False
