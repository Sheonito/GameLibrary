"""볼트 → 나무위키 스타일 HTML 위키 '게임 도서관' (vault/_wiki/). 표준 라이브러리만 사용.

파일로 열면 읽기 전용, 게임 도서관 위키(app/webapp.py 서버)로 열면 편집·보드 뷰·Claude 요청·역사가 켜진다.

  python tools/wiki_build.py          # 전체 다시 만들기
review_sync.sync_game()이 끝날 때마다 위키 전체를 다시 만든다 (게임 수십 개까지는 1초 안팎).

페이지
  index.html              대문 = 최근 게임
  <게임>.html             게임 문서 (개요 · 요약 평가 · 훅 · 핵심 재미 · 차별점 · 장점 · 아쉬운 점 · 비슷한 게임 · 다른 게임과의 차이)
  키워드_<이름>.html      키워드 문서 (정의 · 게임별 사례 · 내 기획에 가져갈 점 · 관련 키워드)
  keywords.html / gallery.html / graph.html / board.html / new.html(아직 없는 문서)
  wiki.css · wiki.js · app.js · site.js(문서 목록·최근 목록·말풍선 데이터) · ms.woff2(아이콘 글꼴)
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

try:
    from . import review_sync as rs
    from . import wiki_font
except ImportError:  # python tools/wiki_build.py 로 실행할 때
    import review_sync as rs  # type: ignore[no-redef]
    import wiki_font  # type: ignore[no-redef]

WIKI = "_wiki"
SITE = "게임 도서관"
SEC_COLORS = {"미분류": "#9aa0a6", "훅": "#f29c38", "핵심 재미": "#00a495", "차별점": "#8e6cd8", "장점": "#3b82f6",
              "아쉬운 점": "#e5534b"}
SECTION_TEXT = {
    "훅": "처음 몇 분 안에 계속하고 싶게 만든 장면",
    "핵심 재미": "계속 하게 만드는 반복의 재미",
    "차별점": "비슷한 게임과 다른 점",
    "장점": "잘 만든 부분",
    "아쉬운 점": "고치면 좋을 부분",
    rs.UNSORTED: "아직 분류하지 않은 캡처. 보드 뷰에서 [분류]를 누르면 Claude가 나눕니다.",
}
# Material Symbols Rounded (채움). 글꼴 파일에는 이 아이콘들만 들어 있다 (tools/wiki_font.py).
MS = {"logo": "sports_esports", "recentgame": "videogame_asset", "gallery": "photo_library", "graph": "hub",
      "more": "expand_more", "board": "view_kanban", "keyword": "sell", "inbox": "inbox", "random": "casino",
      "search": "search", "claude": "auto_awesome", "edit": "edit", "history": "history", "recent": "history",
      "note": "sticky_note_2", "back": "link", "close": "close", "send": "send", "delete": "delete",
      "play": "play_arrow", "open": "open_in_new", "restore": "restore", "add": "add", "up": "arrow_upward",
      "zoomin": "zoom_in", "zoomout": "zoom_out", "fit": "fit_screen"}


def ic(name: str) -> str:
    return f'<span class="ms" aria-hidden="true">{MS[name]}</span>'


# ======================================================================== CSS

CSS = r"""
@font-face{font-family:"Material Symbols Rounded";font-style:normal;font-weight:500;font-display:block;src:url(ms.woff2) format("woff2")}
:root{--bg:#eef1f0;--paper:#fff;--text:#2f3437;--dim:#6f777b;--line:#d5dbd9;--soft:#f4f6f5;--link:#0275d8;--red:#e00000;
--brand:#00a495;--brand-ink:#fff;--concept:#d0459a;--shadow:rgba(20,30,28,.14);--chip:#e8f6f4;--chip-ink:#00897c;--chip-line:#b5e3dd;
--f-body:"Pretendard","Noto Sans KR","Malgun Gothic","Apple SD Gothic Neo",sans-serif}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#121615;--paper:#1b201f;--text:#dfe5e3;--dim:#97a19d;
--line:#323a37;--soft:#222826;--link:#4fb0ff;--red:#ff6b6b;--brand:#14937f;--brand-ink:#f2fffc;--concept:#e27ab8;--shadow:rgba(0,0,0,.45);
--chip:#1f302d;--chip-ink:#7fd3c8;--chip-line:#2f4a46;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#121615;--paper:#1b201f;--text:#dfe5e3;--dim:#97a19d;--line:#323a37;--soft:#222826;--link:#4fb0ff;
--red:#ff6b6b;--brand:#14937f;--brand-ink:#f2fffc;--concept:#e27ab8;--shadow:rgba(0,0,0,.45);--chip:#1f302d;--chip-ink:#7fd3c8;
--chip-line:#2f4a46;color-scheme:dark}
*{box-sizing:border-box}
html{scroll-padding-top:70px}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.7 var(--f-body)}
a{color:var(--link);text-decoration:none;cursor:pointer}a:hover{text-decoration:underline}
button{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--link);outline-offset:2px}
[hidden]{display:none!important}
.ms{font-family:"Material Symbols Rounded";font-weight:normal;font-style:normal;font-size:1.3em;line-height:1;letter-spacing:normal;
text-transform:none;white-space:nowrap;direction:ltr;font-feature-settings:"liga";-webkit-font-feature-settings:"liga";
width:1.25em;overflow:hidden;display:inline-block;vertical-align:-.27em;flex:0 0 auto;user-select:none}
.zero{color:var(--dim)}
.red,a.new{color:var(--red)}
/* ---------- 상단 바 ---------- */
.hdr{position:sticky;top:0;z-index:20;display:flex;align-items:center;gap:6px;background:var(--brand);color:var(--brand-ink);
height:56px;padding:0 16px;box-shadow:0 1px 3px rgba(0,0,0,.18)}
.hdr .logo{display:flex;align-items:center;gap:8px;white-space:nowrap;font-weight:800;font-size:21px;letter-spacing:-.4px;
margin-right:12px;color:var(--brand-ink)}
.hdr .logo .ms{font-size:1.35em}
.hdr .logo:hover{text-decoration:none}
.hdr nav{display:flex;gap:2px;min-width:0}
.hdr nav a{display:flex;align-items:center;gap:6px;white-space:nowrap;color:var(--brand-ink);font-size:17px;font-weight:700;
padding:7px 11px;border-radius:6px}
.hdr nav a:hover{background:rgba(255,255,255,.16);text-decoration:none}
.hdr nav a.on{background:rgba(255,255,255,.2)}
.more{position:relative;display:flex}
.more .dd{position:absolute;top:100%;left:0;margin-top:6px;background:var(--paper);border:1px solid var(--line);border-radius:8px;
box-shadow:0 8px 24px var(--shadow);padding:6px;z-index:30;display:flex;flex-direction:column;min-width:170px}
.hdr nav .dd a{color:var(--text);font-size:15px;font-weight:500}
.hdr nav .dd a:hover{background:var(--soft)}
.hdr .sp{flex:1}
.iconbtn{display:inline-flex;align-items:center;justify-content:center;width:36px;height:36px;border-radius:8px;border:0;
background:rgba(255,255,255,.12);color:var(--brand-ink);cursor:pointer;flex:0 0 auto}
.iconbtn:hover{background:rgba(255,255,255,.26)}
.search{position:relative;display:flex;align-items:center;gap:6px;border-radius:8px;padding:5px 10px;background:var(--paper);
color:var(--text);min-width:0}
.search input{border:0;background:transparent;font:inherit;font-size:14px;width:170px;min-width:0;color:inherit;outline:0}
#sug{position:absolute;top:100%;right:0;margin-top:6px;width:300px;max-width:calc(100vw - 24px);background:var(--paper);
border:1px solid var(--line);border-radius:8px;box-shadow:0 8px 24px var(--shadow);padding:4px;display:flex;flex-direction:column;z-index:30}
#sug a{display:flex;justify-content:space-between;gap:8px;padding:6px 9px;border-radius:6px;color:var(--text)}
#sug a:hover,#sug a.on{background:var(--soft);text-decoration:none}
#sug em{font-style:normal;color:var(--dim);font-size:12px;white-space:nowrap}
@media(max-width:1020px){.hdr nav a .t{display:none}.hdr nav a{padding:7px 9px}}
@media(max-width:640px){.hdr .logo .t{display:none}.search input{width:80px}.hdr{padding:0 10px}}
/* ---------- 틀 ---------- */
.body{display:grid;grid-template-columns:minmax(0,1fr) 260px;gap:14px;max-width:1320px;margin:0 auto;padding:14px 16px 64px}
.body.wide{grid-template-columns:minmax(0,1fr);max-width:none}
/* 보드 뷰: 게임 문서와 같은 틀 너비. 오른쪽 칸이 없는 대신 제목 줄만 그만큼 비워서 메뉴 상자가 문서와 같은 자리에 온다 */
.body.board{grid-template-columns:minmax(0,1fr)}
@media(min-width:901px){.body.board .dhead{margin-right:274px}}
@media(max-width:900px){.body{grid-template-columns:1fr}}
.paper{background:var(--paper);border:1px solid var(--line);border-radius:8px;padding:22px 26px 34px;min-width:0}
@media(max-width:640px){.paper{padding:16px 14px 26px}.body{padding:10px 8px 40px}}
.dhead{display:flex;flex-wrap:wrap;align-items:flex-start;gap:10px}
.dhead h1{margin:0;font-size:2em;line-height:1.3;flex:1 1 auto;word-break:keep-all}
.acts{display:flex;gap:1px;background:var(--line);border:1px solid var(--line);border-radius:6px;overflow:hidden}
.acts>*{display:flex;align-items:center;gap:5px;border:0;background:var(--paper);padding:5px 11px;font-size:13.5px;cursor:pointer;
white-space:nowrap;color:var(--text)}
.acts>*:hover{background:var(--soft);text-decoration:none}
.acts>.on,.acts>.on:hover{background:var(--chip);color:var(--brand);font-weight:700}
.meta{color:var(--dim);font-size:12.5px}
.cats{border:1px solid var(--line);padding:5px 10px;margin:12px 0 14px;font-size:14px;border-radius:4px}
.cats b{margin-right:6px}.cats .c+.c::before{content:" | ";color:var(--dim)}
.infobox{float:right;width:300px;margin:0 0 14px 20px;border:2px solid var(--brand);border-collapse:collapse;background:var(--paper);font-size:14px}
.infobox td,.infobox th{border:1px solid var(--line);padding:5px 9px}
.infobox .h{background:var(--brand);color:var(--brand-ink);font-size:1.15em;text-align:center}
.infobox .l{background:var(--brand);color:var(--brand-ink);font-weight:700;width:76px;text-align:center;white-space:nowrap}
.infobox img{width:100%;display:block;cursor:zoom-in}
.infobox .score{font-size:1.45em;font-weight:800;color:var(--brand)}
.infobox .ed{font-size:12px;font-weight:400;white-space:nowrap}
.iedit{display:flex;flex-direction:column;gap:6px;border:1px solid var(--brand);border-radius:8px;padding:8px;background:var(--paper)}
.iedit input{width:100%;box-sizing:border-box;border:1px solid var(--line);border-radius:6px;padding:5px 8px;font:inherit;font-size:14px;color:var(--text);background:var(--paper)}
.iedit input[type=number]{width:80px}.iedit .r{display:flex;gap:6px;align-items:center;justify-content:flex-end}.iedit .r:first-child{justify-content:flex-start}
.iedit .hint{font-size:12px;color:var(--dim)}.iedit .btn{padding:4px 10px;font-size:13px}
.acts>[disabled]{cursor:default;color:var(--dim)}
@media(max-width:760px){.infobox{float:none;width:100%;margin:0 0 14px}}
.toc{display:inline-block;border:1px solid var(--line);padding:8px 18px 10px 12px;margin:2px 0 10px;min-width:230px;font-size:14.5px}
.toc .t{font-weight:700}.toc ol{list-style:none;margin:0;padding:0}.toc li{margin:1px 0}.toc li.sub{padding-left:22px}
.toc .n{color:var(--link);margin-right:5px}
h3.s{display:flex;align-items:center;gap:8px;font-size:1.55em;margin:26px 0 10px;padding-bottom:4px;border-bottom:1px solid var(--line);
line-height:1.35;clear:none}
h3.s .n,h4.s .n{color:var(--link)}
h3.s .cnt{font-size:.5em;color:var(--dim);font-weight:400}
h3.s .ed,h4.s .ed{margin-left:auto;font-size:13px;font-weight:400}
h4.s{font-size:1.2em;margin:18px 0 6px;padding-bottom:3px;border-bottom:1px solid var(--line);display:flex;gap:6px;align-items:center}
p{margin:0 0 10px;word-break:keep-all}
sup.fn{line-height:0}sup.fn a{font-size:.78em;margin-left:1px}
.why{color:var(--dim);font-size:12.5px;margin:-2px 0 8px}
.notice{border:1px solid var(--line);border-left:4px solid var(--brand);border-radius:4px;padding:9px 12px;margin:6px 0 10px;
background:var(--soft);font-size:14px}
.notice.empty{color:var(--dim);border-left-color:var(--line)}
/* 캡처 */
.caps{display:flex;flex-direction:column;gap:10px}
.cap{display:flex;gap:14px;border:1px solid var(--line);border-radius:6px;padding:9px;background:var(--paper);scroll-margin-top:70px}
.cap .im{position:relative;width:240px;max-width:42%;flex:0 0 auto;align-self:flex-start}
.cap img{width:100%;aspect-ratio:16/9;object-fit:cover;display:block;border-radius:3px;cursor:zoom-in;background:#111}
.cap .im .p{position:absolute;right:6px;bottom:6px;background:rgba(0,0,0,.7);color:#fff;border-radius:4px;padding:0 6px;font-size:12px;pointer-events:none}
.cap .tx{min-width:0;flex:1}
.cap .cm{font-size:15px;white-space:pre-wrap;word-break:keep-all}
.cap .tg{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;font-size:12.5px}
.cap .tg a,.cap .tg span{border:1px solid var(--line);border-radius:10px;padding:0 8px}
.cap .tg .sec{border:0;color:#fff;font-weight:700}
.cap .when{font-size:12px;color:var(--dim);margin-top:4px;display:flex;gap:8px;align-items:center}
.lnk{border:0;background:none;color:var(--link);padding:0;cursor:pointer;font-size:12px}
@media(max-width:600px){.cap{flex-direction:column}.cap .im{width:100%;max-width:100%}}
/* 블록 (서버로 열었을 때) */
.cap{position:relative}
body.live .caps[data-sec] .cap{padding-left:30px}
.cap .hd{position:absolute;left:6px;top:10px;width:16px;height:21px;border:0;border-radius:4px;padding:0;cursor:grab;opacity:.3;
 background:radial-gradient(circle,var(--dim) 1.5px,transparent 1.9px) 0 0/8px 7px repeat;transition:opacity .12s}
.cap:hover .hd,.cap .hd:focus-visible{opacity:1}
.cap .hd:hover{outline:4px solid var(--soft);background-color:var(--soft)}
.cap .hd:active{cursor:grabbing}
.caps[data-sec] .cap:hover{border-color:var(--brand)}
.cap.dragging{opacity:.35;border-style:dashed}
.cap.flash{animation:capflash 1.2s ease-out}
@keyframes capflash{from{box-shadow:0 0 0 3px var(--brand)}to{box-shadow:0 0 0 0 transparent}}
@media(prefers-reduced-motion:reduce){.cap.flash{animation:none}}
.caps.over{outline:2px dashed var(--brand);outline-offset:4px;border-radius:6px}
.dropline{height:3px;background:var(--brand);border-radius:2px;position:relative;margin:-6px 0}
.dropline::before{content:"";position:absolute;left:-5px;top:-4px;width:11px;height:11px;border-radius:50%;background:var(--brand)}
a.drop{outline:2px dashed var(--brand);background:var(--soft);font-weight:700}
.cap.memo{border-style:dashed}
.cap.memo .cm{font-size:15px}
.cap .cm textarea{width:100%;min-height:64px;font:inherit;font-size:15px;border:1px solid var(--brand);border-radius:4px;padding:6px 8px;
 background:var(--paper);color:var(--text);box-shadow:0 0 0 3px var(--soft);resize:vertical}
.cap .ehint{font-size:12px;color:var(--dim);margin-top:2px}
.bmenu{position:fixed;z-index:80;min-width:200px;background:var(--paper);border:1px solid var(--line);border-radius:8px;
 box-shadow:0 10px 30px rgba(0,0,0,.22);padding:5px;font-size:14px}
.bmenu button{display:flex;align-items:center;gap:8px;width:100%;text-align:left;border:0;background:none;color:var(--text);
 padding:7px 10px;border-radius:5px;font:inherit;cursor:pointer}
.bmenu button:hover,.bmenu button:focus-visible,.bmenu button.open{background:var(--soft);outline:none}
.bmenu button[disabled]{opacity:.45;cursor:default;background:none}
.bmenu .k{margin-left:auto;color:var(--dim);font-size:12px}
.bmenu .dot{width:9px;height:9px;border-radius:50%;flex:none}
.bmenu .sep{height:1px;background:var(--line);margin:4px 2px}
.bmenu .danger{color:#e5534b}
#utoast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:90;background:#1d2725;color:#fff;border-radius:7px;
 padding:9px 10px 9px 16px;font-size:14px;display:flex;gap:12px;align-items:center;box-shadow:0 8px 24px rgba(0,0,0,.25);max-width:calc(100vw - 32px)}
#utoast button{border:0;background:none;color:#7fe3d6;font:inherit;font-weight:700;cursor:pointer;padding:2px 6px}
/* 플레이 후 리뷰 */
.rvbar{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;border:1px solid var(--line);border-radius:8px;padding:8px 12px;margin:10px 0 4px;
background:var(--paper);font-size:14px}
.rvbar .sp{flex:1}.rvbar a{white-space:nowrap}
.rvbar.empty{background:var(--soft);border-style:dashed}.rvbar.empty span{flex:1 1 300px}
.rvbar .pst{border-radius:10px;padding:1px 10px;font-weight:700;font-size:13px;background:var(--chip);color:var(--chip-ink)}
.rvbar .pst.stop{background:#fdecea;color:#c0392b}.rvbar .pst.ing{background:#fff3e0;color:#b25e00}
.rvbar .rsc b{font-size:1.25em;color:var(--brand)}
.rvprog{display:flex;align-items:center;gap:8px;border:1px solid var(--brand);border-radius:8px;padding:8px 12px;margin:6px 0;background:var(--chip);
color:var(--chip-ink);font-size:14px;font-weight:700}
.rvprog[hidden]{display:none}
.rvprog .zero{font-weight:400}
.spin{width:14px;height:14px;border-radius:50%;border:2px solid currentColor;border-right-color:transparent;animation:spin .8s linear infinite;flex:none}
@keyframes spin{to{transform:rotate(360deg)}}
@media(prefers-reduced-motion:reduce){.spin{animation:none}}
.rvorig{border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.rvorig .m{display:flex;gap:10px;font-size:13px;margin-bottom:6px}.rvorig .t{white-space:pre-wrap;font-size:15px;line-height:1.65}
.cap .im .src{position:absolute;left:6px;bottom:6px;max-width:calc(100% - 12px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
background:rgba(0,0,0,.68);color:#fff;border-radius:4px;padding:1px 7px;font-size:11.5px;pointer-events:none}
.cap .im .ia{position:absolute;right:6px;top:6px;display:flex;gap:4px;opacity:0;transition:opacity .12s}
.cap .im .ia[hidden]{display:none}
.cap .im:hover .ia,.cap .im:focus-within .ia{opacity:1}
.cap .im .ia button{border:0;border-radius:5px;background:rgba(0,0,0,.72);color:#fff;font:inherit;font-size:12px;padding:3px 8px;cursor:pointer}
.cap .im .ia button:hover{background:var(--brand)}
@media(hover:none){.cap .im .ia{opacity:1}}
.cap .im.add{display:flex}.cap .im.add[hidden]{display:none}
.cap .im.add button{width:100%;aspect-ratio:16/9;border:1.5px dashed var(--line);border-radius:4px;background:var(--soft);
color:var(--dim);font:inherit;font-size:13.5px;cursor:pointer}
.cap .im.add button:hover{border-color:var(--brand);color:var(--brand)}
details.orig{font-size:12.5px;margin-top:4px}
details.orig summary{cursor:pointer;color:var(--link);width:max-content;list-style:none}
details.orig summary::-webkit-details-marker{display:none}
details.orig summary::before{content:"❝ "}
details.orig blockquote{margin:4px 0 0;padding:6px 10px;border-left:3px solid var(--line);background:var(--soft);color:var(--dim);white-space:pre-wrap;font-size:13.5px}
#mdim{position:fixed;inset:0;background:rgba(0,0,0,.4);z-index:60;display:none}#mdim.open{display:block}
#modal{position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:61;width:min(680px,calc(100vw - 24px));max-height:calc(100vh - 40px);
background:var(--paper);border-radius:12px;box-shadow:0 20px 60px rgba(0,0,0,.35);display:none;flex-direction:column}
#modal.open{display:flex}#modal.pkm{width:min(980px,calc(100vw - 24px))}
.md-h{display:flex;align-items:center;gap:10px;padding:14px 18px;border-bottom:1px solid var(--line)}
.md-h b{font-size:16px;white-space:nowrap}.md-h .zero{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.md-h .x{margin-left:auto;border:0;background:none;cursor:pointer;color:var(--dim);line-height:1;padding:4px}
.md{padding:16px 18px;overflow:auto;flex:1;display:flex;flex-direction:column;gap:12px}
.md-f{display:flex;align-items:center;gap:8px;padding:12px 18px;border-top:1px solid var(--line)}.md-f .sp{flex:1}
.md .l{font-size:13px;font-weight:700;color:var(--dim)}.md .hint{font-size:12.5px;color:var(--dim);margin-top:-6px}
.rvf{display:flex;flex-direction:column;gap:12px}
.ngin{border:1px solid var(--line);border-radius:7px;padding:8px 11px;font:inherit;font-size:15px;background:var(--paper);color:var(--text)}
.rvf .rrow{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.rvf .seg button[aria-pressed="true"]{background:var(--chip);color:var(--brand);font-weight:700}
.rvf input[type=number]{width:80px;border:1px solid var(--line);border-radius:6px;padding:6px 8px;font:inherit;background:var(--paper);color:var(--text)}
.rvf textarea{width:100%;min-height:260px;border:1px solid var(--line);border-radius:8px;padding:12px 14px;font:inherit;font-size:15px;line-height:1.65;
background:var(--paper);color:var(--text);resize:vertical}
.rvf textarea:focus{outline:none;border-color:var(--brand);box-shadow:0 0 0 3px var(--chip)}
.srcs{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:8px}
.srcs label{display:flex;gap:8px;align-items:flex-start;border:1px solid var(--line);border-radius:8px;padding:8px 10px;cursor:pointer;font-size:14px}
.srcs label:has(input:checked){border-color:var(--brand);background:var(--chip)}
.srcs input{margin-top:3px;accent-color:var(--brand)}.srcs span{display:flex;flex-direction:column}.srcs small{color:var(--dim);font-size:12px}
.pk-top{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between}
.pk-tabs{display:flex;flex-wrap:wrap;gap:4px}
.pk-tabs button{border:1px solid var(--line);background:var(--paper);color:var(--text);border-radius:16px;padding:4px 12px;font:inherit;font-size:13.5px;cursor:pointer}
.pk-tabs button span{margin-left:5px;color:var(--dim);font-size:12px}
.pk-tabs button[aria-selected="true"]{background:var(--brand);border-color:var(--brand);color:#fff;font-weight:700}
.pk-tabs button[aria-selected="true"] span{color:#fff}
.md>*{flex-shrink:0}
.pk-find,.pk-url{display:flex;gap:6px;flex:1 1 260px;max-width:420px}.pk-url{flex:none;max-width:none}
.pk-find input,.pk-url input{flex:1;min-width:0;border:1px solid var(--line);border-radius:7px;padding:6px 10px;font:inherit;font-size:14px;background:var(--paper);color:var(--text)}
.pk-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px;min-height:120px}
.pk{position:relative;border:2px solid transparent;border-radius:8px;padding:0;background:var(--soft);cursor:pointer;overflow:hidden;text-align:left;color:var(--text);font:inherit}
.pk img{width:100%;aspect-ratio:16/9;object-fit:cover;display:block;background:#111}
.pk .lb{display:block;padding:4px 7px;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pk .bd{position:absolute;left:6px;top:6px;background:var(--brand);color:#fff;border-radius:4px;padding:1px 7px;font-size:11.5px;font-weight:700}
.pk:hover{border-color:var(--chip-line)}.pk[aria-pressed="true"]{border-color:var(--brand);box-shadow:0 0 0 2px var(--chip)}
.pk[aria-pressed="true"]::after{content:"✓";position:absolute;right:6px;top:6px;width:22px;height:22px;border-radius:50%;background:var(--brand);color:#fff;
display:grid;place-items:center;font-size:13px;font-weight:800}
.card.memo .cv{display:none}
.tblwrap{overflow-x:auto}
table.sim{width:100%;border-collapse:collapse;border:2px solid var(--brand);font-size:14px}
table.sim th{background:var(--brand);color:var(--brand-ink);padding:6px 9px;text-align:left;white-space:nowrap}
table.sim td{border:1px solid var(--line);padding:6px 9px;vertical-align:top}
.lvl{white-space:nowrap}.lvl i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:2px;background:var(--line)}
.lvl i.on{background:var(--brand)}
.fns{border-top:1px solid var(--line);margin-top:28px;padding-top:8px;font-size:13.5px;clear:both}
.fns .t{display:flex;align-items:center;gap:6px;font-weight:700;margin-bottom:4px}
.fns div.f{padding:3px 0;scroll-margin-top:80px}
.fns .kw{font-weight:700}
.hl{animation:hl 1.6s ease}@keyframes hl{0%{background:color-mix(in srgb,var(--link) 28%,transparent)}100%{background:transparent}}
.back{border:1px solid var(--line);border-radius:4px;padding:7px 11px;margin-top:14px;font-size:13.5px;display:flex;flex-wrap:wrap;
gap:4px 8px;align-items:center;clear:both}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chips a{border:1px solid var(--chip-line);background:var(--chip);color:var(--chip-ink);border-radius:12px;padding:1px 10px;font-size:13.5px}
.chips a span{color:var(--dim);font-size:12px;margin-left:4px}
/* 오른쪽 */
.side{display:flex;flex-direction:column;gap:12px;min-width:0}
.box{background:var(--paper);border:1px solid var(--line);border-radius:8px;padding:12px 14px;font-size:13.5px}
.box h5{margin:0 0 6px;font-size:15px;display:flex;align-items:center;gap:6px}
.box ol{margin:0;padding-left:0;list-style:none}.box li{display:flex;justify-content:space-between;gap:8px;padding:2px 0}
.box li a{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.box li span{color:var(--dim);font-size:12px;white-space:nowrap}
.rtoc{position:sticky;top:68px;display:flex;flex-direction:column;font-size:14px;max-height:calc(100vh - 84px);overflow:auto}
.rtoc a{display:block;color:var(--link);padding:3px 8px 3px 10px;border-left:3px solid transparent;border-radius:0 4px 4px 0;line-height:1.45}
.rtoc a:hover{background:var(--soft);text-decoration:none}
.rtoc a .n{margin-right:5px}
.rtoc a.sub{padding-left:26px;font-size:13px}
.rtoc a.on{color:var(--text);font-weight:700;border-left-color:var(--brand);background:color-mix(in srgb,var(--brand) 10%,transparent)}
.rtoc a.par{color:var(--text);font-weight:700}
.rtoc a.top{margin-top:6px;border-top:1px solid var(--line);padding-top:7px;color:var(--dim);border-left:0}
@media(max-width:900px){.rtoc{display:none}}
/* 말풍선 · 알림 · 크게 보기 */
#pop{position:fixed;z-index:40;background:var(--paper);border:1px solid var(--line);border-radius:8px;box-shadow:0 8px 26px var(--shadow);
width:300px;max-width:calc(100vw - 24px);padding:9px 12px;font-size:13.5px;line-height:1.55;pointer-events:none}
#pop .k{font-size:11.5px;color:var(--dim)}
#pop img{width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:5px;margin-bottom:6px;display:block}
#toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:var(--text);color:var(--paper);padding:9px 16px;
border-radius:8px;font-size:14px;z-index:60;max-width:calc(100vw - 32px)}
#lb{position:fixed;inset:0;background:rgba(0,0,0,.86);display:none;align-items:center;justify-content:center;z-index:50;cursor:zoom-out}
#lb.open{display:flex}#lb img,#lb video{max-width:96vw;max-height:94vh}#lb video{display:none;cursor:default}
/* 대문 · 키워드 목록 */
.welcome{border:2px solid var(--brand);border-radius:8px;padding:16px 18px;margin:14px 0 6px;text-align:center}
.welcome b{font-size:1.35em}.welcome b span{color:var(--brand)}
.ggrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:12px}
/* 게임 카드 (대문 · 갤러리): 최근 캡처 3장 콜라주 + 이름·점수·장르·분류 막대 */
.gks{gap:16px;margin-top:12px}
.gk{position:relative;border:1px solid var(--line);border-radius:8px;background:var(--paper);overflow:hidden;transition:border-color .15s,opacity .16s,transform .16s}
.gk:hover,.gk:focus-within{border-color:var(--brand)}
.gk.gone{opacity:0;transform:scale(.96)}
.gk .gl{display:block;color:var(--text)}.gk .gl:hover{text-decoration:none}.gk .gl:focus-visible{outline:2px solid var(--brand);outline-offset:-2px}
.gk .clg{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);grid-template-rows:minmax(0,1fr) minmax(0,1fr);gap:2px;aspect-ratio:16/10;background:var(--paper)}
.gk .clg.one{grid-template-columns:minmax(0,1fr)}
.gk .clg .i{position:relative;background:#1d2422;min-height:0;min-width:0;overflow:hidden}
.gk .clg .i:first-child{grid-row:1/3}
.gk .clg img{width:100%;height:100%;object-fit:cover;display:block}
.gk .clg .tag{position:absolute;left:8px;bottom:8px;font-size:11.5px;background:rgba(0,0,0,.55);color:#fff;border-radius:4px;padding:1px 6px}
.gk .more{position:absolute;top:8px;right:8px;width:30px;height:30px;border-radius:7px;border:0;background:rgba(255,255,255,.94);color:#2f3437;
font-size:18px;line-height:1;cursor:pointer;opacity:0;transition:opacity .12s;display:grid;place-items:center;box-shadow:0 1px 3px rgba(0,0,0,.25)}
.gk:hover .more,.gk:focus-within .more{opacity:1}
@media (hover:none){.gk .more{opacity:1}}
.gk .cb{padding:10px 12px 12px;display:flex;flex-direction:column;gap:3px}
.gk .t{display:flex;align-items:baseline;gap:8px}
.gk .t b{font-size:15px;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.gk .sc{font-weight:800;color:var(--brand);font-variant-numeric:tabular-nums}.gk .sc.no{color:var(--dim);font-weight:400;font-size:12.5px}
.gk .g{font-size:13px;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.gk .dist{display:flex;height:4px;border-radius:2px;overflow:hidden;background:var(--soft);margin-top:6px}
.gk .dist i{display:block;height:100%}
.gk .c{display:flex;justify-content:space-between;gap:8px;font-size:12.5px;color:var(--dim);font-variant-numeric:tabular-nums}
.gk .c .ib{color:#e5534b;font-weight:700}
.g-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 14px}.g-head h1{margin:0;font-size:2em;line-height:1.3}
.g-head .meta{flex:1 1 auto}
.g-tools{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:14px 0 12px}
.g-tools input{flex:1 1 220px;min-width:0;border:1px solid var(--line);border-radius:8px;padding:7px 11px;font:inherit;font-size:14px;background:var(--paper);color:var(--text)}
.g-tools select{border:1px solid var(--line);border-radius:8px;padding:7px 10px;font:inherit;font-size:14px;background:var(--paper);color:var(--text)}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}
.seg button{border:0;background:var(--paper);color:var(--text);padding:6px 12px;font:inherit;font-size:13.5px;cursor:pointer}
.seg button+button{border-left:1px solid var(--line)}
.seg button[aria-pressed="true"]{background:var(--chip);color:var(--brand);font-weight:700}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 12px}
.gc{display:flex;flex-direction:column;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:var(--paper);color:var(--text)}
.gc:hover{text-decoration:none;border-color:var(--brand);box-shadow:0 6px 18px var(--shadow)}
.gc .cv{aspect-ratio:16/9;background:#1d2422 center/cover no-repeat;position:relative}
.gc .cv .sc{position:absolute;right:8px;top:8px;background:var(--brand);color:var(--brand-ink);border-radius:8px;padding:0 9px;font-weight:800}
.gc .cv .ib{position:absolute;left:8px;top:8px;background:#e5534b;color:#fff;border-radius:8px;padding:0 8px;font-size:12px;font-weight:700}
.gc .cb{padding:9px 12px 11px;display:flex;flex-direction:column;gap:2px}
.gc .cb b{font-size:16px}.gc .cb span{font-size:12.5px;color:var(--dim)}
.kgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px}
.kc{display:flex;flex-direction:column;gap:3px;border:1px solid var(--line);border-top:4px solid var(--concept);border-radius:6px;
padding:10px 12px;background:var(--paper);color:var(--text)}
.kc:hover{text-decoration:none;border-color:var(--concept)}
.kc b{font-size:16px;color:var(--link)}.kc span{font-size:13px}.kc .m{color:var(--dim);font-size:12px}
/* 버튼 · 편집 */
.btn{border:1px solid var(--line);background:var(--paper);color:var(--text);border-radius:7px;padding:6px 14px;font:inherit;font-size:14px;
cursor:pointer;display:inline-flex;align-items:center;gap:6px;text-decoration:none!important;line-height:1.4}
.btn:hover{border-color:var(--brand)}.btn:disabled{opacity:.55;cursor:default}
.btn.pri{background:var(--brand);border-color:var(--brand);color:#fff;font-weight:700}
.btn.danger{color:#d0453a}
.edbox{border:1px solid var(--brand);border-radius:8px;padding:10px;margin:8px 0 12px;background:var(--paper);clear:both}.edbox .btn{white-space:nowrap}
.edbox textarea,.dr textarea{width:100%;min-height:130px;border:1px solid var(--line);border-radius:6px;padding:9px 10px;font:inherit;
font-size:15px;background:var(--paper);color:var(--text);resize:vertical}
.edbox .row{display:flex;gap:8px;justify-content:flex-end;margin-top:8px;align-items:center}
.edbox input[type=number],.dr input[type=number]{width:90px;border:1px solid var(--line);border-radius:6px;padding:6px 8px;font:inherit;
background:var(--paper);color:var(--text)}
.edbox .hint{margin-right:auto;font-size:12.5px;color:var(--dim)}
/* 오른쪽 패널 (캡처 편집 · 문서 편집 · 역사) */
#drawer{position:fixed;top:0;right:0;bottom:0;width:min(560px,100vw);background:var(--paper);z-index:45;display:flex;flex-direction:column;
box-shadow:-10px 0 30px rgba(0,0,0,.2);transform:translateX(105%);transition:transform .18s ease}
#drawer.open{transform:none}
#dim{position:fixed;inset:0;background:rgba(0,0,0,.25);z-index:44;display:none}#dim.open{display:block}
.dr-h{display:flex;align-items:center;gap:10px;padding:14px 18px;border-bottom:1px solid var(--line)}
.dr-h b{font-size:16px}.dr-h .zero{font-size:13px}
.dr-h .x{margin-left:auto;border:0;background:none;cursor:pointer;color:var(--dim);line-height:1;padding:4px}
.dr{padding:16px 18px;overflow:auto;flex:1;display:flex;flex-direction:column;gap:14px}
.dr img,.dr video{width:100%;border-radius:8px;display:block;background:#000}
.dr label.l{font-size:13px;font-weight:700;color:var(--dim);margin-bottom:-8px}
.dr .hint{font-size:12.5px;color:var(--dim);margin-top:-8px}
.seg{display:flex;flex-wrap:wrap;gap:6px}
.seg button{border:1px solid var(--line);background:var(--paper);color:var(--text);border-radius:16px;padding:4px 12px;font:inherit;
font-size:13.5px;cursor:pointer;display:flex;align-items:center;gap:6px}
.seg button i{width:8px;height:8px;border-radius:50%;display:inline-block}
.seg button.on{border-color:var(--brand);background:var(--chip);font-weight:700}
.cin{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.cin .c{background:var(--chip);color:var(--chip-ink);border:1px solid var(--chip-line);border-radius:12px;padding:2px 6px 2px 10px;font-size:13px}
.cin .c button{border:0;background:none;color:inherit;cursor:pointer;font-size:14px;padding:0 2px}
.cin input{flex:1;min-width:150px;border:1px solid var(--line);border-radius:6px;padding:5px 9px;font:inherit;font-size:14px;
background:var(--paper);color:var(--text)}
.dr-f{display:flex;gap:8px;align-items:center;padding:12px 18px;border-top:1px solid var(--line)}
.dr-f .sp{flex:1}
.hist{display:flex;flex-direction:column;gap:6px}
.hist button{display:flex;justify-content:space-between;gap:10px;text-align:left;border:1px solid var(--line);background:var(--paper);
border-radius:8px;padding:8px 12px;cursor:pointer}
.hist button.on{border-color:var(--brand);background:var(--chip)}
.hist button span{color:var(--dim);font-size:12.5px}
.dr pre{white-space:pre-wrap;word-break:break-all;background:var(--soft);border:1px solid var(--line);border-radius:8px;padding:10px;
font-size:12.5px;max-height:50vh;overflow:auto;margin:0}
/* Claude 대화 */
#chat{position:fixed;right:18px;bottom:18px;width:min(440px,calc(100vw - 24px));height:min(640px,calc(100vh - 90px));background:var(--paper);
border:1px solid var(--line);border-radius:16px;box-shadow:0 12px 40px rgba(0,0,0,.25);z-index:42;display:none;flex-direction:column;overflow:hidden}
#chat.open{display:flex}
#chat .ch-h{background:var(--brand);color:#fff;padding:12px 14px;display:flex;align-items:center;gap:8px}
#chat .ch-h b{font-size:15px}#chat .ch-h span{font-size:12.5px;opacity:.85}
#chat .ch-h button{background:none;border:0;color:#fff;cursor:pointer;line-height:1}
#chat .ch-h .new{margin-left:auto;font-size:12.5px;border:1px solid rgba(255,255,255,.5);border-radius:12px;padding:2px 9px}
#msgs{flex:1;overflow:auto;padding:14px;display:flex;flex-direction:column;gap:10px;background:var(--bg)}
.msg{max-width:88%;padding:9px 12px;border-radius:12px;white-space:pre-wrap;word-break:keep-all;font-size:14.5px;line-height:1.55}
.msg.me{align-self:flex-end;background:var(--brand);color:#fff;border-bottom-right-radius:4px}
.msg.ai{align-self:flex-start;background:var(--paper);border:1px solid var(--line);border-bottom-left-radius:4px}
.msg.sys{align-self:center;background:none;color:var(--dim);font-size:12.5px;padding:0;text-align:center}
.msg.err{align-self:flex-start;background:#fdecea;color:#b3261e;border:1px solid #f5c2bd}
.msg .steps{display:block;color:var(--dim);font-size:12px;margin-top:4px}
.ex{display:flex;flex-wrap:wrap;gap:6px;padding:0 14px 8px;background:var(--bg)}
.ex button{border:1px solid var(--line);background:var(--paper);color:var(--text);border-radius:14px;padding:3px 10px;font-size:12.5px;cursor:pointer}
.ch-in{display:flex;gap:8px;padding:10px;border-top:1px solid var(--line);background:var(--paper)}
.ch-in textarea{flex:1;resize:none;height:44px;border:1px solid var(--line);border-radius:10px;padding:10px;font:inherit;font-size:14.5px;
background:var(--paper);color:var(--text)}
.dots:after{content:'';animation:dots 1.2s steps(4) infinite}
@keyframes dots{0%{content:''}25%{content:'.'}50%{content:'..'}75%{content:'...'}}
/* 갤러리 */
.filters{display:flex;flex-direction:column;gap:10px;margin:10px 0 12px}
.filters .row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.filters input[type=search]{flex:1;min-width:220px;border:1px solid var(--line);border-radius:8px;padding:7px 10px;font:inherit;
background:var(--paper);color:var(--text)}
.filters select{border:1px solid var(--line);border-radius:8px;padding:6px 8px;font:inherit;font-size:14px;background:var(--paper);color:var(--text)}
.filters label{font-size:14px;display:flex;gap:4px;align-items:center;cursor:pointer}
.chip{border:1px solid var(--line);background:var(--paper);color:var(--text);border-radius:14px;padding:3px 11px;font-size:13.5px;cursor:pointer}
.chip.on{background:var(--brand);border-color:var(--brand);color:#fff;font-weight:700}
.count{color:var(--dim);font-size:13.5px;margin:0 0 8px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px}
.gcard{border:1px solid var(--line);background:var(--paper);border-radius:8px;overflow:hidden;display:flex;flex-direction:column}
.gcard .th{position:relative;aspect-ratio:16/9;background:#000}
.gcard .th img{width:100%;height:100%;object-fit:cover;display:block;cursor:zoom-in}
.gcard .th .p{position:absolute;right:8px;bottom:8px;background:rgba(0,0,0,.65);color:#fff;border-radius:4px;padding:1px 7px;font-size:12.5px;pointer-events:none}
.gcard .gb{padding:8px 10px 10px;display:flex;flex-direction:column;gap:5px;font-size:14px}
.gcard .gt{display:flex;gap:6px;flex-wrap:wrap;align-items:center;font-size:12.5px}
.gcard .gt .g{font-weight:700;font-size:13.5px}
.gcard .gt .s{color:#fff;border-radius:9px;padding:0 7px;font-weight:700}
.gcard .gt .k{border:1px solid var(--chip-line);background:var(--chip);color:var(--chip-ink);border-radius:9px;padding:0 7px}
.gcard .gc2{white-space:pre-wrap;word-break:keep-all;display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
.gcard .gf{color:var(--dim);font-size:12px;display:flex;gap:8px;align-items:center}
/* 보드 뷰 */
.bd-top{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:14px 0}
.bd-top select{border:1px solid var(--line);border-radius:8px;padding:7px 10px;font:inherit;font-weight:700;font-size:15px;background:var(--paper);color:var(--text)}
.bd-top .sp{flex:1}.bd-top .st{color:var(--dim);font-size:13.5px}
.rv{display:flex;gap:12px;align-items:flex-start;border:1px solid var(--line);border-radius:12px;padding:12px 14px;background:var(--paper);margin-bottom:16px}
.rv .sc{display:flex;flex-direction:column;gap:4px;align-items:center;min-width:120px}
.rv .sc b,.rv .sm b{font-size:12.5px;color:var(--dim)}
.rv .sc .v{display:flex;align-items:center;gap:4px}
.rv .sc .v span{font-size:22px;font-weight:800;color:var(--brand);min-width:48px;text-align:center}
.rv .sc .v button{width:28px;height:28px;border-radius:50%;border:1px solid var(--line);background:var(--paper);color:var(--text);cursor:pointer;font-size:16px;line-height:1}
.rv .sm{flex:1;display:flex;flex-direction:column;gap:4px}
.rv textarea{width:100%;height:58px;resize:vertical;border:1px solid var(--line);border-radius:8px;padding:8px 10px;font:inherit;font-size:14.5px;background:var(--paper);color:var(--text)}
.rv .btn{align-self:flex-end}
.cols{display:flex;gap:14px;overflow-x:auto;padding-bottom:12px;align-items:flex-start}
.col{flex:1 0 210px;max-width:340px;background:var(--soft);border-radius:12px;padding:10px;display:flex;flex-direction:column;gap:10px;min-height:240px;border:1px solid transparent}
.col.over{border-color:var(--brand);background:var(--chip)}
.col-h{display:flex;align-items:center;gap:8px;font-weight:700;font-size:14.5px;padding:2px 4px 0}
.col-h i{width:10px;height:10px;border-radius:50%}.col-h .n{color:var(--dim);font-weight:500;font-size:13px}
.card{background:var(--paper);border:1px solid var(--line);border-radius:10px;overflow:hidden;cursor:pointer;box-shadow:0 1px 2px rgba(0,0,0,.05);transition:box-shadow .15s,transform .15s}
.card:hover{box-shadow:0 8px 20px rgba(0,0,0,.12);transform:translateY(-1px)}
.card.drag{opacity:.4}
.card .cv{aspect-ratio:16/9;background:#111 center/cover no-repeat;position:relative}
.card .cv .p{position:absolute;right:7px;bottom:7px;background:rgba(0,0,0,.7);color:#fff;border-radius:4px;padding:0 6px;font-size:12px}
.card .cb{padding:9px 11px 11px;font-size:14px;line-height:1.5}
.card .ct{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;word-break:keep-all}
.pills{display:flex;flex-wrap:wrap;gap:5px;margin-top:8px}
.pill{font-size:11.5px;padding:1px 8px;border-radius:10px;background:var(--soft);border:1px solid var(--line);color:var(--dim)}
.pill.c{background:var(--chip);color:var(--chip-ink);border-color:var(--chip-line)}
.drop{border:2px dashed var(--line);border-radius:10px;padding:22px 10px;text-align:center;color:var(--dim);font-size:13px}
/* 그래프: 왼쪽 고르기 · 가운데 그래프 · 오른쪽 이어진 캡처 */
.gwrap{display:grid;grid-template-columns:230px minmax(0,1fr) 320px;gap:14px;align-items:start}
.gside{border:1px solid var(--line);border-radius:10px;padding:12px;background:var(--soft)}
.gside h3{margin:12px 0 6px;font-size:12.5px;color:var(--dim);font-weight:700}.gside h3:first-child{margin-top:0}
#gq{width:100%;font:inherit;font-size:14px;padding:8px 10px;border:1px solid var(--line);border-radius:7px;background:var(--paper);color:var(--text)}
#gsecs{display:flex;flex-wrap:wrap;gap:6px}
.gsec{font:inherit;font-size:12.5px;border:1px solid var(--line);background:var(--paper);color:var(--text);border-radius:999px;padding:4px 10px;cursor:pointer;display:flex;gap:5px;align-items:center}
.gsec i{width:9px;height:9px;border-radius:50%;background:var(--c)}.gsec em{font-style:normal;color:var(--dim);font-size:11.5px}
.gsec.on{border-color:var(--c);box-shadow:inset 0 0 0 1px var(--c);font-weight:700}
.glist{max-height:260px;overflow:auto;margin:0 -4px;padding:0 4px}
.git{display:flex;align-items:center;gap:8px;width:100%;font:inherit;font-size:13px;text-align:left;border:0;background:none;color:var(--text);padding:5px 6px;border-radius:6px;cursor:pointer}
.git:hover,.git.on{background:var(--chip)}.git.on{font-weight:700}
.git .n{margin-left:auto;color:var(--dim);font-size:11.5px;white-space:nowrap;display:flex;align-items:center;gap:5px}
.git .n i{height:5px;border-radius:3px;background:var(--concept);opacity:.55;display:inline-block}
.gtg{display:flex;gap:6px;align-items:center;font-size:12.5px;color:var(--dim);margin-top:6px;cursor:pointer}
.gstage{border:1px solid var(--line);border-radius:10px;background:var(--paper);position:relative;overflow:hidden}
#gcrumb{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:7px 12px;border-bottom:1px solid var(--line);font-size:13.5px;min-height:46px}
#gcrumb button,.gz button{font:inherit;font-size:12.5px;border:1px solid var(--line);background:var(--paper);color:var(--text);border-radius:7px;padding:4px 9px;cursor:pointer}
#gcrumb .home{color:var(--brand);border:0;padding:4px 2px;font-weight:700}#gcrumb .sp{flex:1}#gcrumb .dim{color:var(--dim)}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:7px;overflow:hidden}#gcrumb .seg button{border:0;border-radius:0}#gcrumb .seg button.on{background:var(--brand);color:#fff}
#gsv{display:block;width:100%;height:calc(100vh - 250px);min-height:440px;cursor:grab;touch-action:none;user-select:none}
#gsv .nd{cursor:pointer}#gsv .lb{fill:var(--text);paint-order:stroke;stroke:var(--paper);stroke-width:4px;stroke-linejoin:round;font-family:inherit}
.gz{position:absolute;right:10px;bottom:10px;display:flex;gap:4px;align-items:center;background:var(--paper);border-radius:8px}
.gz button{width:34px;height:32px;padding:0}.gz output{min-width:46px;text-align:center;color:var(--dim);font-size:12.5px}
#ghint{position:absolute;left:12px;bottom:14px;font-size:12px;color:var(--dim);pointer-events:none;max-width:calc(100% - 200px)}
#gempty{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);max-width:420px;text-align:center}
#gpanel{border:1px solid var(--line);border-radius:10px;padding:14px;background:var(--paper);max-height:calc(100vh - 150px);overflow:auto;position:sticky;top:12px}
#gpanel h2{margin:0;font-size:18px;border:0;padding:0}#gpanel .sub{color:var(--dim);font-size:12.5px;margin:2px 0 10px}#gpanel .dim{color:var(--dim);font-size:13px}
.gopen{display:inline-block;margin:0 0 12px;font-size:13px}
.gcard{border:1px solid var(--line);border-radius:8px;padding:9px 10px;margin-bottom:8px}
.gcard .gt{display:flex;align-items:center;gap:6px;margin-bottom:3px}.gcard .gt .n{margin-left:auto;color:var(--dim);font-size:12px}
.glink{font:inherit;font-weight:700;border:0;background:none;color:var(--text);padding:0;cursor:pointer;text-align:left}.glink:hover{color:var(--brand);text-decoration:underline}
.gcard .dim .glink{font-weight:400;color:var(--link)}
.gkw{font:inherit;font-size:12px;border:0;background:var(--chip);color:var(--concept);border-radius:5px;padding:1px 7px;cursor:pointer}
.gkw.solo{color:var(--dim);background:var(--soft)}.gkws{display:flex;flex-wrap:wrap;gap:4px}
.gcap{display:flex;gap:8px;margin-top:7px;font-size:13px;line-height:1.45;color:var(--text);text-decoration:none;border-radius:6px}
.gcap:hover{background:var(--soft)}.gcap img{width:76px;height:43px;object-fit:cover;border-radius:4px;flex:none;background:var(--soft)}
.gchip{font-size:11px;padding:1px 7px;border-radius:999px;color:#fff;white-space:nowrap}
@media (max-width:1150px){.gwrap{grid-template-columns:210px minmax(0,1fr)}#gpanel{grid-column:1/-1;max-height:none;position:static}}
@media (max-width:720px){.gwrap{grid-template-columns:minmax(0,1fr)}.glist{max-height:170px}#gsv{height:420px;min-height:0}#ghint{display:none}}
#gtip{position:fixed;pointer-events:none;background:var(--paper);color:var(--text);border:1px solid var(--line);font-size:13px;padding:7px 9px;
border-radius:8px;max-width:260px;z-index:40;box-shadow:0 8px 24px var(--shadow)}
#gtip .m{color:var(--dim);font-size:12px}
@media (prefers-reduced-motion:reduce){.hl{animation:none}#drawer{transition:none}}
"""

# ======================================================================== 공통 JS (파일로 열어도 동작)

WIKI_JS = r"""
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
"""

# ======================================================================== 편집 JS (게임 도서관 위키 서버로 열었을 때만)

APP_JS = r"""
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
/* opt: {sec, memo, zoom:fn|null, move(sec), edit(), detail(), trash()} */
GL.blockMenu=(x,y,o)=>{GL.closeMenu();menu=document.createElement('div');menu.className='bmenu';menu.setAttribute('role','menu');
 const order=['훅','핵심 재미','차별점','장점','아쉬운 점','미분류'];
 const main=`<button data-a="moveto" aria-haspopup="true">다른 분류로 이동<span class="k">▸</span></button>
  <button data-a="edit">의견 고치기<span class="k">더블클릭</span></button>
  <button data-a="detail">키워드 · 자세히</button>
  ${o.zoom?'<button data-a="zoom">크게 보기</button>':''}<div class="sep"></div>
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
  try{if(s)await o.move(s);else if(a==='edit')o.edit();else if(a==='detail')o.detail();else if(a==='zoom')o.zoom();else if(a==='trash')await o.trash();}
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
  GL.blockMenu(x,y,{sec:el.dataset.sec,zoom:img?()=>img.click():null,move:s=>move(el,s),edit:()=>edit(el),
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
 const im=el.querySelector('.im');if(im)im.outerHTML='<div class="im add"><button data-pick>+ 그림 넣기</button></div>';el.dataset.cand='';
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
"""

GALLERY_JS = r"""
(()=>{
const D=JSON.parse(document.getElementById('data').textContent);const $=id=>document.getElementById(id);const esc=window.esc;
const SC={'미분류':'#9aa0a6','훅':'#f29c38','핵심 재미':'#00a495','차별점':'#8e6cd8','장점':'#3b82f6','아쉬운 점':'#e5534b'};
const S={q:'',game:'',sec:'',clip:false,concept:''};let view='games',gq='';
const store={get:k=>{try{return localStorage.getItem(k);}catch(e){return null;}},set:(k,v)=>{try{localStorage.setItem(k,v);}catch(e){}}};
function readHash(){const h=decodeURIComponent(location.hash.slice(1));Object.assign(S,{q:'',game:'',sec:'',clip:false,concept:''});
 view=h?'caps':'games';
 if(h==='inbox')S.sec='미분류';else if(h==='clip')S.clip=true;
 else if(h&&h!=='caps')h.split('&').forEach(kv=>{const i=kv.indexOf('=');if(i<0)return;const k=kv.slice(0,i),v=kv.slice(i+1);if(k in S)S[k]=(k==='clip')?v==='1':v;});}
function writeHash(){if(view==='games'){history.replaceState(null,'',location.pathname+location.search);return;}
 const p=[];for(const k in S){const v=S[k];if(v===true)p.push(k+'=1');else if(v)p.push(k+'='+encodeURIComponent(v));}
 history.replaceState(null,'','#'+(p.length?p.join('&'):'caps'));}
function sync(){document.querySelectorAll('[data-for]').forEach(el=>el.hidden=el.dataset.for!==view);
 document.querySelectorAll('.seg [data-v]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.v===view)));
 $('fq').value=view==='caps'?S.q:gq;$('fq').placeholder=view==='caps'?'의견 · 게임 · 영역 · 키워드 검색':'게임 이름 · 장르 검색';
 $('fg').value=S.game;$('fc').value=S.concept;
 document.querySelectorAll('.chip[data-sec]').forEach(c=>c.classList.toggle('on',c.dataset.sec===S.sec));}
const games=$('games');const total=()=>games?games.querySelectorAll('.gk').length:0;
function renderGames(){if(!games){$('gmeta').textContent=`캡처 ${D.length}장`;return;}
 const q=gq.trim().toLowerCase(),s=$('gsort').value;const cards=[...games.querySelectorAll('.gk')];let shown=0;
 cards.forEach(c=>{c.hidden=!!q&&!c.dataset.q.includes(q);if(!c.hidden)shown++;});
 const num=(c,k)=>c.dataset[k]===''?-1:+c.dataset[k];
 cards.sort(s==='caps'?(a,b)=>num(b,'caps')-num(a,'caps'):s==='score'?(a,b)=>num(b,'score')-num(a,'score')
  :s==='name'?(a,b)=>a.dataset.g.localeCompare(b.dataset.g,'ko'):(a,b)=>num(b,'t')-num(a,'t')).forEach(c=>games.append(c));
 $('gnone').hidden=view!=='games'||shown>0||!total();
 const names=new Set([...games.querySelectorAll('.gk')].map(c=>c.dataset.g));
 $('gmeta').textContent=`게임 ${total()}개 · 캡처 ${D.filter(c=>names.has(c.game)).length}장`;}
function renderCaps(){const words=S.q.toLowerCase().split(/\s+/).filter(Boolean);
 const list=D.filter(c=>(!S.game||c.game===S.game)&&(!S.sec||c.section===S.sec)&&(!S.clip||c.clip)&&(!S.concept||c.concepts.includes(S.concept))
  &&words.every(w=>(c.comment+' '+c.game+' '+c.area+' '+c.section+' '+c.concepts.join(' ')).toLowerCase().includes(w)));
 $('gmeta').textContent=list.length===D.length?`캡처 ${D.length}장`:`캡처 ${list.length}장 / 전체 ${D.length}장`;
 const live=window.GL&&GL.live;
 $('grid').innerHTML=list.map(c=>`<div class="gcard"><div class="th"><img class="zoom" loading="lazy" src="${c.img}" data-full="${c.full}" ${c.clip?`data-clip="${c.clip}"`:''} alt="">`
  +(c.clip?`<span class="p">▶ ${esc(c.secs||'')}초</span>`:'')+`</div>`
  +`<div class="gb"><div class="gt"><a class="g" href="${c.page}" data-game="${esc(c.game)}">${esc(c.game)}</a><span class="s" style="background:${SC[c.section]}">${esc(c.section)}</span>`
  +(c.area?`<span class="zero">${esc(c.area)}</span>`:'')+`</div>`
  +`<div class="gc2">${c.comment?esc(c.comment):'<span class="zero">(의견 없음)</span>'}</div>`
  +(c.concepts.length?`<div class="gt">${c.concepts.map(x=>`<a class="k" href="${c.cpages[x]}" data-kw="${esc(x)}">#${esc(x)}</a>`).join('')}</div>`:'')
  +`<div class="gf">${esc(c.when)} · <a href="${c.page}#c${esc(c.id)}">게임 문서에서 보기</a>`
  +(live?`<button class="lnk edit-cap" data-game="${esc(c.game)}" data-id="${esc(c.id)}">편집</button>`:'')+`</div></div></div>`).join('')
  ||'<div class="notice empty">조건에 맞는 캡처가 없습니다.</div>';}
function render(){sync();if(view==='games')renderGames();else renderCaps();}
$('fq').addEventListener('input',e=>{if(view==='caps'){S.q=e.target.value;writeHash();renderCaps();}else{gq=e.target.value;renderGames();}});
$('gsort').value=store.get('gl_gsort')||'recent';
$('gsort').addEventListener('change',e=>{store.set('gl_gsort',e.target.value);renderGames();});
$('fg').addEventListener('change',e=>{S.game=e.target.value;writeHash();render();});
$('fc').addEventListener('change',e=>{S.concept=e.target.value;writeHash();render();});
document.querySelectorAll('.chip[data-sec]').forEach(c=>c.addEventListener('click',()=>{S.sec=c.dataset.sec;writeHash();render();}));
document.querySelectorAll('.seg [data-v]').forEach(b=>b.addEventListener('click',()=>{view=b.dataset.v;writeHash();render();}));
window.addEventListener('hashchange',()=>{readHash();render();});
document.addEventListener('gl:gone',()=>renderGames());
readHash();render();
if(window.GL)GL.ready.then(l=>{if(l&&view==='caps')renderCaps();});
})();
"""

BOARD_JS = r"""
(async()=>{
const root=document.getElementById('board');const live=await GL.ready;const h=GL.h;
if(!live){root.innerHTML=`<div class="notice">보드 뷰는 바탕 화면의 <b>게임 도서관 위키</b>로 열었을 때 쓸 수 있어요. (지금은 파일로 열린 읽기 전용 위키예요)</div>`;return;}
const qs=new URLSearchParams(location.search);let games=[];let game='';let B=null;let poll=null;
try{games=(await GL.api('/api/games')).games;}catch(e){root.innerHTML=`<div class="notice">${h(e.message)}</div>`;return;}
if(!games.length){root.innerHTML='<div class="notice empty">아직 게임이 없습니다. 게임을 하면서 캡처를 남겨 보세요.</div>';return;}
game=qs.get('game')||localStorage.getItem('gl_game')||'';if(!games.find(g=>g.name===game))game=games[0].name;
GL.page={type:'board',game,title:'보드 뷰'};
async function load(){B=await GL.board(game);
 document.getElementById('bt').textContent=game;document.getElementById('bvt').href=B.page;document.title=game+' 보드 뷰 - '+document.title.split(' - ').pop();
 render();}
function card(c){return `<div class="card${c.memo?' memo':''}" draggable="true" data-id="${h(c.id)}"><div class="cv" style="background-image:url('${c.img}')">`
 +(c.clip?'<span class="p">▶ 영상</span>':'')+`</div><div class="cb"><div class="ct">${c.comment?h(c.comment):'<span class="zero">(의견 없음)</span>'}</div>`
 +`<div class="pills">${c.area?`<span class="pill">${h(c.area)}</span>`:''}${c.concepts.map(x=>`<span class="pill c">#${h(x)}</span>`).join('')}`
 +(c.section!=='미분류'&&(c.section_by==='user'||c.section_by==='manual')?'<span class="pill">직접 분류</span>':'')+`</div></div></div>`;}
function render(){const inbox=B.caps.filter(c=>c.section==='미분류').length;
 root.innerHTML=`<div class="bd-top"><select id="bg" title="다른 게임 보기">${games.map(g=>`<option ${g.name===game?'selected':''} value="${h(g.name)}">${h(g.name)}</option>`).join('')}</select>
 <span class="sp"></span><span class="st" id="ost">${inbox?`<a href="gallery.html#inbox" title="미분류함에서 보기">미분류 ${inbox}건</a>`:'모두 분류됨'}</span></div>
 <div class="rv"><div class="sc"><b>점수</b><div class="v"><button data-d="-0.5" title="0.5 내리기">−</button><span id="scv">${B.score??'–'}</span><button data-d="0.5" title="0.5 올리기">+</button></div></div>
 <div class="sm"><b>요약 평가</b><textarea id="smv" placeholder="이 게임을 한두 문단으로 평가해 주세요">${h(B.summary)}</textarea></div>
 <button class="btn" id="rvs">저장</button></div>
 <div class="cols">${B.sections.filter(s=>s!=='미분류').map(s=>{const cs=B.caps.filter(c=>c.section===s);
  return `<div class="col" data-s="${h(s)}"><div class="col-h"><i style="background:${GL.SC[s]}"></i>${h(s)}<span class="n">${cs.length}</span></div>`
  +(cs.map(card).join('')||'<div class="drop">여기로 끌어다 놓기</div>')+'</div>';}).join('')}</div>`;
 root.querySelector('#bg').onchange=e=>{game=e.target.value;localStorage.setItem('gl_game',game);GL.page.game=game;
  history.replaceState(null,'','?game='+encodeURIComponent(game));load();};
 let score=B.score;root.querySelectorAll('.sc button').forEach(b=>b.onclick=()=>{score=Math.max(0,Math.min(10,(score??5)+(+b.dataset.d)));
  root.querySelector('#scv').textContent=score;});
 root.querySelector('#rvs').onclick=async()=>{try{await GL.api('/api/review',{game,score,summary:root.querySelector('#smv').value});GL.toast('점수·요약 평가를 저장했어요');}
  catch(e){GL.toast(e.message);}};
 if(B.organize.running)root.querySelector('#ost').innerHTML='<span class="dots">Claude가 분류하는 중 (보통 30초~1분)</span>';
 root.querySelectorAll('.card').forEach(el=>{
  el.onclick=()=>GL.openCap(game,el.dataset.id,()=>{render();});
  el.oncontextmenu=e=>{e.preventDefault();const c=B.caps.find(x=>x.id===el.dataset.id);if(!c)return;
   GL.blockMenu(e.clientX,e.clientY,{sec:c.section,zoom:null,
    move:async s=>{const old=c.section,oldBy=c.section_by;c.section=s;c.section_by='user';render();
     try{const r=await GL.api('/api/capture',{game,id:c.id,section:s});Object.assign(c,r.cap);render();}catch(err){c.section=old;render();throw err;}
     GL.undo(`"${GL.short(c.comment)}"을 ${s}${GL.ro(s)} 옮겼어요`,async()=>{const r=await GL.api('/api/capture',{game,id:c.id,section:old,by:oldBy});Object.assign(c,r.cap);render();});},
    edit:()=>GL.openCap(game,c.id,()=>render()),detail:()=>GL.openCap(game,c.id,()=>render()),
    trash:async()=>{await GL.api('/api/capture/trash',{game,id:c.id});B.caps=B.caps.filter(x=>x!==c);render();
     GL.undo(`"${GL.short(c.comment)}"을 휴지통으로 옮겼어요`,async()=>{await GL.api('/api/capture/restore',{game,id:c.id});await load();});}});};
  el.ondragstart=e=>{e.dataTransfer.setData('text/plain',el.dataset.id);e.dataTransfer.effectAllowed='move';el.classList.add('drag');};
  el.ondragend=()=>el.classList.remove('drag');});
 root.querySelectorAll('.col').forEach(col=>{
  col.ondragover=e=>{e.preventDefault();col.classList.add('over');};col.ondragleave=()=>col.classList.remove('over');
  col.ondrop=async e=>{e.preventDefault();col.classList.remove('over');const id=e.dataTransfer.getData('text/plain');
   const c=B.caps.find(x=>x.id===id);const s=col.dataset.s;if(!c||c.section===s)return;
   const old=c.section;c.section=s;c.section_by='user';render();
   try{const r=await GL.api('/api/capture',{game,id,section:s});Object.assign(c,r.cap);render();}
   catch(err){c.section=old;render();GL.toast(err.message);}};});}
await load();
})();
"""

NEW_JS = r"""
(async()=>{
const S=window.SITE,esc=window.esc;const name=decodeURIComponent(location.hash.slice(1)).trim();
if(S.kws[name]){location.replace(S.kws[name].h);return;}if(S.games[name]){location.replace(S.games[name].h);return;}
document.getElementById('nt').textContent=name||'(이름 없음)';document.title=(name||'없는 문서')+' - 게임 도서관';
window.PAGE.name=name;if(window.GL)GL.page={type:'new',name,title:name};
const live=window.GL&&await GL.ready;if(!live||!name)return;
document.getElementById('ask').onclick=()=>GL.ask(`'${name}' 키워드 문서를 만들어줘. Concepts/${name}.md 에 '## 정의'(한두 문장)를 쓰고, 볼트의 캡처 중 어울리는 것이 있으면 concepts에 이 키워드를 붙여줘.`);
const w=document.getElementById('write');w.onclick=()=>{const f=document.getElementById('wf');f.hidden=false;f.querySelector('textarea').focus();};
document.getElementById('wsave').onclick=async()=>{const d=document.getElementById('wd').value.trim(),s=document.getElementById('ws').value.trim();
 if(!d){toast('정의를 한두 문장 써 주세요');return;}
 try{const r=await GL.api('/api/concept',{name,definition:d,summary:s});location.href=r.page||'keywords.html';}catch(e){toast(e.message);}};
})();
"""

GRAPH_JS = r"""
(()=>{
const G=JSON.parse(document.getElementById('gdata').textContent);const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const SEC=G.secs;const caps=G.caps,games=G.games.map(g=>g.n),GI=Object.fromEntries(G.games.map(g=>[g.n,g]));
const S={focus:null,secs:new Set(),hide:true,depth:1,hover:null,q:''};
let pos={},M=null,anim=0,view={k:1,x:0,y:0},W=0,H=0;
const sv=$('gsv'),vp=$('gvp'),tip=$('gtip');
const vcaps=()=>S.secs.size?caps.filter(c=>S.secs.has(c.s)):caps;
function idx(){const kg={},gk={},kc={};for(const c of vcaps())for(const k of c.k){(kg[k]??=new Set).add(c.g);(gk[c.g]??=new Set).add(k);(kc[k]??=[]).push(c);}return{kg,gk,kc};}
// ---------------------------------------------------------------- 무엇을 그릴지
function model(){const I=idx(),nodes=[],edges=[],ew={};
 for(const c of vcaps())for(const k of c.k){const key=c.g+'\n'+k;ew[key]=(ew[key]||0)+1;}
 const E=(g,k)=>edges.push({a:'g:'+g,b:'k:'+k,w:ew[g+'\n'+k]||1});const f=S.focus;
 if(!f){const ks=Object.keys(I.kg).filter(k=>I.kg[k].size>1||!S.hide);const gs=new Set();ks.forEach(k=>I.kg[k].forEach(g=>gs.add(g)));
  gs.forEach(g=>nodes.push({id:'g:'+g,t:'game',l:g,ring:0}));ks.forEach(k=>{nodes.push({id:'k:'+k,t:'kw',l:k,n:I.kg[k].size,ring:0,solo:I.kg[k].size<2});I.kg[k].forEach(g=>E(g,k));});}
 else if(f.t==='kw'){const gs=[...(I.kg[f.id]||[])];nodes.push({id:'k:'+f.id,t:'kw',l:f.id,n:gs.length,ring:0});
  gs.forEach(g=>{nodes.push({id:'g:'+g,t:'game',l:g,ring:1});E(g,f.id);});
  if(S.depth>1){const seen=new Set([f.id]);gs.forEach(g=>(I.gk[g]||[]).forEach(k=>{if(seen.has(k)||I.kg[k].size<2)return;seen.add(k);
   nodes.push({id:'k:'+k,t:'kw',l:k,n:I.kg[k].size,ring:2});I.kg[k].forEach(x=>{if(gs.includes(x))E(x,k);});}));}}
 else{const ks=[...(I.gk[f.id]||[])].sort((a,b)=>I.kg[b].size-I.kg[a].size||a.localeCompare(b));nodes.push({id:'g:'+f.id,t:'game',l:f.id,ring:0});
  ks.forEach(k=>{nodes.push({id:'k:'+k,t:'kw',l:k,n:I.kg[k].size,ring:1,solo:I.kg[k].size<2});E(f.id,k);});
  if(S.depth>1){const seen=new Set([f.id]);ks.forEach(k=>I.kg[k].forEach(g=>{if(!seen.has(g)){seen.add(g);nodes.push({id:'g:'+g,t:'game',l:g,ring:2});}if(g!==f.id)E(g,k);}));}}
 return{nodes,edges,I};}
// ---------------------------------------------------------------- 어디에 둘지 (고르면 둥글게, 전체는 힘으로)
function layout(m){const T={};
 if(S.focus){const r1=m.nodes.filter(n=>n.ring===1),r2=m.nodes.filter(n=>n.ring===2);const many=r1.length>12;
  const R1=Math.max(160,r1.length*(many?30:46)/(2*Math.PI)),R2=R1+(many?190:160);T[m.nodes[0].id]={x:0,y:0};
  r1.forEach((n,i)=>{const a=i/Math.max(1,r1.length)*2*Math.PI-Math.PI/2,r=R1+(many&&i%2?48:0);T[n.id]={x:Math.cos(a)*r,y:Math.sin(a)*r,a};});
  const ang=n=>{const ps=m.edges.filter(e=>e.a===n.id||e.b===n.id).map(e=>T[e.a===n.id?e.b:e.a]).filter(p=>p&&p.a!==undefined);
   return ps.length?Math.atan2(ps.reduce((s,p)=>s+Math.sin(p.a),0),ps.reduce((s,p)=>s+Math.cos(p.a),0)):0;};
  r2.map(n=>({n,a:ang(n)})).sort((x,y)=>x.a-y.a).forEach((o,i,arr)=>{const a=o.a*.35+(i/arr.length*2*Math.PI-Math.PI)*.65,r=R2+(arr.length>16&&i%2?50:0);T[o.n.id]={x:Math.cos(a)*r,y:Math.sin(a)*r};});
  return T;}
 const P=m.nodes.map((n,i)=>{const o=pos[n.id],a=i*2.4;return{n,x:o?o.x:Math.cos(a)*(120+i*6),y:o?o.y:Math.sin(a)*(120+i*6),vx:0,vy:0};});
 const pb=Object.fromEntries(P.map(p=>[p.n.id,p]));const L=m.edges.map(e=>[pb[e.a],pb[e.b]]).filter(l=>l[0]&&l[1]);
 for(let it=0;it<500;it++){const k=1-it/500;
  for(let i=0;i<P.length;i++)for(let j=i+1;j<P.length;j++){const a=P[i],b=P[j];let dx=b.x-a.x,dy=b.y-a.y,d2=dx*dx+dy*dy+.01;if(d2>250000)continue;
   const f=Math.min(8,5200/d2),d=Math.sqrt(d2);a.vx-=dx/d*f;a.vy-=dy/d*f;b.vx+=dx/d*f;b.vy+=dy/d*f;}
  for(const [a,b] of L){const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)+.01,f=(d-120)*.04;a.vx+=dx/d*f;a.vy+=dy/d*f;b.vx-=dx/d*f;b.vy-=dy/d*f;}
  for(const p of P){p.vx-=p.x*.006;p.vy-=p.y*.006;p.x+=p.vx*k;p.y+=p.vy*k;p.vx*=.6;p.vy*=.6;}}
 P.forEach(p=>T[p.n.id]={x:p.x,y:p.y});return T;}
// ---------------------------------------------------------------- 그리기
const nr=n=>n.t==='game'?(n.ring===0&&S.focus?20:13):(n.ring===0&&S.focus?16:5+Math.min(9,(n.n||1)*1.8));
function draw(){const hs=S.hover?new Set([S.hover,...M.edges.filter(e=>e.a===S.hover||e.b===S.hover).map(e=>e.a===S.hover?e.b:e.a)]):null;let h='';
 for(const e of M.edges){const a=pos[e.a],b=pos[e.b];if(!a||!b)continue;const on=hs&&hs.has(e.a)&&hs.has(e.b);
  h+=`<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="${on?'var(--brand)':'var(--dim)'}" stroke-opacity="${hs&&!on?.08:on?.9:.32}" stroke-width="${on?2.4:.8+Math.min(4,e.w*.7)}"/>`;}
 for(const n of [...M.nodes].sort((a,b)=>(b.ring||0)-(a.ring||0))){const p=pos[n.id];if(!p)continue;const r=nr(n),dim=hs&&!hs.has(n.id),fade=n.ring===2&&!(hs&&hs.has(n.id));
  const col=n.t==='game'?'var(--brand)':n.solo?'var(--dim)':'var(--concept)',fs=n.ring===0&&S.focus?15:n.t==='game'?13:12;
  h+=`<g class="nd" data-id="${esc(n.id)}" opacity="${dim?.15:fade?.55:1}"><circle cx="${p.x}" cy="${p.y}" r="${r}" fill="${col}" stroke="var(--paper)" stroke-width="2"/>`+
   `<text class="lb" x="${p.x}" y="${p.y+r+fs+1}" text-anchor="middle" style="font-size:${fs}px;font-weight:${n.t==='game'||n.ring===0?700:500}">${esc((n.t==='kw'?'#':'')+n.l)}</text></g>`;}
 vp.innerHTML=h;}
function place(){vp.setAttribute('transform',`translate(${W/2+view.x} ${H/2+view.y}) scale(${view.k})`);$('zr').textContent=Math.round(view.k*100)+'%';}
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
function fit(T){const ps=Object.values(T||pos);if(!ps.length||!W)return;
 const x0=Math.min(...ps.map(p=>p.x))-90,x1=Math.max(...ps.map(p=>p.x))+90,y0=Math.min(...ps.map(p=>p.y))-40,y1=Math.max(...ps.map(p=>p.y))+50;
 const k=clamp(Math.min(W/(x1-x0),H/(y1-y0)),.25,1.1);view={k,x:-(x0+x1)/2*k,y:-(y0+y1)/2*k};place();}
function size(){const r=sv.getBoundingClientRect();W=r.width;H=r.height;place();}
function go(refit=true){M=model();const T=layout(M);const from={...pos};const c=S.focus&&T[M.nodes[0]?.id];
 for(const n of M.nodes)if(!from[n.id])from[n.id]=c?{...c}:{...T[n.id]};
 if(refit)fit(T);const t0=performance.now();cancelAnimationFrame(anim);
 const quick=matchMedia('(prefers-reduced-motion: reduce)').matches;
 const step=t=>{const k=quick?1:Math.min(1,(t-t0)/420),e=1-Math.pow(1-k,3);pos={};for(const n of M.nodes){const a=from[n.id],b=T[n.id];pos[n.id]={x:a.x+(b.x-a.x)*e,y:a.y+(b.y-a.y)*e};}draw();if(k<1)anim=requestAnimationFrame(step);};
 anim=requestAnimationFrame(step);side();crumb();panel();save();
 const none=!M.nodes.length;$('gempty').hidden=!none;
 if(none)$('gempty').textContent=!caps.length?'아직 그래프에 그릴 캡처가 없어요.':S.focus?'고른 분류에는 여기에 이어진 것이 없어요.':S.hide?'여러 게임에 걸친 키워드가 아직 없어요. 왼쪽 \'한 게임에만 있는 키워드 숨기기\'를 끄면 전부 보여요.':'고른 분류에 키워드가 붙은 캡처가 없어요.';}
// ---------------------------------------------------------------- 주소에 지금 보는 것을 남긴다 (문서를 보고 뒤로 오면 그대로)
function save(){const p=new URLSearchParams();if(S.focus)p.set(S.focus.t==='kw'?'k':'g',S.focus.id);if(S.secs.size)p.set('s',[...S.secs].join(','));
 if(S.depth>1)p.set('d','2');if(!S.hide)p.set('all','1');const h=p.toString();
 if(h!==location.hash.slice(1))history.replaceState(null,'',h?'#'+h:location.pathname+location.search);}
function load(){const p=new URLSearchParams(location.hash.slice(1));S.focus=p.get('k')?{t:'kw',id:p.get('k')}:p.get('g')?{t:'game',id:p.get('g')}:null;
 S.secs=new Set((p.get('s')||'').split(',').filter(s=>SEC[s]));S.depth=p.get('d')==='2'?2:1;S.hide=p.get('all')!=='1';$('gsolo').checked=S.hide;}
function focus(t,id){S.focus=t?{t,id}:null;S.hover=null;tip.hidden=true;go();}
// ---------------------------------------------------------------- 왼쪽 · 위 · 오른쪽
function side(){const I=idx(),q=S.q.trim().toLowerCase(),sc={};caps.forEach(c=>sc[c.s]=(sc[c.s]||0)+1);
 $('gsecs').innerHTML=Object.keys(SEC).filter(s=>sc[s]).map(s=>`<button class="gsec${S.secs.has(s)?' on':''}" data-s="${esc(s)}" style="--c:${SEC[s]}" aria-pressed="${S.secs.has(s)}"><i></i>${esc(s)}<em>${sc[s]}</em></button>`).join('');
 const all=Object.keys(I.kg),solo=all.filter(k=>I.kg[k].size<2).length;
 const ks=all.filter(k=>(!S.hide||I.kg[k].size>1)&&(!q||k.toLowerCase().includes(q))).sort((a,b)=>I.kg[b].size-I.kg[a].size||a.localeCompare(b));
 $('gkwn').textContent=`${ks.length}`+(S.hide&&solo&&!q?` · ${solo}개 숨김`:'');const mx=Math.max(1,...ks.map(k=>I.kg[k].size));
 const cur=(t,id)=>S.focus&&S.focus.t===t&&S.focus.id===id?' on':'';
 $('gkwl').innerHTML=ks.map(k=>`<button class="git${cur('kw',k)}" data-k="${esc(k)}"><span>#${esc(k)}</span><span class="n"><i style="width:${I.kg[k].size/mx*34}px"></i>게임 ${I.kg[k].size}</span></button>`).join('')||'<div class="zero">없어요</div>';
 const gs=games.filter(g=>!q||g.toLowerCase().includes(q)).map(g=>({g,n:[...(I.gk[g]||[])].filter(k=>I.kg[k].size>1).length})).sort((a,b)=>b.n-a.n||a.g.localeCompare(b.g));
 $('ggl').innerHTML=gs.map(o=>`<button class="git${cur('game',o.g)}" data-g="${esc(o.g)}"><span>${esc(o.g)}</span><span class="n">겹치는 키워드 ${o.n}</span></button>`).join('')||'<div class="zero">없어요</div>';}
function crumb(){const f=S.focus,secs=[...S.secs];let h=`<button class="home" data-home>전체</button>`;
 if(f)h+=`<span>›</span><b>${f.t==='kw'?'#':''}${esc(f.id)}</b>`;
 if(secs.length)h+=`<span class="dim">· ${secs.map(esc).join(', ')} 캡처만</span>`;h+='<span class="sp"></span>';
 if(f)h+=`<span class="seg"><button data-d="1" class="${S.depth===1?'on':''}">바로 이어진 것</button><button data-d="2" class="${S.depth===2?'on':''}">한 단계 더</button></span><button data-home>✕ 전체로</button>`;
 $('gcrumb').innerHTML=h;$('ghint').textContent=f?'다른 동그라미를 누르면 그쪽으로 옮겨 가요 · 가운데를 한 번 더 누르면 문서 열기 · Esc: 전체':'키워드나 게임을 누르면 거기에 이어진 것만 남아요 · 휠: 확대 · 끌기: 이동';}
const chip=s=>`<span class="gchip" style="background:${SEC[s]||'#999'}">${esc(s)}</span>`;
const capRow=c=>`<a class="gcap" href="${esc(c.h)}">${c.i?`<img src="${esc(c.i)}" alt="" loading="lazy">`:''}<span>${chip(c.s)} ${esc(c.t||'(의견 없음)')}</span></a>`;
function panel(){const I=M.I,f=S.focus,secs=S.secs.size?[...S.secs].map(esc).join(', '):'';let h='';
 const shared=Object.keys(I.kg).filter(k=>I.kg[k].size>1).sort((a,b)=>I.kg[b].size-I.kg[a].size||a.localeCompare(b));
 if(!f){h=`<h2>${secs?secs+'에서':'전체'}</h2><div class="sub">게임 ${new Set(vcaps().map(c=>c.g)).size}개 · 캡처 ${vcaps().length}개 · 여러 게임에 걸친 키워드 ${shared.length}개</div>`+
   (shared.length?`<div class="dim" style="margin-bottom:8px">가장 많이 겹치는 키워드</div>`+shared.slice(0,10).map(k=>`<div class="gcard"><div class="gt"><button class="gkw" data-k="${esc(k)}">#${esc(k)}</button><span class="n">게임 ${I.kg[k].size}</span></div><div class="dim">${[...I.kg[k]].map(esc).join(' · ')}</div></div>`).join(''):'')+
   `<div class="dim" style="margin-top:12px;line-height:1.7"><b>이렇게 써 보세요</b><br>· 왼쪽에서 <b>#키워드</b>를 누르면 그 키워드를 쓴 게임과 캡처만 남아요<br>· <b>분류</b>를 켜면 그 분류의 캡처로 이어진 것만 봐요 (예: 아쉬운 점)<br>· <b>한 단계 더</b>로 그 게임들이 함께 가진 다른 키워드까지 펼쳐요</div>`;}
 else if(f.t==='kw'){const by={};(I.kc[f.id]||[]).forEach(c=>(by[c.g]??=[]).push(c));const n=(I.kc[f.id]||[]).length;
  h=`<h2>#${esc(f.id)}</h2><div class="sub">게임 ${Object.keys(by).length}개 · 캡처 ${n}개${secs?' · '+secs+'만':''}</div>`+(G.kws[f.id]?`<a class="gopen" href="${esc(G.kws[f.id])}">키워드 문서 열기 →</a>`:'')+
   (n?Object.entries(by).sort((a,b)=>b[1].length-a[1].length).map(([g,l])=>`<div class="gcard"><div class="gt"><button class="glink" data-g="${esc(g)}">${esc(g)}</button><span class="n">캡처 ${l.length}</span></div>${l.map(capRow).join('')}</div>`).join(''):'<div class="zero">고른 분류에는 이 키워드가 붙은 캡처가 없어요.</div>');}
 else{const g=f.id,gi=GI[g]||{},cs=vcaps().filter(c=>c.g===g),ks=[...(I.gk[g]||[])],sh=ks.filter(k=>I.kg[k].size>1).sort((a,b)=>I.kg[b].size-I.kg[a].size);
  h=`<h2>${esc(g)}</h2><div class="sub">캡처 ${cs.length}개${gi.sc?' · 점수 '+esc(gi.sc):''} · 키워드 ${ks.length}개 중 다른 게임과 겹치는 것 ${sh.length}개</div>`+(gi.h?`<a class="gopen" href="${esc(gi.h)}">게임 문서 열기 →</a>`:'')+
   (sh.length?sh.map(k=>`<div class="gcard"><div class="gt"><button class="gkw" data-k="${esc(k)}">#${esc(k)}</button><span class="n">게임 ${I.kg[k].size}</span></div><div class="dim">같이 가진 게임: ${[...I.kg[k]].filter(x=>x!==g).map(x=>`<button class="glink" data-g="${esc(x)}">${esc(x)}</button>`).join(' · ')}</div></div>`).join(''):'<div class="zero">다른 게임과 겹치는 키워드가 아직 없어요.</div>')+
   (ks.length>sh.length?`<div class="dim" style="margin:10px 0 4px">이 게임에만 있는 키워드</div><div class="gkws">${ks.filter(k=>I.kg[k].size<2).map(k=>`<button class="gkw solo" data-k="${esc(k)}">#${esc(k)}</button>`).join('')}</div>`:'');}
 $('gpanel').innerHTML=h;$('gpanel').scrollTop=0;}
// ---------------------------------------------------------------- 손으로 다루기
document.querySelector('.gwrap').addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;
 if(b.dataset.s!==undefined){const s=b.dataset.s;S.secs.has(s)?S.secs.delete(s):S.secs.add(s);go();}
 else if(b.dataset.k!==undefined)focus('kw',b.dataset.k);else if(b.dataset.g!==undefined)focus('game',b.dataset.g);
 else if(b.dataset.d){S.depth=+b.dataset.d;go();}else if(b.hasAttribute('data-home'))focus(null);});
$('gq').addEventListener('input',e=>{S.q=e.target.value;side();});
$('gq').addEventListener('keydown',e=>{if(e.key==='Enter'){const b=document.querySelector('#gkwl [data-k],#ggl [data-g]');if(b)b.click();}});
$('gsolo').onchange=e=>{S.hide=e.target.checked;go();};
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&S.focus&&!/INPUT|TEXTAREA/.test(e.target.tagName)&&!$('modal')?.classList.contains('open'))focus(null);});
const nodeOf=e=>{const g=e.target.closest&&e.target.closest('.nd');return g&&M.nodes.find(n=>n.id===g.dataset.id);};
function showTip(n,e){if(!n){tip.hidden=true;return;}const I=M.I;
 tip.innerHTML=n.t==='kw'?`<b>#${esc(n.l)}</b><div class="m">키워드 · 게임 ${I.kg[n.l]?I.kg[n.l].size:0}개 · 캡처 ${(I.kc[n.l]||[]).length}개</div>`
  :`<b>${esc(n.l)}</b><div class="m">게임 · 캡처 ${vcaps().filter(c=>c.g===n.l).length}개${GI[n.l]&&GI[n.l].sc?' · 점수 '+esc(GI[n.l].sc):''}</div>`;
 tip.hidden=false;const w=tip.offsetWidth,h=tip.offsetHeight;let x=e.clientX+14,y=e.clientY+14;if(x+w>innerWidth-8)x=e.clientX-w-14;if(y+h>innerHeight-8)y=e.clientY-h-14;
 tip.style.left=Math.max(8,x)+'px';tip.style.top=Math.max(8,y)+'px';}
let down=null;
sv.addEventListener('pointerdown',e=>{sv.setPointerCapture(e.pointerId);down={x:e.clientX,y:e.clientY,vx:view.x,vy:view.y,moved:false,n:nodeOf(e)};});
sv.addEventListener('pointermove',e=>{if(down){const dx=e.clientX-down.x,dy=e.clientY-down.y;if(Math.abs(dx)+Math.abs(dy)>4)down.moved=true;
  if(down.moved){view.x=down.vx+dx;view.y=down.vy+dy;place();sv.style.cursor='grabbing';tip.hidden=true;}return;}
 const n=nodeOf(e),id=n?n.id:null;if(id!==S.hover){S.hover=id;draw();}sv.style.cursor=n?'pointer':'grab';showTip(n,e);});
sv.addEventListener('pointerup',e=>{const d=down;down=null;sv.style.cursor='grab';if(!d||d.moved||!d.n)return;const n=d.n;
 if(S.focus&&S.focus.id===n.l&&S.focus.t===n.t){const href=n.t==='kw'?G.kws[n.l]:(GI[n.l]||{}).h;if(href)location.href=href;return;}
 focus(n.t,n.l);});
sv.addEventListener('pointercancel',()=>{down=null;});
sv.addEventListener('pointerleave',()=>{if(!down&&S.hover){S.hover=null;draw();}tip.hidden=true;});
function zoomAt(f,sx,sy){const nk=clamp(view.k*f,.2,4),wx=(sx-W/2-view.x)/view.k,wy=(sy-H/2-view.y)/view.k;view.x+=wx*(view.k-nk);view.y+=wy*(view.k-nk);view.k=nk;place();}
sv.addEventListener('wheel',e=>{e.preventDefault();const r=sv.getBoundingClientRect();zoomAt(Math.exp(-e.deltaY*.0015),e.clientX-r.left,e.clientY-r.top);},{passive:false});
$('zi').onclick=()=>zoomAt(1.25,W/2,H/2);$('zo').onclick=()=>zoomAt(1/1.25,W/2,H/2);$('zf').onclick=()=>fit();
new ResizeObserver(()=>{const w=W;size();if(!w)fit();}).observe(sv);
addEventListener('hashchange',()=>{load();go();});
size();load();go();
})();
"""

# ======================================================================== 도우미


def esc(s) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def page_name(game: str) -> str:
    return f"{game}.html"


def href(game: str) -> str:
    return quote(page_name(game))


def kw_page(name: str) -> str:
    return f"키워드_{name}.html"


def kw_href(name: str) -> str:
    return quote(kw_page(name))


concept_href = kw_href  # 예전 이름


def rel_media(game: str, path: str) -> str:
    return "../Games/" + quote(game) + "/captures/media/" + quote(Path(path).name)


THUMBS = "thumbs"  # _wiki/thumbs/: 카드용 작은 JPG (원본 PNG는 장당 1MB가 넘어서 목록이 무거워진다)
_THUMB_W = 480


def _thumb_name(path: Path) -> str:
    st = path.stat()
    return hashlib.sha1(f"{path.resolve()}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")).hexdigest()[:20] + ".jpg"


def make_thumb(vault: Path, path: str) -> str:
    """원본 그림의 작은 JPG를 _wiki/thumbs/ 에 만들고 파일 이름을 돌려준다. 못 만들면 빈 문자열 (그때는 원본을 쓴다).
    Qt는 처음 만들 때만 불러온다 (위키를 빨리 띄우려고)."""
    if not path:
        return ""
    src = Path(path)
    try:
        name = _thumb_name(src)
    except OSError:
        return ""
    out = vault / WIKI / THUMBS
    if (out / name).exists():
        return name
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        im = QImage(str(src))
        if im.isNull():
            return ""
        if im.width() > _THUMB_W:
            im = im.scaledToWidth(_THUMB_W, Qt.TransformationMode.SmoothTransformation)
        out.mkdir(parents=True, exist_ok=True)
        tmp = out / (name + ".tmp")
        if not im.save(str(tmp), "JPG", 82):
            return ""
        tmp.replace(out / name)
        return name
    except Exception:  # noqa: BLE001  Qt가 없거나 그림이 깨졌으면 원본을 쓴다
        return ""


def thumb_url(vault: Path, path: str) -> str:
    """_wiki 안의 문서에서 쓰는 미리보기 주소 (못 만들면 빈 문자열)."""
    n = make_thumb(vault, path)
    return f"{THUMBS}/{n}" if n else ""


def _when(cid: str) -> str:
    try:
        return datetime.strptime(cid[:15], "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return cid


def josa(word: str, pair: tuple[str, str] = ("와", "과")) -> str:
    """받침이 있으면 pair[1] (과), 없으면 pair[0] (와). 한글이 아니면 '와(과)'."""
    ch = (word or " ").strip()[-1:]
    if "가" <= ch <= "힣":
        return pair[1] if (ord(ch) - 0xAC00) % 28 else pair[0]
    return f"{pair[0]}({pair[1]})"


def plain(text: str, n: int = 90) -> str:
    t = re.sub(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]", lambda m: m.group(2) or m.group(1), text or "")
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"[*#>`]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[:n - 1] + "…"


def read_review(gdir: Path) -> dict:
    p = rs.review_path(gdir)
    if not p.exists():
        return {}
    head, body = rs.split_note(p.read_text(encoding="utf-8"))
    fm = rs.fm_dict(head)
    m = re.search(r"<!-- auto:intro -->\n?(.*?)<!-- /auto:intro -->", body, re.S)
    fm["intro"] = m.group(1).strip() if m else ""
    fm["summary"] = rs.get_review(gdir)["summary"]
    cm = re.search(r"!\[\[([^\]|]+)(?:\|\d+)?\]\]", body)
    fm["cover_file"] = cm.group(1) if cm else ""
    return fm


def cover_url(gdir: Path, info: dict) -> str:
    name = info.get("cover_file") or "cover.jpg"
    if (gdir / name).exists():
        return "../Games/" + quote(gdir.name) + "/" + quote(name)
    if (gdir / "captures" / "media" / name).exists():
        return "../Games/" + quote(gdir.name) + "/captures/media/" + quote(name)
    return ""


def visible_games(vault: Path) -> list[Path]:
    return [g for g in rs.list_games(vault) if not g.name.startswith("_") and rs.review_path(g).exists()]


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


# ======================================================================== 볼트 읽기 (한 번만)

class Ctx:
    def __init__(self, vault: Path):
        self.vault = vault
        self.gdirs = visible_games(vault)
        self.games = {g.name: g for g in self.gdirs}
        self.caps = {g.name: rs.load_captures(g) for g in self.gdirs}
        self.info = {g.name: read_review(g) for g in self.gdirs}
        self.reviews = {g.name: rs.load_reviews(g) for g in self.gdirs}  # 플레이 후 리뷰 원문 (reviews/*.md)
        self.store = {}
        for g in self.gdirs:
            try:
                self.store[g.name] = json.loads((g / "store.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.store[g.name] = {}
        idx: dict[str, list[dict]] = {}
        cdir = vault / rs.CONCEPTS
        if cdir.exists():
            for f in sorted(cdir.glob("*.md")):
                idx.setdefault(f.stem, [])
        for g in self.gdirs:
            for c in self.caps[g.name]:
                for k in c["concepts"]:
                    idx.setdefault(k, []).append(c)
        self.kws = dict(sorted(idx.items()))
        self.kpath = {k: rs.concept_path(vault, k) for k in self.kws}
        self.kdef = {k: rs.concept_definition(p) for k, p in self.kpath.items()}
        self.ksum = {k: (rs.concept_summary(p) if p.exists() else "") for k, p in self.kpath.items()}
        self.krel = {k: rs.concept_related(p) for k, p in self.kpath.items()}
        self.mentions: dict[str, dict[str, str]] = {}  # 대상 이름 → {출처 이름: 종류}
        self.thumbs: set[str] = set()  # 이번에 쓴 미리보기 그림 (나머지는 지운다)
        self.ver = ""  # build_all이 wiki.css·js 내용으로 정한다 (안 바뀐 문서는 다시 쓰지 않도록, 시각을 쓰지 않는다)

    def thumb(self, game: str, path: str) -> str:
        """카드용 작은 그림 주소. 못 만들면 원본."""
        n = make_thumb(self.vault, path)
        if n:
            self.thumbs.add(n)
            return f"{THUMBS}/{n}"
        return rel_media(game, path)

    def resolve(self, name: str) -> tuple[str, str]:
        if name in self.games:
            return "game", href(name)
        if name in self.kws:
            return "kw", kw_href(name)
        return "miss", "new.html#" + quote(name)

    def genres(self, game: str) -> list[str]:
        v = self.info[game].get("genres") or self.store[game].get("genres") or []
        return [str(x) for x in v] if isinstance(v, list) else [str(v)]

    def game_kws(self, game: str) -> set[str]:
        return {k for c in self.caps[game] for k in c["concepts"]}

    def similar(self, game: str) -> list[dict]:
        mk, mg = self.game_kws(game), set(self.genres(game))
        out = []
        for other in self.games:
            if other == game:
                continue
            sk, sg = sorted(mk & self.game_kws(other)), sorted(mg & set(self.genres(other)))
            score = 2 * len(sk) + len(sg)
            if score:
                out.append({"game": other, "kws": sk, "genres": sg, "score": score,
                            "lvl": 3 if score >= 6 else 2 if score >= 3 else 1})
        out.sort(key=lambda d: (-d["score"], d["game"]))
        return out[:6]

    def last_active(self, game: str) -> float:
        g = self.games[game]
        t = _mtime(rs.review_path(g))
        for c in self.caps[game]:
            t = max(t, _mtime(Path(c["path"])))
        return t

    def mention(self, target: str, source: str, kind: str) -> None:
        if target != source:
            self.mentions.setdefault(target, {})[source] = kind


# ======================================================================== 본문 (위키 문법 → HTML, 키워드 각주)

class Doc:
    """한 문서. [[이름]] 링크(파랑=있는 문서, 빨강=없는 문서), 처음 나온 키워드에 각주 번호, 다른 문서 이름 자동 링크."""

    def __init__(self, ctx: Ctx, name: str, kind: str):
        self.ctx, self.name, self.kind = ctx, name, kind
        self.fn: list[str] = []
        self.seen: set[str] = set()
        names = sorted((n for n in list(ctx.games) + list(ctx.kws) if len(n) >= 2 and n != name), key=len, reverse=True)
        alt = "|".join(re.escape(n) for n in names)
        self.rx = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]|\[([^\]]+)\]\((https?://[^)\s]+)\)" + (f"|({alt})" if alt else ""))

    def link(self, name: str, label: str | None = None, fn: bool = True) -> str:
        name = rs.safe_concept(name) if name not in self.ctx.games else name
        kind, h = self.ctx.resolve(name)
        lab = esc(label or name)
        if kind != "miss":
            self.ctx.mention(name, self.name, self.kind)
        if kind == "game":
            return f'<a href="{h}" data-game="{esc(name)}">{lab}</a>'
        if kind == "miss":
            return f'<a class="new" href="{h}" data-miss="{esc(name)}">{lab}</a>'
        s = f'<a href="{h}" data-kw="{esc(name)}">{lab}</a>'
        if fn and name not in self.fn and name != self.name:
            self.fn.append(name)
            n = len(self.fn)
            s += f'<sup class="fn"><a href="#fn-{n}" id="rfn-{n}" data-fn="{n}">[{n}]</a></sup>'
        return s

    def inline(self, text: str) -> str:
        out, pos = [], 0
        for m in self.rx.finditer(text):
            out.append(esc(text[pos:m.start()]))
            pos = m.end()
            if m.group(1):
                name = m.group(1).strip()
                self.seen.add(name)
                out.append(self.link(name, m.group(2)))
            elif m.group(3):
                out.append(f'<a href="{esc(m.group(4))}" target="_blank" rel="noopener">{esc(m.group(3))}</a>')
            else:
                name = m.group(m.lastindex)
                if name in self.seen:
                    out.append(esc(name))
                else:
                    self.seen.add(name)
                    out.append(self.link(name))
        out.append(esc(text[pos:]))
        s = "".join(out)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        return s.replace("\n", "<br>")

    def rich(self, text: str) -> str:
        paras = [p.strip() for p in re.split(r"\n\s*\n", (text or "").strip()) if p.strip()]
        return "".join(f"<p>{self.inline(p)}</p>" for p in paras)

    def footnotes(self) -> str:
        if not self.fn:
            return ""
        rows = []
        for i, k in enumerate(self.fn, 1):
            d = self.ctx.kdef.get(k, "")
            rows.append(f'<div class="f" id="fn-{i}" data-k="{esc(k)}"><a href="#rfn-{i}" data-back="{i}">[{i}]</a> '
                        f'<a class="kw" href="{kw_href(k)}" data-kw="{esc(k)}">{esc(k)}</a>: '
                        + (esc(d) if d else '<span class="zero">정의가 아직 없어요.</span>') + "</div>")
        return f'<div class="fns"><div class="t">{ic("note")}각주 · 키워드 설명</div>{"".join(rows)}</div>'


# ======================================================================== 틀

def nav_html(active: str) -> str:
    def a(key, url, label):
        return f'<a href="{url}" class="{"on" if key == active else ""}">{ic(key)}<span class="t">{label}</span></a>'
    more = (f'<span class="more"><a href="#" data-more>{ic("more")}<span class="t">더 보기</span></a><span class="dd" hidden>'
            f'<a href="board.html">{ic("board")}보드 뷰</a><a href="keywords.html">{ic("keyword")}키워드</a>'
            f'<a href="gallery.html#inbox">{ic("inbox")}미분류함</a></span></span>')
    return a("recentgame", "index.html", "최근 게임") + a("gallery", "gallery.html", "갤러리") + a("graph", "graph.html", "그래프") + more


def shell(ctx: Ctx, title: str, main: str, page: dict, *, active: str = "", toc: list | None = None,
          wide: bool = False, board: bool = False, extra_js: str = "") -> str:
    side = ""
    if not wide and not board:
        rt = ""
        if toc:
            items = []
            for sid, num, t, subs in toc:
                items.append(f'<a href="#{sid}" data-spy="{sid}"><span class="n">{num}.</span>{esc(t)}</a>')
                for ssid, snum, st in subs:
                    items.append(f'<a class="sub" href="#{ssid}" data-spy="{ssid}" data-parent="{sid}"><span class="n">{snum}.</span>{esc(st)}</a>')
            rt = (f'<nav class="box rtoc" aria-label="이 문서의 목차"><h5>목차</h5>{"".join(items)}'
                  f'<a class="top" href="#" data-top>맨 위로</a></nav>')
        side = f'<aside class="side"><div class="box"><h5>{ic("recent")}최근 목록</h5><ol id="recent"></ol></div>{rt}</aside>'
    v = ctx.ver
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} - {SITE}</title><link rel="stylesheet" href="wiki.css?v={v}"></head>
<body>
<header class="hdr"><a class="logo" href="index.html">{ic("logo")}<span class="t">{SITE}</span></a><nav>{nav_html(active)}</nav>
<span class="sp"></span><button class="iconbtn" id="rnd" title="랜덤 문서">{ic("random")}</button>
<label class="search">{ic("search")}<input id="q" placeholder="검색" autocomplete="off" aria-label="게임, 키워드 검색"><div id="sug" hidden></div></label>
<button class="iconbtn" data-claude title="Claude에게 요청">{ic("claude")}</button></header>
<div class="body{' wide' if wide else ' board' if board else ''}">{main}{side}</div>
<div id="pop" hidden></div><div id="lb"><img alt=""><video controls playsinline></video></div>
<script type="application/json" id="pageinfo">{_json(page)}</script>
<script src="site.js"></script><script src="wiki.js?v={v}"></script><script src="app.js?v={v}"></script>
{f"<script>{extra_js}</script>" if extra_js else ""}
</body></html>"""


def h3(num, sid: str, title: str, cnt: str = "", edit: str = "") -> str:
    ed = f'<a class="ed live-only" href="#" data-edit="{edit}" hidden>[편집]</a>' if edit else ""
    return f'<h3 class="s" id="{sid}"><span class="n">{num}.</span>{esc(title)}{cnt}{ed}</h3>'


def acts_html(board_game: str | None, board_on: bool = False) -> str:
    """문서 위 메뉴 상자. 게임 문서와 보드 뷰가 같은 자리에 같은 상자를 둔다 — [보드 뷰]가 토글 (보드에서 누르면 문서로)."""
    if board_on:
        b = (f'<a class="on" id="bvt" href="index.html" aria-pressed="true" title="다시 누르면 게임 문서로 돌아가요">'
             f'{ic("board")}<span>보드 뷰</span></a>')
    elif board_game:
        b = (f'<a href="board.html?game={quote(board_game)}" aria-pressed="false" title="이 게임을 보드 뷰로 보기">'
             f'{ic("board")}<span>보드 뷰</span></a>')
    else:
        b = ""
    org = (f'<button class="live-only" data-act="organize" hidden title="Claude가 미분류 캡처를 나누고, 비어 있는 장르·개요·다른 게임과의 차이를 채워요">'
           f'{ic("inbox")}<span>분류</span></button>' if b else "")
    rv = (f'<button class="live-only" data-act="review" hidden title="플레이를 마친 뒤 리뷰를 쓰면 Claude가 템플릿 칸에 나눠 넣고 그림을 찾아 붙여요">'
          f'{ic("edit")}<span>리뷰 쓰기</span></button>' if b else "")
    return (f'<div class="acts">{b}{rv}{org}'
            f'<button data-claude>{ic("claude")}<span>Claude</span></button>'
            f'<button class="live-only" data-act="history" hidden>{ic("history")}<span>역사</span></button></div>')


def toc_box(toc: list) -> str:
    items = []
    for sid, num, t, subs in toc:
        items.append(f'<li><span class="n">{num}.</span><a href="#{sid}">{esc(t)}</a></li>')
        for ssid, snum, st in subs:
            items.append(f'<li class="sub"><span class="n">{snum}.</span><a href="#{ssid}">{esc(st)}</a></li>')
    return f'<div class="toc"><div class="t">목차</div><ol>{"".join(items)}</ol></div>'


def cap_html(ctx: Ctx, doc: Doc, game: str, c: dict, show_sec: bool = False, show_game: bool = False,
             block: bool = False) -> str:
    """block=True: 게임 문서의 분류 칸 안 블록 (손잡이 · 끌어서 옮기기 · 오른쪽 클릭 메뉴 · 더블클릭 고치기, 서버로 열었을 때만)."""
    img = rel_media(game, c["marked_image"]) if c["marked_image"] else ""
    clip = rel_media(game, c["clip"]) if c.get("clip") and Path(c["clip"]).exists() else ""
    tags = []
    if show_game:
        tags.append(f'<a href="{href(game)}#c{esc(c["id"])}" data-game="{esc(game)}">{esc(game)}</a>')
    if show_sec:
        tags.append(f'<span class="sec" style="background:{SEC_COLORS.get(c["section"], "#999")}">{esc(c["section"])}</span>')
    for k in c["concepts"]:
        tags.append(f'<a href="{kw_href(k)}" data-kw="{esc(k)}">#{esc(k)}</a>')
        ctx.mention(k, doc.name, doc.kind)
    if c["area"]:
        tags.append(f'<span class="zero">{esc(c["area"])}</span>')
    if c["section_by"] in ("manual", "user") and c["section"] != rs.UNSORTED:
        tags.append('<span class="zero">직접 분류</span>')
    comment = esc(c["comment"]) if c["comment"] else '<span class="zero">(의견 없음)</span>'
    rv = bool(c.get("review"))  # 플레이 후 리뷰에서 나온 블록 (그림은 스토어·영상·웹 후보에서)
    memo = c.get("memo") and not rv
    if rv:
        tags.append('<span class="zero">리뷰에서</span>')
    attrs = (f' data-game="{esc(game)}" data-id="{esc(c["id"])}" data-sec="{esc(c["section"])}" data-by="{esc(c["section_by"])}"'
             f' data-raw="{esc(c["comment"])}"' if block else "")
    if rv and block:
        m = re.search(r"-(c\d+)\.jpg$", c.get("marked_image") or "")
        cand = "" if c.get("memo") else (c.get("source_cand") or (m.group(1) if m else ""))
        attrs += (f' data-review="{esc(c["review"])}" data-cand="{esc(cand)}" data-imgby="{esc(c.get("image_by", ""))}"'
                  f' data-srcurl="{esc(c.get("source_url", "") if c.get("source_url", "").startswith("http") else "")}"')
    chip = (f'<span class="src" title="그림 출처">{esc(c.get("source_label"))}</span>' if rv and c.get("source_label") else "")
    acts = ('<span class="ia live-only" hidden><button data-pick>바꾸기</button>'
            + ('<button data-srcopen>출처 열기</button>' if rv and str(c.get("source_url", "")).startswith("http") else "")
            + '<button data-unimg>빼기</button></span>') if rv and block else ""
    if rv and (c.get("memo") or not img):
        media = ('<div class="im add live-only" hidden><button data-pick>+ 그림 넣기</button></div>' if block else "")
    else:
        media = "" if memo or not img else (
            f'<div class="im"><img class="zoom" loading="lazy" src="{ctx.thumb(game, c["marked_image"])}" data-full="{img}"'
            + (f' data-clip="{clip}"' if clip else "") + ' alt="">'
            + ('<span class="p">▶ 영상</span>' if clip else "") + chip + acts + '</div>')
    orig = (f'<details class="orig"><summary>원문</summary><blockquote>{esc(c["quote"])}</blockquote></details>'
            if rv and c.get("quote") else "")
    handle = ('<button class="hd live-only" hidden title="끌어서 다른 분류로 옮기기 · 누르면 메뉴" aria-label="블록 메뉴"></button>'
              if block else "")
    return (f'<div class="cap{" memo" if memo else ""}" id="c{esc(c["id"])}"{attrs}>{handle}{media}'
            f'<div class="tx"><div class="cm">{comment}</div>{orig}<div class="tg">{"".join(tags)}</div>'
            f'<div class="when">{"리뷰" if rv else "메모" if memo else "캡처"} {esc(_when(c["id"]))}<button class="lnk live-only edit-cap" data-game="{esc(game)}" '
            f'data-id="{esc(c["id"])}" hidden>편집</button></div></div></div>')


def backlinks_html(ctx: Ctx, name: str) -> str:
    src = ctx.mentions.get(name, {})
    if not src:
        return ""
    links = []
    for s, kind in sorted(src.items(), key=lambda kv: (kv[1] != "game", kv[0])):
        if kind == "game":
            links.append(f'<a href="{href(s)}" data-game="{esc(s)}">{esc(s)}</a>')
        else:
            links.append(f'<a href="{kw_href(s)}" data-kw="{esc(s)}">{esc(s)}</a>')
    return f'<div class="back">{ic("back")}<b>이 문서를 언급한 문서</b>{" · ".join(links)}</div>'


BACK = "<!--BACKLINKS-->"


# ======================================================================== 게임 문서

def build_game(ctx: Ctx, game: str) -> str:
    gdir, info, store, caps = ctx.games[game], ctx.info[game], ctx.store[game], ctx.caps[game]
    doc = Doc(ctx, game, "game")
    title = info.get("title") or game
    score = rs.fmt_score(info.get("score"))
    genres = ctx.genres(game)

    def join(v):
        return ", ".join(v) if isinstance(v, list) else str(v or "")

    inbox = sum(1 for c in caps if c["section"] == rs.UNSORTED)
    def ied(kind, v):  # 정보 상자 [편집] (서버로 열었을 때만)
        return f' <a class="ed live-only" href="#" data-iedit="{kind}" data-v="{esc(v)}" hidden>[편집]</a>'
    rows = [("장르", ", ".join(doc.link(g, fn=False) for g in genres) + ied("genres", ", ".join(genres))),
            ("개발", esc(join(info.get("developers") or store.get("developers")))),
            ("배급", esc(join(info.get("publishers") or store.get("publishers")))),
            ("출시", esc(info.get("release_date") or store.get("release_date"))),
            ("점수", (f'<span class="score">{score}</span> / 10' if score != "–" else '<span class="zero">아직 없음</span>')
                    + ied("score", "" if score == "–" else score)),
            ("캡처", f"{len(caps)}개" + (f' <span class="zero">(미분류 {inbox})</span>' if inbox else ""))]
    if store.get("store_url"):
        label = "Google Play" if store.get("platform") == "android" else "스팀"
        rows.append(("상점", f'<a href="{esc(store["store_url"])}" target="_blank" rel="noopener">{label}</a>'))
    cov = cover_url(gdir, info)
    infobox = (f'<table class="infobox"><tr><th class="h" colspan="2">{esc(title)}</th></tr>'
               + (f'<tr><td colspan="2" style="padding:0"><img class="zoom" src="{cov}" alt=""></td></tr>' if cov else "")
               + "".join(f'<tr><td class="l">{k}</td><td>{v if v and not v.startswith(" <a class=") else "<span class=zero>-</span>" + (v or "")}</td></tr>' for k, v in rows)
               + "</table>")

    toc, parts, n = [], [], 0

    def sec(sid, t, body, cnt="", edit="", subs=None):
        nonlocal n
        n += 1
        toc.append((sid, n, t, [(s[0], f"{n}.{i}", s[1]) for i, s in enumerate(subs or [], 1)]))
        parts.append(h3(n, sid, t, cnt, edit) + body)
        return n

    sec("s-intro", "개요", doc.rich(info.get("intro")) or
        '<div class="notice empty">게임 소개가 아직 없습니다. 보드 뷰에서 [분류]를 누르면 상점 정보로 채워져요.</div>', edit="intro")
    sec("s-summary", "요약 평가", doc.rich(info.get("summary")) or
        '<div class="notice empty">아직 쓰지 않았습니다. 보드 뷰의 [요약 평가]나 [편집]으로 적어 주세요.</div>', edit="summary")
    order = rs.SECTIONS + ([rs.UNSORTED] if inbox else [])
    for i, s in enumerate(order):
        items = [c for c in caps if c["section"] == s]
        body = (f'<p class="why">{esc(SECTION_TEXT[s])}</p>'
                f'<div class="caps" data-sec="{esc(s)}" data-sid="s-sec{i}">'
                + ("".join(cap_html(ctx, doc, game, c, block=True) for c in items) or '<div class="notice empty">아직 없습니다.<span class="live-only" hidden> 캡처를 찍으면 여기 블록으로 쌓여요. 오른쪽 위 [+ 메모]로 글만 적을 수도 있어요.</span></div>')
                + "</div>")
        if s == rs.UNSORTED:
            body = body.replace('<p class="why">', f'<p class="why"><a href="board.html?game={quote(game)}">보드 뷰에서 분류하기</a> · ', 1)
        memo = f'<a class="ed live-only" href="#" data-memo="{esc(s)}" hidden>[+ 메모]</a>'
        sec(f"s-sec{i}", s, body, f'<span class="cnt">캡처 {len(items)}</span>{memo}')

    sim = ctx.similar(game)
    if sim:
        def lvl(d):
            dots = "".join('<i class="on"></i>' if j <= d["lvl"] else "<i></i>" for j in (1, 2, 3))
            return f'<span class="lvl" title="겹침 점수 {d["score"]}">{dots}</span>'
        none = '<span class="zero">-</span>'
        trs = "".join(
            f'<tr><td>{doc.link(d["game"], fn=False)}</td>'
            f'<td>{", ".join(doc.link(k, fn=False) for k in d["kws"]) or none}</td>'
            f'<td>{", ".join(esc(g) for g in d["genres"]) or none}</td><td>{lvl(d)}</td></tr>'
            for d in sim)
        sim_body = ('<p class="why">키워드와 장르가 겹치는 정도로 자동으로 고릅니다.</p><div class="tblwrap"><table class="sim">'
                    '<tr><th>게임</th><th>겹치는 키워드</th><th>같은 장르</th><th>겹침</th></tr>' + trs + "</table></div>")
    else:
        sim_body = '<div class="notice empty">키워드나 장르가 겹치는 게임이 아직 없어요. 다른 게임도 캡처하고 키워드를 붙이면 여기에 나와요.</div>'
    sec("s-similar", "비슷한 게임", sim_body)

    cmp = rs.get_compare(gdir)
    nn = n + 1
    subs, cbody = [], ""
    for j, (other, text) in enumerate(cmp):
        sid = f"s-cmp-{j}"
        label = f"{other}{josa(other)} 비교"
        subs.append((sid, label))
        cbody += (f'<h4 class="s" id="{sid}"><span class="n">{nn}.{j + 1}.</span><span>{doc.link(other, fn=False)}{josa(other)} 비교</span></h4>'
                  + doc.rich(text))
    if not cmp:
        cbody = ('<div class="notice empty">아직 없어요. 보드 뷰에서 [분류]를 누르면 Claude가 비슷한 게임과 비교해 써요. '
                 '<span class="live-only" hidden>[편집]으로 직접 쓸 수도 있어요.</span></div>')
    sec("s-compare", "다른 게임과의 차이", cbody, edit="compare", subs=subs)

    revs = ctx.reviews.get(game, [])
    last = revs[-1] if revs else None
    if last:
        play = str(info.get("play_status") or last["play_status"] or "")
        pcls = {"완료": "done", "중단": "stop", "플레이 중": "ing"}.get(play, "ing")
        st = {"draft": " · 임시 저장", "pending": " · 정리 대기"}.get(last["state"], "")
        rvbar = (f'<div class="rvbar">' + (f'<span class="pst {pcls}">{esc(play)}</span>' if play else "")
                 + (f'<span class="rsc"><b>{score}</b> / 10</span>' if score != "–" else "")
                 + f'<span class="zero">리뷰 {esc(last["updated"][:10] or last["created"][:10])}{st}</span><span class="sp"></span>'
                 f'<a href="#" data-rv="orig">원문 보기</a><a href="#" class="live-only" data-rv="write" hidden>리뷰 다시 쓰기</a></div>')
    else:
        rvbar = (f'<div class="rvbar empty live-only" hidden><span>플레이를 마쳤다면 <b>리뷰</b>를 써 보세요. Claude가 훅·핵심 재미·장점 같은 칸에 나눠 넣고, '
                 f'스토어·트레일러·유튜브·웹에서 맞는 그림을 찾아 붙여요.</span><button class="btn pri" data-rv="write">{ic("edit")}리뷰 쓰기</button></div>')
    rvbar += '<div class="rvprog" id="rvprog" hidden></div>'
    years = sorted({str(s)[:4] for s in (info.get("sessions") or []) if str(s)[:4].isdigit()})
    cats = [f'<span class="c">{doc.link(g, fn=False)}</span>' for g in genres] + [f'<span class="c">{y}년 플레이</span>' for y in years]
    body = (f'<article class="paper"><div class="dhead"><h1>{esc(title)}</h1>{acts_html(game)}</div>'
            f'<div class="meta">최근 수정 {esc(info.get("updated") or "")}</div>{rvbar}'
            f'<div class="cats"><b>분류</b>{"".join(cats) or "<span class=zero>없음</span>"}</div>'
            f'{infobox}{toc_box(toc)}{"".join(parts)}{doc.footnotes()}{BACK}</article>')
    page = {"type": "game", "game": game, "title": title,
            "reviews": [{k: r[k] for k in ("id", "play_status", "score", "state", "created", "updated", "text")}
                        for r in revs if r["state"] != "draft"]}
    return shell(ctx, title, body, page, toc=toc)


# ======================================================================== 키워드 문서

def related_kws(ctx: Ctx, name: str) -> list[tuple[str, int]]:
    cnt: dict[str, int] = {}
    for c in ctx.kws[name]:
        for k in c["concepts"]:
            if k != name:
                cnt[k] = cnt.get(k, 0) + 1
    for k in ctx.krel.get(name, []):
        if k != name:
            cnt[k] = cnt.get(k, 0) + 0
    return sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))


def build_kw(ctx: Ctx, name: str) -> str:
    caps = ctx.kws[name]
    doc = Doc(ctx, name, "kw")
    games = sorted({c["game"] for c in caps})
    toc, parts, n = [], [], 0

    def sec(sid, t, body, edit="", subs=None):
        nonlocal n
        n += 1
        toc.append((sid, n, t, [(s[0], f"{n}.{i}", s[1]) for i, s in enumerate(subs or [], 1)]))
        parts.append(h3(n, sid, t, "", edit) + body)

    d = ctx.kdef.get(name, "")
    sec("s-def", "정의", doc.rich(d) or '<div class="notice empty">정의가 아직 없어요. 한두 문장으로 쓰면 게임 문서의 각주와 말풍선에 나와요.</div>', edit="kdef")
    subs, gb = [], ""
    for j, g in enumerate(games):
        gc = [c for c in caps if c["game"] == g]
        sid = f"s-g{j}"
        subs.append((sid, g))
        gb += (f'<h4 class="s" id="{sid}"><span class="n">{n + 1}.{j + 1}.</span>{doc.link(g, fn=False)}'
               f'<span class="zero" style="font-size:.7em;font-weight:400">캡처 {len(gc)}</span></h4>'
               '<div class="caps">' + "".join(cap_html(ctx, doc, g, c, show_sec=True) for c in gc) + "</div>")
        ctx.mention(g, name, "kw")
    sec("s-cases", "게임별 사례", gb or '<div class="notice empty">이 키워드가 붙은 캡처가 아직 없어요. 캡처를 편집해서 키워드를 붙여 보세요.</div>', subs=subs)
    s = ctx.ksum.get(name, "")
    sec("s-take", "내 기획에 가져갈 점", doc.rich(s) or '<div class="notice empty">아직 없어요. 사례를 보고 내 기획에 가져갈 점을 적어 보세요.</div>', edit="ksum")
    rel = related_kws(ctx, name)
    rel_body = ('<div class="chips">' + "".join(
        f'<a href="{ctx.resolve(k)[1]}" {"data-kw" if k in ctx.kws else "data-miss"}="{esc(k)}"'
        f'{" class=new" if k not in ctx.kws else ""}>#{esc(k)}{f"<span>{v}</span>" if v else ""}</a>' for k, v in rel) + "</div>"
                if rel else '<div class="notice empty">같은 캡처에 함께 붙은 키워드가 아직 없어요.</div>')
    for k, _ in rel:
        if k in ctx.kws:
            ctx.mention(k, name, "kw")
    sec("s-rel", "관련 키워드", rel_body)
    body = (f'<article class="paper"><div class="dhead"><h1>{esc(name)}</h1>{acts_html(None)}</div>'
            f'<div class="meta">키워드 · 사례 {len(caps)}건 · 게임 {len(games)}개</div>'
            f'<div class="cats"><b>분류</b><span class="c"><a href="keywords.html">키워드</a></span></div>'
            f'{toc_box(toc)}{"".join(parts)}{doc.footnotes()}{BACK}</article>')
    return shell(ctx, name, body, {"type": "kw", "kw": name, "title": name}, toc=toc)


# ======================================================================== 목록 페이지

def _day(ts: float) -> str:
    if not ts:
        return ""
    d = datetime.fromtimestamp(ts)
    return f"{d.month}월 {d.day}일" if d.year == datetime.now().year else d.strftime("%Y-%m-%d")


def game_card(ctx: Ctx, g: str) -> str:
    """게임 하나 = 카드 하나. 표지는 최근 캡처 3장 콜라주 (3장이 안 되면 게임 표지 한 장).
    오른쪽 클릭이나 ⋯ 로 메뉴 (게임 문서 · 보드 뷰 · 휴지통으로)."""
    info, caps = ctx.info[g], ctx.caps[g]
    shots = sorted((c for c in caps if not c.get("memo") and c["marked_image"] and Path(c["marked_image"]).exists()),
                   key=lambda c: c["id"], reverse=True)
    cov = cover_url(ctx.games[g], info)
    if len(shots) >= 3:
        imgs, one, tag = [ctx.thumb(g, c["marked_image"]) for c in shots[:3]], False, ""
    elif cov:
        imgs, one, tag = [cov], True, ("" if shots else "캡처 없음")
    elif shots:
        imgs, one, tag = [ctx.thumb(g, shots[0]["marked_image"])], True, ""
    else:
        imgs, one, tag = [], True, "그림 없음"
    cells = "".join(f'<div class="i"><img loading="lazy" src="{u}" alt=""></div>' for u in imgs) or '<div class="i"></div>'
    if tag:
        cells = cells.replace('</div>', f'<span class="tag">{tag}</span></div>', 1)
    sc = rs.fmt_score(info.get("score"))
    genres = ", ".join(ctx.genres(g))
    cnt = {s: sum(1 for c in caps if c["section"] == s) for s in rs.SECTIONS + [rs.UNSORTED]}
    total = sum(cnt.values())
    dist = "".join(f'<i style="width:{n / total * 100:.1f}%;background:{SEC_COLORS[s]}" title="{esc(s)} {n}"></i>'
                   for s, n in cnt.items() if n) if total else ""
    inbox = cnt[rs.UNSORTED]
    title = info.get("title") or g
    last = ctx.last_active(g)
    return (f'<div class="gk" data-g="{esc(g)}" data-t="{int(last)}" data-caps="{len(caps)}" '
            f'data-score="{"" if sc == "–" else sc}" data-q="{esc((g + " " + title + " " + genres).lower())}">'
            f'<a class="gl" href="{href(g)}"><div class="clg{" one" if one else ""}">{cells}</div>'
            f'<div class="cb"><div class="t"><b>{esc(title)}</b>'
            + (f'<span class="sc">{sc}</span>' if sc != "–" else '<span class="sc no">점수 없음</span>') + '</div>'
            f'<div class="g">{esc(genres) or "장르 없음"}</div><div class="dist" aria-hidden="true">{dist}</div>'
            f'<div class="c"><span>캡처 {len(caps)}' + (f' · <b class="ib">미분류 {inbox}</b>' if inbox else "")
            + f'</span><span>{_day(last)}</span></div></div></a>'
            f'<button class="more live-only" hidden aria-label="{esc(g)} 메뉴" aria-haspopup="menu" title="메뉴">⋯</button></div>')


def build_index(ctx: Ctx) -> str:
    order = sorted(ctx.games, key=lambda g: -ctx.last_active(g))
    total = sum(len(v) for v in ctx.caps.values())
    cards = [game_card(ctx, g) for g in order]
    body = (f'<article class="paper"><div class="dhead"><h1>{SITE}</h1></div>'
            f'<div class="meta">게임 {len(ctx.games)}개 · 캡처 {total}건 · 키워드 {len(ctx.kws)}개</div>'
            f'<div class="welcome"><b><span>{SITE}</span>에 오신 것을 환영합니다!</b><br>'
            f'게임을 하며 남긴 레퍼런스를 게임 문서와 키워드 문서로 모아 둡니다.</div>'
            + h3(1, "s-games", "최근 게임", f'<span class="cnt">{len(order)}개</span>'
                 '<a class="ed live-only" href="#" data-newgame hidden title="캡처 없이 플레이한 게임도 리뷰부터 쓸 수 있어요">[+ 새 게임 리뷰]</a>')
            + (f'<div class="ggrid gks">{"".join(cards)}</div>' if cards else
               '<div class="notice empty">아직 게임이 없습니다. 게임 도서관으로 캡처를 시작해 보세요.</div>')
            + "</article>")
    return shell(ctx, "최근 게임", body, {"type": "index", "title": "최근 게임"}, active="recentgame")


def build_keywords(ctx: Ctx) -> str:
    cards = []
    for k, caps in sorted(ctx.kws.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        games = sorted({c["game"] for c in caps})
        cards.append(f'<a class="kc" href="{kw_href(k)}" data-kw="{esc(k)}"><b>#{esc(k)}</b>'
                     f'<span>{esc(plain(ctx.kdef.get(k, ""), 70)) or "<span class=zero>정의 없음</span>"}</span>'
                     f'<span class="m">사례 {len(caps)}건 · {esc(", ".join(games)) or "게임 없음"}</span></a>')
    body = (f'<article class="paper"><div class="dhead"><h1>키워드</h1></div><div class="meta">{len(ctx.kws)}개</div>'
            '<p class="why" style="margin-top:10px">여러 게임에서 본 같은 주제(예: 피격 연출, 첫 10분 튜토리얼)를 한데 묶어 비교합니다. '
            '캡처를 편집해서 키워드를 붙이면 여기에 생겨요.</p>'
            + (f'<div class="kgrid">{"".join(cards)}</div>' if cards else '<div class="notice empty">아직 키워드가 없습니다.</div>')
            + "</article>")
    return shell(ctx, "키워드", body, {"type": "keywords", "title": "키워드"}, active="keyword")


def build_gallery(ctx: Ctx) -> str:
    """게임별(기본): 게임 카드. 캡처별(#caps, #inbox, #q=…): 캡처 한 장씩 (미분류함·키워드로 찾기)."""
    data, kws = [], set()
    for g in ctx.games:
        for c in ctx.caps[g]:
            if c.get("memo"):
                continue
            clip = rel_media(g, c["clip"]) if c.get("clip") and Path(c["clip"]).exists() else ""
            secs = ""
            if clip:
                m = re.search(r"clip_seconds: ([\d.]+)", Path(c["path"]).read_text(encoding="utf-8"))
                secs = m.group(1) if m else ""
            kws.update(c["concepts"])
            data.append({"id": c["id"], "game": g, "page": href(g), "section": c["section"], "area": c["area"],
                         "img": ctx.thumb(g, c["marked_image"]), "full": rel_media(g, c["marked_image"]),
                         "clip": clip, "secs": secs, "comment": c["comment"],
                         "concepts": c["concepts"], "when": _when(c["id"]), "cpages": {x: kw_href(x) for x in c["concepts"]}})
    data.sort(key=lambda d: d["id"], reverse=True)
    order = sorted(ctx.games, key=lambda g: -ctx.last_active(g))
    chips = "".join(f'<button class="chip" data-sec="{esc(s)}">{esc(s or "전체")}</button>' for s in [""] + rs.SECTIONS + [rs.UNSORTED])
    body = (f'<article class="paper"><div class="g-head"><h1>갤러리</h1><span class="meta" id="gmeta"></span></div>'
            '<div class="g-tools"><input id="fq" type="search" aria-label="검색">'
            '<select id="gsort" data-for="games" aria-label="정렬"><option value="recent">최근 플레이 순</option>'
            '<option value="caps">캡처 많은 순</option><option value="score">점수 높은 순</option><option value="name">이름 순</option></select>'
            '<select id="fg" data-for="caps" hidden aria-label="게임"><option value="">모든 게임</option>'
            + "".join(f"<option>{esc(n)}</option>" for n in order) + "</select>"
            '<select id="fc" data-for="caps" hidden aria-label="키워드"><option value="">모든 키워드</option>'
            + "".join(f"<option>{esc(n)}</option>" for n in sorted(kws)) + "</select>"
            '<span class="seg" role="group" aria-label="보기"><button data-v="games" aria-pressed="true">게임별</button>'
            '<button data-v="caps" aria-pressed="false" title="캡처 한 장씩 보기 (미분류함 · 키워드로 찾기)">캡처별</button></span></div>'
            f'<div class="chips" data-for="caps" hidden>{chips}</div>'
            + (f'<div class="ggrid gks" id="games" data-for="games">{"".join(game_card(ctx, g) for g in order)}</div>' if order else
               '<div class="notice empty" data-for="games">아직 게임이 없습니다. 게임 도서관으로 캡처를 시작해 보세요.</div>')
            + '<div class="notice empty" id="gnone" hidden>찾는 게임이 없어요.</div>'
            '<div class="grid" id="grid" data-for="caps" hidden></div>'
            f'<script type="application/json" id="data">{_json(data)}</script></article>')
    return shell(ctx, "갤러리", body, {"type": "gallery", "title": "갤러리"}, active="gallery", wide=True, extra_js=GALLERY_JS)


def build_graph(ctx: Ctx) -> str:
    games, caps = [], []
    for g in ctx.games:
        sc = rs.fmt_score(ctx.info[g].get("score"))
        games.append({"n": g, "h": href(g), **({"sc": sc} if sc != "–" else {})})
        for c in ctx.caps[g]:
            caps.append({"g": g, "s": c["section"], "t": plain(c["comment"], 90), "k": list(c["concepts"]),
                         "i": ctx.thumb(g, c["marked_image"]) if c["marked_image"] else "",
                         "h": href(g) + "#c" + quote(c["id"])})
    kws = {k: kw_href(k) for k, cs in ctx.kws.items() if cs}
    data = {"games": games, "caps": caps, "kws": kws, "secs": SEC_COLORS}
    body = (f'<article class="paper"><div class="dhead"><h1>그래프</h1></div>'
            f'<div class="meta">키워드나 게임을 고르면 거기에 이어진 것만 남습니다. 분류로 거르면 그 분류의 캡처로 이어진 연결만 봅니다.</div>'
            f'<div class="gwrap"><aside class="gside" aria-label="고르기">'
            f'<h3>찾기</h3><input id="gq" type="search" placeholder="게임·키워드 이름" autocomplete="off">'
            f'<h3>분류로 거르기</h3><div id="gsecs"></div>'
            f'<h3>키워드 <span id="gkwn"></span></h3><div class="glist" id="gkwl"></div>'
            f'<label class="gtg"><input type="checkbox" id="gsolo" checked>한 게임에만 있는 키워드 숨기기</label>'
            f'<h3>게임</h3><div class="glist" id="ggl"></div></aside>'
            f'<section class="gstage"><div id="gcrumb"></div>'
            f'<svg id="gsv" role="img" aria-label="게임과 키워드 연결 그래프"><g id="gvp"></g></svg>'
            f'<div class="notice empty" id="gempty" hidden></div><div id="ghint"></div>'
            f'<div class="gz"><button id="zo" title="축소" aria-label="축소">{ic("zoomout")}</button><output id="zr">100%</output>'
            f'<button id="zi" title="확대" aria-label="확대">{ic("zoomin")}</button>'
            f'<button id="zf" title="한눈에 보기" aria-label="한눈에 보기">{ic("fit")}</button></div></section>'
            f'<aside id="gpanel" aria-live="polite"></aside></div>'
            f'<div id="gtip" hidden></div><script type="application/json" id="gdata">{_json(data)}</script></article>')
    return shell(ctx, "그래프", body, {"type": "graph", "title": "그래프"}, active="graph", wide=True, extra_js=GRAPH_JS)


def build_board(ctx: Ctx) -> str:
    body = (f'<article class="paper"><div class="dhead"><h1 id="bt">보드 뷰</h1>{acts_html(None, board_on=True)}</div>'
            '<div id="board"><div class="zero">불러오는 중…</div></div></article>')
    return shell(ctx, "보드 뷰", body, {"type": "board", "title": "보드 뷰"}, active="board", board=True, extra_js=BOARD_JS)


def build_new(ctx: Ctx) -> str:
    body = (f'<article class="paper"><div class="dhead"><h1 class="red" id="nt">없는 문서</h1></div>'
            '<div class="meta">아직 없는 문서</div>'
            '<div class="notice" style="margin-top:14px">이 문서는 아직 없습니다. 키워드 문서로 만들 수 있어요.</div>'
            f'<p class="live-only" hidden><button class="btn pri" id="ask">{ic("claude")}Claude에게 이 문서 쓰기 요청</button> '
            f'<button class="btn" id="write">{ic("edit")}직접 쓰기</button></p>'
            '<div class="static-only notice empty">문서 만들기는 바탕 화면의 <b>게임 도서관 위키</b>로 열었을 때 쓸 수 있어요.</div>'
            '<div class="edbox" id="wf" hidden><label class="zero" style="font-size:13px;font-weight:700">정의 (한두 문장)</label>'
            '<textarea id="wd" placeholder="예: 공격이 맞는 순간 화면을 아주 짧게 멈춰 무게감을 주는 기법." style="min-height:80px"></textarea>'
            '<label class="zero" style="font-size:13px;font-weight:700">내 기획에 가져갈 점 (나중에 써도 돼요)</label>'
            '<textarea id="ws" style="min-height:80px"></textarea>'
            '<div class="row"><button class="btn pri" id="wsave">문서 만들기</button></div></div></article>')
    return shell(ctx, "없는 문서", body, {"type": "new", "title": "없는 문서"}, extra_js=NEW_JS)


def site_js(ctx: Ctx) -> str:
    games, kws, recent = {}, {}, []
    for g in ctx.games:
        info = ctx.info[g]
        sc = rs.fmt_score(info.get("score"))
        games[g] = {"h": href(g), "c": cover_url(ctx.games[g], info), "s": "" if sc == "–" else sc,
                    "i": plain(info.get("intro") or info.get("summary") or "", 90), "n": len(ctx.caps[g])}
        recent.append([g, href(g), "game", int(ctx.last_active(g) * 1000)])
    for k, caps in ctx.kws.items():
        kws[k] = {"h": kw_href(k), "d": plain(ctx.kdef.get(k, ""), 200), "n": len(caps)}
        t = _mtime(ctx.kpath[k]) if ctx.kpath[k].exists() else 0
        for c in caps:
            t = max(t, _mtime(Path(c["path"])))
        recent.append([k, kw_href(k), "kw", int(t * 1000)])
    recent.sort(key=lambda r: -r[3])
    return "window.SITE=" + json.dumps({"games": games, "kws": kws, "recent": recent[:12]}, ensure_ascii=False) + ";"


# ======================================================================== 전체 만들기

OLD_PAGES = ("stars.html", "concepts.html")


def build_all(vault: Path) -> Path:
    ctx = Ctx(vault)
    sj = site_js(ctx)
    ctx.ver = hashlib.sha1((CSS + WIKI_JS + APP_JS).encode("utf-8")).hexdigest()[:10]  # site.js는 매번 바뀌므로 버전 없이 (서버가 no-store)
    out = vault / WIKI
    out.mkdir(parents=True, exist_ok=True)
    pages: dict[str, str] = {}
    for g in ctx.games:
        pages[page_name(g)] = build_game(ctx, g)
    for k in ctx.kws:
        pages[kw_page(k)] = build_kw(ctx, k)
    for name, text in list(pages.items()):  # 다른 문서를 다 그린 뒤에야 '이 문서를 언급한 문서'를 안다
        target = name[:-5][4:] if name.startswith("키워드_") else name[:-5]
        pages[name] = text.replace(BACK, backlinks_html(ctx, target))
    pages["index.html"] = build_index(ctx)
    pages["keywords.html"] = build_keywords(ctx)
    pages["gallery.html"] = build_gallery(ctx)
    pages["graph.html"] = build_graph(ctx)
    pages["board.html"] = build_board(ctx)
    pages["new.html"] = build_new(ctx)
    assets = {"wiki.css": CSS, "wiki.js": WIKI_JS, "app.js": APP_JS, "site.js": sj}
    for name, text in {**pages, **assets}.items():
        p = out / name
        if not p.exists() or p.read_text(encoding="utf-8") != text:
            p.write_text(text, encoding="utf-8")
    font = base64.b64decode("".join(wiki_font.WOFF2_B64))
    if not (out / "ms.woff2").exists() or (out / "ms.woff2").read_bytes() != font:
        (out / "ms.woff2").write_bytes(font)
    tdir = out / THUMBS
    if tdir.exists():  # 없어진 캡처의 미리보기 정리
        for f in tdir.iterdir():
            if f.name not in ctx.thumbs:
                try:
                    f.unlink()
                except OSError:
                    pass
    for f in out.glob("*.html"):  # 없어진 게임·키워드 문서, 예전 페이지 정리
        if f.name not in pages:
            try:
                f.unlink()
            except OSError:
                pass
    return out / "index.html"


def build_after_sync(vault: Path, gdir: Path | None = None) -> None:
    build_all(vault)


def main() -> int:
    vault = Path(sys.argv[1]) if len(sys.argv) > 1 else rs.default_vault()
    out = build_all(vault)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps({"ok": True, "index": str(out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
