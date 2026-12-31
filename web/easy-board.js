const looks={
 local:['自然清晰','轻提亮度和细节，适合日常照片'],
 soft:['柔光人像','提亮画面，减轻对比和饱和度'],
 vivid:['鲜明商品','增加色彩和对比，注意核对商品原色'],
 film:['电影质感','降低饱和度，加深明暗对比'],
 mono:['黑白纪实','去掉颜色，突出轮廓和明暗']
}

export function tuneLook([tone,detail], strength, brightness){
 const mix=value=>Number((1+(value-1)*strength/100).toFixed(4))
 return {light:Number((mix(tone.amount)+brightness/100).toFixed(4)),
  color:mix(tone.color),contrast:mix(tone.contrast),detail:mix(detail.amount)}
}

// Same near-black and near-white luminance bands as local proof review.
export function markExposure(pixels){
 let low=0,high=0
 for(let i=0;i<pixels.length;i+=4){
  const y=(19595*pixels[i]+38470*pixels[i+1]+7471*pixels[i+2]+32768)>>16
  if(y<8){
   low++
   pixels[i]=45;pixels[i+1]=150;pixels[i+2]=255;pixels[i+3]=200
  }else if(y>=248){
   high++
   pixels[i]=255;pixels[i+1]=55;pixels[i+2]=80;pixels[i+3]=200
  }else pixels[i+3]=0
 }
 return {low,high}
}

export function readStyle(text){
 const invalid=()=>{throw Error('请选择本工作台导出的简单修图配方（第 1 版）。')}
 if(text.length>4096)invalid()
 let value
 try{value=JSON.parse(text)}catch{invalid()}
 if(value?.format!=='studio-local-style-v1'||typeof value.look!=='string'||!Object.hasOwn(looks,value.look))invalid()
 const {look,strength,brightness,skin}=value
 for(const [n,min,max] of [[strength,0,100],[brightness,-20,20],[skin,0,100]]){
  if(!Number.isInteger(n)||n<min||n>max)invalid()
 }
 return {look,strength,brightness,skin}
}

