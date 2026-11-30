"""Load and validate configuration from config.yaml, with environment overrides."""

import os
from pathlib import Path

import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = BACKEND_DIR / "config.yaml"

# Environment variable -> (section, key, type)
ENV_OVERRIDES = {
    "BLACKBOX_HOST": ("server", "host", str),
    "BLACKBOX_PORT": ("server", "port", int),
    "BLACKBOX_DEBUG": ("server", "debug", lambda v: v.lower() in ("1", "true", "yes")),
    "BLACKBOX_DB_PATH": ("database", "path", str),
    "BLACKBOX_LOG_LEVEL": ("logging", "level", str),
    "BLACKBOX_MONITOR": ("monitor", "enabled", lambda v: v.lower() in ("1", "true", "yes")),
}

VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}

# Used when a key is missing or empty in config.yaml. Empty gateway/dns_server = auto.
MONITOR_DEFAULTS = {
    "enabled": True, "interval_s": 5, "timeout_ms": 2000, "gateway": None,
    "external_host": "1.1.1.1", "external_tcp_port": 443, "ping_count": 4,
    "dns_domain": "example.com", "dns_server": None,
}
DETECTION_DEFAULTS = {
    "gateway_rtt_warn_ms": 100, "external_rtt_warn_ms": 150, "loss_warn_pct": 10,
    "loss_fail_pct": 50, "dns_slow_ms": 500, "window_cycles": 3,
    "open_after_cycles": 3, "recover_after_cycles": 3,
}
SIMULATION_DEFAULTS = {"interval_s": 5, "seed": 42}
RETENTION_DEFAULTS = {
    "routine_hours": 24, "pre_incident_s": 120, "post_incident_s": 60,
    "max_incidents": 200, "prune_every_s": 600,
}


class ConfigError(Exception):
    """Raised when the configuration is missing or invalid."""


def load_config(path=None):
    """Read config.yaml, apply env overrides, validate, and return a dict."""
    path = Path(path or os.environ.get("BLACKBOX_CONFIG", DEFAULT_CONFIG_PATH))
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}

    for env_name, (section, key, cast) in ENV_OVERRIDES.items():
        if env_name in os.environ:
            try:
                config.setdefault(section, {})[key] = cast(os.environ[env_name])
            except ValueError as exc:
                raise ConfigError(f"Invalid value for {env_name}: {exc}") from exc

    _validate(config)

    # Turn relative paths into absolute paths inside backend/
    config["database"]["path"] = str(_resolve(config["database"]["path"]))
    config["logging"]["file"] = str(_resolve(config["logging"]["file"]))
    return config


def _resolve(p):
    p = Path(p)
    return p if p.is_absolute() else BACKEND_DIR / p


def _validate(config):
    for section in ("server", "database", "logging"):
        if section not in config:
            raise ConfigError(f"Missing '{section}' section in config")

    port = config["server"].get("port")
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ConfigError(f"server.port must be 1-65535, got {port!r}")

    if not config["database"].get("path"):
        raise ConfigError("database.path is required")

    monitor = config.setdefault("monitor", {})
    for key, default in MONITOR_DEFAULTS.items():
        if monitor.get(key) in (None, ""):
            monitor[key] = default
    if not 1 <= float(monitor["interval_s"]) <= 300:
        raise ConfigError("monitor.interval_s must be between 1 and 300")
    if not 100 <= int(monitor["timeout_ms"]) <= 10000:
        raise ConfigError("monitor.timeout_ms must be between 100 and 10000")
    if not 1 <= int(monitor["ping_count"]) <= 10:
        raise ConfigError("monitor.ping_count must be between 1 and 10")

    retention = config.setdefault("retention", {})
    for key, default in RETENTION_DEFAULTS.items():
        retention.setdefault(key, default)
        if not isinstance(retention[key], (int, float)) or retention[key] <= 0:
            raise ConfigError(f"retention.{key} must be a positive number")

    for section, defaults in (("detection", DETECTION_DEFAULTS), ("simulation", SIMULATION_DEFAULTS)):
        values = config.setdefault(section, {})
        for key, default in defaults.items():
            values.setdefault(key, default)
            if not isinstance(values[key], (int, float)) or values[key] <= 0:
                raise ConfigError(f"{section}.{key} must be a positive number")
    if config["detection"]["loss_warn_pct"] >= config["detection"]["loss_fail_pct"]:
        raise ConfigError("detection.loss_warn_pct must be below loss_fail_pct")

    level = str(config["logging"].get("level", "INFO")).upper()
    if level not in VALID_LOG_LEVELS:
        raise ConfigError(f"logging.level must be one of {sorted(VALID_LOG_LEVELS)}")
    config["logging"]["level"] = level
