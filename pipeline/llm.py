"""Wspólna warstwa modelu językowego (czat z odpowiedzią JSON).

Dostawcę wybiera zmienna LLM_PROVIDER, a bez niej - to, co jest skonfigurowane:

- ``mistral``  - Mistral API (MISTRAL_API_KEY, opcjonalnie MISTRAL_MODEL),
- ``openai``   - dowolny serwer zgodny z OpenAI /chat/completions, np. Ollama,
                 vLLM albo LM Studio na serwerze domowym
                 (LLM_BASE_URL, LLM_MODEL, opcjonalnie LLM_API_KEY),
- ``none``     - wyłączone (pipeline działa wtedy tylko na słownikach).
"""
import json
import os
import re

import requests

from . import config


def provider() -> str:
    explicit = os.environ.get("LLM_PROVIDER", "").strip().lower()
    if explicit:
        return explicit
    if os.environ.get("MISTRAL_API_KEY", "").strip():
        return "mistral"
    if os.environ.get("LLM_BASE_URL", "").strip():
        return "openai"
    return "none"


def available() -> bool:
    return provider() in ("mistral", "openai")


def _endpoint():
    name = provider()
    if name == "mistral":
        return (config.MISTRAL_API_BASE + "/chat/completions",
                os.environ.get("MISTRAL_API_KEY", "").strip(),
                os.environ.get("MISTRAL_MODEL", "").strip() or config.SUMMARY_MODEL)
    if name == "openai":
        base = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")
        return (base + "/chat/completions",
                os.environ.get("LLM_API_KEY", "").strip(),
                os.environ.get("LLM_MODEL", "").strip() or "mistral-small")
    raise RuntimeError("Brak skonfigurowanego modelu (LLM_PROVIDER=%s)" % name)


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    # modele lokalne potrafią owinąć JSON w ```json ... ``` albo dodać zdanie
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise ValueError("Odpowiedź modelu nie zawiera JSON-a: " + text[:200])
    return json.loads(match.group(0))


def chat_json(prompt: str, *, timeout: int = 180, temperature: float = 0.1) -> dict:
    """Wysyła prompt i zwraca sparsowany JSON. Rzuca wyjątek przy błędzie."""
    url, key, model = _endpoint()
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    body = {
        "model": model,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "user", "content": prompt}],
    }
    response = requests.post(url, headers=headers, json=body, timeout=timeout)
    if response.status_code != 200:
        raise RuntimeError("LLM HTTP %d: %s" % (response.status_code, response.text[:200]))
    content = response.json()["choices"][0]["message"]["content"]
    return _extract_json(content)
