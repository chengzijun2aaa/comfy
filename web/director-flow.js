const pairs=[
  ['Q01','F06','柔光写真 × 电影蓝',['color']],
  ['T04','P01','落日旅行 × 暖调胶片',['color','texture']],
  ['J01','N01','职业照 × 自然轻修',['texture']],
  ['G01','E02','商品主图 × 百叶光影',['light']]
]
const aspects={light:'光线',color:'色调',texture:'质感',scene:'场景',outfit:'服装',effect:'特效'}
const flowPanel=`
<details id="dc-workflow">
  <summary><b>多步处理 · 进阶</b><span id="dc-route"></span><span class="dc-open-flow">展开设置</span></summary>
  <p>第一次使用？点右上角「无限画布 · 一键修图」即可免费试片。这里用于连续处理多步，先选下方方案，再核对费用并运行。</p>
  <div class="dc-steps">
    <section>
      <b>1　素材与范围</b>
      <small id="dc-inputs"></small>
      <select data-mirror="flow" aria-label="工作流创作类型"></select>
      <select data-mirror="mode" aria-label="工作流处理方式"></select>
      <button data-jump="stage">调整素材</button>
    </section>
    <section>
      <b>2　预设搭配</b>
      <small id="dc-mix-summary"></small>
      <select data-mirror="template_id" aria-label="工作流主预设"></select>
      <select data-mirror="mix-id" aria-label="工作流第二套预设"></select>
      <button data-jump="mix">调整搭配</button>
    </section>
    <section>
      <b>3　生成图片</b>
      <small id="dc-engine-summary"></small>
      <select data-mirror="engine" aria-label="工作流生成引擎"></select>
      <div class="dc-pair">
        <select data-mirror="ratio" aria-label="工作流画幅"></select>
        <select data-mirror="quality" aria-label="工作流画质"></select>
      </div>
      <button data-jump="advanced">高级设置</button>
    </section>
    <section>
      <b>4　本地检查</b>
      <p id="dc-checks"></p>
      <button data-jump="recipes">保存或复用配方</button>
    </section>
  </div>
  <details id="dc-instructions"><summary>查看实际提示词<span id="dc-nodeInfo"></span></summary>
    <pre id="dc-prompt"></pre>
    <div id="dc-nodeGraph"></div>
    <div class="dc-tools"><button data-jump="styleBox">编辑风格与约束</button><button id="dc-downloadGraph" hidden>下载当前节点图</button></div>
  </details>
</details>`
const mixPanel=`
<details id="dc-mix">
  <summary><span id="dc-mix-title">＋ 搭配第二套预设</span></summary>
  <div class="dc-mix-box">
    <div id="dc-combos"></div>
    <div class="dc-row"><label for="dc-mix-id">第二套预设</label><button id="dc-swap">互换主次</button><button id="dc-unmix">移除搭配</button></div>
    <select id="dc-mix-id" aria-label="第二套预设"></select>
    <div id="dc-mix-controls" hidden>
      <div id="dc-aspects">${Object.entries(aspects).map(([k,v])=>`<label><input type="checkbox" value="${k}">${v}</label>`).join('')}</div>
      <div class="dc-row"><label for="dc-strength">搭配强度</label><select id="dc-strength">
        <option value="soft">轻微点缀</option><option value="balanced" selected>自然融合</option><option value="strong">突出第二套</option>
      </select></div>
      <p id="dc-conflicts"></p>
      <details><summary>编辑第二套的参考描述</summary><textarea id="dc-reference" aria-label="第二套参考描述" rows="3" maxlength="800"></textarea></details>
    </div>
    <small>主预设决定主体和画幅，第二套只提供勾选的元素。一次生成一张。</small>
  </div>
</details>`


