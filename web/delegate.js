/* 맡길 거리(이슈 #1228) — 「나머지 N건 보기」 펼침, 확인 줄의 체크 수·Enter·Esc, 목록을 서버가 다시 그린 것으로 바꿔 끼우기
   (계획 D7). 위임 이벤트만 쓴다 — 목록이 바뀌어 끼워져도 산다.
   행은 누르는 자리 하나다(이슈 #2308 판단 4·5) — 행을 누르면 폰은 상세 시트, 데스크톱은 오른쪽 판이 열리고(공용 부품
   web/rowpanel.js, 이 파일보다 먼저 실린다) 거기서 맡기기·정리하러·나중에·이슈 열기를 누른다. 판은 행의 원래 폼을 누르므로
   제출 처리는 여기 하나다.
   맡기기(판단 14) — 확인 창 없이 행을 접고 「#N 맡김 — 10초 뒤 세션을 띄운다」 + 되돌리기, 10초 뒤에 보낸다. 지연·되돌리기·
   화면을 떠나면 바로 보내기(sendBeacon)·다음 동작이 오면 앞 것을 바로 보내기는 공통 엔진 `esqSwipe.defer`(web/swipe.js) 몫이다.
   폰 왼쪽 밀기(판단 13) — 세 묶음 모두 「나중에」(10초 유예). 오른쪽 밀기는 없다(맡기기는 세션을 띄우는 바깥 영향).
   서버가 맡기기를 거절하면(세션을 못 띄우는 저장소 등, 이슈 #20028) 그 화면의 까닭을 알림으로 말하고 목록을 다시 받는다.
   보낸 것은 화면 위 「방금 처리」 줄에 남긴다. 자동 갱신은 없다. 엔진이 없으면(스크립트 일부만 실렸다) 폼은 평범한 POST 로 간다. */
