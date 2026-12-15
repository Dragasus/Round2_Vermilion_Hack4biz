"""How often the external language model may be called (non-functional requirement from the first workshop).

Two sliding one-minute windows: one per RM (the code of the browser, or the API actor) and one for the whole server.
Past either limit the model is not called: the answer comes from the offline template, marked as rate-limited,
so the RM still gets an answer and the provider bill and quota stay bounded. Only calls that would leave the app
count; the offline provider is never limited.

Settings (.env): WCF_AI_PER_RM_PER_MIN (default 10), WCF_AI_TOTAL_PER_MIN (default 60), 0 = no limit.
Sandbox: counts are in memory, per server process. Production: a shared counter (for example Redis) or the API gateway.
"""
import os
import threading
import time
from collections import defaultdict, deque

WINDOW = 60.0
_lock = threading.Lock()
_calls = defaultdict(deque)  # key -> times of accepted calls
TOTAL = "*"


def limits():
    return {"per_rm": int(os.environ.get("WCF_AI_PER_RM_PER_MIN", 10)), "total": int(os.environ.get("WCF_AI_TOTAL_PER_MIN", 60))}


def _trim(q, now):
    while q and now - q[0] >= WINDOW:
        q.popleft()


def take(who, now=None):
    """Reserve one model call for `who`. Returns None when allowed, else a dict saying which limit and how long to wait."""
    now = time.monotonic() if now is None else now
    lim = limits()
    who = who or "api"
    with _lock:
        mine, alls = _calls[who], _calls[TOTAL]
        _trim(mine, now)
        _trim(alls, now)
        for scope, q, cap in (("rm", mine, lim["per_rm"]), ("total", alls, lim["total"])):
            if cap and len(q) >= cap:
                return {"scope": scope, "limit": cap, "retry_after": max(1, int(WINDOW - (now - q[0])) + 1)}
        mine.append(now)
        alls.append(now)
    return None


def reset():
    with _lock:
        _calls.clear()


def message(block):
    who = "anh chị" if block["scope"] == "rm" else "cả hệ thống"
    return (f"Đã chạm giới hạn {block['limit']} lần gọi mô hình mỗi phút của {who}, nên câu trả lời này lấy từ mẫu có sẵn. "
            f"Thử lại sau khoảng {block['retry_after']} giây để có câu trả lời của mô hình.")
