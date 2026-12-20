from __future__ import annotations

from typing import Any

from app.ai.llm import complete


def narrate(prompt: str, facts: dict[str, Any], fallback: str) -> str:
    text = complete(prompt, facts)
    return text or fallback


def inr(value: float) -> str:
    return f"₹{value:,.0f}" if float(value).is_integer() else f"₹{value:,.2f}"
