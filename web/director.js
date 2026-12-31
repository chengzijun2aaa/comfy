import {assistantPanel,mountAssistant} from './assistant.js'
import {mountPipeline} from './pipeline.js?v=090-delivery'
import {cover} from './quick-art.js'
import {openResult} from './quick.js'
import {flowPanel,mixPanel,wireWorkflow} from './director-flow.js?v=easy1'
import {createProgressTracker} from './result-studio.js'

const el=document.querySelector('#view-director')
const $=id=>el.querySelector('#dc-'+id)
const imageUrl=id=>'/api/series/image/'+id
const ranges={
 warmth:['冷暖',-.25,.25,0],light:['亮度',.5,1.5,1],contrast:['对比度',.5,1.5,1],color:['饱和度',0,2,1],detail:['锐度',0,2,1],
 edge:['选区向内羽化 · px',0,20,0,1],blend:['AI 成片混合比例',0,1,1],
 face:['人脸参考',.1,1.5,.83],pose:['骨架约束',.1,1.5,.95],outfit_weight:['服装参考',0,1.5,.52],
 scene_weight:['环境参考',0,1.5,.35],steps:['采样步数',1,60,26,1],cfg:['引导强度',1,14,6,.1],denoise:['重绘幅度',.01,1,.32]
}
const controls=keys=>keys.split(' ').map(k=>{
 const [title,min,max,value,step=.01]=ranges[k]
 return `<label><output></output>${title}<input type="range" id="dc-${k}" min="${min}" max="${max}" step="${step}" value="${value}"></label>`
}).join('')

const referenceSlots=[
  ['pose_image','姿势','M12 5a2 2 0 1 1 0-4 2 2 0 0 1 0 4ZM4 7l8 2 8-2M12 9v5m-5 8 5-8 5 8'],
  ['outfit_image','服装','M8 3 2 6l2 6 3-1v10h10V11l3 1 2-6-6-3a4 4 0 0 1-8 0Z'],
  ['scene_image','场景','M3 19 10 8l4 6 3-4 5 9H3ZM17 6a2 2 0 1 1 0-4 2 2 0 0 1 0 4Z']
]
const keepOptions={face:'人脸',pose:'姿势',outfit:'服装',background:'背景'}
const icon=path=>`<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg>`
const sparkle=icon('M10 4c1 6 2 7 8 8-6 1-7 2-8 8-1-6-2-7-8-8 6-1 7-2 8-8ZM19 2v6m-3-3h6')
const file=k=>`<input hidden id="dc-file-${k}" type="file" accept="image/png,image/jpeg,image/webp">`
const slot=([key,title,path])=>`<div class="dc-ref" id="dc-slot-${key}">
  ${file(key)}<button data-upload="${key}" aria-label="上传${title}参考图">${icon(path)}${title}<span>＋</span><img id="dc-photo-${key}" hidden alt="${title}参考"></button>
  <button data-remove="${key}" aria-label="移除${title}参考图" hidden>×</button></div>`

