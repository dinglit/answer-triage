"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const VIEWS = ["overview", "queue", "policy"];
const VIEW_META = {
  overview: { label: "OVERVIEW", title: "总览" },
  queue: { label: "REVIEW QUEUE", title: "复核队列" },
  policy: { label: "POLICY LAB", title: "策略实验室" },
};
const TIER_LABELS = { auto_accept: "自动通过", review: "人工复核", hold: "暂缓放行" };
const DECISION_LABELS = { correct: "正确", incorrect: "错误", unsure: "不确定" };
const EVENT_LABELS = { review_created: "创建复核", review_updated: "更新复核" };
const SCORER_LABELS = {
  semantic_negentropy: "语义负熵",
  noncontradiction: "非矛盾概率",
  cosine_sim: "余弦一致性",
  exact_match: "精确匹配",
  entailment: "蕴含概率",
  semantic_sets_confidence: "语义集合置信度",
};

const state = {
  overview: null,
  view: null,
  items: [],
  queueTotal: 0,
  selectedId: null,
  detail: null,
  pendingSelectId: null,
  queueStatus: "pending",
  queueTier: "attention",
  queueQuery: "",
  queueSeq: 0,
  sim: null,
  simSeq: 0,
  simTimer: null,
  slidersInitialized: false,
  requestSeq: 0,
};

const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function escapeHTML(value) {
  const replacements = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value ?? "").replace(/[&<>"']/g, (character) => replacements[character]);
}

function fmtPct(value, digits = 0) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  return `${(Number(value) * 100).toFixed(digits)}%`;
}

function fmtScore(value) {
  return value === null || value === undefined ? "—" : Number(value).toFixed(3);
}

function fmtFloat(value) {
  if (value === null || value === undefined) return "—";
  return Number.isInteger(Number(value)) ? String(value) : Number(value).toFixed(1);
}

function fmtDate(iso, withTime = false) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  const dateText = date.toLocaleDateString("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit" });
  if (!withTime) return dateText.replace(/\//g, ".");
  return `${dateText} ${date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false })}`;
}

function defaultReviewer() {
  try {
    return localStorage.getItem("answertriage.reviewer") || "本地复核员";
  } catch {
    return "本地复核员";
  }
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }
  if (!response.ok) {
    let detail = payload?.detail;
    if (Array.isArray(detail)) detail = detail.map((entry) => entry.msg || "参数无效").join("；");
    throw new Error(detail || `请求失败（HTTP ${response.status}）`);
  }
  return payload;
}

let toastTimer = null;
function showToast(message, kind = "") {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.toggle("is-error", kind === "error");
  toast.classList.add("is-visible");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => toast.classList.remove("is-visible"), 3600);
}

function showError(message) {
  $("#errorText").textContent = message;
  $("#errorBanner").hidden = false;
  $("#appLoading").hidden = true;
}

function hideError() {
  $("#errorBanner").hidden = true;
}

/* ---------- global chrome ---------- */

function renderChrome(overview) {
  const { run, workspace } = overview;
  $("#datasetPillText").textContent = `${run.dataset.questions} 道合成题 · ${run.dataset.dev} 开发 / ${run.dataset.test} 留出`;
  $("#runModelChip").textContent = `${run.model.name} · ${run.model.provider}`;
  $("#sideModelName").textContent = run.model.name;
  $("#sideUqlmVersion").textContent = run.uqlm.version;
  $("#sideScorers").textContent = `${run.uqlm.scorers.length} scorers · ${run.uqlm.num_responses} samples`;
  $("#sideRunId").textContent = run.id;
  const pending = Number(workspace.pending_attention || 0);
  const badge = $("#navPending");
  badge.textContent = String(pending);
  badge.hidden = pending === 0;
}

