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
