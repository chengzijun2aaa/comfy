const state = {
  view: "orders",
  orders: [],
  activeOrderId: null,
  activeOrder: null,
  templates: [],
  tplCategory: "all",
  providers: [],
  providerLabels: {
    mock: "Mock 演示",
    openai_gpt: "GPT Image",
    flux_fal: "FLUX (fal.ai)",
    seedream: "Seedream (Ark)",
    runninghub: "RunningHub",
  },
  defaultProvider: "mock",
  settingsItems: [],
  pollTimer: null,
  lightbox: {
    job: null,
    item: null,
    mode: "slider",
    split: 50,
  },
};

const STATUS_LABELS = {
  draft: "草稿",
  ready: "待执行",
  queued: "排队中",
  running: "运行中",
  partial: "部分完成",
  completed: "已完成",
  succeeded: "已出图",
  failed: "失败",
  pending: "待审图",
  approved: "已通过",
  rejected: "已驳回",
};

const NEW_TEMPLATE_SAMPLE = `id: custom_01_my_style
code: "X01"
name: "我的自定义写实模板"
category: ecommerce
category_label: "电商商拍"
description: "在这里写这个模板适合什么订单，方便接单时快速挑选。"
tags: ["自定义", "写实"]
default_provider: flux_fal
recommended_providers: ["flux_fal", "openai_gpt", "seedream"]
default_quality: medium
default_aspect_ratio: "3:4"
est_cost_usd: 0.05
suggested_price_cny: 39
accent_from: "#3f4b5e"
accent_to: "#171c24"
sort_order: 200
preserve_defaults: "严格保持主体形状、品牌文字Logo、自然材质纹理"
prompt_template: >
  Describe the exact studio lighting, surface material, backdrop, and photographic mood here.
finishing:
  preset: clean_studio
  grain: 0.016
  contrast: 1.05
  saturation: 1.02
  warmth: 0.01
  sharpen: 0.35
  vignette: 0.07
`;

// ---------- 工具函数 ----------
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function toast(msg, kind = "ok") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  $("#toast-container").appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

async function api(path, options = {}) {
  const resp = await fetch(path, options);
  if (!resp.ok) {
    let detail = `请求失败 (${resp.status})`;
    try {
      const data = await resp.json();
      detail = data.detail || data.message || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  const ct = resp.headers.get("content-type") || "";
  if (ct.includes("application/json")) return resp.json();
  return resp;
}

function tplById(id) {
  return state.templates.find((t) => t.id === id);
}

function openModal({ title, bodyHtml, footerButtons = [], wide = false }) {
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML = bodyHtml;
  $("#modal-box").classList.toggle("wide", wide);
  const footer = $("#modal-footer");
  footer.innerHTML = "";
  for (const b of footerButtons) {
    const btn = document.createElement("button");
    btn.className = `btn ${b.cls || ""}`;
    btn.textContent = b.label;
    btn.onclick = b.onClick;
    footer.appendChild(btn);
  }
  $("#modal-backdrop").classList.remove("hidden");
}

function closeModal() {
  $("#modal-backdrop").classList.add("hidden");
}

// ---------- 初始化与数据刷新 ----------
async function boot() {
  bindStaticEvents();
  await Promise.all([loadDashboard(), loadTemplates(), loadOrders()]);
  if (state.orders.length > 0 && !state.activeOrderId) {
    await selectOrder(state.orders[0].id);
  }
  schedulePolling();
}

function bindStaticEvents() {
  $$(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  $("#btn-new-order").addEventListener("click", () => showNewOrderModal(null));
  $("#btn-empty-new-order")?.addEventListener("click", () => showNewOrderModal(null));
  $("#btn-reload-templates").addEventListener("click", async () => {
    const res = await api("/api/templates/reload", { method: "POST" });
    state.templates = res.items;
    renderTemplates();
    $("#nav-tpl-count").textContent = res.count;
    toast(`已重载 ${res.count} 套模板`);
  });
  $("#btn-new-template").addEventListener("click", () => showTemplateEditor(null));
  $("#btn-save-settings").addEventListener("click", saveSettings);
  $("#modal-close").addEventListener("click", closeModal);
  $("#modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  });
  $$("#tpl-category-bar .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      $$("#tpl-category-bar .chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      state.tplCategory = chip.dataset.cat;
      renderTemplates();
    });
  });

  // 灯箱事件
  $("#lb-close").addEventListener("click", closeLightbox);
  $("#lb-approve").addEventListener("click", () => updateLightboxReview("approved"));
  $("#lb-reject").addEventListener("click", () => updateLightboxReview("rejected"));
  $("#lb-retry").addEventListener("click", async () => {
    if (!state.lightbox.job) return;
    await api(`/api/jobs/${state.lightbox.job.id}/retry`, { method: "POST" });
    toast("已加入重抽队列");
    closeLightbox();
    await refreshActiveOrder();
  });
  $$("[data-lbmode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$("[data-lbmode]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.lightbox.mode = btn.dataset.lbmode;
      renderLightboxStage();
    });
  });
  window.addEventListener("keydown", (e) => {
    if ($("#lightbox").classList.contains("hidden")) return;
    if (e.key === "Escape") closeLightbox();
    else if (e.key.toLowerCase() === "a") updateLightboxReview("approved");
    else if (e.key.toLowerCase() === "r") updateLightboxReview("rejected");
  });
}

