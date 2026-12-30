// Interactive ComfyUI / RunningHub Blueprint Node Editor
// Supports per-template focused context & parameter overrides, cloning dedicated blueprints
// per template, clicking nodes to edit parameters/wires/dynamic bindings, raw JSON editing,
// previewing exact RunningHub nodeInfoList, and syncing updated bindings to linked templates.

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const BIND_SOURCES = [
  ['', '不自动注入（仅留存蓝图）'],
  ['literal', '固定值下发 (literal)'],
  ['input_image', '原图 (input_image)'],
  ['ref_image', '参考图 (ref_image)'],
  ['prompt', '正向提示词 (prompt)'],
  ['negative_prompt', '负向提示词 (negative_prompt)'],
  ['seed', '随机种子 (seed)'],
  ['aspect_ratio', '画幅比例 (aspect_ratio)'],
];

const NODE_PRESETS = [
  { label: 'LoadImage (加载图片)', class_type: 'LoadImage', title: '加载原图/参考图', inputs: { image: 'input.png', upload: 'image' } },
  { label: 'CLIPTextEncode (提示词)', class_type: 'CLIPTextEncode', title: '提示词编码', inputs: { text: '' } },
  { label: 'KSampler (采样器)', class_type: 'KSampler', title: 'KSampler 采样', inputs: { seed: 42, steps: 24, cfg: 3.5, sampler_name: 'euler', scheduler: 'simple', denoise: 0.45 } },
  { label: 'ImageUpscale (放大)', class_type: 'ImageUpscaleWithModel', title: '高清放大', inputs: { scale_by: 2.0 } },
  { label: 'ICLight (重打光)', class_type: 'ICLightApply', title: 'IC-Light 物理重打光', inputs: { strength: 0.75 } },
  { label: 'LayerStyle (融合回贴)', class_type: 'LayerUtility: ImageBlendAdvance', title: '五官/Logo 融合回贴', inputs: { opacity: 100, blend_mode: 'normal' } },
  { label: 'SaveImage (保存成片)', class_type: 'SaveImage', title: '保存输出图片', inputs: { filename_prefix: 'retouch_out' } },
];

function isLinkVal(v) {
  return Array.isArray(v) && v.length === 2 && (typeof v[0] === 'string' || typeof v[0] === 'number') && typeof v[1] === 'number';
}

function coerceParam(rawStr, oldVal) {
  if (typeof oldVal === 'boolean') return rawStr === 'true';
  if (typeof oldVal === 'number') {
    const num = Number(rawStr);
    return Number.isFinite(num) ? num : oldVal;
  }
  if (oldVal !== null && typeof oldVal === 'object') {
    try { return JSON.parse(rawStr); } catch { return oldVal; }
  }
  return rawStr;
}

function parseLevels(rawJson) {
  const nodes = [];
  const edges = [];
  for (const [id, payload] of Object.entries(rawJson || {})) {
    if (!payload || typeof payload !== 'object' || !payload.class_type) continue;
    const cls = String(payload.class_type);
    const title = String(payload._meta?.title || cls);
    const low = cls.toLowerCase();
    let role = 'core';
    if (low.includes('loadimage')) role = 'input';
    else if (low.includes('saveimage') || low.includes('preview')) role = 'output';
    else if (/mask|rmbg|seg|depth|blend|layer|perspective/.test(low)) role = 'mask';
    else if (/iclight|relight|upscale|supir|seedvr|detail|fur|whitebalance/.test(low)) role = 'vfx';
    else if (/cliptext|prompt/.test(low)) role = 'prompt';

    const params = {};
    const links = {};
    for (const [k, v] of Object.entries(payload.inputs || {})) {
      if (isLinkVal(v)) {
        links[k] = [String(v[0]), Number(v[1])];
        edges.push({ from: String(v[0]), to: String(id), label: k });
      } else {
        params[k] = v;
      }
    }
    nodes.push({ id: String(id), class_type: cls, title, role, params, links, level: 0 });
  }
  const byId = Object.fromEntries(nodes.map(n => [n.id, n]));
  const incoming = Object.fromEntries(nodes.map(n => [n.id, []]));
  for (const e of edges) {
    if (byId[e.from] && byId[e.to]) incoming[e.to].push(e.from);
  }
  for (let i = 0; i < nodes.length + 1; i++) {
    let changed = false;
    for (const n of nodes) {
      for (const p of incoming[n.id]) {
        if ((byId[p].level + 1) > n.level) {
          n.level = byId[p].level + 1;
          changed = true;
        }
      }
    }
    if (!changed) break;
  }
  nodes.sort((a, b) => (a.level - b.level) || (Number(a.id) || 999) - (Number(b.id) || 999) || a.id.localeCompare(b.id));
  return { nodes, edges };
}

