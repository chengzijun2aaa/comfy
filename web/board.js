// A board can contain alternatives. Only the selected output's ancestors enter the pipeline.
const copy=structuredClone
const bounds={tone:{amount:['亮度',.5,1.5],contrast:['对比',.5,1.5],color:['饱和',0,2]},detail:{amount:['锐度',0,2]},resize:{amount:['倍率',1,2]},blend:{amount:['第二路',0,1]}}
const source='source', W=220,H=218
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v))
const point=(x,y)=>({x,y})
const curve=(a,b)=>{
 // Route long or backward edges outside the card row.
 if(b.x-a.x>W+90||b.x<a.x){
  const y=Math.max(a.y-92,b.y-78)+240
  return `M${a.x},${a.y} Q${a.x+34},${a.y} ${a.x+34},${a.y+34} V${y-24} Q${a.x+34},${y} ${a.x+58},${y} H${b.x-58} Q${b.x-34},${y} ${b.x-34},${y-24} V${b.y+34} Q${b.x-34},${b.y} ${b.x},${b.y}`
 }
 const d=Math.max(40,Math.abs(b.x-a.x)/2)
 return `M${a.x},${a.y} C${a.x+d},${a.y} ${b.x-d},${b.y} ${b.x},${b.y}`
}
export function compile(nodes,id){
 const path=[],seen=new Set(),visiting=new Set()
 function visit(key){
  if(key===source||seen.has(key))return
  if(visiting.has(key))throw Error('连接会形成循环，已取消。')
  const n=nodes.find(v=>v.id===key)
  if(!n)throw Error('找不到输入节点')
  if(new Set(n.inputs).size!==n.inputs.length)throw Error('融合需要两个不同输入')
  visiting.add(key)
  n.inputs.forEach(visit)
  visiting.delete(key);seen.add(key);path.push(copy(n))
 }
 visit(id)
 if(path.length>12)throw Error('单条执行管线最多 12 步，请缩短分支。')
 return path
}
export function mountBoard({$,node,kinds,engines,presets,getNodes,apply,execute,results,uploadSource}){
 const dialog=document.createElement('dialog')
 dialog.id='studio-board'
 document.body.append(dialog)
 dialog.innerHTML=`<div class="bd-head"><strong>无限画布</strong>
 <button data-act="close">返回工作台</button><button data-act="easy">简单修图</button>
 <select aria-label="载入方案" id="bd-templates"><option value="">切换方案…</option><option value="current">当前管线</option><option value="one">AI 标准精修</option><option value="local">本地精修</option><option value="soft">柔光人像</option><option value="vivid">鲜明商品</option><option value="mono">黑白纪实</option><option value="film">低饱和电影</option><option value="print">放大精修</option><option value="fork">双路融合</option><option value="two">双预设</option></select>
 <select id="bd-library" aria-label="已存画布"></select><button data-act="store">另存</button>
 <button data-act="undo">撤销</button><button data-act="redo">重做</button>
 <button data-act="layout">自动排列</button><button data-act="fit">适应</button>
 <button data-act="export">导出画布</button><button data-act="import">导入</button><input hidden type="file" accept=".json" id="bd-file">
 <button data-act="apply">应用管线</button><button data-act="run">运行所选分支</button></div>
 <div id="bd-stage" tabindex="0"><div id="bd-world"><svg id="bd-wires"></svg><div id="bd-cards"></div></div>
 <div class="bd-palette"><button data-act="photo">上传 / 更换主图</button><input type="file" hidden id="bd-photo" accept="image/jpeg,image/png,image/webp"><button data-act="styles" id="bd-open-styles">✦ 摄影预设库</button><b>快捷方案 · 本机</b>
 <div class="bd-fast"><button data-grade="soft">柔光</button><button data-grade="vivid">商品</button><button data-grade="mono">黑白</button><button data-grade="film">电影</button></div>
 <b>从选中节点添加</b>${Object.entries(kinds).map(([k,v])=>`<button data-add="${k}">＋ ${v}</button>`).join('')}
 <button data-act="copy">复制分支节点</button><button data-act="remove">删除节点</button></div>
 <aside id="bd-styles" hidden>
 <button data-act="styles" style="float:right">关闭</button><strong>摄影预设库</strong>
 <p>选择预设应用到当前主生成节点。选中其他节点时，将添加一个主生成节点。画幅、画质和选区沿用工作台。</p>
 <input id="bd-search" type="search" placeholder="搜索编号、主题或风格">
 <select id="bd-category" aria-label="预设分类"></select>
 <div id="bd-matches"></div></aside>
 <svg id="bd-map" viewBox="0 0 180 110" aria-label="小地图"></svg>
 <div class="bd-zoom"><button data-act="minus">−</button><span id="bd-scale"></span><button data-act="plus">＋</button></div></div>
 <div class="bd-foot"><span id="bd-status" role="status"></span><span id="bd-save"></span></div>`
 const q=s=>dialog.querySelector(s),stage=q('#bd-stage'),world=q('#bd-world'),cards=q('#bd-cards'),map=q('#bd-map')
 const storageKey='studio-board-v1'
 let state,view,gesture,link,mini,undo=[],redo=[],outputs={},signature='',loaded=false
 const hint=t=>q('#bd-status').textContent=t
 const find=id=>state.nodes.find(n=>n.id===id)
 const ids=()=>[source,...state.nodes.map(n=>n.id)]
 const selected=()=>state.selected
 const positions=()=>state.pos
 function save(){
  try{
   localStorage.setItem(storageKey,JSON.stringify({state,view,signature}))
   q('#bd-save').textContent='已存本机 · 布局与节点，不含照片'
  }catch{q('#bd-save').textContent='无法自动保存，请导出画布'}
 }
 function record(){
  undo.push(copy(state));if(undo.length>60)undo.shift()
  redo=[];outputs={}
 }
 function swap(from,to){
  if(!from.length)return
  to.push(copy(state));state=from.pop();outputs={};render()
 }
 function layout(){
  const levels={[source]:0},rows={}
  const depth=id=>levels[id]??(levels[id]=1+Math.max(...find(id).inputs.map(depth)))
  state.pos={}
  for(const id of ids()){
   const d=depth(id),r=rows[d]||0
   state.pos[id]=point(d*310,r*270);rows[d]=r+1
  }
 }
 function load(nodes){
  state={nodes:copy(nodes),selected:nodes.at(-1)?.id||source,pos:{}}
  layout();view={x:190,y:100,z:1}
 }
 function validate(s){
  const bad=()=>{throw Error('画布文件格式或参数无效')}
  if(!Array.isArray(s?.nodes)||s.nodes.length>60)bad()
  const keys=new Set([source])
  for(const n of s.nodes){
   if(typeof n.id!=='string'||!/^[a-z][a-z0-9_]{0,31}$/.test(n.id)||keys.has(n.id)||n.id in Object.prototype||
     !Object.hasOwn(kinds,n.kind)||typeof n.kind!=='string'||typeof n.enabled!=='boolean'||
     !Array.isArray(n.inputs)||n.inputs.length!==(n.kind==='blend'?2:1)||
     !(n.engine==null||typeof n.engine==='string'&&/^[a-z0-9_:-]{1,100}$/i.test(n.engine)))bad()
   keys.add(n.id)
   for(const k of ['amount','color','contrast']){
    const [,lo,hi]=bounds[n.kind]?.[k]||['',0,2]
    if(!Number.isFinite(n[k])||n[k]<lo||n[k]>hi)bad()
   }
   if(n.warmth!=null&&(!Number.isFinite(n.warmth)||Math.abs(n.warmth)>.25))bad()
   if(n.preset_id!=null&&(typeof n.preset_id!=='string'||n.preset_id.length>160||n.preset_id&&n.kind!=='ai'))bad()
   if(Object.keys(n).some(k=>!['warmth','preset_id','id','kind','enabled','inputs','amount','contrast','color','engine'].includes(k)))bad()
  }
  if(!keys.has(s.selected))bad()
  for(const id of keys){
   const pos=s.pos?.[id]
   if(![pos?.x,pos?.y].every(v=>Number.isFinite(v)&&Math.abs(v)<1e7))bad()
   compile(s.nodes,id)
  }
  return {nodes:s.nodes,selected:s.selected,pos:s.pos}
 }
 function extent(){
  const p=ids().map(id=>positions()[id]),x=p.map(v=>v.x),y=p.map(v=>v.y)
  return {x:Math.min(...x),y:Math.min(...y),w:Math.max(...x)-Math.min(...x)+W,h:Math.max(...y)-Math.min(...y)+H}
 }
 function transform(){
  const {x,y,z}=view
  world.style.transform=`translate(${x}px,${y}px) scale(${z})`
  stage.style.backgroundSize=24*z+'px '+24*z+'px';stage.style.backgroundPosition=x+'px '+y+'px'
  q('#bd-scale').textContent=Math.round(z*100)+'%'
  const e=extent(),k=Math.min(162/e.w,92/e.h)
  mini={k,x:90-(e.x+e.w/2)*k,y:55-(e.y+e.h/2)*k}
  map.innerHTML=ids().map(id=>`<rect x="${mini.x+positions()[id].x*k}" y="${mini.y+positions()[id].y*k}" width="${W*k}" height="${H*k}" rx="2" fill="${id===selected()?'#7ce9ce':'#536c94'}"/>`).join('')+
   `<rect x="${mini.x-x*k/z}" y="${mini.y-y*k/z}" width="${stage.clientWidth*k/z}" height="${stage.clientHeight*k/z}" fill="none" stroke="#fff"/>`
 }
 function fit(){
  const e=extent(),left=stage.clientWidth>700?175:18,top=stage.clientWidth>700?24:65
  const w=stage.clientWidth-left-24,h=stage.clientHeight-top-64
  const z=clamp(Math.min(w/e.w,h/e.h),.08,1.1)
  view={x:left+(w-e.w*z)/2-e.x*z,y:top+(h-e.h*z)/2-e.y*z,z}
  transform();save()
 }
 function zoom(f,x=stage.clientWidth/2,y=stage.clientHeight/2){
  const z=clamp(view.z*f,.08,2.5)
  view={x:x-(x-view.x)*z/view.z,y:y-(y-view.y)*z/view.z,z}
  transform();save()
 }
 function port(id,i=-1){
  const p=positions()[id]
  return point(p.x+(i<0?W:0),p.y+(i<0?92:78+48*i))
 }
 function wires(cursor){
  const active=new Set(compile(state.nodes,selected()).map(n=>n.id))
  const line=(a,b,c)=>`<path d="${curve(a,b)}" stroke="${c}" fill="none" stroke-width="3"/>`
  q('#bd-wires').innerHTML=state.nodes.flatMap(n=>n.inputs.map((k,i)=>line(port(k),port(n.id,i),active.has(n.id)?'#6bbfef':'#475978'))).join('')+
   (link&&cursor?line(port(link),cursor,'#71e4c0'):'')
 }

 function select(id){
  state.selected=id
  for(const el of cards.children)el.classList.toggle('picked',el.dataset.id===id)
  const path=compile(state.nodes,id)
  hint(link?'点击目标节点左侧端口连接 · Esc 取消':id===source?'已选原图 · 从左侧添加节点':'输出 '+kinds[find(id).kind]+' · '+path.length+' 步 · 仅执行所选分支，拖动标题移动，右端口连到左端口')
  if(!link&&id!==source){
   const names={source:'原图'}
   const steps=[]
   let calls=0
   for(const n of path){
    if(!n.enabled){names[n.id]=names[n.inputs[0]];continue}
    names[n.id]=String(steps.length+1)
    if(['ai','style'].includes(n.kind)&&(n.engine||$('engine').value)!=='mock')calls++
    steps.push(names[n.id]+' '+kinds[n.kind]+'（来自'+n.inputs.map(k=>names[k]).join('和')+'）')
   }
   hint((calls?'最多 '+calls+' 次云端生成':'免费 · 本机处理')+' ｜ '+steps.join('　')+' ｜ 只运行高亮节点和它需要的步骤')
  }
  wires();transform();save()
 }
 function render(){
  link=null;gesture=null
  cards.replaceChildren()
  for(const id of ids()){
   const n=find(id),p=positions()[id],card=document.createElement('article')
   card.dataset.id=id;card.style.left=p.x+'px';card.style.top=p.y+'px'
   const label=n?kinds[n.kind]:'原图'
   card.innerHTML=`<header>${label}<small>${n?'#'+(state.nodes.indexOf(n)+1):'输入'}</small></header>
    <button data-out title="连接输出" aria-label="${label}输出"></button>
    ${(n?.inputs||[]).map((_,i)=>`<button data-in="${i}" style="top:${78+i*48}px" aria-label="${label}输入${i+1}" title="输入 ${i+1}">${i+1}</button>`).join('')}`
   const img=id===source?$('img').getAttribute('src'):outputs[id]
   if(img){
    const a=document.createElement('a')
    a.href=img;a.target='_blank';a.rel='noopener'
    const pic=new Image();pic.src=img;pic.alt=label;a.append(pic);card.append(a)
   }else if(!n)card.insertAdjacentHTML('beforeend','<p>返回自由创作上传主图</p>')
   if(n){
    if(bounds[n.kind]){
     for(const [key,[title,min,max]] of Object.entries(bounds[n.kind])){
      card.insertAdjacentHTML('beforeend',`<label>${title}<input type="number" data-key="${key}" min="${min}" max="${max}" step=".01" value="${n[key]}"></label>`)
     }
    }else{
     const select=document.createElement('select')
     select.dataset.key='engine';select.ariaLabel='生成引擎'
     select.add(new Option('跟随工作台',''))
     for(const [k,v] of Object.entries(engines))if(k!=='runninghub'||n.kind==='ai')select.add(new Option(v,k))
     if(n.engine&&!Object.hasOwn(engines,n.engine))select.add(new Option(n.engine,n.engine))
     select.value=n.engine||'';card.append(select)
     if(n.kind==='ai'){
      const style=document.createElement('button')
      style.className='bd-style'
      style.dataset.act='styles'
      style.textContent=n.preset_id?options().find(o=>o.value===n.preset_id)?.textContent||'预设缺失，请重选':'选择预设 · 跟随工作台'
      style.title=style.textContent;card.append(style)
     }
    }
    card.insertAdjacentHTML('beforeend',`<label>启用<input type="checkbox" data-key="enabled" ${n.enabled?'checked':''}></label>`)
   }
   cards.append(card)
  }
  q('[data-act=undo]').disabled=!undo.length;q('[data-act=redo]').disabled=!redo.length
  select(selected())
 }
 function connect(id,i){
  if(!link)return hint('请先点击上游节点右侧输出端口')
  const next=copy(state.nodes)
  next.find(n=>n.id===id).inputs[i]=link
  link=null
  try{for(const n of next)compile(next,n.id)}
  catch(e){wires();hint(e.message);return}
  record();state.nodes=next;state.selected=id;render()
 }
 function add(kind,duplicate=false){
  if(state.nodes.length>=60)return hint('每张画布最多 60 个节点')
  const parent=selected(),id='n'+Date.now().toString(36)+Math.random().toString(36).slice(2,8)
  if((duplicate||kind==='blend')&&parent===source)return hint('先选一个处理节点')
  const next=duplicate?{...copy(find(parent)),id}:node(id,kind,parent)
  if(kind==='blend'&&!duplicate)next.inputs.push(source)
  try{compile([...state.nodes,next],id)}catch(e){return hint(e.message)}
  record()
  const p=positions()[parent],pos=point(p.x+(duplicate?0:310),p.y)
  while(Object.values(positions()).some(v=>Math.abs(v.x-pos.x)<W+20&&Math.abs(v.y-pos.y)<H+20))pos.y+=260
  positions()[id]=pos;state.nodes.push(next);state.selected=id
  render()
  if((pos.x+W)*view.z+view.x>stage.clientWidth||(pos.y+H)*view.z+view.y>stage.clientHeight)fit()
 }
 function remove(){
  const n=find(selected())
  if(!n)return hint('原图不能删除')
  const next=copy(state.nodes).filter(v=>v.id!==n.id)
  for(const v of next)v.inputs=v.inputs.map(k=>k===n.id?n.inputs[0]:k)
  try{for(const v of next)compile(next,v.id)}catch{return hint('删除后融合输入会重复，请先重新连线')}
  record();state.nodes=next;delete positions()[n.id];state.selected=n.inputs[0];render()
 }
 cards.onchange=e=>{
  const input=e.target,k=input.dataset.key,id=input.closest('article').dataset.id
  if(!k)return
  if(!input.checkValidity()||input.type==='number'&&input.value===''){render();return hint('参数超出范围，已还原')}
  record()
  find(id)[k]=k==='enabled'?input.checked:k==='engine'?input.value||null:Number(input.value)
  cards.querySelectorAll('article:not([data-id=source]) a').forEach(a=>a.remove())
  q('[data-act=undo]').disabled=false;q('[data-act=redo]').disabled=true
  select(id)
 }
 function local(e){
  const r=stage.getBoundingClientRect()
  return point(e.clientX-r.left,e.clientY-r.top)
 }
 stage.onwheel=e=>{
  if(e.target.closest(".bd-palette,#bd-styles"))return
  e.preventDefault()
  const p=local(e);zoom(Math.exp(-e.deltaY*.0014),p.x,p.y)
 }
 stage.onpointerdown=e=>{
  if(e.button!==0||e.target.closest('#bd-styles,.bd-palette,.bd-zoom,#bd-map'))return
  const card=e.target.closest('article'),id=card?.dataset.id
  if(e.target.hasAttribute('data-in'))return connect(id,+e.target.dataset.in)
  if(e.target.hasAttribute('data-out')){
   link=id;select(id);gesture={wire:true};stage.setPointerCapture(e.pointerId);return
  }
  if(id){link=null;select(id)}
  if(e.target.closest('button,input,select,a,label'))return
  if(!id){link=null;select(selected())}
  gesture={id,start:local(e),origin:copy(id?positions()[id]:view)}
  stage.setPointerCapture(e.pointerId)
 }
 stage.onpointermove=e=>{
  const p=local(e)
  if(link)return wires(point((p.x-view.x)/view.z,(p.y-view.y)/view.z))
  if(!gesture||gesture.wire)return
  const g=gesture,dx=p.x-g.start.x,dy=p.y-g.start.y
  if(g.id){
   if(!g.moved){undo.push(copy(state));if(undo.length>60)undo.shift();redo=[];g.moved=true}
   const pos=positions()[g.id]=point(g.origin.x+dx/view.z,g.origin.y+dy/view.z)
   const c=cards.querySelector('[data-id="'+g.id+'"]')
   c.style.left=pos.x+'px';c.style.top=pos.y+'px';wires()
  }else{view.x=g.origin.x+dx;view.y=g.origin.y+dy}
  transform()
 }
 stage.onpointerup=e=>{
  if(gesture?.wire){
   const input=document.elementFromPoint(e.clientX,e.clientY)?.closest('[data-in]')
   if(input)connect(input.closest('article').dataset.id,+input.dataset.in)
  }
  if(gesture?.moved){q('[data-act=undo]').disabled=false;q('[data-act=redo]').disabled=true}
  gesture=null;save()
 }
 stage.onpointercancel=()=>{gesture=null;link=null;wires()}
 map.onclick=e=>{
  const r=map.getBoundingClientRect()
  view.x=stage.clientWidth/2-(180*(e.clientX-r.left)/r.width-mini.x)*view.z/mini.k
  view.y=stage.clientHeight/2-(110*(e.clientY-r.top)/r.height-mini.y)*view.z/mini.k
  transform();save()
 }
 function commit(run){
  if(run&&!$('img').getAttribute('src'))return hint('请先上传主图，再运行分支。')
  const path=compile(state.nodes,selected())
  if(!path.length)return hint('请选择输出节点')
  if(!path.some(n=>n.enabled))return hint('请启用至少一个节点')
  signature=JSON.stringify(path);save();dialog.close()
  apply(path)
  if(run)execute()
 }
 function download(){
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify({version:1,state})],{type:'application/json'}))
  a.download='studio-board.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)
 }
 q('#bd-file').onchange=async e=>{
  const f=e.target.files[0];e.target.value=''
  if(!f)return
  try{
   if(f.size>150000)throw Error()
   const data=JSON.parse(await f.text())
   if(data.version!==1)throw Error()
   const s=validate(data.state)
   record();state=s;render();fit()
  }catch{hint('导入失败，请检查画布版本、节点和连线。')}
 }
 q('#bd-templates').onchange=e=>{
  const k=e.target.value;e.target.value=''
  if(!k)return
  record();load(k==='current'?getNodes():presets[k]());render();fit()
 }
 const library=q('#bd-library'),libraryKey='studio-board-library-v1'
 function projects(){
  try{
   const list=JSON.parse(localStorage.getItem(libraryKey)||'[]')
   return Array.isArray(list)?list:[]
  }catch{return []}
 }
 function refreshLibrary(){
  library.replaceChildren(new Option('已存画布…',''),...projects().map((v,i)=>new Option(v.name,i)))
 }
 refreshLibrary()
 function store(){
  const name=prompt('保存画布布局和参数，不含照片。最多保留 30 份。','修图方案 '+(projects().length+1))?.trim()
  if(!name)return
  const list=projects()
  if(list.length>=30&&!confirm('已满 30 份，是否替换最早的一份？'))return
  try{
   localStorage.setItem(libraryKey,JSON.stringify([{name:name.slice(0,60),state},...list].slice(0,30)))
   refreshLibrary();hint('已保存 '+name)
  }catch{hint('本机存储空间不足，请导出画布')}
 }
 library.onchange=()=>{
  if(library.value==='')return
  try{
   const next=validate(projects()[Number(library.value)].state)
   record();state=next;render();fit()
  }catch{hint('无法读取这份画布')}
  library.value=''
 }
 async function photo(file){
  if(!file||dialog.dataset.loading)return
  if($('img').getAttribute('src')&&!confirm('更换主图会清空原选区，保留画布节点。继续？'))return
  dialog.dataset.loading='yes'
  hint('正在本机载入主图…')
  const old=$('img').getAttribute('src')
  try{
   await uploadSource(file)
   outputs={};render()
   hint($('img').getAttribute('src')!==old?'主图已载入，节点布局不变。':'载入失败，请使用 20 MB 以内的 JPG、PNG 或 WebP。')
  }finally{delete dialog.dataset.loading}
 }
 q('#bd-photo').onchange=e=>{const file=e.target.files[0];e.target.value='';photo(file)}
 stage.ondragover=e=>e.preventDefault()
 stage.ondrop=e=>{e.preventDefault();e.stopPropagation();photo(e.dataTransfer.files[0])}
 const options=()=>Array.from($('template_id').options).filter(o=>o.value)
 const panel=q('#bd-styles'),category=q('#bd-category'),search=q('#bd-search')
 function matches(){
  const list=q('#bd-matches')
  list.replaceChildren()
  for(const o of options()){
   if(category.value&&category.value!==o.parentElement.label)continue
   if(!o.textContent.toLowerCase().includes(search.value.trim().toLowerCase()))continue
   const b=document.createElement('button')
   b.textContent=o.textContent
   b.onclick=()=>{
    let n=find(selected())
    if(n?.kind!=='ai'){
     if(compile(state.nodes,selected()).some(v=>v.kind==='ai'&&v.enabled))return hint('上游已有主生成节点，请选中它替换预设，或从原图新建分支。')
     add('ai');n=find(selected())
     if(n?.kind!=='ai')return
    }else record()
    n.preset_id=o.value;panel.hidden=true;render();fit()
   }
   list.append(b)
  }
  if(!list.children.length)list.textContent='没有匹配的预设，请更换关键词'
 }
 function styles(){
  panel.hidden=!panel.hidden
  if(panel.hidden)return
  category.replaceChildren(new Option('全部分类 · '+options().length,''),
    ...Array.from($('template_id').querySelectorAll('optgroup'),g=>new Option(g.label,g.label)))
  search.value='';matches();search.focus()
 }
 search.oninput=category.onchange=matches
 const actions={easy:()=>{dialog.close();$('board').click()},styles,store,photo:()=>q('#bd-photo').click(),close:()=>dialog.close(),undo:()=>swap(undo,redo),redo:()=>swap(redo,undo),fit,
  minus:()=>zoom(.8),plus:()=>zoom(1.25),copy:()=>add(null,true),remove,
  layout:()=>{record();layout();render();fit()},apply:()=>commit(false),run:()=>commit(true),
  export:download,import:()=>q('#bd-file').click()}
 dialog.onclick=e=>{
  if(dialog.dataset.loading)return
  const {act,add:kind}=e.target.dataset
  if(e.target.dataset.grade){
   record();load(presets[e.target.dataset.grade]());render();fit();hint('已切换本机调色方案，可撤销恢复之前的节点。')
  }
  if(act)actions[act]()
  if(kind)add(kind)
 }
 dialog.oncancel=e=>{if(!panel.hidden){e.preventDefault();panel.hidden=true;return}if(link){e.preventDefault();link=null;select(selected())}}
 dialog.onkeydown=e=>{
  if(e.target.closest('input,select,textarea'))return
  if((e.ctrlKey||e.metaKey)&&['z','y'].includes(e.key.toLowerCase())){
   e.preventDefault();actions[e.shiftKey||e.key.toLowerCase()==='y'?'redo':'undo']()
  }
  if(e.key==='Delete')remove()
  if(e.ctrlKey||e.metaKey||e.altKey)return
  if(e.key.toLowerCase()==='p')styles()
  if(e.key.toLowerCase()==='f')fit()
  if(e.key.toLowerCase()==='d')add(null,true)
  if(e.key==='+'||e.key==='=')zoom(1.25)
  if(e.key==='-')zoom(.8)
 }
 window.addEventListener('resize',()=>{if(dialog.open)transform()})
 return ()=>{
  panel.hidden=true;dialog.showModal()
  const current=JSON.stringify(getNodes())
  if(!loaded){
   try{
    const draft=JSON.parse(localStorage.getItem(storageKey))
    state=validate(draft.state);signature=draft.signature
    view=draft.view
    if(![view.x,view.y,view.z].every(Number.isFinite)||view.z<.08||view.z>2.5)throw Error()
   }catch{load(getNodes());signature=current;fit()}
   loaded=true
  }
  if(current!==signature&&results()[getNodes().at(-1)?.id]&&confirm('打开刚完成的处理步骤？当前草稿可通过撤销恢复。')){
   record();load(getNodes());signature=current;fit()
  }
  outputs=current===signature&&JSON.stringify(compile(state.nodes,selected()))===signature?results():{}
  render()
  if(signature!==current)hint('保留上次画布草稿。使用「切换方案 → 当前管线」载入工作台最新节点。')
 }
}
