const state = {
  view: "quick",
  orders: [],
  activeOrderId: null,
  activeOrder: null,
  templates: [],
  templateTree: [],
  workflows: [],
  profiles: [],
  activeWorkflowId: null,
  tplCategory: "all",
  tplSubcategory: "all",
  tplQuery: "",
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
  lightbox: { job: null, item: null, mode: "slider", split: 50 },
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

const NEW_TEMPLATE_SAMPLE = `id: custom_01_my_vfx
code: "X01"
name: "我的自定义爆款特效模板"
category: cosplay
category_label: "COS与二次元"
subcategory: fantasy_vfx
subcategory_label: "战损奇幻法术"
description: "在这里写适合接哪类小红书/COS订单，方便选片菜单直接展示。"
viral_hook: "小红书爆款标题钩子文案（支持卡片上一键复制）"
vfx_elements: ["体积光", "飘飞粒子", "电影暗角"]
difficulty: "高定爆款"
ref_guide: "可附 1 张目标场景/法阵氛围参考图"
tags: ["自定义", "爆款"]
default_provider: openai_gpt
recommended_providers: ["openai_gpt", "flux_fal", "runninghub"]
default_quality: high
default_aspect_ratio: "3:4"
default_fx_intensity: "电影强化"
est_cost_usd: 0.08
suggested_price_cny: 68
accent_from: "#3f4b6e"
accent_to: "#141724"
sort_order: 200
preserve_defaults: "严格保留人物五官、假发发色、美瞳花纹与道具纹路"
prompt_template: >
  Describe the exact cinematic environment, physical lighting, VFX particles, and camera realism here.
finishing:
  preset: cool_editorial
  grain: 0.016
  contrast: 1.07
  saturation: 1.04
  warmth: 0.01
  sharpen: 0.38
  vignette: 0.12
`;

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

async function copyText(text, label = "已复制到剪贴板") {
  try {
    await navigator.clipboard.writeText(text);
    toast(label);
  } catch (_) {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    toast(label);
  }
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

function buildGroupedTemplateOptions(selectedId) {
  const groups = [];
  for (const cat of state.templateTree) {
    for (const sub of cat.subcategories) {
      const items = state.templates.filter((t) => t.category === cat.id && t.subcategory === sub.id);
      if (!items.length) continue;
      const opts = items
        .map(
          (t) =>
            `<option value="${esc(t.id)}" ${t.id === selectedId ? "selected" : ""}>[${esc(t.code)}] ${esc(t.name)} (¥${t.suggested_price_cny})</option>`
        )
        .join("");
      groups.push(`<optgroup label="${esc(cat.label)} › ${esc(sub.label)}">${opts}</optgroup>`);
    }
  }
  return groups.join("");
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

// ---------- 初始化 ----------
async function boot() {
  bindStaticEvents();
  await Promise.all([loadDashboard(), loadTemplates(), loadWorkflows(), loadProfiles(), loadOrders()]);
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
    state.templateTree = res.tree;
    renderCategoryBars();
    renderTemplates();
    $("#nav-tpl-count").textContent = res.count;
    toast(`已重载 ${res.count} 套模板`);
  });
  $("#btn-copy-menu").addEventListener("click", async () => {
    const res = await api("/api/templates/menu-text");
    await copyText(res.text, "已复制小红书/微信选片报价单，可直接发给客户！");
  });
  $("#btn-new-template").addEventListener("click", () => showTemplateEditor(null));
  $("#btn-import-wf").addEventListener("click", showImportWorkflowModal);
  $("#btn-new-profile").addEventListener("click", () => showProfileModal(null));
  $("#btn-calc-run").addEventListener("click", runPricingCalc);
  $("#tpl-search").addEventListener("input", (e) => {
    state.tplQuery = e.target.value.trim().toLowerCase();
    renderTemplates();
  });
  $("#btn-save-settings").addEventListener("click", saveSettings);
  $("#modal-close").addEventListener("click", closeModal);
  $("#modal-backdrop").addEventListener("click", (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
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
  const active = document.querySelector(`.nav-btn[data-view="${view}"]`);
  if (!active) return;
  const more = active.closest("details");
  if (more) more.open = true;
  if (view === "quick" || view === "gallery") window.dispatchEvent(new Event(view+"-open"));
  if (location.hash !== "#"+view) history.replaceState(null,"","#"+view);
  if (view === "director") window.dispatchEvent(new Event("director-open"));
  if (view === "series") window.dispatchEvent(new Event("series-open"));
  state.view = view;
  $$(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  if (view === "samples") window.dispatchEvent(new Event("samples-open"));
  if (view === "settings") loadSettings();
  if (view === "workflows") loadWorkflows();
  if (view === "growth") {
    loadProfiles();
    populateCalcTemplates();
    runPricingCalc();
  }
  if (view === "templates") {
    renderCategoryBars();
    renderTemplates();
  }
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
  state.templateTree = data.tree || [];
  $("#nav-tpl-count").textContent = state.templates.length;
  renderCategoryBars();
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

// ---------- 订单渲染 ----------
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
        <p>点击左上角「新建订单」创建多组修图任务，或去「预设模板库」按大类→小类挑选 COS / 特效 / 人像爆款模板一键开单。</p>
        <button class="btn btn-primary" id="btn-empty-new-order-2">+ 立即新建订单</button>
      </div>`;
    $("#btn-empty-new-order-2").addEventListener("click", () => showNewOrderModal(null));
    return;
  }

  const s = o.stats;
  const archiveOnly = o.groups.length && o.groups.every(g=>g.id.startsWith("arc_"));
  const stLabel = STATUS_LABELS[o.status] || o.status;
  const groupsHtml =
    o.groups.length === 0
      ? `<div class="card empty-state" style="max-width:none;width:100%;">
           <div class="empty-title">这个订单还没有图片分组</div>
           <p>给客户发来的每组图 / 每个角色建一个分组，按「大类 → 小类 → 模板」选好特效 presets，并可附 1 张场景/氛围参考图。</p>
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
        <button class="btn btn-sm btn-primary" id="btn-run-order" ${archiveOnly?"hidden":""}>▶ 一键开跑</button>
        <button class="btn btn-sm" id="btn-rerun-rejected" ${archiveOnly?"hidden":""}>↻ 重跑驳回/失败</button>
        <button class="btn btn-sm btn-green" id="btn-approve-all">✓ 通过全部待审</button>
        <button class="btn btn-sm" id="btn-xhs-kit">📣 小红书宣发包</button>
        <button class="btn btn-sm" id="btn-export-order">↓ 导出交付包</button>
        <button class="btn btn-sm btn-danger" id="btn-delete-order">删除</button>
      </div>
    </div>

    <div class="kpi-strip">
      <div class="kpi-box"><div class="kpi-label">任务进度</div><div class="kpi-value">${s.succeeded} / ${s.total}</div></div>
      <div class="kpi-box"><div class="kpi-label">已通过 / 已驳回</div><div class="kpi-value"><span class="text-green">${s.approved}</span> / <span class="text-red">${s.rejected}</span></div></div>
      <div class="kpi-box"><div class="kpi-label">客户报价</div><div class="kpi-value">¥${Number(o.quoted_price_cny || 0).toFixed(2)}</div></div>
      <div class="kpi-box"><div class="kpi-label">实际算力成本</div><div class="kpi-value text-amber">¥${s.cost_cny.toFixed(2)}</div></div>
      <div class="kpi-box"><div class="kpi-label">预估毛利</div><div class="kpi-value text-green">${o.quoted_price_cny > 0 ? `¥${s.margin_cny.toFixed(2)} (${s.margin_pct}%)` : "—"}</div></div>
    </div>

    ${groupsHtml}
  `;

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
    if (!confirm("确认通过全部待审作品？已驳回的作品将保留原状态。")) return;
    const res = await api(`/api/orders/${o.id}/approve-all`, { method: "POST" });
    toast(`已批量通过 ${res.approved} 张成片`);
    await Promise.all([loadDashboard(), refreshActiveOrder()]);
  });
  $("#btn-export-order").addEventListener("click", showExportModal);
  $("#btn-xhs-kit").addEventListener("click", showXhsKitModal);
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
  if(g.id.startsWith("arc_")) return '<div class="group-card archived"><h3>'+esc(g.name)+'</h3><p>已归档 · 不参与批量生成。对比原图后请逐张审核。</p><div class="items-grid">'+g.items.map(renderItemCard).join("")+'</div></div>';
  const tpl = tplById(g.template_id);
  const tplOptions = buildGroupedTemplateOptions(g.template_id);
  const provOptions = ["", "mock", "openai_gpt", "flux_fal", "seedream", "runninghub"]
    .map((p) => {
      const lbl = p === "" ? `跟随全局 (${state.providerLabels[state.defaultProvider] || state.defaultProvider})` : state.providerLabels[p];
      return `<option value="${p}" ${(g.provider_override || "") === p ? "selected" : ""}>${esc(lbl)}</option>`;
    })
    .join("");
  const fxOptions = ["克制真实", "标准出片", "电影强化"]
    .map((fx) => `<option value="${fx}" ${(g.fx_intensity || tpl?.default_fx_intensity || "标准出片") === fx ? "selected" : ""}>${fx}</option>`)
    .join("");
  const qualityOptions = ["low", "medium", "high"]
    .map((q) => `<option value="${q}" ${(g.quality || tpl?.default_quality || "medium") === q ? "selected" : ""}>${q}</option>`)
    .join("");
  const ratioOptions = ["1:1", "3:4", "4:5", "2:3", "4:3", "3:2", "16:9", "9:16"]
    .map((r) => `<option value="${r}" ${(g.aspect_ratio || tpl?.default_aspect_ratio || "3:4") === r ? "selected" : ""}>${r}</option>`)
    .join("");

  const hasRef = Boolean(g.ref_image_name && g.ref_image_path);
  const refHtml = hasRef
    ? `<div class="ref-preview-row">
         <img class="ref-thumb" src="/api/media/group/${esc(g.id)}/reference?t=${encodeURIComponent(g.ref_image_name)}" alt="ref" />
         <div style="flex:1;min-width:0;">
           <div class="item-filename" title="${esc(g.ref_image_name)}">${esc(g.ref_image_name)}</div>
           <div class="muted" style="font-size:10.5px;">已挂载 · 自动融合</div>
         </div>
         <button class="mini-btn bad btn-clear-ref" data-gid="${esc(g.id)}">移除</button>
       </div>`
    : `<div class="ref-hint">${esc(tpl?.ref_guide || "可选上传 1 张目标场景/光影/穿搭参考图（支持 GPT Image / FLUX / Seedream / RunningHub）")}</div>
       <button class="btn btn-sm btn-upload-ref" data-gid="${esc(g.id)}">+ 上传参考图</button>`;

  const itemsHtml =
    g.items.length === 0 ? "" : `<div class="items-grid">${g.items.map((item) => renderItemCard(item)).join("")}</div>`;

  return `
  <div class="group-card" data-gid="${esc(g.id)}">
    <div class="group-header">
      <div class="group-title">
        <span>${esc(g.name)}</span>
        <span class="tpl-pill">${esc(tpl ? `${tpl.code} · ${tpl.subcategory_label} · ${tpl.name}` : g.template_id)}</span>
        <span class="muted" style="font-size:12px;font-weight:400;">${g.items.length} 张原图</span>
      </div>
      <div class="header-actions">
        <button class="btn btn-sm" data-pk-group="${esc(g.id)}">⚔ 多引擎 PK</button>
        <button class="btn btn-sm btn-primary btn-run-group" data-gid="${esc(g.id)}">▶ 仅跑此组</button>
        <button class="btn btn-sm btn-danger btn-del-group" data-gid="${esc(g.id)}">删除分组</button>
      </div>
    </div>

    <div class="group-controls">
      <div class="field span-2">
        <label>预设模板（按大类 › 小类分组）</label>
        <select class="grp-field" data-gid="${esc(g.id)}" data-key="template_id">${tplOptions}</select>
      </div>
      <div class="field">
        <label>调度引擎</label>
        <select class="grp-field" data-gid="${esc(g.id)}" data-key="provider_override">${provOptions}</select>
      </div>
      <div class="field">
        <label>特效强度</label>
        <select class="grp-field" data-gid="${esc(g.id)}" data-key="fx_intensity">${fxOptions}</select>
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
        <label>候选张数</label>
        <select class="grp-field" data-gid="${esc(g.id)}" data-key="variants_per_image">
          ${[1, 2, 3, 4].map((n) => `<option value="${n}" ${Number(g.variants_per_image) === n ? "selected" : ""}>${n} 张</option>`).join("")}
        </select>
      </div>
      <div class="field span-2">
        <label>必须保留项（五官 / 假发美瞳 / 道具 / Logo）</label>
        <input class="grp-field" data-gid="${esc(g.id)}" data-key="preserve_notes" value="${esc(g.preserve_notes)}" placeholder="${esc(tpl?.preserve_defaults || "留空使用模板默认约束")}" />
      </div>
      <div class="field span-2">
        <label>额外微调要求（可选）</label>
        <input class="grp-field" data-gid="${esc(g.id)}" data-key="extra_prompt" value="${esc(g.extra_prompt)}" placeholder="例如：把火焰改成冰蓝色、多一点发丝飞扬、背景更虚化" />
      </div>
    </div>

    <div class="group-body">
      <div class="upload-row">
        <div class="dropzone" data-gid="${esc(g.id)}">
          <strong>将客户原图拖到这里，或点击多选上传</strong>
          <span style="font-size:11.5px;">支持 PNG / JPG / WEBP，一次可丢入整套漫展场照或 SKU 原图</span>
          <input type="file" multiple accept="image/*" hidden data-upload-gid="${esc(g.id)}" />
        </div>
        <div class="ref-slot">
          <div class="ref-slot-head">
            <span>参考图槽位（可选）</span>
            <span class="muted" style="font-weight:400;">场景/法阵/穿搭</span>
          </div>
          ${refHtml}
          <input type="file" accept="image/*" hidden data-ref-input-gid="${esc(g.id)}" />
        </div>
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
          const qaScore = typeof j.qa_score === "number" ? j.qa_score : -1;
          const qaCls = qaScore >= 82 ? "pass" : qaScore >= 65 ? "warn" : "risk";
          const qaHtml =
            isOk && qaScore >= 0
              ? `<span class="qa-pill ${qaCls}" title="${esc(j.qa_summary || "自动质检")}">QA ${qaScore}</span>`
              : "";
          const heroHtml = j.is_hero ? `<span class="hero-badge">★精修</span>` : "";
          return `
            <div class="variant-row">
              <span title="${esc(j.model || j.provider)}" style="display:flex;align-items:center;gap:4px;flex-wrap:wrap;">v${j.variant_index} ${heroHtml} · ${esc(state.providerLabels[j.provider] || j.provider)} · ${costStr} ${qaHtml}</span>
              <div class="variant-actions">
                ${isOk ? `<button class="mini-btn" data-open-job="${esc(j.id)}" data-open-item="${esc(item.id)}">对比</button>` : ""}
                ${isOk && !j.is_hero && !j.id.startsWith("art_") ? `<button class="mini-btn" data-upgrade-job="${esc(j.id)}" title="初稿升 high 电影强化精修">★</button>` : ""}
                ${isOk ? `<button class="mini-btn ok ${j.review_status === "approved" ? "active" : ""}" data-review-job="${esc(j.id)}" data-review="approved">✓</button>` : ""}
                ${isOk ? `<button class="mini-btn bad ${j.review_status === "rejected" ? "active" : ""}" data-review-job="${esc(j.id)}" data-review="rejected">✕</button>` : ""}
                <button class="mini-btn" ${j.id.startsWith("art_")?"hidden":""} data-retry-job="${esc(j.id)}" title="重抽">↻</button>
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
      ${primary?.id.startsWith("art_") && ["directed","local"].includes(primary.metadata?.action) ?
       `<button class="btn btn-sm" data-reopen="${esc(primary.id)}">查看成片与配方</button>`:""}
    </div>
  `;
}

function bindGroupInteractions() {
  $$("[data-reopen]").forEach(btn=>btn.onclick=async()=>{
    const job=state.activeOrder.groups.flatMap(g=>g.items.flatMap(i=>i.jobs)).find(j=>j.id===btn.dataset.reopen);
    if(!job)return;
    try {
      const {openResult}=await import("./quick.js");
      await openResult({id:job.metadata.result_id,width:job.metadata.width,height:job.metadata.height,model:job.model});
    } catch(e){toast(e.message,"err")}
  });
  $$(".grp-field").forEach((el) => {
    const evt = el.tagName === "SELECT" ? "change" : "blur";
    el.addEventListener(evt, async () => {
      const gid = el.dataset.gid;
      const key = el.dataset.key;
      const val = key === "variants_per_image" ? Number(el.value) : el.value;
      await api(`/api/groups/${gid}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [key]: val }),
      });
      toast("分组参数已更新");
      await refreshActiveOrder();
    });
  });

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

  $$(".btn-del-item").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      await api(`/api/items/${btn.dataset.iid}`, { method: "DELETE" });
      await Promise.all([loadDashboard(), loadOrders(), refreshActiveOrder()]);
    });
  });

  // 参考图上传/移除
  $$(".btn-upload-ref").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = $(`[data-ref-input-gid="${btn.dataset.gid}"]`);
      input?.click();
    });
  });
  $$("[data-ref-input-gid]").forEach((input) => {
    input.addEventListener("change", async () => {
      const file = input.files?.[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        await api(`/api/groups/${input.dataset.refInputGid}/reference`, { method: "POST", body: fd });
        toast("参考图已挂载，下次运行将自动融合");
        await refreshActiveOrder();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  });
  $$(".btn-clear-ref").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/api/groups/${btn.dataset.gid}/reference`, { method: "DELETE" });
      toast("已移除参考图");
      await refreshActiveOrder();
    });
  });

  // 拖拽上传原图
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

  $$("[data-open-job]").forEach((el) => {
    el.addEventListener("click", (e) => {
      e.stopPropagation();
      openLightbox(el.dataset.openItem, el.dataset.openJob);
    });
  });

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

  $$("[data-pk-group]").forEach((btn) => {
    btn.addEventListener("click", () => showPkModal(btn.dataset.pkGroup));
  });

  $$("[data-upgrade-job]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        await api(`/api/jobs/${btn.dataset.upgradeJob}/upgrade`, { method: "POST" });
        toast("已加入高定精修队列（同 seed 升 high + 电影强化）");
        await Promise.all([loadDashboard(), loadOrders(), refreshActiveOrder()]);
      } catch (err) {
        toast(err.message, "err");
      }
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

// ---------- 弹窗：新建订单 / 三级联动添加分组 / 导出 ----------
function showNewOrderModal(presetTemplateId = null, presetProfileId = null) {
  const tplId = typeof presetTemplateId === "string" && presetTemplateId ? presetTemplateId : null;
  const profId = typeof presetProfileId === "string" && presetProfileId ? presetProfileId : null;
  const prof = profId ? state.profiles.find((p) => p.id === profId) : null;
  const tpl = tplId ? tplById(tplId) : (prof?.preferred_template_id ? tplById(prof.preferred_template_id) : null);
  const defaultQuote = tpl ? Math.round(tpl.suggested_price_cny * 5 * 0.9 * (prof?.discount_rate || 1.0)) : 39;
  const profOpts = [
    `<option value="">不绑定档案（临时散客）</option>`,
    ...state.profiles.map((p) => `<option value="${esc(p.id)}" ${p.id === profId ? "selected" : ""}>[${p.kind === "cos_char" ? "COS角色" : p.kind === "brand" ? "品牌" : "客户"}] ${esc(p.name)}</option>`),
  ].join("");
  openModal({
    title: "新建接单任务",
    bodyHtml: `
      <div class="field">
        <label>订单名称 *</label>
        <input id="m-order-name" placeholder="例如：小红书客户_仙侠COS正片 6张" />
      </div>
      <div class="field">
        <label>绑定客户 / 角色档案（自动带入锁脸/水印/折扣）</label>
        <select id="m-order-profile">${profOpts}</select>
      </div>
      <div class="field">
        <label>客户名称 / 小红书或微信备注</label>
        <input id="m-order-customer" value="${esc(prof?.name || "")}" placeholder="例如：@桃桃子COS" />
      </div>
      <div class="field">
        <label>客户报价（元 ¥，自动核算毛利率）</label>
        <input id="m-order-price" type="number" min="0" step="1" value="${defaultQuote}" />
      </div>
      <div class="field">
        <label>备注</label>
        <textarea id="m-order-notes" rows="2" placeholder="交付时间、角色设定要求、特效色调等">${esc(prof?.notes || "")}</textarea>
      </div>
      ${tpl ? `<div class="muted" style="font-size:12px;">创建后将自动新建分组并套用：<strong>[${esc(tpl.code)}] ${esc(tpl.name)}</strong>（${esc(tpl.category_label)} › ${esc(tpl.subcategory_label)}）</div>` : ""}
    `,
    footerButtons: [
      { label: "取消", onClick: closeModal },
      {
        label: "创建订单",
        cls: "btn-primary",
        onClick: async () => {
          const name = $("#m-order-name").value.trim();
          if (!name) return toast("请输入订单名称", "err");
          const chosenProfId = $("#m-order-profile").value || null;
          const chosenProf = chosenProfId ? state.profiles.find((p) => p.id === chosenProfId) : null;
          const created = await api("/api/orders", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              name,
              profile_id: chosenProfId,
              customer: $("#m-order-customer").value.trim() || chosenProf?.name || "",
              quoted_price_cny: Number($("#m-order-price").value || 0),
              notes: $("#m-order-notes").value.trim(),
            }),
          });
          const autoTpl = tpl || (chosenProf?.preferred_template_id ? tplById(chosenProf.preferred_template_id) : null);
          if (autoTpl) {
            await api(`/api/orders/${created.order.id}/groups`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                name: `${autoTpl.name} · 第 1 组`,
                template_id: autoTpl.id,
                provider_override: chosenProf?.preferred_provider || null,
                preserve_notes: chosenProf?.preserve_notes || "",
                extra_prompt: chosenProf?.extra_prompt || "",
                fx_intensity: autoTpl.default_fx_intensity,
              }),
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
  const firstCat = state.templateTree[0]?.id || "cosplay";
  openModal({
    title: "添加图片分组（大类 → 小类 → 模板）",
    wide: true,
    bodyHtml: `
      <div class="modal-grid-2">
        <div class="field">
          <label>分组名称 *</label>
          <input id="m-grp-name" value="第 ${(state.activeOrder?.groups?.length || 0) + 1} 组" />
        </div>
        <div class="field">
          <label>大类</label>
          <select id="m-grp-cat">${state.templateTree.map((c) => `<option value="${esc(c.id)}" ${c.id === firstCat ? "selected" : ""}>${esc(c.label)} (${c.count})</option>`).join("")}</select>
        </div>
        <div class="field">
          <label>小类</label>
          <select id="m-grp-sub"></select>
        </div>
        <div class="field">
          <label>特效模板</label>
          <select id="m-grp-tpl"></select>
        </div>
        <div class="field">
          <label>特效强度</label>
          <select id="m-grp-fx">
            <option value="克制真实">克制真实（偏相机直出）</option>
            <option value="标准出片" selected>标准出片（小红书主推）</option>
            <option value="电影强化">电影强化（海报/法术大片）</option>
          </select>
        </div>
        <div class="field">
          <label>每张原图候选张数</label>
          <select id="m-grp-variants">
            <option value="1">1 张（省钱直出）</option>
            <option value="2">2 张（推荐挑图）</option>
            <option value="3">3 张</option>
          </select>
        </div>
      </div>
      <div id="m-grp-tpl-info" class="hook-box" style="margin-top:4px;"></div>
      <div class="field">
        <label>必须保留项（留空自动继承模板默认约束）</label>
        <input id="m-grp-preserve" placeholder="例如：保留紫色美瞳与右脸泪痣、剑身符文不变" />
      </div>
    `,
    footerButtons: [
      { label: "取消", onClick: closeModal },
      {
        label: "添加分组",
        cls: "btn-primary",
        onClick: async () => {
          const name = $("#m-grp-name").value.trim();
          const tid = $("#m-grp-tpl").value;
          if (!name || !tid) return toast("请选择模板并填写分组名", "err");
          await api(`/api/orders/${state.activeOrderId}/groups`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              name,
              template_id: tid,
              fx_intensity: $("#m-grp-fx").value,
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

  const catSel = $("#m-grp-cat");
  const subSel = $("#m-grp-sub");
  const tplSel = $("#m-grp-tpl");
  const fxSel = $("#m-grp-fx");
  const infoBox = $("#m-grp-tpl-info");

  const updateInfo = () => {
    const t = tplById(tplSel.value);
    if (!t) return (infoBox.innerHTML = "");
    fxSel.value = t.default_fx_intensity || "标准出片";
    infoBox.innerHTML = `<div><strong>[${esc(t.code)}] ${esc(t.name)}</strong> · ${esc(t.description)}<br/><span style="opacity:.85">参考图：${esc(t.ref_guide || "无需参考图")} · 建议 ¥${t.suggested_price_cny}/张</span></div>`;
  };
  const syncTpls = () => {
    const list = state.templates.filter((t) => t.category === catSel.value && t.subcategory === subSel.value);
    tplSel.innerHTML = list.map((t) => `<option value="${esc(t.id)}">[${esc(t.code)}] ${esc(t.name)} (¥${t.suggested_price_cny})</option>`).join("");
    updateInfo();
  };
  const syncSubs = () => {
    const cat = state.templateTree.find((c) => c.id === catSel.value);
    subSel.innerHTML = (cat?.subcategories || []).map((s) => `<option value="${esc(s.id)}">${esc(s.label)} (${s.count})</option>`).join("");
    syncTpls();
  };
  catSel.addEventListener("change", syncSubs);
  subSel.addEventListener("change", syncTpls);
  tplSel.addEventListener("change", updateInfo);
  syncSubs();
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
          <option value="compare_sheets">导出前后并排对比图（发小红书爆款种草/验收用）</option>
          <option value="xhs_kit">📣 小红书爆款宣发包（3:4封面 + 对比图 + 发布文案.txt）</option>
          <option value="full_bundle">完整大礼包（无水印成片 + 水印预览 + 对比图）</option>
        </select>
      </div>
      <div class="field">
        <label>自定义水印文字（仅水印预览模式生效，留空使用全局默认）</label>
        <input id="m-exp-wm" placeholder="例如：仅供 @客户ID 验收 · 勿盗用" />
      </div>
      <div class="muted" style="font-size:12px;"><label><input type="checkbox" id="exp-internal"> 附内部清单（含客户、成本与报价，仅供工作室留档）</label></div>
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
                include_manifest: $("#exp-internal").checked,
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

// ---------- 大类 -> 小类模板库 ----------
function renderCategoryBars() {
  const catBar = $("#tpl-category-bar");
  const total = state.templates.length;
  const catButtons = [
    `<button class="chip ${state.tplCategory === "all" ? "active" : ""}" data-cat="all">全部 <span class="chip-count">${total}</span></button>`,
    ...state.templateTree.map(
      (c) => `<button class="chip ${state.tplCategory === c.id ? "active" : ""}" data-cat="${esc(c.id)}">${esc(c.label)} <span class="chip-count">${c.count}</span></button>`
    ),
  ];
  catBar.innerHTML = catButtons.join("");
  $$("[data-cat]", catBar).forEach((btn) => {
    btn.addEventListener("click", () => {
      state.tplCategory = btn.dataset.cat;
      state.tplSubcategory = "all";
      renderCategoryBars();
      renderTemplates();
    });
  });

  const subBar = $("#tpl-subcategory-bar");
  if (state.tplCategory === "all") {
    subBar.classList.add("hidden");
    subBar.innerHTML = "";
    return;
  }
  const activeCat = state.templateTree.find((c) => c.id === state.tplCategory);
  if (!activeCat || !activeCat.subcategories.length) {
    subBar.classList.add("hidden");
    return;
  }
  subBar.classList.remove("hidden");
  subBar.innerHTML =
    `<span class="subfilter-label">${esc(activeCat.label)} › 小类：</span>` +
    `<button class="chip sub ${state.tplSubcategory === "all" ? "active" : ""}" data-sub="all">全部 <span class="chip-count">${activeCat.count}</span></button>` +
    activeCat.subcategories
      .map(
        (s) => `<button class="chip sub ${state.tplSubcategory === s.id ? "active" : ""}" data-sub="${esc(s.id)}">${esc(s.label)} <span class="chip-count">${s.count}</span></button>`
      )
      .join("");
  $$("[data-sub]", subBar).forEach((btn) => {
    btn.addEventListener("click", () => {
      state.tplSubcategory = btn.dataset.sub;
      renderCategoryBars();
      renderTemplates();
    });
  });
}

function renderTemplates() {
  let list = state.templates;
  if (state.tplCategory !== "all") list = list.filter((t) => t.category === state.tplCategory);
  if (state.tplSubcategory !== "all") list = list.filter((t) => t.subcategory === state.tplSubcategory);
  if (state.tplQuery) {
    const q = state.tplQuery;
    list = list.filter(
      (t) =>
        t.code.toLowerCase().includes(q) ||
        t.name.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q) ||
        t.subcategory_label.toLowerCase().includes(q) ||
        t.category_label.toLowerCase().includes(q) ||
        (t.viral_hook || "").toLowerCase().includes(q) ||
        (t.vfx_elements || []).some((v) => v.toLowerCase().includes(q)) ||
        (t.tags || []).some((tg) => tg.toLowerCase().includes(q))
    );
  }

  $("#tpl-result-meta").textContent = `当前显示 ${list.length} / ${state.templates.length} 套模板 · 点击卡片中的「复制」可将小红书爆款钩子直接发帖或回复客户`;

  const grid = $("#template-grid");
  if (!list.length) {
    grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;"><div class="empty-title">没找到匹配模板</div><p>换个关键词试试，或点右上角「+ 新建模板」快速添加。</p></div>`;
    return;
  }

  grid.innerHTML = list
    .map((t) => {
      const estCny = (t.est_cost_usd * 7.25).toFixed(2);
      const margin = t.suggested_price_cny > 0 ? Math.round(((t.suggested_price_cny - Number(estCny)) / t.suggested_price_cny) * 100) : 0;
      const isHero = t.difficulty === "高定爆款";
      return `
      <div class="tpl-card">
        <div class="tpl-swatch" style="background:linear-gradient(135deg, ${esc(t.accent_from)}, ${esc(t.accent_to)})">
          <div class="tpl-swatch-top">
            <span class="tpl-code">${esc(t.code)}</span>
            <div class="tpl-badges">
              <span class="tpl-diff ${isHero ? "hero" : ""}">${esc(t.difficulty || "进阶特效")}</span>
              <span class="tpl-cat">${esc(t.subcategory_label || t.category_label)}</span>
            </div>
          </div>
          <div class="tpl-swatch-title">${esc(t.name)}</div>
        </div>
        <div class="tpl-body">
          <p class="tpl-desc">${esc(t.description)}</p>
          ${t.viral_hook ? `<div class="hook-box"><span>🔥 ${esc(t.viral_hook)}</span><button class="hook-copy" data-copy-hook="${esc(t.viral_hook)}">复制</button></div>` : ""}
          ${(t.vfx_elements || []).length ? `<div class="vfx-row">${t.vfx_elements.map((v) => `<span class="vfx-chip">✦ ${esc(v)}</span>`).join("")}</div>` : ""}
          <div class="tag-row">${(t.tags || []).map((tg) => `<span class="tag">${esc(tg)}</span>`).join("")}</div>
          <div class="ref-note">📎 ${esc(t.ref_guide || "无需参考图，单图直出")}</div>
          <div class="tpl-econ">
            <span>默认：${esc(state.providerLabels[t.default_provider] || t.default_provider)}</span>
            <span>成本≈¥${estCny} / 建议¥${t.suggested_price_cny} (${margin}%)</span>
          </div>
          <div class="tpl-actions">
            <button class="btn btn-sm btn-primary" style="flex:1" data-use-tpl="${esc(t.id)}">开单</button>
            <button class="btn btn-sm" data-direct="${esc(t.id)}">自由创作</button>
            <button class="btn btn-sm" data-open-wf="${esc(t.workflow_ref || "")}">节点</button>
            <button class="btn btn-sm" data-edit-tpl="${esc(t.id)}">YAML</button>
          </div>
        </div>
      </div>`;
    })
    .join("");

  $$("[data-use-tpl]", grid).forEach((btn) => {
    btn.addEventListener("click", () => showNewOrderModal(btn.dataset.useTpl));
  });
  $$("[data-direct]", grid).forEach(btn => btn.onclick=()=>{
    switchView("director");
    window.dispatchEvent(new CustomEvent("director-template",{detail:btn.dataset.direct}));
  });
  $$("[data-edit-tpl]", grid).forEach((btn) => {
    btn.addEventListener("click", () => showTemplateEditor(btn.dataset.editTpl));
  });
  $$("[data-open-wf]", grid).forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (btn.dataset.openWf) state.activeWorkflowId = btn.dataset.openWf;
      switchView("workflows");
    });
  });
  $$("[data-copy-hook]", grid).forEach((btn) => {
    btn.addEventListener("click", () => copyText(btn.dataset.copyHook, "已复制小红书爆款钩子文案"));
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
      <div class="muted" style="font-size:12px;">支持大类/小类、爆款钩子、特效标签、参考图说明与 RunningHub 节点绑定，保存即时生效。</div>
      <textarea class="yaml-editor" id="m-yaml">${esc(content)}</textarea>
    `,
    footerButtons,
  });
}

// ---------- 工作流管线 (可视化 ComfyUI 节点图 + 导入/绑定) ----------
async function loadWorkflows() {
  const data = await api("/api/workflows");
  state.workflows = data.items || [];
  $("#nav-wf-count").textContent = state.workflows.length;
  if (!state.activeWorkflowId && state.workflows.length) {
    state.activeWorkflowId = state.workflows[0].id;
  } else if (state.activeWorkflowId && !state.workflows.some((w) => w.id === state.activeWorkflowId)) {
    state.activeWorkflowId = state.workflows[0]?.id || null;
  }
  renderWorkflowsView();
}

function renderWorkflowsView() {
  const listEl = $("#wf-list-panel");
  const detailEl = $("#wf-detail-panel");
  if (!state.workflows.length) {
    listEl.innerHTML = `<div class="muted" style="padding:14px;">暂无工作流 JSON，请点击右上角导入。</div>`;
    detailEl.innerHTML = "";
    return;
  }

  listEl.innerHTML = state.workflows
    .map(
      (wf) => `
      <div class="wf-card ${wf.id === state.activeWorkflowId ? "active" : ""}" data-wf-id="${esc(wf.id)}">
        <div class="wf-card-title">${esc(wf.name)}</div>
        <div class="muted" style="font-size:11.5px;margin-top:3px;">${esc(wf.category)}</div>
        <div class="wf-card-meta">
          <span>${wf.node_count} 节点 · ${wf.edge_count} 连线</span>
          <span>关联 ${wf.linked_templates_count || 0} 套模板</span>
        </div>
      </div>`
    )
    .join("");
  $$(".wf-card", listEl).forEach((el) => {
    el.addEventListener("click", () => {
      state.activeWorkflowId = el.dataset.wfId;
      renderWorkflowsView();
    });
  });

  const wf = state.workflows.find((w) => w.id === state.activeWorkflowId) || state.workflows[0];
  if (!wf) return;
  const controlled = wf.engine === "RunningHub API";

  // Group nodes by topological column level for clean left-to-right ComfyUI graph layout
  const colsMap = new Map();
  for (const n of wf.nodes) {
    const lv = n.level || 0;
    if (!colsMap.has(lv)) colsMap.set(lv, []);
    colsMap.get(lv).push(n);
  }
  const levels = Array.from(colsMap.keys()).sort((a, b) => a - b);
  const colsHtml = levels
    .map((lv) => {
      const nodesHtml = colsMap
        .get(lv)
        .map((n) => {
          const paramPairs = Object.entries(n.params || {})
            .filter(([k]) => k !== "upload")
            .slice(0, 3)
            .map(([k, v]) => `<div><strong>${esc(k)}</strong>: ${esc(String(v).slice(0, 28))}</div>`)
            .join("");
          return `
            <div class="wf-node role-${esc(n.role)}" data-node-id="${esc(n.id)}">
              <div class="wf-node-head">
                <span>${esc(n.title)}</span>
                <span class="wf-node-id">#${esc(n.id)}</span>
              </div>
              <div class="wf-node-body">
                <div class="wf-node-cls">${esc(n.class_type)}</div>
                ${paramPairs}
              </div>
            </div>`;
        })
        .join("");
      return `<div class="wf-col">${nodesHtml}</div>`;
    })
    .join("");

  const bindingsRows = (wf.auto_bindings || [])
    .map(
      (b) => `<tr><td><code>#${esc(b.node_id)}</code></td><td><code>${esc(b.field_name)}</code></td><td><code>${esc(b.source)}</code></td></tr>`
    )
    .join("");

  const tplOptions = buildGroupedTemplateOptions(state.templates.find((t) => t.workflow_ref === wf.id)?.id || "");

  detailEl.innerHTML = `
    <div class="wf-hero">
      <div style="flex:1;min-width:260px;">
        <h2>${esc(wf.name)}</h2>
        <div class="muted" style="font-size:12.5px;">${esc(wf.summary)}</div>
        <div class="tag-row" style="margin-top:8px;">
          ${(wf.required_nodes || []).map((rn) => `<span class="vfx-chip">节点包: ${esc(rn)}</span>`).join("")}
        </div>
      </div>
      <div class="header-actions">
        <a class="btn btn-sm" href="/api/workflows/${esc(wf.id)}/download" download>↓ 下载 ComfyUI JSON</a>
        ${wf.builtin ? "" : `<button class="btn btn-sm btn-danger" id="btn-del-wf">删除</button>`}
      </div>
    </div>

    <div class="wf-runtime-note">
      ${controlled ? '<button class="btn btn-primary" id="wf-open-control">调整并复用</button> 使用云端节点图时请保留节点 ID，在自由创作的高级设置中绑定对应的 RunningHub ID。' : '节点图仅供查看和下载。请在云端核对模型与节点，并绑定工作流 ID。'}
    </div>

    <div class="wf-graph-shell">
      <div class="wf-canvas" id="wf-canvas">
        <svg class="wf-edges-svg" id="wf-edges-svg"></svg>
        ${colsHtml}
      </div>
    </div>

    <div class="wf-bottom-grid" ${controlled ? 'style="display:none"' : ''}>
      <div class="card">
        <h3>自动识别的 RunningHub 节点注入表</h3>
        <table class="bind-table">
          <thead><tr><th>节点 ID</th><th>字段</th><th>动态注入源</th></tr></thead>
          <tbody>${bindingsRows || `<tr><td colspan="3" class="muted">未识别到 LoadImage/Prompt/Seed 节点</td></tr>`}</tbody>
        </table>
        <div class="muted" style="font-size:11.5px;margin-top:10px;">
          已关联模板（${wf.linked_templates_count || 0} 套）：${esc((wf.linked_template_codes || []).join(" · "))}${wf.linked_templates_count > 8 ? " 等" : ""}
        </div>
      </div>

      <div class="card">
        <h3>一键绑定到模板（切 RunningHub 云端真跑）</h3>
        <div class="settings-stack">
          <div class="field">
            <label>选择目标模板</label>
            <select id="wf-bind-tpl">${tplOptions}</select>
          </div>
          <div class="field">
            <label>RunningHub Workflow ID</label>
            <input id="wf-bind-rhid" placeholder="例如：1904136902449209346" />
          </div>
          <label style="display:flex;align-items:center;gap:7px;font-size:12px;color:var(--muted);cursor:pointer;">
            <input type="checkbox" id="wf-bind-default" checked /> 同时把该模板默认引擎切为 <code>runninghub</code>
          </label>
          <button class="btn btn-primary btn-sm" id="btn-bind-wf">保存绑定到模板 YAML</button>
        </div>
      </div>
    </div>
  `;

  // Draw smooth bezier wires between connected nodes
  requestAnimationFrame(() => drawWorkflowEdges(wf.edges || []));
  $("#wf-open-control")?.addEventListener("click", () => {
    switchView("director");
    window.dispatchEvent(new CustomEvent("director-select",{detail:wf.id}));
  });

  $("#btn-del-wf")?.addEventListener("click", async () => {
    if (!confirm(`确定删除工作流 ${wf.id} 吗？`)) return;
    await api(`/api/workflows/${wf.id}`, { method: "DELETE" });
    state.activeWorkflowId = null;
    await loadWorkflows();
    toast("工作流已删除");
  });

  $("#btn-bind-wf")?.addEventListener("click", async () => {
    const tid = $("#wf-bind-tpl").value;
    const rhId = $("#wf-bind-rhid").value.trim();
    if (!tid) return toast("请选择目标模板", "err");
    await api(`/api/templates/${tid}/bind-workflow`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        workflow_ref: wf.id,
        runninghub_workflow_id: rhId,
        bindings: wf.auto_bindings || [],
        set_as_default_provider: $("#wf-bind-default").checked,
      }),
    });
    await Promise.all([loadTemplates(), loadWorkflows()]);
    toast(`已将工作流绑定到模板 ${tid}`);
  });
}

function drawWorkflowEdges(edges) {
  const canvas = $("#wf-canvas");
  const svg = $("#wf-edges-svg");
  if (!canvas || !svg) return;
  const cRect = canvas.getBoundingClientRect();
  svg.setAttribute("viewBox", `0 0 ${canvas.scrollWidth} ${canvas.scrollHeight}`);
  const paths = [];
  for (const e of edges) {
    const fromEl = canvas.querySelector(`[data-node-id="${CSS.escape(e.from)}"]`);
    const toEl = canvas.querySelector(`[data-node-id="${CSS.escape(e.to)}"]`);
    if (!fromEl || !toEl) continue;
    const f = fromEl.getBoundingClientRect();
    const t = toEl.getBoundingClientRect();
    const x1 = f.right - cRect.left;
    const y1 = f.top + f.height / 2 - cRect.top;
    const x2 = t.left - cRect.left;
    const y2 = t.top + t.height / 2 - cRect.top;
    const dx = Math.max(28, Math.abs(x2 - x1) * 0.5);
    paths.push(
      `<path d="M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}" fill="none" stroke="rgba(120,165,245,0.52)" stroke-width="2" />`
    );
  }
  svg.innerHTML = paths.join("");
}

function showImportWorkflowModal() {
  openModal({
    title: "导入 ComfyUI / RunningHub 工作流 (API JSON)",
    wide: true,
    bodyHtml: `
      <div class="muted" style="font-size:12px;">
        请在 ComfyUI / RunningHub 中选择 <strong>Save (API Format)</strong> 导出 JSON，上传文件或直接粘贴到下方。系统会自动解析节点连线并识别 <code>LoadImage</code> / <code>CLIPTextEncode</code> / <code>KSampler(seed)</code>。
      </div>
      <div class="modal-grid-2">
        <div class="field">
          <label>工作流 ID（英文/数字/下划线）*</label>
          <input id="m-wf-id" placeholder="例如：my_rh_cosplay_v1" />
        </div>
        <div class="field">
          <label>选择本地 .json 文件（可选）</label>
          <input id="m-wf-file" type="file" accept=".json" />
        </div>
      </div>
      <textarea class="yaml-editor" id="m-wf-json" placeholder='{"10": {"class_type": "LoadImage", "inputs": {"image": "input.png"}}}'></textarea>
    `,
    footerButtons: [
      { label: "取消", onClick: closeModal },
      {
        label: "解析并导入工作流",
        cls: "btn-primary",
        onClick: async () => {
          const id = $("#m-wf-id").value.trim();
          const raw_json = $("#m-wf-json").value.trim();
          if (!id || !raw_json) return toast("请填写工作流 ID 并提供 API JSON 内容", "err");
          try {
            const res = await api("/api/workflows/import", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ id, raw_json }),
            });
            state.activeWorkflowId = res.workflow.id;
            closeModal();
            switchView("workflows");
            await loadWorkflows();
            toast(`已导入 ${res.workflow.node_count} 个节点，自动识别 ${res.workflow.auto_bindings.length} 个绑定`);
          } catch (err) {
            toast(err.message, "err");
          }
        },
      },
    ],
  });
  $("#m-wf-file").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    $("#m-wf-json").value = await file.text();
    if (!$("#m-wf-id").value.trim()) {
      $("#m-wf-id").value = file.name.replace(/\.json$/i, "").replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 48);
    }
  });
}

// ---------- 多引擎 PK 赛马 / 小红书宣发包 / 客户档案 / 智能报价器 ----------
function showPkModal(groupId) {
  const g = state.activeOrder?.groups?.find((x) => x.id === groupId);
  if (!g || !g.items.length) return toast("请先在该分组上传至少 1 张原图", "err");
  const list = ["mock", "openai_gpt", "flux_fal", "seedream", "runninghub"];
  openModal({
    title: `⚔ 多引擎 PK 赛马：${g.name}`,
    bodyHtml: `
      <div class="muted" style="font-size:12px;">
        勾选 2–4 个引擎，系统将使用<strong>相同 seed 与完整 Prompt</strong>同时把本组 ${g.items.length} 张原图并发提交给各引擎，跑完直接滑块对比选冠军！
      </div>
      <div class="pk-checks">
        ${list
          .map((pid) => {
            const pObj = state.providers.find((p) => p.id === pid);
            const ok = pObj?.configured;
            return `<label class="pk-check"><input type="checkbox" name="pk-prov" value="${pid}" ${ok ? "checked" : ""} /><span>${esc(state.providerLabels[pid] || pid)}</span><span class="dot ${ok ? "ok" : ""}"></span></label>`;
          })
          .join("")}
      </div>
      <div class="field">
        <label>统一清晰度档位（省钱推荐先选 low 或 medium 赛马）</label>
        <select id="pk-quality">
          <option value="low">low（极省试构图）</option>
          <option value="medium" selected>medium（平衡对比）</option>
          <option value="high">high（直出终稿）</option>
        </select>
      </div>
    `,
    footerButtons: [
      { label: "取消", onClick: closeModal },
      {
        label: "🚀 开始多引擎 PK",
        cls: "btn-primary",
        onClick: async () => {
          const chosen = $$('input[name="pk-prov"]:checked').map((i) => i.value);
          if (!chosen.length) return toast("请至少勾选 1 个引擎", "err");
          const res = await api(`/api/orders/${state.activeOrderId}/pk`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              group_id: groupId,
              providers: chosen,
              quality: $("#pk-quality").value,
            }),
          });
          closeModal();
          toast(`已并发发起 ${res.enqueued} 个赛马任务`);
          await Promise.all([loadDashboard(), loadOrders(), refreshActiveOrder()]);
        },
      },
    ],
  });
}