function drawEdges(container, edges, selectedNodeId) {
  const canvas = container.querySelector('#wf-canvas');
  const svg = container.querySelector('#wf-edges-svg');
  if (!canvas || !svg) return;
  const cRect = canvas.getBoundingClientRect();
  svg.setAttribute('viewBox', `0 0 ${canvas.scrollWidth} ${canvas.scrollHeight}`);
  svg.innerHTML = (edges || []).map(e => {
    const fromEl = canvas.querySelector(`[data-node-id="${CSS.escape(e.from)}"]`);
    const toEl = canvas.querySelector(`[data-node-id="${CSS.escape(e.to)}"]`);
    if (!fromEl || !toEl) return '';
    const f = fromEl.getBoundingClientRect();
    const t = toEl.getBoundingClientRect();
    const x1 = f.right - cRect.left;
    const y1 = f.top + f.height / 2 - cRect.top;
    const x2 = t.left - cRect.left;
    const y2 = t.top + t.height / 2 - cRect.top;
    const dx = Math.max(28, Math.abs(x2 - x1) * 0.5);
    const active = selectedNodeId && (e.from === selectedNodeId || e.to === selectedNodeId);
    const stroke = active ? 'rgba(96, 165, 250, 0.96)' : 'rgba(120, 165, 245, 0.44)';
    const sw = active ? 2.8 : 2;
    return `<path d="M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}" fill="none" stroke="${stroke}" stroke-width="${sw}" />`;
  }).join('');
}

function findSampler(rawJson) {
  for (const [id, n] of Object.entries(rawJson || {})) {
    if (String(n?.class_type || '').toLowerCase().includes('ksampler')) {
      return { id, inputs: n.inputs || {} };
    }
  }
  return null;
}

