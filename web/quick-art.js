// Graphic category covers. No customer image or external network request is used.
const palettes=[
 ['#f6d3a0','#b77062','#4b3040'],['#b4d6cf','#438787','#143647'],
 ['#f8ca94','#d77742','#692d38'],['#d7dfee','#7586ae','#20294b'],
 ['#e8dfc8','#9b9f72','#2f4b42'],['#ffd9d1','#c98a98','#67364a'],
 ['#c4d8ec','#5781a3','#213441'],['#ebcfac','#ac8459','#4b3939'],
 ['#efe7ce','#ad7873','#713a35'],['#b8c3d4','#595478','#231f39']
]
function color(t){
 const s=t.name
 if(t.group==='S'||/白棚|无影墙|纯白/.test(s))return -2
 if(/红|宴|朱|年|玫瑰/.test(s))return 8
 if(/蓝|海|雪|冷|水/.test(s))return 6
 if(/黑白|黑底/.test(s))return -1
 if(/夜|星|月|暗/.test(s))return 9
 if(/竹|茶|绿|公园|草/.test(s))return 4
 if(/日落|火|夕阳|黄昏/.test(s))return 2
 if(/粉|樱|婚|蜜/.test(s))return 5
 return (t.code.charCodeAt(0)+parseInt(t.code.slice(1),10)*3||0)%palettes.length
}
export function cover(t){
 const i=color(t),[light,mid,dark]=i===-2?['#ffffff','#dbe3ee','#3b4559']:i<0?['#eeeeee','#8b8b8b','#292929']:palettes[i]
 const n=parseInt(t.code.slice(1),10)||1,flip=n%2?'translate(300 0) scale(-1 1)':''
 const win=`<path fill="${light}" opacity=".48" d="M24 0h105v170H24z"/><path fill="none" stroke="${mid}" stroke-width="5" d="M75 0v170M24 63h105M24 113h105"/><path fill="${light}" opacity=".22" d="M24 0h52l144 170h-52zM80 0h32l144 170h-32z"/>`
 const hills=`<path fill="${mid}" d="M0 117l61-50 47 42 54-25 48 21 41-46 49 26v85H0Z"/><path fill="${dark}" opacity=".7" d="M0 121q61-32 145 3T300 87v83H0Z"/><path fill="${light}" opacity=".55" d="M0 130h300v40H0zM15 136h75v1H15zm140 11h90v1h-90z"/>`
 const sun=`<circle cx="${n%3===0?205:87}" cy="63" r="44" fill="${light}" opacity=".86"/>`
 const city=Array.from({length:10},(_,j)=>{
   const y=28+(j*37+n*13)%70
   return `<path fill="${dark}" opacity=".${3+j%4}" d="M${j*32} ${y}h31v126h-31Z"/><path fill="${light}" opacity=".65" d="M${j*32+4} ${y+7}h6v5h-6zm13 12h6v5h-6z"/>`
 }).join('')
 const person=(x,short=false)=>`<g transform="translate(${x} 3)">
 <path fill="${dark}" d="M-48 180Q-58 49-25 29C2 8 45 32 44 70Q46 110 65 155Z"/>
 <path fill="${mid}" d="M-15 87l-3 34-29 15q45 59 89-4L9 119l-2-29"/>
 <path fill="${light}" d="M-23 47q-6 20-16 35l9 2q1 24 12 24Q9 106 19 83q10-6 5-14t-10 4q-5-14-37-26Z"/>
 <path stroke="${dark}" stroke-width="2" fill="none" d="M-26 70q6 4 12 0m-15 21 7 1"/>
 <path fill="${dark}" d="M-34 62Q-11 20 9 67L39 87Q48 18-9 23Q-42 28-34 62Z"/>
 <path fill="${short?'none':dark}" d="M21 56q-12 50 5 73t7 43h54Q38 137 39 72Z"/>
 <path fill="${short?dark:light}" d="M-20 119l22 21 16-22q46 11 53 53H-79q8-41 59-52Z"/>
 <path stroke="${mid}" fill="none" stroke-width="2" d="M-32 125l15 22-7 4 14 17M20 125 8 167"/>
 <circle cx="18" cy="88" r="3" fill="${light}"/>${short?'':`<path stroke="${light}" stroke-width="1" fill="none" opacity=".6" d="M9 29q32 8 25 57t29 56"/>`}
 </g>`
 const leaves=Array.from({length:6},(_,j)=>`<ellipse cx="${52+j*9}" cy="${152-j*17}" rx="19" ry="6" fill="${dark}" transform="rotate(${j%2?-54:32} ${52+j*9} ${152-j*17})"/>`).join('')
 const film=`<rect x="98" y="56" width="125" height="78" rx="9" fill="${dark}"/><path fill="${light}" d="M100 65h121v16H100zM111 49h23v8h-23z"/><circle fill="${mid}" cx="161" cy="94" r="32"/><circle cx="161" cy="94" r="26" fill="${dark}"/><circle cx="154" cy="87" r="8" fill="${light}" opacity=".8"/>`
 const flowers=`<path stroke="${dark}" stroke-width="2" d="M37 170 98 47" />${leaves}${[0,1,2,3,4].map(j=>`<ellipse cx="98" cy="33" rx="10" ry="16" fill="${light}" transform="rotate(${j*72} 98 47)"/>`).join('')}<circle cx="98" cy="47" r="6" fill="${mid}"/>`
 const studio=`<path fill="${light}" opacity=".9" d="M0 0h300v126q-150 20-300 0Z"/><ellipse cx="168" cy="148" rx="68" ry="9" fill="${dark}" opacity=".14"/><path stroke="${dark}" stroke-width="2.5" opacity=".55" d="M46 170V48M46 58l28-14"/><polygon points="24,18 76,34 62,72 18,52" fill="${light}" stroke="${dark}" stroke-width="2" opacity=".9"/>`
 const themes={
 S:studio+person(168),
 Q:win+person(184)+flowers, N:sun+person(151)+leaves, J:win+person(170,true),
 D:city+person(170), M:city+person(148,true), T:sun+hills+person(199),
 W:win+person(189,true)+person(119), A:sun+hills+person(165)+flowers, F:sun+city+film,
 C:sun+person(158)+`<path stroke="${light}" stroke-width="3" d="M47 162 247 26"/><path fill="${light}" d="m149 10 6 12 8-12 8 13 10-13-6 19h-24z"/>`,
 V:sun+hills+Array.from({length:30},(_,j)=>`<circle fill="white" cx="${j*79%300}" cy="${j*37%155}" r="${j%3+1}" opacity=".6"/>`).join(''),
 G:win+`<path fill="${light}" d="M60 130h193v41H60z"/><rect x="132" y="53" width="72" height="77" rx="9" fill="${dark}"/><path fill="${dark}" d="M151 27h34v24h-34z"/><path fill="${light}" d="M141 72h54v35h-54z"/><path stroke="${mid}" stroke-width="2" d="M154 84h26m-22 7h18"/>`+leaves,
 I:win+`<path fill="${dark}" d="M0 138h300v32H0z"/><rect x="110" y="87" width="132" height="53" rx="11" fill="${mid}"/><rect x="99" y="106" width="153" height="36" rx="9" fill="${light}"/><path stroke="${dark}" stroke-width="4" d="M65 142V63M122 141v10m109-10v10"/><path fill="${dark}" d="M34 68q28-62 62 0z"/>`,
 Y:win+`<path fill="${dark}" d="M0 124H300V170H0z"/><ellipse fill="${mid}" cx="151" cy="130" rx="76" ry="11"/><ellipse cx="200" cy="98" rx="19" ry="15" stroke="${light}" stroke-width="8" fill="none"/><path fill="${light}" d="M99 74h98q-3 58-50 58T99 74"/><ellipse cx="148" cy="74" rx="49" ry="12" fill="${light}"/><ellipse cx="148" cy="74" rx="43" ry="8" fill="${dark}"/><path stroke="${light}" d="M139 58q10-11 1-18t1-17m15 33q9-9 1-18" fill="none" stroke-width="3"/>`,
 U:sun+`<path fill="${dark}" d="M70 170Q62 95 89 79L87 18l51 37 37 1 42-33-2 55q27 37 6 92Z"/><ellipse cx="122" cy="100" rx="9" ry="11" fill="${light}"/><ellipse cx="187" cy="100" rx="9" ry="11" fill="${light}"/><path stroke="${light}" fill="none" stroke-width="2" d="M143 117h20l-10 8zm-19 4-68-7m68 16-69 6m130-15 65-7m-65 17 65 6"/>`,
 Z:city+`<path fill="${mid}" d="M92 80h120v57H92z"/><path fill="${light}" d="M89 78h126v17H89zm-16 58h159v9H73z"/>`+[120,151,182].map(x=>`<path stroke="${light}" stroke-width="5" d="M${x} 78V48"/><ellipse cx="${x}" cy="37" rx="5" ry="9" fill="#ffe596"/>`).join('')
 }
 return `<svg viewBox="0 0 300 170" aria-hidden="true" preserveAspectRatio="xMidYMid slice"><rect width="300" height="170" fill="${mid}"/><circle cx="135" cy="190" r="190" fill="${light}" opacity=".25"/><g transform="${flip}">${themes[t.group]||themes.Q}</g></svg>`
}
