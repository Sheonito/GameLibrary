
(()=>{
'use strict';
const GL=window.GL={live:false,boards:{}};const h=GL.h=window.esc;GL.page=window.PAGE||{};GL.toast=window.toast;
GL.SECS=['미분류','훅','핵심 재미','차별점','장점','아쉬운 점'];
GL.SC={'미분류':'#9aa0a6','훅':'#f29c38','핵심 재미':'#00a495','차별점':'#8e6cd8','장점':'#3b82f6','아쉬운 점':'#e5534b'};
const LOST='위키 서버와 연결이 끊겼어요. 바탕 화면의 게임 도서관 위키를 다시 열어 주세요.';
GL.api=async(path,body)=>{let r;try{r=await fetch(path,body===undefined?{cache:'no-store'}:{method:'POST',
 headers:{'Content-Type':'application/json','X-GL':'1'},body:JSON.stringify(body)});}catch(e){throw new Error(LOST);}
 const j=await r.json().catch(()=>({}));if(!r.ok||j.ok===false)throw new Error(j.error||('오류 '+r.status));return j;};
GL.board=async game=>(GL.boards[game]=await GL.api('/api/board?game='+encodeURIComponent(game)));
GL.ready=(async()=>{if(location.protocol!=='http:')return false;try{await GL.api('/api/ping');}catch(e){return false;}
 GL.live=true;document.body.classList.add('live');
 document.querySelectorAll('.live-only').forEach(e=>e.hidden=false);document.querySelectorAll('.static-only').forEach(e=>e.hidden=true);
 setInterval(()=>fetch('/api/ping',{cache:'no-store'}).catch(()=>{}),60000);  // 창이 열려 있는 동안 서버를 켜 둔다
 return true;})();
const ICON=n=>`<span class="ms" aria-hidden="true">${n}</span>`;

/* ---------- 오른쪽 패널 ---------- */
const dim=document.createElement('div');dim.id='dim';const dr=document.createElement('div');dr.id='drawer';document.body.append(dim,dr);
GL.closeDrawer=()=>{dr.classList.remove('open');dim.classList.remove('open');const v=dr.querySelector('video');if(v)v.pause();};
dim.addEventListener('click',GL.closeDrawer);
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&dr.classList.contains('open'))GL.closeDrawer();});
GL.drawer=(title,sub,body,foot)=>{dr.innerHTML=`<div class="dr-h"><b>${h(title)}</b><span class="zero">${h(sub||'')}</span>
 <button class="x" title="닫기">${ICON('close')}</button></div><div class="dr">${body}</div><div class="dr-f">${foot}</div>`;
 dr.querySelector('.x').onclick=GL.closeDrawer;dr.querySelectorAll('[data-x]').forEach(b=>b.onclick=GL.closeDrawer);
 dim.classList.add('open');dr.classList.add('open');return dr;};

/* ---------- 캡처 편집 ---------- */
GL.openCap=async(game,id,done)=>{
 let b=GL.boards[game];if(!b||!b.caps.find(c=>c.id===id)){try{b=await GL.board(game);}catch(e){GL.toast(e.message);return;}}
 const c=b.caps.find(x=>x.id===id);if(!c){GL.toast('캡처를 찾지 못했어요');return;}
 let sec=c.section,cons=[...c.concepts];
 const media=c.clip?`<video controls playsinline src="${c.clip}" poster="${c.img}"></video>`:(c.img?`<img src="${c.img}" alt="">`:'');
 GL.drawer(game,c.when,`${media}<label class="l">의견</label><textarea id="dc">${h(c.comment)}</textarea>
  <label class="l">분류</label><div class="seg" id="ds">${GL.SECS.map(s=>`<button data-s="${h(s)}"><i style="background:${GL.SC[s]}"></i>${h(s)}</button>`).join('')}</div>
  <label class="l">키워드 (여러 게임의 같은 주제를 묶어요)</label><div class="cin" id="dk"></div>
  <datalist id="dkl">${(b.concepts||[]).map(x=>`<option value="${h(x)}">`).join('')}</datalist>
  ${c.area?`<div class="zero" style="font-size:13px">영역: ${h(c.area)}</div>`:''}`,
  `<button class="btn danger" id="dt">${ICON('delete')}휴지통으로</button><a class="btn" href="${b.page}#c${h(c.id)}">게임 문서에서 보기</a>
  <span class="sp"></span><button class="btn" data-x>취소</button><button class="btn pri" id="dv">저장</button>`);
 const segs=()=>dr.querySelectorAll('#ds button').forEach(x=>x.classList.toggle('on',x.dataset.s===sec));segs();
 dr.querySelectorAll('#ds button').forEach(x=>x.onclick=()=>{sec=x.dataset.s;segs();});
 const chips=()=>{const k=dr.querySelector('#dk');k.innerHTML=cons.map((x,i)=>`<span class="c">#${h(x)}<button data-i="${i}" title="빼기">×</button></span>`).join('')
  +'<input id="dki" list="dkl" placeholder="키워드 쓰고 Enter (예: 피격 연출)">';
  k.querySelectorAll('button').forEach(x=>x.onclick=()=>{cons.splice(+x.dataset.i,1);chips();});
  const inp=k.querySelector('input');inp.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();const v=inp.value.trim();
   if(v&&!cons.includes(v))cons.push(v);chips();dr.querySelector('#dki').focus();}};};chips();
 dr.querySelector('#dv').onclick=async()=>{const pend=dr.querySelector('#dki').value.trim();if(pend&&!cons.includes(pend))cons.push(pend);
  try{const r=await GL.api('/api/capture',{game,id,comment:dr.querySelector('#dc').value,section:sec,concepts:cons});
   Object.assign(c,r.cap);GL.closeDrawer();GL.toast('저장했어요');done&&done(r.cap);}catch(e){GL.toast(e.message);}};
 dr.querySelector('#dt').onclick=async()=>{if(!confirm('이 캡처를 휴지통으로 옮길까요?\n(볼트의 _trash 폴더로 옮겨지고, 되살릴 수 있어요)'))return;
  try{await GL.api('/api/capture/trash',{game,id});b.caps=b.caps.filter(x=>x.id!==id);GL.closeDrawer();GL.toast('휴지통으로 옮겼어요');done&&done(null);}
  catch(e){GL.toast(e.message);}};};

/* ---------- 블록 메뉴 (게임 문서·보드 뷰 공용) ---------- */
GL.undo=(msg,fn)=>{let u=document.getElementById('utoast');if(!u){u=document.createElement('div');u.id='utoast';u.setAttribute('role','status');document.body.append(u);}
 u.innerHTML=`<span>${h(msg)}</span>`+(fn?'<button>되돌리기</button>':'');u.hidden=false;clearTimeout(u._t);
 if(fn)u.querySelector('button').onclick=async()=>{u.hidden=true;try{await fn();}catch(e){GL.toast(e.message);}};
 u._t=setTimeout(()=>u.hidden=true,7000);};
