"""Простой Telegram-бот-помощник по продуктивности без сторонних библиотек."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request


def load_dotenv() -> None:
    """Загружает простые KEY=value настройки из локального .env файла."""
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(env_path):
        return
    with open(env_path, encoding="utf-8") as env_file:
        for line in env_file:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def post_json(url: str, payload: dict, headers: dict | None = None) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def ask_ai(api_key: str, history: list[dict], message: str) -> str:
    history.append({"role": "user", "content": message})
    payload = {
        "model": os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        "instructions": (
            "Ты — спокойный помощник по личной продуктивности. Отвечай по-русски, простыми словами. "
            "Помогай превратить цель в реалистичные небольшие шаги. Учитывай время и силы человека, "
            "не стыди и не выдумывай факты. По умолчанию дай цель, до трёх шагов и одно действие на 5–15 минут. "
            "Если для плана не хватает важного контекста, задай один короткий вопрос."
        ),
        "input": history[-12:],
        "max_output_tokens": 500,
    }
    result = post_json(
        "https://api.openai.com/v1/responses",
        payload,
        {"Authorization": f"Bearer {api_key}"},
    )
    parts = []
    for item in result.get("output", []):
        if item.get("type") == "message":
            parts.extend(
                part.get("text", "")
                for part in item.get("content", [])
                if part.get("type") == "output_text"
            )
    answer = "\n".join(parts).strip()
    if not answer:
        raise RuntimeError("ИИ вернул пустой ответ")
    history.append({"role": "assistant", "content": answer})
    return answer


def telegram_call(token: str, method: str, params: dict | None = None) -> dict:
    query = urllib.parse.urlencode(params or {})
    url = f"https://api.telegram.org/bot{token}/{method}"
    if method == "getUpdates":
        with urllib.request.urlopen(f"{url}?{query}", timeout=40) as response:
            result = json.loads(response.read().decode("utf-8"))
    else:
        result = post_json(url, params or {})
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Ошибка Telegram API"))
    return result


def send_message(token: str, chat_id: int, text: str) -> None:
    # Telegram принимает до 4096 символов на сообщение.
    for start in range(0, len(text), 3900):
        telegram_call(token, "sendMessage", {"chat_id": chat_id, "text": text[start : start + 3900]})


def main() -> None:
    load_dotenv()
    telegram_token = os.getenv("TELEGRAM_BOT_TOKEN")
    openai_key = os.getenv("OPENAI_API_KEY")
    if not telegram_token or not openai_key:
        raise SystemExit("Заполни TELEGRAM_BOT_TOKEN и OPENAI_API_KEY в файле .env (см. README.md).")

    print("Бот запущен. Остановить: Ctrl+C")
    offset = None
    histories: dict[int, list[dict]] = {}
    while True:
        try:
            params = {"timeout": 30, "allowed_updates": json.dumps(["message"])}
            if offset is not None:
                params["offset"] = offset
            updates = telegram_call(telegram_token, "getUpdates", params).get("result", [])
            for update in updates:
                offset = update["update_id"] + 1
                message = update.get("message", {})
                chat_id = message.get("chat", {}).get("id")
                text = (message.get("text") or "").strip()
                if not chat_id or not text:
                    continue
                if text in {"/start", "/help"}:
                    send_message(
                        telegram_token,
                        chat_id,
                        "Привет! Я помогу разложить дела по шагам.\n"
                        "Напиши, чего хочешь добиться и сколько у тебя времени.\n"
                        "Команда /reset очищает контекст беседы.",
                    )
                elif text == "/reset":
                    histories.pop(chat_id, None)
                    send_message(telegram_token, chat_id, "Контекст очищен. Напиши новую задачу.")
                else:
                    try:
                        answer = ask_ai(openai_key, histories.setdefault(chat_id, []), text)
                    except (urllib.error.URLError, TimeoutError, RuntimeError) as error:
                        print(f"Ошибка запроса: {error}")
                        answer = "Не получилось получить ответ. Проверь интернет, ключ ИИ и доступ к API, затем попробуй ещё раз."
                    send_message(telegram_token, chat_id, answer)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            print(f"Связь временно недоступна: {error}. Повтор через 3 секунды.")
            time.sleep(3)


if __name__ == "__main__":
    main()