el.innerHTML=`<div class="dir">
<header><button id="dc-board" style="float:right" disabled>无限画布 · 一键修图</button><h1>自由创作</h1><p>上传一张照片即可生成，也可以选个预设换种风格。</p></header>
<fieldset id="dc-active" disabled>
${flowPanel}
<div class="dc-grid">
<section class="dc-material">
  <div class="dc-row"><h2>主图</h2><div id="dc-actions" hidden>
    <button id="dc-paint">局部涂抹</button><button data-upload="source">更换</button><button id="dc-remove">移除</button>
  </div></div>
  ${file('source')}
  <div class="dc-stage" id="dc-stage">
    <button id="dc-empty" data-upload="source">
      ${icon('M19 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h7M3 17l5-5 4 4 2-2 5 5M18 2v8m-4-4h8M8 9h.01')}
      <strong>点击上传主图</strong><span>或拖入、粘贴照片</span><small>JPG / PNG / WebP　最多 20 MB</small>
    </button>
    <div class="dc-surface" hidden id="dc-surface"><img id="dc-img" alt="主图"><canvas id="dc-mask"></canvas></div>
  </div>
  <div id="dc-masktools" hidden>
    <p id="dc-hint"></p>
    <div class="dc-tools"><button id="dc-draw">涂抹</button><button id="dc-erase">橡皮</button><button id="dc-undo">撤销</button><button id="dc-clear">清空</button>
    <label>笔刷<input type="range" min="1" max="30" value="6" id="dc-width"></label></div>
  </div>
  <details id="dc-review" hidden><summary id="dc-reviewTitle"></summary><p id="dc-reviewBody"></p></details>
  ${assistantPanel}
  <section id="dc-refs"><h3>参考图 <small>选填</small></h3>
    <div class="dc-reference">${referenceSlots.map(slot).join('')}</div>
    <small id="dc-refHint" hidden></small>
  </section>
</section>
<section class="dc-create">
  <div class="dc-row"><h2>效果预设</h2>
    <label class="dc-all">全部预设 ⌄<select aria-label="全部预设" id="dc-template_id"></select></label>
  </div>
  <div id="dc-featured"></div>
  <p id="dc-guide"></p>
  ${mixPanel}
  <button id="dc-extraToggle" aria-expanded="false" aria-controls="dc-extra">补充要求与保留选项 <small>选填</small></button>
  <div id="dc-extra">
  <label class="dc-prompt" for="dc-notes">补充要求 <small>选填</small></label>
  <textarea id="dc-notes" maxlength="500" rows="3" placeholder="例如，换成白色连衣裙，背景是日落时的海边"></textarea>
  <div id="dc-keep">${Object.entries(keepOptions).map(([k,v])=>`<label><input id="dc-keep-${k}" type="checkbox">保留${v}</label>`).join('')}</div>
  <div class="retouch-box" id="dc-retouch-box" style="margin-top:12px">
    <div class="retouch-head">
      <span>✦ 人像精修与颜值微调</span>
      <small>不换脸 · 告别黄脸显胖</small>
    </div>
    <div class="retouch-levels" id="dc-retouch-levels">
      <button type="button" class="retouch-level-btn" data-level="none" aria-pressed="false">原生态</button>
      <button type="button" class="retouch-level-btn" data-level="natural" aria-pressed="true">自然提气色</button>
      <button type="button" class="retouch-level-btn" data-level="polished" aria-pressed="false">精致上镜</button>
      <button type="button" class="retouch-level-btn" data-level="glam" aria-pressed="false">精修拉满</button>
    </div>
    <div class="retouch-tags" id="dc-retouch-tags">
      <button type="button" class="retouch-tag-btn" data-tag="brighten" aria-pressed="true">✨ 去黄提亮</button>
      <button type="button" class="retouch-tag-btn" data-tag="clean_skin" aria-pressed="true">💧 去瑕淡纹</button>
      <button type="button" class="retouch-tag-btn" data-tag="slim_face" aria-pressed="false">💎 微瘦脸/下颌线</button>
      <button type="button" class="retouch-tag-btn" data-tag="slim_body" aria-pressed="false">🌿 显瘦/体态优化</button>
      <button type="button" class="retouch-tag-btn" data-tag="makeup" aria-pressed="false">💄 清透淡妆</button>
      <button type="button" class="retouch-tag-btn" data-tag="hair_volume" aria-pressed="false">☁️ 高颅顶顺发</button>
    </div>
    <p class="retouch-hint" id="dc-retouch-hint">自然提气色：去除暗黄油光、淡化黑眼圈与法令纹，保留真实肤质与本人辨识度。</p>
  </div>
  </div>
  <details id="dc-advanced">
    <summary>${icon('M3 6h4m4 0h10M3 18h10m4 0h4M7 4h4v4H7zm6 12h4v4h-4z')}高级设置<span id="dc-summary"></span></summary>
    <div class="dc-options">
      <div class="dc-pair">
        <label id="dc-ratioBox">画幅<select id="dc-ratio">${['3:4','2:3','4:5','1:1','3:2','4:3'].map(v=>`<option>${v}</option>`).join('')}</select></label>
        <label id="dc-qualityBox">画质<select id="dc-quality"><option value="low">草稿</option><option value="medium" selected>标准</option><option value="high">高清</option></select></label>
      </div>
      <div class="dc-pair">
        <label>生成引擎<select id="dc-engine"><option value="openai_gpt">GPT Image</option><option value="gemini">Google Gemini</option><option value="flux_fal">FLUX (fal.ai)</option><option value="seedream">Seedream</option><option value="qwen_wan">Qwen / 万相 Wan</option><option value="runninghub">RunningHub</option><option value="mock">Mock 演示</option></select></label>
        <button id="dc-settings">引擎设置</button>
      </div>
      <div class="dc-pair">
        <label>创作类型<select id="dc-flow"><option value="portrait">人像</option><option value="daily">日常</option><option value="product">商业摄影</option></select></label>
        <label>处理方式<select id="dc-mode"><option value="auto">整图创作</option><option value="edit">局部精修</option><option value="compose">姿势参考</option></select></label>
      </div>
      <div id="dc-rh">
        <label>云端工作流 ID<input id="dc-workflow_id" maxlength="100"></label>
        <label>固定种子<input type="number" id="dc-seed" min="0" max="2147483647" value="352906"></label>
        <div id="dc-weights">${controls('face pose outfit_weight scene_weight')}</div>
        <div id="dc-denoiseBox">${controls('denoise')}</div>${controls('steps cfg')}
        <a id="dc-graph" download>下载节点 JSON</a>
      </div>
      <details id="dc-styleBox"><summary>风格与细节</summary>
        <label>场景与光线<input id="dc-scene" maxlength="500"></label>
        <label id="dc-outfitBox">服装与造型<input id="dc-outfit" maxlength="500"></label>
        <label>构图与景别<input id="dc-framing" maxlength="500"></label>
        <label>风格描述<textarea id="dc-style" rows="4" maxlength="6000"></textarea></label>
        <label>避免内容<textarea id="dc-negative" rows="3" maxlength="3000"></textarea></label>
      </details>
      <details id="dc-tone"><summary>选区与调色</summary>
        <div id="dc-auto"><label>纯色背景容差<input type="range" min="1" max="110" value="30" id="dc-tolerance"></label>
        <button id="dc-extract">重新识别商品</button></div>
        <label>导入黑白蒙版，白色代表涂抹区域<input id="dc-maskfile" type="file" accept="image/png,image/jpeg"></label>
        <button id="dc-invert">反选</button>
        ${controls('light contrast color detail warmth edge blend')}
      </details>
      <details id="dc-recipes"><summary>配方与备份</summary>
        <label>载入配方<select id="dc-plans"></select></label>
        <label>配方名称<input id="dc-name" maxlength="70"></label>
        <div class="dc-tools"><button id="dc-save">保存新版本</button><button id="dc-pack">备份配方与素材</button></div>
        <label>从 ZIP 恢复<input type="file" id="dc-unpack" accept=".zip"></label>
      </details>
      <div class="dc-tools"><button id="dc-preview">预览画幅</button><button id="dc-local">保存本地精修</button></div>
      <div id="dc-sample" hidden><small id="dc-caption"></small><img id="dc-draft" alt="本地预览"></div>
    </div>
  </details>
  <div class="wm-quick-box" style="margin-bottom:12px">
    <label class="wm-quick-toggle">
      <span><input id="dc-wm-default" type="checkbox"> 生图后默认打开水印预览</span>
      <span class="q-work-badge">支持 3 种水印</span>
    </label>
    <div class="wm-quick-inputs">
      <input id="dc-wm-text" type="text" maxlength="40" placeholder="水印文案（留空用默认）">
      <select id="dc-wm-style" aria-label="水印样式">
        <option value="diagonal">斜向满屏</option>
        <option value="corner">角标落款</option>
        <option value="frame">胶片画框</option>
      </select>
    </div>
  </div>
  <button id="dc-render">${sparkle}生成图片</button>
  <small id="dc-conn"></small>
  <div id="dc-progress" class="gen-progress-card" hidden></div>
</section>
</div></fieldset><div id="dc-msg" role="status"></div></div>`

