
const $=id=>document.getElementById(id)
async function request(path,body,method='POST'){
  const resp=await fetch('/api/'+path,body?{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})
  const json=await resp.json()
  if(!resp.ok)throw Error(typeof json.detail==='string'?json.detail:'无法完成，请检查填写内容')
  return json
}
const dialog=document.createElement('dialog')
dialog.id='archive-dialog'
document.body.append(dialog)
window.addEventListener('studio-archive',async ({detail:ids})=>{
  dialog.innerHTML=`<form><h2>归入订单 · ${ids.length} 张</h2><p>保留原图和成片，进入待审列表。不会重新生成。</p>
    <select id="archive-select" aria-label="选择订单"><option value="">＋ 新建订单</option></select>
    <input id="archive-name" required maxlength="120" placeholder="订单名称，例如 12 月家庭照">
    <p role="alert" id="archive-tip"></p><div><button type="button" class="btn">取消</button><button class="btn btn-primary" disabled>归档并审图</button></div></form>`
  const form=dialog.querySelector('form'),sel=$('archive-select'),name=$('archive-name'),submit=form.lastElementChild.lastElementChild
  dialog.showModal()
  form.querySelector('button').onclick=()=>dialog.close()
  sel.onchange=()=>{name.hidden=name.disabled=!!sel.value}
  try{
    const {items}=await request('orders')
    for(const o of items)sel.add(new Option([o.name,o.customer,o.id.slice(-5)].filter(Boolean).join(' · '),o.id))
    sel.selectedIndex=0
    submit.disabled=false
  }catch(e){$('archive-tip').textContent=e.message}
  form.onsubmit=async e=>{
    e.preventDefault()
    if(!sel.value&&!name.value.trim())return
    submit.disabled=true
    try{
      if(!sel.value){
        const {order}=await request('orders',{name:name.value.trim()})
        sel.add(new Option(order.name,order.id,true,true));sel.onchange()
      }
      await request('studio/orders/'+sel.value+'/archive',{ids})
      dialog.close();$('q-modal').close()
      window.dispatchEvent(new CustomEvent('studio-order',{detail:sel.value}))
    }catch(e){$('archive-tip').textContent=e.message}
    finally{submit.disabled=false}
  }
})
const host=$('view-samples')
const verdict={pending:'待验收',pass:'通过',fail:'返工'}
async function loadSamples(){
  host.innerHTML=`<div class="audit"><h1>样片与验收</h1>
  <p>对照原图检查主体、边缘与色调。点击图片查看大图。画质指标仅供参考，人工结论保存在本机。</p>
  <div class="pipe-bar"><select id="audit-filter" aria-label="显示样片"><option value="">全部样片</option><option value="openai_gpt">GPT Image</option><option value="local">本地管线</option></select><span id="audit-count"></span></div>
  <div id="audit-grid"></div><p>原图来自 <a target="_blank" rel="noopener" href="https://scikit-image.org/docs/stable/api/skimage.data.html">scikit-image · CC0</a>。本地样片为亮度 1.04、对比度 1.04、饱和度 1.05、锐度 1.25 的处理结果。云端样片为单次实测，重跑效果可能不同。</p></div>`
  try{
    const {items}=await request('studio/samples')
    function count(){
      const visible=items.filter(x=>!$('audit-filter').value||x.engine===$('audit-filter').value)
      items.forEach((x,i)=>$('audit-grid').children[i].hidden=!visible.includes(x))
      $('audit-count').textContent=Object.entries(verdict).map(([k,v])=>`${v} ${visible.filter(x=>(x.review?.verdict||'pending')===k).length}`).join('　')
    }
    for(const x of items){
      const el=document.createElement('article')
      const photo=(file,label)=>`<a href="/static/samples/${file}" target="_blank"><img alt="${label}" src="/static/samples/${file}"><span>${label}</span></a>`
      const m=x.qa.metrics
      el.innerHTML=`<div class="audit-pair">${photo(x.name+'.png','原图')}${photo(x.id+'.webp','成片')}</div>
      <h3>${x.code||'本地'} · ${x.title}</h3><small>${x.model}　${m.width} × ${m.height}　${x.ms<1000?x.ms+' ms':(x.ms/1000).toFixed(1)+' s'}</small>
      <p>亮部溢出 ${m.clipped_high_pct}%　暗部丢失 ${m.clipped_low_pct}%　锐度 ${m.sharpness}</p>
      <p>${x.qa.tips[0]||'曝光及清晰度未发现明显异常。'} ${x.qa.check}</p>
      <textarea maxlength="500" rows="2" placeholder="记录主体或边缘问题，返工时必填"></textarea>
      <div class="pipe-bar"><select aria-label="验收结论">${Object.entries(verdict).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select>
      <button class="btn">保存验收</button><span role="status"></span></div>`
      $('audit-grid').append(el)
      const textarea=el.querySelector('textarea'),select=el.querySelector('select'),tip=el.querySelector('[role=status]')
      textarea.value=x.review?.notes||'';select.value=x.review?.verdict||'pending'
      el.querySelector('button').onclick=async()=>{
        const body={verdict:select.value,notes:textarea.value}
        try{
          await request('studio/samples/'+x.id,body,'PUT')
          x.review=body;tip.textContent='已保存';count()
        }catch(e){tip.textContent=e.message}
      }
    }
    $('audit-filter').onchange=count;count()
  }catch(e){$('audit-count').textContent=e.message}
}
window.addEventListener('samples-open',loadSamples)
if(location.hash==='#samples')document.querySelector('[data-view="samples"]').click()
