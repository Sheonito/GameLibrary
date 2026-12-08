
(()=>{
'use strict';
const S=window.SITE||{games:{},kws:{},recent:[]};
const pi=document.getElementById('pageinfo');window.PAGE=pi?JSON.parse(pi.textContent):{};
const esc=window.esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const tEl=document.createElement('div');tEl.id='toast';tEl.hidden=true;document.body.appendChild(tEl);let tT;
window.toast=t=>{tEl.textContent=t;tEl.hidden=false;clearTimeout(tT);tT=setTimeout(()=>tEl.hidden=true,2800);};
/* 더 보기 */
document.addEventListener('click',e=>{const dd=document.querySelector('.more .dd');if(!dd)return;const m=e.target.closest('[data-more]');
 if(m){e.preventDefault();dd.hidden=!dd.hidden;}else if(!e.target.closest('.more .dd'))dd.hidden=true;});
/* 최근 목록 */
const ago=window.ago=ms=>{const s=(Date.now()-ms)/1000;if(s<60)return '방금';if(s<3600)return Math.floor(s/60)+'분 전';
 if(s<86400)return Math.floor(s/3600)+'시간 전';const d=Math.floor(s/86400);if(d===1)return '어제';if(d<30)return d+'일 전';
 const t=new Date(ms);return t.getFullYear()+'-'+String(t.getMonth()+1).padStart(2,'0')+'-'+String(t.getDate()).padStart(2,'0');};
const rl=document.getElementById('recent');
if(rl)rl.innerHTML=(S.recent||[]).slice(0,10).map(r=>`<li><a href="${esc(r[1])}" ${r[2]==='kw'?'data-kw':'data-game'}="${esc(r[0])}">${esc(r[0])}</a><span>${ago(r[3])}</span></li>`).join('')
 ||'<li class="zero">아직 없어요</li>';
/* 검색 */
const all=()=>[...Object.entries(S.games).map(([n,g])=>({n,h:g.h,k:'게임'})),...Object.entries(S.kws).map(([n,k])=>({n,h:k.h,k:'키워드'}))];
const q=document.getElementById('q'),sug=document.getElementById('sug');let cur=[],sel=-1;
function showSug(){const raw=q.value.trim(),v=raw.toLowerCase();if(!v){sug.hidden=true;cur=[];return;}
 cur=all().filter(x=>x.n.toLowerCase().includes(v)).sort((a,b)=>(a.n.toLowerCase().startsWith(v)?0:1)-(b.n.toLowerCase().startsWith(v)?0:1)).slice(0,8);
 cur.push({n:`'${raw}' 캡처에서 찾기`,h:'gallery.html#q='+encodeURIComponent(raw),k:'갤러리'});sel=-1;
 sug.innerHTML=cur.map((x,i)=>`<a href="${esc(x.h)}"><span>${esc(x.n)}</span><em>${x.k}</em></a>`).join('');sug.hidden=false;}
if(q){q.addEventListener('input',showSug);q.addEventListener('focus',showSug);
 q.addEventListener('keydown',e=>{if(sug.hidden)return;const a=[...sug.querySelectorAll('a')];
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();sel=(sel+(e.key==='ArrowDown'?1:-1)+a.length)%a.length;a.forEach((x,i)=>x.classList.toggle('on',i===sel));}
  else if(e.key==='Enter'&&!e.isComposing){e.preventDefault();const x=cur[sel>=0?sel:0];if(x)location.href=x.h;}
  else if(e.key==='Escape')sug.hidden=true;});
 document.addEventListener('click',e=>{if(!e.target.closest('.search'))sug.hidden=true;});}
/* 랜덤 문서 */
const rnd=document.getElementById('rnd');
if(rnd)rnd.onclick=()=>{const a=all();if(!a.length){toast('아직 문서가 없어요');return;}location.href=a[Math.floor(Math.random()*a.length)].h;};
/* 말풍선: 게임·키워드·없는 문서·각주 */
const pop=document.getElementById('pop');let hT;
function place(el){const r=el.getBoundingClientRect();pop.hidden=false;const w=pop.offsetWidth,h=pop.offsetHeight;
 let x=Math.min(r.left,innerWidth-w-12),y=r.bottom+8;if(y+h>innerHeight-8)y=r.top-h-8;pop.style.left=Math.max(12,x)+'px';pop.style.top=Math.max(8,y)+'px';}
const def=d=>d?esc(d):'<span class="zero">정의가 아직 없어요. 키워드 문서에서 쓸 수 있어요.</span>';
function card(a){
 if(a.dataset.fn){const f=document.getElementById('fn-'+a.dataset.fn);const k=f?f.dataset.k:'';
  return `<div class="k">[${a.dataset.fn}] 키워드</div><b>${esc(k)}</b><div>${def((S.kws[k]||{}).d)}</div>`;}
 if(a.dataset.kw!==undefined){const x=S.kws[a.dataset.kw];if(!x)return '';
  return `<div class="k">키워드 · 사례 ${x.n}건</div><b>${esc(a.dataset.kw)}</b><div>${def(x.d)}</div>`;}
 if(a.dataset.game!==undefined){const g=S.games[a.dataset.game];if(!g)return '';
  return (g.c?`<img src="${esc(g.c)}" alt="">`:'')+`<div class="k">게임${g.s?' · 점수 '+esc(g.s):''} · 캡처 ${g.n}개</div><b>${esc(a.dataset.game)}</b><div>${esc(g.i||'')}</div>`;}
 if(a.dataset.miss!==undefined)return `<div class="k">아직 없는 문서</div><b class="red">${esc(a.dataset.miss)}</b><div>누르면 Claude에게 쓰기를 요청하거나 직접 쓸 수 있어요.</div>`;
 return '';}
const SEL='a[data-fn],a[data-kw],a[data-game],a[data-miss]';
document.addEventListener('mouseover',e=>{const a=e.target.closest(SEL);if(!a||!pop||a.closest('#sug'))return;const c=card(a);if(!c)return;
 clearTimeout(hT);pop.innerHTML=c;place(a);});
document.addEventListener('mouseout',e=>{if(pop&&e.target.closest(SEL))hT=setTimeout(()=>pop.hidden=true,120);});
/* 각주 이동 · 돌아오기 · 맨 위로 */
function flash(el){el.classList.remove('hl');void el.offsetWidth;el.classList.add('hl');}
document.addEventListener('click',e=>{
 const fn=e.target.closest('a[data-fn]');if(fn){e.preventDefault();if(pop)pop.hidden=true;const el=document.getElementById('fn-'+fn.dataset.fn);
  if(el){el.scrollIntoView({block:'center',behavior:'smooth'});flash(el);}return;}
 const bk=e.target.closest('a[data-back]');if(bk){e.preventDefault();const el=document.getElementById('rfn-'+bk.dataset.back);
  if(el){el.scrollIntoView({block:'center',behavior:'smooth'});flash(el.parentElement);}return;}
 if(e.target.closest('a[data-top]')){e.preventDefault();scrollTo({top:0,behavior:'smooth'});}});
/* 오른쪽 목차: 지금 읽는 문단 */
const links=[...document.querySelectorAll('.rtoc [data-spy]')];
function spy(){if(!links.length)return;const line=innerHeight*.28;let cur=null;
 for(const a of links){const h=document.getElementById(a.dataset.spy);if(h&&h.getBoundingClientRect().top<=line)cur=a;}
 const art=document.querySelector('article');if(art){const r=art.getBoundingClientRect();if(r.top>line||r.bottom<0)cur=null;}
 links.forEach(a=>{a.classList.toggle('on',a===cur);a.classList.remove('par');});
 if(cur&&cur.dataset.parent){const p=links.find(a=>a.dataset.spy===cur.dataset.parent);if(p)p.classList.add('par');}}
addEventListener('scroll',spy,{passive:true});addEventListener('resize',spy);spy();
/* 크게 보기 (사진·영상) */
const lb=document.getElementById('lb');
if(lb){const li=lb.querySelector('img'),lv=lb.querySelector('video');
 document.addEventListener('click',e=>{const i=e.target.closest('img.zoom');if(!i)return;
  if(i.dataset.clip){li.style.display='none';lv.style.display='block';lv.src=i.dataset.clip;lv.play().catch(()=>{});}
  else{lv.style.display='none';li.style.display='block';li.src=i.dataset.full||i.src;}lb.classList.add('open');});
 lv.addEventListener('click',e=>e.stopPropagation());
 lb.addEventListener('click',()=>{lb.classList.remove('open');lv.pause();lv.removeAttribute('src');lv.load();});
 document.addEventListener('keydown',e=>{if(e.key==='Escape'&&lb.classList.contains('open'))lb.click();});}
/* 파일로 열었을 때: Claude·편집 안내 */
document.addEventListener('click',e=>{const c=e.target.closest('[data-claude]');if(!c||(window.GL&&GL.live))return;e.preventDefault();
 toast("Claude 요청과 편집은 바탕 화면의 '게임 도서관 위키'로 열었을 때 쓸 수 있어요.");});
})();
