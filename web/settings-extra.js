// Extra modular panels for #settings: Custom Multi-Channel Gateway, Provider Analytics,
// Sanitized Diagnostics Log, and System Security / Backup / Cleanup.

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const api = async (path, opts = {}) => {
  const res = await fetch(path, opts);
  if (!res.ok) {
    const d = await res.json().catch(() => ({}));
    throw Error(d.detail || `HTTP ${res.status}`);
  }
  return res.json();
};

const PROTO_LABELS = {
  openai_images: 'OpenAI Images (/images/edits)',
  openai_chat_image: 'Chat 生图兼容 (/chat/completions)',
  gemini: 'Google Gemini 原生',
  dashscope: '阿里百炼 DashScope',
};

function notify(msg, type = 'info') {
  const box = document.getElementById('toast-container');
  if (!box) return;
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = msg;
  box.append(el);
  setTimeout(() => el.remove(), 3600);
}

function ensureRoot() {
  let root = document.getElementById('settings-extra-root');
  if (!root) {
    const layout = document.querySelector('#view-settings .settings-layout');
    if (!layout) return null;
    root = document.createElement('div');
    root.id = 'settings-extra-root';
    root.className = 'settings-extra-root';
    layout.append(root);
  }
  return root;
}

async function renderAll() {
  const root = ensureRoot();
  if (!root) return;
  const [compute, chRes, diagRes, sysRes, authRes] = await Promise.all([
    api('/api/compute').catch(() => null),
    api('/api/custom-channels').catch(() => ({items: []})),
    api('/api/diagnostics?limit=25').catch(() => ({logs: [], analytics: []})),
    api('/api/system/status').catch(() => null),
    api('/api/auth/status').catch(() => ({enabled: false})),
  ]);

  const channels = chRes.items || [];
  const analytics = diagRes.analytics || [];
  const logs = diagRes.logs || [];

  root.innerHTML = `
    <div class="card">
      <h3>本机算力</h3>
      <p class="muted">加速亮度与对比度映射、细节锐化和自然肤质滤波。人脸检测等步骤仍用 CPU。此设置不改变云端模型的调用方式。</p>
      <label>处理设备 <select id="se-device">
        <option value="cpu">CPU · 兼容模式</option>
        ${(compute?.devices||[]).map(d=>`<option value="${esc(d)}" ${compute.device===d?'selected':''}>${esc(d)} · OpenCL</option>`).join('')}
      </select></label>
      <button type="button" class="btn" id="se-check">仅检测显卡</button>
      <button type="button" class="btn btn-primary" id="se-apply">检测并保存</button>
      <p class="muted">使用内置测试图与 CPU 对照，不读取客户照片。仅检测不会更改设置。</p>
      <ul id="se-checks" aria-live="polite"></ul>
      <p class="muted" id="se-result" role="status">${compute?'已配置 '+esc(compute.device)+' · 最近状态 '+esc(compute.last):'无法读取配置'}</p>
      <p class="muted">${compute?.devices.length?'显卡异常时自动使用 CPU。':'未发现可用显卡，请检查 AMD 或 NVIDIA 驱动是否带有 OpenCL。'}</p>
    </div>
    <div class="card">
      <div class="extra-card-head">
        <h3>自定义多渠道 / 聚合网关（OneAPI / NewAPI / OpenRouter / 硅基流动等）</h3>
        <button type="button" class="btn btn-sm btn-primary" id="se-add-ch">+ 添加渠道</button>
      </div>
      <p class="muted" style="font-size:12px;margin:4px 0 12px">
        可无限挂载多条中转或第三方模型（例如 Nano Banana、Kling 代理、FLUX、Midjourney 包装接口），保存后自动出现在「一键出图」「自由创作」「接单工作台」引擎下拉框中。
      </p>
      <div class="se-ch-list" id="se-ch-list">
        ${channels.length ? channels.map(ch => `
          <div class="se-ch-row" data-chid="${esc(ch.id)}">
            <div>
              <strong>${esc(ch.name)}</strong>
              <span class="status-pill ${ch.enabled && ch.configured ? 'status-approved' : 'status-queued'}">${ch.enabled ? (ch.configured ? '已就绪' : '待完善') : '已禁用'}</span>
              <div class="muted" style="font-size:11.5px;margin-top:3px">
                ${esc(PROTO_LABELS[ch.protocol] || ch.protocol)} · 模型 <code>${esc(ch.model)}</code> · ¥${Number(ch.flat_cost_cny || 0).toFixed(2)}/张 · ${esc(ch.base_url)}
              </div>
              <div class="se-test-result" data-ch-res="${esc(ch.id)}"></div>
            </div>
            <div class="se-ch-actions">
              <button type="button" class="btn btn-sm" data-ch-test="${esc(ch.id)}">测连通</button>
              <button type="button" class="btn btn-sm" data-ch-edit="${esc(ch.id)}">编辑</button>
              <button type="button" class="btn btn-sm btn-danger" data-ch-del="${esc(ch.id)}">删除</button>
            </div>
          </div>
        `).join('') : '<div class="muted" style="font-size:12.5px">尚未添加自定义渠道。</div>'}
      </div>
    </div>

    <div class="card">
      <div class="extra-card-head">
        <h3>通道健康 · 耗时与成本统计</h3>
        <button type="button" class="btn btn-sm" id="se-refresh">↻ 刷新数据</button>
      </div>
      ${analytics.length ? `
        <div class="se-table-wrap">
          <table class="se-table">
            <thead><tr><th>引擎</th><th>总调用</th><th>成功 / 失败</th><th>成功率</th><th>平均耗时</th><th>平均成本</th><th>累计成本</th></tr></thead>
            <tbody>
              ${analytics.map(a => `
                <tr>
                  <td><code>${esc(a.provider)}</code></td>
                  <td>${a.total}</td>
                  <td>${a.succeeded} / ${a.failed}</td>
                  <td>${a.success_rate_pct}%</td>
                  <td>${a.avg_ms ? (a.avg_ms / 1000).toFixed(1) + 's' : '-'}</td>
                  <td>¥${Number(a.avg_cost_cny).toFixed(3)}</td>
                  <td>¥${Number(a.total_cost_cny).toFixed(2)}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      ` : '<div class="muted" style="font-size:12.5px">暂无批量任务统计记录。</div>'}
      <details style="margin-top:12px">
        <summary style="cursor:pointer;font-size:13px;color:var(--muted)">最近诊断日志（${logs.length} 条 · 已脱敏不含密钥）</summary>
        <div class="se-table-wrap" style="margin-top:8px">
          <table class="se-table">
            <thead><tr><th>时间</th><th>引擎</th><th>场景</th><th>状态</th><th>HTTP</th><th>耗时</th><th>诊断摘要</th></tr></thead>
            <tbody>
              ${logs.map(l => `
                <tr>
                  <td>${esc(String(l.ts || '').slice(5, 19).replace('T', ' '))}</td>
                  <td><code>${esc(l.provider)}</code></td>
                  <td>${esc(l.stage)}</td>
                  <td>${l.ok ? '<span class="text-green">成功</span>' : `<span style="color:#ff9494">${esc(l.error_category || '失败')}</span>`}</td>
                  <td>${l.http_status || '-'}</td>
                  <td>${l.latency_ms ? l.latency_ms + 'ms' : '-'}</td>
                  <td>${esc(l.summary)}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      </details>
    </div>

    <div class="card">
      <div class="extra-card-head">
        <h3>系统安全 · 磁盘与一键备份</h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          ${authRes.enabled ? '<button type="button" class="btn btn-sm" id="se-logout">退出登录</button>' : ''}
          <button type="button" class="btn btn-sm" id="se-cleanup-dry">扫描可清理缓存</button>
          <button type="button" class="btn btn-sm" id="se-cleanup-run">清理导出与孤儿缓存</button>
          <button type="button" class="btn btn-sm btn-primary" id="se-backup">下载脱敏备份 ZIP</button>
        </div>
      </div>
      ${sysRes ? `
        <div class="se-sys-grid">
          <div class="se-stat"><small>数据总占用</small><strong>${sysRes.total_mb} MB</strong></div>
          <div class="se-stat"><small>SQLite 数据库</small><strong>${sysRes.db_mb} MB</strong></div>
          <div class="se-stat"><small>单图活跃并发</small><strong>${sysRes.active_renders}</strong></div>
          <div class="se-stat"><small>可清理导出包</small><strong>${sysRes.cleanup_preview.export_files} 个 (${sysRes.cleanup_preview.export_mb} MB)</strong></div>
          <div class="se-stat"><small>孤儿预览缓存</small><strong>${sysRes.cleanup_preview.orphan_cache_files} 个 (${sysRes.cleanup_preview.orphan_cache_mb} MB)</strong></div>
          <div class="se-stat"><small>访问密码保护</small><strong>${authRes.enabled ? '已开启' : '未开启 (免登录)'}</strong></div>
        </div>
      ` : '<div class="muted" style="font-size:12.5px">无法读取系统状态。</div>'}
      <div id="se-ops-note" class="muted" style="font-size:12px;margin-top:8px"></div>
    </div>
  `;

  root.querySelector('#se-refresh').onclick = renderAll;
  const device=root.querySelector('#se-device'), result=root.querySelector('#se-result')
  const probe=root.querySelector('#se-check'), apply=root.querySelector('#se-apply')
  const checks=root.querySelector('#se-checks')
  let current=compute?.device
  function syncDevice(){
    probe.disabled=device.value==='cpu'
    apply.textContent=device.value==='cpu'?'保存 CPU 设置':'检测并保存'
  }
  syncDevice()
  device.onchange=()=>{
    syncDevice()
    checks.replaceChildren()
    result.textContent='已配置 '+(current||'未知')+' · 选择尚未保存'
  }
  async function testDevice(save){
    const key=device.value
    device.disabled=probe.disabled=apply.disabled=true
    checks.replaceChildren()
    result.textContent='正在检查设备…'
    try {
      const data=await api(save?'/api/compute':'/api/compute/check',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({device:key})})
      if(save){
        current=data.device
        result.textContent='已保存 · '+data.last
      }else{
        for(const row of data.checks){
          const item=document.createElement('li')
          item.textContent=row.label+' · '+(row.ok?'通过':'失败')+' · '+row.reason
          checks.append(item)
        }
        result.textContent=(data.ok?'三项自检通过':'自检未通过，请保留 CPU 或检查驱动')+' · 未修改设置'
      }
    } catch(err){ result.textContent=err.message }
    finally {device.disabled=apply.disabled=false;syncDevice()}
  }
  probe.onclick=()=>testDevice(false)
  apply.onclick=()=>testDevice(true)
  root.querySelector('#se-add-ch').onclick = () => openChannelDialog(null);
  root.querySelectorAll('[data-ch-edit]').forEach(btn => {
    btn.onclick = () => {
      const ch = channels.find(c => c.id === btn.dataset.chEdit);
      openChannelDialog(ch || null);
    };
  });
  root.querySelectorAll('[data-ch-del]').forEach(btn => {
    btn.onclick = async () => {
      await api(`/api/custom-channels/${btn.dataset.chDel}`, {method: 'DELETE'});
      notify('已删除自定义渠道', 'success');
      await renderAll();
      window.dispatchEvent(new Event('quick-open'));
    };
  });
  root.querySelectorAll('[data-ch-test]').forEach(btn => {
    btn.onclick = async () => {
      const cid = btn.dataset.chTest;
      const box = root.querySelector(`[data-ch-res="${cid}"]`);
      if (box) box.textContent = '正在探测连通性…';
      btn.disabled = true;
      try {
        const res = await api(`/api/custom-channels/${cid}/test`, {method: 'POST'});
        if (box) {
          box.className = `se-test-result ${res.ok ? 'ok' : 'err'}`;
          box.textContent = `${res.ok ? '✓' : '✕'} ${res.message}${res.latency_ms ? ` (${res.latency_ms}ms)` : ''}`;
        }
      } catch (e) {
        if (box) {
          box.className = 'se-test-result err';
          box.textContent = `✕ ${e.message}`;
        }
      } finally {
        btn.disabled = false;
      }
    };
  });

  root.querySelector('#se-backup').onclick = async () => {
    const res = await fetch('/api/system/backup', {method: 'POST'});
    if (!res.ok) { notify('备份失败', 'error'); return; }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'studio_backup.zip';
    a.click();
    URL.revokeObjectURL(url);
    notify('已导出脱敏备份 ZIP（不含 API Key 与访问密码）', 'success');
  };
  root.querySelector('#se-cleanup-dry').onclick = async () => {
    const r = await api('/api/system/cleanup', {method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({dry_run: true})});
    root.querySelector('#se-ops-note').textContent = `扫描完成：可安全清理 ${r.count} 个文件，预计释放 ${r.freed_mb} MB（不会删除原图和成片）。`;
  };
  root.querySelector('#se-cleanup-run').onclick = async () => {
    const r = await api('/api/system/cleanup', {method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({dry_run: false})});
    notify(`已清理 ${r.count} 个缓存文件，释放 ${r.freed_mb} MB`, 'success');
    await renderAll();
  };
  const logoutBtn = root.querySelector('#se-logout');
  if (logoutBtn) {
    logoutBtn.onclick = async () => {
      await fetch('/api/auth/logout', {method: 'POST'});
      location.href = '/login';
    };
  }
}

function openChannelDialog(ch) {
  let dlg = document.getElementById('se-ch-dialog');
  if (!dlg) {
    dlg = document.createElement('dialog');
    dlg.id = 'se-ch-dialog';
    dlg.className = 'studio-dialog';
    document.body.append(dlg);
  }
  dlg.innerHTML = `
    <form method="dialog" class="se-dlg-form" id="se-ch-form">
      <h3>${ch ? '编辑自定义渠道' : '添加自定义渠道 / 聚合网关'}</h3>
      <label>渠道名称<input id="scf-name" required maxlength="60" value="${esc(ch?.name || '')}" placeholder="如：硅基流动 FLUX / Nano Banana 中转" /></label>
      <label>接口协议<select id="scf-proto">
        ${Object.entries(PROTO_LABELS).map(([k, v]) => `<option value="${k}" ${(ch?.protocol || 'openai_images') === k ? 'selected' : ''}>${esc(v)}</option>`).join('')}
      </select></label>
      <label>Base URL<input id="scf-url" required value="${esc(ch?.base_url || '')}" placeholder="如：https://api.example.com/v1" /></label>
      <label>API Key<input id="scf-key" type="password" value="" placeholder="${ch?.api_key ? `已保存 (${esc(ch.api_key)})，留空不修改` : '粘贴 API Key'}" /></label>
      <label>模型 ID<input id="scf-model" required value="${esc(ch?.model || '')}" placeholder="如：gemini-3.1-flash-image 或 gpt-image-2.6-flare" /></label>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">
        <label>单张成本估算 (¥)<input id="scf-cost" type="number" step="0.01" min="0" value="${esc(ch?.flat_cost_cny ?? 0.15)}" /></label>
        <label style="display:flex;align-items:center;gap:8px;margin-top:20px"><input id="scf-enabled" type="checkbox" ${ch?.enabled !== false ? 'checked' : ''} style="width:auto" /> 启用该渠道</label>
      </div>
      <div class="se-dlg-actions">
        <button type="button" class="btn" id="scf-cancel">取消</button>
        <button type="submit" class="btn btn-primary">保存渠道</button>
      </div>
    </form>
  `;
  dlg.querySelector('#scf-cancel').onclick = () => dlg.close();
  dlg.querySelector('#se-ch-form').onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api('/api/custom-channels', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          id: ch?.id || null,
          name: dlg.querySelector('#scf-name').value.trim(),
          protocol: dlg.querySelector('#scf-proto').value,
          base_url: dlg.querySelector('#scf-url').value.trim(),
          api_key: dlg.querySelector('#scf-key').value.trim(),
          model: dlg.querySelector('#scf-model').value.trim(),
          flat_cost_cny: Number(dlg.querySelector('#scf-cost').value || 0),
          enabled: dlg.querySelector('#scf-enabled').checked,
        }),
      });
      dlg.close();
      notify('渠道已保存', 'success');
      await renderAll();
      window.dispatchEvent(new Event('quick-open'));
    } catch (err) {
      notify(err.message, 'error');
    }
  };
  dlg.showModal();
}

window.addEventListener('settings-loaded', renderAll);