export async function mountWorkflowEditor(detailEl, wfSummary, ctx) {
  const { api, toast, reloadAll, buildTemplateOptions, openModal, closeModal, switchToDirectorPipeline, focusedTemplateId, templates = [], setFocusedTemplateId } = ctx;
  const data = await api(`/api/workflows/${encodeURIComponent(wfSummary.id)}`);
  const wf = data.workflow;
  const controlled = !!wf.protected_graph;
  const editable = !!wf.editable;

  let draftJson = structuredClone(wf.raw_json || {});
  let draftBindings = structuredClone(wf.effective_bindings || []);
  let selectedNodeId = Object.keys(draftJson)[0] || null;
  let dirty = false;

  const focusedTpl = focusedTemplateId ? templates.find(t => t.id === focusedTemplateId) : null;
  const linkedTemplates = templates.filter(t => t.workflow_ref === wf.id);

  const getBinding = (nid, fname) => draftBindings.find(b => String(b.node_id) === String(nid) && b.field_name === fname);
  const setBinding = (nid, fname, source, literalValue) => {
    draftBindings = draftBindings.filter(b => !(String(b.node_id) === String(nid) && b.field_name === fname));
    if (source) {
      const item = { node_id: String(nid), field_name: fname, source };
      if (source === 'literal') item.literal_value = literalValue;
      draftBindings.push(item);
    }
    markDirty();
  };

  const syncLiteralBinding = (nid, fname, newVal) => {
    const existing = getBinding(nid, fname);
    if (existing && existing.source === 'literal') existing.literal_value = newVal;
  };

  function markDirty() {
    dirty = true;
    const badge = detailEl.querySelector('#wfe-dirty');
    if (badge) badge.hidden = false;
  }

  function renderFocusedTemplateCard() {
    if (controlled) return '';
    const sampler = findSampler(draftJson);
    const tplChooser = `<select id="wfe-focus-sel" style="max-width:260px;">
      <option value="">不聚焦单个模板（编辑公用蓝图）</option>
      ${(linkedTemplates.length ? linkedTemplates : templates.slice(0, 40)).map(t =>
        `<option value="${esc(t.id)}" ${focusedTpl?.id === t.id ? 'selected' : ''}>${esc(t.code)} · ${esc(t.name)}</option>`
      ).join('')}
    </select>`;

    if (!focusedTpl) {
      return `
        <div class="card" style="margin-bottom:12px;padding:12px 14px;">
          <div class="extra-card-head">
            <span style="font-size:12.5px;color:#cbd5e1;"><strong>模板聚焦模式</strong>：想只改某一个模板的参数（不牵连同组其他 ${linkedTemplates.length} 个模板）？</span>
            ${tplChooser}
          </div>
        </div>`;
    }

    const fin = focusedTpl.finishing || {};
    const rhBindings = focusedTpl.runninghub?.bindings || [];
    const getTplOverride = (field, fallback) => {
      if (!sampler) return fallback;
      const hit = rhBindings.find(b => String(b.node_id) === String(sampler.id) && b.field_name === field && b.source === 'literal');
      return hit ? hit.literal_value : fallback;
    };
    const stepsVal = getTplOverride('steps', sampler?.inputs?.steps ?? 24);
    const cfgVal = getTplOverride('cfg', sampler?.inputs?.cfg ?? 3.5);
    const denoiseVal = getTplOverride('denoise', sampler?.inputs?.denoise ?? 0.42);

    return `
      <div class="card" style="margin-bottom:12px;border-color:rgba(96,165,250,.48);background:linear-gradient(135deg,rgba(37,99,235,.12),rgba(15,23,42,.65));">
        <div class="extra-card-head">
          <div>
            <strong style="font-size:14px;">🎯 当前聚焦模板：<code>${esc(focusedTpl.code)}</code> ${esc(focusedTpl.name)}</strong>
            <div class="muted" style="font-size:11.5px;margin-top:3px;">
              默认引擎 <code>${esc(focusedTpl.default_provider)}</code> · 比例 <code>${esc(focusedTpl.default_aspect_ratio)}</code> · 质量 <code>${esc(focusedTpl.default_quality)}</code>
              · 后处理(对比 ${fin.contrast ?? 1} / 饱和 ${fin.saturation ?? 1} / 颗粒 ${fin.grain ?? 0} / 锐化 ${fin.sharpen ?? 0})
            </div>
          </div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            ${tplChooser}
            <button type="button" class="btn btn-sm btn-primary" id="wfe-clone-for-tpl">✨ 为此模板独立建蓝图</button>
          </div>
        </div>
        <div class="muted" style="font-size:12px;margin:8px 0;line-height:1.5;">
          <strong>该模板专属 Prompt：</strong>${esc(String(focusedTpl.prompt_template || '').slice(0, 160))}${String(focusedTpl.prompt_template || '').length > 160 ? '…' : ''}
        </div>
        ${sampler ? `
          <div class="wfe-tpl-ov-grid">
            <label>专属 Steps<input id="wfe-ov-steps" type="number" min="1" max="80" value="${esc(stepsVal)}" /></label>
            <label>专属 CFG<input id="wfe-ov-cfg" type="number" step="0.1" min="1" max="15" value="${esc(cfgVal)}" /></label>
            <label>专属 Denoise<input id="wfe-ov-denoise" type="number" step="0.01" min="0.05" max="1" value="${esc(denoiseVal)}" /></label>
            <label>RunningHub ID<input id="wfe-ov-rhid" value="${esc(focusedTpl.runninghub?.workflow_id || '')}" placeholder="可选，留空用默认" /></label>
            <button type="button" class="btn btn-sm btn-green" id="wfe-save-tpl-ov" style="align-self:end;">仅保存此模板覆写</button>
          </div>
          <div class="muted" style="font-size:11px;margin-top:6px;">提示：保存后仅写入 <code>${esc(focusedTpl.id)}.yaml</code>，不会影响共享此母版的其他 ${Math.max(0, linkedTemplates.length - 1)} 个模板。</div>
        ` : ''}
      </div>`;
  }

  function render() {
    const { nodes, edges } = parseLevels(draftJson);
    if (selectedNodeId && !draftJson[selectedNodeId]) selectedNodeId = nodes[0]?.id || null;

    const cols = new Map();
    for (const n of nodes) {
      if (!cols.has(n.level)) cols.set(n.level, []);
      cols.get(n.level).push(n);
    }
    const levels = [...cols.keys()].sort((a, b) => a - b);
    const colsHtml = levels.map(lv => `
      <div class="wf-col">
        ${cols.get(lv).map(n => {
          const isSel = n.id === selectedNodeId;
          const boundCount = draftBindings.filter(b => String(b.node_id) === n.id).length;
          const paramPairs = Object.entries(n.params)
            .filter(([k]) => k !== 'upload')
            .slice(0, 3)
            .map(([k, v]) => `<div><strong>${esc(k)}</strong>: ${esc(String(v).slice(0, 26))}</div>`)
            .join('');
          return `
            <div class="wf-node role-${esc(n.role)} ${isSel ? 'selected' : ''}" data-node-id="${esc(n.id)}" role="button" tabindex="0">
              <div class="wf-node-head">
                <span>${esc(n.title)}</span>
                <span class="wf-node-id">#${esc(n.id)}${boundCount ? ` · 绑${boundCount}` : ''}</span>
              </div>
              <div class="wf-node-body">
                <div class="wf-node-cls">${esc(n.class_type)}</div>
                ${paramPairs}
              </div>
            </div>`;
        }).join('')}
      </div>`).join('');

    const tplOptions = buildTemplateOptions(wf.id);
    const bindingsRows = draftBindings.map((b, i) => `
      <tr>
        <td><code>#${esc(b.node_id)}</code></td>
        <td><code>${esc(b.field_name)}</code></td>
        <td><code>${esc(b.source)}</code></td>
        <td>${b.source === 'literal' ? esc(String(b.literal_value ?? '')) : '<span class="muted">运行时动态注入</span>'}</td>
        ${editable ? `<td><button type="button" class="mini-btn bad" data-rm-bind="${i}">移除</button></td>` : ''}
      </tr>`).join('');

    detailEl.innerHTML = `
      <div class="wf-hero">
        <div style="flex:1;min-width:260px;">
          <h2>${esc(wf.name)} <span id="wfe-dirty" class="qa-pill warn" ${dirty ? '' : 'hidden'}>● 未保存改动</span></h2>
          <div class="muted" style="font-size:12.5px;">${esc(wf.summary)}</div>
          <div class="tag-row" style="margin-top:8px;">
            ${(wf.required_nodes || []).map(rn => `<span class="vfx-chip">节点包: ${esc(rn)}</span>`).join('')}
            ${wf.updated_at ? `<span class="tag">上次保存: ${esc(wf.updated_at.slice(5, 19).replace('T', ' '))}</span>` : ''}
          </div>
        </div>
        <div class="header-actions">
          ${editable ? `<button class="btn btn-sm" id="wfe-add-node">＋ 添加节点</button>` : ''}
          ${editable ? `<button class="btn btn-sm btn-primary" id="wfe-save">💾 保存母版改动</button>` : ''}
          <button class="btn btn-sm" id="wfe-duplicate">📋 另存为副本</button>
          <a class="btn btn-sm" href="/api/workflows/${esc(wf.id)}/download" download>↓ 下载 JSON</a>
          ${!wf.builtin ? `<button class="btn btn-sm btn-danger" id="wfe-delete">删除</button>` : ''}
        </div>
      </div>

      ${renderFocusedTemplateCard()}

      <div class="wf-runtime-note">
        ${controlled
          ? `<button class="btn btn-sm btn-primary" id="wf-open-control">打开自由创作可调管线</button> 这是<strong>自由创作内置节点图</strong>（保护不直接覆写）。你可以点「另存为副本」自由增删改节点，或直接去自由创作管线调参执行。`
          : `<strong>真实生效说明：</strong>现在共 <strong>8 套场景母版蓝图</strong>（白棚/人像/胶片/萌宠/电商/美食空间/COS/特效已分离）。点下方节点可改母版；在上方「聚焦模板」可<strong>只覆写单个模板的 steps/cfg/denoise</strong> 或一键克隆专属蓝图！`}
      </div>

      <div class="wf-graph-shell">
        <div class="wf-canvas" id="wf-canvas">
          <svg class="wf-edges-svg" id="wf-edges-svg"></svg>
          ${colsHtml}
        </div>
      </div>

      <div id="wfe-inspector" class="card wfe-inspector"></div>

      <div class="wf-bottom-grid" ${controlled ? 'style="display:none"' : ''}>
        <div class="card">
          <div class="extra-card-head">
            <h3>RunningHub 下发注入规则（${draftBindings.length} 条）</h3>
            <button type="button" class="btn btn-sm" id="wfe-preview-payload">${focusedTpl ? `🔍 预览 ${esc(focusedTpl.code)} 真实参数` : '🔍 预览实际下发参数'}</button>
          </div>
          <div class="se-table-wrap">
            <table class="bind-table" style="margin-top:8px;">
              <thead><tr><th>节点</th><th>字段</th><th>来源</th><th>值</th>${editable ? '<th></th>' : ''}</tr></thead>
              <tbody>${bindingsRows || `<tr><td colspan="${editable ? 5 : 4}" class="muted">暂无注入规则，点击上方节点可在属性面板添加。</td></tr>`}</tbody>
            </table>
          </div>
          <pre id="wfe-payload-out" class="wfe-code" hidden></pre>
          <div class="muted" style="font-size:11.5px;margin-top:10px;">
            已关联模板（${wfSummary.linked_templates_count || 0} 套）：${esc((wfSummary.linked_template_codes || []).join(' · '))}${wfSummary.linked_templates_count > 8 ? ' 等' : ''}
          </div>
        </div>

        <div class="card">
          <h3>绑定 / 同步到模板（切 RunningHub 云端真跑）</h3>
          <div class="settings-stack">
            <div class="field">
              <label>选择目标模板</label>
              <select id="wf-bind-tpl">${tplOptions}</select>
            </div>
            <div class="field">
              <label>RunningHub Workflow ID</label>
              <input id="wf-bind-rhid" value="${esc(focusedTpl?.runninghub?.workflow_id || '')}" placeholder="例如：1904136902449209346" />
            </div>
            <label style="display:flex;align-items:center;gap:7px;font-size:12px;color:var(--muted);cursor:pointer;">
              <input type="checkbox" id="wf-bind-default" checked /> 同时把模板默认引擎切为 <code>runninghub</code>
            </label>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button class="btn btn-primary btn-sm" id="btn-bind-wf">绑定到选中模板</button>
              <button class="btn btn-sm" id="wfe-sync-all">同步改动到全部关联模板</button>
            </div>
          </div>
        </div>
      </div>

      ${editable ? `
        <details class="card" style="margin-top:14px;">
          <summary style="cursor:pointer;font-size:13px;color:var(--muted);">高级：直接编辑 ComfyUI API JSON 源码</summary>
          <textarea id="wfe-raw-json" class="yaml-editor" style="margin-top:10px;">${esc(JSON.stringify(draftJson, null, 2))}</textarea>
          <div style="margin-top:8px;display:flex;gap:8px;">
            <button type="button" class="btn btn-sm btn-primary" id="wfe-apply-raw">应用 JSON 源码到画布</button>
          </div>
        </details>
      ` : ''}
    `;

    renderInspector();
    requestAnimationFrame(() => drawEdges(detailEl, edges, selectedNodeId));
    bindTopEvents();
  }

  function renderInspector() {
    const box = detailEl.querySelector('#wfe-inspector');
    if (!box) return;
    if (!selectedNodeId || !draftJson[selectedNodeId]) {
      box.innerHTML = `<div class="muted" style="font-size:12.5px;">点击上方任意节点，查看并编辑它的参数、连线与 RunningHub 注入绑定。</div>`;
      return;
    }
    const raw = draftJson[selectedNodeId];
    const inputs = raw.inputs || {};
    const otherIds = Object.keys(draftJson).filter(id => id !== selectedNodeId);
    const paramEntries = Object.entries(inputs).filter(([, v]) => !isLinkVal(v));
    const linkEntries = Object.entries(inputs).filter(([, v]) => isLinkVal(v));

    box.innerHTML = `
      <div class="extra-card-head">
        <h3>节点属性编辑器 · <code>#${esc(selectedNodeId)}</code> ${editable ? '' : '<span class="status-pill status-queued">只读（请另存副本编辑）</span>'}</h3>
        ${editable ? `<button type="button" class="btn btn-sm btn-danger" id="wfe-del-node">删除此节点</button>` : ''}
      </div>
      <div class="wfe-meta-grid">
        <label>节点标题 (_meta.title)<input id="wfe-n-title" ${editable ? '' : 'disabled'} value="${esc(raw._meta?.title || raw.class_type || '')}" /></label>
        <label>节点类型 (class_type)<input id="wfe-n-cls" ${editable ? '' : 'disabled'} value="${esc(raw.class_type || '')}" /></label>
      </div>

      <h4 class="wfe-sub">标量参数（修改后可同时选择是否作为 RunningHub 注入项）</h4>
      <div class="wfe-params">
        ${paramEntries.length ? paramEntries.map(([k, v]) => {
          const b = getBinding(selectedNodeId, k);
          const isLong = typeof v === 'string' && v.length > 50;
          const valStr = typeof v === 'object' && v !== null ? JSON.stringify(v) : String(v ?? '');
          const fieldInput = typeof v === 'boolean'
            ? `<select data-pfield="${esc(k)}" ${editable ? '' : 'disabled'}><option value="true" ${v ? 'selected' : ''}>true</option><option value="false" ${!v ? 'selected' : ''}>false</option></select>`
            : isLong
              ? `<textarea data-pfield="${esc(k)}" rows="2" ${editable ? '' : 'disabled'}>${esc(valStr)}</textarea>`
              : `<input data-pfield="${esc(k)}" ${typeof v === 'number' ? 'type="number" step="any"' : 'type="text"'} value="${esc(valStr)}" ${editable ? '' : 'disabled'} />`;
          return `
            <div class="wfe-param-row">
              <div class="wfe-param-key"><code>${esc(k)}</code>${editable ? `<button type="button" class="mini-btn bad" data-del-param="${esc(k)}" title="移除参数">×</button>` : ''}</div>
              <div class="wfe-param-val">${fieldInput}</div>
              ${!controlled ? `<select data-pbind="${esc(k)}" ${editable ? '' : 'disabled'} aria-label="注入绑定">
                ${BIND_SOURCES.map(([sv, sl]) => `<option value="${sv}" ${(b?.source || '') === sv ? 'selected' : ''}>${esc(sl)}</option>`).join('')}
              </select>` : ''}
            </div>`;
        }).join('') : `<div class="muted" style="font-size:12px;">该节点暂无标量参数。</div>`}
        ${editable ? `
          <div class="wfe-add-row">
            <input id="wfe-new-pk" placeholder="新参数名（如 cfg / strength）" />
            <input id="wfe-new-pv" placeholder="初始值（如 6.5 / 文本）" />
            <button type="button" class="btn btn-sm" id="wfe-add-param">＋ 新增参数</button>
          </div>` : ''}
      </div>

      <h4 class="wfe-sub">上游连线（Inputs）</h4>
      <div class="wfe-params">
        ${linkEntries.length ? linkEntries.map(([k, v]) => `
          <div class="wfe-link-row">
            <code>${esc(k)}</code>
            <span class="muted">← 来自节点</span>
            <select data-link-src="${esc(k)}" ${editable ? '' : 'disabled'}>
              ${otherIds.map(oid => `<option value="${esc(oid)}" ${String(v[0]) === oid ? 'selected' : ''}>#${esc(oid)} · ${esc(draftJson[oid]._meta?.title || draftJson[oid].class_type)}</option>`).join('')}
            </select>
            <label style="display:flex;align-items:center;gap:4px;font-size:12px;">槽位 <input data-link-slot="${esc(k)}" type="number" min="0" max="16" value="${Number(v[1]) || 0}" style="width:56px;" ${editable ? '' : 'disabled'} /></label>
            ${editable ? `<button type="button" class="mini-btn bad" data-del-link="${esc(k)}">断开</button>` : ''}
          </div>`).join('') : `<div class="muted" style="font-size:12px;">无上游连线（起点节点）。</div>`}
        ${editable && otherIds.length ? `
          <div class="wfe-add-row">
            <input id="wfe-new-lk" placeholder="输入端口名（如 image / model）" />
            <select id="wfe-new-lsrc">${otherIds.map(oid => `<option value="${esc(oid)}">#${esc(oid)} · ${esc(draftJson[oid]._meta?.title || draftJson[oid].class_type)}</option>`).join('')}</select>
            <button type="button" class="btn btn-sm" id="wfe-add-link">＋ 新增连线</button>
          </div>` : ''}
      </div>
    `;

    if (!editable) return;
    box.querySelector('#wfe-n-title').oninput = e => {
      raw._meta = { ...(raw._meta || {}), title: e.target.value };
      markDirty();
      const cardSpan = detailEl.querySelector(`[data-node-id="${CSS.escape(selectedNodeId)}"] .wf-node-head span`);
      if (cardSpan) cardSpan.textContent = e.target.value;
    };
    box.querySelector('#wfe-n-cls').onchange = e => {
      raw.class_type = e.target.value.trim() || raw.class_type;
      markDirty();
      render();
    };
    box.querySelectorAll('[data-pfield]').forEach(el => {
      const k = el.dataset.pfield;
      el.onchange = () => {
        const nextVal = coerceParam(el.value, raw.inputs[k]);
        raw.inputs[k] = nextVal;
        syncLiteralBinding(selectedNodeId, k, nextVal);
        markDirty();
        const rawArea = detailEl.querySelector('#wfe-raw-json');
        if (rawArea) rawArea.value = JSON.stringify(draftJson, null, 2);
      };
    });
    box.querySelectorAll('[data-pbind]').forEach(el => {
      const k = el.dataset.pbind;
      el.onchange = () => {
        setBinding(selectedNodeId, k, el.value, raw.inputs[k]);
        render();
      };
    });
    box.querySelectorAll('[data-del-param]').forEach(btn => {
      btn.onclick = () => {
        const k = btn.dataset.delParam;
        delete raw.inputs[k];
        draftBindings = draftBindings.filter(b => !(String(b.node_id) === String(selectedNodeId) && b.field_name === k));
        markDirty();
        render();
      };
    });
    box.querySelector('#wfe-add-param')?.addEventListener('click', () => {
      const k = box.querySelector('#wfe-new-pk').value.trim();
      const vRaw = box.querySelector('#wfe-new-pv').value;
      if (!k) return toast('请填写参数名', 'err');
      let parsed = vRaw;
      if (vRaw === 'true') parsed = true;
      else if (vRaw === 'false') parsed = false;
      else if (vRaw !== '' && !Number.isNaN(Number(vRaw))) parsed = Number(vRaw);
      raw.inputs = raw.inputs || {};
      raw.inputs[k] = parsed;
      markDirty();
      render();
    });
    box.querySelectorAll('[data-link-src]').forEach(sel => {
      const k = sel.dataset.linkSrc;
      sel.onchange = () => {
        raw.inputs[k] = [sel.value, Number(raw.inputs[k][1]) || 0];
        markDirty();
        render();
      };
    });
    box.querySelectorAll('[data-link-slot]').forEach(inp => {
      const k = inp.dataset.linkSlot;
      inp.onchange = () => {
        raw.inputs[k] = [String(raw.inputs[k][0]), Math.max(0, Number(inp.value) || 0)];
        markDirty();
      };
    });
    box.querySelectorAll('[data-del-link]').forEach(btn => {
      btn.onclick = () => {
        delete raw.inputs[btn.dataset.delLink];
        markDirty();
        render();
      };
    });
    box.querySelector('#wfe-add-link')?.addEventListener('click', () => {
      const k = box.querySelector('#wfe-new-lk').value.trim();
      const src = box.querySelector('#wfe-new-lsrc').value;
      if (!k || !src) return toast('请输入端口名并选择上游节点', 'err');
      raw.inputs = raw.inputs || {};
      raw.inputs[k] = [src, 0];
      markDirty();
      render();
    });
    box.querySelector('#wfe-del-node')?.addEventListener('click', () => {
      const removed = selectedNodeId;
      delete draftJson[removed];
      for (const nodeObj of Object.values(draftJson)) {
        for (const [fk, fv] of Object.entries(nodeObj.inputs || {})) {
          if (isLinkVal(fv) && String(fv[0]) === String(removed)) delete nodeObj.inputs[fk];
        }
      }
      draftBindings = draftBindings.filter(b => String(b.node_id) !== String(removed));
      selectedNodeId = Object.keys(draftJson)[0] || null;
      markDirty();
      render();
    });
  }

  function bindTopEvents() {
    detailEl.querySelector('#wfe-focus-sel')?.addEventListener('change', async (e) => {
      const tid = e.target.value || null;
      setFocusedTemplateId?.(tid);
      const t = templates.find(x => x.id === tid);
      await reloadAll(t?.workflow_ref || wf.id, tid);
    });
    detailEl.querySelector('#wfe-clone-for-tpl')?.addEventListener('click', async () => {
      if (!focusedTpl) return;
      const slug = focusedTpl.code.toLowerCase().replace(/[^a-z0-9]/g, '');
      const newId = `wf_tpl_${slug}_${Date.now().toString(36).slice(-4)}`;
      try {
        const res = await api(`/api/workflows/${encodeURIComponent(wf.id)}/duplicate`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ new_id: newId, name: `${focusedTpl.code} ${focusedTpl.name} · 专属蓝图` }),
        });
        await api(`/api/templates/${encodeURIComponent(focusedTpl.id)}/bind-workflow`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            workflow_ref: res.workflow.id,
            runninghub_workflow_id: focusedTpl.runninghub?.workflow_id || '',
            bindings: res.workflow.effective_bindings || [],
            set_as_default_provider: false,
          }),
        });
        toast(`已为 ${focusedTpl.code} 创建并绑定专属蓝图：${res.workflow.id}`);
        await reloadAll(res.workflow.id, focusedTpl.id);
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    detailEl.querySelector('#wfe-save-tpl-ov')?.addEventListener('click', async () => {
      if (!focusedTpl) return;
      const sampler = findSampler(draftJson);
      if (!sampler) return;
      const steps = Math.max(1, Math.min(80, Number(detailEl.querySelector('#wfe-ov-steps').value) || 24));
      const cfg = Math.max(1, Math.min(15, Number(detailEl.querySelector('#wfe-ov-cfg').value) || 3.5));
      const denoise = Math.max(0.05, Math.min(1, Number(detailEl.querySelector('#wfe-ov-denoise').value) || 0.42));
      const rhId = detailEl.querySelector('#wfe-ov-rhid').value.trim();

      const kept = (focusedTpl.runninghub?.bindings || []).filter(
        b => !(String(b.node_id) === String(sampler.id) && ['steps', 'cfg', 'denoise'].includes(b.field_name))
      );
      const merged = [
        ...kept,
        { node_id: String(sampler.id), field_name: 'steps', source: 'literal', literal_value: steps },
        { node_id: String(sampler.id), field_name: 'cfg', source: 'literal', literal_value: cfg },
        { node_id: String(sampler.id), field_name: 'denoise', source: 'literal', literal_value: denoise },
      ];
      try {
        await api(`/api/templates/${encodeURIComponent(focusedTpl.id)}/bind-workflow`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            workflow_ref: wf.id,
            runninghub_workflow_id: rhId,
            bindings: merged,
            set_as_default_provider: false,
          }),
        });
        toast(`已保存 ${focusedTpl.code} 专属覆写（steps=${steps}, cfg=${cfg}, denoise=${denoise}）`);
        await reloadAll(wf.id, focusedTpl.id);
      } catch (err) {
        toast(err.message, 'err');
      }
    });

    detailEl.querySelectorAll('.wf-node').forEach(nodeEl => {
      nodeEl.addEventListener('click', () => {
        selectedNodeId = nodeEl.dataset.nodeId;
        detailEl.querySelectorAll('.wf-node').forEach(x => x.classList.toggle('selected', x === nodeEl));
        renderInspector();
        const { edges } = parseLevels(draftJson);
        drawEdges(detailEl, edges, selectedNodeId);
      });
    });
    detailEl.querySelectorAll('[data-rm-bind]').forEach(btn => {
      btn.onclick = () => {
        draftBindings.splice(Number(btn.dataset.rmBind), 1);
        markDirty();
        render();
      };
    });
    detailEl.querySelector('#wf-open-control')?.addEventListener('click', () => switchToDirectorPipeline(wf.id));
    detailEl.querySelector('#wfe-save')?.addEventListener('click', async () => {
      try {
        const res = await api(`/api/workflows/${encodeURIComponent(wf.id)}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ raw_json: draftJson, bindings: draftBindings }),
        });
        dirty = false;
        draftJson = structuredClone(res.workflow.raw_json);
        draftBindings = structuredClone(res.workflow.effective_bindings || []);
        const warns = res.workflow.warnings || [];
        toast(warns.length ? `已保存（提醒：${warns[0]}）` : '母版蓝图节点与注入规则已保存并生效！');
        await reloadAll(wf.id, focusedTpl?.id || null);
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    detailEl.querySelector('#wfe-add-node')?.addEventListener('click', () => {
      openModal({
        title: '添加节点到当前蓝图',
        bodyHtml: `
          <div class="field"><label>选择常用节点模板</label>
            <select id="wfe-preset-sel">${NODE_PRESETS.map((p, i) => `<option value="${i}">${esc(p.label)}</option>`).join('')}</select>
          </div>
          <div class="field"><label>自定义节点标题（可选）</label><input id="wfe-preset-title" placeholder="留空使用默认名称" /></div>
        `,
        footerButtons: [
          { label: '取消', onClick: closeModal },
          {
            label: '添加节点',
            cls: 'btn-primary',
            onClick: () => {
              const p = NODE_PRESETS[Number(document.getElementById('wfe-preset-sel').value)];
              const numericIds = Object.keys(draftJson).map(Number).filter(Number.isFinite);
              const nextId = String((numericIds.length ? Math.max(...numericIds) : 0) + 1);
              draftJson[nextId] = {
                class_type: p.class_type,
                inputs: structuredClone(p.inputs),
                _meta: { title: document.getElementById('wfe-preset-title').value.trim() || p.title },
              };
              selectedNodeId = nextId;
              markDirty();
              closeModal();
              render();
            },
          },
        ],
      });
    });
    detailEl.querySelector('#wfe-duplicate')?.addEventListener('click', () => {
      openModal({
        title: `另存为可编辑副本：${wf.name}`,
        bodyHtml: `
          <div class="field"><label>新工作流 ID（英文/数字/下划线）*</label><input id="wfe-dup-id" value="${esc(wf.id + '_custom')}" /></div>
          <div class="field"><label>显示名称</label><input id="wfe-dup-name" value="${esc(wf.name + '（自定义）')}" /></div>
        `,
        footerButtons: [
          { label: '取消', onClick: closeModal },
          {
            label: '创建副本',
            cls: 'btn-primary',
            onClick: async () => {
              try {
                const nid = document.getElementById('wfe-dup-id').value.trim();
                const nname = document.getElementById('wfe-dup-name').value.trim();
                const res = await api(`/api/workflows/${encodeURIComponent(wf.id)}/duplicate`, {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({ new_id: nid, name: nname }),
                });
                closeModal();
                toast(`已创建可编辑副本：${res.workflow.id}`);
                await reloadAll(res.workflow.id, focusedTpl?.id || null);
              } catch (err) {
                toast(err.message, 'err');
              }
            },
          },
        ],
      });
    });
    detailEl.querySelector('#wfe-delete')?.addEventListener('click', async () => {
      await api(`/api/workflows/${encodeURIComponent(wf.id)}`, { method: 'DELETE' });
      toast('工作流已删除');
      await reloadAll(null, null);
    });
    detailEl.querySelector('#wfe-preview-payload')?.addEventListener('click', async () => {
      try {
        if (dirty) toast('提示：当前预览基于已保存版本，请先点「保存母版改动」');
        const body = focusedTpl ? { template_id: focusedTpl.id } : {};
        const res = await api(`/api/workflows/${encodeURIComponent(wf.id)}/preview-payload`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const out = detailEl.querySelector('#wfe-payload-out');
        out.hidden = false;
        out.textContent = JSON.stringify({ template: focusedTpl?.code || null, nodeInfoList: res.nodeInfoList }, null, 2);
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    detailEl.querySelector('#btn-bind-wf')?.addEventListener('click', async () => {
      const tid = detailEl.querySelector('#wf-bind-tpl').value;
      const rhId = detailEl.querySelector('#wf-bind-rhid').value.trim();
      if (!tid) return toast('请选择目标模板', 'err');
      try {
        await api(`/api/templates/${encodeURIComponent(tid)}/bind-workflow`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            workflow_ref: wf.id,
            runninghub_workflow_id: rhId,
            bindings: draftBindings,
            set_as_default_provider: detailEl.querySelector('#wf-bind-default').checked,
          }),
        });
        toast(`已将蓝图绑定到模板 ${tid}`);
        await reloadAll(wf.id, tid);
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    detailEl.querySelector('#wfe-sync-all')?.addEventListener('click', async () => {
      try {
        const res = await api(`/api/workflows/${encodeURIComponent(wf.id)}/sync-templates`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            runninghub_workflow_id: detailEl.querySelector('#wf-bind-rhid').value.trim(),
            set_as_default_provider: detailEl.querySelector('#wf-bind-default').checked,
          }),
        });
        toast(`已同步 ${res.binding_count} 条规则至 ${res.synced_count} 个关联模板`);
        await reloadAll(wf.id, focusedTpl?.id || null);
      } catch (err) {
        toast(err.message, 'err');
      }
    });
    detailEl.querySelector('#wfe-apply-raw')?.addEventListener('click', () => {
      try {
        const parsed = JSON.parse(detailEl.querySelector('#wfe-raw-json').value);
        if (!parsed || typeof parsed !== 'object') throw Error('JSON 顶层必须是对象');
        draftJson = parsed;
        markDirty();
        render();
        toast('已应用源码到画布，记得点击「保存母版改动」');
      } catch (err) {
        toast(`JSON 解析失败：${err.message}`, 'err');
      }
    });
  }

  render();
}
