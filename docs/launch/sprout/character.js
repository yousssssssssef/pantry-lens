// Nutri character masters, in a 400-unit square. Every call creates a self-contained SVG.
function nutri(n,m=0){
const [k,a,b,w,c]=pal[n], s=[6,6,0,0,8][n]
const g=(id,x,t='')=>`<g class="${id}" transform="${t}">${x}</g>`
const shape=(x,f,l)=>x+' fill="'+f+'" stroke="'+(l?k:'none')+'" stroke-width="'+l+'"/>'
const p=(d,f=k,l=0)=>shape('<path d="'+d+'"',f,l)
const line=(d,l=6,col=k)=>'<path d="'+d+'" fill="none" stroke="'+col+'" stroke-width="'+l+'"/>'
const e=(x,y,r,h=r,f=k,l=0)=>shape(`<ellipse cx="${x}" cy="${y}" rx="${r}" ry="${h}"`,f,l)
const q=(x,y,u,v,r,f=k,l=0)=>shape(`<rect x="${x}" y="${y}" width="${u}" height="${v}" rx="${r}"`,f,l)
const star=(x,y,r,f=w)=>g('glint',p('M0 -20 Q2 -3 17 0 Q2 2 0 20 Q-2 2 -17 0 Q-2 -3 0 -20',f),'translate('+x+' '+y+') scale('+r/20+')')
const both=fn=>[-1,1].map(fn).join('')
function face(x,y,r){
 let white=n===3?b:w,closed=line('M-41 -3 Q-31 -24 -20 -3 M20 -3 Q31 -24 41 -3',9,white)
 let eye=both(i=>e(i*30,-9,n===2?7:10,n===2?12:17,white))
 let mouth=p('M-21 18 Q0 23 21 18 C19 51 -16 54 -21 18',white)+p('M-13 36Q0 26 14 36Q0 53 -13 36',c)
 if(n==2||n==4||m===4)mouth=line('M-12 22 q12 16 24 0',6,white)
 if(m===1){eye=e(-27,-9,14,22,white)+e(32,-5,8,14,white)+line('M-46 -36q11 -10 23 -6',5,white);mouth=e(6,26,8,10,white)}
 if(m===2){eye=closed;mouth=p('M-26 13H26C22 54 -22 54 -26 13',white)+p('M-16 34Q0 20 16 34Q0 53 -16 34',c)}
 if(m===3){eye=both(i=>q(i*30-17,-11,34,9,5,white));mouth=line('M-9 18q9 9 18 0',5,white)}
 if(m===4)eye=e(-30,-9,10,17,white)+line('M19 -3q12 -17 24 -3',8,white)
 if(m===5){eye=both(i=>e(i*29,-3,9,11,white))+line('M-45 -23l16 -8m58 0 16 8',5,white);mouth=line('M-11 24Q0 18 11 24',5,white)}
 let rim=[b,k,'#e57c84',a,k][n]
 return g('lens',e(0,0,101,101,rim,s)+e(0,-3,97,97,w)+e(0,-3,84,84,k)+
 (n===4?'':p('M-69 -30C-44 -88 19 -90 49 -54Q-10 -72 -69 -30',n==3?'#5554aa':'#ffffff26')+star(-51,-44,9)+e(-39,-54,3,3,w))+
 g('eyes',eye)+g('mouth',mouth)+both(i=>e(52*i,12,9,5,c))+
 (m===3?g('ray',q(-73,5,146,5,3,b)):''),
 `translate(${x} ${y}) scale(${r/100})`)
}
const leaves=g('leaves',p('M201 105C176 104 123 93 118 47Q119 35 134 37C181 38 199 66 201 105',b,s)+p('M192 101C188 41 228 14 277 17Q288 17 285 31C280 79 246 101 192 101',a,s)+line('M198 98Q207 66 249 42 M191 92L153 62',s||5))
let art,angle=[-6,7,-3,-9,8][n]+[0,-10,6,5,4,-3][m]
let tilt='rotate('+angle+' 200 200)'
if(n===0){
 art=g('feet',p('M124 290Q117 312 89 318C57 325 85 376 110 364Q144 352 162 317')+p('M218 311Q244 369 266 368C293 367 326 317 301 304Q289 296 265 316L250 294')+e(285,332,10,15,'#305544'))+
 g('arms',p('M97 221Q28 212 24 265C23 292 60 284 100 259'))+
 g('wave',p('M291 237Q328 235 337 197C340 169 351 159 360 166Q365 169 362 186C383 174 388 196 374 213Q362 266 297 278Z')+line('M348 216Q355 204 366 206',5,'#436354'))+
 g('body',q(109,217,177,113,52,b,7)+q(147,279,104,39,19,a)+q(175,300,49,9,5))+
 g('head',leaves+q(63,90,274,204,73,b,7)+q(63,83,274,197,70,a,7)+line('M80 151Q83 105 137 100',10,'#efffb0')+q(279,118,28,13,7)+e(287,124,3,3,w)+both(i=>e(200+i*107,212,14,8,c))+face(200,184,91),tilt)
}
if(n===1){
 let shoes=p('M91 321Q62 317 57 344L54 366Q55 375 68 375H146Q167 375 159 347L147 322Z M254 322L242 348Q234 375 259 375H339Q356 368 341 340Q331 322 304 322Z',w,6)+line('M56 360H158M244 360H345M98 320L92 333M115 322L110 334M304 320L311 333M287 322L294 334',5)
 art=g('feet',line('M148 260L121 330M244 260L278 330',30)+shoes)+g('arms',line('M91 178Q14 195 49 258M298 165Q388 169 354 252',23)+both(i=>e(200+i*153,264,28,32,w,6)))+
 g('head',p('M190 90Q133 75 104 39Q177 16 196 69Q195 9 248 15Q255 56 211 90',b,6)+p('M75 145C97 70 171 57 203 73C288 53 356 167 307 247C260 332 120 326 78 241Q56 201 75 145',a,7)+line('M95 148Q110 105 144 101',9,w)+line('M82 188Q70 257 161 280M289 131Q343 216 271 259',5)+face(195,188,94)+star(282,101,23,w),tilt)
}
if(n===2){
 art=g('feet',both(i=>e(200+i*65,328,42,26,b)))+
 g('head',p('M192 129C177 63 196 16 217 23Q253 28 224 124',b)+p('M195 123C137 45 69 81 69 152C-5 187 29 289 110 290C123 340 200 352 230 317C297 342 361 282 337 223C396 158 303 77 250 120Q223 112 195 123',a)+
 p('M49 238Q63 277 116 269Q143 330 230 299Q293 331 337 243Q335 332 233 321Q155 369 106 290Q60 282 49 238','#ff9cad')+
 g('leaves',p('M196 122C35 83 95 -22 160 52Q179 68 196 122',b)+p('M200 120C212 6 319 25 283 74Q268 102 200 120',b))+
 face(202,206,102)+both(i=>e(200+i*103,276,27,20,w))+star(96,150,19)+star(313,193,12),tilt)
}
if(n===3){
 let defs='<defs><linearGradient id="orb" x2=".7" y2="1"><stop stop-color="#d5e9ff"/><stop offset=".48" stop-color="'+a+'"/><stop offset="1" stop-color="#4830bf"/></linearGradient></defs>'
 art=defs+g('body',e(200,292,66,40,'url(#orb)')+q(173,312,54,7,4,b))+
 g('head',g('leaves',p('M200 116C141 101 121 35 146 30Q173 21 200 116M202 117Q203 20 264 19C299 31 235 107 202 117',b))+
 q(58,83,284,214,105,'url(#orb)')+line('M83 156Q108 89 197 96',6,'#dfeaff')+
 both(i=>q(200+i*119-15,164,30,66,15,k)+q(200+i*119-6,180,12,35,6,b))+
 face(200,191,99)+star(278,116,22),tilt)+
 g('arms',both(i=>g('fin',e(200+i*145,275,25,48,'url(#orb)'),'rotate('+i*36+' '+(200+i*145)+' 275)')))+e(200,366,49,6,b)
}
if(n===4){
 art=g('feet',line('M169 265Q174 331 115 346M237 274Q237 324 282 341',13)+e(103,346,31,17)+e(297,341,31,17))+
 g('arms',line('M95 183Q32 188 41 130M37 142l-15 -12m20 12 11 -18M312 199Q370 224 351 277m0 -4 -16 6m15 -4 7 14',10))+
 g('head',p('M197 109Q202 39 161 26',a,9)+p('M192 68Q224 2 288 43Q241 91 192 68',b,8)+
 p('M101 101C84 62 135 73 162 84C290 49 346 151 313 236Q325 294 280 277C156 347 46 245 101 101',a,8)+
 line('M113 132l12 -13m-9 31 20 -19m129 121 13 -14m-1 21 12 -14',5)+face(201,185,79),tilt)
}
return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" stroke-linecap="round" stroke-linejoin="round" aria-label="Nutri">'+(m===1?g('pose',art,'translate(0 7)'):art)+'</svg>'
}
const pal=[
['#102F25','#B6EF41','#40BB68','#FFFFEA','#FF835A'],
['#421B21','#FF622D','#6BAB59','#FFF4D8','#FF9876'],
['#512241','#FFBDCB','#D94C75','#FFFAEC','#FF92AB'],
['#151444','#8384FF','#74F7EB','#F0FAFF','#FFA5D4'],
['#22201D','#FFDA32','#6CC47B','#FFFDEC','#FF724E']]
