const $=s=>document.querySelector(s),world=$('#world'),buddy=$('#buddy')
const paths=[
'M4 12V7a2 2 0 0 1 4 0v4-7a2 2 0 0 1 4 0v7-6a2 2 0 0 1 4 0v7-4a2 2 0 0 1 4 0v7a8 8 0 0 1-14 5L2 15q-1-4 3-2l3 3',
'M2 9h20l-3 11H5ZM6 9l4-6m8 6-4-6M9 13v3m6-3v3',
'M3 8V3h5m8 0h5v5m0 8v5h-5M8 21H3v-5M3 12h18',
'M6 3h12v18H6zM9 8h6m-6 4h6m-6 4h3',
'M9 18c0-4-4-4-4-9a7 7 0 1 1 14 0c0 5-4 5-4 9zM10 22h4M12 18v-6m-3-2 3 2 3-2',
'M12 21C10 19 2 14 2 8a5.4 5.4 0 0 1 10-2.5A5.4 5.4 0 0 1 22 8c0 6-8 11-10 13Z',
'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14',
'M4 12h16m-6-6 6 6-6 6','M4 9h4l5-5v16l-5-5H4zM17 10l5 5m-5 0 5-5','M4 9h4l5-5v16l-5-5H4zM16 9q3 3 0 6m3-9q6 6 0 12','M8 5v14m8-14v14','M6 4v16l13-8Z','M3 5v6h6M4 10a8 8 0 1 1 1 7','M8 11V5a2 2 0 0 1 4 0v7-2q2-2 4 1l4 2v4l-2 5h-8l-6-8q-1-3 2-2l2 1z']
const icon=n=>'<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="'+(n===10?3:1.9)+'" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[n]+'"/></svg>'
const scenes=['Hello','Pick','Scan','Label','Puzzle','Heads-up','Journal']
const products=[
['Sunny Oats','Cereal','OATS','#ffbd35','#f3703b',40,5,'Whole oats, almonds, honey, salt','Contains almonds.','Oats come first. My little lens spotted almonds, too.','Oat detective'],
['Berry Pop','Fruit drink','POP','#ff9ebc','#cf3970',150,3,'Water, apple juice, strawberry purée, lemon juice','Made in a facility that also processes milk.','Apple juice is hiding behind those berries. Look where it sits in the list.','Berry sleuth'],
['Moon Bites','Snack crackers','MOON','#a9acff','#5848c3',25,8,'Wheat flour, sunflower oil, sesame seeds, salt','Contains wheat and sesame.','The dots on those little moons? Sesame seeds. Let’s read the rest.','Moon mapper']]
let scene=0,product=0,mode='hello',nick='',earned=[],muted=true,paused=matchMedia('(prefers-reduced-motion: reduce)').matches
let timer,answer=null,scanned=false,attempt=0,clock=0,due=0,next=null,ctx,tapCount=0
try{nick=localStorage.nutriNick||'';earned=JSON.parse(localStorage.nutriBook||'[]')}catch{}
const safe=x=>x.replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';')
function pack(n,barcode=false){
 const [,,name,c,d]=products[n]
 let drawing=[
 '<circle cx="50" cy="81" r="29" fill="#ffed8d"/><path d="M16 81Q50 73 84 81Q81 110 50 110T16 81" fill="#fffdf0"/>'+Array.from({length:8},(_,j)=>'<ellipse cx="'+(24+j*7)+'" cy="'+(74+6*Math.sin(j*2))+'" rx="5" ry="3.6" fill="#cb8229"/>').join(''),
 '<path fill="#ff4961" d="M20 73C21 46 82 50 80 76Q52 137 20 73"/><path fill="#236a3e" d="M50 60Q26 40 27 62L44 65L34 76L53 69L71 76L62 64L78 55Q60 48 50 60"/><path d="M40 80l1 3m12 6 1 3m9-13 1 3" stroke="#fff" stroke-width="4"/>',
 '<path d="M64 54A29 29 0 1 0 78 94Q36 98 64 54" fill="#ffe894"/><path d="M71 60l3 8 8 3-8 3-3 8-3-8-8-3 8-3Z" fill="white"/>'
 ][n]
 return `<svg viewBox="0 0 100 135"><path d="M7 5H93L88 67 93 130H7L12 67Z" fill="${c}" stroke="#172f26" stroke-width="3" stroke-linejoin="round"/><path d="M10 14H90M11 119H89" stroke="${d}" stroke-width="6"/><text x="50" y="43" font-family="Bric" font-weight="800" font-size="23" text-anchor="middle" fill="#182e23">${name}</text>${barcode?'<rect x="18" y="55" width="64" height="48" rx="3" fill="white"/>'+Array.from({length:15},(_,j)=>'<rect x="'+(22+j*4)+'" y="60" width="'+(1+j%3)+'" height="36"/>').join(''):drawing}</svg>`
}
function controls(){
 $('#sound').innerHTML=icon(muted?8:9)+(muted?'Sound off':'Sound on')
 $('#pause').innerHTML=icon(paused?11:10)
 $('#pause').title=paused?'Play motion':'Pause motion'
 $('#pause').setAttribute('aria-label',$('#pause').title)
 $('#reset').innerHTML=icon(12)
 document.body.classList.toggle('paused',paused)
}
function pip(hz=680,up=1.5){
 if(muted||!ctx)return
 let o=ctx.createOscillator(),v=ctx.createGain(),t=ctx.currentTime
 o.frequency.setValueAtTime(hz,t);o.frequency.exponentialRampToValueAtTime(hz*up,t+.12)
 v.gain.setValueAtTime(.001,t);v.gain.exponentialRampToValueAtTime(.07,t+.016);v.gain.exponentialRampToValueAtTime(.0001,t+.17)
 o.connect(v).connect(ctx.destination);o.start();o.stop(t+.2)
}
$('#sound').onclick=()=>{muted=!muted;if(!muted){ctx??=new AudioContext();ctx.resume();pip()}controls()}
$('#pause').onclick=()=>{paused=!paused;controls();if(paused&&next){let fn=next;next=null;fn()}}
$('#reset').onclick=()=>{answer=null;attempt=0;tapCount=0;go(0)}
const action=(fn,label,c='primary')=>'<button class="'+c+'" onclick="'+fn+'">'+label+(c==='primary'?icon(7):'')+'</button>'
function page(title,copy,content){
 $('article').innerHTML='<div class="sequence">0'+(scene+1)+'　/　'+['Welcome','Grocery shelf','Barcode scanner','Label reader','Little discovery','Label note','My discoveries'][scene]+'</div><h1>'+title+'</h1><p>'+copy+'</p>'+content
}
function say(s='',duration=2350){
 clearTimeout(timer);$('#bubble').textContent=s
 if(s)timer=setTimeout(()=>$('#bubble').textContent='',duration)
}
function start(){
 nick=$('input').value.trim().slice(0,22)
 try{localStorage.nutriNick=nick}catch{}
 go(1)
}
function choose(j){product=j;go(2)}
function go(n){
 scene=n;answer=null;scanned=false;attempt=0;next=null;tapCount=0;say()
 $('nav').innerHTML=scenes.map((s,j)=>action('go('+j+')',icon(j)+s,j===n?'active':'')).join('')
 let el=$('nav .active');if(innerWidth<=750){$('nav').scrollLeft=el.offsetLeft-innerWidth/2+30;scrollTo(0,0)}
 display()
}
function display(){
 const [name,type,,, ,size,count,ingredients,warning,insight,badge]=products[product],unit=product===1?' ml':' g'
 let who=nick?', '+safe(nick):''
 let hint=['Tap Nutri to say hi','Tap for a suggestion','Tap to focus','Tap for a clue','Tap for a hint','Tap for a quiet nod','High five Nutri'][scene]
 let mood=['hello','think','look','wink','think','care','joy'][scene]
 $('#object').innerHTML=[2,3,5].includes(scene)?pack(product,scene===2):''
 $('#object').className=''
 world.style.background=['#bdeaf9','#baeef0','#c1e3ff','#ffdfae','#d9d1ff','#cceae7','#ffd7bb'][scene]
 if(scene===0){
 page(nick?'Welcome back!':'Hi, I’m Nutri!',nick?'Ready for another look at the little things on a label?':'I read the tiny print on groceries. My leaves wiggle when I find something interesting.',
 '<form onsubmit="event.preventDefault();start()"><label>What should I call you? <span>(optional)</span><input autocomplete="given-name" maxlength="22" placeholder="Your name" value="'+safe(nick)+'"></label><button class="primary">Let’s explore '+icon(7)+'</button></form>')
 }
 if(scene===1)page('You pick'+who+'.','Three packs. One very curious lens. What are we looking at first?',products.map(([name,type],j)=>action('choose('+j+')',pack(j)+'<span>'+name+'<small>'+type+'</small></span>'+icon(7),'item')).join(''))
 if(scene===2){
 if(scanned){
 mood='scan';hint='Finish scan';$('#object').className='scan'
 page('Hold still…','Following those stripes across the pack.',action('go(3)','Show label'))
 }else if(attempt){
 mood='oops';hint='Give Nutri a hand'
 page('I lost a stripe.','That corner fooled me. Let’s turn the pack a little so I can see the whole code.',action('readCode()','Turn and retry')+'<div class="buttons">'+action('go(3)','Read label instead','secondary')+'</div>')
 }else page('Stripes spotted!',name+' is ready. Try a clear scan or see what happens when the label folds.',action('readCode()','Scan barcode')+'<div class="buttons">'+action('miss()','Try a blurry scan','secondary')+'</div>')
 }
 if(scene===3)page(name,insight,'<div class="stat">Serving size <b>'+size+unit+'</b></div><div class="stat">Servings per pack <b>'+count+'</b></div><div class="note"><b>Ingredients</b><br>'+ingredients+'.<br><b>'+warning+'</b></div>'+action('go(4)','Try a tiny puzzle'))
 if(scene===4){
 let correct=size*count,alt=size*(count-1)
 if(answer===null)page('A little guess?','One serving is '+size+unit+'. There are '+count+' servings. How much is in the whole pack?','<div class="choice">'+(product===1?[correct,alt]:[alt,correct]).map(x=>action('guess('+x+')',x+unit,'secondary')).join('')+'<div class="buttons">'+action('guess(0)','Show me how','secondary')+'</div>')
 else if(answer!==correct&&answer!==0){
 mood='think';page('One more serving.','That’s '+(count-1)+' servings. Add another '+size+unit+' to reach '+count+'.',action('guess('+correct+')','That makes '+correct+unit)+'<div class="buttons">'+action('guess(0)','Show the math','secondary')+'</div>')
 }else{
 mood='joy';hint='Celebrate together'
 page(answer===0?'Here’s the trick.':'You got it!','Multiply the serving size by the number of servings. '+size+unit+' × '+count+' = '+correct+unit+'.','<div class="note"><b>'+badge+'</b><br>Saved in your journal.</div>'+action('go(5)','Check the label note'))
 }}
 if(scene===5)page('One more thing.', 'I’ll slow down for this part. Here’s the wording on the pack.','<div class="note"><b>'+warning+'</b><br>'+ingredients+'.</div>'+action('go(6)','Open my journal')+'<div class="buttons">'+action('go(3)','Read label again','secondary')+'</div>')
 if(scene===6){
 if(!earned.length)mood='hello'
 page(earned.length===3?'Shelf complete!':earned.length?'Look at you'+who+'!':'A fresh page.',earned.length?earned.length+' of 3 discoveries. Tap a sticker to revisit a label or a faded pack to try its puzzle.':'Let’s fill this page together. Pick a pack to try its puzzle.','<div class="book">'+products.map((p,j)=>action('visit('+j+')',pack(j)+(earned.includes(j)?p[10]:p[0]),earned.includes(j)?'':'missing')).join('')+'</div>'+action('go(1)','Explore another pack'))
 }
 $('#hint').innerHTML=icon(13)+hint
 perform(mood)
}
function visit(j){product=j;go(earned.includes(j)?3:4)}
function guess(x){
 answer=x
 if(x===0||x===products[product][5]*products[product][6]){
 if(!earned.includes(product))earned.push(product)
 try{localStorage.nutriBook=JSON.stringify(earned)}catch{}
 }
 display()
}
function miss(){attempt++;display()}
function readCode(){
 if(paused){go(3);return}
 scanned=true;display();due=clock+2150;next=()=>go(3)
}
function pet(){
 if(scene===0&&pose===3){perform("hello");say("I was counting peas…");return}
 tapCount++
 if(scene===2){if(scanned)go(3);else readCode();return}
 let lines=[['Hi'+(nick?', '+nick:'')+'!','Hey, that tickles!','You found my wiggle switch.'],['I’m curious about '+products[(tapCount-1)%3][0]+'.'],[],['Look for “servings per pack.”'],[answer===0||answer===products[product][5]*products[product][6]?'High five!':'Count every serving, even the last one.'],['Take your time.'],['High five'+(nick?', '+nick:'')+'!']]
 let a=lines[scene];say(a[(tapCount-1)%a.length])
 perform(scene===5?'nod':scene===1||scene===3?'wink':scene===4&&mode!=='joy'&&answer!==0&&answer!==products[product][5]*products[product][6]?'think':tapCount%2?'five':'joy')
}
buddy.onclick=pet;$('#hint').onclick=pet