export function easyBoard({$,presets,post,capture,work,uploadSource,professional,adopt}){
 const box=document.createElement('dialog')
 box.id='easy-board'
 box.innerHTML=`<header><b>无限画布　/　简单修图</b><div><button id="eb-pro">专业模式 · 编辑节点</button> <button id="eb-exit">返回工作台</button></div></header>
 <main><section>
 <h2>1　想要什么效果？</h2>
 <textarea id="eb-wish" rows="3" maxlength="350" placeholder="例如，日系低饱和，提亮 8%，保留自然肤色"></textarea>
 <label><input type="checkbox" id="eb-ai"> AI 理解复杂描述（需配置对话模型）</label>
 <p id="eb-mode">常用风格由本机识别，输入后可直接出片。</p>
 <div id="eb-looks">${Object.entries(looks).map(([id,[title]])=>`<button data-look="${id}">${title}</button>`).join('')}</div>
 <p id="eb-note"></p>
 <h2>2　选择照片</h2>
 <button id="eb-upload">上传照片</button> <button id="eb-example">用咖啡样片试试</button>
 <input hidden type="file" id="eb-file" accept="image/jpeg,image/png,image/webp">
 <p>支持 JPG、PNG、WebP，最大 20 MB。也可以拖到右侧。</p>
 <h2>3　确认效果</h2>
 <div id="eb-tune">
 <label>效果强度<input id="eb-strength" type="range" min="0" max="100" value="100"><output id="eb-power">100%</output></label>
 <label>亮度微调<input id="eb-light" type="range" min="-20" max="20" value="0"><output id="eb-level">0%</output></label>
 <label>自然肤质<input id="eb-skin" type="range" min="0" max="100" value="0"><output id="eb-skinValue">关</output></label>
 <p>单人近照建议从 40% 开始。保留皮肤纹理，不改变脸型。</p>
 <label id="eb-checkLight"><input type="checkbox" id="eb-warn" disabled> 检查亮暗区域</label>
 <p id="eb-stats" role="status" hidden></p>
 <button id="eb-reset">还原风格参数</button>
 <details id="eb-styles"><summary>复用修图配方</summary>
 <p>只保存风格、强度、亮度和肤质，不包含照片、文件名或文字要求。导入后可先预览，再决定是否出片。</p>
 <button id="eb-exportStyle">导出配方</button> <button id="eb-importStyle">导入配方</button>
 <input type="file" hidden id="eb-styleFile" accept=".json,application/json">
 <p role="status" id="eb-styleInfo"></p>
 </details>
 </div>
 <button id="eb-auto" hidden>自动选预设 · 一键出片</button>
 <p id="eb-report" role="status"></p>
 <div id="eb-path"></div>
 <p id="eb-cost">本机处理 · 0 元 · 仅调整整张照片，不使用选区，不改写原图。</p>
 <button id="eb-save" disabled>保存到我的成片</button>
 <div id="eb-original">
 <button id="eb-full" disabled>下载原尺寸 PNG</button>
 <p id="eb-size"></p>
 <details><summary>批量套用当前参数</summary>
 <p>仅处理下面选中的文件，按原尺寸输出 PNG。每批最多 10 张、合计 80 MB。交付包仅含编号 PNG，遇到坏图时停止。内部核对包会跳过坏图并附带含原文件名的清单。</p>
 <label><input type="checkbox" id="eb-clean" checked> 客户交付包（不含内部清单）</label>
 <input id="eb-batchFiles" type="file" multiple accept="image/jpeg,image/png,image/webp" aria-label="选择批量原片">
 <button id="eb-batch" disabled>批量下载 ZIP</button>
 <p id="eb-batchInfo" role="status"></p>
 </details>
 </div>
 <p id="eb-status" role="status"></p>
 <details><summary>想换背景、换装或用 AI 预设？</summary>
 <p>直接输入换景要求或预设编号，例如 Q01。云端生成前会确认引擎与次数。自动出片只处理整张主图，不使用画笔选区或参考图。</p></details>
 </section><section id="eb-stage">
 <div id="eb-empty">先选一张照片，预览会自动出现</div>
 <div id="eb-zoom" hidden role="group" aria-label="预览缩放">
  <button data-zoom="fit">适应</button><button data-zoom="pixel" title="一个图像像素对应一个 CSS 像素">原尺寸</button>
  <button data-zoom="2">2×</button><button data-zoom="4">4×</button>
  <output id="eb-scale"></output>
 </div>
 <div id="eb-window" tabindex="0" aria-label="照片细节，放大后可拖动或按方向键移动，双击恢复">
  <img hidden id="eb-result" alt="修图效果">
  <canvas id="eb-afterMask" hidden aria-hidden="true"></canvas>
  <div id="eb-clip"><img hidden id="eb-before" alt="原图"><canvas id="eb-beforeMask" hidden aria-hidden="true"></canvas></div>
 </div>
 <div hidden id="eb-slider"><button type="button" data-split="100">原图</button> <input type="range" aria-label="左右对比" min="0" max="100" value="50"> <button type="button" data-split="50">对比</button><button type="button" data-split="0">修后</button></div>
 </section></main>`
 document.body.append(box)
 const q=id=>box.querySelector('#eb-'+id)
 const slider=q('slider').querySelector('input')
 let look='local',revision=0,preview,recipe,originalFile,fileSource
 const status=t=>q('status').textContent=t
 const source=()=>$('img').getAttribute('src')
 const viewport=q('window')
 let zoom='fit',dx=0,dy=0,drag=null,viewSource
 function draw(){
  const img=q('result')
  if(img.hidden||!img.naturalWidth)return
  const w=viewport.clientWidth,h=viewport.clientHeight
  const fit=Math.min(w/img.naturalWidth,h/img.naturalHeight)
  const scale=zoom==='pixel'?1:fit*(zoom==='fit'?1:Number(zoom))
  const width=img.naturalWidth*scale,height=img.naturalHeight*scale
  const bound=(offset,extent)=>Math.sign(offset)*Math.min(Math.abs(offset),Math.max(0,extent/2))
  dx=bound(dx,width-w);dy=bound(dy,height-h)
  const transform='translate('+((w-width)/2+dx)+'px,'+((h-height)/2+dy)+'px)'
  for(const layer of [img,q('before'),q('afterMask'),q('beforeMask')]){
   Object.assign(layer.style,{width:width+'px',height:height+'px',transform})
  }
  viewport.classList.toggle('movable',width>w+.1||height>h+.1)
  q('scale').textContent=Math.round(scale*100)+'%'
  for(const button of q('zoom').querySelectorAll('button')){
   button.setAttribute('aria-pressed',button.dataset.zoom===zoom)
  }
 }
 function hideExposure(){
  for(const id of ['beforeMask','afterMask']){
   const canvas=q(id)
   canvas.hidden=true
   canvas.width=canvas.height=0
  }
  q('stats').hidden=true
 }
 function exposureMask(img,canvas){
  canvas.width=img.naturalWidth;canvas.height=img.naturalHeight
  const ctx=canvas.getContext('2d',{willReadFrequently:true})
  ctx.drawImage(img,0,0)
  let low=0,high=0
  for(let y=0;y<canvas.height;y+=128){
   const strip=ctx.getImageData(0,y,canvas.width,Math.min(128,canvas.height-y))
   const counts=markExposure(strip.data)
   low+=counts.low;high+=counts.high
   ctx.putImageData(strip,0,y)
  }
  canvas.hidden=false
  const percent=n=>(100*n/(canvas.width*canvas.height)).toFixed(1)+'%'
  return {low:percent(low),high:percent(high)}
 }
 function showExposure(){
  if(!q('warn').checked||q('result').hidden)return hideExposure()
  try{
   const a=exposureMask(q('before'),q('beforeMask'))
   const b=exposureMask(q('result'),q('afterMask'))
   q('stats').textContent='原图 → 修后（整张预览）\n蓝色近黑 '+a.low+' → '+b.low+'\n红色近白 '+a.high+' → '+b.high+'\n标记仅用于检查，不会导出。'
   q('stats').hidden=false
  }catch{
   hideExposure();q('warn').checked=false
   q('stats').textContent='当前设备无法绘制标记，仍可正常保存。'
   q('stats').hidden=false
  }
 }
 q('warn').onchange=showExposure
 function resetView(mode){
  zoom=mode;dx=dy=0;drag=null;draw()
 }
 q('zoom').onclick=e=>{if(e.target.dataset.zoom)resetView(e.target.dataset.zoom)}
 viewport.ondblclick=()=>resetView('fit')
 viewport.onpointerdown=e=>{
  if(e.button!==0||!viewport.classList.contains('movable')||drag)return
  viewport.setPointerCapture(e.pointerId)
  drag={id:e.pointerId,x:e.clientX-dx,y:e.clientY-dy}
 }
 viewport.onpointermove=e=>{
  if(drag?.id!==e.pointerId)return
  dx=e.clientX-drag.x;dy=e.clientY-drag.y;draw()
 }
 viewport.onlostpointercapture=()=>{drag=null}
 viewport.onkeydown=e=>{
  const step={ArrowLeft:[32,0],ArrowRight:[-32,0],ArrowUp:[0,32],ArrowDown:[0,-32]}[e.key]
  if(!step||!viewport.classList.contains('movable'))return
  e.preventDefault();dx+=step[0];dy+=step[1];draw()
 }
 new ResizeObserver(draw).observe(viewport)
 slider.oninput=()=>q('clip').style.clipPath='inset(0 '+(100-slider.value)+'% 0 0)'
 let timer
 for(const b of box.querySelectorAll('[data-split]'))b.onclick=()=>{
  slider.value=b.dataset.split;slider.oninput()
 }
 function values(){
  const strength=+q('strength').value, brightness=+q('light').value
  q('power').textContent=strength+'%'
  q('level').textContent=(brightness>0?'+':'')+brightness+'%'
  const skin=Number(q('skin').value)
  q('skinValue').textContent=skin?skin+'%':'关'
  return {...tuneLook(presets[look](),strength,brightness),skin:skin/100}
 }
 q('skin').oninput=q('strength').oninput=q('light').oninput=()=>{
  values();clearTimeout(timer);revision++;recipe=null;q('save').disabled=q('full').disabled=true
  status('正在更新预览…')
  timer=setTimeout(refresh,180)
 }
 q('exportStyle').onclick=()=>{
  const data={format:'studio-local-style-v1',look,strength:+q('strength').value,
   brightness:+q('light').value,skin:+q('skin').value}
  const link=document.createElement('a')
  link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}))
  link.download=looks[look][0]+'-强度'+data.strength+'-亮度'+data.brightness+'-肤质'+data.skin+'.json'
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),30000)
  q('styleInfo').textContent='已请求下载 '+link.download
 }
 q('importStyle').onclick=()=>q('styleFile').click()
 q('styleFile').onchange=async e=>{
  const file=e.target.files[0]
  e.target.value=''
  if(!file||box.inert)return
  lock(true)
  try{
   if(file.size>4096)throw Error('配方文件不能超过 4 KB。')
   const style=readStyle(await file.text())
   look=style.look
   q('strength').value=style.strength
   q('light').value=style.brightness
   q('skin').value=style.skin
   await refresh()
   q('styleInfo').textContent='已套用「'+looks[look][0]+'」配方。未保存照片。'
  }catch(err){q('styleInfo').textContent=err.message+' 当前参数未变。'}
  finally{lock(false)}
 }
 q('reset').onclick=()=>{
  q('strength').value=100;q('light').value=0;q('skin').value=0;refresh()
 }
 function clear(){
  clearTimeout(timer)
  revision++;recipe=null;q('save').disabled=q('full').disabled=true
  if(preview)URL.revokeObjectURL(preview)
  preview=null
  for(const k of ['before','result','slider','zoom'])q(k).hidden=true
  q('warn').disabled=true
  hideExposure()
  viewport.classList.remove('movable')
  drag=null
  q('empty').hidden=false
 }
 async function refresh(){
  clear()
  const seq=revision
  const auto=!!q('wish').value.trim()
  q('report').textContent=''
  q('tune').hidden=q('looks').hidden=q('note').hidden=q('save').hidden=q('cost').hidden=auto
  q('original').hidden=auto
  q('size').textContent=''
  q('auto').hidden=!auto
  q('auto').disabled=!source()
  if(auto){
   q('path').textContent='匹配预设 → 自动设置参数 → 保存整图副本'
   q('empty').textContent='请先上传照片，或使用咖啡样片'
   if(source()){
    q('before').src=source();q('before').hidden=false;q('clip').style.clipPath='none';q('before').removeAttribute('style')
    q('empty').hidden=true;status('当前显示原图。仅使用主图，不应用选区和参考图。')
   }
   return
  }
  status('')
  for(const b of box.querySelectorAll('[data-look]'))b.setAttribute('aria-pressed',b.dataset.look===look)
  const params=values()
  q('note').textContent=looks[look][1]
  q('path').textContent='原图 → '+(params.color===0?'转黑白':'调整光线与颜色')+' → 保存副本'
  q('upload').textContent=source()?'换一张照片':'上传照片'
  q('empty').textContent='先选一张照片，预览会自动出现'
  if(!source())return
  const original=source()
  const plan={source:original.split('/').pop(),mode:'edit',engine:'mock',flow:'daily',...params,style:'简单修图 · '+looks[look][0]}
  q('empty').textContent='正在本机生成预览…'
  try{
   const blob=await post('director/draft',plan,true)
   if(seq!==revision)return
   preview=URL.createObjectURL(blob)
   q('before').src=original;q('result').src=preview
   await Promise.all([q('before').decode(),q('result').decode()])
   if(seq!==revision)return
   slider.oninput()
   for(const k of ['before','result','slider','zoom'])q(k).hidden=false
   if(viewSource!==original){viewSource=original;resetView('fit')}
   else draw()
   q('empty').hidden=true
   q('warn').disabled=false
   showExposure()
   recipe=plan;q('save').disabled=false
   const available=originalFile && fileSource===original
   q('full').disabled=!available
   q('size').textContent='成片库尺寸 '+q('result').naturalWidth+' × '+q('result').naturalHeight+'。'+
    (available?'原尺寸下载使用本次选择的文件重新处理，不写入成片库。细节可能与缩小预览略有不同。':'请在这里重新选择原文件以下载原尺寸。')
   status(blob.skin==='skipped'?'未检测到清晰单人脸，已跳过肤质处理，仍可保存调色。':blob.skin==='applied'?'已局部柔化肤色过渡，建议对比检查眼周和皮肤纹理。':'拖动滑块对比。放大后可拖动照片，双击恢复全图。')
  }catch(e){if(seq===revision)q('empty').textContent='预览失败 · '+e.message}
 }
 function lock(value){box.inert=value}
 async function upload(file){
  if(!file||box.inert)return
  if(source()&&!confirm('换照片会清空工作台原选区，继续吗？'))return
  const old=source()
  lock(true)
  try{
   status('载入中…')
   await uploadSource(file)
   slider.value=50
   if(old===source())throw Error('载入失败，请核对格式、尺寸与文件大小。')
   originalFile=file;fileSource=source()
   await refresh()
  }catch(e){status(e.message)}finally{lock(false)}
 }
 q('upload').onclick=()=>q('file').click()
 q('file').onchange=e=>{const file=e.target.files[0];e.target.value='';upload(file)}
 q('stage').ondragover=e=>e.preventDefault()
 q('stage').ondrop=e=>{e.preventDefault();upload(e.dataTransfer.files[0])}
 q('example').onclick=async()=>{
  try{
   const r=await fetch('/static/samples/coffee.png')
   if(!r.ok)throw Error()
   await upload(new File([await r.blob()],'coffee.png',{type:'image/png'}))
  }catch{status('样片读取失败，请上传照片。')}
 }
 q('looks').onclick=e=>{if(e.target.dataset.look){look=e.target.dataset.look;refresh()}}
 function batchState(){
  const files=Array.from(q('batchFiles').files)
  const bytes=files.reduce((n,f)=>n+f.size,0)
  const invalid=files.length>10||bytes>80*1024**2
  q('batch').disabled=!files.length||invalid
  q('batchInfo').textContent=invalid?'请减少所选文件，每批最多 10 张、合计 80 MB。':
   files.length?'已选 '+files.length+' 张 · '+(bytes/1024**2).toFixed(1)+' MB':''
 }
 q('batchFiles').onchange=batchState
 q('batch').onclick=()=>work(async()=>{
  const files=Array.from(q('batchFiles').files)
  if(!files.length||q('batch').disabled)return
  const params=values(),delivery=q('clean').checked
  if(!confirm('将「'+looks[look][0]+'」当前参数应用到所选 '+files.length+' 张照片，下载'+(delivery?'客户交付包':'含原文件名的内部核对包')+'。仅在本机处理，不写入成片库。继续吗？'))return
  lock(true)
  try{
   q('batchInfo').textContent='正在逐张处理 '+files.length+' 张原片，请保持窗口打开…'
   const form=new FormData()
   form.append('delivery',String(delivery))
   for(const file of files)form.append('files',file,delivery?'photo':file.name)
   for(const [name,value] of Object.entries(params))form.append(name,value)
   const blob=await post('director/full-batch',form,true)
   const link=document.createElement('a')
   link.href=URL.createObjectURL(blob)
   link.download=delivery?'成片交付.zip':'内部核对-'+looks[look][0]+'.zip'
   link.click()
   setTimeout(()=>URL.revokeObjectURL(link.href),60000)
   q('batchFiles').value='';batchState()
   q('batchInfo').textContent='已导出 '+blob.completed+' 张，失败 '+(files.length-Number(blob.completed))+' 张。'+(delivery?'交付包不含内部清单。':'请查看 report.json。')
  }catch(e){q('batchInfo').textContent=e.message}finally{lock(false)}
 })
 q('full').onclick=()=>work(async()=>{
  if(!recipe||!originalFile||source()!==fileSource)return
  lock(true)
  try{
   status('正在本机处理原尺寸照片…')
   const form=new FormData()
   form.append('file',originalFile,'original')
   for(const key of ['light','contrast','color','detail','skin'])form.append(key,recipe[key])
   const blob=await post('director/full-size',form,true)
   const link=document.createElement('a')
   link.href=URL.createObjectURL(blob)
   link.download=originalFile.name.replace(/\.[^.]+$/,'')+'-精修.png'
   link.click()
   setTimeout(()=>URL.revokeObjectURL(link.href),60000)
   status(blob.skin==='skipped'?'已开始下载，原图未检测到清晰单人脸，已跳过肤质处理。':'原尺寸 PNG 已开始下载。')
  }catch(e){status(e.message)}finally{lock(false)}
 })
 q('save').onclick=()=>work(async()=>{
  if(!recipe)return
  lock(true)
  try{
   const saved=await post('director/local',recipe)
   box.close();await capture(saved)
  }catch(e){status(e.message)}finally{lock(false)}
 })
 q('wish').oninput=refresh
 q('ai').onchange=()=>q('mode').textContent=q('ai').checked?'将通过对话模型挑选预设并制定步骤，可能计费。':'常用风格由本机识别，输入后可直接出片。'
 q('auto').onclick=()=>work(async()=>{
  const text=q('wish').value.trim(),cloud=q('ai').checked
  if(!text||!source())return
  if(cloud&&!confirm('向工作台配置的对话模型发送文字要求、预设名称和画质指标，不发送照片。可能产生费用，继续吗？'))return
  lock(true)
  const report=t=>q('report').textContent=t
  try{
   status('');report('正在匹配摄影预设…')
   const result=await post('assistant/auto',{text,cloud,engine:$('engine').value,source:source().split('/').pop()})
   const {graph,title,steps,engine,model}=result
   const route=title+' · '+steps.join(' → ')
   report(route)
   const {calls}=await post('studio/estimate',graph)
   if(calls.length&&!confirm(route+'\n将主图与要求发送给 '+engine+' '+(model||'')+'，共 '+calls.length+' 次图片生成，可能收费。确认出片？')){
    status('已取消，未提交图片生成。');return
   }
   const {id}=await post('studio/runs',{...graph,confirmed_calls:calls.length})
   let run
   do{
    await new Promise(resolve=>setTimeout(resolve,650))
    const res=await fetch('/api/studio/runs/'+id)
    if(!res.ok)throw Error('请在工作台运行记录查看进度，避免重复提交。')
    run=await res.json()
    report(route+' · 已完成 '+run.steps.filter(s=>s.output).length+'/'+steps.length)
   }while(run.status==='running')
   if(!run.result||run.status!=='done')throw Error(run.error||'处理未完成，请检查运行记录')
   box.close()
   await adopt(run)
   await capture(run.result)
  }catch(e){report(e.message)}finally{lock(false)}
 })
 q('exit').onclick=()=>box.close()
 q('pro').onclick=()=>{box.close();professional()}
 box.oncancel=e=>{if(box.inert)e.preventDefault()}
 box.onclose=()=>{clear();q('clean').checked=true;q('batchFiles').value='';batchState();q('warn').checked=false;originalFile=null;fileSource=null}
 return ()=>{box.showModal();refresh()}
}
