"""Language-model providers over plain HTTP (no vendor SDK needed).

WCF_LLM_PROVIDER = offline | anthropic | openai | deepseek   (default: offline)
WCF_LLM_MODEL, WCF_LLM_TEMPERATURE, WCF_LLM_MAX_TOKENS override the defaults in prompts.py.
Current Claude models reject a non-default temperature, so none is sent to Anthropic; the amount
of thinking is set with WCF_LLM_EFFORT instead (default: low - the task is wording, not analysis).
WCF_LLM_EFFORT is also sent to DeepSeek as reasoning_effort (none | low | high | max); it is not sent
to OpenAI. For DeepSeek, temperature only has an effect when the effort is none.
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
        "temperature": None if d["temperature"] is None else float(os.environ.get("WCF_LLM_TEMPERATURE", d["temperature"])),
        "effort": os.environ.get("WCF_LLM_EFFORT", "low"),
        "max_tokens": int(os.environ.get("WCF_LLM_MAX_TOKENS", d["max_tokens"])),
        "timeout": int(os.environ.get("WCF_LLM_TIMEOUT", 60)),
    }


def _post(name, url, headers, body, timeout):
    """One POST; every transport problem becomes LLMError so the caller can fall back."""
    try:
        r = requests.post(url, timeout=timeout, headers=headers, json=body)
        if r.status_code != 200:
            raise LLMError(f"{name} API {r.status_code}: {r.text[:200]}")
        return r.json()
    except (requests.RequestException, ValueError) as e:
        raise LLMError(f"{name} API: {type(e).__name__}") from e


def _answer(name, text, stop):
    """Reject refused, cut-off and empty answers instead of showing half a letter to the RM."""
    if stop == "refusal":
        raise LLMError(f"{name}: the model refused to answer")
    if stop in ("max_tokens", "length"):
        raise LLMError(f"{name}: the answer was cut off; raise WCF_LLM_MAX_TOKENS")
    if stop in ("content_filter", "insufficient_system_resource", "aborted"):
        raise LLMError(f"{name}: the answer was not completed (finish_reason={stop})")
    if not (text or "").strip():
        raise LLMError(f"{name}: empty answer")
    return text


def complete(system, messages, cfg=None):
    """messages = [{"role": "user"|"assistant", "content": str}]; returns text."""
    cfg = cfg or settings()
    if cfg["provider"] == "anthropic":
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise LLMError("ANTHROPIC_API_KEY is not set")
        data = _post("Anthropic", "https://api.anthropic.com/v1/messages",
                     {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                     {"model": cfg["model"], "system": system, "messages": messages, "max_tokens": cfg["max_tokens"],
                      "output_config": {"effort": cfg["effort"]}}, cfg["timeout"])
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return _answer("Anthropic", text, data.get("stop_reason"))
    if cfg["provider"] in ("openai", "deepseek"):
        if cfg["provider"] == "deepseek":
            key = os.environ.get("DEEPSEEK_API_KEY")
            base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
        else:
            key = os.environ.get("OPENAI_API_KEY")
            base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        if not key:
            raise LLMError(f"{'DEEPSEEK' if cfg['provider'] == 'deepseek' else 'OPENAI'}_API_KEY is not set")
        body = {"model": cfg["model"], "temperature": cfg["temperature"], "max_tokens": cfg["max_tokens"],
                "messages": [{"role": "system", "content": system}] + messages}
        if cfg["provider"] == "deepseek":
            body["reasoning_effort"] = cfg["effort"]
        data = _post(cfg["provider"], f"{base}/chat/completions", {"Authorization": f"Bearer {key}", "content-type": "application/json"},
                     body, cfg["timeout"])
        try:
            choice = data["choices"][0]
            return _answer(cfg["provider"], choice["message"]["content"], choice.get("finish_reason"))
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"{cfg['provider']} API: unexpected response format") from e
    raise LLMError("offline provider: use the template narrator")
