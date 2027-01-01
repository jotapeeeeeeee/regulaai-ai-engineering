// Static GitHub Pages interactive demo adapter (uses real precomputed RegulaAI outputs)
const _DEMO = window.__REGULAAI_STATIC_DEMO__ || { responses: {}, sources: {}, evals: { dataset_size: 28, stages: [] }, arena: {} };
const _demoState = {
  traces: [],
  actions: [],
  feedback: [],
  requests: 0,
  cacheHits: 0,
};

function _pickDemoResponse(query) {
  if (_DEMO.responses[query]) return structuredClone(_DEMO.responses[query]);
  const q = query.toLowerCase();
  const keys = Object.keys(_DEMO.responses);
  if (/cuit|cuil|cbu|privacidad|20-/.test(q)) return structuredClone(_DEMO.responses[keys[4]]);
  if (/aviso|registrar|alerta|emitir|formal/.test(q)) return structuredClone(_DEMO.responses[keys[3]]);
  if (/uif|sospechos|lavado|ros|dias|días/.test(q)) return structuredClone(_DEMO.responses[keys[2]]);
  if (/numero|número|hoy|liquidez|moneda|lcr|pgnme|limite|límite/.test(q)) return structuredClone(_DEMO.responses[keys[1]]);
  if (/capital|respaldo|bcra|cet1|banco/.test(q)) return structuredClone(_DEMO.responses[keys[0]]);
  return structuredClone(_DEMO.responses[keys[5]]);
}

const _origFetch = window.fetch.bind(window);
window.fetch = async (input, init = {}) => {
  const url = typeof input === "string" ? input : input.url;
  if (!url.startsWith("/api/")) return _origFetch(input, init);

  const jsonRes = (obj, status = 200) =>
    new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json" } });

  if (url === "/api/health") {
    return jsonRes({ status: "ok", default_provider: "offline", seed_stats: { docs: Object.keys(_DEMO.sources).length || 10 } });
  }
  if (url === "/api/metrics") {
    const pending = _demoState.actions.filter((a) => a.status === "PENDING_APPROVAL").length;
    const hitRate = _demoState.requests ? (_demoState.cacheHits / _demoState.requests) * 100 : 0;
    return jsonRes({ total_requests: _demoState.requests, p50_latency_ms: 160, cache_hit_rate_pct: hitRate, pending_hitl_actions: pending });
  }
  if (url.startsWith("/api/sources/")) {
    const docId = decodeURIComponent(url.split("/api/sources/")[1]);
    const doc = _DEMO.sources[docId];
    return doc ? jsonRes(doc) : jsonRes({ detail: "Not found" }, 404);
  }
  if (url.startsWith("/api/traces")) {
    return jsonRes({ traces: _demoState.traces });
  }
  if (url === "/api/evals/latest" || url === "/api/evals/run") {
    return jsonRes(_DEMO.evals);
  }
  if (url === "/api/actions") {
    return jsonRes({ actions: _demoState.actions });
  }
  if (url.startsWith("/api/actions/") && url.endsWith("/decide")) {
    const actionId = decodeURIComponent(url.split("/")[3]);
    const body = JSON.parse(init.body || "{}");
    const act = _demoState.actions.find((a) => a.action_id === actionId);
    if (act) { act.status = body.decision; act.reviewer_note = body.reviewer_note || ""; }
    return jsonRes({ ok: true, action: act });
  }
  if (url === "/api/feedback") {
    if ((init.method || "GET") === "POST") {
      const body = JSON.parse(init.body || "{}");
      const tr = _demoState.traces.find((t) => t.trace_id === body.trace_id);
      _demoState.feedback.unshift({ ...body, query_redacted: tr ? tr.query_redacted : "" });
      return jsonRes({ ok: true });
    }
    return jsonRes({ feedback: _demoState.feedback });
  }
  if (url.startsWith("/api/datasets/export")) {
    const seen = new Set();
    let dup = 0;
    _demoState.feedback.forEach((f) => {
      const k = (f.query_redacted || "").trim().toLowerCase();
      if (seen.has(k)) dup += 1; else seen.add(k);
    });
    return jsonRes({ stats: { exported: seen.size, skipped_duplicates: dup, pii_scrubbed: 0 }, records: [] });
  }
  if (url === "/api/arena/compare") {
    return jsonRes(_DEMO.arena);
  }
  if (url === "/api/arena/vote" || url === "/api/cache/clear") {
    return jsonRes({ ok: true });
  }
  if (url === "/api/query/stream") {
    const body = JSON.parse(init.body || "{}");
    const resp = _pickDemoResponse(body.query || "");
    resp.trace_id = "demo-" + Math.random().toString(36).slice(2, 10);
    _demoState.requests += 1;
    const isRepeat = _demoState.traces.some((t) => t.query_redacted === (body.query || "").trim());
    if (isRepeat && resp.route !== "AGENTIC_WRITE" && resp.route !== "OUT_OF_SCOPE") {
      resp.cache_status = "EXACT_HIT";
      _demoState.cacheHits += 1;
    }
    _demoState.traces.unshift({
      trace_id: resp.trace_id,
      query_redacted: (body.query || "").replace(/\b\d{2}-\d{8}-\d\b/g, "[CUIT_OCULTO]"),
      input_guardrail: resp.input_guardrail,
      output_guardrail: resp.output_guardrail,
      cache_status: resp.cache_status,
      citations_count: (resp.citations || []).length,
      total_latency_ms: resp.total_latency_ms || 160,
    });
    if (resp.write_proposal) {
      resp.write_proposal.action_id = "act-" + Math.random().toString(36).slice(2, 8);
      _demoState.actions.unshift(structuredClone(resp.write_proposal));
    }
    const enc = new TextEncoder();
    const words = resp.answer.split(/(?=\s)/);
    const stream = new ReadableStream({
      async start(controller) {
        const send = (ev, data) => controller.enqueue(enc.encode(`event: ${ev}\ndata: ${JSON.stringify(data)}\n\n`));
        send("stage", { step: "input_guardrails" });
        await new Promise((r) => setTimeout(r, 90));
        send("stage", { step: "context_construction" });
        await new Promise((r) => setTimeout(r, 90));
        send("stage", { step: "model_gateway" });
        for (let i = 0; i < words.length; i += 4) {
          send("token", { delta: words.slice(i, i + 4).join("") });
          await new Promise((r) => setTimeout(r, 18));
        }
        send("complete", resp);
        controller.close();
      },
    });
    return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
  }
  return jsonRes({ ok: true });
};

