/* 배치 화면 「공용 · 팀 서버가 돌린다」 갈래(이슈 #20223 판 3, 화면 결정서 P1·P4~P6·P10) — `batch._tj_tier_html` 이 그린 칸을 움직인다.
   ① 지난 실행: 타일을 펴거나(데스크톱) 폰 시트가 열리면(`web/batch.js` 시트 open 이 `wdTeamRuns.load` 를 부른다) 칸의 `data-tj-runs`
      주소에서 5줄을 받아 갈아 끼운다. 「이력 20줄 더」는 20줄씩 더 받는다. 못 받으면 사본의 마지막 결과 한 줄을 두고 까닭과 「다시 받기」.
   ② 스위치: 배치 스위치와 같은 `data-bt-sw` 라 유예·되돌리기는 `web/batch.js` 가 한다. 유예 뒤 나갈 폼에 `confirm=1` 을 먼저 싣는다
      (캡처 단계 — batch.js 가 폼 값을 뜨기 전). 스크립트 없이 누르면 끄기는 확인 1단을 거친다.
   ③ 스케줄 편집: 「요일·시각 / 분마다」 고르기와 간격 안내(`batch._tj_marks` 와 같은 글).
   주소 글자는 두지 않는다 — 화면이 그린 칸에서 읽는다. */