function wireWorkflow({pipeline,el,$,update,work,applyTemplate,template,post,readPlan,msg}){
  const boxes=Array.from($('aspects').querySelectorAll('input'))
  const linked=Array.from(el.querySelectorAll('[data-mirror]'))
  let presets=[],timer,version=0,nodes
  const option=key=>$(key).selectedOptions[0]?.text||''
  const secondary=()=>presets.find(t=>t.id===$('mix-id').value)
  const active=()=>boxes.filter(b=>b.checked&&!b.disabled)
  const targetLabel=()=>$('mix-id').value?secondary()?.name||option('mix-id'):''
  const selected=()=>active().map(b=>aspects[b.value]).join('、')
  function setMix(mix){
    const id=mix?.template_id||''
    if(id&&!presets.some(t=>t.id===id))$('mix-id').append(new Option('备份中的第二套预设',id))
    $('mix-id').value=id
    $('reference').value=mix?.reference??secondary()?.reference??''
    $('strength').value=mix?.strength||'balanced'
    for(const b of boxes)b.checked=(mix?.aspects||['light','color']).includes(b.value)
    $('mix').open=!!id
  }
  function readMix(){
    if(!$('mix-id').value)return null
    if(!$('reference').value.trim())throw Error('请补充第二套的参考描述，或移除搭配。')
    if(!active().length)throw Error('请至少选择一个可用的搭配元素。')
    return {template_id:$('mix-id').value,reference:$('reference').value.trim(),strength:$('strength').value,aspects:active().map(b=>b.value)}
  }
  function load(templates){
    presets=templates
    const id=$('mix-id').value,old=option('mix-id')
    const options=$('template_id').cloneNode(true)
    options.options[0].text='＋ 选择第二套预设'
    $('mix-id').replaceChildren(...Array.from(options.children))
    if(id&&!secondary()&&!presets.some(t=>t.id===id))$('mix-id').append(new Option(old,id))
    $('mix-id').value=id
    for(const field of linked){
      const src=$(field.dataset.mirror)
      field.replaceChildren(...Array.from(src.cloneNode(true).children))
    }
    $('combos').replaceChildren()
    for(const [a,b,label,parts] of pairs){
      const first=presets.find(t=>t.code===a),second=presets.find(t=>t.code===b)
      if(!first||!second)continue
      const btn=document.createElement('button')
      btn.dataset.pair=a+'-'+b
      btn.textContent=label
      btn.onclick=()=>work(async()=>{
        await applyTemplate(first)
        setMix({template_id:second.id,aspects:parts})
        update()
      })
      $('combos').append(btn)
    }
  }
  $('mix-id').onchange=()=>{
    const extra=secondary()
    if(extra?.id===template()?.id){
      msg('主预设和第二套需要不同，请换一套。',true)
      setMix(null)
    }else{
      setMix(extra?{template_id:extra.id,aspects:extra.code.startsWith('N')?['texture']:['light','color']}:null)
    }
    update()
  }
  $('strength').onchange=update
  $('unmix').onclick=()=>{setMix(null);update()}
  $('swap').onclick=()=>work(async()=>{
    const first=template(),second=secondary()
    if(!first||!second)return
    const mix=readMix()
    setMix(null)
    await applyTemplate(second)
    setMix({...mix,template_id:first.id,reference:first.reference})
    update()
  })
  for(const field of linked)field.onchange=()=>{
    const src=$(field.dataset.mirror)
    src.value=field.value
    src.dispatchEvent(new Event('change'))
  }
  for(const b of el.querySelectorAll('[data-jump]'))b.onclick=()=>{
    const id=b.dataset.jump
    if(id==='recipes'||id==='styleBox')$('advanced').open=true
    if($(id).tagName==='DETAILS')$(id).open=true
    $(id).scrollIntoView({block:'start',behavior:'smooth'})
  }
  function drawNodes(graph){
    nodes=graph
    $('nodeGraph').replaceChildren()
    $('downloadGraph').hidden=!graph
    if(!graph)return
    for(const [id,node] of Object.entries(graph)){
      const block=document.createElement('details')
      const title=document.createElement('summary')
      const links=Object.values(node.inputs).filter(Array.isArray).map(v=>'#'+v[0])
      title.textContent='#'+id+'  '+node._meta.title+(links.length?'  ←  '+links.join('、'):'')
      const inputs=document.createElement('pre')
      inputs.textContent=node.class_type+'\n'+JSON.stringify(node.inputs,null,2)
      block.append(title,inputs)
      $('nodeGraph').append(block)
    }
  }
  $('downloadGraph').onclick=()=>{
    const a=document.createElement('a')
    a.href=URL.createObjectURL(new Blob([JSON.stringify(nodes,null,2)],{type:'application/json'}))
    a.download='studio_'+$('flow').value+'_'+$('mode').value+'.json';a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),30000)
  }
  function preview(){
    const current=++version
    clearTimeout(timer)
    if(!$('instructions').open||!$('workflow').open)return
    $('prompt').textContent='正在本机整理提示词…'
    drawNodes(null)
    timer=setTimeout(async()=>{
      try{
        const p=readPlan()
        const result=await post('studio/preview',{plan:p,nodes:pipeline.snapshot()})
        if(current!==version)return
        $('prompt').textContent=result.prompt+(result.negative?'\n\n负向约束\n'+result.negative:'')
        drawNodes(result.nodes)
      }catch(e){if(current===version)$('prompt').textContent=e.message}
    },180)
  }
  $('instructions').ontoggle=preview
  $('workflow').ontoggle=preview
  function sync({refs,mask,flow,mode,rh,model}){
    const main=template()
    if(main?.id&&main.id===$('mix-id').value)setMix(null)
    const hasMix=!!$('mix-id').value
    for(const field of [$('mix-id'),...linked.filter(x=>x.dataset.mirror==='mix-id')]){
      const last=field.querySelector('option:disabled')
      if(last)last.disabled=false
      if(main)field.querySelector('option[value="'+main.id+'"]').disabled=true
    }
    $('mix-controls').hidden=$('unmix').hidden=!hasMix
    $('swap').hidden=!main||!secondary()
    $('mix-title').textContent=hasMix?'搭配 · '+targetLabel():'＋ 搭配第二套预设'
    const kept=k=>mode==='auto'&&!$('keep').hidden&&$('keep-'+k).checked
    const blocked={
      scene:(mode!=='edit'&&refs.scene_image)||kept('background'),
      outfit:flow==='product'||mode==='edit'||refs.outfit_image||kept('outfit')
    }
    for(const b of boxes)b.disabled=!!blocked[b.value]
    const conflicts=boxes.filter(b=>b.disabled).map(b=>aspects[b.value])
    $('conflicts').textContent=hasMix&&!active().length?'请选择至少一项可用元素。':conflicts.length?conflicts.join('、')+'已由保留项、参考图或处理方式决定。':''
    $('conflicts').hidden=!$('conflicts').textContent
    const mixName=hasMix?' ＋ '+targetLabel():''
    $('route').textContent=[option('mode'),(main?.name||'自然优化')+mixName,option('engine'),'本地检查'].join('　→　')
    const n=[mode!=='edit'&&refs.scene_image,flow!=='product'&&!mask&&refs.pose_image,flow!=='product'&&!mask&&refs.outfit_image].filter(Boolean).length
    $('inputs').textContent=(refs.source?'主图已载入':'等待主图')+(n?' · '+n+' 张参考图':'')
    $('mix-summary').textContent=hasMix?'借用'+selected()+' · '+option('strength'):'仅用主预设'
    $('engine-summary').textContent=[model,mask?'原图尺寸':'单张'].filter(Boolean).join(' · ')
    $('checks').textContent=(mask?'选区合成，核对保护区改动。':'对比原图的亮度与色彩。')+'检查清晰度、曝光和分辨率，生成调整建议。'
    if(pipeline.using()){
      $('route').textContent=pipeline.route()+'　→　本地检查'
      $('engine-summary').textContent=pipeline.models()||'本地处理 · 不调用模型'
    }
    $('nodeInfo').textContent=rh?'与 ComfyUI 节点图':''
    for(const field of linked){
      const key=field.dataset.mirror
      field.value=$(key).value
      if(key==='mode'){
        field.options[0].disabled=rh
        field.options[2].text=$(key).options[2].text
      }
      field.hidden=(key==='ratio'&&mask)||(key==='quality'&&rh)
    }
    preview()
  }
  return {load,sync,readMix,setMix}
}

export {flowPanel,mixPanel,wireWorkflow}
