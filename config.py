"""Загрузка и сохранение настроек бота из config.json."""

import copy
import json
import os
import threading
import time

CONFIG_FILE = os.path.join(os.path.dirname(__file__), "config.json")

DEFAULT_SERVER = {
    "welcome_enabled": True,
    "welcome_message": "👋 Добро пожаловать, {user}! Рады тебя видеть на сервере {server}! 🎉",
    "autorole_enabled": False,
    "autorole_id": "",
}

DEFAULT = {
    "prefix": "!",
    "activity_type": "playing",
    "activity_text": "!помощь | Мой Discord Бот",
    "status": "online",
    "welcome": {
        "enabled": True,
        "message": "👋 Добро пожаловать, {user}! Рады тебя видеть на сервере {server}! 🎉",
    },
    "servers": {},
}

_lock = threading.Lock()
_cache: dict | None = None
_cache_ts: float = 0.0
CACHE_TTL = 5


def load() -> dict:
    global _cache, _cache_ts
    now = time.monotonic()
    with _lock:
        if _cache is not None and now - _cache_ts < CACHE_TTL:
            return copy.deepcopy(_cache)

    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}

    merged = copy.deepcopy(DEFAULT)
    for k, v in data.items():
        if k == "welcome" and isinstance(v, dict):
            merged["welcome"].update(v)
        elif k == "servers" and isinstance(v, dict):
            merged["servers"] = v
        else:
            merged[k] = v

    with _lock:
        _cache = copy.deepcopy(merged)
        _cache_ts = time.monotonic()
    return merged


def save(new_data: dict):
    global _cache, _cache_ts
    with _lock:
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                current = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            current = copy.deepcopy(DEFAULT)

        current.update(new_data)

        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)

        _cache = None
        _cache_ts = 0.0


def get_server_config(guild_id: str) -> dict:
    conf = load()
    srv = copy.deepcopy(DEFAULT_SERVER)
    # Используем глобальное приветствие как базу, если сервер ещё не настроен
    global_welcome = conf.get("welcome", {})
    srv["welcome_enabled"] = global_welcome.get("enabled", True)
    srv["welcome_message"] = global_welcome.get("message", srv["welcome_message"])

    saved = conf.get("servers", {}).get(str(guild_id), {})
    srv.update(saved)
    return srv


def save_server_config(guild_id: str, new_data: dict):
    global _cache, _cache_ts
    gid = str(guild_id)
    with _lock:
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                current = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            current = copy.deepcopy(DEFAULT)

        servers = current.setdefault("servers", {})
        srv = copy.deepcopy(DEFAULT_SERVER)
        srv.update(servers.get(gid, {}))
        srv.update(new_data)
        servers[gid] = srv

        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(current, f, ensure_ascii=False, indent=2)

        _cache = None
        _cache_ts = 0.0