(function(W){
  var RUNS_FIRST=5,RUNS_MORE=20,RUNS_MAX=200;
  function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function ic(n){return '<span class="msr" aria-hidden="true">'+n+'</span>';}
  function md(t){return esc(String(t||'').slice(5,16).replace('T',' '));}
  function hm(t){return esc(String(t||'').slice(11,16));}
  function took(a,b){
    var x=Date.parse(a),y=Date.parse(b);if(isNaN(x)||isNaN(y))return '';
    var s=Math.max(0,Math.round((y-x)/1000));
    return s>=3600?Math.floor(s/3600)+'시간 '+Math.floor(s%3600/60)+'분':s>=60?Math.floor(s/60)+'분':'1분 안';
  }
  var WORD={ok:'성공',fail:'실패',timeout:'시한 넘김',missed:'놓침',running:'도는 중'};
  /* 지난 실행 한 줄(P6) — 시작 · 끝 · 걸린 시간 · 종료 코드. 실패 줄만 출력 꼬리를 접어 싣고, `open` 이면 펴 둔다(가장 최근 실패) */
  function li(r,open){
    var res=r.result,now=r.kind==='now'?' · 지금 실행':'';
    if(res==='running')return '<li class="idle">'+ic('progress_activity')+'<time>'+md(r.started_at)+'</time><b>도는 중</b>'+
      '<span class="bt-d">끝나면 결과와 출력 꼬리가 여기 선다'+now+'</span></li>';
    if(res==='missed')return '<li class="bad">'+ic('report_problem')+'<time>'+md(r.slot||r.started_at)+'</time><b>놓침</b>'+
      '<span class="bt-d">실행기가 서버에 닿지 못해 돌지 않았다 — 다음 차례에 몰아 돌리지 않는다</span></li>';
    var t=took(r.started_at,r.ended_at),code=r.exit_code==null?'':' · 종료 코드 '+esc(r.exit_code);
    var d=(r.ended_at?hm(r.ended_at)+' 끝':'')+(t?' · '+t:'')+code+now;
    if(res==='ok')return '<li class="ok">'+ic('check_circle')+'<time>'+md(r.started_at)+'</time><b>성공</b><span class="bt-d">'+d+'</span></li>';
    var out='',tail=String(r.tail||'').replace(/\s+$/,'');
    if(tail){var n=tail.split('\n').length;
      out='<details class="bt-out"'+(open?' open':'')+'><summary>'+ic('terminal')+'<span>출력 꼬리 '+n+'줄</span></summary><pre>'+esc(tail)+'</pre></details>';}
    return '<li class="bad">'+ic('report_problem')+'<time>'+md(r.started_at)+'</time><b>'+(WORD[res]||esc(res))+'</b><span class="bt-d">'+d+'</span>'+out+'</li>';
  }
  /* 받은 줄들 → 칸 안 HTML. `limit` 만큼 왔으면 더 있을 수 있어 「이력 20줄 더」를 단다(상한 RUNS_MAX) */
  function list(runs,limit){
    if(!runs.length)return '<p class="bt-none">아직 실행 기록이 없다</p>';
    var fb=-1;for(var i=0;i<runs.length;i++){if(runs[i].result==='fail'||runs[i].result==='timeout'){fb=i;break;}}
    var h='<ul class="bt-runs">'+runs.map(function(r,i){return li(r,i===fb);}).join('')+'</ul>';
    if(runs.length>=limit&&limit<RUNS_MAX)h+='<p class="bt-hm"><button type="button" class="bt-b" data-hist-more="'+(limit+RUNS_MORE)+'">'+
      ic('history')+'이력 20줄 더</button><span class="bt-d">팀 서버가 든 실행 이력에서 받는다</span></p>';
    return h;
  }
  function err(msg){
    return '<p class="bt-herr">'+ic('warning')+'<span>그 앞 이력을 못 받았다 — '+esc(msg||'팀 서버에 닿지 않는다')+'. 위 한 줄은 받아 둔 마지막 결과다</span>'+
      '<button type="button" class="bt-b" data-hist-retry data-keep-label="next">'+ic('refresh')+'다시 받기</button></p>';
  }
  /* 간격 안내(P4) — 0시부터 n분마다 서는 한 시간 안의 분들. 여덟을 넘으면 앞 셋 … 끝(한 시간 n번) */
  function marks(n){
    n=+n;if(!(n>0))return '';
    if(n>=60)return n===60?'매시 :00 에 돈다':'0시부터 '+n+'분마다 돈다';
    var m=[];for(var x=0;x<60;x+=n)m.push(':'+(x<10?'0':'')+x);
    return (m.length>8?m.slice(0,3).join(' · ')+' … '+m[m.length-1]+'(한 시간 '+m.length+'번)':m.join(' · '))+' 에 돈다';
  }
  W.wdTeamRuns={li:li,list:list,err:err,marks:marks};
  if(typeof document==='undefined'||!document.addEventListener)return;

  function fetchRuns(sec,limit){
    var url=sec.getAttribute('data-tj-runs');if(!url)return;
    if(!sec.hasAttribute('data-tj-first'))sec.setAttribute('data-tj-first',sec.innerHTML);   /* 사본의 마지막 결과 한 줄(못 받을 때 남긴다) */
    var h3=sec.querySelector('h3'),head=h3?h3.outerHTML:'';
    var busy=sec.querySelector('[data-hist-more],[data-hist-retry]');
    if(busy){busy.disabled=true;busy.innerHTML=ic('progress_activity')+'받는 중';}
    else sec.insertAdjacentHTML('beforeend','<p class="bt-none bt-hload" data-tj-load>'+ic('progress_activity')+'<span>팀 서버에서 지난 실행을 받는 중</span></p>');
    fetch(url+(url.indexOf('?')<0?'?':'&')+'limit='+limit,{credentials:'same-origin',headers:{'Accept':'application/json'}})
      .then(function(r){return r.json();})
      .then(function(o){
        if(o&&o.ok){sec.innerHTML=head+list(o.runs||[],limit);return;}
        sec.innerHTML=sec.getAttribute('data-tj-first')+err(o&&o.msg);
      },function(){sec.innerHTML=sec.getAttribute('data-tj-first')+err('');});
  }
  function load(root){
    Array.prototype.forEach.call((root||document).querySelectorAll('[data-tj-hist]:not([data-tj-got])'),function(sec){
      sec.setAttribute('data-tj-got','');fetchRuns(sec,RUNS_FIRST);
    });
  }
  W.wdTeamRuns.load=load;
  /* 데스크톱 — 타일을 펴면(접이 toggle 은 거품이 없어 캡처로 듣는다) */
  document.addEventListener('toggle',function(e){
    var d=e.target;if(!d||!d.open||!d.matches||!d.matches('.bt-tm>details'))return;load(d);
  },true);
  document.addEventListener('click',function(e){
    var b=e.target&&e.target.closest&&e.target.closest('[data-hist-more],[data-hist-retry]');if(!b)return;
    var sec=b.closest('[data-tj-hist]');if(!sec)return;
    e.preventDefault();
    var m=+b.getAttribute('data-hist-more')||RUNS_FIRST;fetchRuns(sec,m);
  });
  /* 스위치 — 유예 뒤 나갈 값에 확인을 싣는다(배치 스위치의 submit 처리보다 먼저) */
  document.addEventListener('submit',function(e){
    var f=e.target;if(!f||!f.hasAttribute||!f.hasAttribute('data-tj-sw')||(f.elements&&f.elements.confirm))return;
    var c=document.createElement('input');c.type='hidden';c.name='confirm';c.value='1';f.appendChild(c);
  },true);
  /* 스케줄 편집 — 「요일·시각 / 분마다」 고르기와 간격 안내 */
  document.addEventListener('change',function(e){
    var t=e.target,f=t&&t.closest&&t.closest('form');if(!f)return;
    if(t.hasAttribute('data-kind-pick'))Array.prototype.forEach.call(f.querySelectorAll('[data-kind]'),function(b){b.hidden=b.getAttribute('data-kind')!==t.value;});
    if(t.hasAttribute('data-iv-n')){var h=f.querySelector('[data-iv-hint]');if(h)h.textContent=marks(t.value);}
  });
})(typeof window!=='undefined'?window:this);
