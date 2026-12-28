// Draw the orchard once. Keep the character rig alive across screen changes.
const garden=$('#garden')
let patch=''
for(let [x,y,z] of [[20,531,1],[678,557,.9],[80,433,.6],[584,412,.45],[144,506,.7],[732,472,.8],[226,551,.5],[523,520,.7]]){
 patch+='<g transform="translate('+x+' '+y+') scale('+z+')"><path d="M0 0Q-6 -50 -34 -52Q-39 -13 0 0Q28 -10 26 -40Q5 -34 0 0" fill="#65bc59"/><path d="M0 0L0 -50" stroke="#479b51" stroke-width="5"/>'
 for(let j=0;j<6;j++)patch+='<ellipse cx="0" cy="-68" rx="10" ry="15" transform="rotate('+j*60+' 0 -54)" fill="#fffdf1"/>'
 patch+='<circle cy="-54" r="11" fill="#ffbb28"/></g>'
}
for(let x of [0,760])patch+='<g transform="translate('+x+' 620) scale('+(x?-1:1)+' 1)"><path fill="#52b55d" d="M0 0V-145Q49 -155 75 -87Q95 -113 138 -93Q168 -78 171 -40Q215 -61 259 0"/><path fill="#2a9a60" d="M0 0V-101Q45 -118 70 -43Q106 -69 165 0"/><path d="M22 -72l31 47m36 -8 16 15" stroke="#7cd36a" stroke-width="9" stroke-linecap="round"/></g>'
garden.innerHTML=patch
buddy.innerHTML=nutri(0)
const part=s=>buddy.querySelector('.'+s),head=part('head'),leaf=part('leaves'),arm=part('arms'),hand=part('wave'),feet=part('feet'),eyes=part('eyes'),mouth=part('mouth'),lens=part('lens'),spark=part('glint')
const faces=Array.from({length:6},(_,j)=>{let d=document.createElement('div');d.innerHTML=nutri(0,j);return ['eyes','mouth'].map(s=>d.querySelector('.'+s).innerHTML)})
lens.insertAdjacentHTML('beforeend','<rect class="ray" x="-67" width="134" height="6" rx="3" fill="#b6ff71"/>')
let began=0,last=performance.now(),tx=0,ty=0,gx=0,gy=0,angle=-6,v=0,lastTouch=-5000,pose=-1,rest=0,dx=0,particles=[]
const {sin,cos,PI,exp,min,max}=Math
const rot=(el,a,x,y)=>el.setAttribute('transform','rotate('+a+' '+x+' '+y+')')
const move=(el,x,y)=>el.setAttribute('transform','translate('+x+' '+y+')')
function face(n){
 if(pose===n)return
 pose=n;eyes.innerHTML=faces[n][0];mouth.innerHTML=faces[n][1]
}
function burst(kind){
 if(paused)return
 for(let j=0;j<12;j++){
 let b=document.createElement('b')
 b.textContent=kind==='five'?'♥':j%2?'✦':'●'
 b.style.color=kind==='five'?['#ff6f5b','#e34264'][j%2]:['#ff9157','#fffef4','#508c28','#fdb535'][j%4]
 $('#fx').append(b)
 let a=j*PI/6
 particles.push({b,start:clock+j*17,x:cos(a),y:sin(a)})
 }
}
function perform(k){
 mode=k;began=clock;pose=-1
 face(({look:1,scan:3,think:1,oops:5,care:0,joy:2,five:2,wink:4,nod:0})[k]||0)
 if(k==='joy'||k==='five')burst(k)
 if(k==='care'||k==='nod')mouth.innerHTML=faces[4][1]
 if(k==='scan')pip(460,2)
 if(k==='oops')pip(450,.65)
 if(['joy','wink','five','hello'].includes(k))pip(k==='wink'?820:620)
 paint(0)
}
window.addEventListener('pointermove',e=>{
 let box=buddy.getBoundingClientRect()
 tx=Math.tanh((e.clientX-box.left-box.width/2)/170)
 ty=Math.tanh((e.clientY-box.top-box.height/2)/140)
 lastTouch=clock
})
function paint(dt){
 let t=(clock-began)/1000,T=clock/1000,still=paused
 let a=still?0:sin(T*2.7),b=still?0:sin(T*2.7-.65)
 let tilt=-5,reach=48,kick=0,bounce=0,squash=0,nod=0,stretch=0
 let focus=clock-lastTouch<3400,lookX=focus?tx:sin(T*1.36)*.26,lookY=focus?ty:0
 let scan=mode==='scan',care=mode==='care'||mode==='nod'
 let held=mode==='look'||scan
 if(held){lookX=.88;lookY=.78;tilt=9;reach=66}
 if(scan){tilt=6+sin(t*5)*5;lookY=sin(t*5);stretch=7*sin(5*t)}
 if(mode==='hello'||mode==='five'){
 let wave=mode==='five'?1.2:2
 reach=t<wave?-7+sin(t*16)*16:14+6*a
 tilt=-7;stretch=-4*a
 if(!still&&t>wave&&t%7<1.4)reach=sin(t*14)*18
 }
 if(mode==='think'){tilt=-14+3*b;stretch=-9;reach=78;if(!focus){lookX=-.6;lookY=-.6}}
 if(mode==='oops'){tilt=11;reach=85;stretch=19;lookY=.9;lookX=.28;nod=9}
 if(mode==='wink'){tilt=-9;reach=20;if(t>.85&&!still)face(0)}
 if(care){tilt=0;reach=80;stretch=9;nod=mode==='nod'&&t<1?13*sin(PI*t)**2:1;lookX=lookY=0}
 if(mode==='joy'||mode==='five'){
 let u=t%4
 if(u<.17)squash=sin(u/.17*PI)*.09
 if(u>=.17&&u<.83){let f=(u-.17)/.66;bounce=4*f*(1-f);kick=25*bounce;tilt=-11+20*f;stretch=sin(f*PI*2)*15}
 if(u>=.83&&u<1.08)squash=.07*sin((u-.83)*PI/.25)
 reach=-11+sin(t*10)*9
 if(t>1.3&&!still)face(mode==='five'&&t<2?4:0)
 if(mode==='five'&&t<1.35){reach=-21+sin(15*t)*14;stretch+=10*sin(18*t)}
 if(t>2){reach=22+4*b;bounce=kick=squash=0;tilt=-6}
 }
 if(still){bounce=squash=kick=0;angle=tilt;v=0;gx=gy=0}
 else{
 let f=1-exp(-dt*13)
 gx+=(lookX*10-gx)*f;gy+=(lookY*8-gy)*f
 v+=((tilt+gx*.26+a*1.5-angle)*180-21*v)*dt;angle+=v*dt
 }
 let sleepy=scene===0&&clock-lastTouch>16500&&t>15&&!still
 if(sleepy){tilt=8;reach=78;nod=7+5*a;stretch=16;face(3)}
 else if(scene===0&&pose===3)face(0)
 let blink=!still&&((T%4.75>4.54&&T%4.75<4.72)||(T%8.4>2.1&&T%8.4<2.26))
 let bodyY=(care?1:3)*a-bounce*46+nod
 let target=[2,3,5].includes(scene)?-9:0
 dx+=still?target-dx:(target-dx)*(1-exp(-dt*9))
 buddy.firstElementChild.style.transformOrigin='50% 90%'
 buddy.firstElementChild.style.transform='translate('+dx+'%,'+bodyY/4+'%) scale('+(1+squash)+','+(1-squash+.007*a)+')'
 rot(head,angle,200,205)
 rot(leaf,stretch+4*b-v*.06,198,94)
 rot(hand,reach+4*b,299,253)
 if(mode==='five'&&t<1.35&&!still)hand.setAttribute('transform','translate(300 250) rotate('+reach+') scale('+(1+.26*bounce)+') translate(-300 -250)')
 rot(arm,2*b+kick*2+(mode==='joy'?35:0),93,240)
 rot(feet,kick*.35,200,307)
 eyes.setAttribute('transform','translate('+gx+' '+gy+') scale(1 '+(blink?.07:1)+')')
 if(!care)move(mouth,gx*.34,gy*.24)
 else move(mouth,0,0)
 spark.setAttribute('transform','translate(-51 -44) scale('+(.44+.1*b)+')')
 part('ray').setAttribute('y',-3+34*sin(t*5))
 part('ray').style.display=scan?'':'none'
 $('#shade').style.transform='translateX('+(-50+dx*1.59)+'%) scale('+(1-.32*bounce)+')'
 particles=particles.filter(p=>{
 let z=(clock-p.start)/1000
 if(z>1||still){p.b.remove();return false}
 let r=world.clientWidth*(.19+.23*max(0,z))
 p.b.style.transform='translate('+p.x*r+'px,'+(p.y*r-80*z+120*z*z)+'px) scale('+(z<0?0:sin(z*PI))+') rotate('+(p.x*25*z)+'deg)'
 return true
 })
}
function tick(now){
 let dt=min(.035,(now-last)/1000);last=now
 if(!paused&&!document.hidden){
 clock+=dt*1000
 if(next&&clock>=due){let f=next;next=null;f()}
 paint(dt)
 }
 requestAnimationFrame(tick)
}
controls();go(0);requestAnimationFrame(tick)
