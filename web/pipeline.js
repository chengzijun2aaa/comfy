import {easyBoard} from './easy-board.js?v=090-exposure'
import {mountBoard} from './board.js?v=easy1'

const kinds={ai:'主预设生成',style:'搭配预设生成',tone:'基础调色',detail:'细节锐化',blend:'双路融合',resize:'本地放大'}
const engines={mock:'Mock 演示',openai_gpt:'GPT Image',gemini:'Gemini',flux_fal:'FLUX (fal.ai)',seedream:'Seedream',qwen_wan:'Qwen/Wan',runninghub:'RunningHub'}
const states={running:'处理中',pending:'等待',bypass:'跳过',cached:'复用',failed:'失败',paused:'已暂停',done:'完成',interrupted:'中断'}
const opt=(v,t,sel)=>`<option value="${v}" ${v===sel?'selected':''}>${t}</option>`
const url=id=>'/api/series/image/'+id
const node=(id,kind,input,values={})=>({id,kind,inputs:[input],enabled:true,amount:kind==='detail'?1.08:kind==='resize'?2:kind==='blend'?.35:1,contrast:1,color:1,...values})
const grade=(amount,contrast,color,detail)=>[node('tone','tone','source',{amount,contrast,color}),node('fine','detail','tone',{amount:detail})]
const presets={
 soft:()=>grade(1.06,.95,.94,1.04),
 vivid:()=>grade(1.03,1.08,1.12,1.18),
 mono:()=>grade(1.02,1.14,0,1.15),
 film:()=>grade(.98,1.12,.83,1.09),
 print:()=>[...grade(1,1.02,1,1.12),node('large','resize','fine')],

 one:()=>[node('main','ai','source'),node('fine','detail','main')],
 local:()=>[node('base','tone','source',{amount:1.04,contrast:1.04,color:1.05}),node('fine','detail','base',{amount:1.25})],
 two:()=>[node('main','ai','source'),node('second','style','main'),node('fine','detail','second')],
 fork:()=>[node('main','ai','source'),node('base','tone','source',{contrast:1.06}),node('merge','blend','main',{inputs:['main','base']})]
}
function mountPipeline({$,post,work,plan,restore,capture,update,msg,uploadSource}){
 const host=document.createElement('div')
 host.id='pipe'
 $('instructions').before(host)
 host.innerHTML=`<div class="pipe-bar"><b>处理步骤</b><button id="pipe-exit">退出多步处理</button>
 <select id="pipe-preset" aria-label="管线方案"><option value="one">标准精修 · 一次生成</option><option value="local">本地调色 · 免费</option><option value="two">双预设 · 串行生成</option><option value="fork">生成与原图调色 · 双路融合</option><option value="" disabled>自定义管线</option></select>
 <select id="pipe-past" aria-label="运行历史"><option>运行记录</option></select></div>
 <div id="pipe-guide"></div><p id="pipe-desc"></p><div id="pipe-nodes"></div>
 <div class="pipe-bar"><select aria-label="追加类型" id="pipe-add-kind">${Object.entries(kinds).map(([k,v])=>opt(k,v,'detail')).join('')}</select>
 <button id="pipe-add">＋ 追加节点</button><button id="pipe-run">运行管线</button></div>
 <p id="pipe-status" role="status"></p>`
 const get=k=>host.querySelector('#pipe-'+k)
 let nodes=presets.one(),run=null,custom=false,previous=[],dirty=false
 const status=text=>get('status').textContent=text
 const changed=()=>{custom=dirty=true;get('preset').value='';status('管线已修改，执行时将重新校验上游结果。');update();draw()}
 function explain(){
   const used=path()
   const calls=used.filter(n=>['ai','style'].includes(n.kind)&&(n.engine||$('engine').value)!=='mock').length
   get('guide').textContent='原图 → '+used.map(n=>kinds[n.kind]).join(' → ')+' → 我的成片。'+
     (calls?'最多 '+calls+' 次模型生成，提交前确认费用。':'仅本机处理，免费。')+
     ' 「运行到此」只看这一步的结果，「运行管线」执行到最后。'
 }
 function draw(){
   explain()
   get('desc').textContent=nodes.some(n=>n.kind==='style'&&n.enabled)?'请在上方选择两套预设。搭配节点单独生成，只借用勾选的元素。':'单次生成会合并两套预设要求。本地节点只执行下方参数，不调用模型。'
   get('nodes').innerHTML=nodes.map((n,i)=>{
     const label=id=>id==='source'?'原图':`${nodes.findIndex(x=>x.id===id)+1} · ${kinds[nodes.find(x=>x.id===id)?.kind]}`
     const inputOptions=sel=>['source',...nodes.slice(0,i).map(x=>x.id)].map(id=>opt(id,label(id),sel)).join('')
     const chosen=Array.from($('template_id').options).find(o=>o.value===n.preset_id&&n.preset_id)
     const presetName=chosen?.textContent.replaceAll('&','&amp;').replaceAll('<','&lt;')||''
     const s=run?.steps.find(s=>s.id===n.id)
     const range=(key,title,min,max)=>`<label>${title} <input aria-label="${title}" data-param="${key}" type="number" value="${n[key]??0}" min="${min}" max="${max}" step=".01"></label>`
     const param={
       tone:range('amount','亮度',.5,1.5)+range('contrast','对比度',.5,1.5)+range('color','饱和度',0,2)+range('warmth','冷暖',-.25,.25),
       detail:range('amount','锐度',0,2),blend:range('amount','第二路占比',0,1),resize:range('amount','倍率 · 最长 3072 px',1,2)
     }
     return `<section data-i="${i}"><div><label><input type="checkbox" data-enable ${n.enabled?'checked':''}> ${i+1}　${kinds[n.kind]} ${presetName}</label>
      <small>${s?(dirty?'上次 · ':'')+states[s.status]+(s.ms?` · ${(s.ms/1000).toFixed(1)} s`:''):''}</small></div>
      <div class="pipe-options">${n.inputs.map((v,j)=>`<label>输入${n.inputs.length>1?j+1:''} <select aria-label="输入 ${i+1}-${j+1}" data-port="${j}">${inputOptions(v)}</select></label>`).join('')}
      ${param[n.kind]??`<select aria-label="模型 ${i+1}" data-engine>${opt('','跟随上方引擎',n.engine||'')+Object.entries(engines).filter(([k])=>n.kind==='ai'||k!=='runninghub').map(([k,v])=>opt(k,v,n.engine)).join('')}</select>`}</div>
      <div class="pipe-actions">${s?.output?`<a target="_blank" href="${url(s.output)}"><img alt="查看步骤 ${i+1}" src="${url(s.output)}"></a>`:''}
      <button data-step ${!n.enabled?'disabled':''}>${s?.output?'重跑此步':'运行到此'}</button><button data-drop ${nodes.length===1?'disabled':''} title="移除节点">移除</button></div></section>`
   }).join('')
   get('run').textContent=run?'继续运行至成片':'运行管线'
 }
 async function refresh(){
   const r=await fetch('/api/studio/runs')
   if(!r.ok)return
   previous=(await r.json()).items
   get('past').replaceChildren(new Option('运行记录 · 恢复现场',''),...previous.map(r=>new Option(`${new Date(r.created).toLocaleString()} · ${states[r.status]} · ${r.calls.map(e=>engines[e]).join('+')||'本地/复用'}`,r.id)))
 }
 function showRun(){
   draw()
   status(run.error||`${states[run.status]} · ${run.steps.filter(x=>x.output).length}/${run.steps.length} 步 · 本次预计成本 $${run.cost_usd.toFixed(3)}${run.status==='paused'?' · 点击继续运行至成片':''}`)
 }
 async function watch(id){
   for(;;){
     const r=await fetch('/api/studio/runs/'+id)
     if(!r.ok)throw Error('读取失败，请从运行记录恢复')
     run=await r.json();dirty=false;showRun()
     if(run.status!=='running')break
     await new Promise(resolve=>setTimeout(resolve,950))
   }
   await refresh()
   if(run.result&&run.status==='done')await capture(run.result)
   else msg(run.error||'中间结果已保存，可继续执行。',!!run.error)
 }
 async function send(body,path){
   const res=await fetch('/api/studio/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
   const v=await res.json()
   if(!res.ok)throw Error(typeof v.detail==='string'?v.detail:v.detail?.[0]?.msg||'请检查参数')
   return v
 }
 function execute(stop=''){
   return work(async()=>{
     try{
       const body={plan:await plan(),nodes,resume:run?.id||null,stop_after:stop,rerun:stop}
       const {calls,steps}=await send(body,'estimate')
       if(calls.length&&!confirm(`将所需照片、参考素材及要求发送至 ${calls.map(k=>engines[k]).join(' → ')}。\n共 ${calls.length} 次云端生成，可能产生费用。确认执行？`))return
       if(!stop&&run?.status==='done'&&steps.every(s=>s.status!=='pending')&&JSON.stringify(run.graph.nodes)===JSON.stringify(nodes)&&run.graph.plan.mask==body.plan.mask)return capture(run.result)
       const {id}=await send({...body,confirmed_calls:calls.length},'runs')
       status('已提交，关闭页面后可从运行记录恢复。')
       await watch(id)
     }catch(e){status(e.message);$('workflow').open=true;throw e}
   })
 }
 function set(next,record=null){
   nodes=structuredClone(next||presets.one());run=record;custom=!!next;dirty=false
   get('preset').value=next?'':'one'
   if(record)showRun();else{status('');draw()}
   if(custom)$('workflow').open=true
   update()
 }
 get('past').onchange=e=>work(async()=>{
   const r=previous.find(x=>x.id===e.target.value)
   if(!r)return
   await restore(r.graph.plan)
   set(r.graph.nodes,r)
   if(r.status==='running')await watch(r.id)
   else if(r.status==='done'&&r.result)await capture(r.result)
 })
 get('preset').onchange=e=>{
   nodes=presets[e.target.value]();run=null;custom=true;dirty=false;status('');draw();update()
 }
 get('nodes').onchange=e=>{
   const t=e.target,n=nodes[Number(t.closest('section').dataset.i)]
   if(t.hasAttribute('data-enable'))n.enabled=t.checked
   if(t.hasAttribute('data-engine'))n.engine=t.value||null
   if(t.dataset.port!=null)n.inputs[Number(t.dataset.port)]=t.value
   if(t.dataset.param)n[t.dataset.param]=Number(t.value)
   changed()
 }
 get('nodes').onclick=e=>{
   const t=e.target.closest('button')
   if(!t)return
   const i=Number(t.closest('section').dataset.i),n=nodes[i]
   if(t.hasAttribute('data-step'))return execute(n.id)
   nodes.splice(i,1)
   for(const m of nodes)m.inputs=m.inputs.map(x=>x===n.id?n.inputs[0]:x)
   changed()
 }
 get('add').onclick=()=>{
   if(nodes.length>=12)return status('最多 12 个节点')
   const kind=get('add-kind').value
   const n=node('n'+Date.now(),kind,nodes.at(-1).id)
   if(kind==='blend')n.inputs.push('source')
   nodes.push(n);changed()
 }
 get('exit').onclick=()=>{custom=false;$('workflow').open=false;update();msg('已恢复单张生成。展开处理步骤可继续编辑。')}
 get('run').onclick=()=>execute()
 const professional=mountBoard({$,node,kinds,engines,presets,getNodes:()=>nodes,execute,uploadSource,
   results:()=>dirty||!run||$('img').getAttribute('src')!==url(run.graph.plan.source)?{}:Object.fromEntries((run?.steps||[]).filter(s=>s.output).map(s=>[s.id,url(s.output)])),
   apply:path=>{
     nodes=path
     changed()
     $('workflow').open=true
     host.scrollIntoView({block:'start'})
   }
 })
 $('board').onclick=easyBoard({$,presets,post,capture,work,uploadSource,professional,
   adopt:async r=>{await restore(r.graph.plan);set(r.graph.nodes,r)}
 })
 $('workflow').addEventListener('toggle',()=>{if($('workflow').open)refresh().catch(()=>status('无法加载运行记录'));update()})
 draw()
 function path(){
   const used=new Set([nodes.at(-1).id])
   for(const n of nodes.slice().reverse())if(used.has(n.id)){
     for(const input of n.enabled?n.inputs:n.inputs.slice(0,1))used.add(input)
   }
   return nodes.filter(n=>n.enabled&&used.has(n.id))
 }
 const models=()=>path().filter(n=>['ai','style'].includes(n.kind)&&(n.engine||$('engine').value)!=='mock').map(n=>engines[n.engine||$('engine').value]||'自定义渠道').join(' → ')
 const route=()=>path().map(n=>kinds[n.kind]).join(' · ')
 return {execute,set,models,route,explain,snapshot:()=>nodes,using:()=>custom||$('workflow').open}
}

export {mountPipeline}
