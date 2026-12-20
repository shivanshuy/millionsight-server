from __future__ import annotations

import json
from typing import Any

import httpx

from app.config import settings

SYSTEM_GUARD = (
    "You are Millionsight Network Intelligence. Use only the JSON facts provided. "
    "Never invent metrics, never approve payments, never ban publishers. "
    "Separate observed numbers from possible contributing factors. "
    "Keep answers concise and operator-facing."
)


def llm_enabled() -> bool:
    return bool(settings.llm_api_key.strip())


def complete(prompt: str, facts: dict[str, Any] | list[Any] | None = None) -> str | None:
    if not llm_enabled():
        return None
    payload = {
        "model": settings.llm_model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": SYSTEM_GUARD},
            {
                "role": "user",
                "content": prompt + "\n\nFACTS:\n" + json.dumps(facts or {}, default=str),
            },
        ],
    }
    try:
        response = httpx.post(
            settings.llm_base_url.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=25,
        )
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return None


def choose_tools(question: str, tool_names: list[str]) -> list[str] | None:
    if not llm_enabled():
        return None
    payload = {
        "model": settings.llm_model,
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Return JSON only: {\"tools\": [names]}. "
                    f"Allowed tools: {', '.join(tool_names)}. Pick 1 to 3."
                ),
            },
            {"role": "user", "content": question},
        ],
    }
    try:
        response = httpx.post(
            settings.llm_base_url.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=20,
        )
        response.raise_for_status()
        text = response.json()["choices"][0]["message"]["content"]
        start = text.find("{")
        end = text.rfind("}")
        parsed = json.loads(text[start : end + 1])
        chosen = [name for name in parsed.get("tools", []) if name in tool_names]
        return chosen or None
    except Exception:
        return None
