import {cover} from './quick-art.js'
import {createProgressTracker, openResultStudio} from './result-studio.js?v=apparel3'

const $=id=>document.getElementById('q-'+id)
const quick=document.getElementById('view-quick')
const media=id=>'/api/series/image/'+id
const read=key=>JSON.parse(localStorage.getItem('easy-'+key)||'[]')
const write=(key,v)=>localStorage.setItem('easy-'+key,JSON.stringify(v))
const favorites=new Set(read('favorites'))
const nav=view=>document.querySelector('[data-view="'+view+'"]').click()
const status=(s,error=false)=>{
  $('status').textContent=s
  $('status').classList.toggle('error',error)
}
const button=(label,fn,cls='')=>{
  const b=document.createElement('button')
  b.className=cls;b.textContent=label;b.onclick=fn
  return b
}
function toast(msg, type='info'){
  const box=document.getElementById('toast-container')
  if(!box)return
  const el=document.createElement('div')
  el.className=`toast ${type}`
  el.textContent=msg
  box.append(el)
  setTimeout(()=>el.remove(),3200)
}
function appConfirm(title, message, okLabel='确认'){
  const dlg=document.getElementById('studio-confirm-modal')
  if(!dlg)return Promise.resolve(window.confirm(title+'\n'+message))
  dlg.querySelector('#sc-title').textContent=title
  dlg.querySelector('#sc-message').textContent=message
  dlg.querySelector('#sc-ok').textContent=okLabel
  return new Promise(resolve=>{
    const done=()=>{
      dlg.removeEventListener('close',done)
      resolve(dlg.returnValue==='ok')
    }
    dlg.returnValue='cancel'
    dlg.addEventListener('close',done)
    dlg.showModal()
  })
}

let data,selected,source,sourceInfo=null,macro='featured',subGroup='all',limit=24,busy=false,lastResult,catalogRequest
let activeEngine=localStorage.getItem('quick-engine')||''
let retouchLevel='natural'
const retouchTags=new Set(['brighten','clean_skin'])
const RETOUCH_PRESET_TAGS={
  none:[],
  natural:['brighten','clean_skin'],
  polished:['brighten','clean_skin','slim_face','slim_body','hair_volume'],
  glam:['brighten','clean_skin','slim_face','slim_body','makeup','hair_volume'],
}
const RETOUCH_HINTS={
  none:'原生态：完全保留原图肤色、脸型与体型，仅融合场景光线。',
  natural:'自然提气色：去除暗黄油光、淡化黑眼圈与法令纹，保留真实肤质与本人辨识度。',
  polished:'精致上镜：去黄提亮 + 微瘦脸收下颌 + 体态显瘦 + 高颅顶，一眼认出本人但明显更好看。',
  glam:'精修拉满：杂志级透亮好气色 + 明显瘦脸显瘦 + 清透精致妆容，最大化上镜颜值。',
}
function syncRetouchUI(){
  $('retouch-levels')?.querySelectorAll('[data-level]').forEach(btn=>{
    btn.setAttribute('aria-pressed',String(btn.dataset.level===retouchLevel))
  })
  $('retouch-tags')?.querySelectorAll('[data-tag]').forEach(btn=>{
    btn.setAttribute('aria-pressed',String(retouchTags.has(btn.dataset.tag)))
  })
  if($('retouch-hint'))$('retouch-hint').textContent=RETOUCH_HINTS[retouchLevel]||''
}
$('retouch-levels')?.addEventListener('click',e=>{
  const btn=e.target.closest('[data-level]')
  if(!btn||busy)return
  retouchLevel=btn.dataset.level
  retouchTags.clear()
  for(const t of RETOUCH_PRESET_TAGS[retouchLevel]||[])retouchTags.add(t)
  syncRetouchUI()
})
$('retouch-tags')?.addEventListener('click',e=>{
  const btn=e.target.closest('[data-tag]')
  if(!btn||busy)return
  const tag=btn.dataset.tag
  if(retouchTags.has(tag))retouchTags.delete(tag);else retouchTags.add(tag)
  if(retouchLevel==='none'&&retouchTags.size)retouchLevel='natural'
  syncRetouchUI()
})
syncRetouchUI()