async function showXhsKitModal() {
  const kit = await api(`/api/orders/${state.activeOrderId}/xhs-kit`);
  const coverHtml = kit.sample_cover_url
    ? `<img class="xhs-cover-preview" src="${esc(kit.sample_cover_url)}" alt="3:4小红书封面" />`
    : `<div class="empty-state" style="padding:20px;border:1px dashed var(--border-strong);border-radius:8px;">先跑出至少 1 张成片，这里会自动预览 1080×1440 的 3:4 对比封面</div>`;
  openModal({
    title: "📣 小红书爆款宣发包",
    wide: true,
    bodyHtml: `
      <div class="xhs-kit-grid">
        <div>${coverHtml}</div>
        <div class="settings-stack">
          <div class="field"><label>5 条备选标题 + 正文 + 标签 + 置顶引导</label><textarea class="yaml-editor" id="m-xhs-text" style="min-height:310px;font-family:inherit;">${esc(kit.full_text)}</textarea></div>
        </div>
      </div>
    `,
    footerButtons: [
      { label: "关闭", onClick: closeModal },
      { label: "复制全部文案", onClick: () => copyText($("#m-xhs-text").value, "小红书发布文案已复制") },
      {
        label: "↓ 下载完整宣发包 ZIP",
        cls: "btn-primary",
        onClick: async () => {
          try {
            const resp = await api(`/api/orders/${state.activeOrderId}/export`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ mode: "xhs_kit", include_manifest: true }),
            });
            const blob = await resp.blob();
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `${state.activeOrder.name}_小红书宣发包.zip`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
            toast("宣发包 ZIP 已开始下载");
          } catch (err) {
            toast(err.message, "err");
          }
        },
      },
    ],
  });
}