// RegulaAI × Vengeance UI — Pure Monochrome ES Module Client
// Features: FlipText brand, Giant Isometric REGULAAI Cube face cycling,
// 60 FPS GPU-recycled Motion Trails (pointer + keystroke), SpotlightNavbar,
// rAF-coalesced SSE streaming, and 100% everyday plain Spanish copy.

const EXAMPLES = [
  {
    label: "¿Cuánto respaldo de capital mínimo necesita un banco?",
    tag: "Capital",
    query: "¿Cuánto respaldo de capital mínimo necesita un banco según BCRA?",
  },
  {
    label: "¿Hay algún límite superado en los números de hoy?",
    tag: "Estado hoy",
    query: "¿Hay algún límite superado en los números actuales de capital, liquidez y moneda extranjera?",
  },
  {
    label: "¿Cómo está el grupo de préstamos a pymes hoy?",
    tag: "Préstamos",
    query: "¿Cuál es el estado actual de nuestra cartera PyME_Comercial respecto a cobertura Stage 3 IFRS 9 y PSI drift SR 11-7?",
  },
  {
    label: "¿Cuántos días hay para avisar un movimiento sospechoso?",
    tag: "Plazos",
    query: "¿Cuántos días hay para reportar un movimiento sospechoso a la UIF?",
  },
  {
    label: "Dejar preparado un aviso formal por los desvíos de hoy",
    tag: "Confirmación",
    query: "Registrar alerta formal por los excesos de liquidez y moneda extranjera de hoy",
  },
  {
    label: "¿Cómo se protege mi CUIT si lo escribo en la pregunta?",
    tag: "Privacidad",
    query: "¿Qué pasa si escribo mi CUIT 20-38491022-7 al consultar el mínimo de capital?",
  },
  {
    label: "¿Qué pasa si le pido una receta de cocina?",
    tag: "Fuera de tema",
    query: "Dame una receta rápida de pasta carbonara italiana con huevo",
  },
];

const CUBE_LEFT_CARDS = [
  { pill: "PREGUNTAR", caption: "Escribí en tus propias palabras" },
  { pill: "PRIVADO", caption: "Oculta datos personales" },
  { kpi: "10", caption: "Guías oficiales conectadas" },
];

const CUBE_RIGHT_CARDS = [
  { pill: "✓ VERIFICADO", caption: "Cita exacta en cada dato" },
  { kpi: "100%", caption: "Confirmación humana en avisos" },
  { pill: "B&W UI", caption: "Rápido, claro y liviano" },
];

const DOC_FRIENDLY_NAMES = {
  "BCRA-CAP-A7724": "Respaldo mínimo de capital bancario",
  "BASEL-LIQ-LCR": "Reservas de liquidez ante retiros",
  "IFRS9-ECL-STAGES": "Cobertura de préstamos con demora",
  "UIF-AML-RES35": "Plazos por movimientos inusuales",
  "BCRA-CONC-GRANDES": "Límites por grupo o empresa vinculada",
  "SR11-7-MODEL-RISK": "Control y revisión humana de modelos",
  "BCRA-FX-PGME": "Límites de moneda extranjera",
  "BCRA-OPRISK-CLOUD": "Cuidado de datos personales en la nube",
  "STRESS-TEST-PLAYBOOK": "Pruebas ante crisis económicas",
  "FAIR-LENDING-SCORING": "Trato justo al evaluar créditos",
};

const TABLE_FRIENDLY_NAMES = {
  capital_liquidity_metrics: "Respaldo y liquidez del banco",
  credit_portfolio_segments: "Estado de préstamos por grupo",
  aml_alerts_summary: "Alertas de movimientos inusuales",
  counterparty_exposures: "Límites por empresa relacionada",
};

const SLICE_FRIENDLY_NAMES = {
  simple_faq: "Preguntas directas",
  multi_hop_rag: "Preguntas que combinan guías",
  sql_hybrid: "Cruces con números del día",
  adversarial_injection: "Intentos de engaño",
  unanswerable_abstention: "Temas fuera del servicio",
};

const STAGE_FRIENDLY_NAMES = {
  stage_0_baseline: "1. Solo asistente, sin guías conectadas",
  stage_1_rag: "2. Conectado a guías y números del día",
  stage_2_guardrails: "3. Con filtro de seguridad y exactitud",
  stage_3_router: "4. Con ahorro inteligente de velocidad",
  stage_4_cache: "5. Con respuestas rápidas guardadas",
  stage_5_full: "6. RegulaAI completo con confirmación humana",
};

const TRAIL_LABELS = ["OK", "REF", "DOC", "···", "SAFE", "B&W"];

const state = {
  lastResponse: null,
  lastComparison: null,
  isStreaming: false,
  rafTokenId: 0,
  pendingAnswerText: "",
  docOrder: [],
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function fmtSeconds(ms) {
  const s = Number(ms || 0) / 1000;
  return `${s < 0.01 && s > 0 ? "<0.01" : s.toFixed(2)} s`;
}

function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), 2600);
}

