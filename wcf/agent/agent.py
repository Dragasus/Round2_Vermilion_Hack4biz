"""Agent orchestration: context -> model -> guardrails -> (retry) -> template fallback.
Every call is written to the masked audit log with the prompt hash and guard result."""
import hashlib
import json

from . import guard, narrator
from .context import build_context
from .llm import LLMError, complete, settings
from .prompts import DISCLAIMER, FEW_SHOT, SYSTEM_PROMPT, TASKS
from ..audit import log
from ..privacy import mask_text


def _user_prompt(task, ctx, question=None):
    body = f"TASK: {task}\nHƯỚNG DẪN:\n{TASKS[task]['instruction']}\n\nCONTEXT:\n{json.dumps(ctx, ensure_ascii=False)}"
    if question:
        body += f"\n\nCÂU HỎI CỦA RM: {question}"
    return body


def run_task(task, result, case=None, question=None):
    if task not in TASKS:
        raise ValueError(f"unknown task {task}")
    ctx = build_context(result)
    cfg = settings()
    user = mask_text(_user_prompt(task, ctx, question), case)
    messages = [{"role": "user", "content": FEW_SHOT["user"]}, {"role": "assistant", "content": FEW_SHOT["assistant"]},
                {"role": "user", "content": user}]
    phash = hashlib.sha256((SYSTEM_PROMPT + user).encode()).hexdigest()[:12]
    attempts, text, g, source = [], None, None, "model"
    if cfg["provider"] != "offline":
        for i in range(2):
            try:
                text = complete(SYSTEM_PROMPT, messages, cfg)
            except LLMError as e:
                attempts.append({"attempt": i + 1, "error": str(e)})
                text = None
                break
            g = guard.check(text, ctx, case)
            attempts.append({"attempt": i + 1, "guard": g})
            if g["ok"]:
                break
            messages = messages + [{"role": "assistant", "content": text},
                                   {"role": "user", "content": "Câu trả lời vi phạm quy tắc: " + "; ".join(g["issues"])
                                    + ". Viết lại, chỉ dùng số liệu có trong CONTEXT và không ngụ ý phê duyệt."}]
            text = None
    if text is None:
        source = "template" if cfg["provider"] == "offline" else "template_fallback"
        text = narrator.qa(ctx, question) if task == "qa" else narrator.TEMPLATES[task](ctx)
        g = guard.check(text, ctx, case)
    if task in ("customer_message", "rm_brief") and DISCLAIMER not in text:
        text = text.rstrip() + "\n\n" + DISCLAIMER
    out = {"task": task, "title": TASKS[task]["title"], "text": text, "source": source, "provider": cfg["provider"],
           "model": cfg["model"], "temperature": cfg["temperature"], "guard": g, "attempts": attempts, "prompt_hash": phash}
    log("agent_call", result["sme_id"], {"task": task, "source": source, "model": cfg["model"], "prompt_hash": phash,
                                           "guard_ok": g["ok"], "issues": g["issues"], "attempts": len(attempts),
                                           "question": mask_text(question, case) if question else None,
                                           "output": mask_text(text, case)})
    return out