async function loadProfiles() {
  const data = await api("/api/profiles");
  state.profiles = data.items || [];
  renderProfiles();
}

function renderProfiles() {
  const grid = $("#profile-grid");
  if (!grid) return;
  if (!state.profiles.length) {
    grid.innerHTML = `<div class="muted" style="grid-column:1/-1;padding:10px 0;">暂无档案。新建一份老客户 / 高频 COS 角色 / 品牌方档案后，开单可 1 秒自动锁死五官特征、专属水印和折扣！</div>`;
    return;
  }
  const kindMap = { cos_char: "COS角色", brand: "电商品牌", client: "个人客户" };
  grid.innerHTML = state.profiles
    .map(
      (p) => `
      <div class="profile-card">
        <div class="profile-card-head">
          <strong>${esc(p.name)}</strong>
          <span class="tpl-pill">${esc(kindMap[p.kind] || p.kind)}</span>
        </div>
        <div class="muted" style="font-size:11.5px;">${esc(p.preserve_notes || "未设置保留项")}</div>
        <div class="muted" style="font-size:11px;">水印：${esc(p.watermark_text || "默认")} · 折扣：${Math.round((p.discount_rate || 1) * 100)}%</div>
        <div class="tpl-actions" style="margin-top:6px;">
          <button class="btn btn-sm btn-primary" style="flex:1" data-use-prof="${esc(p.id)}">用此档案开单</button>
          <button class="btn btn-sm" data-edit-prof="${esc(p.id)}">编辑</button>
          <button class="btn btn-sm btn-danger" data-del-prof="${esc(p.id)}">删</button>
        </div>
      </div>`
    )
    .join("");
  $$("[data-use-prof]", grid).forEach((b) => b.addEventListener("click", () => showNewOrderModal(null, b.dataset.useProf)));
  $$("[data-edit-prof]", grid).forEach((b) => b.addEventListener("click", () => showProfileModal(b.dataset.editProf)));
  $$("[data-del-prof]", grid).forEach((b) =>
    b.addEventListener("click", async () => {
      if (!confirm("确定删除此档案吗？")) return;
      await api(`/api/profiles/${b.dataset.delProf}`, { method: "DELETE" });
      await loadProfiles();
      toast("档案已删除");
    })
  );
}

