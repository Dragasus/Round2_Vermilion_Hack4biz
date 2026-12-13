// AI buttons, Q&A, what-if filter, chart tooltip and step bar. No framework.
// Text from the server or the model is always written with textContent, never as HTML.
(function () {
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };

  // ---------------------------------------------------------------- AI assistant
  const SOURCE = {
    model: "Mô hình AI", template: "Mẫu có sẵn",
    template_fallback: "Mẫu có sẵn (câu trả lời của mô hình không qua kiểm tra)",
    template_error: "Mẫu có sẵn (không gọi được mô hình)", blocked: "Đã ẩn",
  };
  const out = $("aiout");
  async function ask(task, question) {
    const r = await fetch(`/api/cases/${out.dataset.case}/agent/${task}`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(question ? { question } : {}),
    });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.status);
    return j;
  }
  function card(j) {
    const box = el("div", "aibox");
    const head = el("div", "aih");
    head.append(el("b", "", j.title), el("span", "muted", j.source.startsWith("template") ? SOURCE[j.source] : `${SOURCE[j.source]} · ${j.model}`));
    if (j.source === "blocked") head.append(el("span", "gbad", "Không qua kiểm tra: " + j.guard.issues.join("; ")));
    else head.append(el("span", "gok", "Đã kiểm tra số liệu và câu chữ"));
    if (j.source !== "blocked") head.append(el("span", "draft", "Bản nháp tự động, RM đọc lại trước khi dùng"));
    if (j.error) head.append(el("span", "gbad", "Lỗi gọi mô hình: " + j.error));
    box.append(head, el("div", "aitext", j.text));
    return box;
  }
  // scroll the chat box, never the page behind it
  const reveal = (n) => {
    const box = n.closest(".bbody");
    if (box) box.scrollTop += n.getBoundingClientRect().top - box.getBoundingClientRect().top - 12;
  };
  async function run(tasks, question) {
    const row = el("div", tasks.length > 1 ? "voices" : "");
    row.append(el("div", "aibox loading", "Đang xử lý…"));
    out.append(row);
    reveal(row);
    try {
      const answers = await Promise.all(tasks.map((t) => ask(t, question)));
      row.replaceChildren(...answers.map(card));
    } catch (e) {
      row.replaceChildren(el("div", "aibox err", "Lỗi: " + e.message));
    }
    reveal(row);
  }
  if (out) {
    document.querySelectorAll("[data-tasks]").forEach((b) => b.addEventListener("click", () => {
      run(b.dataset.tasks.split(","));
    }));
    const send = () => {
      const q = $("q").value.trim();
      if (!q) return;
      out.append(el("p", "you", q));
      $("q").value = "";
      run(["qa"], q);
    };
    $("qbtn").addEventListener("click", send);
    $("q").addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });
  }

  // ---------------------------------------------------------------- the assistant in the corner
  const buddy = $("buddy");
  if (buddy) {
    const panel = $("bpanel"), btn = buddy.querySelector(".bbtn"), wide = panel.querySelector(".bwide");
    const show = (open, back) => {
      panel.hidden = !open;
      buddy.classList.toggle("open", open);
      btn.setAttribute("aria-expanded", String(open));
      btn.setAttribute("aria-label", open ? "Đóng trợ lý AI" : "Mở trợ lý AI");
      if (open) (panel.querySelector("#q") || panel.querySelector(".bx")).focus({ preventScroll: true });
      else if (back) btn.focus();
    };
    btn.addEventListener("click", () => show(panel.hidden));
    panel.querySelector(".bx").addEventListener("click", () => show(false, true));
    if (wide) wide.addEventListener("click", () => {
      const on = panel.classList.toggle("wide");
      wide.setAttribute("aria-pressed", String(on));
      wide.setAttribute("aria-label", on ? "Thu nhỏ khung trợ lý" : "Mở rộng khung trợ lý");
    });
    document.querySelectorAll("[data-open-ai]").forEach((b) => b.addEventListener("click", () => show(true)));
    // customer page: each question shows a part of the approved page, never new text
    const gout = $("guideout");
    if (gout) panel.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", () => {
      const ask = el("p", "you", b.textContent), answer = $(b.dataset.a).content.firstElementChild.cloneNode(true);
      gout.append(ask, answer);
      reveal(ask);
    }));
    panel.addEventListener("click", (e) => {  // "see it on the page": on a phone the panel would cover it, so close it
      if (e.target.closest("[data-go]") && matchMedia("(max-width:640px)").matches) show(false);
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden && panel.contains(document.activeElement)) show(false, true); });
    if (location.hash === "#ai") show(true);  // old links to the AI tab
    // sit above the decision bar, which floats at the bottom of case pages
    const dock = [...document.querySelectorAll(".dock")].find((d) => !d.closest(".wb-acts"));  // the workbench keeps its actions in the case header
    if (dock && window.ResizeObserver) {
      const fit = () => document.documentElement.style.setProperty("--dockh", dock.offsetHeight + (matchMedia("(max-width:640px)").matches ? 0 : 14) + "px");
      new ResizeObserver(fit).observe(dock);
      fit();
    }
  }

  // ---------------------------------------------------------------- flag form: suggest the next step for the chosen reason
  const reason = $("reason"), next = $("next_step");
  if (reason && next) {
    const [first, ...steps] = [...next.options];
    const group = (label, list) => { const g = el("optgroup"); g.label = label; g.append(...list); return g; };
    const suggest = (pick) => {
      const codes = (reason.selectedOptions[0].dataset.next || "").split(",").filter(Boolean);
      const keep = next.value, hit = codes.map((c) => steps.find((o) => o.value === c)).filter(Boolean);
      next.replaceChildren(first, ...(hit.length ? [group("Nên làm", hit), group("Cách khác", steps.filter((o) => !hit.includes(o)))] : steps));
      next.value = pick ? (hit.length ? hit[0].value : "") : keep;
      $("nexthint").textContent = hit.length ? "(gợi ý theo lý do, đổi được)" : "";
    };
    reason.addEventListener("change", () => suggest(true));
    suggest(false);
  }

  // ---------------------------------------------------------------- what-if filter
  const kind = $("wkind"), item = $("witem");
  if (kind && item) {
    const all = [...item.options];
    const sync = () => item.replaceChildren(...all.filter((o) => o.dataset.k === kind.value));
    kind.addEventListener("change", sync);
    sync();
  }

  // ---------------------------------------------------------------- balance charts: crosshair + one tooltip for all lines
  document.querySelectorAll(".bal").forEach((box) => {
    const data = JSON.parse(box.querySelector("script").textContent), n = data.weeks.length;
    const tip = box.querySelector(".ctip"), after = box.querySelector(".sw-after");
    box.querySelectorAll("svg.chart").forEach((svg) => {
      const x0 = +svg.dataset.x0, x1 = +svg.dataset.x1, width = svg.viewBox.baseVal.width, cross = svg.querySelector(".cross");
      const show = (i) => {
        const x = x0 + (i / (n - 1)) * (x1 - x0);
        cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.setAttribute("visibility", "visible");
        tip.replaceChildren(el("div", "muted", data.weeks[i]));
        data.series.filter((s) => !after || s.key === (after.checked ? "after" : "now")).forEach((s) => {
          const line = el("div", "tr");
          line.append(el("i", "k k-" + s.key), el("b", "", s.values[i]), el("span", "muted", s.name));
          tip.append(line);
        });
        if (data.thu) tip.append(el("div", "muted", `Thu ${data.thu[i]}, chi ${data.chi[i]}`));
        tip.hidden = false;
        const scale = svg.getBoundingClientRect().width / width, w = tip.offsetWidth;
        const left = i > n / 2 ? x * scale - w - 12 : x * scale + 12;
        tip.style.left = Math.max(0, Math.min(left, svg.getBoundingClientRect().width - w)) + "px";
      };
      const hide = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); };
      let cur = 0;
      svg.setAttribute("tabindex", "0");
      svg.addEventListener("pointermove", (e) => {
        const r = svg.getBoundingClientRect(), x = ((e.clientX - r.left) / r.width) * width;
        cur = Math.max(0, Math.min(n - 1, Math.round(((x - x0) / (x1 - x0)) * (n - 1))));
        show(cur);
      });
      svg.addEventListener("pointerleave", hide);
      svg.addEventListener("focus", () => { if (svg.matches(":focus-visible")) show(cur); });
      svg.addEventListener("blur", hide);
      svg.addEventListener("keydown", (e) => {
        if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
        e.preventDefault();
        cur = Math.max(0, Math.min(n - 1, cur + (e.key === "ArrowRight" ? 1 : -1)));
        show(cur);
      });
    });
  });

  // ---------------------------------------------------------------- one part of the case at a time (all parts show without JS)
  const panels = [...document.querySelectorAll("[data-panel]")], bar = document.querySelector(".wb-nav") || document.querySelector(".tabbar");
  if (panels.length && bar) {
    const seenKey = "seen:" + location.pathname, prog = $("prog");
    let seen;
    try { seen = new Set(JSON.parse(sessionStorage.getItem(seenKey) || "[]")); } catch (e) { seen = new Set(); }
    const progress = () => {
      bar.querySelectorAll("a").forEach((a) => {
        const done = seen.has(a.hash.slice(1));
        a.classList.toggle("seen", done);
        a.setAttribute("aria-label", a.textContent + (done ? ", đã xem" : ""));
      });
      if (!prog) return;
      const left = panels.filter((p) => !seen.has(p.id)), n = panels.length;
      prog.replaceChildren(`Đã xem ${n - left.length}/${n} phần. `);
      if (left.length) {
        const a = bar.querySelector(`a[href="#${left[0].id}"]`), go = el("a", "", a.textContent);
        go.href = "#" + left[0].id;
        prog.append("Tiếp theo: ", go);
      } else prog.append("Đủ thông tin để quyết định.");
      prog.hidden = false;
    };
    const open = (move) => {
      const id = location.hash.slice(1), hit = panels.find((p) => p.id === id) || panels[0];
      panels.forEach((p) => p.classList.toggle("show", p === hit));
      seen.add(hit.id);
      try { sessionStorage.setItem(seenKey, JSON.stringify([...seen])); } catch (e) { /* private mode: progress is not kept */ }
      progress();
      bar.querySelectorAll("a").forEach((a) => {
        const on = a.hash === "#" + hit.id;
        a.classList.toggle("on", on);
        if (on) { a.setAttribute("aria-current", "true"); a.scrollIntoView({ block: "nearest", inline: "center" }); } else a.removeAttribute("aria-current");
      });
      if (move) bar.scrollIntoView({ block: "start" }); else if (id) window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", () => open(panels.some((p) => "#" + p.id === location.hash)));
    open(false);
    window.addEventListener("load", () => { if (location.hash) window.scrollTo(0, 0); });  // a link to one part starts at the case headline
  }

  // ---------------------------------------------------------------- pop-up panels close with Escape or a click outside
  const pops = [...document.querySelectorAll(".tweak, .flagbox, .find")];
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") pops.forEach((d) => { if (d.open) { d.open = false; d.querySelector("summary").focus(); } }); });
  document.addEventListener("click", (e) => pops.forEach((d) => { if (d.open && !d.contains(e.target)) d.open = false; }));
})();

// Workbench: the side panel sticks just under the case header, whatever height the header wraps to.
(() => {
  const head = document.querySelector(".wb-case");
  if (!head || !window.ResizeObserver) return;
  new ResizeObserver(() => document.body.style.setProperty("--wbh", head.offsetHeight + "px")).observe(head);
})();

// ---------------------------------------------------------------- customer page: the section tabs follow the reader
(() => {
  const nav = document.querySelector(".c-nav");
  if (!nav || !("IntersectionObserver" in window)) return;
  const links = [...nav.querySelectorAll("a")], byId = new Map(links.map((a) => [a.hash.slice(1), a]));
  const seen = new Map();
  const io = new IntersectionObserver((es) => {
    es.forEach((e) => seen.set(e.target.id, e.isIntersecting ? e.boundingClientRect.top : null));
    const on = [...seen].filter(([, t]) => t !== null).sort((a, b) => a[1] - b[1])[0];
    links.forEach((a) => a.removeAttribute("aria-current"));
    if (on && byId.get(on[0])) byId.get(on[0]).setAttribute("aria-current", "true");
  }, { rootMargin: "-80px 0px -55% 0px" });
  byId.forEach((_, id) => { const el = document.getElementById(id); if (el) io.observe(el); });
})();