GL.short=t=>{t=(t||'').replace(/\s+/g,' ').trim()||'(의견 없음)';return t.length>18?t.slice(0,17)+'…':t;};
GL.ro=s=>/[가-힣]$/.test(s)&&((s.charCodeAt(s.length-1)-0xAC00)%28===0||(s.charCodeAt(s.length-1)-0xAC00)%28===8)?'로':'으로';
let menu=null;GL.closeMenu=()=>{if(menu){menu.remove();menu=null;}};
document.addEventListener('mousedown',e=>{if(menu&&!menu.contains(e.target))GL.closeMenu();},true);
document.addEventListener('keydown',e=>{if(e.key==='Escape')GL.closeMenu();});
window.addEventListener('scroll',GL.closeMenu,{passive:true});window.addEventListener('resize',GL.closeMenu);
/* opt: {sec, memo, zoom:fn|null, pic:{label,fn}|null, move(sec), edit(), detail(), trash()} */
GL.blockMenu=(x,y,o)=>{GL.closeMenu();menu=document.createElement('div');menu.className='bmenu';menu.setAttribute('role','menu');
 const order=['훅','핵심 재미','차별점','장점','아쉬운 점','미분류'];
 const main=`<button data-a="moveto" aria-haspopup="true">다른 분류로 이동<span class="k">▸</span></button>
  <button data-a="edit">의견 고치기<span class="k">더블클릭</span></button>
  <button data-a="detail">키워드 · 자세히</button>
  ${o.pic?`<button data-a="pic">${o.pic.label}</button>`:''}${o.zoom?'<button data-a="zoom">크게 보기</button>':''}<div class="sep"></div>
  <button data-a="trash" class="danger">휴지통으로</button>`;
 const sub=order.map(s=>(s==='미분류'?'<div class="sep"></div>':'')+`<button data-s="${h(s)}" ${s===o.sec?'disabled':''}><i class="dot" style="background:${GL.SC[s]}"></i>${h(s)}${s===o.sec?'<span class="k">지금</span>':''}</button>`).join('');
 const show=html=>{menu.innerHTML=html;};
 show(main);document.body.append(menu);
 const place=()=>{const r=menu.getBoundingClientRect();menu.style.left=Math.max(8,Math.min(x,innerWidth-r.width-8))+'px';
  menu.style.top=Math.max(8,Math.min(y,innerHeight-r.height-8))+'px';};place();
 menu.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b||b.disabled)return;
  if(b.dataset.a==='moveto'){show(`<button data-a="back"><span class="k" style="margin:0">◂</span>다른 분류로 이동</button><div class="sep"></div>`+sub);place();menu.querySelector('[data-s]:not([disabled])').focus();return;}
  if(b.dataset.a==='back'){show(main);place();return;}
  const a=b.dataset.a,s=b.dataset.s;GL.closeMenu();
  try{if(s)await o.move(s);else if(a==='edit')o.edit();else if(a==='detail')o.detail();else if(a==='zoom')o.zoom();else if(a==='pic')await o.pic.fn();else if(a==='trash')await o.trash();}
  catch(err){GL.toast(err.message);}});
 menu.querySelector('button').focus();
 menu.addEventListener('keydown',e=>{const bs=[...menu.querySelectorAll('button:not([disabled])')];const i=bs.indexOf(document.activeElement);
  if(e.key==='ArrowDown'){e.preventDefault();bs[(i+1)%bs.length].focus();}if(e.key==='ArrowUp'){e.preventDefault();bs[(i-1+bs.length)%bs.length].focus();}
  if(e.key==='ArrowRight'&&document.activeElement.dataset.a==='moveto')document.activeElement.click();
  if(e.key==='ArrowLeft'&&menu.querySelector('[data-a="back"]'))menu.querySelector('[data-a="back"]').click();});};

/* ---------- 게임 메뉴: 갤러리·대문 게임 카드, 최근 목록 (오른쪽 클릭 · ⋯ · Shift+F10) ---------- */
GL.eul=w=>{const c=(w||'').charCodeAt(w.length-1);return c>=0xAC00&&c<=0xD7A3&&(c-0xAC00)%28?'을':'를';};
GL.gone=name=>{document.querySelectorAll('.gk').forEach(el=>{if(el.dataset.g===name){el.classList.add('gone');setTimeout(()=>{el.remove();document.dispatchEvent(new Event('gl:gone'));},160);}});
 document.querySelectorAll('#recent a[data-game]').forEach(a=>{if(a.dataset.game===name)a.closest('li').remove();});};
GL.gameMenu=(x,y,name)=>{GL.closeMenu();menu=document.createElement('div');menu.className='bmenu';menu.setAttribute('role','menu');
 menu.innerHTML=`<button data-a="open">게임 문서 열기</button><button data-a="board">보드 뷰로 보기</button><div class="sep"></div>
  <button data-a="trash" class="danger">휴지통으로 옮기기<span class="k">되돌릴 수 있어요</span></button>`;
 document.body.append(menu);
 const r=menu.getBoundingClientRect();menu.style.left=Math.max(8,Math.min(x,innerWidth-r.width-8))+'px';menu.style.top=Math.max(8,Math.min(y,innerHeight-r.height-8))+'px';
 menu.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;const a=b.dataset.a;GL.closeMenu();
  const g=(window.SITE&&SITE.games[name])||{};
  if(a==='open')location.href=g.h||(encodeURIComponent(name)+'.html');
  else if(a==='board')location.href='board.html?game='+encodeURIComponent(name);
  else if(a==='trash'){try{const res=await GL.api('/api/game/trash',{game:name});GL.gone(name);
    GL.undo(`'${name}'${GL.eul(name)} 휴지통으로 옮겼어요`,async()=>{await GL.api('/api/game/restore',{id:res.id});location.reload();});}
   catch(err){GL.toast(err.message);}}});
 menu.querySelector('button').focus();
 menu.addEventListener('keydown',e=>{const bs=[...menu.querySelectorAll('button')];const i=bs.indexOf(document.activeElement);
  if(e.key==='ArrowDown'){e.preventDefault();bs[(i+1)%bs.length].focus();}if(e.key==='ArrowUp'){e.preventDefault();bs[(i-1+bs.length)%bs.length].focus();}});};
GL.ready.then(live=>{if(!live)return;
 document.addEventListener('contextmenu',e=>{const el=e.target.closest('.gk,#recent a[data-game]');if(!el)return;e.preventDefault();
  GL.gameMenu(e.clientX,e.clientY,el.dataset.g||el.dataset.game);});
 document.addEventListener('click',e=>{const m=e.target.closest('.gk .more');if(!m)return;e.preventDefault();e.stopPropagation();
  const r=m.getBoundingClientRect();GL.gameMenu(r.right-220,r.bottom+4,m.closest('.gk').dataset.g);});
 document.addEventListener('keydown',e=>{if(e.key!=='ContextMenu'&&!(e.shiftKey&&e.key==='F10'))return;
  const el=document.activeElement&&document.activeElement.closest&&document.activeElement.closest('.gk');if(!el)return;e.preventDefault();
  const r=el.getBoundingClientRect();GL.gameMenu(r.left+12,r.top+12,el.dataset.g);});});