let noticeTimer
const msg=(s,error=false)=>{
  clearTimeout(noticeTimer)
  $('msg').textContent=s
  $('msg').classList.toggle('error',error)
  if(s&&!s.endsWith('…'))noticeTimer=setTimeout(()=>msg(''),error?9000:5500)
}
$('extraToggle').onclick=()=>{
  const toggle=$('extraToggle')
  toggle.setAttribute('aria-expanded',toggle.getAttribute('aria-expanded')!=='true')
}
let dcRetouchLevel='natural'
const dcRetouchTags=new Set(['brighten','clean_skin'])
const DC_RETOUCH_PRESETS={
  none:{tags:[],text:'',hint:'原生态：完全保留原图肤色、脸型与体型，仅融合场景光线。'},
  natural:{tags:['brighten','clean_skin'],text:'自然提气色精修：柔和去除面部暗沉发黄与油光，肤色均匀透亮，淡化黑眼圈与法令纹，保留真实毛孔与本人辨识度。',hint:'自然提气色：去除暗黄油光、淡化黑眼圈与法令纹，保留真实肤质与本人辨识度。'},
  polished:{tags:['brighten','clean_skin','slim_face','slim_body','hair_volume'],text:'精致上镜精修：去黄提亮好气色，适度瘦脸收紧下颌线、淡化双下巴，轻度显瘦优化体态与高颅顶，保留本人辨识度不换脸。',hint:'精致上镜：去黄提亮 + 微瘦脸收下颌 + 体态显瘦 + 高颅顶，一眼认出本人但明显更好看。'},
  glam:{tags:['brighten','clean_skin','slim_face','slim_body','makeup','hair_volume'],text:'商业杂志级高定上镜精修：透亮奶油好肤质、明显瘦脸收下颌、体态显瘦拉长比例、清透精致妆容，最大化颜值同时保留本人核心神韵。',hint:'精修拉满：杂志级透亮好气色 + 明显瘦脸显瘦 + 清透精致妆容，最大化上镜颜值。'},
}
const DC_RETOUCH_TAG_TEXT={
  brighten:'去黄提亮肤色均匀透亮',
  clean_skin:'去痘印红血丝并淡化黑眼圈法令纹',
  slim_face:'适度瘦脸收紧下颌线淡化双下巴',
  slim_body:'轻度显瘦优化腰肩体态',
  makeup:'清透伪素颜淡妆与提气色唇色',
  hair_volume:'适度蓬松高颅顶抚平毛躁碎发',
}
function syncDcRetouch(){
  $('retouch-levels')?.querySelectorAll('[data-level]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.level===dcRetouchLevel)))
  $('retouch-tags')?.querySelectorAll('[data-tag]').forEach(b=>b.setAttribute('aria-pressed',String(dcRetouchTags.has(b.dataset.tag))))
  if($('retouch-hint'))$('retouch-hint').textContent=DC_RETOUCH_PRESETS[dcRetouchLevel]?.hint||''
}
function buildDcRetouchText(){
  if(flow==='product')return ''
  const parts=[]
  if(DC_RETOUCH_PRESETS[dcRetouchLevel]?.text)parts.push(DC_RETOUCH_PRESETS[dcRetouchLevel].text)
  const tags=[...dcRetouchTags].map(k=>DC_RETOUCH_TAG_TEXT[k]).filter(Boolean)
  if(tags.length)parts.push('重点：'+tags.join('、')+'。')
  return parts.join('')
}
$('retouch-levels')?.addEventListener('click',e=>{
  const b=e.target.closest('[data-level]')
  if(!b||pending)return
  dcRetouchLevel=b.dataset.level
  dcRetouchTags.clear()
  for(const t of DC_RETOUCH_PRESETS[dcRetouchLevel]?.tags||[])dcRetouchTags.add(t)
  syncDcRetouch()
})
$('retouch-tags')?.addEventListener('click',e=>{
  const b=e.target.closest('[data-tag]')
  if(!b||pending)return
  const t=b.dataset.tag
  if(dcRetouchTags.has(t))dcRetouchTags.delete(t);else dcRetouchTags.add(t)
  if(dcRetouchLevel==='none'&&dcRetouchTags.size)dcRetouchLevel='natural'
  syncDcRetouch()
})
syncDcRetouch()
let data,flow='portrait',mode='auto',refs={},pending=false,eraser=false,dirty=false,undo=[],review
const human=()=>mode==='compose'&&flow!=='product'
const product=()=>mode==='compose'&&flow==='product'
const masked=()=>mode==='edit'||product()
const runningHub=()=>$('engine').value==='runninghub'
const graph=()=>'studio_'+flow+'_'+mode
const template=()=>data?.templates.find(t=>t.id===$('template_id').value)
const resetAssistant=mountAssistant({$,plan,work,post,capture,update})
const pipeline=mountPipeline({$,post,work,plan,restore,capture,update,msg,uploadSource:file=>addFile('source',file)})
const workflow=wireWorkflow({pipeline,el,$,update,work,applyTemplate,template,post,readPlan,msg})
const canvas=$('mask'),ctx=canvas.getContext('2d',{willReadFrequently:true})
const storage=k=>JSON.parse(localStorage.getItem('director-v2-'+k)||'[]')
const store=(k,v)=>localStorage.setItem('director-v2-'+k,JSON.stringify(v))
const fields=['template_id','style','scene','outfit','notes','framing','negative','ratio','engine','quality','workflow_id','seed',...Object.keys(ranges)]
const selectKeep=keys=>{for(const k in keepOptions)$('keep-'+k).checked=keys.includes(k)}
const naturalStyle=()=>[data.natural,review?.suggestion].filter(Boolean).join(' ')
const defaultEngine=()=>{
  const list=['openai_gpt','gemini','flux_fal','seedream','qwen_wan','runninghub']
  return list.find(k=>data.engines[k])||Object.keys(data.engines).find(k=>k!=='mock'&&data.engines[k])||'mock'
}
const featured=[
  ['','自然优化','V'],['S01','纯白白棚','S'],['H11','复古撕拉片','F'],['Q01','柔光写真','Q'],['G07','纯白商品','G']
]
function presetList(){
  const old=$('template_id').value
  const groups=new Map()
  $('template_id').replaceChildren(new Option('自然优化',''))
  for(const t of data.templates){
    if(!groups.has(t.group)){
      const g=document.createElement('optgroup')
      g.label=t.group;groups.set(t.group,g);$('template_id').append(g)
    }
    groups.get(t.group).append(new Option(t.code+' · '+t.name,t.id))
  }
  $('template_id').value=old
  workflow.load(data.templates)
  $('featured').replaceChildren()
  for(const [code,name,group] of featured){
    const t=data.templates.find(t=>t.code===code)
    if(code&&!t)continue
    const b=document.createElement('button')
    b.dataset.template=t?.id||''
    b.innerHTML=cover({code:code||'V01',name,group})+`<span>${name}</span>`
    b.onclick=()=>work(()=>applyTemplate(t))
    $('featured').append(b)
  }
}
function update(){
  if(!data)return
  const rh=runningHub(),t=template(),mask=masked(),source=!!refs.source
  $('flow').value=flow;$('mode').value=mode
  $('mode').options[0].disabled=rh
  $('mode').options[2].textContent=flow==='product'?'保护商品':'姿势参考'
  $('actions').hidden=!source
  $('paint').textContent=mask?'返回整图':flow==='product'&&t?.mode==='compose'?'保护商品':'局部涂抹'
  $('paint').hidden=rh&&flow==='product'&&mask
  $('masktools').hidden=!mask||!source
  $('mask').hidden=$('tone').hidden=$('local').hidden=!mask
  $('auto').hidden=!product()
  $('hint').textContent=product()?'蓝色部分保留原图，其余部分更换背景。可直接涂抹修正。':'涂抹想修改的部分，蓝色范围外保留原图。'
  $('refs').hidden=mode==='edit'
  $('slot-pose_image').hidden=$('slot-outfit_image').hidden=flow==='product'
  $('refHint').hidden=!human()
  $('refHint').textContent='不上传姿势图时，沿用主图姿势。'
  $('keep').hidden=mode!=='auto'||flow==='product'||t?.code==='E04'
  if($('retouch-box'))$('retouch-box').hidden=flow==='product'
  for(const [k,v] of Object.entries({pose:refs.pose_image,outfit:refs.outfit_image,background:refs.scene_image})){
    const input=$('keep-'+k)
    input.disabled=!!v
    input.parentElement.hidden=!!v
  }
  $('ratioBox').hidden=mask
  $('outfitBox').hidden=flow==='product'
  $('rh').hidden=!rh;$('weights').hidden=!human();$('denoiseBox').hidden=human()
  $('qualityBox').hidden=rh
  $('graph').href='/api/workflows/'+graph()+'/download'
  $('summary').textContent=[mask?'原图尺寸':$('ratio').value,rh?'RunningHub':$('quality').selectedOptions[0]?.text].join(' · ')
  for(const b of $('featured').children)b.setAttribute('aria-pressed',b.dataset.template===(t?.id||''))
  $('guide').textContent=t?t.name+' · '+t.summary:mode==='edit'?'只调整涂抹的区域，保留画面其余部分。':'根据照片调整光线、色彩和清晰度，保留真实纹理。'
  const configured=data.engines[$('engine').value]
  $('render').disabled=!!configured&&!source
  $('render').innerHTML=configured?sparkle+'生成图片':'配置生成引擎'
  $('conn').textContent=!configured?'需要先设置图片服务。':rh&&!$('workflow_id').value?'请在高级设置中填写云端工作流 ID。':$('engine').selectedOptions[0].text+' · 每次 1 张，确认后使用云端额度'
  pipeline.explain()
  if(pipeline.using()){
    $('render').disabled=!source
    $('render').textContent='运行工作流管线'
    $('conn').textContent=pipeline.models()?'按管线节点执行，提交前核对本次云端生成次数。':'本地管线 · 不发送图片，不调用模型。'
  }
  $('preview').textContent=mask?'本地预览':'预览画幅'
  for(const k in ranges)$(k).previousElementSibling.textContent=$(k).value
  workflow.sync({refs,mask,flow,mode,rh,model:data.models?.[$('engine').value]})
  $('sample').hidden=true
}

function setMode(f,m){
  if(m==='auto'&&runningHub())m=f==='product'?'edit':'compose'
  if(flow!==f||mode!==m){
    clearMask()
    $('workflow_id').value=''
    flow=f;mode=m
    $('denoise').value=m==='auto'?ranges.denoise[3]:data.defaults[graph()].denoise
    brush(false)
  }
  update()
}
async function autoProtect(){
  if(!refs.source||template()?.mode!=='compose'||flow!=='product'||mode==='edit')return
  const {mask}=await post('quick/product-mask/'+refs.source,{})
  if(!mask){
    msg(product()?'请涂满要保留的商品。':'未识别出纯色背景。当前按整图生成，需要保留商品原像素时请点「保护商品」。')
    return
  }
  setMode('product','compose')
  await loadMask(imageUrl(mask))
  refs.mask=mask;dirty=false;undo=[]
  msg('已选中商品，请核对蓝色保护区。')
}
async function applyTemplate(t){
  manualRatio=false
  $('template_id').value=t?.id||''
  const defaults={ratio:review?.ratio||'3:4',quality:'medium',negative:data.negative,style:naturalStyle(),scene:'',contrast:1,color:1,detail:1}
  for(const k in defaults)$(k).value=t?.[k]??defaults[k]
  for(const k of ['outfit','framing'])$(k).value=''
  selectKeep(t?.keep||['face','pose'])
  msg('')
  setMode(t?.flow||'portrait',runningHub()?(t?.mode||'compose'):'auto')
  await autoProtect()
}
async function refresh(){
  const res=await fetch('/api/director/catalog')
  if(!res.ok)throw Error('本地服务未连接，请重新启动工作台')
  const first=!data,wasUnconfigured=!data||!Object.values(data.engines).some(Boolean)
  data=await res.json()
  if(Array.isArray(data.engine_list)&&data.engine_list.length){
    const prev=$('engine').value
    $('engine').replaceChildren()
    for(const e of data.engine_list){
      $('engine').append(new Option(`${e.configured?'●':'○'} ${e.label}`,e.id))
    }
    if(prev&&data.engine_list.some(e=>e.id===prev))$('engine').value=prev
  }
  presetList()
  if(first||wasUnconfigured){
    $('engine').value=defaultEngine()
    if(!first&&runningHub()&&mode==='auto')setMode(flow,template()?.mode||'compose')
  }
  if(first)await applyTemplate()
  update()
}
async function work(fn){
  if(pending)return
  pending=true;$('active').disabled=$('board').disabled=true
  try{await fn()}catch(e){msg(e.message,true)}
  finally{pending=false;$('active').disabled=$('board').disabled=!data}
}
async function post(route,body,blob=false){
 const form=body instanceof FormData
 const res=await fetch('/api/'+route,{method:'POST',headers:form?{}:{'Content-Type':'application/json'},body:form?body:JSON.stringify(body)})
 if(!res.ok){const err=(await res.json()).detail;throw Error(typeof err==='string'?err:'请检查参数或图片格式')}
 if(!blob)return res.json()
  const file=await res.blob()
  file.skin=res.headers.get('X-Skin')
  file.completed=res.headers.get('X-Completed')
  return file
}
async function upload(file,mask=false){
 const b=new FormData()
 b.append('file',file,'input.png')
 return (await post('series/upload'+(mask?'?mask=true':''),b)).id
}
function clearMask(){
 ctx.clearRect(0,0,canvas.width,canvas.height)
 undo=[];dirty=false;delete refs.mask;$('sample').hidden=true
}
function brush(v){
 eraser=v
 $('erase').setAttribute('aria-pressed',v)
 $('draw').setAttribute('aria-pressed',!v)
}
$('draw').onclick=()=>brush(false)
$('erase').onclick=()=>brush(true)
$('clear').onclick=clearMask
$('extract').onclick=()=>work(()=>{
 if(!refs.source)throw Error('请先选择商品原图')
 const {width:w,height:h}=canvas
 const tmp=document.createElement('canvas');tmp.width=w;tmp.height=h
 const c=tmp.getContext('2d');c.drawImage($('img'),0,0)
 const src=c.getImageData(0,0,w,h).data,t=Number($('tolerance').value)
 const output=ctx.createImageData(w,h),queue=new Int32Array(w*h)
 output.data.fill(255)
 // Only remove background connected to the outer edges. Interior label whites survive.
 for(const corner of [0,w-1,w*(h-1),w*h-1]){
   let head=0,tail=0
   function add(i){
     const k=4*i,base=4*corner
     if(!output.data[k+3])return
     for(let ch=0;ch<3;ch++)if(Math.abs(src[k+ch]-src[base+ch])>t)return
     output.data[k+3]=0;queue[tail++]=i
   }
   add(corner)
   while(head<tail){
     const i=queue[head++]
     if(i%w)add(i-1)
     if(i%w<w-1)add(i+1)
     if(i>=w)add(i-w)
     if(i<w*(h-1))add(i+w)
   }
 }
 remember();ctx.putImageData(output,0,0)
 msg('已按背景颜色生成保护区。请检查边缘，用画笔或橡皮修正后再提交。')
})
function remember(){
 const limit=Math.max(1,Math.min(10,Math.floor(12000000/(canvas.width*canvas.height))))
 undo=undo.slice(1-limit||undo.length)
 undo.push(ctx.getImageData(0,0,canvas.width,canvas.height))
 dirty=true;$('sample').hidden=true
}
$('undo').onclick=()=>{if(undo.length){ctx.putImageData(undo.pop(),0,0);dirty=true}}
$('invert').onclick=()=>{
 remember();ctx.globalCompositeOperation='xor';ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.globalCompositeOperation='source-over'
}
canvas.onpointerdown=canvas.onpointermove=e=>{
 if(pending)return
 const r=canvas.getBoundingClientRect(),x=(e.clientX-r.left)*canvas.width/r.width,y=(e.clientY-r.top)*canvas.height/r.height
 if(e.type==='pointerdown'){remember();canvas.setPointerCapture(e.pointerId);ctx.beginPath();ctx.moveTo(x,y)}
 if(!canvas.hasPointerCapture(e.pointerId))return
 ctx.globalCompositeOperation=eraser?'destination-out':'source-over'
 ctx.lineWidth=canvas.width*$('width').value/100;ctx.lineCap='round';ctx.strokeStyle='white'
 ctx.lineTo(x+.01,y);ctx.stroke();ctx.globalCompositeOperation='source-over'
}
async function loadMask(url){
 const im=new Image();im.src=url;await im.decode()
 remember();ctx.clearRect(0,0,canvas.width,canvas.height);ctx.drawImage(im,0,0,canvas.width,canvas.height)
 const pix=ctx.getImageData(0,0,canvas.width,canvas.height)
 for(let i=0;i<pix.data.length;i+=4){pix.data[i+3]=pix.data[i];pix.data[i]=pix.data[i+1]=pix.data[i+2]=255}
 ctx.putImageData(pix,0,0)
}
$('maskfile').onchange=()=>work(async()=>{
 if(!refs.source)throw Error('请先上传原图')
 if(!$('maskfile').files.length)return
 const url=URL.createObjectURL($('maskfile').files[0])
 $('maskfile').value=''
 try{await loadMask(url)}finally{URL.revokeObjectURL(url)}
})

async function showSource(id,adapt=false){
  const img=new Image()
  img.src=imageUrl(id)
  await img.decode()
  $('img').src=img.src
  const useNatural=!template()&&$('style').value===naturalStyle()
  resetAssistant()
  refs.source=id;$('surface').hidden=false;$('empty').hidden=true
  canvas.width=img.naturalWidth;canvas.height=img.naturalHeight
  clearMask();brush(false)
  review=null
  $('review').hidden=true;$('review').open=false
  const res=await fetch('/api/director/source/'+id).catch(()=>null)
  if(res?.ok){
    review=await res.json()
    if(adapt&&useNatural){
      $('style').value=naturalStyle()
      if(!manualRatio)$('ratio').value=review.ratio
    }
    const {metrics:m,tips}=review
    $('reviewTitle').textContent='原图检查 · '+(tips[0]||'曝光与清晰度未见明显异常')
    $('reviewBody').textContent=[m.width+' × '+m.height,...tips.slice(1),review.suggestion?'建议'+review.suggestion:''].filter(Boolean).join('　')
    $('review').hidden=false
  }
  update()
}
function thumb(k){
  const pic=$('photo-'+k),remove=el.querySelector('[data-remove="'+k+'"]')
  pic.hidden=remove.hidden=!refs[k]
  if(refs[k])pic.src=imageUrl(refs[k])
  else pic.removeAttribute('src')
  remove.onclick=()=>{delete refs[k];thumb(k);update()}
}
function removeSource(){
  resetAssistant()
  delete refs.source
  clearMask()
  if(!template()&&$('style').value===naturalStyle())$('style').value=data.natural
  review=null
  $('img').removeAttribute('src')
  $('surface').hidden=$('review').hidden=true;$('empty').hidden=false
  msg('');update()
}
$('remove').onclick=removeSource
function addFile(key,file){
  if(!file||!data)return
  return work(async()=>{
    if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>20*1024*1024)
      throw Error('请选择 20 MB 以内的 JPG、PNG 或 WebP 图片。')
    msg('正在本机读取图片…')
    const id=await upload(file)
    msg('')
    if(key==='source'){
      await showSource(id,true)
      await autoProtect()
    }else{
      refs[key]=id;thumb(key);update()
    }
  })
}
for(const b of el.querySelectorAll('[data-upload]')){
  const k=b.dataset.upload,input=$('file-'+k)
  b.onclick=()=>input.click()
  input.onchange=()=>{addFile(k,input.files[0]);input.value=''}
}
for(const target of [$('stage'),...el.querySelectorAll('.dc-ref')]){
  target.ondragover=e=>{e.preventDefault();target.classList.add('over')}
  target.ondragleave=()=>target.classList.remove('over')
  target.ondrop=e=>{
    e.preventDefault();target.classList.remove('over')
    addFile(target.querySelector('[data-upload]').dataset.upload,e.dataTransfer.files[0])
  }
}
document.addEventListener('paste',e=>{
  if(el.classList.contains('active')&&!document.querySelector('dialog[open]')&&e.clipboardData.files.length){
    e.preventDefault();addFile('source',e.clipboardData.files[0])
  }
})
async function plan(){
  if(!refs.source)throw Error('请先上传主图')
  if(masked()&&dirty){
    const layer=document.createElement('canvas');layer.width=canvas.width;layer.height=canvas.height
    const c=layer.getContext('2d');c.fillStyle='black';c.fillRect(0,0,layer.width,layer.height);c.drawImage(canvas,0,0)
    refs.mask=await upload(await new Promise(resolve=>layer.toBlob(resolve)),true);dirty=false
  }
  return readPlan()
}
function readPlan(){
  const p={flow,mode,source:refs.source,mix:workflow.readMix()}
  for(const k of fields)p[k]=k in ranges||k==='seed'?Number($(k).value):$(k).value
  if(!masked()&&flow!=='product'){
    p.pose_image=refs.pose_image||(human()?refs.source:undefined)
    p.outfit_image=refs.outfit_image
  }
  if(masked())p.mask=refs.mask
  if(mode!=='edit')p.scene_image=refs.scene_image
  if(!$('keep').hidden)p.keep=Object.keys(keepOptions).filter(k=>$('keep-'+k).checked&&!$('keep-'+k).disabled)
  if(flow==='product')p.outfit=''
  p.retouch=buildDcRetouchText()
  if(!runningHub())p.workflow_id=''
  return p
}
function saved(){
  $('plans').replaceChildren(new Option('选择已保存的配方…',''),...storage('plans').map((x,i)=>new Option(x.name,i)))
}
$('save').onclick=()=>work(async()=>{
  const p=await plan()
  const pair=p.mix?' + '+$('mix-id').selectedOptions[0].text:''
  const name=($('name').value||($('template_id').selectedOptions[0]?.text||'自由创作')+pair)+' · '+new Date().toLocaleString()
  store('plans',[{p,name,nodes:pipeline.using()?pipeline.snapshot():null},...storage('plans')]);saved();msg('已保存新版本，原有配方不会被覆盖。')
})
async function restore(p){
  workflow.setMix(null)
  $('warmth').value=0
  for(const k of fields)if(p[k]!=null)$(k).value=p[k]
  setMode(p.flow,p.mode)
  $('workflow_id').value=p.workflow_id||''
  $('denoise').value=p.denoise??.32
  selectKeep(p.keep||[])
  manualRatio=true
  $('extraToggle').setAttribute('aria-expanded',!!p.notes)
  refs={}
  for(const [k] of referenceSlots){
    refs[k]=p[k];thumb(k)
  }
  await showSource(p.source)
  if(p.mask){await loadMask(imageUrl(p.mask));refs.mask=p.mask;dirty=false;undo=[]}
  workflow.setMix(p.mix)
  update();$('advanced').open=false;el.scrollTop=0;msg('已载入原配方和素材。')
}
$('plans').onchange=()=>work(async()=>{
  const item=storage('plans')[$('plans').value];if(item){await restore(item.p);pipeline.set(item.nodes)}
  $('plans').value=''
})
$('preview').onclick=()=>work(async()=>{
  const blob=await post('director/draft',await plan(),true)
  if($('draft').src)URL.revokeObjectURL($('draft').src)
  $('draft').src=URL.createObjectURL(blob)
  $('caption').textContent=masked()?'本地调色预览':'仅预览画幅裁切'
  $('sample').hidden=false
  $('sample').scrollIntoView({block:'nearest'})
  msg('本地预览已完成，未调用生成服务。')
})
const dcProgress=createProgressTracker($('progress'))
async function capture(f){
  msg(f.reused?'已复用相同成片，未再次调用生成服务。':'已保存至「我的成片」。')
  if(el.classList.contains('active'))await openResult(f,{
    initialMode:$('wm-default')?.checked?'watermark':'slider',
    preferredWatermark:{
      text:$('wm-text')?.value.trim()||'',
      style:$('wm-style')?.value||'diagonal'
    }
  })
}
$('local').onclick=()=>work(async()=>capture(await post('director/local',await plan())))
$('render').onclick=()=>pipeline.using()?pipeline.execute():work(async()=>{
  if(!data.engines[$('engine').value])return $('settings').onclick()
  if(runningHub()&&!$('workflow_id').value){
    $('advanced').open=true
    $('workflow_id').focus()
    throw Error('请填写对应的云端工作流 ID。')
  }
  const p=await plan()
  if(masked()&&!p.mask)throw Error(product()?'请先涂满要保护的商品。':'请涂抹要修改的部分，或点「返回整图」。')
  const material=masked()?'处理后的底图和选区':(p.pose_image||p.outfit_image||p.scene_image)?'主图和选中的参考图':'主图'
  if(!confirm('将'+material+'及创作要求发送至 '+$('engine').selectedOptions[0].text+'，生成 1 张图片，可能产生费用。确认生成？'))return
  msg('')
  dcProgress.start({
    sourceUrl:refs.source?imageUrl(refs.source):'',
    engineLabel:$('engine').selectedOptions[0]?.text||'AI 引擎',
    title:template()?.name||'自由创作'
  })
  try{
    const res=await post('director/render',p)
    dcProgress.finish(true)
    await capture(res)
  }catch(e){
    dcProgress.finish(false)
    throw e
  }
})
$('pack').onclick=()=>work(async()=>{
 const a=document.createElement('a')
 a.href=URL.createObjectURL(await post(pipeline.using()?'studio/pack':'director/pack',pipeline.using()?{plan:await plan(),nodes:pipeline.snapshot()}:await plan(),true));a.download=graph()+'.zip';a.click()
 setTimeout(()=>URL.revokeObjectURL(a.href),30000)
 msg('备份包含原始素材和配方，请妥善保存。')
})
$('unpack').onchange=()=>work(async()=>{
 const file=$('unpack').files[0]
 if(!file)return
 const form=new FormData();form.append('file',file)
 $('unpack').value=''
 const {plan:p,nodes}=await post('studio/unpack',form)
 await restore(p);pipeline.set(nodes)
 msg('已从备份载入参数与素材，未调用 API。使用 RunningHub 时请核对工作流 ID。')
})