function switchView(view) {
  state.view = view;
  $$(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  if (view === "settings") loadSettings();
  if (view === "templates") renderTemplates();
}

async function loadDashboard() {
  const data = await api("/api/dashboard");
  state.providers = data.providers;
  state.defaultProvider = data.default_provider;
  const s = data.stats;
  $("#stat-default-provider").textContent = state.providerLabels[data.default_provider] || data.default_provider;
  $("#stat-money").textContent = `¥${s.quoted_total_cny.toFixed(0)} / ¥${s.cost_total_cny.toFixed(2)}`;
  $("#stat-active").textContent = `${s.jobs_running} / ${s.jobs_queued}`;
  $("#stat-approved").textContent = s.jobs_approved;
  $("#nav-order-count").textContent = s.orders_total;
  $("#nav-tpl-count").textContent = data.templates_count;

  $("#sidebar-providers").innerHTML = state.providers
    .map(
      (p) => `<div class="prov-dot-row"><span class="dot ${p.configured ? "ok" : ""}"></span><span>${esc(
        state.providerLabels[p.id] || p.label
      )}</span></div>`
    )
    .join("");
}

async function loadTemplates() {
  const data = await api("/api/templates");
  state.templates = data.items;
  $("#nav-tpl-count").textContent = state.templates.length;
  renderTemplates();
}

async function loadOrders() {
  const data = await api("/api/orders");
  state.orders = data.items;
  renderOrdersList();
}

async function selectOrder(orderId) {
  state.activeOrderId = orderId;
  renderOrdersList();
  await refreshActiveOrder();
}

async function refreshActiveOrder() {
  if (!state.activeOrderId) return;
  try {
    const data = await api(`/api/orders/${state.activeOrderId}`);
    state.activeOrder = data.order;
    renderOrderWorkspace();
  } catch (err) {
    state.activeOrder = null;
    state.activeOrderId = null;
    toast(err.message, "err");
  }
}

function schedulePolling() {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    const hasActive =
      state.activeOrder &&
      ["running", "queued"].some((st) => state.activeOrder.status === st || (state.activeOrder.stats[st] || 0) > 0);
    if (hasActive || state.orders.some((o) => o.status === "running")) {
      await Promise.all([loadDashboard(), loadOrders(), state.activeOrderId ? refreshActiveOrder() : Promise.resolve()]);
    }
  }, 1500);
}

// ---------- 订单渲染与操作 ----------
function renderOrdersList() {
  const box = $("#orders-list");
  if (state.orders.length === 0) {
    box.innerHTML = `<div class="muted" style="padding:18px 8px;text-align:center;">暂无订单，先点击「+ 新建订单」开始吧。</div>`;
    return;
  }
  box.innerHTML = state.orders
    .map((o) => {
      const active = o.id === state.activeOrderId ? "active" : "";
      const st = STATUS_LABELS[o.status] || o.status;
      return `
      <div class="order-card ${active}" data-oid="${esc(o.id)}">
        <div class="order-card-top">
          <div class="order-card-name">${esc(o.name)}</div>
          <span class="status-pill status-${esc(o.status)}">${esc(st)}</span>
        </div>
        <div class="order-card-meta">
          <span>${esc(o.customer || "散客/内部测试")} · ${o.group_count}组/${o.item_count}图</span>
          <span>¥${Number(o.quoted_price_cny || 0).toFixed(0)}</span>
        </div>
      </div>`;
    })
    .join("");
  $$(".order-card", box).forEach((card) => {
    card.addEventListener("click", () => selectOrder(card.dataset.oid));
  });
}