/* ---------- 게임 문서의 블록 ---------- */
GL.ready.then(live=>{if(!live||GL.page.type!=='game')return;
 const game=GL.page.game;let drag=null,line=null;
 const boxOf=sec=>document.querySelector(`.caps[data-sec="${CSS.escape(sec)}"]`);
 const counts=()=>document.querySelectorAll('.caps[data-sid]').forEach(b=>{const c=document.getElementById(b.dataset.sid)?.querySelector('.cnt');
  if(c)c.textContent='캡처 '+b.querySelectorAll(':scope>.cap').length;});
 const emptyFix=box=>{if(!box)return;const has=box.querySelector(':scope>.cap');const n=box.querySelector(':scope>.notice.empty');
  if(has&&n)n.remove();if(!has&&!n)box.insertAdjacentHTML('beforeend','<div class="notice empty">아직 없습니다.<span class="live-only"> 캡처를 찍으면 여기 블록으로 쌓여요. 오른쪽 위 [+ 메모]로 글만 적을 수도 있어요.</span></div>');};
 const nextOf=(box,el)=>[...box.querySelectorAll(':scope>.cap')].find(x=>x!==el&&x.dataset.id>el.dataset.id)||null;  // 같은 분류 안은 시간순
 const place=(el,sec)=>{const box=boxOf(sec);if(!box){location.reload();return;}const from=el.parentElement;
  box.insertBefore(el,nextOf(box,el));el.dataset.sec=sec;emptyFix(from);emptyFix(box);counts();
  el.classList.remove('flash');void el.offsetWidth;el.classList.add('flash');};
 const move=async(el,sec)=>{const old=el.dataset.sec,oldBy=el.dataset.by;if(sec===old)return;
  await GL.api('/api/capture',{game,id:el.dataset.id,section:sec});el.dataset.by='user';place(el,sec);
  GL.undo(`"${GL.short(el.dataset.raw)}"을 ${sec}${GL.ro(sec)} 옮겼어요`,async()=>{
   await GL.api('/api/capture',{game,id:el.dataset.id,section:old,by:oldBy});el.dataset.by=oldBy;place(el,old);});};
 const edit=el=>{const cm=el.querySelector('.cm');if(cm.querySelector('textarea'))return;const before=cm.innerHTML;
  cm.innerHTML='<textarea aria-label="의견"></textarea><div class="ehint">Enter 저장 · Esc 취소 · Shift+Enter 줄바꿈</div>';
  const ta=cm.querySelector('textarea');ta.value=el.dataset.raw||'';ta.focus();ta.setSelectionRange(ta.value.length,ta.value.length);
  let done=false;const finish=async save=>{if(done)return;done=true;const v=ta.value.trim();
   if(!save||v===(el.dataset.raw||'').trim()){cm.innerHTML=before;return;}
   try{await GL.api('/api/capture',{game,id:el.dataset.id,comment:v});el.dataset.raw=v;cm.textContent=v;
    if(!v)cm.innerHTML='<span class="zero">(의견 없음)</span>';GL.toast('저장했어요');}
   catch(e){cm.innerHTML=before;GL.toast(e.message);}};
  ta.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();finish(true);}
   if(e.key==='Escape'){e.preventDefault();e.stopPropagation();finish(false);}};
  ta.onblur=()=>finish(true);};
 const trash=async el=>{const id=el.dataset.id,sec=el.dataset.sec,from=el.parentElement,nx=el.nextSibling;
  await GL.api('/api/capture/trash',{game,id});el.remove();emptyFix(from);counts();
  GL.undo(`"${GL.short(el.dataset.raw)}"을 휴지통으로 옮겼어요`,async()=>{await GL.api('/api/capture/restore',{game,id});
   const box=boxOf(sec)||from;box.insertBefore(el,nextOf(box,el));emptyFix(box);counts();});};
 const open=(el,x,y)=>{const img=el.querySelector('img.zoom');
  GL.blockMenu(x,y,{sec:el.dataset.sec,zoom:img?()=>img.click():null,pic:el.dataset.review?{label:img?'그림 바꾸기':'그림 넣기',fn:()=>openPicker(el)}:null,move:s=>move(el,s),edit:()=>edit(el),
   detail:()=>GL.openCap(game,el.dataset.id,()=>location.reload()),trash:()=>trash(el)});};
 const blk=t=>t.closest&&t.closest('.caps[data-sec]>.cap');
 document.addEventListener('contextmenu',e=>{const el=blk(e.target);if(!el||e.target.closest('textarea'))return;e.preventDefault();open(el,e.clientX,e.clientY);});
 document.addEventListener('click',e=>{const hd=e.target.closest('.cap .hd');if(!hd)return;const el=blk(hd);const r=hd.getBoundingClientRect();open(el,r.right+4,r.top);});
 document.addEventListener('dblclick',e=>{const cm=e.target.closest('.caps[data-sec]>.cap .cm');if(cm&&!e.target.closest('a'))edit(blk(cm));});
 /* 끌기: 손잡이를 잡았을 때만 블록이 끌린다 (글자 선택은 그대로) */
 document.addEventListener('mousedown',e=>{const hd=e.target.closest('.cap .hd');if(hd)blk(hd).draggable=true;});
 document.addEventListener('dragstart',e=>{const el=blk(e.target);if(!el||!el.draggable)return;drag=el;
  e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',el.dataset.id);setTimeout(()=>el.classList.add('dragging'),0);});
 const clear=()=>{document.querySelectorAll('.caps.over,a.drop').forEach(x=>x.classList.remove('over','drop'));if(line){line.remove();line=null;}};
 document.addEventListener('dragend',()=>{if(drag){drag.classList.remove('dragging');drag.draggable=false;}drag=null;clear();});
 const targetOf=t=>{const box=t.closest&&t.closest('.caps[data-sec]');if(box)return {box};
  const a=t.closest&&t.closest('a[href^="#s-sec"]');if(a){const b=document.querySelector(`.caps[data-sid="${CSS.escape(a.getAttribute('href').slice(1))}"]`);if(b)return {box:b,a};}
  const hh=t.closest&&t.closest('h3.s[id^="s-sec"]');if(hh){const b=document.querySelector(`.caps[data-sid="${hh.id}"]`);if(b)return {box:b};}return null;};
 document.addEventListener('dragover',e=>{if(!drag)return;const t=targetOf(e.target);clear();if(!t||t.box.dataset.sec===drag.dataset.sec)return;
  e.preventDefault();e.dataTransfer.dropEffect='move';
  if(t.a){t.a.classList.add('drop');return;}
  t.box.classList.add('over');line=document.createElement('div');line.className='dropline';t.box.insertBefore(line,nextOf(t.box,drag));});
 document.addEventListener('drop',async e=>{if(!drag)return;const t=targetOf(e.target);const el=drag;clear();if(!t)return;e.preventDefault();
  try{await move(el,t.box.dataset.sec);}catch(err){GL.toast(err.message);}});
 /* [+ 메모]: 그 분류 끝에 글만 있는 블록 */
 document.addEventListener('click',e=>{const a=e.target.closest('a[data-memo]');if(!a)return;e.preventDefault();const sec=a.dataset.memo;const box=boxOf(sec);if(!box)return;
  if(box.querySelector('.cap.memo.new'))return box.querySelector('.cap.memo.new textarea').focus();
  box.insertAdjacentHTML('beforeend','<div class="cap memo new"><div class="tx"><div class="cm"><textarea aria-label="메모" placeholder="사진 없이 생각만 적어 두기"></textarea>'
   +'<div class="ehint">Enter 저장 · Esc 취소 · Shift+Enter 줄바꿈</div></div></div></div>');
  const el=box.querySelector('.cap.memo.new'),ta=el.querySelector('textarea');emptyFix(box);ta.focus();el.scrollIntoView({block:'nearest'});
  const cancel=()=>{el.remove();emptyFix(box);};
  ta.onkeydown=async e=>{if(e.key==='Escape'){e.preventDefault();cancel();}
   if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();const v=ta.value.trim();if(!v)return cancel();
    try{await GL.api('/api/memo',{game,section:sec,text:v});location.reload();}catch(err){GL.toast(err.message);}}};});
});
document.addEventListener('click',e=>{const t=e.target.closest('.edit-cap');if(!t||!GL.live)return;e.preventDefault();
 GL.openCap(t.dataset.game,t.dataset.id,()=>location.reload());});

