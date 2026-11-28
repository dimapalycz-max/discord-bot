"""Автодеплой: заливает проект на GitHub и создаёт сервис на Render.

Запуск:  python deploy.py

Нужно заранее:
  1. В файле .env заполнить DISCORD_TOKEN и DISCORD_CLIENT_SECRET.
  2. Токен GitHub:  https://github.com/settings/tokens/new  (галочка "repo")
  3. API-ключ Render: https://dashboard.render.com/u/settings#api-keys
"""

import base64
import getpass
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
SKIP_DIRS = {"__pycache__", ".git", "venv", ".venv"}
SKIP_FILES = {".env", "deploy.py"}  # секреты и сам скрипт не заливаем
SKIP_EXT = {".pyc", ".zip"}


# ─── HTTP ───

def api(method, url, token, payload=None, ok=(200, 201, 202, 204)):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "deploy-script",
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(body)
        except ValueError:
            parsed = {"raw": body}
        if e.code in ok:
            return e.code, parsed
        return e.code, parsed


def fail(msg):
    print(f"\n❌ {msg}")
    sys.exit(1)


def read_env():
    env = {}
    path = os.path.join(ROOT, ".env")
    if not os.path.exists(path):
        fail("Файл .env не найден рядом со скриптом.")
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def project_files():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name in SKIP_FILES or os.path.splitext(name)[1] in SKIP_EXT:
                continue
            full = os.path.join(dirpath, name)
            yield full, os.path.relpath(full, ROOT).replace("\\", "/")


# ─── GitHub ───

def github_upload(gh_token, repo_name):
    gh = "https://api.github.com"
    code, user = api("GET", f"{gh}/user", gh_token)
    if code != 200:
        fail("GitHub-токен не подошёл. Проверьте, что выбрана галочка 'repo'.")
    login = user["login"]
    print(f"✅ GitHub: вошли как {login}")

    code, res = api("POST", f"{gh}/user/repos", gh_token, {
        "name": repo_name,
        "private": False,  # публичный, чтобы Render мог взять без доп. подключения
        "auto_init": True,
        "description": "Discord bot + web dashboard",
    })
    if code == 201:
        print(f"✅ Репозиторий создан: {login}/{repo_name}")
        time.sleep(2)
    elif code == 422:
        print(f"ℹ️  Репозиторий {login}/{repo_name} уже есть — обновляю файлы.")
    else:
        fail(f"Не удалось создать репозиторий: {res}")

    branch = "main"
    code, info = api("GET", f"{gh}/repos/{login}/{repo_name}", gh_token)
    if code == 200:
        branch = info.get("default_branch", "main")

    count = 0
    for full, rel in project_files():
        with open(full, "rb") as f:
            content = base64.b64encode(f.read()).decode("ascii")
        url = f"{gh}/repos/{login}/{repo_name}/contents/{rel}"
        body = {"message": f"Add {rel}", "content": content, "branch": branch}
        code, existing = api("GET", f"{url}?ref={branch}", gh_token)
        if code == 200 and isinstance(existing, dict) and "sha" in existing:
            body["sha"] = existing["sha"]
        code, res = api("PUT", url, gh_token, body)
        if code not in (200, 201):
            fail(f"Не удалось загрузить {rel}: {res}")
        count += 1
        print(f"   ⬆️  {rel}")
    print(f"✅ Загружено файлов: {count}")
    return f"https://github.com/{login}/{repo_name}", branch


# ─── Render ───

def render_deploy(rd_token, repo_url, branch, service_name, env_vars):
    rd = "https://api.render.com/v1"
    code, owners = api("GET", f"{rd}/owners?limit=20", rd_token)
    if code != 200 or not owners:
        fail("API-ключ Render не подошёл.")
    owner_id = owners[0]["owner"]["id"]
    print("✅ Render: ключ принят")

    payload = {
        "type": "web_service",
        "name": service_name,
        "ownerId": owner_id,
        "repo": repo_url,
        "branch": branch,
        "autoDeploy": "yes",
        "envVars": [{"key": k, "value": v} for k, v in env_vars.items()],
        "serviceDetails": {
            "runtime": "python",
            "plan": "free",
            "region": "frankfurt",
            "healthCheckPath": "/health",
            "envSpecificDetails": {
                "buildCommand": "pip install -r requirements.txt",
                "startCommand": "python main.py",
            },
        },
    }
    code, res = api("POST", f"{rd}/services", rd_token, payload)
    if code not in (200, 201):
        fail(f"Render не создал сервис (код {code}): {res}")

    service = res.get("service", res)
    service_id = service["id"]
    url = (service.get("serviceDetails") or {}).get("url")
    if not url:
        code, info = api("GET", f"{rd}/services/{service_id}", rd_token)
        url = (info.get("serviceDetails") or {}).get("url")
    if not url:
        url = f"https://{service_name}.onrender.com"
    print(f"✅ Сервис создан: {url}")

    # Теперь, когда адрес известен, задаём redirect URI (запустит повторный деплой)
    redirect = url.rstrip("/") + "/callback"
    code, res = api("PUT", f"{rd}/services/{service_id}/env-vars/DISCORD_REDIRECT_URI",
                    rd_token, {"value": redirect})
    if code not in (200, 201):
        print(f"⚠️  Не удалось задать DISCORD_REDIRECT_URI: {res}")
    return url, redirect


# ─── main ───

def main():
    print("═" * 50)
    print("  Автодеплой Discord-бота: GitHub + Render")
    print("═" * 50)

    env = read_env()
    token = env.get("DISCORD_TOKEN", "")
    secret = env.get("DISCORD_CLIENT_SECRET", "")
    if not token or token.startswith("сюда"):
        fail("Заполните DISCORD_TOKEN в файле .env")
    if not secret or secret.startswith("сюда"):
        fail("Заполните DISCORD_CLIENT_SECRET в файле .env")

    print("\nТокены вводятся скрытно (символы не показываются) и нигде не сохраняются.\n")
    gh_token = getpass.getpass("GitHub токен: ").strip()
    rd_token = getpass.getpass("Render API-ключ: ").strip()
    if not gh_token or not rd_token:
        fail("Нужны оба ключа.")

    name = input("Название (латиницей, по умолчанию discord-bot): ").strip() or "discord-bot"
    name = "".join(c if c.isalnum() or c == "-" else "-" for c in name.lower())

    print()
    repo_url, branch = github_upload(gh_token, name)

    env_vars = {
        "DISCORD_TOKEN": token,
        "DISCORD_CLIENT_SECRET": secret,
        "FLASK_SECRET_KEY": secrets.token_hex(32),
        "PYTHON_VERSION": "3.12.3",
    }
    url, redirect = render_deploy(rd_token, repo_url, branch, name, env_vars)

    print("\n" + "═" * 50)
    print("🎉 Готово! Осталось одно действие вручную:")
    print("\n  1. Откройте https://discord.com/developers/applications")
    print("  2. Ваше приложение → OAuth2 → Redirects → Add Redirect")
    print(f"  3. Вставьте:  {redirect}")
    print("  4. Save Changes")
    print(f"\n  Сайт:  {url}")
    print("  Первый запуск на Render занимает 3–5 минут.")
    print("═" * 50)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nОтменено.")
    except urllib.error.URLError as exc:
        fail(f"Нет связи с сервером: {exc}")
