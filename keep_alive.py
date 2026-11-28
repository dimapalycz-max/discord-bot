"""Flask веб-сервер — дашборд для управления ботом с Discord OAuth2."""

import hashlib
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from flask import Flask, jsonify, redirect, render_template, request, session
from werkzeug.middleware.proxy_fix import ProxyFix

import shared_state
import config as cfg

app = Flask(
    __name__,
    template_folder=os.path.join(os.path.dirname(__file__), "templates"),
    static_folder=os.path.join(os.path.dirname(__file__), "static"),
)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# Стабильный secret_key для сохранения сессии между перезапусками
_secret_seed = os.getenv("FLASK_SECRET_KEY") or (
    os.getenv("DISCORD_TOKEN", "dev-secret") + "::dashboard"
)
app.secret_key = hashlib.sha256(_secret_seed.encode("utf-8")).hexdigest()
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"  # защита от CSRF
app.config["SESSION_COOKIE_HTTPONLY"] = True

DISCORD_API = "https://discord.com/api/v10"


def _oauth_cfg() -> dict:
    client_id = os.getenv("DISCORD_CLIENT_ID", "1576171214194479226").strip()
    client_secret = os.getenv("DISCORD_CLIENT_SECRET", "").strip()
    env_redirect = os.getenv("DISCORD_REDIRECT_URI", "auto").strip()
    if not env_redirect or env_redirect == "auto":
        redirect_uri = request.host_url.rstrip("/") + "/callback"
    else:
        redirect_uri = env_redirect
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "configured": bool(client_id and client_secret),
    }


def _discord_request(url: str, data: dict | None = None, headers: dict | None = None) -> dict | list:
    req_headers = {"User-Agent": "DiscordBotDashboard/1.0"}
    if headers:
        req_headers.update(headers)
    encoded_data = None
    if data is not None:
        encoded_data = urllib.parse.urlencode(data).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    req = urllib.request.Request(url, data=encoded_data, headers=req_headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ─── Страницы ───

@app.route("/")
def index():
    return render_template("index.html")


# ─── Discord OAuth2 ───

@app.route("/auth/login")
def auth_login():
    oa = _oauth_cfg()
    if not oa["configured"]:
        return redirect("/?auth_error=not_configured")
    params = urllib.parse.urlencode({
        "client_id": oa["client_id"],
        "redirect_uri": oa["redirect_uri"],
        "response_type": "code",
        "scope": "identify guilds",
    })
    return redirect(f"https://discord.com/api/oauth2/authorize?{params}")


@app.route("/callback")
def auth_callback():
    code = request.args.get("code")
    if not code:
        return redirect("/?auth_error=cancelled")

    oa = _oauth_cfg()
    if not oa["configured"]:
        return redirect("/?auth_error=not_configured")

    try:
        token_data = _discord_request(
            f"{DISCORD_API}/oauth2/token",
            data={
                "client_id": oa["client_id"],
                "client_secret": oa["client_secret"],
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": oa["redirect_uri"],
            },
        )
        access_token = token_data["access_token"]
        auth_header = {"Authorization": f"Bearer {access_token}"}

        user = _discord_request(f"{DISCORD_API}/users/@me", headers=auth_header)
        guilds = _discord_request(f"{DISCORD_API}/users/@me/guilds", headers=auth_header)

        avatar_hash = user.get("avatar")
        avatar_url = (
            f"https://cdn.discordapp.com/avatars/{user['id']}/{avatar_hash}.png"
            if avatar_hash
            else "https://cdn.discordapp.com/embed/avatars/0.png"
        )

        # Сохраняем ID серверов, где у пользователя есть права администратора или управления сервером
        manageable_ids = []
        user_guild_ids = []
        for g in guilds:
            gid = str(g["id"])
            user_guild_ids.append(gid)
            perms = int(g.get("permissions", 0))
            if g.get("owner") or (perms & 0x8) or (perms & 0x20):
                manageable_ids.append(gid)

        session["user"] = {
            "id": str(user["id"]),
            "username": user.get("global_name") or user.get("username"),
            "avatar_url": avatar_url,
            "manageable_guild_ids": manageable_ids,
            "user_guild_ids": user_guild_ids,
        }
        return redirect("/")
    except (urllib.error.URLError, KeyError, ValueError) as exc:
        print(f"⚠️  OAuth2 ошибка: {exc}")
        return redirect("/?auth_error=failed")


@app.route("/auth/logout")
def auth_logout():
    session.pop("user", None)
    return redirect("/")


@app.route("/api/auth")
def api_auth():
    oa = _oauth_cfg()
    user = session.get("user")
    state = shared_state.get()
    is_owner = bool(user and state.get("owner_id") and str(user["id"]) == str(state["owner_id"]))
    invite_url = (
        f"https://discord.com/api/oauth2/authorize?client_id={oa['client_id']}"
        "&permissions=2418010192&scope=bot%20applications.commands"
    )
    public_user = None
    if user:
        public_user = {
            "id": user["id"],
            "username": user["username"],
            "avatar_url": user["avatar_url"],
            "is_bot_owner": is_owner,
        }
    return jsonify({
        "oauth_configured": oa["configured"],
        "logged_in": user is not None,
        "client_id": oa["client_id"],
        "redirect_uri": oa["redirect_uri"],
        "invite_url": invite_url,
        "user": public_user,
    })


# ─── API (только для авторизованных через Discord) ───

@app.route("/api/stats")
def api_stats():
    user = session.get("user")
    if not user:
        return jsonify({"error": "Требуется вход через Discord"}), 401
    state = shared_state.get()
    manageable = set(user.get("manageable_guild_ids", []))
    visible_guilds = [g for g in state["guilds"] if g["id"] in manageable]
    return jsonify({
        "ready": state["ready"],
        "user_name": state["user_name"],
        "user_id": state["user_id"],
        "avatar_url": state["avatar_url"],
        "guild_count": len(visible_guilds),
        "latency": state["latency"],
        "start_time": state["start_time"],
    })


@app.route("/api/servers")
def api_servers():
    user = session.get("user")
    if not user:
        return jsonify({"error": "Требуется вход через Discord"}), 401
    state = shared_state.get()
    manageable = set(user.get("manageable_guild_ids", []))

    servers = []
    for g in state["guilds"]:
        gid = g["id"]
        # Показываем ТОЛЬКО серверы, где вошедший пользователь имеет права управления
        if gid not in manageable:
            continue
        srv_cfg = cfg.get_server_config(gid)
        servers.append({
            "id": gid,
            "name": g["name"],
            "icon_url": g["icon_url"],
            "member_count": g["member_count"],
            "bot_top_role": g["bot_top_role"],
            "roles": g["roles"],
            "permissions": g["permissions"],
            "can_manage": True,
            "config": srv_cfg,
        })

    return jsonify({
        "logged_in": True,
        "total_bot_guilds": len(servers),
        "servers": servers,
    })


@app.route("/api/servers/<guild_id>/settings", methods=["POST"])
def api_save_server_settings(guild_id: str):
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "message": "Требуется вход через Discord"}), 401

    if str(guild_id) not in set(user.get("manageable_guild_ids", [])):
        return jsonify({"success": False, "message": "Нет прав на управление этим сервером"}), 403

    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "message": "Нет данных"}), 400

    payload = {}
    if "welcome_enabled" in data:
        payload["welcome_enabled"] = bool(data["welcome_enabled"])
    if "welcome_message" in data:
        payload["welcome_message"] = str(data["welcome_message"])[:1500]
    if "autorole_enabled" in data:
        payload["autorole_enabled"] = bool(data["autorole_enabled"])
    if "autorole_id" in data:
        payload["autorole_id"] = str(data["autorole_id"]).strip()

    cfg.save_server_config(guild_id, payload)
    return jsonify({"success": True, "message": "Настройки сервера сохранены ✅"})