/* ---------- 문서 편집 ---------- */
async function docValues(){const p=GL.page;
 if(p.type==='kw')return GL.api('/api/doc?type=kw&name='+encodeURIComponent(p.kw));
 return GL.api('/api/doc?type=game&name='+encodeURIComponent(p.game));}
const SPEC={
 intro:{label:'개요',ph:'게임 소개 (장르, 핵심 플레이 방식)',hint:'[[키워드]] 처럼 쓰면 키워드 문서로 이어져요 · **굵게**',
  save:v=>GL.api('/api/intro',{game:GL.page.game,text:v})},
 summary:{label:'요약 평가',ph:'이 게임을 한두 문단으로 평가',hint:'[[키워드]] 로 키워드 문서를 이을 수 있어요',
  save:v=>GL.api('/api/review',{game:GL.page.game,summary:v})},
 compare:{label:'다른 게임과의 차이',ph:'### [[다른 게임]]\n두 게임의 차이를 문단으로 써 주세요.',hint:'게임마다 "### [[게임 이름]]" 줄로 나눠요',
  save:v=>GL.api('/api/compare',{game:GL.page.game,text:v})},
 kdef:{label:'정의',ph:'이 키워드를 한두 문장으로 설명',hint:'게임 문서의 각주와 말풍선에 이 문장이 나와요',
  save:v=>GL.api('/api/concept',{name:GL.page.kw,definition:v})},
 ksum:{label:'내 기획에 가져갈 점',ph:'여러 게임의 사례를 보고, 내 기획에 가져갈 점',hint:'[[키워드]] 로 다른 키워드를 이을 수 있어요',
  save:v=>GL.api('/api/concept',{name:GL.page.kw,summary:v})}};
const VAL={intro:'intro',summary:'summary',compare:'compare',kdef:'definition',ksum:'summary'};
function editor(anchor,value,sp){const box=document.createElement('div');box.className='edbox';
 box.innerHTML=`<textarea placeholder="${h(sp.ph)}">${h(value)}</textarea><div class="row"><span class="hint">${h(sp.hint||'')}</span>`
  +`<button class="btn" data-a="x">취소</button><button class="btn pri" data-a="s">저장</button></div>`;
 /* 고치는 동안 원래 글은 숨긴다 (편집 칸과 원래 내용이 두 번 보이지 않게) */
 const stop=anchor.matches('h4')?'h2,h3,h4':'h2,h3';const hid=[];
 for(let n=anchor.nextElementSibling;n&&!n.matches(stop);n=n.nextElementSibling)if(n.style.display!=='none'){n.style.display='none';hid.push(n);}
 anchor.after(box);const f=box.querySelector('textarea');f.focus();f.style.height=Math.min(480,Math.max(140,f.scrollHeight+4))+'px';
 box.querySelector('[data-a=x]').onclick=()=>{box.remove();hid.forEach(n=>n.style.display='');};
 box.querySelector('[data-a=s]').onclick=async()=>{try{await sp.save(f.value);location.reload();}catch(e){GL.toast(e.message);}};}
document.addEventListener('click',async e=>{const a=e.target.closest('a[data-edit]');if(!a)return;e.preventDefault();if(!GL.live||document.querySelector('.edbox'))return;
 const kind=a.dataset.edit;let v;try{v=await docValues();}catch(err){GL.toast(err.message);return;}
 editor(a.closest('h3,h4')||a.parentElement,v[VAL[kind]]||'',SPEC[kind]);});
/* ---------- 정보 상자 고치기 (장르·점수, 다른 칸처럼 [편집] → 저장/취소) ---------- */
document.addEventListener('click',e=>{const a=e.target.closest('a[data-iedit]');if(!a)return;e.preventDefault();
 if(!GL.live||document.querySelector('.iedit'))return;
 const k=a.dataset.iedit,td=a.closest('td'),old=td.innerHTML,v=a.dataset.v||'';
 td.innerHTML=`<div class="iedit">`+(k==='score'
  ?`<div class="r"><input type="number" min="0" max="10" step="0.5" value="${h(v)}" placeholder="0~10"> / 10</div><div class="hint">0.5점 단위 · 비우면 점수 없음</div>`
  :`<input type="text" value="${h(v)}" placeholder="예: 키우기, 방치형"><div class="hint">쉼표로 나눠요</div>`)
  +`<div class="r"><button class="btn" data-a="x">취소</button><button class="btn pri" data-a="s">저장</button></div></div>`;
 const f=td.querySelector('input');f.focus();f.select();
 const cancel=()=>{td.innerHTML=old;};
 const save=async()=>{const x=f.value.trim();try{
   if(k==='score')await GL.api('/api/review',{game:GL.page.game,score:x===''?null:+x});
   else await GL.api('/api/genres',{game:GL.page.game,genres:x.split(/[,，、]/).map(t=>t.trim()).filter(Boolean)});
   location.reload();}catch(err){GL.toast(err.message);}};
 td.querySelector('[data-a=x]').onclick=cancel;td.querySelector('[data-a=s]').onclick=save;
 f.onkeydown=ev=>{if(ev.key==='Enter'){ev.preventDefault();save();}else if(ev.key==='Escape')cancel();};});