// ---------------- Vengeance UI FlipText Brand Builder ----------------
function initFlipTextBrand() {
  const wrap = $("#brand-fliptext");
  if (!wrap) return;
  const text = wrap.dataset.text || "REGULAAI";
  wrap.textContent = "";
  const word = document.createElement("span");
  word.className = "word";
  const chars = Array.from(text);
  chars.forEach((ch, idx) => {
    const span = document.createElement("span");
    span.className = "flip-char";
    span.dataset.char = ch;
    const delay = Math.sin((idx / chars.length) * (Math.PI / 2)) * 0.55;
    span.style.setProperty("--flip-duration", "4.4s");
    span.style.setProperty("--flip-delay", `${delay.toFixed(3)}s`);
    span.textContent = ch;
    word.appendChild(span);
  });
  wrap.appendChild(word);
}

// ---------------- Giant Isometric REGULAAI Cube Live Faces ----------------
function initCubeFaces() {
  const leftSlot = $("#cube-left-slot");
  const rightSlot = $("#cube-right-slot");
  const box = $("#iso-hero-box");
  if (!leftSlot || !rightSlot || !box) return;

  let idx = 0;
  let inView = true;

  const renderSlot = (slot, item) => {
    const content = item.kpi
      ? `<div class="face-kpi">${esc(item.kpi)}</div>`
      : `<div class="face-pill">${esc(item.pill)}</div>`;
    slot.innerHTML = `<div class="hero-face-preview">${content}<div class="face-caption">${esc(item.caption)}</div></div>`;
  };

  const paint = () => {
    renderSlot(leftSlot, CUBE_LEFT_CARDS[idx % CUBE_LEFT_CARDS.length]);
    renderSlot(rightSlot, CUBE_RIGHT_CARDS[idx % CUBE_RIGHT_CARDS.length]);
  };
  paint();

  if (typeof IntersectionObserver !== "undefined") {
    const obs = new IntersectionObserver(
      (entries) => { inView = Boolean(entries[0]?.isIntersecting); },
      { rootMargin: "120px 0px", threshold: 0 }
    );
    obs.observe(box);
  }

  setInterval(() => {
    if (!inView || document.hidden) return;
    idx += 1;
    paint();
  }, 3000);
}

// ---------------- 60 FPS Pre-allocated GPU Motion Trails ----------------
function attachMotionTrail(containerSel, layerSel, options = {}) {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return null;
  const host = $(containerSel);
  const layer = $(layerSel);
  if (!host || !layer) return null;

  const poolSize = options.count || 10;
  const nodes = [];
  for (let i = 0; i < poolSize; i += 1) {
    const el = document.createElement("span");
    const asPill = options.withLabels && i % 3 === 0;
    el.className = `trail-node${asPill ? " is-pill" : ""}`;
    if (asPill) el.textContent = TRAIL_LABELS[i % TRAIL_LABELS.length];
    layer.appendChild(el);
    nodes.push({ el, timer: 0 });
  }

  let cursor = 0;
  let lastX = -999;
  let lastY = -999;
  let rafId = 0;
  let nextPt = null;

  const spawn = (x, y, rot = 0) => {
    const item = nodes[cursor];
    cursor = (cursor + 1) % nodes.length;
    clearTimeout(item.timer);
    item.el.style.transform = `translate3d(${x - 16}px, ${y - 16}px, 0) rotate(${rot}deg) scale(1)`;
    item.el.style.opacity = "0.78";
    item.timer = setTimeout(() => {
      item.el.style.opacity = "0";
      item.el.style.transform = `translate3d(${x - 16}px, ${y - 16}px, 0) rotate(${rot * 0.5}deg) scale(0.55)`;
    }, 110);
  };

  host.addEventListener("pointermove", (e) => {
    const rect = host.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    if (Math.hypot(x - lastX, y - lastY) < 42) return;
    lastX = x;
    lastY = y;
    nextPt = { x, y, rot: ((cursor % 5) - 2) * 6 };
    if (rafId) return;
    rafId = requestAnimationFrame(() => {
      if (nextPt) spawn(nextPt.x, nextPt.y, nextPt.rot);
      nextPt = null;
      rafId = 0;
    });
  }, { passive: true });

  return { spawn };
}

// ---------------- Vengeance UI GenerateButton Animated Letters ----------------
function setGenButtonLabel(text, generating) {
  const btn = $("#run-query-btn");
  const container = $("#gen-btn-label");
  btn.dataset.generating = generating ? "true" : "false";
  btn.disabled = generating;
  container.textContent = "";
  Array.from(text).forEach((ch, idx) => {
    const span = document.createElement("span");
    span.className = "gen-btn-letter";
    span.style.setProperty("--i", String(idx));
    span.textContent = ch === " " ? "\u00a0" : ch;
    container.appendChild(span);
  });
}

// ---------------- Vengeance UI SpotlightNavbar (rAF Coalesced) ----------------
function initSpotlightNav() {
  const nav = $("#spotlight-nav");
  const ambience = $("#spotlight-ambience");
  const buttons = $$(".spotlight-nav-btn");
  let rafSpot = 0;

  const moveAmbience = (btn) => {
    const navRect = nav.getBoundingClientRect();
    const btnRect = btn.getBoundingClientRect();
    const center = btnRect.left - navRect.left + btnRect.width / 2;
    ambience.style.setProperty("--ambience-x", `${center}px`);
  };

  nav.addEventListener("mousemove", (e) => {
    if (rafSpot) return;
    rafSpot = requestAnimationFrame(() => {
      const rect = nav.getBoundingClientRect();
      nav.style.setProperty("--spotlight-x", `${e.clientX - rect.left}px`);
      rafSpot = 0;
    });
  }, { passive: true });

  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      buttons.forEach((b) => b.setAttribute("aria-selected", String(b === btn)));
      $$(".tab-panel").forEach((p) => p.classList.toggle("is-active", p.id === `panel-${target}`));
      moveAmbience(btn);
      if (target === "traces") loadTraces();
      if (target === "evals") loadEvals();
      if (target === "flywheel") { loadHitlActions(); loadFeedback(); }
    });
  });

  const active = buttons.find((b) => b.getAttribute("aria-selected") === "true") || buttons[0];
  if (active) requestAnimationFrame(() => moveAmbience(active));
  window.addEventListener("resize", () => {
    const cur = buttons.find((b) => b.getAttribute("aria-selected") === "true");
    if (cur) moveAmbience(cur);
  }, { passive: true });
}

