export function races({state,api,esc,openModal,closeModal,toast,refresh}){
 function compare(id){
  const item=state.activeOrder.groups.flatMap(g=>g.items).find(i=>i.id===id)
  const jobs=item.jobs.filter(j=>j.status==='succeeded')
  const choices=jobs.map((j,i)=>`<option value="${i}">v${j.variant_index} · ${esc(j.model||j.provider)}</option>`).join('')
  openModal({wide:true,title:'同图对比 · '+item.original_filename,bodyHtml:`
   <p class="muted">可切换两侧版本。标记优选会审核通过该版本，其他版本保持不变。</p>
   <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px">${[0,1].map(i=>`
    <section data-side="${i}" style="min-width:0;display:grid;gap:10px">
     <select style="width:100%">${choices}</select>
     <a target="_blank" rel="noopener"><img style="width:100%;height:38vh;object-fit:contain;background:#101722;border-radius:10px"></a>
     <p></p><button class="btn btn-primary">优选并审核通过</button>
    </section>`).join('')}</div>`,
   footerButtons:[{label:'关闭',onClick:closeModal}]})
  document.querySelectorAll('#modal-body [data-side]').forEach((side,i)=>{
   const select=side.querySelector('select')
   select.value=String(jobs.length-2+i)
   select.onchange=()=>{
    const j=jobs[+select.value]
    const other=document.querySelector('#modal-body [data-side="'+(1-i)+'"] select')
    if(other) for(const o of other.options)o.disabled=o.value===select.value
    const url='/api/media/job/'+encodeURIComponent(j.id)+'/output?t='+encodeURIComponent(j.updated_at)
    side.querySelector('img').src=side.querySelector('a').href=url
    side.querySelector('p').textContent=`${state.providerLabels[j.provider]||j.provider} · 质检 ${j.qa_score>=0?j.qa_score:'待测'} · ${(j.duration_ms/1000).toFixed(1)} 秒 · 估算 ¥${Number(j.cost_cny).toFixed(4)}`
    const b=side.querySelector('button')
    b.disabled=j.review_status==='approved'
    b.textContent=b.disabled?'已通过':'优选并审核通过'
    b.onclick=async()=>{
     if(!confirm('确认审核通过 v'+j.variant_index+'？已分享订单的客户将可查看该样片。'))return
     try{
      await api('/api/jobs/'+j.id+'/review',{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({review_status:'approved'})})
      closeModal();await refresh()
     }catch(e){toast(e.message,'err')}
    }
   }
   select.onchange()
  })
 }
 function setup(groupId){
  const order=state.activeOrder
  const g=order.groups.find(v=>v.id===groupId)
  if(!g?.items.length)return toast('请先上传原图','err')
  const path='/api/orders/'+order.id+'/pk'
  const post=(route,body)=>api(path+route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  let token=null,seq=0
  openModal({title:'同图多模型对比 · '+g.name,bodyHtml:`
   <div id="race-form">
   <p class="muted">选 2–4 个渠道，使用同一原图、提示词和画质档位。不同引擎可能忽略种子。可通过多个自定义渠道对比同一平台的不同模型。</p>
   <div class="pk-checks">${state.providers.map(p=>`<label class="pk-check"><input type="checkbox" value="${esc(p.id)}" ${p.configured?'':'disabled'}>${esc(p.label||p.id)} ${esc(p.model||'')}${p.configured?'':' · 未配置'}</label>`).join('')}<label class="pk-check"><input type="checkbox" value="mock">本机演示 B · 测试流程</label></div>
   ${state.providers.some(p=>p.id==='openai_gpt'&&p.configured)?`<details><summary>同一 GPT 渠道 · 指定模型</summary>
    <p class="muted">请核实渠道支持的模型与价格。各版本沿用渠道单价或通用估算，实际可能不同。</p>
    <div class="pk-checks">${['gpt-image-2','gpt-image-2.5-flare','gpt-image-2.5-sunburst','gpt-image-2.6-flare','gpt-image-2.6-sunburst'].map(m=>`<label class="pk-check"><input type="checkbox" value="openai_gpt@${m}">${m}</label>`).join('')}</div></details>`:''}
   <label class="field">试片范围<select id="race-item">${g.items.map(i=>`<option value="${esc(i.id)}">${esc(i.original_filename)}</option>`).join('')}<option value="">整组 · ${g.items.length} 张</option></select></label>
   <label class="field">画质<select id="race-quality"><option value="low">低</option><option selected value="medium">中</option><option value="high">高</option></select></label>
   <label class="field">本次生成预算（人民币）<input id="race-budget" type="number" min="0" step="0.01" placeholder="填写预算后提交"></label>
   <button class="btn btn-sm" type="button" id="race-fit" hidden>按预算取前几张</button>
   <p id="race-detail" role="status" style="white-space:pre-line;line-height:1.9"></p>
   <p class="muted">估算不含可选视觉质检等额外费用。渠道价格可能变化，以服务商账单为准。</p></div>`,
   footerButtons:[{label:'取消',onClick:closeModal},{label:'确认对比',cls:'btn-primary',onClick:submit}]})
  const root=document.querySelector('#race-form'),button=document.querySelector('#modal-footer button:last-child')
  const budget=root.querySelector('#race-budget'),detail=root.querySelector('#race-detail')
  const fit=root.querySelector('#race-fit')
  let subset=null
  fit.onclick=()=>{subset=g.items.slice(0,Number(fit.dataset.count)).map(i=>i.id);estimate()}
  function display(){
   button.disabled=true
   if(!token)return
   const {lines,total,calls,full,items}=token
   const over=budget.value!==''&&Number(budget.value)<total
   const count=total?Math.min(g.items.length,Math.floor((Number(budget.value)+1e-9)*items.length/total)):g.items.length
   fit.hidden=!over||!count
   fit.dataset.count=count
   fit.textContent='按预算改为前 '+count+' 张'
   detail.textContent=lines.map(v=>v.label+' · '+v.basis+' ¥'+v.unit+'/张').join('\n')+
    `\n${items.length} 张 × ${lines.length} 渠道，共 ${calls} 次 · 预计 ¥${total.toFixed(4)}\n整组预计 ¥${full.toFixed(4)}`+
    (budget.value!==''?' · 预算可试 '+count+' 张':'')+
    (subset?'\n本次按分组顺序取前 '+items.length+' 张':'')+
    (over?' · 已超预算，请减少数量或降低画质':'')
   button.disabled=over||budget.value===''||!budget.validity.valid
  }
  async function estimate(){
   const current=++seq
   token=null;button.disabled=true;fit.hidden=true
   const providers=Array.from(root.querySelectorAll('input:checked'),i=>i.value)
   if(providers.length<2||providers.length>4){detail.textContent='请选择 2–4 个已配置渠道';return}
   const item=root.querySelector('#race-item').value
   const body={group_id:groupId,providers,item_ids:subset||(item?[item]:null),quality:root.querySelector('#race-quality').value}
   detail.textContent='估算中…'
   try{
    const result=await post('/estimate',body)
    if(seq!==current)return
    token={...result,body};display()
   }catch(e){if(seq===current)detail.textContent=e.message}
  }
  async function submit(){
   if(button.disabled||!token)return
   if(!confirm('将素材和提示词提交至 '+token.lines.map(v=>v.label).join('、')+'，共 '+token.calls+' 次，预计 ¥'+token.total+'。确认继续？'))return
   const data={...token.body,quote_id:token.quote_id,budget_cny:Number(budget.value)}
   token=null;button.disabled=true;root.inert=true
   try{
    const result=await post('',data)
    if(root.isConnected)closeModal()
    toast('已提交 '+result.enqueued+' 个任务。完成后点击原图下方的同图对比。')
    await refresh()
   }catch(e){root.inert=false;detail.textContent=e.message+'。请核对订单后重新估价。'}
  }
  root.onchange=e=>{if(e.target!==budget){subset=null;estimate()}}
  budget.oninput=display
  estimate()
 }
 return {setup,compare}
}