/* ---------- Claude 분류 · 리뷰 정리 (메뉴 상자의 [분류]·[리뷰 쓰기], 게임 문서·보드 뷰 공용) ---------- */
let orgTimer=null;
const orgBtn=(on,stage)=>{document.querySelectorAll('[data-act=organize]').forEach(b=>{b.disabled=on;b.classList.toggle('busy',on);
 b.lastElementChild.textContent=on?'분류 중…':'분류';});
 document.querySelectorAll('[data-act=review]').forEach(b=>b.disabled=on);
 const p=document.getElementById('rvprog');if(p){p.hidden=!on;if(on)p.innerHTML=`<span class="spin"></span>${h(stage||'Claude가 정리하는 중')}… <span class="zero">창을 닫아도 계속돼요</span>`;}};
function orgWatch(){orgBtn(true);clearInterval(orgTimer);orgTimer=setInterval(async()=>{const o=await GL.api('/api/organize').catch(()=>null);
 if(!o)return;if(o.running){orgBtn(true,o.stage);return;}clearInterval(orgTimer);orgBtn(false);const r=o.result||{};const rv=o.kind==='review';
 GL.toast(r.ok?`${rv?'리뷰를 템플릿에 정리했어요':'분류를 마쳤어요'} (${r.seconds||0}초)`:((rv?'리뷰 정리 실패: ':'분류 실패: ')+(r.error||'')).slice(0,140));
 if(r.ok)setTimeout(()=>location.reload(),1200);},2000);}
async function startOrganize(){const g=GL.page.game;if(!g)return;
 try{await GL.api('/api/organize',{game:g});GL.toast('Claude가 분류하고 있어요 (보통 30초~1분)');orgWatch();}catch(e){GL.toast(e.message);}}
GL.ready.then(async live=>{if(!live||!document.querySelector('[data-act=organize],#rvprog'))return;
 const o=await GL.api('/api/organize').catch(()=>null);if(o&&o.running)orgWatch();});

/* ---------- 가운데 창 (리뷰 쓰기 · 그림 바꾸기) ---------- */
const mdim=document.createElement('div');mdim.id='mdim';const md=document.createElement('div');md.id='modal';
md.setAttribute('role','dialog');md.setAttribute('aria-modal','true');document.body.append(mdim,md);
GL.closeModal=()=>{md.className='';mdim.classList.remove('open');md.innerHTML='';md._close=null;};
GL.modal=(title,sub,body,foot,cls)=>{md.className='open '+(cls||'');md.setAttribute('aria-label',title);
 md.innerHTML=`<div class="md-h"><b>${h(title)}</b><span class="zero">${h(sub||'')}</span><button class="x" title="닫기">${ICON('close')}</button></div>
  <div class="md">${body}</div><div class="md-f">${foot}</div>`;md._close=GL.closeModal;
 md.querySelector('.x').onclick=()=>md._close();md.querySelectorAll('[data-x]').forEach(b=>b.onclick=()=>md._close());
 mdim.classList.add('open');return md;};
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&md._close){e.preventDefault();e.stopPropagation();md._close();}},true);

/* ---------- 플레이 후 리뷰 쓰기 ---------- */
const PLAY=['플레이 중','완료','중단'];
const SRCS=[['store','스토어 스크린샷','상점 페이지의 공식 스크린샷'],['trailer','트레일러 장면','공식 트레일러에서 뽑은 장면'],
 ['youtube','유튜브 플레이 영상','다른 사람의 플레이 영상 장면'],['web','웹','공략 위키·기사 그림 (Claude가 찾아요)'],['capture','내 캡처','플레이하며 찍어 둔 캡처']];
const YT_HINT=`<div class="hint ythint">유튜브는 지금 썸네일만 가져와요. 영상 속 장면까지 뽑으려면 무료 도구 yt-dlp가 필요해요. <button class="lnk" data-ytinstall>설치</button></div>`;
async function installYtdlp(b){if(!confirm('yt-dlp(유튜브 영상 장면을 뽑는 무료 도구)를 설치할까요?\nWindows 앱 설치 도구(winget)로 설치하고, 1분쯤 걸려요.'))return;
 b.disabled=true;b.textContent='설치 중…';
 try{await GL.api('/api/tools/ytdlp',{});GL.toast('yt-dlp를 설치했어요. 이제 영상 장면도 뽑아요.');document.querySelectorAll('.ythint').forEach(x=>x.remove());}
 catch(e){GL.toast(e.message);b.disabled=false;b.textContent='설치';}}