function renderOrderWorkspace() {
  const container = $("#order-workspace");
  const o = state.activeOrder;
  if (!o) {
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-title">还没有选中的订单</div>
        <p>点击左上角「新建订单」创建多组修图任务，或去「预设模板库」一键套用爆款模板开单。</p>
        <button class="btn btn-primary" id="btn-empty-new-order-2">+ 立即新建订单</button>
      </div>`;
    $("#btn-empty-new-order-2").addEventListener("click", () => showNewOrderModal(null));
    return;
  }

  const s = o.stats;
  const stLabel = STATUS_LABELS[o.status] || o.status;
  const groupsHtml =
    o.groups.length === 0
      ? `<div class="card empty-state" style="max-width:none;width:100%;">
           <div class="empty-title">这个订单还没有图片分组</div>
           <p>给客户发来的每组图 / 每个 SKU 建一个分组，绑定一套预设模板，再把图片拖拽进去即可一键批量出图。</p>
           <button class="btn btn-primary" id="btn-add-first-group">+ 添加图片分组</button>
         </div>`
      : o.groups.map((g) => renderGroupHtml(g)).join("");

  container.innerHTML = `
    <div class="order-header-bar">
      <div class="order-title-block">
        <h1>${esc(o.name)} <span class="status-pill status-${esc(o.status)}">${esc(stLabel)}</span></h1>
        <div class="order-submeta">
          <span>客户：${esc(o.customer || "未填写")}</span>
          <span>分组：${o.group_count} 组</span>
          <span>原图：${o.item_count} 张</span>
          ${o.notes ? `<span>备注：${esc(o.notes)}</span>` : ""}
        </div>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm" id="btn-add-group">+ 添加分组</button>
        <button class="btn btn-sm btn-primary" id="btn-run-order">▶ 一键开跑</button>
        <button class="btn btn-sm" id="btn-rerun-rejected">↻ 重跑驳回/失败</button>
        <button class="btn btn-sm btn-green" id="btn-approve-all">✓ 全部通过</button>
        <button class="btn btn-sm" id="btn-export-order">↓ 导出交付包</button>
        <button class="btn btn-sm btn-danger" id="btn-delete-order">删除</button>
      </div>
    </div>

    <div class="kpi-strip">
      <div class="kpi-box">
        <div class="kpi-label">任务进度</div>
        <div class="kpi-value">${s.succeeded} / ${s.total}</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-label">已通过 / 已驳回</div>
        <div class="kpi-value"><span class="text-green">${s.approved}</span> / <span class="text-red">${s.rejected}</span></div>
      </div>
      <div class="kpi-box">
        <div class="kpi-label">客户报价</div>
        <div class="kpi-value">¥${Number(o.quoted_price_cny || 0).toFixed(2)}</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-label">实际算力成本</div>
        <div class="kpi-value text-amber">¥${s.cost_cny.toFixed(2)}</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-label">预估毛利</div>
        <div class="kpi-value text-green">${o.quoted_price_cny > 0 ? `¥${s.margin_cny.toFixed(2)} (${s.margin_pct}%)` : "—"}</div>
      </div>
    </div>

    ${groupsHtml}
  `;

  // 绑定订单级按钮
  $("#btn-add-group").addEventListener("click", () => showNewGroupModal());
  $("#btn-add-first-group")?.addEventListener("click", () => showNewGroupModal());
  $("#btn-run-order").addEventListener("click", async () => {
    try {
      const res = await api(`/api/orders/${o.id}/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      toast(res.enqueued > 0 ? `已入队 ${res.enqueued} 个任务` : res.message || "没有新任务需要执行");
      await Promise.all([loadDashboard(), loadOrders(), refreshActiveOrder()]);
    } catch (err) {
      toast(err.message, "err");
    }
  });
  $("#btn-rerun-rejected").addEventListener("click", async () => {
    const res = await api(`/api/orders/${o.id}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ only_rejected: true }),
    });
    toast(res.enqueued > 0 ? `已重抽 ${res.enqueued} 个任务` : "当前没有驳回或失败任务");
    await Promise.all([loadDashboard(), loadOrders(), refreshActiveOrder()]);
  });
  $("#btn-approve-all").addEventListener("click", async () => {
    const res = await api(`/api/orders/${o.id}/approve-all`, { method: "POST" });
    toast(`已批量通过 ${res.approved} 张成片`);
    await Promise.all([loadDashboard(), refreshActiveOrder()]);
  });
  $("#btn-export-order").addEventListener("click", showExportModal);
  $("#btn-delete-order").addEventListener("click", async () => {
    if (!confirm(`确定删除订单「${o.name}」吗？`)) return;
    await api(`/api/orders/${o.id}`, { method: "DELETE" });
    state.activeOrderId = null;
    state.activeOrder = null;
    await Promise.all([loadDashboard(), loadOrders()]);
    renderOrderWorkspace();
    toast("订单已删除");
  });

  bindGroupInteractions();
}

function renderGroupHtml(g) {
  const tpl = tplById(g.template_id);
  const tplOptions = state.templates
    .map((t) => `<option value="${esc(t.id)}" ${t.id === g.template_id ? "selected" : ""}>[${esc(t.code)}] ${esc(t.name)}</option>`)
    .join("");
  const provOptions = ["", "mock", "flux_fal", "openai_gpt", "seedream", "runninghub"]
    .map((p) => {
      const lbl = p === "" ? `跟随全局 (${state.providerLabels[state.defaultProvider] || state.defaultProvider})` : state.providerLabels[p];
      return `<option value="${p}" ${(g.provider_override || "") === p ? "selected" : ""}>${esc(lbl)}</option>`;
    })
    .join("");
  const qualityOptions = ["low", "medium", "high"]
    .map((q) => `<option value="${q}" ${(g.quality || tpl?.default_quality || "medium") === q ? "selected" : ""}>${q}</option>`)
    .join("");
  const ratioOptions = ["1:1", "3:4", "4:5", "2:3", "4:3", "3:2", "16:9", "9:16"]
    .map((r) => `<option value="${r}" ${(g.aspect_ratio || tpl?.default_aspect_ratio || "3:4") === r ? "selected" : ""}>${r}</option>`)
    .join("");

  const itemsHtml =
    g.items.length === 0
      ? ""
      : `<div class="items-grid">${g.items.map((item) => renderItemCard(item)).join("")}</div>`;

  return `
  <div class="group-card" data-gid="${esc(g.id)}">
    <div class="group-header">
      <div class="group-title">
        <span>${esc(g.name)}</span>
        <span class="tpl-pill">${esc(tpl ? `${tpl.code} · ${tpl.name}` : g.template_id)}</span>
        <span class="muted" style="font-size:12px;font-weight:400;">${g.items.length} 张原图</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm btn-primary btn-run-group" data-gid="${esc(g.id)}">▶ 仅跑此组</button>
        <button class="btn btn-sm btn-danger btn-del-group" data-gid="${esc(g.id)}">删除分组</button>
      </div>
    </div>

    <div class="group-controls">
      <div class="field">
        <label>预设模板</label>
        <select class="grp-field" data-gid="${esc(g.id)}" data-key="template_id">${tplOptions}</select>
      </div>
      <div class="field">
        <label>调度引擎</label>
        <select class="grp-field" data-gid="${esc(g.id)}" data-key="provider_override">${provOptions}</select>
      </div>
      <div class="field">
        <label>清晰度档位</label>
        <select class="grp-field" data-gid="${esc(g.id)}" data-key="quality">${qualityOptions}</select>
      </div>
      <div class="field">
        <label>输出比例</label>
        <select class="grp-field" data-gid="${esc(g.id)}" data-key="aspect_ratio">${ratioOptions}</select>
      </div>
      <div class="field">
        <label>每图候选张数</label>
        <select class="grp-field" data-gid="${esc(g.id)}" data-key="variants_per_image">
          ${[1, 2, 3, 4].map((n) => `<option value="${n}" ${Number(g.variants_per_image) === n ? "selected" : ""}>${n} 张</option>`).join("")}
        </select>
      </div>
      <div class="field" style="grid-column: span 2;">
        <label>必须保留项（Logo / 五官 / 颜色 / 文字）</label>
        <input class="grp-field" data-gid="${esc(g.id)}" data-key="preserve_notes" value="${esc(g.preserve_notes)}" placeholder="${esc(tpl?.preserve_defaults || "留空使用模板默认约束")}" />
      </div>
      <div class="field" style="grid-column: span 2;">
        <label>额外微调要求（可选）</label>
        <input class="grp-field" data-gid="${esc(g.id)}" data-key="extra_prompt" value="${esc(g.extra_prompt)}" placeholder="例如：背景偏浅暖灰、阴影再柔和一点" />
      </div>
    </div>

    <div class="group-body">
      <div class="dropzone" data-gid="${esc(g.id)}">
        将这组客户原图拖到这里，或点击选择多张图片（PNG / JPG / WEBP，支持一次多选）
        <input type="file" multiple accept="image/*" hidden data-upload-gid="${esc(g.id)}" />
      </div>
      ${itemsHtml}
    </div>
  </div>`;
}

function renderItemCard(item) {
  const jobs = item.jobs || [];
  const primary = jobs.find((j) => j.review_status === "approved") || jobs.find((j) => j.status === "succeeded") || jobs[jobs.length - 1];
  const imgSrc =
    primary && primary.status === "succeeded"
      ? `/api/media/job/${primary.id}/output?t=${encodeURIComponent(primary.updated_at || "")}`
      : `/api/media/item/${item.id}`;

  let badgeHtml = `<span class="thumb-badge">原图 ${item.width}×${item.height}</span>`;
  if (primary) {
    if (primary.review_status === "approved") badgeHtml = `<span class="thumb-badge approved">已通过</span>`;
    else if (primary.review_status === "rejected") badgeHtml = `<span class="thumb-badge rejected">已驳回</span>`;
    else if (primary.status === "succeeded") badgeHtml = `<span class="thumb-badge">点击滑块对比</span>`;
    else badgeHtml = `<span class="thumb-badge">${esc(STATUS_LABELS[primary.status] || primary.status)} ${primary.progress || 0}%</span>`;
  }

  const progressHtml = primary
    ? `<div class="job-progress-track"><div class="job-progress-bar ${esc(primary.status)}" style="width:${primary.status === "succeeded" ? 100 : primary.progress || 8}%"></div></div>`
    : "";

  const variantsHtml = jobs.length
    ? `<div class="item-variants">${jobs
        .map((j) => {
          const costStr = j.cost_cny > 0 ? `¥${j.cost_cny.toFixed(2)}` : "¥0";
          const isOk = j.status === "succeeded";
          return `
            <div class="variant-row">
              <span title="${esc(j.model || j.provider)}">v${j.variant_index} · ${esc(STATUS_LABELS[j.status] || j.status)} · ${costStr}</span>
              <div class="variant-actions">
                ${isOk ? `<button class="mini-btn" data-open-job="${esc(j.id)}" data-open-item="${esc(item.id)}">对比</button>` : ""}
                ${isOk ? `<button class="mini-btn ok ${j.review_status === "approved" ? "active" : ""}" data-review-job="${esc(j.id)}" data-review="approved" title="通过">✓</button>` : ""}
                ${isOk ? `<button class="mini-btn bad ${j.review_status === "rejected" ? "active" : ""}" data-review-job="${esc(j.id)}" data-review="rejected" title="驳回">✕</button>` : ""}
                <button class="mini-btn" data-retry-job="${esc(j.id)}" title="重抽此张">↻</button>
              </div>
            </div>
            ${j.error ? `<div class="error-line">${esc(j.error)}</div>` : ""}
          `;
        })
        .join("")}</div>`
    : "";

  return `
    <div class="item-card">
      <div class="item-card-head">
        <span class="item-filename" title="${esc(item.original_filename)}">${esc(item.original_filename)}</span>
        <button class="icon-btn btn-del-item" data-iid="${esc(item.id)}" style="width:20px;height:20px;font-size:11px;" title="移除原图">✕</button>
      </div>
      <div class="item-thumb-wrap" ${primary && primary.status === "succeeded" ? `data-open-job="${esc(primary.id)}" data-open-item="${esc(item.id)}"` : ""}>
        <img src="${imgSrc}" loading="lazy" alt="${esc(item.original_filename)}" />
        ${badgeHtml}
      </div>
      ${progressHtml}
      ${variantsHtml}
    </div>
  `;
}

function bindGroupInteractions() {
  // 分组参数自动保存
  $$(".grp-field").forEach((el) => {
    const evt = el.tagName === "SELECT" ? "change" : "blur";
    el.addEventListener(evt, async () => {
      const gid = el.dataset.gid;
      const key = el.dataset.key;
      let val = el.value;
      if (key === "variants_per_image") val = Number(val);
      await api(`/api/groups/${gid}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [key]: val }),
      });
      toast("分组参数已更新");
      await refreshActiveOrder();
    });
  });

  // 仅跑某组 / 删除分组
  $$(".btn-run-group").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const res = await api(`/api/orders/${state.activeOrderId}/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ group_ids: [btn.dataset.gid] }),
      });
      toast(res.enqueued > 0 ? `已入队 ${res.enqueued} 个任务` : "该组没有需要执行的新任务");
      await Promise.all([loadDashboard(), loadOrders(), refreshActiveOrder()]);
    });
  });

  $$(".btn-del-group").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (!confirm("确定删除此分组及其原图？")) return;
      await api(`/api/groups/${btn.dataset.gid}`, { method: "DELETE" });
      await Promise.all([loadDashboard(), loadOrders(), refreshActiveOrder()]);
      toast("分组已删除");
    });
  });

  // 删除原图
  $$(".btn-del-item").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      await api(`/api/items/${btn.dataset.iid}`, { method: "DELETE" });
      await Promise.all([loadDashboard(), loadOrders(), refreshActiveOrder()]);
    });
  });

  // 拖拽上传
  $$(".dropzone").forEach((dz) => {
    const gid = dz.dataset.gid;
    const input = $(`[data-upload-gid="${gid}"]`, dz);
    dz.addEventListener("click", () => input.click());
    input.addEventListener("change", () => uploadFilesToGroup(gid, input.files));
    dz.addEventListener("dragover", (e) => {
      e.preventDefault();
      dz.classList.add("dragover");
    });
    dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
    dz.addEventListener("drop", (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      uploadFilesToGroup(gid, e.dataTransfer.files);
    });
  });

  // 打开灯箱对比
  $$("[data-open-job]").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.stopPropagation();
      openLightbox(el.dataset.openItem, el.dataset.openJob);
    });
  });

  // 审核与重抽
  $$("[data-review-job]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      await api(`/api/jobs/${btn.dataset.reviewJob}/review`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ review_status: btn.dataset.review }),
      });
      await Promise.all([loadDashboard(), refreshActiveOrder()]);
    });
  });

  $$("[data-retry-job]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      await api(`/api/jobs/${btn.dataset.retryJob}/retry`, { method: "POST" });
      toast("已重新入队抽卡");
      await Promise.all([loadDashboard(), loadOrders(), refreshActiveOrder()]);
    });
  });
}

async function uploadFilesToGroup(groupId, fileList) {
  if (!fileList || fileList.length === 0) return;
  const fd = new FormData();
  for (const f of fileList) fd.append("files", f);
  try {
    const res = await api(`/api/groups/${groupId}/items`, { method: "POST", body: fd });
    toast(`已上传 ${res.items.length} 张原图`);
    await Promise.all([loadDashboard(), loadOrders(), refreshActiveOrder()]);
  } catch (err) {
    toast(err.message, "err");
  }
}

// ---------- 弹窗：新建订单 / 分组 / 导出 ----------
function showNewOrderModal(presetTemplateId = null) {
  const tplId = typeof presetTemplateId === "string" && presetTemplateId ? presetTemplateId : null;
  const defaultQuote = tplId ? (tplById(tplId)?.suggested_price_cny || 39) * 5 : 199;
  openModal({
    title: "新建接单任务",
    bodyHtml: `
      <div class="field">
        <label>订单名称 *</label>
        <input id="m-order-name" placeholder="例如：XX护肤品淘宝主图 6张" />
      </div>
      <div class="field">
        <label>客户名称 / 微信备注</label>
        <input id="m-order-customer" placeholder="例如：林总_护肤店" />
      </div>
      <div class="field">
        <label>客户报价（元 ¥，用于自动核算毛利率）</label>
        <input id="m-order-price" type="number" min="0" step="1" value="${defaultQuote}" />
      </div>
      <div class="field">
        <label>备注</label>
        <textarea id="m-order-notes" rows="2" placeholder="交付时间、特殊避雷要求等"></textarea>
      </div>
      ${
        tplId
          ? `<div class="muted" style="font-size:12px;">创建后将自动建一个分组并套用模板：<strong>${esc(tplById(tplId)?.name || tplId)}</strong></div>`
          : ""
      }
    `,
    footerButtons: [
      { label: "取消", onClick: closeModal },
      {
        label: "创建订单",
        cls: "btn-primary",
        onClick: async () => {
          const name = $("#m-order-name").value.trim();
          if (!name) return toast("请输入订单名称", "err");
          const created = await api("/api/orders", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              name,
              customer: $("#m-order-customer").value.trim(),
              quoted_price_cny: Number($("#m-order-price").value || 0),
              notes: $("#m-order-notes").value.trim(),
            }),
          });
          if (tplId) {
            await api(`/api/orders/${created.order.id}/groups`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ name: "默认第 1 组", template_id: tplId }),
            });
          }
          closeModal();
          switchView("orders");
          await Promise.all([loadDashboard(), loadOrders()]);
          await selectOrder(created.order.id);
          toast("订单已创建");
        },
      },
    ],
  });
}

function showNewGroupModal() {
  const options = state.templates
    .map((t) => `<option value="${esc(t.id)}">[${esc(t.code)} · ${esc(t.category_label)}] ${esc(t.name)}</option>`)
    .join("");
  openModal({
    title: "添加图片分组 / SKU",
    bodyHtml: `
      <div class="field">
        <label>分组名称 *</label>
        <input id="m-grp-name" value="第 ${(state.activeOrder?.groups?.length || 0) + 1} 组" />
      </div>
      <div class="field">
        <label>套用预设模板</label>
        <select id="m-grp-tpl">${options}</select>
      </div>
      <div class="field">
        <label>每张原图生成候选数</label>
        <select id="m-grp-variants">
          <option value="1">1 张（省钱直出）</option>
          <option value="2">2 张（推荐挑图）</option>
          <option value="3">3 张</option>
        </select>
      </div>
      <div class="field">
        <label>必须保留项</label>
        <input id="m-grp-preserve" placeholder="留空则自动继承模板默认约束" />
      </div>
    `,
    footerButtons: [
      { label: "取消", onClick: closeModal },
      {
        label: "添加分组",
        cls: "btn-primary",
        onClick: async () => {
          const name = $("#m-grp-name").value.trim();
          if (!name) return toast("请输入分组名称", "err");
          await api(`/api/orders/${state.activeOrderId}/groups`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              name,
              template_id: $("#m-grp-tpl").value,
              variants_per_image: Number($("#m-grp-variants").value),
              preserve_notes: $("#m-grp-preserve").value.trim(),
            }),
          });
          closeModal();
          await Promise.all([loadOrders(), refreshActiveOrder()]);
          toast("分组已添加");
        },
      },
    ],
  });
}

function showExportModal() {
  openModal({
    title: "导出交付包 (ZIP)",
    bodyHtml: `
      <div class="field">
        <label>导出内容模式</label>
        <select id="m-exp-mode">
          <option value="approved_clean">仅导出「已通过」无水印成片（终稿交付）</option>
          <option value="all_clean">导出全部成功无水印成片</option>
          <option value="watermarked_preview">导出带水印低清预览图（收尾款前确认用）</option>
          <option value="compare_sheets">导出前后并排对比图（发小红书/客户验收用）</option>
          <option value="full_bundle">完整大礼包（无水印成片 + 水印预览 + 对比图）</option>
        </select>
      </div>
      <div class="field">
        <label>自定义水印文字（仅水印预览模式生效，留空使用全局默认）</label>
        <input id="m-exp-wm" placeholder="例如：仅供XX店铺验收 · 勿盗用" />
      </div>
      <div class="muted" style="font-size:12px;">会自动附带 <code>交付清单.csv</code> 与 <code>order_summary.json</code>（含每张成本、模型、耗时与利润汇总）。</div>
    `,
    footerButtons: [
      { label: "取消", onClick: closeModal },
      {
        label: "打包并下载 ZIP",
        cls: "btn-primary",
        onClick: async () => {
          try {
            const resp = await api(`/api/orders/${state.activeOrderId}/export`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                mode: $("#m-exp-mode").value,
                watermark_text: $("#m-exp-wm").value.trim() || null,
                include_manifest: true,
              }),
            });
            const blob = await resp.blob();
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `${state.activeOrder.name}_${$("#m-exp-mode").value}.zip`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
            closeModal();
            toast("交付包已开始下载");
          } catch (err) {
            toast(err.message, "err");
          }
        },
      },
    ],
  });
}

// ---------- 预设模板库 ----------
function renderTemplates() {
  const list =
    state.tplCategory === "all"
      ? state.templates
      : state.templates.filter((t) => t.category === state.tplCategory);
  const grid = $("#template-grid");
  grid.innerHTML = list
    .map((t) => {
      const estCny = (t.est_cost_usd * 7.25).toFixed(2);
      const margin = t.suggested_price_cny > 0 ? Math.round(((t.suggested_price_cny - Number(estCny)) / t.suggested_price_cny) * 100) : 0;
      return `
      <div class="tpl-card">
        <div class="tpl-swatch" style="background:linear-gradient(135deg, ${esc(t.accent_from)}, ${esc(t.accent_to)})">
          <div class="tpl-swatch-top">
            <span class="tpl-code">${esc(t.code)}</span>
            <span class="tpl-cat">${esc(t.category_label)}</span>
          </div>
          <div class="tpl-swatch-title">${esc(t.name)}</div>
        </div>
        <div class="tpl-body">
          <p class="tpl-desc">${esc(t.description)}</p>
          <div class="tag-row">${t.tags.map((tg) => `<span class="tag">${esc(tg)}</span>`).join("")}</div>
          <div class="tpl-econ">
            <span>默认：${esc(state.providerLabels[t.default_provider] || t.default_provider)}</span>
            <span>成本≈¥${estCny} / 建议¥${t.suggested_price_cny} (${margin}%)</span>
          </div>
          <div class="tpl-actions">
            <button class="btn btn-sm btn-primary" style="flex:1" data-use-tpl="${esc(t.id)}">用此模板开单</button>
            <button class="btn btn-sm" data-edit-tpl="${esc(t.id)}">编辑 YAML</button>
          </div>
        </div>
      </div>`;
    })
    .join("");

  $$("[data-use-tpl]", grid).forEach((btn) => {
    btn.addEventListener("click", () => showNewOrderModal(btn.dataset.useTpl));
  });
  $$("[data-edit-tpl]", grid).forEach((btn) => {
    btn.addEventListener("click", () => showTemplateEditor(btn.dataset.editTpl));
  });
}

async function showTemplateEditor(templateId) {
  let content = NEW_TEMPLATE_SAMPLE;
  if (templateId) {
    const res = await api(`/api/templates/${templateId}`);
    content = res.yaml_content;
  }
  const footerButtons = [{ label: "取消", onClick: closeModal }];
  if (templateId) {
    footerButtons.unshift({
      label: "删除模板",
      cls: "btn-danger",
      onClick: async () => {
        if (!confirm(`确定删除模板 ${templateId} 吗？`)) return;
        await api(`/api/templates/${templateId}`, { method: "DELETE" });
        closeModal();
        await loadTemplates();
        toast("模板已删除");
      },
    });
  }
  footerButtons.push({
    label: "保存模板",
    cls: "btn-primary",
    onClick: async () => {
      try {
        const yaml_content = $("#m-yaml").value;
        if (templateId) {
          await api(`/api/templates/${templateId}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ yaml_content }),
          });
        } else {
          await api("/api/templates", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ yaml_content }),
          });
        }
        closeModal();
        await loadTemplates();
        toast("模板 YAML 已保存并热重载");
      } catch (err) {
        toast(err.message, "err");
      }
    },
  });

  openModal({
    title: templateId ? `编辑模板：${templateId}` : "新建 YAML 模板",
    wide: true,
    bodyHtml: `
      <div class="muted" style="font-size:12px;">直接修改提示词模板、默认模型、光学收尾参数或 RunningHub 节点绑定（保存即时生效，无需重启服务）。</div>
      <textarea class="yaml-editor" id="m-yaml">${esc(content)}</textarea>
    `,
    footerButtons,
  });
}

