import {test} from 'node:test'
import assert from 'node:assert/strict'
import {compile} from '../web/board.js'

const tone={id:'tone',kind:'tone',inputs:['source']}
const fine={id:'fine',kind:'detail',inputs:['tone']}
const merge={id:'merge',kind:'blend',inputs:['fine','tone']}
const unused={id:'unused',kind:'ai',inputs:['source']}

test('selected output excludes unrelated calls and visits shared inputs once',()=>{
 const path=compile([merge,unused,fine,tone],'merge')
 assert.deepEqual(path.map(n=>n.id),['tone','fine','merge'])
 path[0].inputs[0]='other'
 assert.equal(tone.inputs[0],'source')
})
test('invalid links fail before execution',()=>{
 assert.throws(()=>compile([fine],'fine'),/输入/)
 assert.throws(()=>compile([tone,{...merge,inputs:['tone','tone']}],'merge'),/不同/)
 assert.throws(()=>compile([{...tone,inputs:['fine']},fine],'fine'),/循环/)
})
test('only the selected path has a 12-step limit',()=>{
 const chain=Array.from({length:13},(_,i)=>({id:'v'+i,inputs:[i?'v'+(i-1):'source']}))
 assert.equal(compile(chain,'v11').length,12)
 assert.throws(()=>compile(chain,'v12'),/12/)
})

import {tuneLook,markExposure,readStyle} from '../web/easy-board.js'
test('style strength interpolates toward neutral with independent brightness',()=>{
 const mono=[{amount:1.02,color:0,contrast:1.14},{amount:1.15}]
 assert.deepEqual(tuneLook(mono,0,0),{light:1,color:1,contrast:1,detail:1})
 assert.deepEqual(tuneLook(mono,50,-10),{light:.91,color:.5,contrast:1.07,detail:1.075})
 assert.equal(tuneLook(mono,100,20).color,0)
})

test('exposure warning marks only near-black and near-white luminance bands',()=>{
 const pixels=new Uint8ClampedArray([0,7,8,247,248,255].flatMap(x=>[x,x,x,255]).concat([255,0,0,255]))
 assert.deepEqual(markExposure(pixels),{low:2,high:2})
 assert.deepEqual([...pixels].filter((_,i)=>i%4===3),[200,200,0,0,200,200,0])
 assert.ok(pixels[2]>pixels[0] && pixels[16]>pixels[18])
})

test('simple recipes accept only known styles and bounded slider values',()=>{
 const good={look:'mono',strength:88,brightness:-10,skin:45}
 const style={format:'studio-local-style-v1',...good}
 assert.deepEqual(readStyle(JSON.stringify({...style,source:'ignored',engine:'ignored'})),good)
 for(const patch of [{look:'__proto__'},{strength:101},{brightness:-21},{skin:'50'},{skin:2.5},{format:'other'}]){
  assert.throws(()=>readStyle(JSON.stringify({...style,...patch})))
 }
 for(const value of ['null','bad',' '.repeat(4097)])assert.throws(()=>readStyle(value))
})
