export const assistantPanel = `
<section id="dc-helper">
  <div class="dc-row"><h2>✦ AI 摄影助手</h2><button id="dc-resetHelp">重置</button></div>
  <p>上传主图，用中文描述想要的变化。可接着微调上一步。</p>
  <div id="dc-turns" role="log" aria-live="polite"></div>
  <textarea id="dc-request" rows="2" maxlength="400" placeholder="例如，提亮 10%，稍微暖一点，降低饱和度 5%"></textarea>
  <div class="helper-tools"><button>自然优化</button><button>日系清透</button><button>电影冷调</button><button>背景换成日落海边，保留五官</button></div>
  <label><input type="checkbox" id="dc-cloudHelp"> 用 AI 理解复杂要求 · 发送文字和指标，可能计费</label>
  <div class="helper-tools"><button id="dc-ask">分析并预览</button><button id="dc-backHelp" disabled>撤销上一步</button></div>
  <p id="dc-helpStatus" role="status">默认本机解析，不上传照片。</p>
  <div id="dc-helpResult" hidden>
    <img id="dc-helpPreview" alt="本机调色预览" hidden>
    <p id="dc-helpDetails"></p>
    <div class="helper-tools"><button id="dc-saveHelp">保存本机调色</button><button id="dc-sendHelp">带入生成要求</button></div>
  </div>
</section>`

export function mountAssistant({$,plan,work,post,capture,update}){
  let turns=[]
  const status=text=>$('helpStatus').textContent=text
  function show(){
    const last=turns.at(-1)
    $('turns').replaceChildren(...turns.map(t=>{
      const div=document.createElement('div')
      div.textContent=t.text+'\n'+t.summary+'\n'+t.changes.join(' · ')
      return div
    }))
    $('turns').scrollTop=$('turns').scrollHeight
    $('backHelp').disabled=!last
    $('helpResult').hidden=!last
    const img=$('helpPreview')
    if(img.src)URL.revokeObjectURL(img.src)
    img.removeAttribute('src')
    img.hidden=!last?.blob
    if(last?.blob)img.src=URL.createObjectURL(last.blob)
    $('saveHelp').hidden=!last?.blob
    $('sendHelp').hidden=!last?.prompt
    $('helpDetails').textContent=last?.prompt?'待生成 · '+last.prompt:''
    status(last?(last.blob?'仅预览调色，未生成新内容。':'仅整理生成要求，未调用图片模型。'):'默认本机解析，不上传照片。')
  }
  function reset(){
    turns=[];$('request').value='';$('cloudHelp').checked=false;show()
  }
  $('resetHelp').onclick=reset
  $('backHelp').onclick=()=>{turns.pop();show()}
  for(const b of $('helper').querySelectorAll('.helper-tools button:not([id])')){
    b.onclick=()=>{$('request').value=b.textContent;$('request').focus()}
  }
  const run=fn=>work(async()=>{try{await fn()}catch(e){status(e.message)}})
  $('ask').onclick=()=>run(async()=>{
    const text=$('request').value.trim(),cloud=$('cloudHelp').checked
    if(!text)throw Error('请输入想做的调整。')
    const current=await plan()
    const key=JSON.stringify([current.source,current.mask,current.mode,current.flow,current.scene_image,current.edge])
    const previous=turns.at(-1)
    if(previous&&previous.key!==key)throw Error('编辑区域已变化，请先重置助手。')
    if(current.mode==='edit'&&!current.mask)throw Error('请先涂抹选区，或返回整图。')
    if(current.flow==='product'&&current.mode==='compose'&&!current.mask)throw Error('请先保护商品。')
    if(cloud&&!confirm('将本次文字、上一轮生成要求、调色参数和画质指标发送到已配置的 OpenAI 兼容通道。不会发送图片，可能计费。继续？'))return
    status('分析曝光、色彩与细节中…')
    const input={...current,...previous?.values}
    const reply=await post('assistant/plan',{plan:input,text,cloud,context:previous?.prompt||''})
    const local={...input,...reply.values,engine:'mock',workflow_id:'',template_id:'',mix:null,
      mode:current.flow==='product'&&current.mode==='compose'?'compose':'edit',
      pose_image:null,outfit_image:null,scene_image:null,notes:text,style:'摄影助手 · 本机调色'}
    const blob=reply.changes.length?await post('director/draft',local,true):previous?.blob
    turns.push({...reply,local,text,blob,key})
    if(turns.length>8)turns.shift()
    $('request').value=''
    show()
    if(!reply.changes.length&&!reply.prompt)status('参数未改变。可换个说法或调整幅度。')
  })
  $('saveHelp').onclick=()=>run(async()=>{
    const t=turns.at(-1)
    if(!t?.blob)return
    const result=await post('director/local',t.local)
    status('已保存本机调色至我的成片。')
    await capture(result)
  })
  $('sendHelp').onclick=()=>{
    const t=turns.at(-1)
    if(!t?.prompt)return
    const notes=$('notes')
    if(notes.value&&notes.value!==t.prompt&&!confirm('替换现有补充要求？'))return
    notes.value=t.prompt
    $('extraToggle').setAttribute('aria-expanded','true')
    update()
    notes.focus()
    status('已带入文字。调色副本单独保存，检查引擎和参数后再点生成图片。')
  }
  return reset
}