// ---------- 设置页 ----------
async function loadSettings() {
  const data = await api("/api/settings");
  state.settingsItems = data.items;
  state.providers = data.providers;

  $("#settings-provider-cards").innerHTML = data.providers
    .map(
      (p) => `
      <div class="provider-tile ${p.configured ? "ok" : ""}">
        <div class="prov-dot-row">
          <span class="dot ${p.configured ? "ok" : ""}"></span>
          <strong>${esc(data.provider_labels[p.id] || p.label)}</strong>
        </div>
        <span class="muted" style="font-size:11.5px;">${p.configured ? "已就绪，可切换调用" : "未配置 Key"}</span>
      </div>`
    )
    .join("");

  $("#settings-form").innerHTML = data.items
    .map((item) => {
      if (item.key === "default_provider") {
        const opts = Object.entries(data.provider_labels)
          .map(([k, lbl]) => `<option value="${k}" ${item.value === k ? "selected" : ""}>${esc(lbl)}</option>`)
          .join("");
        return `<div class="field"><label>${esc(item.label)}</label><select data-skey="${item.key}">${opts}</select></div>`;
      }
      const placeholder = item.secret && item.configured ? `已配置 (${item.value})，留空不修改` : item.secret ? "粘贴你的 API Key" : "";
      const val = item.secret ? "" : item.value;
      return `
        <div class="field">
          <label>${esc(item.label)}${item.secret && item.configured ? ` <span class="text-green">● 已保存</span>` : ""}</label>
          <input type="${item.secret ? "password" : "text"}" data-skey="${item.key}" value="${esc(val)}" placeholder="${esc(placeholder)}" autocomplete="off" />
        </div>`;
    })
    .join("");
}

