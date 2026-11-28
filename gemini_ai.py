"""Клиент Google Gemini (через REST, без доп. библиотек — используется aiohttp из discord.py)."""

import os

import aiohttp

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Первая модель — из переменной GEMINI_MODEL (если задана), дальше запасные.
DEFAULT_MODELS = ["gemini-3.7-flash", "gemini-flash-latest"]

SYSTEM_PROMPT = (
    "You are a helpful assistant inside a Discord server. "
    "Reply in the same language the user writes in. "
    "Keep answers concise (under 1500 characters) and use simple Discord markdown."
)


class GeminiError(Exception):
    """Понятная пользователю ошибка."""


def has_key() -> bool:
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def _models() -> list[str]:
    custom = os.getenv("GEMINI_MODEL", "").strip()
    models = ([custom] if custom else []) + DEFAULT_MODELS
    seen, result = set(), []
    for m in models:
        if m not in seen:
            seen.add(m)
            result.append(m)
    return result


async def ask(prompt: str) -> str:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise GeminiError("GEMINI_API_KEY не задан.")

    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 2048},
    }
    headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
    timeout = aiohttp.ClientTimeout(total=25)

    last_error = "unknown error"
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for model in _models():
            try:
                async with session.post(
                    API_URL.format(model=model), json=body, headers=headers
                ) as resp:
                    data = await resp.json(content_type=None)
                    status = resp.status
            except (aiohttp.ClientError, TimeoutError) as exc:
                last_error = f"{model}: network error/timeout: {exc!r}"
                print(f"⚠️  Gemini {last_error}")
                continue

            if status == 200:
                return _extract_text(data)

            err = (data or {}).get("error", {}) if isinstance(data, dict) else {}
            last_error = f"{model}: {status}: {err.get('message', 'request failed')}"
            print(f"⚠️  Gemini {last_error}")
            if status in (404, 503):
                continue  # модель не найдена/перегружена — пробуем следующую
            if status == 429:
                raise GeminiError("Лимит запросов к Gemini исчерпан. Попробуйте позже.")
            if status in (400, 403) and "API key" in err.get("message", ""):
                raise GeminiError("Неверный GEMINI_API_KEY.")
            break

    print(f"⚠️  Gemini error: {last_error}")
    raise GeminiError("Gemini сейчас недоступен. Попробуйте позже.")


def _extract_text(data: dict) -> str:
    feedback = data.get("promptFeedback", {})
    if feedback.get("blockReason"):
        raise GeminiError("Gemini отказался отвечать на этот запрос.")
    candidates = data.get("candidates") or []
    if not candidates:
        raise GeminiError("Gemini не вернул ответ.")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    if not text:
        raise GeminiError("Gemini вернул пустой ответ.")
    return text
