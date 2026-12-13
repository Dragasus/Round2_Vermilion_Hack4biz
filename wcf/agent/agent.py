"""Agent orchestration: context -> model -> guardrails -> (retry) -> template fallback.
Every call is written to the masked audit log with the prompt hash and guard result.

source: model             - the model's answer passed every check
        template          - offline mode, no model configured
        template_fallback - the model's answer failed the checks twice
        template_error    - the model API could not be used (key, network, refusal, cut-off answer)
        blocked           - even the template failed a check: the text is withheld, not shown
"""
import hashlib
import json
import re

from . import guard, narrator
from .context import build_context
from .llm import LLMError, complete, settings
from .prompts import CONSTRAINT_PROMPT, DISCLAIMER, FEW_SHOT, SYSTEM_PROMPT, TASKS
from .. import prefs as PR
from ..audit import log
from ..privacy import mask_text

WITH_DISCLAIMER = ("customer_message", "rm_brief", "credit_memo", "owner_explain")


def _user_prompt(task, ctx, question=None):
    body = f"TASK: {task}\nHƯỚNG DẪN:\n{TASKS[task]['instruction']}\n\nCONTEXT:\n{json.dumps(ctx, ensure_ascii=False)}"
    if question:
        body += f"\n\nCÂU HỎI CỦA RM: {question}"
    return body


def _issues(task, text, ctx, case):
    g = guard.check(text, ctx, case)
    if task == "owner_explain":
        r = guard.readability(text)
        g["readability"] = r
        if not r["ok"]:
            why = [f"{r['sentences']} câu (tối đa 5)"] if r["sentences"] > 5 else []
            why += [f"câu dài nhất {r['longest']} từ"] if r["longest"] > 30 else []
            why += ["còn thuật ngữ: " + ", ".join(r["jargon"])] if r["jargon"] else []
            g["ok"], g["issues"] = False, g["issues"] + ["Bản cho chủ doanh nghiệp chưa dễ đọc: " + "; ".join(why)]
    return g


def run_task(task, result, case=None, question=None):
    if task not in TASKS:
        raise ValueError(f"unknown task {task}")
    ctx = build_context(result)
    cfg = settings()
    user = mask_text(_user_prompt(task, ctx, question), case)
    messages = [{"role": "user", "content": FEW_SHOT["user"]}, {"role": "assistant", "content": FEW_SHOT["assistant"]},
                {"role": "user", "content": user}]
    phash = hashlib.sha256((SYSTEM_PROMPT + user).encode()).hexdigest()[:12]
    attempts, text, g, source, error = [], None, None, "model", None
    if cfg["provider"] != "offline":
        for i in range(2):
            try:
                answer = complete(SYSTEM_PROMPT, messages, cfg)
            except LLMError as e:
                error = str(e)
                attempts.append({"attempt": i + 1, "error": error})
                break
            g = _issues(task, answer, ctx, case)
            attempts.append({"attempt": i + 1, "guard": g})
            if g["ok"]:
                text = answer
                break
            messages = messages + [{"role": "assistant", "content": answer},
                                   {"role": "user", "content": "Câu trả lời vi phạm quy tắc: " + "; ".join(g["issues"])
                                    + ". Viết lại, chỉ dùng số liệu có trong CONTEXT và không ngụ ý phê duyệt."}]
    if text is None:
        source = "template" if cfg["provider"] == "offline" else ("template_error" if error else "template_fallback")
        text = narrator.qa(ctx, question) if task == "qa" else narrator.TEMPLATES[task](ctx)
        g = _issues(task, text, ctx, case)
        if not g["ok"]:  # never show a text that failed the checks
            source, text = "blocked", "Bản nháp tự động không qua được bước kiểm tra nên không hiển thị. RM vui lòng soạn từ số liệu trên trang hồ sơ."
    if source != "blocked" and task in WITH_DISCLAIMER and DISCLAIMER not in text:
        text = text.rstrip() + "\n\n" + DISCLAIMER
    out = {"task": task, "title": TASKS[task]["title"], "text": text, "source": source, "provider": cfg["provider"],
           "model": cfg["model"], "temperature": cfg["temperature"], "guard": g, "attempts": attempts, "error": error, "prompt_hash": phash}
    log("agent_call", result["sme_id"], {"task": task, "source": source, "model": cfg["model"], "prompt_hash": phash,
                                           "guard_ok": g["ok"], "issues": g["issues"], "attempts": len(attempts), "error": error,
                                           "question": mask_text(question, case) if question else None,
                                           "output": mask_text(text, case)})
    return out


def read_constraints(text, sme_id, case=None):
    """Turn the customer's words into the fixed list of constraints in wcf/prefs.py.

    The model only chooses among those keys; prefs.clean() drops anything else, and the engine
    then recomputes everything. The offline parser always runs, so a model error loses nothing."""
    cfg = settings()
    found, source, error = PR.parse_text(text), "rules", None
    if cfg["provider"] != "offline" and (text or "").strip():
        try:
            answer = complete(CONSTRAINT_PROMPT, [{"role": "user", "content": mask_text(text, case)}], cfg)
            m = re.search(r"\{.*\}", answer, re.S)
            model = PR.clean(json.loads(m.group(0))) if m else {}
            if model:
                found, source = {**found, **model}, "model"
        except (LLMError, ValueError) as e:
            error = str(e)
    log("constraints_read", sme_id, {"text": mask_text(text, case), "constraints": found, "source": source, "error": error})
    return {"constraints": found, "text": PR.describe(found), "source": source, "error": error}