document.addEventListener('click',e=>{const b=e.target.closest('[data-ytinstall]');if(b&&GL.live){e.preventDefault();installYtdlp(b);}});
async function openReview(){const game=GL.page.game;if(!game)return;let info;
 try{info=await GL.api('/api/review/get?game='+encodeURIComponent(game));}catch(e){GL.toast(e.message);return;}
 if(info.organize&&info.organize.running){GL.toast('Claude가 정리하고 있어요. 끝난 뒤에 다시 열어 주세요.');return;}
 const r=info.review||{};const KEY='gl_rv_'+game;
 const st={id:r.id||null,play:r.play_status||info.play_status||'완료',score:r.score??info.score??'',text:r.text||'',sources:r.sources||SRCS.map(s=>s[0])};
 let back=null;try{back=JSON.parse(localStorage.getItem(KEY));}catch(e){}
 const restored=!!(back&&back.id===st.id&&back.text&&back.text!==st.text);if(restored)Object.assign(st,back);
 const sub=r.state==='organized'?'고쳐 쓰면 Claude가 다시 나눠 넣어요 (직접 고른 그림은 그대로)':r.state==='draft'?'임시 저장한 글':'';
 GL.modal('리뷰 쓰기 · '+game,sub,`<div class="rvf">
  ${restored?'<div class="notice">저장하지 않고 닫았던 글을 되살렸어요.</div>':''}
  <div class="rrow"><span class="l">플레이</span><div class="seg" id="rp">${PLAY.map(p=>`<button type="button" data-p="${h(p)}" aria-pressed="${p===st.play}">${h(p)}</button>`).join('')}</div>
   <span class="l" style="margin-left:12px">점수</span><input id="rs" type="number" min="0" max="10" step="0.5" value="${h(st.score)}" placeholder="0~10" aria-label="점수"><span class="zero">/ 10</span></div>
  <textarea id="rt" aria-label="리뷰" placeholder="플레이를 마치고 느낀 점을 자유롭게 써 주세요. 순서와 형식은 상관없어요.&#10;&#10;예) 처음 10분에 무엇이 붙잡았는지, 계속하게 만든 재미, 다른 게임과 다른 점, 좋았던 점, 아쉬웠던 점…&#10;&#10;Claude가 문장을 훅 · 핵심 재미 · 차별점 · 장점 · 아쉬운 점 칸에 나눠 넣고, 장면마다 맞는 그림을 찾아 붙여요.">${h(st.text)}</textarea>
  <div class="hint" id="rc"></div>
  <span class="l">그림을 가져올 곳</span>
  <div class="srcs">${SRCS.map(([k,t,d])=>`<label title="${h(d)}"><input type="checkbox" value="${k}" ${st.sources.includes(k)?'checked':''}><span><b>${h(t)}</b><small>${h(d)}</small></span></label>`).join('')}</div>
  ${info.ytdlp?'':YT_HINT}</div>`,
  `<span class="zero" id="rsv"></span><span class="sp"></span><button class="btn" id="rd">임시 저장</button>
   <button class="btn pri" id="ro">${ICON('auto_awesome')}템플릿으로 정리하기</button>`,'rvm');
 const ta=md.querySelector('#rt'),rc=md.querySelector('#rc');let dirty=restored;
 const val=()=>({id:st.id,text:ta.value,play:st.play,score:md.querySelector('#rs').value,
  sources:[...md.querySelectorAll('.srcs input:checked')].map(x=>x.value)});
 const cnt=()=>{const n=ta.value.trim().length;rc.textContent=n?`${n}자 · 길게 쓸수록 칸이 풍부해져요`:'몇 문장이어도 괜찮아요';};cnt();
 const keep=()=>{dirty=true;try{localStorage.setItem(KEY,JSON.stringify(val()));}catch(e){}};
 ta.oninput=()=>{cnt();keep();};md.querySelector('#rs').oninput=keep;md.querySelectorAll('.srcs input').forEach(x=>x.onchange=keep);
 md.querySelectorAll('#rp button').forEach(b=>b.onclick=()=>{st.play=b.dataset.p;keep();
  md.querySelectorAll('#rp button').forEach(x=>x.setAttribute('aria-pressed',x===b));});
 md._close=()=>{if(dirty&&ta.value.trim()&&!confirm('쓰던 리뷰를 닫을까요?\n(이 컴퓨터에 남겨 둬서 다시 열면 되살아나요)'))return;GL.closeModal();};
 const send=async draft=>{const v=val();if(!v.text.trim()){GL.toast('리뷰를 먼저 써 주세요');ta.focus();return;}
  if(!draft&&!v.sources.length){GL.toast('그림을 가져올 곳을 하나 이상 골라 주세요');return;}
  md.querySelectorAll('.md-f .btn').forEach(b=>b.disabled=true);
  try{const res=await GL.api('/api/review/write',{game,id:v.id,play_status:v.play,score:v.score,text:v.text,sources:v.sources,draft});
   st.id=res.review.id;dirty=false;try{localStorage.removeItem(KEY);}catch(e){}
   if(draft){md.querySelector('#rsv').textContent='임시 저장했어요 · '+new Date().toTimeString().slice(0,5);}
   else{GL.closeModal();GL.toast('그림을 모으고 Claude가 칸에 나눠 넣어요 (보통 1~3분)');orgWatch();return;}}
  catch(e){GL.toast(e.message);}
  md.querySelectorAll('.md-f .btn').forEach(b=>b.disabled=false);};
 md.querySelector('#rd').onclick=()=>send(true);md.querySelector('#ro').onclick=()=>send(false);
 ta.focus();ta.setSelectionRange(ta.value.length,ta.value.length);}
document.addEventListener('click',e=>{const a=e.target.closest('[data-rv]');if(!a)return;e.preventDefault();
 if(a.dataset.rv==='write'){if(GL.live)openReview();return;}
 const list=GL.page.reviews||[];if(!list.length){GL.toast('아직 정리한 리뷰가 없어요');return;}
 GL.drawer('리뷰 원문',GL.page.game,list.slice().reverse().map(r=>`<div class="rvorig"><div class="m">${r.play_status?`<b>${h(r.play_status)}</b>`:''}
  ${r.score!=null?`<span>${h(r.score)} / 10</span>`:''}<span class="zero">${h((r.updated||r.created||'').slice(0,16))}</span></div><div class="t">${h(r.text)}</div></div>`).join(''),
  `<span class="sp"></span>${GL.live?'<button class="btn" id="rvw">리뷰 다시 쓰기</button>':''}<button class="btn pri" data-x>닫기</button>`);
 const w=dr.querySelector('#rvw');if(w)w.onclick=()=>{GL.closeDrawer();openReview();};});

/* 캡처 없이 플레이한 게임: 이름만 정하고 리뷰부터 */
document.addEventListener('click',e=>{const a=e.target.closest('[data-newgame]');if(!a||!GL.live)return;e.preventDefault();let plat='PC';
 GL.modal('새 게임 리뷰','캡처 없이 플레이한 게임도 리뷰부터 쓸 수 있어요',`<div class="rvf">
  <label class="l" for="ng">게임 이름</label><input id="ng" class="ngin" placeholder="예: 하데스, Hades" autocomplete="off">
  <div class="rrow"><span class="l">플랫폼</span><div class="seg" id="np"><button type="button" data-p="PC" aria-pressed="true">PC (스팀)</button><button type="button" data-p="Mobile" aria-pressed="false">모바일</button></div></div>
  <div class="hint">상점 정보와 그림은 Claude가 이름으로 찾아요. 이름은 상점에 나오는 이름이 가장 잘 찾아져요.</div></div>`,
  `<span class="sp"></span><button class="btn" data-x>취소</button><button class="btn pri" id="nok">${ICON('edit')}리뷰 쓰러 가기</button>`);
 const inp=md.querySelector('#ng');inp.focus();
 md.querySelectorAll('#np button').forEach(b=>b.onclick=()=>{plat=b.dataset.p;md.querySelectorAll('#np button').forEach(x=>x.setAttribute('aria-pressed',x===b));});
 const go=async()=>{const name=inp.value.trim();if(!name){inp.focus();return;}
  try{const r=await GL.api('/api/game/new',{name,platform:plat});location.href=r.page+'#review';}catch(err){GL.toast(err.message);}};
 md.querySelector('#nok').onclick=go;inp.onkeydown=ev=>{if(ev.key==='Enter'&&!ev.isComposing){ev.preventDefault();go();}};});
GL.ready.then(live=>{if(live&&GL.page.type==='game'&&location.hash==='#review'){history.replaceState(null,'',location.pathname);openReview();}});