const byId=id=>data.items.find(t=>t.id===id)
const isHuman=t=>!['G','Y','I','U'].includes(t.group)
const currentEngineObj=()=>{
  if(!data?.engines?.length)return null
  return data.engines.find(e=>e.id===activeEngine&&e.configured)
    ||data.engines.find(e=>e.id===data.engine&&e.configured)
    ||data.engines.find(e=>e.configured&&e.id!=='mock')
    ||data.engines.find(e=>e.id==='mock')
    ||null
}
function syncEngineSelect(){
  const sel=$('engine')
  if(!sel||!data?.engines)return
  const picked=currentEngineObj()
  if(picked)activeEngine=picked.id
  sel.replaceChildren()
  for(const e of data.engines){
    const opt=new Option(
      `${e.configured?'●':'○'} ${e.label}${e.configured?'':' (未配置)'}`,
      e.id,
      false,
      e.id===activeEngine
    )
    opt.disabled=!e.configured
    sel.append(opt)
  }
}
$('engine')?.addEventListener('change',()=>{
  activeEngine=$('engine').value
  localStorage.setItem('quick-engine',activeEngine)
  desk()
})

async function api(url,body){
  const form=body instanceof FormData
  const response=await fetch('/api/'+url,body?{method:'POST',headers:form?{}:{'Content-Type':'application/json'},body:form?body:JSON.stringify(body)}:{})
  if(!response.ok){
    const detail=(await response.json().catch(()=>({}))).detail
    throw Error(typeof detail==='string'?detail:'操作失败，请确认本地工作台已启动并检查文件格式')
  }
  return response.json()
}
async function work(fn){
  if(busy)return
  busy=true
  $('controls').disabled=true
  quick.classList.add('busy')
  try{await fn()}catch(e){status(e.message,true)}
  finally{busy=false;$('controls').disabled=false;quick.classList.remove('busy');desk()}
}
function apparelHint(){
  $('focusRow').hidden=$('apparelMode').value!=='studio'
  $('apparelHint').textContent=$('apparelMode').value==='studio'
    ?'用真实光影、自然发丝和面料垂感表现成年模特。优先还原服装，生成后请对照原图检查细节。'
    :'沿用原版构图和光线，适合复用以前满意的画册风格。'
}
$('apparelMode').onchange=apparelHint
function desk(){
  if(!selected)return
  const eng=currentEngineObj()
  $('name').textContent=selected.name
  $('code').textContent=selected.code
  $('desc').textContent=selected.summary
  $('person').hidden=!isHuman(selected)
  $('apparel').hidden=!selected.apparel_studio
  apparelHint()
  $('guide').textContent=({
    U:'上传一张宠物照片，尽量让眼睛和毛色清晰可见。',
    I:'上传室内或门店原照，画面尽量端正。',
    G:selected.code==='E04'?'只需一张平铺、挂拍或人台照，请拍全领口、袖口和下摆。':'推荐浅色纯底商品照，方便自动保护商品。复杂背景可用自由创作手动选区。',
    Y:'上传食物或饮品实拍，保留原来的摆盘。',
    W:'建议用双人合照，单人照不会自动添加伴侣。',
    Z:'支持单人或合照，人物脸部要清晰。'
  })[selected.group]||'建议上传五官清晰、遮挡少的人像。'
  const ready=!!eng&&eng.configured
  const isMock=eng?.id==='mock'
  $('generate').disabled=ready&&!source
  $('generate').textContent=ready?(isMock?'用 Mock 演示生成 1 张':'生成 1 张'):'前往配置图片 API'
  $('price').textContent=ready
    ?(isMock?'本地演示模式 · 零成本联调':'当前引擎：'+eng.label+' · 建议价 ¥'+Number(selected.price_cny||7.9).toFixed(1)+'/张')
    :'未配置云端 API，点击上方按钮前往设置。'
  $('original').hidden=$('replace').hidden=!source
  $('empty').hidden=!!source
  $('drop').classList.toggle('has-photo',!!source)
  if(source){
    $('original').src=media(source)
    const metaBox=$('file-meta')
    if(metaBox){
      if(sourceInfo){
        const kb=sourceInfo.size>=1048576?(sourceInfo.size/1048576).toFixed(1)+' MB':Math.max(1,Math.round(sourceInfo.size/1024))+' KB'
        const dims=sourceInfo.width&&sourceInfo.height?`${sourceInfo.width}×${sourceInfo.height}`:''
        const tip=sourceInfo.tip||''
        metaBox.replaceChildren()
        const nameEl=document.createElement('strong');nameEl.textContent=sourceInfo.name||'已选照片';nameEl.title=sourceInfo.name||''
        const subEl=document.createElement('small');subEl.textContent=[dims,kb,tip?'⚠ '+tip:'✓ 已就绪'].filter(Boolean).join(' · ')
        if(tip)subEl.classList.add('warn')
        metaBox.append(nameEl,subEl)
      }else{
        metaBox.textContent='已载入原照'
      }
    }
  }else{
    $('original').removeAttribute('src')
    if($('file-meta'))$('file-meta').replaceChildren()
  }
}
function pick(t,scroll=true){
  if(busy||!t)return
  selected=t
  $('keep').checked=!['Q','A','J','Z','W','C','M'].includes(t.group)
  status('');desk()
  for(const card of $('list').children)card.querySelector('.pick')?.setAttribute('aria-pressed',card.dataset.id===t.id)
  if(scroll&&window.matchMedia('(max-width: 760px)').matches)quick.querySelector('.quick-desk').scrollIntoView({block:'start'})
}
function list(){
  if(!data)return
  const term=$('search').value.trim().toLowerCase()
  const frequent=read('recent').map(byId).filter(Boolean)
  let items=data.items
  if(term){
    items=items.filter(t=>[t.name,t.code,t.summary,t.keywords,data.groups[t.group],t.macro_label].join(' ').toLowerCase().includes(term))
  }else if(macro==='featured'){
    items=data.featured.map(code=>items.find(t=>t.code===code)).filter(Boolean)
  }else if(macro==='fav'){
    items=items.filter(t=>favorites.has(t.id))
  }else if(macro==='recent'){
    items=frequent
  }else if(macro!=='all'){
    items=items.filter(t=>t.macro===macro)
  }

  // Primary row: clean unified macro categories (only 9 pills instead of 21!)
  $('filter').replaceChildren()
  const macroTabs=[
    ['featured',`★ 精选 (${data.featured.length})`],
    ...(data.macros||[]).map(m=>[m.id,m.label]),
    ['fav','♡ 收藏'],
    ['recent','最近'],
    ['all',`全部 (${data.items.length})`],
  ]
  for(const [id,label] of macroTabs){
    const b=button(label,()=>{
      if(busy)return
      macro=id;subGroup='all';limit=24;$('search').value='';list()
    })
    b.setAttribute('aria-pressed',!term&&macro===id)
    $('filter').append(b)
  }

  // Secondary contextual sub-group row only when browsing a specific macro category
  let subBar=document.getElementById('q-subfilter')
  if(!subBar){
    subBar=document.createElement('div')
    subBar.id='q-subfilter'
    subBar.className='q-subfilter'
    $('filter').after(subBar)
  }
  const availableSubs=!term&&!['featured','fav','recent','all'].includes(macro)
    ?[...new Set(items.map(t=>t.group))]
    :[]
  if(availableSubs.length>1){
    subBar.hidden=false
    subBar.replaceChildren()
    const allB=button('全部子项',()=>{subGroup='all';limit=24;list()})
    allB.setAttribute('aria-pressed',subGroup==='all')
    subBar.append(allB)
    for(const gid of availableSubs){
      const b=button(data.groups[gid]||gid,()=>{subGroup=gid;limit=24;list()})
      b.setAttribute('aria-pressed',subGroup===gid)
      subBar.append(b)
    }
    if(subGroup!=='all')items=items.filter(t=>t.group===subGroup)
  }else{
    subBar.hidden=true
    subBar.replaceChildren()
  }

  $('count').textContent=term
    ?`找到 ${items.length} 款风格`
    :macro==='featured'
      ?`当前展示精选爆款 ${items.length} 款（全库共 ${data.items.length} 款，可切换「全部」浏览）`
      :`共 ${items.length} 款风格，传照片即可单张出图`

  $('list').replaceChildren()
  for(const t of items.slice(0,limit)){
    const card=document.createElement('article')
    card.dataset.id=t.id
    const choose=button('',()=>pick(t),'pick')
    const hasSample=!!t.sample_url
    const artHtml=hasSample
      ?`<img alt="${t.name} 实测样片" loading="lazy" src="${t.sample_url}"><span class="q-sample-tag real">样片</span>`
      :`${cover(t)}<span class="q-sample-tag">示意</span>`
    choose.innerHTML=`<div class="q-art">${artHtml}</div><div class="q-label"><small></small><strong></strong><span></span></div>`
    choose.querySelector('.q-label small').textContent=`${t.code} · ${data.groups[t.group]||t.macro_label} · ¥${Number(t.price_cny||7.9).toFixed(1)}`
    choose.querySelector('.q-label strong').textContent=t.name
    choose.querySelector('.q-label span').textContent=t.summary
    choose.setAttribute('aria-pressed',selected?.id===t.id)
    const star=button(favorites.has(t.id)?'♥':'♡',()=>{
      if(favorites.has(t.id))favorites.delete(t.id);else favorites.add(t.id)
      write('favorites',[...favorites]);list()
    },'q-star')
    star.setAttribute('aria-label','收藏 '+t.name)
    star.setAttribute('aria-pressed',favorites.has(t.id))
    card.append(choose,star);$('list').append(card)
  }
  $('more').hidden=items.length<=limit
  if(!items.length){
    $('list').textContent=term?'没找到匹配项，换个关键词试试。':macro==='fav'?'点击风格卡的爱心，收藏常用模板。':'还没有使用记录。'
    $('list').append(button('回到精选',()=>{macro='featured';subGroup='all';$('search').value='';list()}))
  }
}
async function load(){
  if(busy)return
  catalogRequest=api('quick/catalog')
  try{
    data=await catalogRequest
    syncEngineSelect()
    selected=byId(selected?.id)||data.items.find(t=>t.code==='S01')||data.items[0]
    list();desk()
  }catch(e){
    $('list').replaceChildren('模板加载失败。',button('重新加载',load))
    status(e.message,true)
  }
}
$('search').oninput=()=>{limit=24;list()}
$('more').onclick=()=>{limit+=24;list()}
function upload(file){
  if(!file)return
  return work(async()=>{
    if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>20*1024*1024)
      throw Error('请使用 20 MB 以内的 JPG、PNG 或 WebP。')
    status('正在读取照片…')
    const form=new FormData()
    form.append('file',file)
    const up=await api('series/upload',form)
    source=up.id
    const review=await api('director/source/'+source).catch(()=>null)
    sourceInfo={
      name:file.name||'粘贴图片',
      size:file.size||0,
      width:up.width||review?.metrics?.width||0,
      height:up.height||review?.metrics?.height||0,
      tip:review?.tips?.[0]||'',
    }
    status(review?.tips[0]?'原图检查 · '+review.tips[0]:'已载入本机，点击生成才会发送照片。')
  })
}
$('drop').onclick=$('change').onclick=()=>$('file').click()
$('file').onchange=()=>{upload($('file').files[0]);$('file').value=''}
$('remove').onclick=()=>{source=null;sourceInfo=null;desk();status('')}
quick.ondragover=e=>{e.preventDefault();$('drop').classList.add('over')}
quick.ondragleave=()=>$('drop').classList.remove('over')
quick.ondrop=e=>{e.preventDefault();$('drop').classList.remove('over');upload(e.dataTransfer.files[0])}
document.addEventListener('paste',e=>{
  if(quick.classList.contains('active')&&!$('modal').open&&e.clipboardData.files.length){
    e.preventDefault();upload(e.clipboardData.files[0])
  }
})
const progressTracker=createProgressTracker($('progress'))
$('generate').onclick=()=>work(async()=>{
  const eng=currentEngineObj()
  if(!eng||!eng.configured){nav('settings');return}
  if(!source||!selected)return
  const req={
    source,
    template_id:selected.id,
    ...(selected.apparel_studio?{
      apparel_mode:$('apparelMode').value,
      apparel_focus:$('apparelMode').value==='studio'?$('apparelFocus').value:'balanced'
    }:{}),
    engine:eng.id,
    keep_pose:isHuman(selected)&&$('keep').checked,
    extra:$('note').value.trim(),
    retouch_level:isHuman(selected)?retouchLevel:'none',
    retouch_tags:isHuman(selected)?[...retouchTags]:[]
  }
  if(eng.id!=='mock'){
    const apparelSummary=selected.apparel_studio
      ?'仅发送一张服装原图。'+(req.apparel_mode==='studio'
          ?'真人棚拍，重点核对「'+$('apparelFocus').selectedOptions[0].textContent+'」。'
          :'使用原版画册。')
      :''
    const ok=await appConfirm(
      `确认生成 · ${selected.name}`,
      apparelSummary+`将使用「${eng.label}」处理当前照片并生成 1 张成片，会消耗对应云端额度。`,
      '立即生成'
    )
    if(!ok)return
  }
  status('')
  progressTracker.start({
    sourceUrl:media(source),
    engineLabel:eng.label,
    title:selected.name
  })
  try{
    const f=await api('quick/run',req)
    progressTracker.finish(true)
    write('recent',[req.template_id,...read('recent').filter(id=>id!==req.template_id)].slice(0,24))
    status(f.reused?'已找到相同成片，未再次调用 API。':'已保存至「我的成片」。')
    list()
    await openResult(f,{
      initialMode:$('wm-default')?.checked?'watermark':'slider',
      preferredWatermark:{
        text:$('wm-text')?.value.trim()||'',
        style:$('wm-style')?.value||'diagonal'
      }
    })
  }catch(e){
    progressTracker.finish(false)
    throw e
  }
})
export async function openResult(f,opts={}){
  await catalogRequest?.catch(()=>{})
  const {plan,qa,default_watermark,pipeline,run_id}=await api('director/result/'+f.id)
  lastResult={f,plan,pipeline,run_id}
  $('archive').onclick=()=>window.dispatchEvent(new CustomEvent('studio-archive',{detail:[f.id]}))
  const title=qa.preset||data?.items.find(t=>t.id===plan.template_id)?.name||'自由创作'
  $('result-name').textContent=title
  $('meta').textContent=f.width+' × '+f.height+' · '+(f.model||'本地处理')+(qa.protected?' · 保护区改动 '+qa.changed_protected+' 像素':'')
  $('review').hidden=!qa.metrics
  $('review').open=Boolean(qa.changed_protected || qa.tips?.length)
  $('verdict').textContent='画质与效果 · '+(qa.tips?.[0]||'未发现明显的曝光或清晰度问题')
  $('effects').textContent=[(qa.effects||[]).join('，'),qa.check].filter(Boolean).join('。')
  $('tips').replaceChildren(...(qa.tips||[]).slice(1).map(tip=>{
    const li=document.createElement('li');li.textContent=tip;return li
  }))
  $('advice').textContent=qa.suggestion?'调整建议　'+qa.suggestion:''
  $('apply').hidden=!qa.suggestion
  $('apply').onclick=()=>{
    $('modal').close();nav('director')
    window.dispatchEvent(new CustomEvent('director-suggest',{detail:{source:f.id,plan,notes:qa.suggestion}}))
  }
  const apparel=plan.quick&&data?.items.some(t=>t.id===plan.template_id&&t.apparel_studio)
  $('fitReview').hidden=!apparel
  if(apparel)$('meta').textContent+=plan.apparel_mode==='studio'?' · 真人棚拍':' · 原版画册'
  $('reuse').disabled=plan.quick&&!data?.items.some(t=>t.id===plan.template_id)
  $('reuse').textContent=plan.quick?'再用这套':'载入原配方'
  const setSampleBtn=$('set-sample')
  if(setSampleBtn){
    setSampleBtn.hidden=!plan.template_id
    setSampleBtn.onclick=async()=>{
      try{
        await api(`templates/${plan.template_id}/sample`,{source_type:'series',source_id:f.id})
        toast('已设为该模板的真实样片封面！','success')
        await load()
      }catch(e){toast(e.message,'err')}
    }
  }
  openResultStudio({
    f,
    plan,
    qa,
    title,
    defaultWatermark:default_watermark||'',
    initialMode:apparel&&(!opts.initialMode||opts.initialMode==='slider')?'sbs':opts.initialMode||null,
    preferredWatermark:opts.preferredWatermark||null
  })
  $('modal').showModal()
}
$('close').onclick=()=>$('modal').close()
$('reuse').onclick=()=>restoreRecipe()
for(const button of $('fitReview').querySelectorAll('[data-fix]')){
  button.onclick=()=>restoreRecipe(button.dataset.fix)
}
function restoreRecipe(focus){
  const {plan}=lastResult
  $('modal').close()
  if(!plan.quick){
    nav('director')
    window.dispatchEvent(new CustomEvent('director-reuse',{detail:lastResult}))
    return
  }
  if(source!==plan.source)sourceInfo=null
  macro='all';subGroup='all';$('search').value='';source=plan.source
  nav('quick');pick(byId(plan.template_id),false)
  $('note').value=plan.quick?plan.notes.split('。').slice(1).join('。'):''
  if(selected?.apparel_studio){
    $('apparelMode').value=focus?'studio':plan.apparel_mode||'classic'
    $('apparelFocus').value=focus||plan.apparel_focus||'balanced'
    apparelHint()
  }
  if(plan.quick)$('keep').checked=plan.framing.startsWith('优先保留')
  $('note').parentElement.open=!!$('note').value
  quick.scrollTop=0
  if(focus){
    const label=$('apparelFocus').selectedOptions[0].textContent
    status('已从服装原图载入「'+label+'」。尚未生成，请核对引擎和费用后再提交。')
    $('apparelFocus').focus()
  }else status('已载入原图和风格，可更换照片。')
}
$('refine').onclick=()=>{
  $('modal').close();nav('director')
  window.dispatchEvent(new CustomEvent('director-edit',{detail:{source:lastResult.f.id,plan:lastResult.plan}}))
}
$('new').onclick=()=>nav('quick')
async function history(){
  try{
    await catalogRequest
    const {items}=await api('director/history')
    $('history').replaceChildren()
    if(!items.length)$('history').textContent='生成的作品会保存在这里。'
    for(const f of items){
      const b=button('',()=>openResult(f).catch(e=>toast(e.message,'err')),'q-work')
      const img=new Image();img.src=media(f.id);img.loading='lazy';img.alt='查看成片'
      const meta=document.createElement('div');meta.className='q-work-meta'
      const label=document.createElement('strong')
      label.textContent=(byId(f.template_id)?.name||'自由创作')+(f.mix_id?' + '+(byId(f.mix_id)?.name||'搭配预设'):'')
      const badge=document.createElement('span');badge.className='q-work-badge';badge.textContent='对比/水印'
      meta.append(label,badge)
      b.append(img,meta);$('history').append(b)
    }
  }catch(e){$('history').textContent='成片载入失败，请重新打开。'}
}
window.addEventListener('quick-open',load)
window.addEventListener('gallery-open',history)
load()
if(['orders','gallery','settings','templates','growth','workflows'].includes(location.hash.slice(1)))nav(location.hash.slice(1))