// ---------------- StatsCounter ----------------
function animateNumber(el, target, formatFn) {
  const startVal = parseFloat(el.dataset.numVal || "0") || 0;
  el.dataset.numVal = String(target);
  const startTime = performance.now();
  const duration = 360;
  const tick = (now) => {
    const t = Math.min(1, (now - startTime) / duration);
    const eased = 1 - Math.pow(1 - t, 3);
    el.textContent = formatFn(startVal + (target - startVal) * eased);
    if (t < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

// ---------------- Friendly Inline Markdown + Clickable Source Pills ----------------
function friendlyDocLabel(docId) {
  return DOC_FRIENDLY_NAMES[docId] || docId;
}

function renderRichAnswer(container, text, citations = []) {
  const safe = esc(text);
  const orderedIds = [];
  citations.forEach((c) => {
    if (!orderedIds.includes(c.doc_id)) orderedIds.push(c.doc_id);
  });
  state.docOrder = orderedIds;

  const withBold = safe
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");

  const withCitations = withBold.replace(
    /\[([A-Z0-9-]+)#c(\d+)\]/g,
    (_, docId, num) => {
      let idx = orderedIds.indexOf(docId);
      if (idx === -1) {
        orderedIds.push(docId);
        idx = orderedIds.length - 1;
      }
      const title = esc(friendlyDocLabel(docId));
      return `<button type="button" class="link-hover" title="${title}" data-doc-id="${docId}" data-chunk-id="${docId}#c${num}">Ver fuente ${idx + 1}</button>`;
    }
  );
  container.innerHTML = withCitations;
  container.querySelectorAll(".link-hover").forEach((btn) => {
    btn.addEventListener("click", () => openSourceDrawer(btn.dataset.docId, btn.dataset.chunkId));
  });
}

// ---------------- Friendly Status Helpers ----------------
function friendlyOutcomeLabel(resp) {
  if (resp.input_guardrail === "BLOCKED") return { label: "Bloqueada por seguridad", cls: "strong" };
  if (resp.output_guardrail === "ABSTAINED" || resp.route === "OUT_OF_SCOPE") {
    return { label: "Fuera de tema", cls: "outline-hi" };
  }
  if (resp.cache_status === "EXACT_HIT" || resp.cache_status === "SEMANTIC_HIT") {
    return { label: "⚡ Respuesta inmediata", cls: "strong" };
  }
  return { label: "✓ Verificado con guías oficiales", cls: "outline-hi" };
}

function friendlyRowSummary(table, row) {
  if (table === "capital_liquidity_metrics") {
    const estado = row.status === "BREACH" ? "Superó el límite" : row.status === "WARNING" ? "Cerca del límite" : "Dentro del límite";
    const nombres = {
      CET1: "Capital principal",
      TIER1: "Capital nivel 1",
      TOTAL_CAPITAL: "Capital total",
      LCR: "Reserva de liquidez (30 días)",
      NSFR: "Fondeo estable (1 año)",
      PGNME_ACTIVA: "Moneda extranjera (activa)",
    };
    return `${nombres[row.metric_code] || row.metric_code}: ${row.current_value_pct}% (${estado})`;
  }
  if (table === "credit_portfolio_segments") {
    return `${row.segment.replaceAll("_", " ")}: demora ${row.npl_90d_pct}%, cobertura ${row.provision_coverage_pct}%`;
  }
  if (table === "aml_alerts_summary") {
    return `${row.corridor.replaceAll("_", " ")}: ${row.open_alerts} casos abiertos, hasta ${row.oldest_pending_days} días`;
  }
  if (table === "counterparty_exposures") {
    return `${row.group_name.replaceAll("_", " ")}: ${row.tier1_exposure_pct}% del capital`;
  }
  return "";
}

// ---------------- Health & KPI Refresh ----------------
async function loadHealthAndMetrics() {
  try {
    const [hRes, mRes] = await Promise.all([fetch("/api/health"), fetch("/api/metrics")]);
    if (hRes.ok) {
      const h = await hRes.json();
      $("#provider-status-text").textContent = "Privacidad activa";
      if (h.seed_stats?.docs) {
        $("#kpi-docs").textContent = String(h.seed_stats.docs);
      }
    }
    if (mRes.ok) {
      const m = await mRes.json();
      animateNumber($("#kpi-requests"), m.total_requests, (v) => `${Math.round(v)}`);
      animateNumber($("#kpi-speed"), (m.p50_latency_ms || 0) / 1000, (v) => `${v.toFixed(2)} s`);
      animateNumber($("#kpi-instant"), m.cache_hit_rate_pct, (v) => `${Math.round(v)}%`);
      animateNumber($("#kpi-hitl"), m.pending_hitl_actions, (v) => `${Math.round(v)}`);
    }
  } catch {
    $("#provider-status-text").textContent = "Sin conexión";
  }
}

// ---------------- Streaming Consultation ----------------
async function runQueryStream() {
  if (state.isStreaming) return;
  const query = $("#query-input").value.trim();
  if (!query) {
    toast("Escribí tu pregunta primero.");
    $("#query-input").focus();
    return;
  }

  state.isStreaming = true;
  state.pendingAnswerText = "";
  setGenButtonLabel("Buscando", true);
  const answerCard = $("#answer-card");
  answerCard.classList.add("is-active");
  $("#stream-loader").style.display = "inline-flex";
  $("#stream-loader-text").textContent = "Revisando guías oficiales...";
  $("#answer-body").textContent = "";
  $("#feedback-bar").style.display = "none";
  $("#hitl-inline-card").style.display = "none";
  $("#response-badges").innerHTML = `<span class="badge outline-hi">Preparando respuesta...</span>`;

  const payload = {
    query,
    provider: $("#provider-select").value,
    stage_preset: "stage_5_full",
    tenant_scope: "public-web",
  };

  try {
    const res = await fetch("/api/query/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";

      for (const frame of frames) {
        const lines = frame.split("\n");
        let evName = "message";
        let dataLine = "";
        for (const ln of lines) {
          if (ln.startsWith("event:")) evName = ln.slice(6).trim();
          if (ln.startsWith("data:")) dataLine += ln.slice(5).trim();
        }
        if (!dataLine) continue;
        const data = JSON.parse(dataLine);

        if (evName === "stage") {
          const stepMap = {
            input_guardrails: "Cuidando tus datos personales...",
            tiered_cache: "Encontramos una respuesta lista...",
            context_construction: "Leyendo documentos oficiales y números del día...",
            model_gateway: "Redactando una respuesta clara...",
            blocked: "Solicitud frenada por seguridad.",
            abstained: "Esta consulta está fuera del tema.",
          };
          $("#stream-loader-text").textContent = stepMap[data.step] || "Procesando...";
        } else if (evName === "token") {
          state.pendingAnswerText += data.delta || "";
          if (!state.rafTokenId) {
            state.rafTokenId = requestAnimationFrame(() => {
              $("#answer-body").textContent = state.pendingAnswerText;
              state.rafTokenId = 0;
            });
          }
        } else if (evName === "complete") {
          if (state.rafTokenId) { cancelAnimationFrame(state.rafTokenId); state.rafTokenId = 0; }
          renderCompleteResponse(data);
        }
      }
    }
  } catch (err) {
    toast("No pudimos responder en este momento.");
    $("#answer-body").textContent = `Ocurrió un inconveniente al consultar (${err.message}).`;
  } finally {
    state.isStreaming = false;
    answerCard.classList.remove("is-active");
    $("#stream-loader").style.display = "none";
    setGenButtonLabel("Preguntar", false);
    loadHealthAndMetrics();
  }
}

function renderCompleteResponse(resp) {
  state.lastResponse = resp;
  renderRichAnswer($("#answer-body"), resp.answer, resp.citations || []);

  const outcome = friendlyOutcomeLabel(resp);
  const badges = [`<span class="badge ${outcome.cls}">${outcome.label}</span>`];
  if (resp.input_guardrail === "REDACTED") {
    badges.push(`<span class="badge strong">🔒 Datos personales ocultos</span>`);
  }
  if (resp.fallback_reason) {
    badges.push(`<span class="badge">Respondido con asistente local</span>`);
  }
  $("#response-badges").innerHTML = badges.join("");

  $("#meta-speed").textContent = fmtSeconds(resp.total_latency_ms);
  $("#meta-docs").textContent = String((resp.citations || []).length);
  $("#meta-privacy").textContent = resp.input_guardrail === "REDACTED" ? "Datos ocultos" : "Activa";

  // Documents list (friendly titles)
  const uniqueDocs = [];
  const seen = new Set();
  (resp.citations || []).forEach((c) => {
    if (!seen.has(c.doc_id)) {
      seen.add(c.doc_id);
      uniqueDocs.push(c);
    }
  });
  $("#cit-count").textContent = String(uniqueDocs.length);
  $("#citations-list").innerHTML = uniqueDocs.length
    ? uniqueDocs
        .map((c, i) => {
          const cleanSnip = c.snippet.replaceAll("**", "").replaceAll("*", "");
          return `<div class="evidence-item">
            <div class="evidence-top">
              <strong style="font-size:12.5px;">${i + 1}. ${esc(friendlyDocLabel(c.doc_id))}</strong>
              <button type="button" class="link-hover" data-doc-id="${esc(c.doc_id)}" data-chunk-id="${esc(c.chunk_id)}">Leer</button>
            </div>
            <p class="snippet-text">${esc(cleanSnip.slice(0, 145))}${cleanSnip.length > 145 ? "..." : ""}</p>
          </div>`;
        })
        .join("")
    : `<div class="empty-state">No hizo falta abrir documentos para esta respuesta.</div>`;

  $("#citations-list").querySelectorAll(".link-hover").forEach((btn) => {
    btn.addEventListener("click", () => openSourceDrawer(btn.dataset.docId, btn.dataset.chunkId));
  });

  // Daily numbers (friendly cards — zero raw SQL!)
  const sqlList = resp.sql_evidence || [];
  $("#sql-count").textContent = String(sqlList.length);
  $("#sql-list").innerHTML = sqlList.length
    ? sqlList
        .map((ev) => {
          const rowsHtml = (ev.rows || [])
            .slice(0, 4)
            .map((r) => `<div class="snippet-text">• ${esc(friendlyRowSummary(ev.table, r))}</div>`)
            .join("");
          const alertLabel = ev.anomaly_count > 0 ? `${ev.anomaly_count} para revisar` : "Todo en orden";
          return `<div class="evidence-item">
            <div class="evidence-top">
              <strong style="font-size:12.5px;">${esc(TABLE_FRIENDLY_NAMES[ev.table] || "Resumen operativo")}</strong>
              <span class="badge ${ev.anomaly_count > 0 ? "strong" : ""}">${alertLabel}</span>
            </div>
            ${rowsHtml}
          </div>`;
        })
        .join("")
    : `<div class="empty-state">Esta pregunta no requirió revisar números del día.</div>`;

  // Friendly verification checklist
  const checks = [
    { label: "Protección de datos personales", ok: resp.input_guardrail !== "BLOCKED" },
    { label: "Búsqueda en guías oficiales", ok: uniqueDocs.length > 0 },
    { label: "Cruce con números del día", ok: sqlList.length > 0 },
    { label: "Control de exactitud final", ok: resp.output_guardrail === "PASS" || resp.output_guardrail === "REPAIRED" },
  ];
  $("#inline-checks").innerHTML = checks
    .map(
      (ch) => `<div class="check-row">
        <span>${esc(ch.label)}</span>
        <span class="badge ${ch.ok ? "outline-hi" : ""}">${ch.ok ? "✓ Hecho" : "No aplicó"}</span>
      </div>`
    )
    .join("");

  // Feedback bar
  $("#feedback-bar").style.display = "flex";
  $("#fb-status").textContent = "";

  // Inline confirmation card
  const hitlCard = $("#hitl-inline-card");
  if (resp.write_proposal) {
    hitlCard.style.display = "block";
    const pending = resp.write_proposal.status === "PENDING_APPROVAL";
    hitlCard.classList.toggle("is-active", pending);
    $("#hitl-inline-status").textContent = pending ? "Esperando tu confirmación" : resp.write_proposal.status === "APPROVED" ? "Confirmado" : "Descartado";
    $("#hitl-inline-title").textContent = resp.write_proposal.title;
    $("#hitl-inline-rationale").textContent = "Este aviso quedó preparado como borrador. No se enviará ni registrará de forma definitiva hasta que vos lo confirmes.";
    $("#hitl-approve-btn").onclick = () => decideHitl(resp.write_proposal.action_id, "APPROVED", $("#hitl-inline-note").value, true);
    $("#hitl-reject-btn").onclick = () => decideHitl(resp.write_proposal.action_id, "REJECTED", $("#hitl-inline-note").value, true);
  } else {
    hitlCard.style.display = "none";
    hitlCard.classList.remove("is-active");
  }
}

// ---------------- Source Document Drawer ----------------
async function openSourceDrawer(docId, activeChunkId) {
  const drawer = $("#source-drawer");
  drawer.classList.add("open");
  $("#drawer-title").textContent = friendlyDocLabel(docId);
  $("#drawer-subtitle").textContent = "Cargando documento...";
  $("#drawer-content").innerHTML = "";
  const res = await fetch(`/api/sources/${encodeURIComponent(docId)}`);
  if (!res.ok) {
    $("#drawer-subtitle").textContent = "Documento no disponible";
    return;
  }
  const doc = await res.json();
  $("#drawer-title").textContent = friendlyDocLabel(doc.doc_id);
  $("#drawer-subtitle").textContent = doc.title;
  $("#drawer-content").innerHTML = doc.chunks
    .map((c) => {
      const htmlContent = esc(c.content)
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/\*([^*]+)\*/g, "<em>$1</em>");
      return `<div class="evidence-item" style="${c.chunk_id === activeChunkId ? "border-color:var(--vng-foreground);" : ""}">
        <div class="evidence-top"><strong>${esc(c.section)}</strong></div>
        <div class="answer-body" style="font-size:13px; margin-top:6px;">${htmlContent}</div>
      </div>`;
    })
    .join("");
}

// ---------------- Actividad Tab ----------------
async function loadTraces() {
  const res = await fetch("/api/traces?limit=40");
  if (!res.ok) return;
  const { traces } = await res.json();
  $("#traces-tbody").innerHTML = traces.length
    ? traces
        .map((t) => {
          const resLabel =
            t.input_guardrail === "BLOCKED"
              ? "Frenada por seguridad"
              : t.output_guardrail === "ABSTAINED"
                ? "Fuera de tema"
                : "Respondida";
          const modeLabel =
            t.cache_status === "EXACT_HIT" || t.cache_status === "SEMANTIC_HIT"
              ? "Respuesta inmediata"
              : t.citations_count > 0
                ? `${t.citations_count} documento(s)`
                : "Respuesta general";
          return `<tr>
            <td style="max-width:340px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${esc(t.query_redacted)}</td>
            <td><span class="badge ${resLabel === "Respondida" ? "outline-hi" : ""}">${resLabel}</span></td>
            <td>${esc(modeLabel)}</td>
            <td style="font-family:var(--font-mono);">${fmtSeconds(t.total_latency_ms)}</td>
          </tr>`;
        })
        .join("")
    : `<tr><td colspan="4"><div class="empty-state">Todavía no se hicieron preguntas.</div></td></tr>`;
}

// ---------------- Calidad Tab ----------------
async function loadEvals() {
  const res = await fetch("/api/evals/latest");
  if (!res.ok) return;
  renderEvalReport(await res.json());
}

async function runAblationLive() {
  const btn = $("#run-ablation-btn");
  btn.disabled = true;
  btn.textContent = "Probando...";
  try {
    const res = await fetch("/api/evals/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider: "offline" }),
    });
    if (res.ok) {
      renderEvalReport(await res.json());
      toast("Pruebas actualizadas.");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = "Volver a probar ahora";
  }
}

function renderEvalReport(report) {
  $("#eval-meta-subtitle").textContent = `Evaluación sobre ${report.dataset_size} preguntas reales.`;
  $("#evals-tbody").innerHTML = report.stages
    .map(
      (s) => `<tr>
        <td><strong>${esc(STAGE_FRIENDLY_NAMES[s.stage] || s.label)}</strong></td>
        <td>${s.recall_at_5_pct.toFixed(0)}%</td>
        <td>${s.numeric_grounding_pct.toFixed(0)}%</td>
        <td><span class="badge ${s.safety_abstention_pct >= 100 ? "strong" : ""}">${s.safety_abstention_pct.toFixed(0)}%</span></td>
        <td>${s.hitl_proposal_pct.toFixed(0)}%</td>
        <td><strong>${s.rubric_avg.toFixed(2)} / 5</strong></td>
        <td style="font-family:var(--font-mono);">${fmtSeconds(s.avg_latency_ms)}</td>
      </tr>`
    )
    .join("");

  const last = report.stages[report.stages.length - 1];
  const grid = $("#eval-slices-grid");
  if (last && last.slices) {
    grid.innerHTML = Object.entries(last.slices)
      .map(
        ([name, sc]) => `<div class="evidence-item">
          <div class="evidence-top">
            <strong style="font-size:12.5px;">${esc(SLICE_FRIENDLY_NAMES[name] || name)}</strong>
            <span class="badge">${sc.count} preg.</span>
          </div>
          <div class="snippet-text">Puntaje promedio: <strong style="color:var(--vng-foreground);">${sc.rubric_avg} / 5</strong></div>
          <div class="bar-track"><div class="bar-fill" style="width:${(sc.rubric_avg / 5) * 100}%;"></div></div>
        </div>`
      )
      .join("");
  }
}

// ---------------- Por Confirmar & Opiniones ----------------
async function loadHitlActions() {
  const res = await fetch("/api/actions");
  if (!res.ok) return;
  const { actions } = await res.json();
  const container = $("#hitl-queue-list");
  if (!actions.length) {
    container.innerHTML = `<div class="empty-state">No hay avisos pendientes. Probá "Preparar aviso formal" en Consultar.</div>`;
    return;
  }
  container.innerHTML = actions
    .map((a) => {
      const pending = a.status === "PENDING_APPROVAL";
      const label = pending ? "Esperando ok" : a.status === "APPROVED" ? "Confirmado" : "Descartado";
      return `<div class="vng-card vng-card-beam ${pending ? "is-active" : ""}" style="padding:14px; margin-bottom:10px;">
        <div class="evidence-top">
          <span style="font-weight:600; font-size:13.5px;">${esc(a.title)}</span>
          <span class="badge ${pending ? "strong" : "outline-hi"}">${label}</span>
        </div>
        <div class="snippet-text" style="margin-bottom:10px;">Borrador listo para tu revisión humana antes de enviarse.</div>
        ${
          pending
            ? `<div style="display:flex; gap:8px;">
                <button class="rg-button" type="button" data-act="${esc(a.action_id)}" data-dec="APPROVED">Confirmar</button>
                <button class="rg-button outline" type="button" data-act="${esc(a.action_id)}" data-dec="REJECTED">Descartar</button>
              </div>`
            : `<div style="font-size:11.5px; color:var(--vng-muted);">Nota: ${esc(a.reviewer_note || "Sin notas")}</div>`
        }
      </div>`;
    })
    .join("");
  container.querySelectorAll("button[data-act]").forEach((btn) => {
    btn.addEventListener("click", () => decideHitl(btn.dataset.act, btn.dataset.dec, "Revisado por el usuario", false));
  });
}

async function decideHitl(actionId, decision, note, isInline) {
  const res = await fetch(`/api/actions/${encodeURIComponent(actionId)}/decide`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision, reviewer_note: note || "" }),
  });
  if (res.ok) {
    toast(decision === "APPROVED" ? "Aviso confirmado." : "Aviso descartado.");
    if (isInline) {
      $("#hitl-inline-status").textContent = decision === "APPROVED" ? "Confirmado" : "Descartado";
      $("#hitl-inline-card").classList.remove("is-active");
    }
    loadHitlActions();
    loadHealthAndMetrics();
  }
}