@app.route("/api/settings", methods=["GET"])
def api_get_settings():
    user = session.get("user")
    if not user:
        return jsonify({"error": "Требуется вход через Discord"}), 401
    return jsonify(cfg.load())


@app.route("/api/settings", methods=["POST"])
def api_save_settings():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "message": "Требуется вход через Discord"}), 401

    state = shared_state.get()
    owner_id = state.get("owner_id")
    if owner_id and str(user["id"]) != str(owner_id):
        return jsonify({"success": False, "message": "Только владелец бота может менять общие настройки"}), 403

    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "message": "Нет данных"}), 400

    prefix = data.get("prefix", "!")
    if not prefix or len(prefix) > 5:
        return jsonify({"success": False, "message": "Префикс: 1–5 символов"}), 400

    allowed = {"prefix", "activity_type", "activity_text", "status", "welcome"}
    settings = {k: v for k, v in data.items() if k in allowed}
    cfg.save(settings)
    return jsonify({"success": True, "message": "Настройки сохранены ✅"})


def _restart_process():
    """Перезапускает весь процесс (бот + сайт) на месте."""
    time.sleep(1.5)  # даём ответу уйти в браузер
    print("🔄  Перезапуск по запросу из дашборда...", flush=True)
    try:
        sys.stdout.flush()
    except Exception:
        pass
    os.execv(sys.executable, [sys.executable] + sys.argv)


@app.route("/api/restart", methods=["POST"])
def api_restart():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "message": "Требуется вход через Discord"}), 401

    owner_id = shared_state.get().get("owner_id")
    if not owner_id or str(user["id"]) != str(owner_id):
        return jsonify({"success": False, "message": "Только владелец бота может его перезапускать"}), 403

    if request.headers.get("X-Requested-With") != "dashboard":
        return jsonify({"success": False, "message": "Неверный запрос"}), 400

    threading.Thread(target=_restart_process, daemon=True).start()
    return jsonify({"success": True, "message": "Перезапуск... 🔄"})


@app.route("/health")
def health():
    state = shared_state.get()
    return jsonify({"status": "ok", "bot_ready": state["ready"]})