/* ---------- 리뷰 블록의 그림: 바꾸기 · 출처 열기 · 빼기 ---------- */
const KIND={capture:'내 캡처',store:'스토어',trailer:'트레일러',youtube:'유튜브',web:'웹'};
async function setImage(el,cand){await GL.api('/api/block/image',{game:GL.page.game,id:el.dataset.id,cand});}
async function unimg(el){const old=el.dataset.cand;try{await setImage(el,null);}catch(e){GL.toast(e.message);return;}
 el.querySelector('.im')?.remove();el.classList.add('txt');el.dataset.cand='';
 GL.undo('그림을 뺐어요',old?async()=>{await setImage(el,old);location.reload();}:null);}
async function openPicker(el){const game=GL.page.game,cur=el.dataset.cand||'';let data;
 try{data=await GL.api('/api/media?game='+encodeURIComponent(game));}catch(e){GL.toast(e.message);return;}
 let items=data.items||[],tab='all',sel=cur;
 GL.modal(cur?'그림 바꾸기':'그림 넣기',GL.short(el.dataset.raw),`<div class="pk-top"><div class="pk-tabs" role="tablist" aria-label="출처"></div>
  <form class="pk-find" id="pf"><input placeholder="유튜브에서 더 찾기 (예: ${h(game)} 보스전)" aria-label="유튜브 검색어"><button class="btn">찾기</button></form></div>
  <div class="pk-grid" id="pg"></div>
  <form class="pk-url" id="pu"><input placeholder="그림 · 웹 페이지 · 유튜브 주소 붙여넣기 (유튜브는 주소 끝 &t=초 로 장면을 골라요)" aria-label="주소"><button class="btn">가져오기</button></form>
  ${data.ytdlp?'':YT_HINT}`,
  `${cur?'<button class="btn danger" id="pn">그림 빼기</button>':''}<span class="sp"></span><button class="btn" data-x>취소</button><button class="btn pri" id="pok" disabled>이 이미지로</button>`,'pkm');
 const apply=async c=>{try{await setImage(el,c);GL.closeModal();location.reload();}catch(e){GL.toast(e.message);}};
 const draw=()=>{const n=k=>k==='all'?items.length:items.filter(x=>x.kind===k).length;
  md.querySelector('.pk-tabs').innerHTML=['all',...Object.keys(KIND)].filter(k=>k==='all'||n(k)).map(k=>
   `<button type="button" role="tab" data-k="${k}" aria-selected="${k===tab}">${k==='all'?'전체':KIND[k]}<span>${n(k)}</span></button>`).join('');
  const list=items.filter(x=>tab==='all'||x.kind===tab);
  md.querySelector('#pg').innerHTML=list.length?list.map(x=>`<button type="button" class="pk" data-c="${h(x.id)}" aria-pressed="${x.id===sel}" title="${h(x.label)}">
   <img loading="lazy" src="${h(x.url)}" alt=""><span class="lb">${h(x.label)}</span>${x.id===cur?`<span class="bd">${el.dataset.imgby==='claude'?'Claude 추천':'지금 그림'}</span>`:''}</button>`).join('')
   :'<div class="zero" style="padding:30px;text-align:center">아직 후보가 없어요. 위에서 찾거나 아래에 주소를 붙여 넣어 보세요.</div>';
  md.querySelector('#pok').disabled=!sel||sel===cur;
  md.querySelectorAll('.pk-tabs button').forEach(b=>b.onclick=()=>{tab=b.dataset.k;draw();});
  md.querySelectorAll('.pk').forEach(b=>{b.onclick=()=>{sel=b.dataset.c;draw();};b.ondblclick=()=>apply(b.dataset.c);});};
 const busy=(f,on)=>f.querySelectorAll('input,button').forEach(x=>x.disabled=on);
 md.querySelector('#pf').onsubmit=async e=>{e.preventDefault();const f=e.target,q=f.querySelector('input').value.trim()||(game+' 게임 플레이');
  busy(f,true);GL.toast('유튜브에서 찾는 중… (10~30초)');
  try{const r=await GL.api('/api/media/youtube',{game,q});items=items.concat(r.items);if(r.items.length)tab='youtube';draw();
   GL.toast(r.items.length?`${r.items.length}장을 더 찾았어요`:'새 그림을 찾지 못했어요');}catch(err){GL.toast(err.message);}busy(f,false);};
 md.querySelector('#pu').onsubmit=async e=>{e.preventDefault();const f=e.target,url=f.querySelector('input').value.trim();if(!url)return;
  busy(f,true);try{const r=await GL.api('/api/media/add',{game,url});if(!r.items.length)throw new Error('그 주소에서 그림을 찾지 못했어요');
   items=items.concat(r.items);sel=r.items[0].id;tab='all';f.querySelector('input').value='';draw();
   md.querySelector('#pg [aria-pressed="true"]')?.scrollIntoView({block:'nearest'});}catch(err){GL.toast(err.message);}busy(f,false);};
 const pn=md.querySelector('#pn');if(pn)pn.onclick=()=>{GL.closeModal();unimg(el);};
 md.querySelector('#pok').onclick=()=>apply(sel);draw();}
GL.ready.then(live=>{if(!live||GL.page.type!=='game')return;
 document.addEventListener('click',e=>{const b=e.target.closest('[data-pick],[data-srcopen],[data-unimg]');if(!b)return;
  const el=b.closest('.cap[data-id]');if(!el)return;e.preventDefault();e.stopPropagation();
  if(b.matches('[data-pick]'))openPicker(el);else if(b.matches('[data-srcopen]'))window.open(el.dataset.srcurl,'_blank','noopener');else unimg(el);});});

/* ---------- 역사 ---------- */
async function openHistory(){const p=GL.page;const kind=p.type==='kw'?'kw':'game';const name=kind==='kw'?p.kw:p.game;let list;
 try{list=(await GL.api(`/api/history?kind=${kind}&name=${encodeURIComponent(name)}`)).items;}catch(e){GL.toast(e.message);return;}
 const body=list.length?`<div class="zero" style="font-size:13px">고치기 전 내용이 시간순으로 남아 있어요. 눌러서 보고, 그때로 되돌릴 수 있어요.</div>
  <div class="hist">${list.map(x=>`<button data-id="${h(x.id)}"><b>${h(x.when)}</b><span>${h(x.why||'')}</span></button>`).join('')}</div><pre id="hv" hidden></pre>`
  :'<div class="zero">아직 바뀐 기록이 없어요. 위키에서 고치거나 Claude가 고치면, 고치기 전 내용이 여기에 남아요.</div>';
 GL.drawer('역사',name,body,`<span class="sp"></span><button class="btn" data-x>닫기</button><button class="btn pri" id="hr" disabled>${ICON('restore')}이 버전으로 되돌리기</button>`);
 let cur=null;dr.querySelectorAll('.hist button').forEach(b=>b.onclick=async()=>{
  try{const r=await GL.api(`/api/history/get?kind=${kind}&name=${encodeURIComponent(name)}&id=${encodeURIComponent(b.dataset.id)}`);
   const pv=dr.querySelector('#hv');pv.textContent=r.text.replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n?/,'').split(/\r?\n/).filter(l=>!/^\s*<!--.*-->\s*$/.test(l)).join('\n').replace(/\n{3,}/g,'\n\n').trim();pv.hidden=false;cur=b.dataset.id;dr.querySelector('#hr').disabled=false;
   dr.querySelectorAll('.hist button').forEach(x=>x.classList.toggle('on',x===b));}catch(e){GL.toast(e.message);}});
 dr.querySelector('#hr').onclick=async()=>{if(!cur||!confirm('이 버전으로 되돌릴까요?\n(지금 내용도 역사에 남아서 다시 돌아올 수 있어요)'))return;
  try{await GL.api('/api/history/restore',{kind,name,id:cur});location.reload();}catch(e){GL.toast(e.message);}};}