function parseHash() {
  const value = window.location.hash.replace(/^#/, "");
  return VIEWS.includes(value) ? value : "overview";
}

async function switchView(view, { pushHash = true, scroll = true } = {}) {
  if (!VIEWS.includes(view)) view = "overview";
  state.view = view;
  for (const section of $$(".view")) section.hidden = section.id !== `view-${view}`;
  for (const link of $$(".nav-link")) link.classList.toggle("is-active", link.dataset.view === view);
  $("#topbarSection").textContent = VIEW_META[view].label;
  document.title = `AnswerTriage · ${VIEW_META[view].title}`;
  if (pushHash && window.location.hash !== `#${view}`) {
    window.history.pushState({ view }, "", `#${view}`);
  }
  if (scroll) window.scrollTo({ top: 0, behavior: reducedMotion ? "auto" : "smooth" });

  if (view === "overview" && state.overview) renderOverview();
  if (view === "queue") await loadQueue();
  if (view === "policy") {
    initializeSliders();
    await simulatePolicy();
  }
}

function handleHistoryChange() {
  const target = parseHash();
  if (target !== state.view) switchView(target, { pushHash: false, scroll: false });
}

/* ---------- overview ---------- */

function kpiMarkup(metrics) {
  const intercepted = metrics.total_errors - metrics.missed_errors;
  const cards = [
    {
      cls: "coverage",
      index: "01 / COVERAGE",
      label: "自动通过覆盖率",
      value: fmtPct(metrics.coverage),
      note: `自动放行 ${metrics.auto_accept_count}/${metrics.n} 条`,
      fill: metrics.coverage,
    },
    {
      cls: "risk",
      index: "02 / RISK",
      label: "错误放行率",
      value: fmtPct(metrics.selective_risk, 1),
      note: "自动放行的回答中，实际错误的占比",
      fill: metrics.selective_risk ?? 0,
      isRisk: true,
    },
    {
      cls: "capture",
      index: "03 / CATCH",
      label: "错误拦截率",
      value: fmtPct(metrics.error_capture_rate),
      note: `已拦截 ${intercepted}/${metrics.total_errors} 条错误`,
      fill: metrics.error_capture_rate ?? 0,
    },
    {
      cls: "load",
      index: "04 / LOAD",
      label: "未自动放行",
      value: fmtPct(metrics.review_load),
      note: `人工复核 ${metrics.review_count} · 暂缓 ${metrics.hold_count}`,
      fill: metrics.review_load,
    },
  ];
  return cards
    .map(
      (card) => `
        <article class="kpi-card kpi-card--${card.cls}">
          <div class="kpi-top">
            <span class="kpi-label">${card.label}</span>
            <span class="kpi-index">${card.index}</span>
          </div>
          <strong class="kpi-value ${card.isRisk ? "kpi-value--risk" : ""}">${card.value}</strong>
          <p class="kpi-note">${escapeHTML(card.note)}</p>
          <div class="kpi-meter" aria-hidden="true"><span style="--fill: ${Math.max(0, Math.min(100, card.fill * 100)).toFixed(1)}%"></span></div>
        </article>`,
    )
    .join("");
}

function comparisonTable(rows) {
  const body = rows
    .map((row) => {
      const expectedNote = row.expected
        ? '<span class="comparison-sub">期望值 · EXPECTED</span>'
        : row.id === "uncertainty"
          ? '<span class="comparison-sub">当前自动分流 · ACTIVE</span>'
          : '<span class="comparison-sub">基线 · BASELINE</span>';
      const risk = row.selective_risk === null ? "—" : fmtPct(row.selective_risk, 1);
      const missed = row.expected ? `≈ ${Number(row.missed_errors).toFixed(1)}` : String(row.missed_errors);
      return `
        <tr class="${row.id === "uncertainty" ? "is-active" : ""}">
          <td><div class="comparison-name">${escapeHTML(row.label)}${expectedNote}</div></td>
          <td><span class="metric-strong">${fmtPct(row.coverage)}</span></td>
          <td><span class="metric-strong metric-risk">${risk}</span></td>
          <td><span class="metric-strong">${fmtPct(row.review_load)}</span></td>
          <td><span class="metric-strong ${Number(row.missed_errors) === 0 ? "metric-good" : "metric-risk"}">${missed}</span></td>
        </tr>`;
    })
    .join("");
  return `
    <table class="comparison-table">
      <thead>
        <tr><th>策略</th><th>自动放行</th><th>错误放行率</th><th>未自动放行</th><th>漏掉错误</th></tr>
      </thead>
      <tbody>${body}</tbody>
    </table>`;
}

function comparisonInsight(rows) {
  const uncertainty = rows.find((row) => row.id === "uncertainty");
  const random = rows.find((row) => row.id === "random_matched");
  if (!uncertainty || !random || uncertainty.selective_risk === null) {
    return "这套策略没有自动放行任何回答：错误放行率降到了零，代价是全部回答都要人工处理。";
  }
  const delta = random.selective_risk - uncertainty.selective_risk;
  if (delta > 0.0001) {
    const fewer = Math.max(0, random.missed_errors - uncertainty.missed_errors);
    return `在 ${fmtPct(uncertainty.coverage)} 的自动通过覆盖率下，按不确定性分流把错误放行率从随机放行的 ${fmtPct(random.selective_risk, 1)} 降到 ${fmtPct(uncertainty.selective_risk, 1)}，预计少漏掉约 ${fmtFloat(fewer)} 条错误。`;
  }
  if (delta < -0.0001) {
    return `在这个小样本和预算下，不确定性分流没有跑赢随机放行（${fmtPct(uncertainty.selective_risk, 1)} 对 ${fmtPct(random.selective_risk, 1)}）。这个反例比漂亮的数字更值得看。`;
  }
  return `在这个预算下，不确定性分流与随机放行的错误放行率相同（${fmtPct(uncertainty.selective_risk, 1)}）。`;
}

function riskChartSvg(curve, metrics) {
  if (!curve || curve.length === 0) {
    return '<div class="empty-state"><p>暂无曲线数据。</p></div>';
  }
  const W = 680;
  const H = 300;
  const left = 52;
  const right = 22;
  const top = 18;
  const bottom = 46;
  const plotW = W - left - right;
  const plotH = H - top - bottom;
  const x = (value) => left + value * plotW;
  const y = (value) => top + (1 - value) * plotH;
  const base = Number(metrics.error_rate);
  const yTicks = [0, 0.25, 0.5, 0.75, 1];
  const xTicks = [0, 0.25, 0.5, 0.75, 1];

  const grid = yTicks
    .map((tick) => {
      const yPos = y(tick).toFixed(1);
      return `<line x1="${left}" y1="${yPos}" x2="${W - right}" y2="${yPos}" stroke="#e6decf" stroke-width="1" />
        <text x="${left - 10}" y="${(Number(yPos) + 3).toFixed(1)}" text-anchor="end">${Math.round(tick * 100)}%</text>`;
    })
    .join("");
  const xLabels = xTicks
    .map(
      (tick) =>
        `<text x="${x(tick).toFixed(1)}" y="${H - 17}" text-anchor="middle">${Math.round(tick * 100)}%</text>`,
    )
    .join("");
  const points = curve.map((point) => `${x(point.coverage).toFixed(1)},${y(point.selective_risk).toFixed(1)}`).join(" ");
  const dots = curve
    .map(
      (point) =>
        `<circle cx="${x(point.coverage).toFixed(1)}" cy="${y(point.selective_risk).toFixed(1)}" r="2.4" fill="#0e6d5a" opacity=".55" />`,
    )
    .join("");
  const baseY = y(base).toFixed(1);
  let active = "";
  if (metrics.coverage > 0 && metrics.selective_risk !== null) {
    const ax = x(metrics.coverage);
    const ay = y(metrics.selective_risk);
    const anchor = ax > W - right - 110 ? "end" : "start";
    const labelX = anchor === "end" ? ax - 11 : ax + 11;
    active = `
      <circle cx="${ax.toFixed(1)}" cy="${ay.toFixed(1)}" r="6.2" fill="#b44250" stroke="#fffdf8" stroke-width="3" />
      <text x="${labelX.toFixed(1)}" y="${Math.max(top + 11, ay - 12).toFixed(1)}" text-anchor="${anchor}" fill="#8d3441" font-weight="600">${fmtPct(metrics.coverage)} 放行 · 风险 ${fmtPct(metrics.selective_risk, 1)}</text>`;
  }
  const summary = `自动通过覆盖率为 ${fmtPct(metrics.coverage)} 时，错误放行率为 ${fmtPct(metrics.selective_risk, 1)}；随机放行期望错误率为 ${fmtPct(base, 1)}。`;
  return `
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="风险—覆盖率曲线">
      <title>风险—覆盖率曲线</title>
      <desc>${escapeHTML(summary)}</desc>
      ${grid}
      <line x1="${left}" y1="${top}" x2="${left}" y2="${H - bottom}" stroke="#cfc5b4" stroke-width="1" />
      <line x1="${left}" y1="${H - bottom}" x2="${W - right}" y2="${H - bottom}" stroke="#cfc5b4" stroke-width="1" />
      ${xLabels}
      <text x="${left + plotW / 2}" y="${H - 1}" text-anchor="middle" class="chart-axis-label">自动通过覆盖率 →</text>
      <line x1="${left}" y1="${baseY}" x2="${W - right}" y2="${baseY}" stroke="#ae6d1b" stroke-width="1.5" stroke-dasharray="5 5" opacity=".85" />
      <text x="${W - right}" y="${Math.max(top + 10, Number(baseY) - 7).toFixed(1)}" text-anchor="end" fill="#99601a">随机期望 ${fmtPct(base, 1)}</text>
      <polyline points="${points}" fill="none" stroke="#0e6d5a" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round" />
      ${dots}
      ${active}
    </svg>`;
}

function renderOverview() {
  const overview = state.overview;
  if (!overview) return;
  const { run, policy, holdout, workspace } = overview;
  $("#ovModel").textContent = run.model.name;
  $("#ovRunName").textContent = run.name;
  $("#ovDate").textContent = `RUN ${fmtDate(run.created_at)}`;
  $("#ovPolicyText").textContent = `开发集目标：自动通过 ${fmtPct(policy.accept_budget)} · 暂缓 ${fmtPct(policy.quarantine_budget)}`;
  $("#ovPolicyThresholds").textContent =
    policy.hold_threshold < 0
      ? `自动通过 ≥ ${fmtScore(policy.accept_threshold)} · 不设暂缓`
      : `自动通过 ≥ ${fmtScore(policy.accept_threshold)} · 暂缓 < ${fmtScore(policy.hold_threshold)}`;
  $("#ovHoldoutN").textContent = String(holdout.n);
  $("#ovKpis").innerHTML = kpiMarkup(holdout);
  $("#ovRiskChart").innerHTML = riskChartSvg(overview.curve, holdout);
  $("#ovComparison").innerHTML = comparisonTable(overview.comparison);
  $("#ovComparisonInsight").textContent = comparisonInsight(overview.comparison);
  $("#ovFieldN").textContent = String(holdout.n);
  $("#ovMetaQuestions").textContent = `${run.dataset.questions} / ${run.dataset.dev} / ${run.dataset.test}`;
  $("#ovMetaScorers").textContent = run.uqlm.scorers.map((name) => SCORER_LABELS[name] || name).join(" / ");
  $("#ovMetaSamples").textContent = `${run.uqlm.num_responses} 个 / 题`;
  $("#ovAccuracy").textContent = fmtPct(holdout.accuracy, 1);
  $("#ovAurocEce").textContent = `${holdout.auroc === null ? "—" : Number(holdout.auroc).toFixed(3)} / ${holdout.ece === null ? "—" : Number(holdout.ece).toFixed(3)}`;
  renderRecent(overview.recent_items);
  renderChrome(overview);
  if (state.view === "policy" && state.sim) updateDirtyNote(state.sim.policy);
  // The overview counters also appear in the queue filter; keep them fresh without extra coupling.
  if (workspace.pending_attention === 0) $("#navPending").hidden = true;
}

function renderRecent(items) {
  const container = $("#recentItems");
  if (!items || items.length === 0) {
    container.innerHTML = `
      <div class="recent-empty">
        <strong>需要人工关注的队列已经清空。</strong>
        <span>可以到“全部层级”里抽检自动通过的回答，或回到策略实验室换一套预算。</span>
      </div>`;
    return;
  }
  container.innerHTML = items
    .map((item) => {
      const hold = item.tier === "hold";
      return `
        <button type="button" class="recent-item" data-open-item="${item.id}" aria-label="打开 ${escapeHTML(item.question_id)} 进行复核">
          <span class="recent-mark ${hold ? "recent-mark--hold" : ""}" aria-hidden="true"></span>
          <span class="recent-main">
            <span class="recent-question">${escapeHTML(item.question)}</span>
            <span class="recent-meta">${hold ? "暂缓放行" : "人工复核"} · ${escapeHTML(item.category)} · ${escapeHTML(item.question_id)}</span>
          </span>
          <span class="recent-score"><strong>${fmtScore(item.confidence)}</strong><span>CONFIDENCE</span></span>
          <span class="recent-arrow" aria-hidden="true">→</span>
        </button>`;
    })
    .join("");
}

async function refreshOverview() {
  try {
    state.overview = await api("/api/overview");
    renderOverview();
  } catch (error) {
    showToast(error.message, "error");
  }
}

/* ---------- queue ---------- */

function syncQueueControls() {
  for (const tab of $$("#statusTabs .segment")) {
    tab.classList.toggle("is-active", tab.dataset.status === state.queueStatus);
  }
  $("#tierFilter").value = state.queueTier;
  $("#queueSearch").value = state.queueQuery;
}

function queueRowMarkup(item) {
  const selected = item.id === state.selectedId;
  return `
    <button type="button" class="queue-row ${selected ? "is-selected" : ""}" data-item-id="${item.id}" aria-current="${selected ? "true" : "false"}">
      <span class="row-top">
        <span class="tier-badge tier-${item.tier}">${TIER_LABELS[item.tier] || item.tier}</span>
        <span class="row-conf">${fmtScore(item.confidence)}</span>
      </span>
      <span class="row-question">${escapeHTML(item.question)}</span>
      <span class="row-meta">
        <span>${escapeHTML(item.question_id)}</span><span>·</span><span>${escapeHTML(item.category)}</span>
        <span class="row-status ${item.status === "reviewed" ? "" : "row-status--pending"}">${item.status === "reviewed" ? "已复核" : "待复核"}</span>
      </span>
    </button>`;
}

function renderQueueList() {
  const list = $("#queueList");
  $("#queueResultCount").textContent = `显示 ${state.items.length} / ${state.queueTotal} 条`;
  list.setAttribute("aria-busy", "false");
  if (state.items.length === 0) {
    list.innerHTML = `
      <div class="queue-empty">
        <strong>没有符合条件的条目。</strong>
        <span>试试“全部”状态或清除层级筛选。已复核的结果仍会保留在“全部”里。</span>
      </div>`;
    return;
  }
  list.innerHTML = state.items.map(queueRowMarkup).join("");
}

function emptyDetailMarkup(title = "选择一条回答", copy = "从左侧队列中打开一条记录，查看它的证据，然后写下你的判断。") {
  return `
    <div class="empty-state empty-state--detail">
      <span class="empty-mark">←</span>
      <h2>${escapeHTML(title)}</h2>
      <p>${escapeHTML(copy)}</p>
    </div>`;
}

async function loadQueue() {
  const sequence = ++state.queueSeq;
  $("#queueList").setAttribute("aria-busy", "true");
  try {
    const params = new URLSearchParams({
      status: state.queueStatus,
      tier: state.queueTier,
      q: state.queueQuery,
      limit: "200",
    });
    const result = await api(`/api/items?${params.toString()}`);
    if (sequence !== state.queueSeq) return;
    state.items = result.items;
    state.queueTotal = result.total;
    const requested = state.pendingSelectId;
    state.pendingSelectId = null;
    let target = requested;
    if (target === null || !state.items.some((item) => item.id === target)) {
      target = state.items.some((item) => item.id === state.selectedId) ? state.selectedId : state.items[0]?.id ?? null;
    }
    renderQueueList();
    if (target === null) {
      state.selectedId = null;
      state.detail = null;
      $("#detailPanel").innerHTML = emptyDetailMarkup("没有可复核的条目", "调整左侧的筛选条件，或者到“总览”查看策略与风险。 ");
    } else {
      state.selectedId = target;
      renderQueueList();
      await selectItem(target, { renderList: false });
    }
  } catch (error) {
    if (sequence !== state.queueSeq) return;
    $("#queueList").removeAttribute("aria-busy");
    $("#queueList").innerHTML = `<div class="queue-empty"><strong>队列加载失败。</strong><span>${escapeHTML(error.message)}</span></div>`;
    showToast(error.message, "error");
  }
}

async function selectItem(itemId, { renderList = true } = {}) {
  state.selectedId = itemId;
  if (renderList) renderQueueList();
  try {
    const detail = await api(`/api/items/${itemId}`);
    if (state.selectedId !== itemId) return;
    state.detail = detail;
    renderDetail(detail);
  } catch (error) {
    $("#detailPanel").innerHTML = emptyDetailMarkup("这条记录没有加载出来", error.message);
    showToast(error.message, "error");
  }
}

function scoreLabel(name) {
  return SCORER_LABELS[name] || name;
}

function reviewChoice(value, label, current, extraClass = "") {
  return `
    <label class="choice ${extraClass}">
      <input type="radio" name="reviewDecision" value="${value}" ${current === value ? "checked" : ""} />
      <span>${label}</span>
    </label>`;
}

function decisionLabel(value) {
  return DECISION_LABELS[value] || value;
}

function eventDescription(event) {
  const details = event.details || {};
  if (event.event_type === "review_updated") {
    const before = details.before?.decision;
    const after = details.after?.decision;
    return `${decisionLabel(before)} → ${decisionLabel(after)}`;
  }
  return decisionLabel(details.after?.decision);
}

function historyMarkup(history) {
  if (!history || history.length === 0) return "";
  return `
    <div class="history-block">
      <h4>复核留痕 · AUDIT TRAIL</h4>
      <ul class="history-list">
        ${history
          .map(
            (event) => `
              <li>
                <strong>${EVENT_LABELS[event.event_type] || escapeHTML(event.event_type)}</strong>
                <span>${escapeHTML(eventDescription(event))}</span>
                <span>${escapeHTML(event.reviewer || "—")}</span>
                <span>${escapeHTML(fmtDate(event.created_at, true))}</span>
              </li>`,
          )
          .join("")}
      </ul>
    </div>`;
}

function referenceMarkup(item) {
  const reference = item.reference;
  if (!reference) return "";
  const matches = item.review_matches_reference;
  const agreementClass = matches === null ? "agreement-badge--unsure" : matches ? "" : "agreement-badge--mismatch";
  const agreementText = matches === null ? "复核：不确定" : matches ? "与金标一致" : "与金标不一致";
  return `
    <div class="reference-box">
      <div>
        <h3>参考标准答案 / REVEALED AFTER REVIEW</h3>
        <p class="reference-answer">${escapeHTML(reference.answer)}</p>
      </div>
      <span class="agreement-badge ${agreementClass}">${agreementText}</span>
      <div class="reference-meta">
        <span>确定性判分：${reference.correct ? "正确" : "错误"}</span>
        <span>复核判定：${escapeHTML(decisionLabel(item.review?.decision))}</span>
        <span>判分器：${escapeHTML(reference.grader)}</span>
      </div>
    </div>`;
}

function tierExplanation(item, policy) {
  if (item.tier === "auto_accept") {
    return `综合分 ≥ ${fmtScore(policy.accept_threshold)}，按当前策略自动通过。仍可在“全部层级”中人工抽检。`;
  }
  if (item.tier === "hold") {
    return `综合分 < ${fmtScore(policy.hold_threshold)}，暂缓放行。请优先核对；人工确认前不对外发布。`;
  }
  return `综合分介于 ${policy.hold_threshold < 0 ? "—" : fmtScore(policy.hold_threshold)} 与 ${fmtScore(policy.accept_threshold)} 之间，进入人工复核。`;
}

function renderDetail(item) {
  const policy = state.overview.policy;
  const review = item.review;
  const reviewed = Boolean(review);
  const scoreRows = [
    ...Object.entries(item.scores).map(([name, value]) => ({
      name,
      label: scoreLabel(name),
      value: Number(value),
      consensus: false,
    })),
    { name: "consensus", label: "综合置信度（均值）", value: Number(item.confidence), consensus: true },
  ];
  const samples = item.sampled_responses || [];
  const detailMarkup = `
    <div class="detail-topline">
      <span class="tier-badge tier-${item.tier}">${TIER_LABELS[item.tier] || item.tier}</span>
      <span class="detail-category">${escapeHTML(item.category)}</span>
      <span class="detail-id">${escapeHTML(item.question_id)}</span>
      <span class="detail-split">${item.split === "test" ? "HOLDOUT · 留出集" : "DEV · 开发集"}${reviewed ? " · 已复核" : " · 待复核"}</span>
    </div>
    <div class="detail-head">
      <h2 class="detail-question">${escapeHTML(item.question)}</h2>
      <div class="detail-score"><strong>${fmtScore(item.confidence)}</strong><span>综合置信度</span></div>
    </div>
    <div class="detail-evidence-grid">
      <div class="evidence-card">
        <span class="evidence-label">依据资料 / CONTEXT</span>
        <p class="evidence-text">${escapeHTML(item.context)}</p>
      </div>
      <div class="evidence-card evidence-card--response">
        <span class="evidence-label">模型原始回答 / MODEL OUTPUT</span>
        <p class="evidence-text evidence-text--response">${escapeHTML(item.response)}</p>
      </div>
    </div>
    <div class="score-panel">
      <div class="score-panel-head">
        <strong>评分的构成</strong>
        <span>${escapeHTML((state.overview?.run?.uqlm?.num_responses ?? "—"))} 个采样回答 · UQLM black-box</span>
      </div>
      <div class="score-rows">
        ${scoreRows
          .map(
            (row) => `
              <div class="score-row ${row.consensus ? "score-row--consensus" : ""}">
                <div class="score-row-head">
                  <span class="score-row-label">${escapeHTML(row.label)}</span>
                  <span class="score-row-value">${fmtScore(row.value)}</span>
                </div>
                <div class="score-track"><div class="score-fill" style="--score: ${Math.max(0, Math.min(100, row.value * 100)).toFixed(1)}%"></div></div>
              </div>`,
          )
          .join("")}
      </div>
    </div>
    <div class="policy-reason">
      <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2.5 17 5.7v4.6c0 3.6-2.7 5.9-7 7.2-4.3-1.3-7-3.6-7-7.2V5.7L10 2.5Z"/><path d="m7 9.9 2 2 4-4.2"/></svg>
      <div><strong>为什么在这个队列：</strong>${escapeHTML(tierExplanation(item, policy))}</div>
    </div>
    ${reviewed ? referenceMarkup(item) : ""}
    <section class="review-block" aria-label="复核表单">
      <div class="review-heading">
        <h3>${reviewed ? "更新你的复核" : "写下你的复核"}</h3>
        <span>${reviewed ? `ISSUED ${escapeHTML(fmtDate(review.updated_at, true))}` : "GOLD HIDDEN UNTIL SUBMIT"}</span>
      </div>
      <form id="reviewForm" novalidate>
        <fieldset class="choice-row">
          <legend>你的判断</legend>
          ${reviewChoice("correct", "回答正确", review?.decision || "")}
          ${reviewChoice("incorrect", "回答错误", review?.decision || "")}
          ${reviewChoice("unsure", "不确定", review?.decision || "")}
        </fieldset>
        <div class="form-grid">
          <label class="field">
            <span>复核人</span>
            <input id="reviewer" name="reviewer" type="text" maxlength="80" value="${escapeHTML(review?.reviewer || defaultReviewer())}" autocomplete="off" />
          </label>
          <label class="field">
            <span>修正答案（可选）</span>
            <input id="correctedAnswer" name="correctedAnswer" type="text" maxlength="500" value="${escapeHTML(review?.corrected_answer || "")}" placeholder="需要时写一个更好的答案" autocomplete="off" />
          </label>
          <label class="field field--full">
            <span>复核备注（可选）</span>
            <textarea id="reviewNote" name="note" maxlength="2000" placeholder="哪里对、哪里错？哪些资料或规则支持你的判断？">${escapeHTML(review?.note || "")}</textarea>
          </label>
        </div>
        <div class="form-actions">
          <button type="submit" class="primary-button" id="saveReviewBtn">${reviewed ? "更新复核" : "保存复核"}</button>
          <button type="button" class="ghost-button" id="nextItemBtn">下一条待复核 <span aria-hidden="true">→</span></button>
          <span class="dirty-note">参考标准答案只在提交后显示</span>
        </div>
      </form>
    </section>
    ${historyMarkup(item.history)}
    <details class="disclosure">
      <summary>查看 UQLM 使用的 ${samples.length} 个采样回答</summary>
      <div class="samples">
        ${samples
          .map(
            (sample, index) =>
              `<div class="sample-line"><span>S${String(index + 1).padStart(2, "0")}</span><span>${escapeHTML(sample)}</span></div>`,
          )
          .join("")}
      </div>
    </details>`;

  $("#detailPanel").innerHTML = detailMarkup;
  $("#reviewForm").addEventListener("submit", handleReviewSubmit);
  $("#nextItemBtn").addEventListener("click", handleNextItem);
}

async function handleReviewSubmit(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const formData = new FormData(form);
  const decision = formData.get("reviewDecision");
  if (!decision) {
    showToast("先选一个判断：正确、错误或不确定。", "error");
    const firstRadio = form.querySelector('input[name="reviewDecision"]');
    if (firstRadio) firstRadio.focus();
    return;
  }
  const button = $("#saveReviewBtn");
  button.disabled = true;
  button.textContent = "保存中…";
  const payload = {
    decision,
    reviewer: String(formData.get("reviewer") || "").trim() || "本地复核员",
    corrected_answer: String(formData.get("correctedAnswer") || "").trim() || null,
    note: String(formData.get("note") || "").trim() || null,
  };
  try {
    const updated = await api(`/api/items/${state.detail.id}/review`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    try {
      localStorage.setItem("answertriage.reviewer", payload.reviewer);
    } catch {
      // localStorage is optional; the review itself is already persisted server-side.
    }
    state.detail = updated;
    const row = state.items.find((item) => item.id === updated.id);
    if (row) {
      row.status = updated.status;
      row.review = updated.review;
      row.tier = updated.tier;
    }
    renderQueueList();
    renderDetail(updated);
    showToast("复核已保存，参考标准答案与审计记录已更新。");
    await refreshOverview();
  } catch (error) {
    button.disabled = false;
    button.textContent = state.detail?.review ? "更新复核" : "保存复核";
    showToast(error.message, "error");
  }
}

async function handleNextItem() {
  const index = state.items.findIndex((item) => item.id === state.detail?.id);
  const next = index >= 0 ? state.items[index + 1] : null;
  if (next) {
    state.pendingSelectId = next.id;
    await loadQueue();
  } else {
    await loadQueue();
    if (state.items.length === 0) showToast("当前筛选下已没有其他条目。");
  }
  if (window.innerWidth < 900) $("#detailPanel").scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
}

/* ---------- policy lab ---------- */

function initializeSliders() {
  if (state.slidersInitialized || !state.overview) return;
  const policy = state.overview.policy;
  const accept = Math.min(80, Math.max(40, Math.round(policy.accept_budget * 100 / 5) * 5));
  const quarantine = Math.min(10, Math.max(0, Math.round(policy.quarantine_budget * 100 / 5) * 5));
  $("#acceptRange").value = String(accept);
  $("#quarantineRange").value = String(quarantine);
  $("#acceptOutput").textContent = `${accept}%`;
  $("#quarantineOutput").textContent = `${quarantine}%`;
  state.slidersInitialized = true;
}

function currentBudgets() {
  return {
    accept_budget: Number($("#acceptRange").value) / 100,
    quarantine_budget: Number($("#quarantineRange").value) / 100,
  };
}

function updateDirtyNote(policy) {
  const active = state.overview?.policy;
  const same =
    active &&
    policy &&
    Math.abs(policy.accept_budget - active.accept_budget) < 1e-9 &&
    Math.abs(policy.quarantine_budget - active.quarantine_budget) < 1e-9;
  const note = $("#policyDirtyNote");
  note.classList.toggle("is-dirty", !same);
  note.classList.toggle("is-saved", Boolean(same));
  note.textContent = same ? "与当前生效策略相同" : "尚未应用 · 只影响右侧预览";
  $("#applyPolicyBtn").disabled = Boolean(same) || !policy;
  $("#simChartTag").textContent = same ? "ACTIVE" : "PREVIEW";
  $("#simSummaryNote").textContent = same
    ? "这是当前生效策略的留出集表现。拖动滑块可以查看其他预算，但只有点击“应用”才会重新分诊工作区。"
    : "这是拟议预算的离线预览，尚未改变复核队列的层级。确认取舍后再应用。";
}

function renderSimulation(result) {
  const { policy, holdout, curve, comparison, fit_n, evaluation_n } = result;
  $("#simFitN").textContent = String(fit_n);
  $("#simEvalN").textContent = String(evaluation_n);
  $("#simAcceptThreshold").textContent = fmtScore(policy.accept_threshold);
  $("#simHoldThreshold").textContent = policy.hold_threshold < 0 ? "不暂缓" : fmtScore(policy.hold_threshold);
  $("#simKpis").innerHTML = kpiMarkup(holdout);
  $("#simRiskChart").innerHTML = riskChartSvg(curve, holdout);
  $("#simComparison").innerHTML = comparisonTable(comparison);
  $("#simInsight").textContent = comparisonInsight(comparison);
  updateDirtyNote(policy);
}

async function simulatePolicy() {
  if (!state.overview || state.view !== "policy") return;
  const budgets = currentBudgets();
  const sequence = ++state.simSeq;
  $("#appLoading").hidden = true;
  try {
    const result = await api("/api/policy/simulate", { method: "POST", body: JSON.stringify(budgets) });
    if (sequence !== state.simSeq) return;
    state.sim = result;
    renderSimulation(result);
  } catch (error) {
    if (sequence !== state.simSeq) return;
    showToast(error.message, "error");
  }
}

function scheduleSimulation() {
  $("#acceptOutput").textContent = `${$("#acceptRange").value}%`;
  $("#quarantineOutput").textContent = `${$("#quarantineRange").value}%`;
  window.clearTimeout(state.simTimer);
  state.simTimer = window.setTimeout(simulatePolicy, 160);
}

async function applyPolicy() {
  const budgets = currentBudgets();
  const button = $("#applyPolicyBtn");
  button.disabled = true;
  button.textContent = "应用中…";
  try {
    const overview = await api("/api/policy/apply", { method: "POST", body: JSON.stringify(budgets) });
    state.overview = overview;
    state.sim = {
      policy: overview.policy,
      holdout: overview.holdout,
      curve: overview.curve,
      comparison: overview.comparison,
      fit_n: state.sim?.fit_n ?? "—",
      evaluation_n: overview.holdout.n,
    };
    renderOverview();
    renderSimulation(state.sim);
    showToast("策略已生效，工作区已重新分诊；已保存的复核记录保持不变。");
    // Items are re-fetched next time the queue is opened.
    state.items = [];
    state.detail = null;
    state.selectedId = null;
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    button.textContent = "应用这套策略";
    if (state.sim) updateDirtyNote(state.sim.policy);
  }
}

/* ---------- events and boot ---------- */

function bindEvents() {
  for (const link of $$(".nav-link")) {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      switchView(link.dataset.view);
    });
  }
  const brand = $(".brand");
  brand.addEventListener("click", (event) => {
    event.preventDefault();
    switchView("overview");
  });

  $("#recentItems").addEventListener("click", (event) => {
    const button = event.target.closest("[data-open-item]");
    if (!button) return;
    state.queueStatus = "pending";
    state.queueTier = "attention";
    state.queueQuery = "";
    state.pendingSelectId = Number(button.dataset.openItem);
    state.selectedId = state.pendingSelectId;
    state.detail = null;
    syncQueueControls();
    switchView("queue");
  });

  $("#queueList").addEventListener("click", (event) => {
    const button = event.target.closest("[data-item-id]");
    if (!button) return;
    selectItem(Number(button.dataset.itemId));
  });

  $("#statusTabs").addEventListener("click", (event) => {
    const button = event.target.closest("[data-status]");
    if (!button) return;
    state.queueStatus = button.dataset.status;
    state.selectedId = null;
    state.detail = null;
    syncQueueControls();
    loadQueue();
  });

  $("#tierFilter").addEventListener("change", (event) => {
    state.queueTier = event.target.value;
    state.selectedId = null;
    state.detail = null;
    loadQueue();
  });

  let searchTimer = null;
  $("#queueSearch").addEventListener("input", (event) => {
    state.queueQuery = event.target.value.trim();
    state.selectedId = null;
    state.detail = null;
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(loadQueue, 240);
  });

  $("#clearFilters").addEventListener("click", () => {
    state.queueStatus = "pending";
    state.queueTier = "attention";
    state.queueQuery = "";
    state.selectedId = null;
    state.detail = null;
    syncQueueControls();
    loadQueue();
  });

  $("#acceptRange").addEventListener("input", scheduleSimulation);
  $("#quarantineRange").addEventListener("input", scheduleSimulation);
  $("#applyPolicyBtn").addEventListener("click", applyPolicy);
  $("#retryButton").addEventListener("click", () => window.location.reload());
  window.addEventListener("popstate", handleHistoryChange);
  window.addEventListener("hashchange", handleHistoryChange);
}

async function boot() {
  bindEvents();
  try {
    const overview = await api("/api/overview");
    state.overview = overview;
    renderChrome(overview);
    renderOverview();
    $("#appLoading").hidden = true;
    hideError();
    const initialView = parseHash();
    await switchView(initialView, { pushHash: false, scroll: false });
  } catch (error) {
    showError(error.message || "无法读取初始数据。请确认服务已启动。");
  }
}

document.addEventListener("DOMContentLoaded", boot);
