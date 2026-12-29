import {cover} from './quick-art.js'
import {createProgressTracker, openResultStudio} from './result-studio.js'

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
let data,selected,source,category='推荐',limit=24,busy=false,lastResult,catalogRequest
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
const engine=()=>({openai_gpt:'GPT Image',seedream:'Seedream'})[data?.engine]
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
function desk(){
  if(!selected)return
  $('name').textContent=selected.name
  $('code').textContent=selected.code
  $('desc').textContent=selected.summary
  $('person').hidden=!isHuman(selected)
  $('guide').textContent=({
    U:'上传一张宠物照片，尽量让眼睛和毛色清晰可见。',
    I:'上传室内或门店原照，画面尽量端正。',
    G:selected.code==='E04'?'上传服装平铺照，生成模特展示图。':'推荐浅色纯底商品照，方便自动保护商品。复杂背景可用自由创作手动选区。',
    Y:'上传食物或饮品实拍，保留原来的摆盘。',
    W:'建议用双人合照，单人照不会自动添加伴侣。',
    Z:'支持单人或合照，人物脸部要清晰。'
  })[selected.group]||'建议上传五官清晰、遮挡少的人像。'
  $('generate').disabled=!!data.engine&&!source
  $('generate').textContent=data.engine?'生成 1 张':'设置图片 API'
  $('price').textContent=data.engine?engine()+' · 使用云端额度，单次 1 张':'未配置图片 API，点击上方按钮设置。'
  $('original').hidden=$('replace').hidden=!source
  $('empty').hidden=!!source
  if(source)$('original').src=media(source)
  else $('original').removeAttribute('src')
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
  if(term)items=items.filter(t=>[t.name,t.code,t.summary,t.keywords,data.groups[t.group]].join(' ').toLowerCase().includes(term))
  else if(category==='推荐')items=data.featured.map(code=>items.find(t=>t.code===code)).filter(Boolean)
  else if(category==='收藏')items=items.filter(t=>favorites.has(t.id))
  else if(category==='最近')items=frequent
  else if(category!=='全部')items=items.filter(t=>t.group===category)
  $('filter').replaceChildren()
  for(const id of ['推荐','收藏','最近','全部',...Object.keys(data.groups)]){
    const b=button((id==='收藏'?'♡ ':'')+(data.groups[id]||id),()=>{
      if(busy)return
      category=id;limit=24;$('search').value='';list()
    })
    b.setAttribute('aria-pressed',!term&&category===id)
    $('filter').append(b)
  }
  $('count').textContent=term?'找到 '+items.length+' 款风格':'选风格，传照片，生成一张。共 '+data.items.length+' 款可选'
  $('list').replaceChildren()
  for(const t of items.slice(0,limit)){
    const card=document.createElement('article')
    card.dataset.id=t.id
    const choose=button('',()=>pick(t),'pick')
    choose.innerHTML='<div class="q-art">'+(t.id==='easy_u03'?'<img alt="GPT Image 实测样片" src="/static/samples/chelsea-openai_gpt.webp">':cover(t))+'</div><div class="q-label"><small></small><strong></strong><span></span></div>'
    choose.querySelector('small').textContent=t.code+' · '+data.groups[t.group]
    choose.querySelector('strong').textContent=t.name
    choose.querySelector('span').textContent=t.summary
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
    $('list').textContent=term?'没找到匹配项，换个关键词试试。':category==='收藏'?'点击风格卡的爱心，收藏常用模板。':'还没有使用记录。'
    $('list').append(button('查看全部',()=>{category='全部';$('search').value='';list()}))
  }
}
async function load(){
  if(busy)return
  catalogRequest=api('quick/catalog')
  try{
    data=await catalogRequest
    selected=byId(selected?.id)||data.items.find(t=>t.code==='R07')||data.items[0]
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
    source=(await api('series/upload',form)).id
    const review=await api('director/source/'+source).catch(()=>null)
    status(review?.tips[0]?'原图检查 · '+review.tips[0]:'已载入本机，点击生成才会发送照片。')
  })
}
$('drop').onclick=$('change').onclick=()=>$('file').click()
$('file').onchange=()=>{upload($('file').files[0]);$('file').value=''}
$('remove').onclick=()=>{source=null;desk();status('')}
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
  if(!data.engine){nav('settings');return}
  if(!source||!selected)return
  const req={
    source,
    template_id:selected.id,
    engine:data.engine,
    keep_pose:isHuman(selected)&&$('keep').checked,
    extra:$('note').value.trim(),
    retouch_level:isHuman(selected)?retouchLevel:'none',
    retouch_tags:isHuman(selected)?[...retouchTags]:[]
  }
  if(!confirm('使用 '+engine()+' 生成 1 张「'+selected.name+'」？将发送当前照片和风格要求，可能产生费用。'))return
  status('')
  progressTracker.start({
    sourceUrl:media(source),
    engineLabel:engine(),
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
  $('review').open=false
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
  $('reuse').disabled=plan.quick&&!data?.items.some(t=>t.id===plan.template_id)
  $('reuse').textContent=plan.quick?'再用这套':'载入原配方'
  openResultStudio({
    f,
    plan,
    qa,
    title,
    defaultWatermark:default_watermark||'',
    initialMode:opts.initialMode||null,
    preferredWatermark:opts.preferredWatermark||null
  })
  $('modal').showModal()
}
$('close').onclick=()=>$('modal').close()
$('reuse').onclick=()=>{
  const {plan}=lastResult
  $('modal').close()
  if(!plan.quick){
    nav('director')
    window.dispatchEvent(new CustomEvent('director-reuse',{detail:lastResult}))
    return
  }
  category='全部';$('search').value='';source=plan.source
  nav('quick');pick(byId(plan.template_id),false)
  $('note').value=plan.quick?plan.notes.split('。').slice(1).join('。'):''
  if(plan.quick)$('keep').checked=plan.framing.startsWith('优先保留')
  $('note').parentElement.open=!!$('note').value
  quick.scrollTop=0;status('已载入原图和风格，可更换照片。')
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
      const b=button('',()=>openResult(f).catch(e=>alert(e.message)),'q-work')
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
