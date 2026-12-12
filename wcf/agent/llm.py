"""Language-model providers over plain HTTP (no vendor SDK needed).

WCF_LLM_PROVIDER = offline | anthropic | openai | deepseek   (default: offline)
WCF_LLM_MODEL, WCF_LLM_TEMPERATURE, WCF_LLM_MAX_TOKENS override the defaults in prompts.py.
ANTHROPIC_API_KEY or OPENAI_API_KEY (+ optional OPENAI_BASE_URL for any OpenAI-compatible
endpoint) or DEEPSEEK_API_KEY (DeepSeek's OpenAI-compatible API at https://api.deepseek.com,
model deepseek-flash) are read from the environment / .env.
"""
import os

import requests

from .prompts import MODEL_DEFAULTS


class LLMError(RuntimeError):
    pass


def settings():
    provider = os.environ.get("WCF_LLM_PROVIDER", "offline").lower()
    d = MODEL_DEFAULTS.get(provider, MODEL_DEFAULTS["offline"])
    return {
        "provider": provider,
        "model": os.environ.get("WCF_LLM_MODEL", d["model"]),
        "temperature": float(os.environ.get("WCF_LLM_TEMPERATURE", d["temperature"])),
        "max_tokens": int(os.environ.get("WCF_LLM_MAX_TOKENS", d["max_tokens"])),
        "timeout": int(os.environ.get("WCF_LLM_TIMEOUT", 45)),
    }


def complete(system, messages, cfg=None):
    """messages = [{"role": "user"|"assistant", "content": str}]; returns text."""
    cfg = cfg or settings()
    if cfg["provider"] == "anthropic":
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise LLMError("ANTHROPIC_API_KEY is not set")
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=cfg["timeout"],
                          headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                          json={"model": cfg["model"], "system": system, "messages": messages,
                                "temperature": cfg["temperature"], "max_tokens": cfg["max_tokens"]})
        if r.status_code != 200:
            raise LLMError(f"Anthropic API {r.status_code}: {r.text[:200]}")
        return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
    if cfg["provider"] in ("openai", "deepseek"):
        if cfg["provider"] == "deepseek":
            key = os.environ.get("DEEPSEEK_API_KEY")
            base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
        else:
            key = os.environ.get("OPENAI_API_KEY")
            base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        if not key:
            raise LLMError(f"{'DEEPSEEK' if cfg['provider'] == 'deepseek' else 'OPENAI'}_API_KEY is not set")
        r = requests.post(f"{base}/chat/completions", timeout=cfg["timeout"],
                          headers={"Authorization": f"Bearer {key}", "content-type": "application/json"},
                          json={"model": cfg["model"], "temperature": cfg["temperature"], "max_tokens": cfg["max_tokens"],
                                "messages": [{"role": "system", "content": system}] + messages})
        if r.status_code != 200:
            raise LLMError(f"{cfg['provider']} API {r.status_code}: {r.text[:200]}")
        return r.json()["choices"][0]["message"]["content"]
    raise LLMError("offline provider: use the template narrator")
