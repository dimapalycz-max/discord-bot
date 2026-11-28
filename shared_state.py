"""Общее состояние между ботом и Flask-сервером (thread-safe)."""

import threading

_lock = threading.Lock()
_state = {
    "ready": False,
    "user_name": "Bot",
    "user_id": None,
    "owner_id": None,
    "avatar_url": None,
    "guild_count": 0,
    "latency": 0,
    "start_time": None,
    "guilds": [],
}


def get() -> dict:
    with _lock:
        data = _state.copy()
        data["guilds"] = [g.copy() for g in _state["guilds"]]
        return data


def update(**kwargs):
    with _lock:
        _state.update(kwargs)
