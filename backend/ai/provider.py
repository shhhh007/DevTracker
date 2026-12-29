"""AI provider adapter.

Only aggregated statistics should be sent to external providers.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from devtracker.config import get_config


@dataclass
class AIResult:
    ok: bool
    provider: str
    summary: str
    recommendations: list[str]
    error: str | None = None


class AIProvider:
    name = "none"

    def analyze(self, stats: dict) -> AIResult:
        raise NotImplementedError


class NullAIProvider(AIProvider):
    name = "none"

    def analyze(self, stats: dict) -> AIResult:
        return AIResult(
            ok=False,
            provider=self.name,
            summary="AI-анализ не настроен.",
            recommendations=[],
            error="not_configured",
        )


class NvidiaAIProvider(AIProvider):
    name = "nvidia"

    def __init__(self, api_key: str, model: str = "meta/llama-3.1-70b-instruct", timeout: float = 30.0):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.base_url = "https://integrate.api.nvidia.com/v1/chat/completions"

    def _build_prompt(self, stats: dict) -> str:
        # Only aggregated stats, no source code / secrets / full browsing history.
        payload = json.dumps(stats, ensure_ascii=False, indent=2)
        return (
            "Ты — помощник по продуктивности. Проанализируй агрегированную статистику обучения программиста за период. "
            "Не выдумывай данные. Если данных мало, скажи об этом прямо. "
            "Верни ответ на русском языке в формате:\n"
            "1) Краткое резюме\n2) Наблюдения\n3) Риски/слабые места\n4) 3 конкретные рекомендации на следующую неделю\n\n"
            f"Статистика (агрегированная):\n{payload}"
        )

    def analyze(self, stats: dict) -> AIResult:
        if not self.api_key:
            return NullAIProvider().analyze(stats)
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "Ты анализируешь только агрегированную статистику активности. Не запрашивай и не предполагаешь секреты или исходный код."},
                {"role": "user", "content": self._build_prompt(stats)},
            ],
            "temperature": 0.2,
            "max_tokens": 700,
        }
        try:
            resp = httpx.post(self.base_url, headers=headers, json=body, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            text = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
            )
            if not text:
                return AIResult(ok=False, provider=self.name, summary="", recommendations=[], error="empty_response")
            # Simple recommendation extraction: lines starting with "- " or numbered after "Рекомен"
            recs = []
            for line in text.splitlines():
                s = line.strip()
                if s.startswith(("- ", "* ")):
                    recs.append(s.lstrip("-* ").strip())
                elif len(s) > 3 and s[0].isdigit() and (". " in s[:4] or ") " in s[:4]):
                    # keep numbered lines as possible recommendations when in recommendations section
                    pass
            return AIResult(ok=True, provider=self.name, summary=text, recommendations=recs[:10])
        except Exception as e:
            return AIResult(ok=False, provider=self.name, summary="", recommendations=[], error=str(e))


def get_provider(name: str | None = None, api_key: str | None = None) -> AIProvider:
    cfg = get_config()
    key = api_key if api_key is not None else cfg.nvidia_api_key
    provider_name = (name or ("nvidia" if key else "none")).lower()
    if provider_name == "nvidia" and key:
        return NvidiaAIProvider(api_key=key)
    return NullAIProvider()