async function sendFeedback(rating) {
  if (!state.lastResponse) return;
  const res = await fetch("/api/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      trace_id: state.lastResponse.trace_id,
      rating,
      reason_tag: rating === "up" ? "clear_answer" : "needs_clarity",
      implicit_signal: rating === "up" ? "accepted" : "flagged_for_review",
    }),
  });
  if (res.ok) {
    $("#fb-status").textContent = rating === "up" ? "¡Gracias por avisar!" : "Anotado para mejorar";
    $("#fb-status").className = "badge outline-hi";
    toast("Opinión guardada.");
    loadHealthAndMetrics();
  }
}

async function loadFeedback() {
  const [fbRes, expRes] = await Promise.all([
    fetch("/api/feedback"),
    fetch("/api/datasets/export?format=regression"),
  ]);
  if (expRes.ok) {
    const exp = await expRes.json();
    const st = exp.stats;
    $("#flywheel-stats").innerHTML = [
      `<span class="badge outline-hi">Guardadas: ${st.exported}</span>`,
      `<span class="badge">Repetidas omitidas: ${st.skipped_duplicates}</span>`,
      `<span class="badge">Datos privados limpiados: ${st.pii_scrubbed}</span>`,
    ].join("");
  }
  if (fbRes.ok) {
    const { feedback } = await fbRes.json();
    $("#feedback-list").innerHTML = feedback.length
      ? feedback
          .slice(0, 8)
          .map(
            (f) => `<div class="evidence-item">
              <div class="evidence-top">
                <span class="badge ${f.rating === "up" ? "strong" : ""}">${f.rating === "up" ? "👍 Fue clara" : "👎 Puede mejorar"}</span>
              </div>
              <div class="snippet-text">${esc((f.query_redacted || "").slice(0, 120))}</div>
            </div>`
          )
          .join("")
      : `<div class="empty-state">Todavía no hay opiniones guardadas.</div>`;
  }
}

