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
    model: "AI model", template: "Template",
    template_fallback: "Template (the model's answer failed the checks)",
    template_error: "Template", blocked: "Hidden",
    template_rate_limited: "Template (model call limit reached)",
  };
  const out = $("aiout");
  const portfolio = out && out.dataset.portfolio === "1";  // pages without a case: questions about the whole portfolio
  async function ask(task, question) {
    const url = portfolio ? "/api/portfolio/ask" : `/api/cases/${out.dataset.case}/agent/${task}`;
    const r = await fetch(url, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(question ? { question } : {}),
    });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.status);
    return j;
  }
  const aiText = (text) => {
    const d = el("div", "aitext");
    String(text || "").split(/\*\*([^\n*]+)\*\*/g).forEach((part, i) => {
      if (i % 2) d.append(el("strong", "", part));
      else if (part) d.append(part.replace(/\*\*/g, ""));
    });
    return d;
  };
  function card(j) {
    const box = el("div", "aibox");
    const head = el("div", "aih");
    head.append(el("b", "", j.title));
    if (j.source !== "model") head.append(el("span", "muted", SOURCE[j.source]));
    if (j.source === "blocked") head.append(el("span", "gbad", "Failed checks: " + j.guard.issues.join("; ")));
    else head.append(el("span", "gok", "Figures and wording checked"));
    if (j.source !== "blocked") head.append(el("span", "draft", "Automatic draft: review before use"));
    
    if (j.privacy && j.privacy.sent_to_model && j.privacy.masked.length) {  // what the model saw instead of names
      const p = el("details", "aipriv");
      p.append(el("summary", "", `${j.privacy.masked.length} identifying ${j.privacy.masked.length === 1 ? "detail" : "details"} masked before sending to the model`));
      p.append(el("p", "muted", "The model saw only codes: " + j.privacy.masked.join(", ") + ". The real names are put back after the answer passes the checks."));
      if (j.privacy.question_as_sent) p.append(el("p", "muted", "Question as sent: " + j.privacy.question_as_sent));
      head.append(p);
    }
    if (j.rate_limit) head.append(el("p", "airate", j.rate_limit.message));
    box.append(head, aiText(j.text));
    if (j.cases && j.cases.length) {  // a customer code in the question: offer its case page
      const go = el("p", "aigo");
      j.cases.forEach((c) => { const a = el("a", "", "Open case " + c.alias); a.href = "/case/" + encodeURIComponent(c.code); go.append(a); });
      box.append(go);
    }
    return box;
  }
  // scroll the chat box, never the page behind it
  const reveal = (n) => {
    const box = n.closest(".bbody");
    if (box) box.scrollTop += n.getBoundingClientRect().top - box.getBoundingClientRect().top - 12;
  };
  async function run(tasks, question) {
    const row = el("div", tasks.length > 1 ? "voices" : "");
    row.append(el("div", "aibox loading", "Working…"));
    out.append(row);
    reveal(row);
    try {
      const answers = await Promise.all(tasks.map((t) => ask(t, question)));
      row.replaceChildren(...answers.map(card));
    } catch (e) {
      row.replaceChildren(el("div", "aibox err", "Error: " + e.message));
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
      run([portfolio ? "portfolio_qa" : "qa"], q);
    };
    document.querySelectorAll("[data-pq]").forEach((b) => b.addEventListener("click", () => {
      out.append(el("p", "you", b.dataset.pq));
      run(["portfolio_qa"], b.dataset.pq);
    }));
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
      btn.setAttribute("aria-label", open ? "Close AI assistant" : "Open AI assistant");
      if (open) (panel.querySelector("#q") || panel.querySelector(".bx")).focus({ preventScroll: true });
      else if (back) btn.focus();
    };
    btn.addEventListener("click", () => show(panel.hidden));
    panel.querySelector(".bx").addEventListener("click", () => show(false, true));
    if (wide) wide.addEventListener("click", () => {
      const on = panel.classList.toggle("wide");
      wide.setAttribute("aria-pressed", String(on));
      wide.setAttribute("aria-label", on ? "Shrink assistant panel" : "Expand assistant panel");
    });
    // move the panel anywhere on the screen by its title bar; resize from the lower-right corner.
    // Double-click the title bar to put it back. The place is remembered per browser when storage works.
    const head = panel.querySelector(".bhead"), KEY = "buddyBox";
    const clamp = () => {
      if (!panel.classList.contains("moved")) return;
      const w = Math.min(panel.offsetWidth, innerWidth - 8), h = Math.min(panel.offsetHeight, innerHeight - 8);
      panel.style.width = w + "px"; panel.style.height = h + "px";
      panel.style.left = Math.max(4, Math.min(parseFloat(panel.style.left) || 0, innerWidth - w - 4)) + "px";
      panel.style.top = Math.max(4, Math.min(parseFloat(panel.style.top) || 0, innerHeight - h - 4)) + "px";
    };
    const save = () => {
      try {
        if (panel.classList.contains("moved")) localStorage.setItem(KEY, JSON.stringify({ l: panel.style.left, t: panel.style.top, w: panel.style.width, h: panel.style.height }));
        else localStorage.removeItem(KEY);
      } catch (e) { /* storage blocked: the place is kept for this page only */ }
    };
    const free = (r) => {  // leave the dock: fix the panel where it is now
      panel.classList.add("moved");
      const h = r.height > innerHeight * 0.85 ? Math.round(innerHeight * 0.75) : r.height;  // a full-height side panel becomes a window
      Object.assign(panel.style, { left: r.left + "px", top: r.top + "px", width: r.width + "px", height: h + "px" });
    };
    const dockBack = () => {
      panel.classList.remove("moved");
      ["left", "top", "width", "height"].forEach((k) => panel.style.removeProperty(k));
      save();
    };
    if (head) {
      head.addEventListener("pointerdown", (e) => {
        if (e.button !== 0 || e.target.closest("button, a, input") || matchMedia("(max-width:640px)").matches) return;
        const r = panel.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
        let moving = false;
        head.setPointerCapture(e.pointerId);
        const move = (ev) => {
          if (!moving) {
            if (Math.abs(ev.clientX - e.clientX) + Math.abs(ev.clientY - e.clientY) < 4) return;
            moving = true;
            free(panel.getBoundingClientRect());
            panel.classList.add("dragging");
          }
          panel.style.left = ev.clientX - dx + "px";
          panel.style.top = ev.clientY - dy + "px";
          clamp();
        };
        const up = () => {
          head.removeEventListener("pointermove", move);
          head.removeEventListener("pointerup", up);
          head.removeEventListener("pointercancel", up);
          panel.classList.remove("dragging");
          if (moving) save();
        };
        head.addEventListener("pointermove", move);
        head.addEventListener("pointerup", up);
        head.addEventListener("pointercancel", up);
      });
      head.addEventListener("dblclick", (e) => { if (!e.target.closest("button")) dockBack(); });
    }
    // the corner grip resizes; the browser's own resize sets width and height, so the panel leaves the dock first
    const grip = el("span", "bgrip");
    grip.setAttribute("aria-hidden", "true");
    grip.title = "Drag to resize";
    panel.append(grip);
    grip.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      if (!panel.classList.contains("moved")) free(panel.getBoundingClientRect());
      const r = panel.getBoundingClientRect(), x0 = e.clientX, y0 = e.clientY;
      grip.setPointerCapture(e.pointerId);
      panel.classList.add("dragging");
      const move = (ev) => {
        panel.style.width = Math.max(320, Math.min(r.width + ev.clientX - x0, innerWidth - r.left - 4)) + "px";
        panel.style.height = Math.max(260, Math.min(r.height + ev.clientY - y0, innerHeight - r.top - 4)) + "px";
      };
      const up = () => { grip.removeEventListener("pointermove", move); grip.removeEventListener("pointerup", up); panel.classList.remove("dragging"); save(); };
      grip.addEventListener("pointermove", move);
      grip.addEventListener("pointerup", up);
    });
    try {
      const b = JSON.parse(localStorage.getItem(KEY) || "null");
      if (b && b.l && !matchMedia("(max-width:640px)").matches) { panel.classList.add("moved"); Object.assign(panel.style, { left: b.l, top: b.t, width: b.w, height: b.h }); }
    } catch (e) { /* no saved place */ }
    addEventListener("resize", clamp);
    btn.addEventListener("click", () => requestAnimationFrame(clamp));
    if (wide) wide.addEventListener("click", () => {  // widen a moved panel too, keeping it on screen
      if (!panel.classList.contains("moved")) return;
      panel.style.width = (panel.classList.contains("wide") ? Math.min(780, innerWidth - 24) : 430) + "px";
      clamp();
      save();
    });
    document.querySelectorAll("[data-open-ai]").forEach((b) => b.addEventListener("click", () => show(true)));
    // the side panel's question box asks through the assistant's own (guarded) question field
    const askVia = (q) => {
      q = (q || "").trim();
      if (!q || !$("q")) return;
      show(true);
      $("q").value = q;
      $("qbtn").click();
    };
    document.querySelectorAll("[data-ask]").forEach((f) => f.addEventListener("submit", (e) => {
      e.preventDefault();
      askVia(f.elements.q.value);
      f.elements.q.value = "";
    }));
    document.querySelectorAll("[data-ask-q]").forEach((b) => b.addEventListener("click", () => askVia(b.dataset.askQ)));
    // the side panel's shortcuts run the same guarded tasks as the buttons inside the assistant
    document.querySelectorAll("[data-proxy]").forEach((b) => b.addEventListener("click", () => {
      show(true);
      const t = panel.querySelector(`[data-tasks="${b.dataset.proxy}"]`);
      if (t) t.click();
    }));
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
      next.replaceChildren(first, ...(hit.length ? [group("Suggested", hit), group("Other options", steps.filter((o) => !hit.includes(o)))] : steps));
      next.value = pick ? (hit.length ? hit[0].value : "") : keep;
      $("nexthint").textContent = hit.length ? "(suggested for this reason, can be changed)" : "";
    };
    reason.addEventListener("change", () => suggest(true));
    suggest(false);
  }

  // ---------------------------------------------------------------- portfolio list: tick customers, then flag or approve them together
  const bulk = $("bulk");
  if (bulk) {
    const bar = $("bulkbar"), boxes = [...bulk.querySelectorAll('input[name="ids"]')], all = $("pick-all");
    const panes = [...bar.querySelectorAll(".bb-pane")], openers = [...bar.querySelectorAll("[data-open]")];
    const showPane = (id) => {
      panes.forEach((p) => { p.hidden = p.id !== id; });
      openers.forEach((b) => { const on = b.dataset.open === id; b.setAttribute("aria-expanded", String(on)); b.classList.toggle("on", on); });
    };
    const sync = () => {
      const n = boxes.filter((b) => b.checked).length;
      $("bb-n").textContent = n;
      bar.querySelectorAll("[data-n]").forEach((x) => { x.textContent = x.dataset.n.replace("{n}", n); });
      bar.classList.toggle("on", n > 0);
      boxes.forEach((b) => b.closest("tr").classList.toggle("picked", b.checked));
      if (all) { all.checked = n > 0 && n === boxes.length; all.indeterminate = n > 0 && n < boxes.length; }
      if (!n) showPane(null);
    };
    const setAll = (v) => { boxes.forEach((b) => { b.checked = v; }); sync(); };
    boxes.forEach((b) => b.addEventListener("change", sync));
    if (all) all.addEventListener("change", () => setAll(all.checked));
    bar.querySelector('[data-sel="all"]').addEventListener("click", () => setAll(true));
    bar.querySelector('[data-sel="none"]').addEventListener("click", () => setAll(false));
    openers.forEach((b) => b.addEventListener("click", () => {
      const id = b.dataset.open;
      showPane($(id).hidden ? id : null);
      if (!$(id).hidden) ($(id).querySelector("select, input") || b).focus();
    }));
    bulk.addEventListener("submit", (e) => {  // say what is missing before the round trip; the server checks again
      const st = e.submitter && e.submitter.value, miss = [];
      if (!boxes.some((b) => b.checked)) miss.push("No customers selected");
      if (st === "flagged" && !$("reason").value) miss.push("Choose a reason");
      if (st === "flagged" && !$("next_step").value) miss.push("Choose the next step");
      if (st === "approved" && !bulk.elements.read_ack.checked) miss.push("Confirm that you have read each customer's recommendation");
      if (!miss.length) return;
      e.preventDefault();
      const pane = $(st === "flagged" ? "bb-flag" : "bb-ok");
      let a = pane.querySelector(".alert");
      if (!a) { a = el("div", "alert"); a.setAttribute("role", "alert"); pane.prepend(a); }
      a.textContent = miss.join(". ") + ".";
    });
    sync();
  }

  // ---------------------------------------------------------------- log page: an RM can put the real values back into one line (logged)
  document.querySelectorAll("[data-reveal]").forEach((b) => b.addEventListener("click", async () => {
    const span = b.parentElement.querySelector(".lg-text");
    try {
      const r = await fetch(`/api/cases/${b.dataset.reveal}/reveal`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text: span.textContent }) });
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || r.status);
      span.textContent = j.text;
      b.replaceWith(el("span", "muted", " (shown; this view is logged)"));
    } catch (e) { b.replaceWith(el("span", "gbad", " Could not show: " + e.message)); }
  }));

  // ---------------------------------------------------------------- what-if filter
  const kind = $("wkind"), item = $("witem");
  if (kind && item) {
    const all = [...item.options];
    const sync = () => item.replaceChildren(...all.filter((o) => o.dataset.k === kind.value));
    kind.addEventListener("change", sync);
    sync();
  }

  // ---------------------------------------------------------------- balance charts: crosshair + one tooltip for all lines
  const initCharts = (root) => root.querySelectorAll(".bal").forEach((box) => {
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
  initCharts(document);

  // ---------------------------------------------------------------- scenario sliders: recompute on the server, save nothing
  const sens = document.querySelector("[data-sens]");
  if (sens) {
    const box = document.querySelector(".sens-out");
    const fmtVnd = (v) => v >= 1e9 ? "VND " + (v / 1e9).toFixed(2) + "bn" : "VND " + Math.round(v / 1e6).toLocaleString("en-US") + "m";
    const label = (inp) => {
      const o = sens.querySelector(`output[data-for="${inp.name}"]`), v = +inp.value;
      o.textContent = inp.dataset.unit === "%" ? Math.round(v * 100) + "%" : inp.dataset.unit === "vnd" ? (v ? fmtVnd(v) : "0") : v + " days";
    };
    let timer, seq = 0;
    const update = () => {
      const q = new URLSearchParams([...sens.querySelectorAll("input[type=range]")].map((i) => [i.name, i.value]));
      q.set("format", "html");
      const my = ++seq;
      box.classList.add("busy");
      fetch(`${sens.dataset.sens}?${q}`).then((r) => r.ok ? r.text() : Promise.reject(r.status)).then((html) => {
        if (my !== seq) return;
        const t = document.createElement("template");
        t.innerHTML = html;  // our own server's template, escaped by Jinja; no model text
        box.replaceChildren(t.content);
        initCharts(box);
      }).catch((e) => { box.prepend(el("p", "alert", "Could not recalculate: " + e)); }).finally(() => box.classList.remove("busy"));
    };
    sens.querySelectorAll("input[type=range]").forEach((i) => {
      label(i);
      i.addEventListener("input", () => { label(i); clearTimeout(timer); timer = setTimeout(update, 250); });
    });
  }

  // ---------------------------------------------------------------- one part of the case at a time (all parts show without JS)
  const panels = [...document.querySelectorAll("[data-panel]")], bars = [...document.querySelectorAll(".wb-nav, .tabbar")], bar = bars[0];
  const barLinks = () => bars.flatMap((b) => [...b.querySelectorAll("a")]);
  if (panels.length && bar) {
    const seenKey = "seen:" + location.pathname, prog = $("prog");
    let seen;
    try { seen = new Set(JSON.parse(sessionStorage.getItem(seenKey) || "[]")); } catch (e) { seen = new Set(); }
    const progress = () => {
      barLinks().forEach((a) => {
        const done = seen.has(a.hash.slice(1));
        a.classList.toggle("seen", done);
        a.setAttribute("aria-label", a.textContent + (done ? ", read" : ""));
      });
      if (!prog) return;
      const left = panels.filter((p) => !seen.has(p.id)), n = panels.length;
      prog.replaceChildren(`Read ${n - left.length}/${n} sections. `);
      if (left.length) {
        const a = bar.querySelector(`a[href="#${left[0].id}"]`), go = el("a", "", a.textContent);
        go.href = "#" + left[0].id;
        prog.append("Next: ", go);
      } else prog.append("You have seen everything needed to decide.");
      prog.hidden = false;
    };
    const open = (move) => {
      const id = location.hash.slice(1), inner = id && document.getElementById(id);
      const hit = panels.find((p) => p.id === id) || (inner && panels.find((p) => p.contains(inner))) || panels[0];
      panels.forEach((p) => p.classList.toggle("show", p === hit));
      seen.add(hit.id);
      try { sessionStorage.setItem(seenKey, JSON.stringify([...seen])); } catch (e) { /* private mode: progress is not kept */ }
      progress();
      barLinks().forEach((a) => {
        const on = a.hash === "#" + hit.id;
        a.classList.toggle("on", on);
        if (on) { a.setAttribute("aria-current", "true"); if (a.closest(".wb-tabs")) a.scrollIntoView({ block: "nearest", inline: "center" }); } else if (a.hash) a.removeAttribute("aria-current");
      });
      document.body.dataset.tab = hit.id;  // the decision bar shows approve and flag only on the Advisory tab
      // an old tab's id (#analyze, #approve...) is an anchor at the top of the tab that now holds it: open that tab, no jump
      const jump = inner && !panels.includes(inner) && !inner.classList.contains("anchor") && inner;
      if (jump) {
        for (let d = jump.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
        jump.scrollIntoView({ block: "start" });
      } else if (move || id) window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", () => open(true));
    open(false);
    window.addEventListener("load", () => {  // a link to a tab starts at the case headline; a link inside a tab goes to that spot
      const t = location.hash && document.getElementById(location.hash.slice(1));
      if (t && (panels.includes(t) || t.classList.contains("anchor"))) window.scrollTo(0, 0);
      else if (t) open(false);
    });
  }

  // ---------------------------------------------------------------- pop-up panels close with Escape or a click outside
  const pops = [...document.querySelectorAll(".tweak, .flagbox, .find, .demo-menu")];
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") pops.forEach((d) => { if (d.open) { d.open = false; d.querySelector("summary").focus(); } }); });
  document.addEventListener("click", (e) => pops.forEach((d) => { if (d.open && !d.contains(e.target)) d.open = false; }));
})();

// Workbench: the side panel sticks just under the case header, whatever height the header wraps to.
(() => {
  const head = document.querySelector(".wb-case");
  if (!head || !window.ResizeObserver) return;
  new ResizeObserver(() => document.body.style.setProperty("--wbh", head.offsetHeight + "px")).observe(head);
})();

// ---------------------------------------------------------------- customer profile: the left rail's sub-links follow the reader
(() => {
  const sub = document.querySelector(".ws-sub");
  if (!sub || !("IntersectionObserver" in window)) return;
  const links = [...sub.querySelectorAll("a")], seen = new Map();
  const io = new IntersectionObserver((es) => {
    es.forEach((e) => seen.set(e.target.id, e.isIntersecting ? e.boundingClientRect.top : null));
    const on = [...seen].filter(([, t]) => t !== null).sort((a, b) => a[1] - b[1])[0];
    links.forEach((a) => a.toggleAttribute("aria-current", !!on && a.hash === "#" + on[0]));
  }, { rootMargin: "-160px 0px -55% 0px" });
  links.forEach((a) => { const t = document.getElementById(a.hash.slice(1)); if (t) io.observe(t); });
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

// RM / customer switch: a white thumb slides to the chosen view before the page changes,
// and on the next page it slides in from where it was, so the two views feel like one control.
(() => {
  const nav = document.querySelector(".hbar .aud");
  if (!nav) return;
  const items = [...nav.querySelectorAll("a, .off")];
  const cur = items.findIndex((a) => a.hasAttribute("aria-current"));
  if (cur < 0) return;
  const thumb = document.createElement("i");
  thumb.className = "thumb";
  thumb.setAttribute("aria-hidden", "true");
  nav.prepend(thumb);
  nav.classList.add("slide");
  const place = (i, anim) => {
    const a = items[i];
    thumb.style.transition = anim ? "" : "none";
    thumb.style.width = a.offsetWidth + "px";
    thumb.style.transform = `translateX(${a.offsetLeft}px)`;
    items.forEach((x, k) => x.classList.toggle("on", k === i));
  };
  const saved = sessionStorage.getItem("audFrom");
  sessionStorage.removeItem("audFrom");
  const from = saved === null ? -1 : Number(saved);
  if (from >= 0 && from !== cur && items[from]) {
    place(from, false);
    requestAnimationFrame(() => requestAnimationFrame(() => place(cur, true)));
  } else {
    place(cur, false);
  }
  items.forEach((a, i) => {
    if (a.tagName !== "A" || i === cur) return;
    a.addEventListener("click", (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
      e.preventDefault();
      sessionStorage.setItem("audFrom", String(cur));
      place(i, true);
      setTimeout(() => { location.href = a.href; }, matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 260);
    });
  });
  addEventListener("pageshow", (e) => { if (e.persisted) place(cur, false); });
  addEventListener("resize", () => place(cur, false));
})();