document.addEventListener('click',e=>{const a=e.target.closest('[data-act]');if(!a||!GL.live)return;e.preventDefault();
 if(a.dataset.act==='history')openHistory();else if(a.dataset.act==='organize')startOrganize();else if(a.dataset.act==='review')openReview();});

/* ---------- Claude에게 요청 ---------- */
GL.ready.then(live=>{if(!live)return;
 const KEY='gl_chat';let st;try{st=JSON.parse(sessionStorage.getItem(KEY))||{};}catch(e){st={};}
 st.msgs=st.msgs||[];const save=()=>{try{sessionStorage.setItem(KEY,JSON.stringify(st));}catch(e){}};
 const ch=document.createElement('div');ch.id='chat';document.body.append(ch);
 const where=()=>{const p=GL.page;return p.type==='game'?`'${p.game}' 문서`:p.type==='board'?`'${p.game}' 보드 뷰`:p.type==='kw'?`'${p.kw}' 키워드 문서`
  :p.type==='new'?`'${p.name}' (아직 없는 문서)`:(p.title||'위키');};
 ch.innerHTML=`<div class="ch-h">${ICON('auto_awesome')}<div><b>Claude에게 요청</b><br><span id="cw"></span></div>
  <button class="new" title="새 대화">새 대화</button><button class="cl" title="닫기">${ICON('close')}</button></div>
  <div id="msgs"></div><div class="ex" id="ex"></div>
  <div class="ch-in"><textarea id="ci" placeholder="예: 미분류 캡처를 분류해줘"></textarea><button class="btn pri" id="cs" title="보내기">${ICON('send')}</button></div>`;
 const msgs=ch.querySelector('#msgs'),ci=ch.querySelector('#ci'),cs=ch.querySelector('#cs'),ex=ch.querySelector('#ex');
 const examples=()=>({board:['미분류 캡처를 분류해줘','아쉬운 점 중 UI 문제만 골라 알려줘','이 게임의 핵심 재미를 세 줄로 정리해줘'],
  game:['요약 평가 초안을 써줘 (내가 고칠게)','비슷한 게임과의 차이를 써줘','이 문서에 나온 키워드의 정의를 채워줘'],
  kw:['이 키워드의 정의를 써줘','사례를 비교해서 내 기획에 가져갈 점 초안을 써줘','이 키워드에 어울리는 다른 캡처를 찾아줘'],
  new:['이 키워드 문서를 써줘']}[GL.page.type]||['모든 게임의 미분류 캡처를 분류해줘','피격 연출 관련 캡처를 찾아서 키워드로 묶어줘','최근에 본 게임들의 공통점을 알려줘']);
 const draw=()=>{ch.querySelector('#cw').textContent=where()+'를 보고 있어요';
  msgs.innerHTML=st.msgs.map(m=>`<div class="msg ${m.r}">${h(m.t)}${m.s?`<span class="steps">${h(m.s)}</span>`:''}</div>`).join('')
  ||'<div class="msg sys">위키를 보면서 말로 요청하면 Claude가 노트를 고쳐요.<br>예를 누르거나 직접 써 보세요.</div>';
  ex.innerHTML=st.msgs.length?'':examples().map(x=>`<button>${h(x)}</button>`).join('');
  ex.querySelectorAll('button').forEach(b=>b.onclick=()=>{ci.value=b.textContent;ci.focus();});msgs.scrollTop=msgs.scrollHeight;};
 const open=o=>{st.open=o;save();ch.classList.toggle('open',o);if(o){draw();ci.focus();}};
 ch.querySelector('.cl').onclick=()=>open(false);
 ch.querySelector('.new').onclick=()=>{st={msgs:[],open:true};save();draw();};
 document.addEventListener('click',e=>{if(e.target.closest('[data-claude]')){e.preventDefault();open(!ch.classList.contains('open'));}});
 let busy=false;
 async function send(){const text=ci.value.trim();if(!text||busy)return;busy=true;cs.disabled=true;ci.value='';
  st.msgs.push({r:'me',t:text});const ai={r:'ai',t:'',s:'Claude가 보는 중'};st.msgs.push(ai);save();draw();
  const live=msgs.lastElementChild;live.innerHTML='<span class="steps dots">Claude가 보는 중</span>';let changed=false;
  try{const r=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json','X-GL':'1'},
    body:JSON.stringify({message:text,session:st.session,page:GL.page})});
   if(!r.ok)throw new Error('요청 실패 ('+r.status+')');
   const rd=r.body.getReader(),dec=new TextDecoder();let buf='';
   for(;;){const {done,value}=await rd.read();if(done)break;buf+=dec.decode(value,{stream:true});let i;
    while((i=buf.indexOf('\n'))>=0){const line=buf.slice(0,i);buf=buf.slice(i+1);if(!line.trim())continue;const ev=JSON.parse(line);
     if(ev.t==='text')ai.t+=(ai.t?'\n\n':'')+ev.v;else if(ev.t==='tool')ai.s=ev.v;
     else if(ev.t==='done'){if(ev.session)st.session=ev.session;changed=ev.changed;ai.s='';if(ev.error)st.msgs.push({r:'err',t:ev.error});}
     live.innerHTML=h(ai.t)+(ai.s?`<span class="steps dots">${h(ai.s)}</span>`:'');msgs.scrollTop=msgs.scrollHeight;}}
  }catch(e){st.msgs.push({r:'err',t:e.message.includes('fetch')?LOST:e.message});}
  if(!ai.t&&!ai.s)ai.t='(답이 없어요)';ai.s='';
  if(changed)st.msgs.push({r:'sys',t:'바뀐 내용을 위키에 반영했어요. 화면을 새로 고칩니다.'});
  save();draw();busy=false;cs.disabled=false;if(changed)setTimeout(()=>location.reload(),1400);}
 cs.onclick=send;ci.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send();}});
 GL.ask=text=>{open(true);ci.value=text;send();};
 open(!!st.open);
});
})();