async function saveSettings() {
  const values = {};
  $$("#settings-form [data-skey]").forEach((el) => {
    const key = el.dataset.skey;
    if (el.type === "password" && !el.value.trim()) return;
    values[key] = el.value;
  });
  await api("/api/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ values }),
  });
  await Promise.all([loadDashboard(), loadSettings()]);
  toast("设置已保存");
}

// ---------- 交互式前后对比灯箱 ----------
function findItemAndJob(itemId, jobId) {
  for (const g of state.activeOrder?.groups || []) {
    for (const item of g.items) {
      if (item.id === itemId) {
        const job = item.jobs.find((j) => j.id === jobId);
        if (job) return { item, job };
      }
    }
  }
  return null;
}

function openLightbox(itemId, jobId) {
  const found = findItemAndJob(itemId, jobId);
  if (!found) return;
  state.lightbox.item = found.item;
  state.lightbox.job = found.job;
  state.lightbox.split = 50;
  $("#lb-title").textContent = `${found.item.original_filename} · v${found.job.variant_index}`;
  $("#lb-meta").textContent = `${found.job.provider} · ${found.job.model || ""} · 成本 ¥${Number(found.job.cost_cny || 0).toFixed(3)} · 耗时 ${((found.job.duration_ms || 0) / 1000).toFixed(1)}s · ${STATUS_LABELS[found.job.review_status]}`;
  $("#lb-prompt").textContent = found.job.prompt_used || "";
  $$("[data-lbmode]").forEach((b) => b.classList.toggle("active", b.dataset.lbmode === state.lightbox.mode));
  renderLightboxStage();
  $("#lightbox").classList.remove("hidden");
}