$('settings').onclick=()=>document.querySelector('[data-view="settings"]').click()
$('template_id').onchange=()=>work(()=>applyTemplate(template()))
$('flow').onchange=()=>setMode($('flow').value,mode)
$('mode').onchange=()=>{msg('');setMode(flow,$('mode').value)}
$('engine').onchange=()=>{
  msg('')
  if(runningHub()&&mode==='auto')setMode(flow,template()?.mode||'compose')
  else if(!runningHub()&&human())setMode(flow,'auto')
  else update()
}
$('paint').onclick=()=>{
  msg('')
  setMode(flow,masked()?'auto':flow==='product'&&template()?.mode==='compose'?'compose':'edit')
}
$('active').oninput=e=>{
  if(e.target.type!=='file'&&e.target.tagName!=='SELECT')update()
}
let manualRatio=false
$('ratio').onchange=()=>{manualRatio=true;update()}
$('quality').onchange=update
let ready
function open(){
  if(pending)return
  ready=work(refresh)
}
window.addEventListener('director-open',open)
function onOpen(name,fn){
  window.addEventListener('director-'+name,async e=>{
    await ready
    if(!data)return
    await work(async()=>{
      $('advanced').open=false
      el.scrollTop=0
      await fn(e.detail)
    })
  })
}
onOpen('template',id=>applyTemplate(data.templates.find(t=>t.id===id)))
onOpen('select',async id=>{
  const [,f,m]=id.split('_')
  $('engine').value='runninghub'
  await applyTemplate(data.templates.find(t=>t.flow===f&&t.mode===m))
  setMode(f,m)
  $('advanced').open=true
})
onOpen('reuse',async p=>{
  await restore(p.plan||p)
  const r=p.run_id?await fetch('/api/studio/runs/'+p.run_id):null
  pipeline.set(p.pipeline,r?.ok?await r.json():null)
})
async function startFromResult({source,notes='',plan},edit){
  pipeline.set(null)
  workflow.setMix(null)
  refs={}
  for(const [k] of referenceSlots)thumb(k)
  $('engine').value=plan?.engine&&data.engines[plan.engine]?plan.engine:defaultEngine()
  $('notes').value=notes
  $('extraToggle').setAttribute('aria-expanded',!!notes)
  await applyTemplate()
  await showSource(source,true)
  if(plan?.quality)$('quality').value=plan.quality
  if(edit){
    setMode(plan?.flow||'portrait','edit')
    $('style').value='只修复涂抹的部位，保持原图的色彩和光线。'
    msg('请在图上涂抹需要修改的部分。')
  }else{
    setMode(plan?.flow||'portrait','auto')
    $('style').value=data.natural
    msg('已将调整建议填入补充要求，可修改后再生成。')
  }
}
onOpen('edit',p=>startFromResult(typeof p==='string'?{source:p}:p,true))
onOpen('suggest',p=>startFromResult(p,false))
document.getElementById('open-pipe').onclick=()=>{
  document.querySelector('[data-view="director"]').click()
  $('workflow').open=true;el.scrollTop=0
}
saved();brush(false)
if(location.hash==='#director'){
  document.querySelector('[data-view="director"]').click()
  const params=new URLSearchParams(location.search)
  if(params.has('workflow')||params.has('pair')){
    $('workflow').open=true
    ready?.then(()=>{
      const pair=Array.from($('combos').children).find(b=>b.dataset.pair===params.get('pair'))
      pair?.click()
    })
  }
}
