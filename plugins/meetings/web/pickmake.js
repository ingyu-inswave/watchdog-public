/* 「아이디어」에서 고른 것을 몇 건으로 만드나(이슈 #20897 판 2) — `web/thoughts.js` 가 쓰는 셋이고, 서버 쪽은 `thoughts_make.py` 다.
   - `count` 는 누르기 전에 말하는 건수다. 서버(`ideabatch.start`)가 묶는 수와 같아야 해서 `tests/test_thoughts_make.py` 가 둘을 견준다.
   - `room` 은 지금 세션이 몇 뜰 수 있나다. 고르는 동안만 다시 잰다.
   - `strip` 은 지우기까지의 줄(`wdMake.soon`)을 목록에 세운다. 줄이 정말 화면에 있을 때만 「봤다」를 보낸다 — 그때부터 센다. */
(function(){
  var W=window,D=document;

  /* ── 몇 건이 되나 ── `xs` 는 고른 것 `[id, 이름, 때, 갈래, [이슈], 코드]` 이고 코드는 `x`(만들 수 없다) 나 이미 있는 글의 uid 다. `jobs` 는 안 끝난 묶음
     `[하나씩인가, 고른 것, 남은 건, 처음 건수]` — 같은 것을 고르면 서버가 그 묶음을 준다. `k` 는 따로 만들 때 서로 다른
     글의 수(둘이 안 되면 견줄 것이 없다), `write` 는 글 쓰는 세션이 뜨나다 */
  function fits(x){return x[3]!==0&&x[5]!=='x';}
  function count(xs,jobs,raw){
    var use=xs.filter(fits),has={},n=0,fresh=false;
    use.forEach(function(x){
      var key=x[3]===2?x[0]:x[5]||x[0];
      if(!has[key]){has[key]=1;n++;}
      if(x[3]!==2&&!x[5]&&!raw)fresh=true;
    });
    function same(many){
      return jobs.filter(function(j){
        return (j[0]===many||xs.length===1)&&j[1].length===xs.length&&xs.every(function(x){return j[1].indexOf(x[0])>=0;});
      })[0];
    }
    function side(many,k){var j=same(many);return j?{n:j[2],first:j[3],write:false}:{n:k,first:k,write:fresh};}
    return {skip:xs.length-use.length,k:n,each:side('each',n),one:side('one',n?1:0)};
  }

  /* ── 지금 몇 개가 뜰 수 있나 ── 물은 답이 오면 `done()`. 못 물으면 모르는 것으로 친다 */
  function room(done){
    var now=null,at=0,asking=false;
    return function(){
      if(asking||now&&Date.now()-at<10000)return now;
      asking=true;
      fetch((W.WD_BASE||'')+'/thoughts/make/room',{credentials:'same-origin',cache:'no-store'}).then(function(r){
        if(!r.ok)throw new Error(r.status);
        return r.json();
      }).catch(function(){return {state:'unknown',free:null,until:''};}).then(function(j){asking=false;now=j;at=Date.now();done();});
      return now;
    };
  }

  /* ── 지우기까지의 줄 ── `o.hidden()` 이 참이면 다른 것이 줄을 덮고 있다. `o.changed(지금)` 은 줄의 상태가 바뀔 때 부른다 */
  function strip(host,o){
    var seeing={},on=false,s,GONE=10000;
    function all(r){return Array.prototype.slice.call(r.querySelectorAll('.im-soon'));}
    function at(bid){return all(host).filter(function(e){return e.dataset.bid===bid;})[0];}
    function put(bid,html){
      var t=D.createElement('template'),old=at(bid);
      t.innerHTML=html||'';
      if(!old)return;
      if(t.content.firstElementChild)old.replaceWith(t.content.firstElementChild);else old.remove();
      s.sync();
    }
    function look(){
      if(!on||D.visibilityState!=='visible'||o.hidden())return;
      all(host).forEach(function(e){
        var bid=e.dataset.bid;
        if(e.dataset.soon!=='new'||seeing[bid])return;
        seeing[bid]=1;
        o.post('/thoughts/make/'+bid,{do:'seen'}).then(function(r){return r.json();}).then(function(j){
          delete seeing[bid];
          if(j.strip!==undefined)put(bid,j.strip);
        }).catch(function(){delete seeing[bid];});      /* 다음에 다시 받을 때 또 본다 */
      });
    }
    /* 다시 받은 목록의 줄. 세던 것은 그대로 세고(줄을 갈면 누르던 단추가 사라진다), 서버가 안 싣는 것은 방금 바뀐 것이라 둔다 */
    function take(nu,quiet){
      var has={};
      (nu?all(nu):[]).forEach(function(e){
        var old=at(e.dataset.bid);
        has[e.dataset.bid]=1;
        if(!old)host.insertBefore(e,host.querySelector('.im-hear'));
        else if(old.dataset.soon!==e.dataset.soon)old.replaceWith(e);
      });
      all(host).forEach(function(e){
        var bid=e.dataset.bid,st=e.dataset.soon;
        if(has[bid])return;
        if(st==='new'||quiet&&st!=='count')e.remove();
        else if(st==='count'&&s.rows[bid])s.rows[bid].end=0;        /* 다른 창이 남겨 두었거나 벌써 지웠다 — 지금 묻는다 */
      });
      s.sync();look();
    }
    s=W.wdMake.soon(host,{token:o.token,say:o.say,changed:function(bid,st){
      if(st==='done')setTimeout(function(){var e=at(bid);if(e&&e.dataset.soon==='done'){e.remove();s.sync();}},GONE);
      o.changed(st);
    }});
    if(W.IntersectionObserver)new IntersectionObserver(function(es){on=es[es.length-1].isIntersecting;look();}).observe(host);      /* 단계 칸이 숨거나 밀려나 있으면 안 본 것이다 */
    return {take:take,look:look};
  }

  W.wdPick={count:count,fits:fits,room:room,strip:strip};
})();