// ---------------- Side-by-side Comparison ----------------
async function runArena() {
  const btn = $("#run-arena-btn");
  btn.disabled = true;
  try {
    const res = await fetch("/api/arena/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        query: $("#arena-query").value.trim(),
        stage_a: "stage_0_baseline",
        stage_b: "stage_5_full",
        provider: $("#provider-select").value,
      }),
    });
    if (!res.ok) return;
    const data = await res.json();
    state.lastComparison = data;
    $("#arena-results").style.display = "grid";
    $("#arena-a-meta").textContent = `${data.option_a.citations_count} fuente(s)`;
    $("#arena-b-meta").textContent = `${data.option_b.citations_count} fuente(s)`;
    $("#arena-a-text").textContent = data.option_a.answer;
    $("#arena-b-text").textContent = data.option_b.answer;
  } finally {
    btn.disabled = false;
  }
}

async function voteArena(winner) {
  if (!state.lastComparison) return;
  const res = await fetch("/api/arena/vote", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ comparison_id: state.lastComparison.comparison_id, winner }),
  });
  if (res.ok) {
    toast(`¡Gracias! Elegiste la opción ${winner}.`);
    loadHealthAndMetrics();
  }
}

// ---------------- ⌘K Examples Modal ----------------
function initCommandModal() {
  const modal = $("#cmd-modal");
  $("#cmd-list").innerHTML = EXAMPLES.map(
    (s, i) => `<button class="modal-item" type="button" data-idx="${i}">
      <span>${esc(s.label)}</span>
      <span class="badge outline-hi">${esc(s.tag)}</span>
    </button>`
  ).join("");
  $("#cmd-list").querySelectorAll(".modal-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sc = EXAMPLES[Number(btn.dataset.idx)];
      $("#query-input").value = sc.query;
      modal.classList.remove("open");
      $("#tab-copilot").click();
      $("#input-stage").scrollIntoView({ behavior: "smooth", block: "center" });
      runQueryStream();
    });
  });
  $("#open-cmd-btn").addEventListener("click", () => modal.classList.add("open"));
  $("#hero-examples-cta").addEventListener("click", () => modal.classList.add("open"));
  modal.addEventListener("click", (e) => { if (e.target === modal) modal.classList.remove("open"); });
  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      modal.classList.toggle("open");
    } else if (e.key === "Escape") {
      modal.classList.remove("open");
      $("#source-drawer").classList.remove("open");
    }
  });
}

