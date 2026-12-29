const root = document.querySelector('#view-series')
const $ = key => root.querySelector('#sr-'+key)
const flows = {
  portrait: {
    name:'女性写真', hint:'保留五官比例、肤色与皮肤纹理',
    presets:['韩系清透|白纱窗边|浅色针织衫|半身留白','胶片复古|黄昏车站|卡其风衣|环境全身','法式浪漫|石墙花园|白色亚麻裙|三分构图','棚拍杂志|灰色无缝背景|黑色西装|肩部特写'],
    shots:['正面平视，轻抬下巴','侧身回眸，85mm 近景','自然坐姿，略高机位','缓步向前，低机位全身']
  },
  daily: {
    name:'小红书日常照', hint:'自然光、随手抓拍与生活细节',
    presets:['咖啡厅|临街咖啡店|宽松白衬衫|桌对面半身','街拍|老街斑马线|牛仔外套|全身抓拍','旅行|海边步道|轻薄长裙|人物居左远景','居家|客厅沙发|柔软家居服|近景横拍'],
    shots:['整理头发，朋友视角平拍','看向画外，侧面中景','低头微笑，轻微俯拍','转身离开，背面广角']
  },
  product: {
    name:'商业摄影', hint:'对照原图保留商品结构、包装和标识',
    presets:['商品主图|柔光白棚|无道具|正面居中','模特展示|自然光展厅|成年模特，素色服装|商品与手部近景','品牌海报|渐变背景|磨砂亚克力台座|右侧留白'],
    shots:['正面平视，柔和投影','左前方 45 度，突出轮廓','俯拍，展示整体比例','微距特写，突出材质和标签']
  }
}
const options = arr => arr.map(v=>`<option>${v}</option>`).join('')
const roles = ['短发 · 自然雀斑','黑长发 · 清冷气质','卷发 · 暖棕肤色']
root.innerHTML = `
<div class="series">
<header><h1>组图创作</h1><select id="sr-engine" aria-label="生成引擎"><option value="mock">本地演示 · 免费</option><option value="openai_gpt">GPT Image</option><option value="seedream">Seedream</option></select></header>
<div id="sr-flows">${Object.entries(flows).map(([k,v],i)=>`<button data-flow="${k}"><b>0${i+1}　${v.name}</b><small>${v.hint}</small></button>`).join('')}</div>
<p id="sr-note"></p>
<div class="sr-grid">
<fieldset>
<h3>01　设定拍摄方案</h3>
<div class="sr-row"><select id="sr-saved" aria-label="已保存方案"></select><button id="sr-save">保存方案</button></div>
<label>参考素材<select id="sr-role"><option value="">上传照片</option>${options(roles.map(r=>'虚拟成年模特 · '+r))}</select></label>
<label id="sr-input"><input type="file" id="sr-file" accept="image/png,image/jpeg,image/webp"><img id="sr-ref" hidden alt="原图"></label>
<label>风格预设<select id="sr-style"></select></label>
<label>场景<input id="sr-scene" maxlength="250"></label>
<label id="sr-outfitLabel"><span>服装</span><input id="sr-outfit" maxlength="250"></label>
<label>构图<input id="sr-framing" maxlength="250"></label>
<div class="sr-row"><label>画幅<select id="sr-ratio">${options(['2:3','1:1','3:2'])}</select></label><label>画质<select id="sr-quality"><option value="medium">标准</option><option value="high">高清</option></select></label>
<label>预览张数<select id="sr-count">${options([1,2,3,4])}</select></label></div>
<label>补充要求<textarea maxlength="400" id="sr-notes" placeholder="如保留眼角痣、不要耳饰"></textarea></label>
<button class="prime" id="sr-preview">生成预览</button>
</fieldset>
<div>
<fieldset>
<h3>02　锁定基准图与批量拍摄</h3>
<div id="sr-base">预览后，点击图片下方的「设为基准」。</div>
<label>分镜清单 · 每行生成一张，最多 8 张<textarea id="sr-shots" rows="4"></textarea></label>
<button class="prime" id="sr-batch">按基准图批量生成</button>
</fieldset>
<fieldset>
<header><h3>03　审图与交付</h3><button id="sr-all">全选 / 清空</button></header>
<small id="sr-check"></small>
<div id="sr-gallery"></div>
<div class="sr-row"><button id="sr-large">选中图放大 2×</button><button id="sr-archive">归入订单</button><button class="prime" id="sr-export">导出 ZIP</button></div>
<small>放大采用本地 Lanczos 插值与锐化，长边上限 6144 px。导出包含参数与修图蒙版。</small>
</fieldset>
</div></div>
<div role="status" id="sr-status">请上传参考照片或选择虚拟模特</div>
<dialog id="sr-dialog"><header><h3>局部重绘</h3><button id="sr-close">关闭</button></header>
<div id="sr-pad"><img id="sr-original" alt="待修照片"><canvas id="sr-mask"></canvas></div>
<div class="sr-row">涂抹修改范围<input id="sr-brush" aria-label="笔刷大小" type="range" min="1" max="25" value="7"><button id="sr-clear">清除</button></div>
<label>修复说明<input maxlength="400" id="sr-fix" placeholder="如修正手指关节，保留原有光影"></label>
<p id="sr-error"></p><button class="prime" id="sr-repair">重绘选区</button>
</dialog></div>`