function showProfileModal(profileId) {
  const p = profileId ? state.profiles.find((x) => x.id === profileId) : null;
  const tplOpts = `<option value="">不预设</option>` + buildGroupedTemplateOptions(p?.preferred_template_id || "");
  const provOpts = ["", "mock", "openai_gpt", "flux_fal", "seedream", "runninghub"]
    .map((k) => `<option value="${k}" ${(p?.preferred_provider || "") === k ? "selected" : ""}>${k ? esc(state.providerLabels[k]) : "跟随全局"}</option>`)
    .join("");
  openModal({
    title: p ? `编辑档案：${p.name}` : "新建客户 / 角色 / 品牌档案",
    wide: true,
    bodyHtml: `
      <div class="modal-grid-2">
        <div class="field"><label>档案名称 *</label><input id="pf-name" value="${esc(p?.name || "")}" placeholder="如：@桃桃子_芙宁娜 / XX护肤品" /></div>
        <div class="field"><label>类型</label><select id="pf-kind"><option value="cos_char" ${p?.kind === "cos_char" ? "selected" : ""}>COS 角色</option><option value="brand" ${p?.kind === "brand" ? "selected" : ""}>电商品牌</option><option value="client" ${p?.kind === "client" ? "selected" : ""}>个人客户</option></select></div>
        <div class="field"><label>常用预设模板</label><select id="pf-tpl">${tplOpts}</select></div>
        <div class="field"><label>偏好引擎</label><select id="pf-prov">${provOpts}</select></div>
        <div class="field"><label>专属预览水印文字</label><input id="pf-wm" value="${esc(p?.watermark_text || "")}" placeholder="如：仅供 @桃桃子 验收" /></div>
        <div class="field"><label>老客户报价系数 (1.0=原价, 0.85=85折)</label><input id="pf-disc" type="number" step="0.05" min="0.5" max="1.5" value="${p?.discount_rate ?? 1.0}" /></div>
      </div>
      <div class="field"><label>固定必须保留特征（右眼泪痣/美瞳花纹/瓶身Logo等）</label><input id="pf-preserve" value="${esc(p?.preserve_notes || "")}" placeholder="每次开单自动写入 Prompt" /></div>
      <div class="field"><label>固定额外风格偏好</label><input id="pf-extra" value="${esc(p?.extra_prompt || "")}" placeholder="如：偏冷白通透、低饱和高级灰" /></div>
      <div class="field"><label>备注</label><textarea id="pf-notes" rows="2">${esc(p?.notes || "")}</textarea></div>
    `,
    footerButtons: [
      { label: "取消", onClick: closeModal },
      {
        label: "保存档案",
        cls: "btn-primary",
        onClick: async () => {
          const payload = {
            name: $("#pf-name").value.trim(),
            kind: $("#pf-kind").value,
            preferred_template_id: $("#pf-tpl").value,
            preferred_provider: $("#pf-prov").value,
            watermark_text: $("#pf-wm").value.trim(),
            discount_rate: Number($("#pf-disc").value || 1.0),
            preserve_notes: $("#pf-preserve").value.trim(),
            extra_prompt: $("#pf-extra").value.trim(),
            notes: $("#pf-notes").value.trim(),
          };
          if (!payload.name) return toast("请输入档案名称", "err");
          if (p) {
            await api(`/api/profiles/${p.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
          } else {
            await api("/api/profiles", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
          }
          closeModal();
          await loadProfiles();
          toast("档案已保存");
        },
      },
    ],
  });
}

function populateCalcTemplates() {
  const sel = $("#calc-tpl");
  if (!sel || sel.options.length > 0) return;
  sel.innerHTML = buildGroupedTemplateOptions(state.templates[0]?.id || "");
}

async function runPricingCalc() {
  const sel = $("#calc-tpl");
  if (!sel || !sel.value) return;
  const res = await api("/api/pricing/estimate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      template_id: sel.value,
      image_count: Number($("#calc-count").value || 6),
      quality: $("#calc-quality").value,
      variants: Number($("#calc-variants").value || 2),
      retry_factor: Number($("#calc-retry").value || 1.25),
      rush_multiplier: Number($("#calc-rush").value || 1.0),
      discount_rate: Number($("#calc-discount").value || 1.0),
    }),
  });
  $("#calc-result").innerHTML = `
    <div class="calc-kpis">
      <div class="kpi-box"><div class="kpi-label">预计硬成本 (含重试)</div><div class="kpi-value text-amber">¥${res.hard_cost_cny.toFixed(2)}</div></div>
      <div class="kpi-box"><div class="kpi-label">保本底价</div><div class="kpi-value">¥${res.break_even_cny.toFixed(2)}</div></div>
      <div class="kpi-box"><div class="kpi-label">建议对外报价</div><div class="kpi-value text-green">¥${Number(res.recommended_quote_cny).toFixed(1).replace(/\.0$/, "")}</div></div>
      <div class="kpi-box"><div class="kpi-label">预计净毛利</div><div class="kpi-value text-green">¥${Number(res.profit_cny).toFixed(1).replace(/\.0$/, "")} (${res.margin_pct}%)</div></div>
    </div>
    <pre class="calc-quote-pre" id="calc-quote-pre">${esc(res.quote_message)}</pre>
    <button class="btn btn-sm" id="btn-copy-quote">📋 一键复制报价话术发客户</button>
  `;
  $("#btn-copy-quote").addEventListener("click", () => copyText($("#calc-quote-pre").textContent, "已复制报价话术"));
}

// ---------- 设置页（按引擎卡片独立排布，零错位） ----------
function renderSettingField(item, providerLabels) {
  if (item.key === "default_provider") {
    const opts = Object.entries(providerLabels)
      .map(([k, lbl]) => `<option value="${k}" ${item.value === k ? "selected" : ""}>${esc(lbl)}</option>`)
      .join("");
    return `<div class="field"><label>${esc(item.label)}</label><select data-skey="${item.key}">${opts}</select></div>`;
  }
  if (item.key === "enable_vision_qa") {
    const checked = ["true", "1", "yes"].includes(String(item.value || "").toLowerCase());
    return `
      <div class="field">
        <label>${esc(item.label)}</label>
        <label class="switch-row">
          <span class="switch">
            <input type="checkbox" data-skey="${item.key}" ${checked ? "checked" : ""} />
            <span class="switch-slider"></span>
          </span>
          <span class="muted" style="font-size:12px;">${checked ? "已开启（需配置 OpenAI Key）" : "已关闭（默认本地 CPU 质检）"}</span>
        </label>
      </div>`;
  }
  const placeholder = item.secret && item.configured ? `已配置 (${item.value})，留空不修改` : item.secret ? "粘贴你的 API Key" : "";
  const val = item.secret ? "" : item.value;
  return `
    <div class="field">
      <label>${esc(item.label)}${item.secret && item.configured ? ` <span class="text-green">● 已保存</span>` : ""}</label>
      <input type="${item.secret ? "password" : "text"}" data-skey="${item.key}" value="${esc(val)}" placeholder="${esc(placeholder)}" autocomplete="off" />
    </div>`;
}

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

  const byKey = Object.fromEntries(data.items.map((x) => [x.key, x]));
  const sections = [
    {
      title: "全局调度与交付",
      full: true,
      grid: true,
      keys: ["default_provider", "max_concurrency", "usd_to_cny", "watermark_text", "enable_vision_qa", "vision_qa_model"],
    },
    {
      title: "OpenAI GPT Image（COS大特效 / 多图融合首选）",
      keys: ["openai_api_key", "openai_base_url", "openai_image_model", "openai_flat_cost_cny"],
    },
    {
      title: "FLUX Edit · fal.ai（写实毛孔 / 胶片 / 高定首选）",
      keys: ["fal_key", "fal_queue_base_url", "fal_flux_endpoint"],
    },
    {
      title: "Seedream · 火山方舟/Ark（电商 / 批量跑量）",
      keys: ["ark_api_key", "ark_base_url", "seedream_model"],
    },
    {
      title: "RunningHub · 云端 ComfyUI 工作流（锁脸 / Logo 回贴）",
      keys: ["runninghub_api_key", "runninghub_base_url", "runninghub_default_workflow_id"],
    },
  ];

  $("#settings-form").innerHTML = sections
    .map((sec) => {
      const fieldsHtml = sec.keys
        .filter((k) => byKey[k])
        .map((k) => renderSettingField(byKey[k], data.provider_labels))
        .join("");
      return `
        <div class="card settings-group-card ${sec.full ? "full" : ""}">
          <h3>${esc(sec.title)}</h3>
          <div class="${sec.grid ? "settings-grid-inner" : "settings-stack"}">${fieldsHtml}</div>
        </div>`;
    })
    .join("");

  const qaToggle = $('#settings-form [data-skey="enable_vision_qa"]');
  if (qaToggle) {
    qaToggle.addEventListener("change", () => {
      const hint = qaToggle.closest(".switch-row")?.querySelector(".muted");
      if (hint) hint.textContent = qaToggle.checked ? "已开启（需配置 OpenAI Key）" : "已关闭（默认本地 CPU 质检）";
    });
  }
}

async function saveSettings() {
  const values = {};
  $$("#settings-form [data-skey]").forEach((el) => {
    const key = el.dataset.skey;
    if (el.type === "checkbox") {
      values[key] = el.checked ? "true" : "false";
      return;
    }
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

// ---------- 灯箱 ----------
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
  $("#lb-retry").hidden=found.job.id.startsWith("art_");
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

window.addEventListener("studio-order", async e => {
  switchView("orders");
  await loadOrders();
  await selectOrder(e.detail);
  await loadDashboard();
});
