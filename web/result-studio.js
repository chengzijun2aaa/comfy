const media = id => '/api/series/image/' + id

function escapeHtml(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function formatTimer(ms) {
  const sec = Math.max(0, Math.floor(ms / 1000))
  const m = String(Math.floor(sec / 60)).padStart(2, '0')
  const s = String(sec % 60).padStart(2, '0')
  return `${m}:${s}`
}

/**
 * Reusable live generation progress & scanning preview controller.
 * Polls /api/director/progress and smoothly interpolates progress while rendering.
 */
export function createProgressTracker(containerEl) {
  let pollTimer = null
  let tickTimer = null
  let startTime = 0
  let visualPercent = 0
  let stageIdx = 0

  const steps = [
    { key: 'preparing', label: '1. 准备素材' },
    { key: 'calling_provider', label: '2. 云端推理' },
    { key: 'finishing', label: '3. 质感融合' },
    { key: 'done', label: '4. 对比与水印' },
  ]

  function renderMarkup(sourceUrl, engineLabel, title) {
    containerEl.innerHTML = `
      <div class="gp-head">
        <div class="gp-title-wrap">
          <span class="gp-pulse"></span>
          <span class="gp-label">正在准备原图与风格参数…</span>
        </div>
        <div class="gp-meta">
          <span class="gp-engine">${escapeHtml(engineLabel || 'AI 引擎')}</span>
          <span>·</span>
          <span class="gp-percent">8%</span>
          <span>·</span>
          <span class="gp-timer">00:00</span>
        </div>
      </div>
      <div class="gp-track"><div class="gp-fill" style="width:8%"></div></div>
      <div class="gp-steps">
        ${steps.map((st, i) => `<div class="gp-step ${i === 0 ? 'active' : ''}" data-step="${i}">${st.label}</div>`).join('')}
      </div>
      ${sourceUrl ? `
      <div class="gp-preview-pair">
        <div class="gp-preview-box">
          <img src="${escapeHtml(sourceUrl)}" alt="原图参考">
          <span class="gp-preview-tag">原图 BEFORE</span>
        </div>
        <div class="gp-preview-box rendering">
          <img src="${escapeHtml(sourceUrl)}" alt="渲染预览">
          <div class="gp-scan-line"></div>
          <span class="gp-preview-tag ai">✦ ${escapeHtml(title || 'AI 渲染中…')}</span>
        </div>
      </div>` : ''}
    `
  }

  function applyState(percent, label, activeStepIndex) {
    visualPercent = Math.max(visualPercent, Math.min(100, percent))
    stageIdx = Math.max(stageIdx, activeStepIndex)
    const fill = containerEl.querySelector('.gp-fill')
    const pctEl = containerEl.querySelector('.gp-percent')
    const lblEl = containerEl.querySelector('.gp-label')
    if (fill) fill.style.width = `${Math.round(visualPercent)}%`
    if (pctEl) pctEl.textContent = `${Math.round(visualPercent)}%`
    if (lblEl && label) lblEl.textContent = label
    containerEl.querySelectorAll('.gp-step').forEach((node, idx) => {
      node.classList.toggle('done', idx < stageIdx)
      node.classList.toggle('active', idx === stageIdx)
    })
  }

  function stopTimers() {
    clearInterval(pollTimer)
    clearInterval(tickTimer)
    pollTimer = null
    tickTimer = null
  }

  return {
    start({ sourceUrl = '', engineLabel = '云端引擎', title = 'AI 渲染中…' } = {}) {
      stopTimers()
      startTime = Date.now()
      visualPercent = 8
      stageIdx = 0
      renderMarkup(sourceUrl, engineLabel, title)
      containerEl.hidden = false
      containerEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' })

      tickTimer = setInterval(() => {
        const elapsed = Date.now() - startTime
        const timerEl = containerEl.querySelector('.gp-timer')
        if (timerEl) timerEl.textContent = formatTimer(elapsed)
        // Gentle asymptotic creep while waiting on provider inference
        if (visualPercent < 88) {
          const step = visualPercent < 40 ? 2.4 : visualPercent < 72 ? 1.1 : 0.35
          applyState(visualPercent + step, null, visualPercent >= 35 ? 1 : 0)
        }
      }, 400)

      pollTimer = setInterval(async () => {
        try {
          const res = await fetch('/api/director/progress')
          if (!res.ok) return
          const st = await res.json()
          if (!st || !st.stage || st.stage === 'idle') return
          const mapIdx = { preparing: 0, calling_provider: 1, finishing: 2, done: 3 }
          const idx = mapIdx[st.stage] ?? 1
          applyState(st.percent || visualPercent, st.label || '', idx)
        } catch {
          // Ignore transient poll errors
        }
      }, 650)
    },

    finish(ok = true) {
      stopTimers()
      if (ok) {
        applyState(100, '生图完成，正在打开对比与水印工作台…', 4)
        setTimeout(() => {
          containerEl.hidden = true
        }, 420)
      } else {
        containerEl.hidden = true
      }
    },
  }
}

/**
 * Multi-mode Result Comparison & Watermark Studio controller for #q-modal.
 */
let studioState = null
let modalWired = false

function getWmUrl() {
  if (!studioState) return ''
  const { f, wmText, wmStyle, wmOpacity } = studioState
  const q = new URLSearchParams({
    text: wmText || '',
    style: wmStyle || 'diagonal',
    opacity: (Number(wmOpacity || 32) / 100).toFixed(2),
  })
  return `/api/director/result/${f.id}/watermark?${q.toString()}`
}

function getCompareUrl(mode = 'side_by_side') {
  if (!studioState) return ''
  return `/api/director/result/${studioState.f.id}/compare?mode=${encodeURIComponent(mode)}`
}

function updateDownloadLinks() {
  if (!studioState) return
  const baseName = (studioState.title || '成片').replace(/[\\/:*?"<>|]+/g, '_')
  const dlClean = document.getElementById('q-download')
  const dlWm = document.getElementById('rs-dl-wm')
  const dlCompare = document.getElementById('rs-dl-compare')

  if (dlClean) {
    dlClean.href = media(studioState.f.id)
    dlClean.download = `${baseName}_无水印原片.png`
  }
  if (dlWm) {
    dlWm.href = getWmUrl()
    dlWm.download = `${baseName}_水印样片.jpg`
  }
  if (dlCompare) {
    const hasSrc = Boolean(studioState.plan?.source)
    dlCompare.hidden = !hasSrc
    if (hasSrc) {
      dlCompare.href = getCompareUrl(studioState.mode === 'xhs' ? 'xhs_cover' : 'side_by_side')
      dlCompare.download = studioState.mode === 'xhs'
        ? `${baseName}_小红书对比封面.jpg`
        : `${baseName}_前后并排对比.jpg`
      dlCompare.textContent = studioState.mode === 'xhs' ? '下载小红书封面' : '下载对比图'
    }
  }
}

// Flat lays and worn garments do not align. Keep separate positions for the two panes.
function garmentLoupe(stage, state){
  const panes=[...stage.querySelectorAll('[data-loupe]')]
  const clamp=n=>Math.min(1,Math.max(0,n))
  const draw=()=>panes.forEach((pane,i)=>{
    const [x,y]=state.positions[i]
    pane.querySelector('img').style.transformOrigin=(100*x)+'% '+(100*y)+'%'
  })
  const reset=()=>{state.positions=[[.5,.5],[.5,.5]];draw()}
  stage.querySelector('[data-center]').onclick=reset
  panes.forEach((pane,i)=>{
    pane.tabIndex=0
    pane.setAttribute('aria-label',(i?'上身成片':'服装原图')+'，拖动或用方向键定位')
    let drag=null
    function shift(start,dx,dy){
      const img=pane.querySelector('img')
      const w=img.clientWidth,h=img.clientHeight
      if(!w||!h||!img.naturalWidth)return
      const scale=Math.min(w/img.naturalWidth,h/img.naturalHeight)*state.zoom
      // Avoid panning into the letterbox on narrow garments.
      function axis(value,distance,size,span){
        const range=Math.max(0,(span-size)/2)/(size*(state.zoom-1))
        return clamp(Math.min(.5+range,Math.max(.5-range,value-distance/(size*(state.zoom-1)))))
      }
      state.positions[i]=[axis(start[0],dx,w,img.naturalWidth*scale),axis(start[1],dy,h,img.naturalHeight*scale)]
      draw()
    }
    pane.onpointerdown=e=>{
      if(e.button!==0||drag)return
      pane.setPointerCapture(e.pointerId)
      drag={id:e.pointerId,x:e.clientX,y:e.clientY,start:state.positions[i]}
    }
    pane.onpointermove=e=>{
      if(drag?.id===e.pointerId)shift(drag.start,e.clientX-drag.x,e.clientY-drag.y)
    }
    pane.onlostpointercapture=()=>{drag=null}
    pane.onkeydown=e=>{
      const step={ArrowLeft:[32,0],ArrowRight:[-32,0],ArrowUp:[0,32],ArrowDown:[0,-32]}[e.key]
      if(step){e.preventDefault();shift(state.positions[i],...step)}
      if(e.key==='Home')reset()
    }
    const img=pane.querySelector('img')
    img.onload=()=>shift(state.positions[i],0,0)
    if(img.complete)img.onload()
  })
  draw()
}

function renderStage() {
  if (!studioState) return
  const stage = document.getElementById('rs-stage')
  const wmBar = document.getElementById('rs-wm-bar')
  const tabs = document.getElementById('rs-tabs')
  const { f, plan, mode } = studioState
  const garment=plan?.quick && plan.template_id==='ecom_04_apparel_model_swap'
  stage.classList.toggle('rs-garment',Boolean(garment && (mode==='loupe'||mode==='sbs')))
  const hasSource = Boolean(plan?.source)
  const beforeUrl = hasSource ? media(plan.source) : ''
  const afterUrl = media(f.id)

  tabs.querySelectorAll('.rs-tab').forEach(btn => {
    const m = btn.dataset.rsmode
    btn.classList.toggle('active', m === mode)
    const needsSource = m === 'slider' || m === 'sbs' || m === 'loupe' || m === 'xhs'
    btn.disabled = needsSource && !hasSource
  })

  wmBar.hidden = mode !== 'watermark'
  updateDownloadLinks()

  if (mode === 'slider' && hasSource) {
    stage.innerHTML = `
      <div class="rs-slider-wrap" id="rs-slider-wrap">
        <img class="rs-after-img" src="${afterUrl}" alt="成片">
        <div class="rs-before-clip" id="rs-before-clip">
          <img id="rs-before-img" src="${beforeUrl}" alt="原图">
        </div>
        <div class="rs-divider" id="rs-divider"><div class="rs-knob">⇄</div></div>
        <span class="rs-badge left">原图 BEFORE</span>
        <span class="rs-badge right">成片 AFTER</span>
      </div>
    `
    const wrap = stage.querySelector('#rs-slider-wrap')
    const clip = stage.querySelector('#rs-before-clip')
    const beforeImg = stage.querySelector('#rs-before-img')
    const afterImg = stage.querySelector('.rs-after-img')
    const divider = stage.querySelector('#rs-divider')

    const syncInnerSize = () => {
      const rect = afterImg.getBoundingClientRect()
      if (rect.width > 0 && rect.height > 0) {
        beforeImg.style.width = `${rect.width}px`
        beforeImg.style.height = `${rect.height}px`
      }
    }
    afterImg.onload = syncInnerSize
    requestAnimationFrame(syncInnerSize)

    const setRatio = clientX => {
      const rect = wrap.getBoundingClientRect()
      if (!rect.width) return
      const pct = Math.max(0, Math.min(100, ((clientX - rect.left) / rect.width) * 100))
      clip.style.width = `${pct}%`
      divider.style.left = `${pct}%`
    }

    let dragging = false
    wrap.onpointerdown = e => {
      dragging = true
      wrap.setPointerCapture(e.pointerId)
      setRatio(e.clientX)
    }
    wrap.onpointermove = e => {
      if (dragging) setRatio(e.clientX)
    }
    wrap.onpointerup = () => { dragging = false }
    wrap.onpointercancel = () => { dragging = false }
    return
  }

  if (mode === 'sbs' && hasSource) {
    stage.innerHTML = `
      <div class="rs-sbs-grid">
        <div class="rs-sbs-pane">
          <img src="${beforeUrl}" alt="原图">
          <span class="rs-badge left">原图 BEFORE</span>
        </div>
        <div class="rs-sbs-pane">
          <img src="${afterUrl}" alt="成片">
          <span class="rs-badge right">成片 AFTER</span>
        </div>
      </div>
    `
    return
  }

  if (mode === 'loupe' && hasSource) {
    const zoom = studioState.zoom || 2.2
    stage.innerHTML = `
      <div class="rs-zoom-shell">
        <div class="rs-zoom-controls">
          <span style="font-size:12px;color:#94a3b8;padding:0 6px;">${garment?'分别拖动原图与成片，对齐刺绣和五金':'同步放大倍率（移动鼠标联动检查毛孔 / 发丝 / 边缘）：'}</span>
          ${[1.5, 2.2, 3.5].map(z => `<button type="button" data-zoom="${z}" class="${z === zoom ? 'active' : ''}">${z}x</button>`).join('')}
        </div>
        <div class="rs-loupe-grid">
          <div class="rs-loupe-pane" data-loupe>
            <img src="${beforeUrl}" alt="原图放大" style="transform:scale(${zoom})">
            <span class="rs-badge left">原图 ${zoom}x</span>
          </div>
          <div class="rs-loupe-pane" data-loupe>
            <img src="${afterUrl}" alt="成片放大" style="transform:scale(${zoom})">
            <span class="rs-badge right">成片 ${zoom}x</span>
          </div>
        </div>
      </div>
    `
    const imgs = [...stage.querySelectorAll('.rs-loupe-pane img')]
    const panes = [...stage.querySelectorAll('[data-loupe]')]
    if(garment){
      const reset=document.createElement('button')
      reset.type='button';reset.dataset.center='';reset.textContent='双图居中'
      stage.querySelector('.rs-zoom-controls').append(reset)
      garmentLoupe(stage,studioState)
    }else panes.forEach(pane => {
      pane.onmousemove = e => {
        const rect = pane.getBoundingClientRect()
        const x = ((e.clientX - rect.left) / rect.width) * 100
        const y = ((e.clientY - rect.top) / rect.height) * 100
        imgs.forEach(im => { im.style.transformOrigin = `${x}% ${y}%` })
      }
    })
    stage.querySelectorAll('[data-zoom]').forEach(btn => {
      btn.onclick = () => {
        studioState.zoom = Number(btn.dataset.zoom)
        renderStage()
      }
    })
    return
  }

  if (mode === 'watermark') {
    const wmUrl = getWmUrl()
    stage.innerHTML = `<img id="q-result" class="rs-single-img" src="${wmUrl}" alt="水印预览">`
    return
  }

  if (mode === 'xhs' && hasSource) {
    const xhsUrl = getCompareUrl('xhs_cover')
    stage.innerHTML = `<img id="q-result" class="rs-single-img" src="${xhsUrl}" alt="小红书 3:4 对比封面">`
    return
  }

  // Fallback single view
  stage.innerHTML = `<img id="q-result" class="rs-single-img" src="${afterUrl}" alt="成片">`
}

function wireModalOnce() {
  if (modalWired) return
  modalWired = true

  document.getElementById('rs-tabs')?.addEventListener('click', e => {
    const btn = e.target.closest('.rs-tab')
    if (!btn || btn.disabled || !studioState) return
    studioState.mode = btn.dataset.rsmode
    renderStage()
  })

  const wmStyle = document.getElementById('rs-wm-style')
  const wmText = document.getElementById('rs-wm-text')
  const wmOpacity = document.getElementById('rs-wm-opacity')
  const wmOpVal = document.getElementById('rs-wm-op-val')
  const wmApply = document.getElementById('rs-wm-apply')

  const refreshWm = () => {
    if (!studioState) return
    studioState.wmStyle = wmStyle.value
    studioState.wmText = wmText.value.trim()
    studioState.wmOpacity = Number(wmOpacity.value)
    if (wmOpVal) wmOpVal.textContent = `${studioState.wmOpacity}%`
    if (studioState.mode === 'watermark') renderStage()
    else updateDownloadLinks()
  }

  wmStyle?.addEventListener('change', refreshWm)
  wmOpacity?.addEventListener('input', () => {
    if (wmOpVal) wmOpVal.textContent = `${wmOpacity.value}%`
  })
  wmOpacity?.addEventListener('change', refreshWm)
  wmApply?.addEventListener('click', refreshWm)
  wmText?.addEventListener('keydown', e => {
    if (e.key === 'Enter') {
      e.preventDefault()
      refreshWm()
    }
  })

  // Hold-to-compare Original button
  const cmpBtn = document.getElementById('q-compare')
  if (cmpBtn) {
    let savedMode = null
    const showBefore = () => {
      if (!studioState?.plan?.source) return
      savedMode = studioState.mode
      const stage = document.getElementById('rs-stage')
      stage.innerHTML = `<div style="position:relative;display:inline-block"><img class="rs-single-img" src="${media(studioState.plan.source)}" alt="原图"><span class="rs-badge left">正在查看原图 BEFORE</span></div>`
    }
    const restoreAfter = () => {
      if (savedMode !== null && studioState) {
        studioState.mode = savedMode
        savedMode = null
        renderStage()
      }
    }
    cmpBtn.onpointerdown = showBefore
    cmpBtn.onpointerup = restoreAfter
    cmpBtn.onpointerleave = restoreAfter
    cmpBtn.onpointercancel = restoreAfter
  }
}

export function openResultStudio({ f, plan, qa, title, defaultWatermark = '', initialMode = null, preferredWatermark = null }) {
  wireModalOnce()
  const hasSource = Boolean(plan?.source)
  const mode = initialMode || (hasSource ? 'slider' : 'watermark')
  const wmText = preferredWatermark?.text || defaultWatermark || 'AI 视觉工坊 · 样片预览'
  const wmStyle = preferredWatermark?.style || 'diagonal'

  studioState = {
    f,
    plan,
    qa,
    title: title || 'AI 成片',
    mode,
    zoom: 2.2,
    positions:[[.5,.5],[.5,.5]],
    wmText,
    wmStyle,
    wmOpacity: 32,
  }

  const wmStyleEl = document.getElementById('rs-wm-style')
  const wmTextEl = document.getElementById('rs-wm-text')
  const wmOpacityEl = document.getElementById('rs-wm-opacity')
  const wmOpValEl = document.getElementById('rs-wm-op-val')
  if (wmStyleEl) wmStyleEl.value = wmStyle
  if (wmTextEl) wmTextEl.value = wmText
  if (wmOpacityEl) wmOpacityEl.value = '32'
  if (wmOpValEl) wmOpValEl.textContent = '32%'

  const cmpBtn = document.getElementById('q-compare')
  if (cmpBtn) cmpBtn.hidden = !hasSource

  // Render QA Metric Pills
  const pillsEl = document.getElementById('rs-qa-pills')
  if (pillsEl) {
    const pills = []
    if (qa?.metrics) {
      const m = qa.metrics
      if (m.sharpness != null) {
        pills.push(`<span class="rs-pill ${m.sharpness >= 60 ? 'ok' : 'warn'}">清晰度 ${Math.round(m.sharpness)}</span>`)
      }
      if (m.brightness != null) {
        const okBright = m.brightness >= 45 && m.brightness <= 215
        pills.push(`<span class="rs-pill ${okBright ? 'ok' : 'warn'}">曝光 ${Math.round(m.brightness)}</span>`)
      }
      if (m.saturation != null) {
        pills.push(`<span class="rs-pill">色彩饱和 ${Math.round(m.saturation)}</span>`)
      }
    }
    if (qa?.protected) {
      const okProt = (qa.changed_protected || 0) === 0
      pills.push(`<span class="rs-pill ${okProt ? 'ok' : 'warn'}">保护区改动 ${qa.changed_protected} px</span>`)
    }
    if (hasSource) {
      pills.push(`<span class="rs-pill ok">支持 5 种对比与水印导出</span>`)
    }
    pillsEl.innerHTML = pills.join('')
  }

  renderStage()
}