function closeLightbox() {
  $("#lightbox").classList.add("hidden");
}

async function updateLightboxReview(review_status) {
  if (!state.lightbox.job) return;
  await api(`/api/jobs/${state.lightbox.job.id}/review`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ review_status }),
  });
  state.lightbox.job.review_status = review_status;
  toast(review_status === "approved" ? "已标记为通过 ✓" : "已标记为驳回 ✕");
  await Promise.all([loadDashboard(), refreshActiveOrder()]);
  $("#lb-meta").textContent = `${state.lightbox.job.provider} · ${state.lightbox.job.model || ""} · 成本 ¥${Number(state.lightbox.job.cost_cny || 0).toFixed(3)} · 耗时 ${((state.lightbox.job.duration_ms || 0) / 1000).toFixed(1)}s · ${STATUS_LABELS[review_status]}`;
}

function renderLightboxStage() {
  const stage = $("#lightbox-stage");
  const { job, item, mode, split } = state.lightbox;
  if (!job || !item) return;
  const beforeUrl = `/api/media/item/${item.id}`;
  const afterUrl = `/api/media/job/${job.id}/output?t=${encodeURIComponent(job.updated_at || "")}`;
  const previewUrl = `/api/media/job/${job.id}/preview?t=${encodeURIComponent(job.updated_at || "")}`;
  const sheetUrl = `/api/media/job/${job.id}/compare?t=${encodeURIComponent(job.updated_at || "")}`;

  if (mode === "after") {
    stage.innerHTML = `<img class="stage-single-img" src="${afterUrl}" alt="成片" />`;
    return;
  }
  if (mode === "preview") {
    stage.innerHTML = `<img class="stage-single-img" src="${previewUrl}" alt="水印预览" />`;
    return;
  }
  if (mode === "sheet") {
    stage.innerHTML = `<img class="stage-single-img" src="${sheetUrl}" alt="并排对比图" />`;
    return;
  }

  stage.innerHTML = `
    <div class="compare-container" id="compare-container">
      <img src="${afterUrl}" alt="AFTER" />
      <div class="compare-before" id="compare-before" style="clip-path: inset(0 ${100 - split}% 0 0);">
        <img src="${beforeUrl}" alt="BEFORE" />
      </div>
      <div class="compare-handle" id="compare-handle" style="left:${split}%;">
        <div class="compare-knob">↔</div>
      </div>
      <span class="compare-label left">原图 BEFORE</span>
      <span class="compare-label right">成片 AFTER</span>
    </div>
  `;

  const container = $("#compare-container");
  const beforeEl = $("#compare-before");
  const handleEl = $("#compare-handle");
  let dragging = false;

  const update = (clientX) => {
    const rect = container.getBoundingClientRect();
    const pct = Math.max(0, Math.min(100, ((clientX - rect.left) / rect.width) * 100));
    state.lightbox.split = pct;
    beforeEl.style.clipPath = `inset(0 ${100 - pct}% 0 0)`;
    handleEl.style.left = `${pct}%`;
  };

  container.addEventListener("pointerdown", (e) => {
    dragging = true;
    container.setPointerCapture(e.pointerId);
    update(e.clientX);
  });
  container.addEventListener("pointermove", (e) => {
    if (dragging) update(e.clientX);
  });
  container.addEventListener("pointerup", () => (dragging = false));
}

boot();
