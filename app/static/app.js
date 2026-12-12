// AI buttons, Q&A and what-if item filter. No framework.
(function () {
  const out = document.getElementById("aiout");
  if (out) {
    const sme = out.dataset.case;
    document.querySelectorAll("[data-task]").forEach((b) => {
      b.addEventListener("click", async () => {
        const task = b.dataset.task;
        const q = document.getElementById("q");
        const body = task === "qa" ? { question: q.value } : {};
        const box = document.createElement("div");
        box.className = "aibox loading";
        box.textContent = "Đang xử lý…";
        out.prepend(box);
        try {
          const r = await fetch(`/api/cases/${sme}/agent/${task}`, {
            method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
          });
          const j = await r.json();
          if (!r.ok) throw new Error(j.error || r.status);
          box.className = "aibox";
          const g = j.guard || { ok: true, issues: [] };
          const src = { model: "mô hình", template: "mẫu offline", template_fallback: "mẫu dự phòng (mô hình không qua kiểm tra)" }[j.source] || j.source;
          box.innerHTML = `<div class="aih"><b>${j.title}</b> <span class="muted">${src} · ${j.model} · prompt #${j.prompt_hash}</span>
            <span class="${g.ok ? "gok" : "gbad"}">${g.ok ? "✓ Qua kiểm tra số liệu và an toàn" : "⚠ " + g.issues.join("; ")}</span></div>`;
          const pre = document.createElement("div");
          pre.className = "aitext";
          pre.textContent = j.text;
          box.appendChild(pre);
          if (task === "customer_message") {
            const msg = document.getElementById("msg");
            if (msg) { msg.value = j.text; }
            const note = document.createElement("p");
            note.className = "muted";
            note.textContent = "Đã đưa bản nháp vào ô 'Nội dung gửi khách' ở bước 5 để RM chỉnh sửa và duyệt.";
            box.appendChild(note);
          }
        } catch (e) {
          box.className = "aibox err";
          box.textContent = "Lỗi: " + e.message;
        }
      });
    });
  }
  const kind = document.getElementById("wkind");
  const item = document.getElementById("witem");
  if (kind && item) {
    const sync = () => {
      let first = null;
      [...item.options].forEach((o) => { const show = o.dataset.k === kind.value; o.hidden = !show; if (show && !first) first = o; });
      if (first) item.value = first.value;
    };
    kind.addEventListener("change", sync);
    sync();
  }
})();