(function(){
  if(window._dlg)return;window._dlg=1;
  var S=window.esqSwipe;
  function root(){return document.querySelector('.dlg-l');}
  function refresh(){
    var r=root(),src=r&&r.getAttribute('data-src');if(!src)return Promise.resolve();
    return fetch(src,{credentials:'same-origin'}).then(function(x){
      if(!x.ok)throw new Error(x.status);return x.text();
    }).then(function(h){
      var t=document.createElement('template');t.innerHTML=h;
      var n=t.content.firstElementChild;if(!n)return;
      r.replaceWith(n);
    }).catch(function(){});
  }
  /* 「방금 처리」 줄(결정 32·53) — 그림·목록은 공통 web/recent_done.js(`window.esqRecent`, 이 파일보다 먼저 실린다) */
  function recentAdd(iid,kind){if(window.esqRecent)window.esqRecent.add(iid,kind);}

  /* 거절 화면(서버의 경고 상자) → 「제목 — 까닭」. 상자가 없으면 빈 글 — 엔진의 글이 선다 */
  function why(html){
    var a=new DOMParser().parseFromString(html,'text/html').querySelector('.alert');if(!a)return '';
    [].forEach.call(a.querySelectorAll('.msr,.why'),function(x){x.remove();});
    var b=a.querySelector('b'),t=b?b.textContent.trim():'';if(b)b.remove();
    return [t,a.textContent.trim()].filter(Boolean).join(' — ');
  }

  var ACT={give:{label:'맡기기',icon:'outbox',cls:'go'},later:{label:'나중에',icon:'snooze',cls:'put'}};
  /* 폼 하나를 10초 유예로 — 행(데스크톱 표 행·폰 줄 어느 쪽이든 폼을 품은 `.rp-row`)을 접는다 */
  function deferForm(row,f,name){
    var id=row.getAttribute('data-id')||f.getAttribute('data-id')||'',sec=row.closest('.dlg-sec'),u=f.querySelector('input[name=until]');
    var text=name==='give'?'#'+id+' 맡김 — 10초 뒤 세션을 띄운다':'#'+id+' 나중에 — '+(u?u.value.slice(5):'')+' 까지 보관';
    S.defer(f,{row:row,text:text,sentText:'#'+id+' '+ACT[name].label+' — 이미 보냈다',nums:[sec&&sec.querySelector('h2 .cnt')],
      card:null,why:function(h){var t=why(h);return t&&'#'+id+' '+t;},onFail:function(){if(!S.pending())refresh();},onSent:function(how){
        recentAdd(id,name);
        if(how!=='beacon'&&!S.pending())refresh();   /* 서버 값으로 맞춘다 — 기다리는 것이 없을 때만(있으면 접힌 줄이 되살아난다) */
      }});
  }
  document.addEventListener('submit',function(e){
    var f=e.target;
    if(!S||e.defaultPrevented||!f.matches||!f.matches('.dlg form.dlg-give, .dlg form.dlg-later'))return;
    var row=f.closest('.rp-row');if(!row)return;
    e.preventDefault();
    deferForm(row,f,f.matches('.dlg-give')?'give':'later');
  });
  document.addEventListener('click',function(e){
    var t=e.target;
    var m=t.closest&&t.closest('[data-act=more]');
    if(m&&m.closest('.dlg')){
      e.preventDefault();
      var sec=m.closest('.dlg-sec');
      if(sec){
        sec.classList.add('dlg-open');
        sec.querySelectorAll('.dlg-morebar').forEach(function(x){x.remove();});
        sec.querySelectorAll('.dlg-morebtn').forEach(function(x){x.remove();});
      }
    }
  });
  /* 체크한 이슈들(`{key, name, picked}`) → 몇 건이고 어느 저장소인가(pan2 결정 79). 저장소가 둘 이상이면 `split` 이 많은 순으로 센 글이고,
     하나면 `key` 다. `none` 은 모두 안 고른 것인가 — 서버 `delegate_view._bundle_place` 와 같은 규칙이다 */
  function plan(items){
    var seen=[],by={};
    items.forEach(function(x){
      var k='k'+x.key;
      if(!by[k]){by[k]={key:x.key,name:x.name,n:0};seen.push(by[k]);}
      by[k].n++;
    });
    var split=seen.length>1?seen.slice().sort(function(a,b){return b.n-a.n;}).map(function(r){return r.name+' '+r.n+'건';}).join(' · '):'';
    return {n:items.length,split:split,key:seen.length===1?seen[0].key:null,none:!items.some(function(x){return x.picked;})};
  }
  window.esqBundle={plan:plan};
  function count(form){
    var b=form.querySelector('button[type=submit][data-min]');if(!b)return;
    var p=plan([].map.call(form.querySelectorAll('input[type=checkbox][name=ids]:checked'),function(c){
      return {key:c.getAttribute('data-repo'),name:c.getAttribute('data-name'),picked:c.hasAttribute('data-picked')};
    })),stop=!!p.split,box=form.querySelector('[data-dlg-split]');
    [].forEach.call(form.querySelectorAll('[data-dlg-at]'),function(d){
      var on=d.getAttribute('data-dlg-at')===p.key&&d.hasAttribute('data-none')===p.none;
      d.hidden=!on;if(on&&d.hasAttribute('data-stop'))stop=true;
    });
    if(box){box.hidden=!p.split;if(p.split)box.querySelector('p>span').textContent=p.split;}
    var lab=b.querySelector('span:not(.msr)');if(lab)lab.textContent=p.n+'건 묶어 맡기기';
    b.disabled=stop||p.n<parseInt(b.dataset.min||'2',10);
  }
  function onPick(e){var f=e.target.closest&&e.target.closest('form.dlg-cf');if(f)count(f);}
  document.addEventListener('change',onPick);
  document.addEventListener('input',onPick);
  /* 뒤로 가기로 돌아오면 브라우저가 체크를 되살린다 — 되살린 뒤의 값으로 다시 센다 */
  window.addEventListener('pageshow',function(){setTimeout(function(){[].forEach.call(document.querySelectorAll('form.dlg-cf'),count);},0);});
  document.addEventListener('keydown',function(e){
    var t=e.target;
    if(!t.matches||!t.matches('form.dlg-cf input[type=checkbox]'))return;
    var f=t.closest('form.dlg-cf');
    if(e.key==='Enter'){
      e.preventDefault();
      var b=f.querySelector('button[type=submit]');
      if(b&&!b.disabled)f.requestSubmit(b);
    }else if(e.key==='Escape'){
      var c=f.querySelector('[data-act=cancel]');
      if(c&&!e.defaultPrevented){e.preventDefault();location.href=c.href;}   /* 앞 층이 받은 Esc 는 비킨다(이슈 #20292) */
    }
  });
  /* 폰 줄 왼쪽 밀기(폰 판정일 때만, 엔진 몫) — 표식은 서버가 다는 줄의 `data-swipe-l="later"`, 그 폼은 줄 안 `form[data-sw="later"]` */
  if(S)S.bind('.dlg-plist','.dlg-prow[data-swipe-l]',function(row,dir){
    if(dir!=='l')return null;
    var f=row.querySelector('form[data-sw="later"]');if(!f)return null;
    var a=ACT.later;
    return {label:a.label,icon:a.icon,cls:a.cls,run:function(){if(window.esqRowPanel)esqRowPanel.swiped();deferForm(row,f,'later');}};
  });
  /* 첫 행 힌트 — 세션당 한 번, 첫 왼쪽 밀기(나중에) 줄 */
  if(S)S.hint('.dlg-plist .dlg-prow[data-swipe-l]');

  /* 확인 줄이 편 채 그려졌으면(`?bundle=`) 보이는 쪽의 첫 체크 칸으로 데려간다 — Enter·Esc 가 바로 먹게 */
  var cfs=document.querySelectorAll('form.dlg-cf');
  for(var i=0;i<cfs.length;i++){
    if(cfs[i].offsetParent===null)continue;
    var c=cfs[i].querySelector('input[type=checkbox]');
    if(c){cfs[i].scrollIntoView({block:'center'});c.focus({preventScroll:true});}
    break;
  }
})();