const url = id => '/api/series/image/'+id
const storage = key => JSON.parse(localStorage.getItem('series-v1-'+key)||'[]')
const persist = (key,value) => localStorage.setItem('series-v1-'+key,JSON.stringify(value))
const fields = ['style','scene','outfit','framing','ratio','quality','notes']
const status = msg => $('status').textContent=msg
const selected = new Set()
let flow, source, base, frames, editing, busy=false
function preset(){
  const [,scene,outfit,framing]=flows[flow].presets[$('style').selectedIndex].split('|')
  $('scene').value=scene
  $('outfit').value=outfit
  $('framing').value=framing
}
function showRef(){
  $('input').hidden=!!$('role').value
  $('ref').hidden=!source
  if(source) $('ref').src=url(source)
}
function resetBase(){
  base=null
  persist(flow+'-base',[])
  selected.clear()
  draw()
  status('素材已切换，请生成预览并选定基准图')
}
function loadFlow(k){
  flow=k
  const f=flows[k], product=k==='product'
  root.querySelectorAll('[data-flow]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.flow===k))
  $('style').innerHTML=options(f.presets.map(s=>s.split('|')[0]))
  $('role').value=''
  $('role').disabled=product
  $('role').options[0].text=product?'上传商品原图':'上传照片或选择虚拟模特'
  $('outfitLabel').firstElementChild.textContent=product?'道具 / 模特':'服装'
  $('check').textContent=product?'请放大核对文字、商标、色差与手部。':'请放大核对五官、手指和皮肤细节。'
  $('ratio').value=product?'1:1':'2:3'
  $('shots').value=f.shots.join('\n')
  $('file').value=$('notes').value=''
  source=storage(k+'-input')[0]
  frames=storage(k)
  base=frames.find(x=>x.id===storage(k+'-base')[0])
  selected.clear()
  preset(); showRef(); saved(); draw()
  status(product?'请使用商品原图':'上传本人或已获授权的参考图，也可选虚拟模特')
}
function recipe(){
  return {flow,engine:$('engine').value,virtual:$('role').value,...Object.fromEntries(fields.map(k=>[k,$(k).value]))}
}
function saved(){
  $('saved').replaceChildren(new Option('复用拍摄方案',''),...storage(flow+'-plans').map((p,i)=>new Option(p.name,i)))
}
$('save').onclick=()=>{
  const plans=storage(flow+'-plans')
  const name=prompt('方案名称（保存在当前浏览器）',$('style').value)
  if(!name?.trim())return
  plans.unshift({name,params:recipe(),shots:$('shots').value})
  persist(flow+'-plans',plans); saved(); status('方案已保存，复用时保留当前引擎和上传的照片')
}
$('saved').onchange=()=>{
  const p=storage(flow+'-plans')[$('saved').value]
  if(!p)return
  fields.forEach(k=>$(k).value=p.params[k])
  $('shots').value=p.shots
  if($('role').value!==p.params.virtual)resetBase()
  $('role').value=p.params.virtual
  showRef()
}
$('style').onchange=preset
$('role').onchange=()=>{resetBase();showRef()}
root.querySelectorAll('[data-flow]').forEach(b=>b.onclick=()=>loadFlow(b.dataset.flow))
function note(){
  $('note').textContent=$('engine').value==='mock'?'演示模式仅模拟调色与裁切，虚拟模特显示示意图。真实换装、动作与重绘需在「引擎与设置」配置模型。':'云端生成会发送参考素材并可能计费。人物和包装一致性需人工核对。'
}
$('engine').onchange=note
window.addEventListener('series-open',async()=>{
  const info=await (await fetch('/api/health')).json()
  for(const opt of $('engine').options){
    opt.disabled=!info.providers.find(p=>p.id===opt.value)?.configured
    opt.text=opt.text.replace(' · 未配置','')+(opt.disabled?' · 未配置':'')
  }
  if($('engine').selectedOptions[0]?.disabled)$('engine').value='mock'
  note()
})
async function post(route,data){
  const form=data instanceof FormData
  const res=await fetch('/api/series/'+route,{method:'POST',body:form?data:JSON.stringify(data),headers:form?{}:{'Content-Type':'application/json'}})
  if(!res.ok){
    const detail=(await res.json()).detail
    throw Error(typeof detail==='string'?detail:'参数不正确，请检查输入长度和图片')
  }
  return route==='export'?res.blob():res.json()
}
async function work(fn){
  if(busy)return
  busy=true
  $('error').textContent=''
  root.querySelectorAll('fieldset,[data-flow],#sr-engine,#sr-repair').forEach(el=>el.disabled=true)
  try{await fn()}catch(e){status(e.message);$('error').textContent=e.message}
  finally{
    busy=false
    root.querySelectorAll('fieldset,[data-flow],#sr-engine,#sr-repair').forEach(el=>el.disabled=false)
    draw()
  }
}
async function upload(blob,mask=false){
  const body=new FormData()
  body.append('file',blob,'input.png')
  return (await post('upload'+(mask?'?mask=true':''),body)).id
}
$('file').onchange=()=>work(async()=>{
  const file=$('file').files[0]
  if(!file)return
  resetBase()
  source=null;persist(flow+'-input',[]);showRef()
  source=await upload(file)
  persist(flow+'-input',[source]); showRef();status('原图已载入，生成新预览后可更换基准图')
})
const blobOf = canvas=>new Promise(resolve=>canvas.toBlob(resolve))
async function placeholder(){
  const c=document.createElement('canvas')
  c.width=800;c.height=1000
  const ctx=c.getContext('2d')
  ctx.fillStyle=['#c5cddd','#ead2c7','#bdcec3'][$('role').selectedIndex-1]
  ctx.fillRect(0,0,800,1000)
  ctx.fillStyle='#475567'
  for(const [y,r] of [[380,162],[1020,398]]){
    ctx.beginPath();ctx.arc(400,y,r,0,2*Math.PI);ctx.fill()
  }
  return upload(await blobOf(c))
}
const names={preview:'预览',shot:'分镜',repair:'修图',upscale:'放大'}
function draw(){
  $('base').replaceChildren()
  if(base){
    const pic=new Image();pic.src=url(base.id)
    $('base').append(pic,document.createTextNode(`已锁定 · ${base.recipe.style} / ${base.recipe.scene} / ${base.recipe.engine}。修改左侧参数后需重新预览并选定。`))
  }else $('base').textContent='预览后，点击图片下方的「设为基准」。'
  $('batch').disabled=!base
  $('gallery').replaceChildren()
  for(const f of frames){
    const card=document.createElement('article')
    card.innerHTML=`<a target="_blank" rel="noopener"><img loading="lazy" alt="放大查看"></a><label><input type="checkbox"> ${names[f.action]} · ${f.width}×${f.height}</label><small></small>`
    card.querySelector('a').href=card.querySelector('img').src=url(f.id)
    card.querySelector('small').textContent=(f.recipe.engine==='mock'?'演示 · ':'')+(f.direction||f.recipe.style)
    const check=card.querySelector('input')
    check.checked=selected.has(f.id)
    check.onchange=()=>{check.checked?selected.add(f.id):selected.delete(f.id);count()}
    if(f.action!=='upscale'){
      const lock=document.createElement('button'),edit=document.createElement('button')
      lock.textContent=base?.id===f.id?'✓ 基准图':'设为基准'
      lock.onclick=()=>{base=f;persist(flow+'-base',[f.id]);draw();status('基准图已锁定，可调整分镜清单')}
      edit.textContent='涂抹重绘';edit.onclick=()=>openMask(f)
      card.append(lock,edit)
    }
    $('gallery').append(card)
  }
  count()
}
function count(){
  $('export').textContent='导出 ZIP（'+selected.size+'）'
  $('archive').disabled=$('export').disabled=$('large').disabled=!selected.size
}
$('archive').onclick=()=>window.dispatchEvent(new CustomEvent('studio-archive',{detail:[...selected]}))
$('all').onclick=()=>{if(selected.size)selected.clear();else frames.slice(0,40).forEach(f=>selected.add(f.id));draw()}
async function generate(tasks){
  if(!tasks.length||tasks.length>40)throw Error('请选择 1 至 40 张')
  const engine=tasks[0].recipe?.engine||frames.find(f=>f.id===tasks[0].parent)?.recipe.engine
  if(tasks[0].action!=='upscale'&&engine!=='mock'&&!confirm(`将向 ${engine} 发送图片并生成 ${tasks.length} 张，可能计费。继续？`))return
  selected.clear()
  let done=0
  for(const t of tasks){
    status(`正在${names[t.action]} · ${done+1} / ${tasks.length}`)
    const f=await post('frame',{...t,seed:frames.length+1})
    delete f.prompt
    frames.unshift(f);selected.add(f.id)
    persist(flow,frames);draw();done++
  }
  status(`已完成 ${done} 张，已选中新图。点击图片查看原尺寸。`)
  $('dialog').close()
  $('gallery').scrollIntoView({block:'nearest'})
}
$('preview').onclick=()=>work(async()=>{
  const params=recipe()
  const parent=params.virtual?await placeholder():source
  if(!parent)throw Error('请先上传原图')
  await generate(Array.from({length:+$('count').value},(_,i)=>({action:'preview',parent,recipe:params,direction:['自然视线与柔和光影','轻微侧光，构图更紧凑','增加环境留白','斜侧面自然光'][i]})))
})
$('batch').onclick=()=>work(()=>{
  const shots=$('shots').value.split('\n').map(s=>s.trim()).filter(Boolean)
  if(!shots.length||shots.length>8)throw Error('请填写 1 至 8 行分镜')
  return generate(shots.map(direction=>({action:'shot',parent:base.id,direction})))
})
$('large').onclick=()=>work(()=>generate(frames.filter(f=>selected.has(f.id)&&f.action!=='upscale').map(f=>({action:'upscale',parent:f.id}))))
$('export').onclick=()=>work(async()=>{
  const a=document.createElement('a')
  a.href=URL.createObjectURL(await post('export',{ids:[...selected]}))
  a.download=flows[flow].name+'.zip';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000)
  status('已生成图片与参数压缩包')
})
const canvas=$('mask'),ctx=canvas.getContext('2d')
function openMask(f){
  editing=f
  $('original').src=url(f.id)
  canvas.width=f.width;canvas.height=f.height
  $('fix').value=$('error').textContent=''
  $('dialog').showModal()
}
$('clear').onclick=()=>ctx.clearRect(0,0,canvas.width,canvas.height)
$('close').onclick=()=>$('dialog').close()
function paint(e){
  const rect=canvas.getBoundingClientRect()
  const x=(e.clientX-rect.left)*canvas.width/rect.width,y=(e.clientY-rect.top)*canvas.height/rect.height
  if(e.type==='pointerdown'){canvas.setPointerCapture(e.pointerId);ctx.beginPath();ctx.moveTo(x,y)}
  if(!canvas.hasPointerCapture(e.pointerId))return
  ctx.strokeStyle='white';ctx.lineCap='round';ctx.lineWidth=canvas.width*$('brush').value/100
  ctx.lineTo(x+.01,y);ctx.stroke()
}
canvas.onpointerdown=canvas.onpointermove=paint
$('repair').onclick=()=>work(async()=>{
  const direction=$('fix').value.trim()
  if(!direction)throw Error('请填写修复说明')
  const mask=await upload(await blobOf(canvas),true)
  await generate([{action:'repair',parent:editing.id,mask,direction}])
})
loadFlow('portrait');note()
if(location.hash==='#series')document.querySelector('[data-view="series"]').click()