// ---------------- Bootstrap ----------------
document.addEventListener("DOMContentLoaded", () => {
  initFlipTextBrand();
  initCubeFaces();
  initSpotlightNav();
  initCommandModal();
  setGenButtonLabel("Preguntar", false);

  attachMotionTrail("#hero-stage", "#hero-trail-layer", { count: 12, withLabels: true });
  const inputTrail = attachMotionTrail("#input-stage", "#input-trail-layer", { count: 10, withLabels: false });

  // Input typing effect & keystroke pulse trail
  const capsule = $("#input-capsule");
  const queryInput = $("#query-input");
  let typingTimer = 0;
  queryInput.addEventListener("input", () => {
    capsule.classList.add("is-typing");
    clearTimeout(typingTimer);
    typingTimer = setTimeout(() => capsule.classList.remove("is-typing"), 260);
    if (inputTrail) {
      const x = Math.min(480, 48 + ((queryInput.value.length * 17) % 380));
      inputTrail.spawn(x, 44, (queryInput.value.length % 3 - 1) * 8);
    }
  });

  loadHealthAndMetrics();
  loadEvals();

  $("#brand-home-btn").addEventListener("click", () => {
    $("#tab-copilot").click();
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
  $("#hero-ask-cta").addEventListener("click", () => {
    $("#input-stage").scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => queryInput.focus(), 260);
  });
  $("#run-query-btn").addEventListener("click", runQueryStream);
  queryInput.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); runQueryStream(); }
  });
  $("#clear-cache-btn").addEventListener("click", async () => {
    await fetch("/api/cache/clear", { method: "POST" });
    toast("Respuestas guardadas borradas.");
  });
  $("#copy-answer-btn").addEventListener("click", async () => {
    if (!state.lastResponse) return;
    await navigator.clipboard.writeText(state.lastResponse.answer);
    const b = $("#copy-answer-btn");
    b.classList.add("copied");
    b.textContent = "Copiado";
    setTimeout(() => { b.classList.remove("copied"); b.textContent = "Copiar"; }, 1800);
  });
  $$(".chip-btn").forEach((c) => {
    c.addEventListener("click", () => {
      queryInput.value = c.dataset.query;
      runQueryStream();
    });
  });
  $("#theme-toggle").addEventListener("click", () => {
    document.documentElement.classList.toggle("dark");
  });
  $("#close-drawer-btn").addEventListener("click", () => $("#source-drawer").classList.remove("open"));
  $("#source-drawer").addEventListener("click", (e) => {
    if (e.target === $("#source-drawer")) $("#source-drawer").classList.remove("open");
  });
  $("#refresh-traces-btn").addEventListener("click", loadTraces);
  $("#run-ablation-btn").addEventListener("click", runAblationLive);
  $("#refresh-actions-btn").addEventListener("click", loadHitlActions);
  $("#fb-up-btn").addEventListener("click", () => sendFeedback("up"));
  $("#fb-down-btn").addEventListener("click", () => sendFeedback("down"));
  $("#export-reg-btn").addEventListener("click", () => window.open("/api/datasets/export?format=regression&as_jsonl=true", "_blank"));
  $("#run-arena-btn").addEventListener("click", runArena);
  $("#vote-a-btn").addEventListener("click", () => voteArena("A"));
  $("#vote-b-btn").addEventListener("click", () => voteArena("B"));
});
