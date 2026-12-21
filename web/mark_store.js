/* 쓰는 마크의 브라우저 저장(이슈 #20568 판 1) — `window.wdMarkStore`. 화면이 바뀌어도, 다른 칸이나 창에서도 쓰던 마크를 잇는다.
   글과 좌표는 `localStorage['wd.mark'+WD_BASE]` 한 자리, 그림은 IndexedDB `watchdog-mark` 의 `pics` 에 둔다. 대화 작성 줄이 쓰는
   `watchdog-talk` 는 만지지 않는다. 값의 꼴은 plans/2026-12-21-cross-mark-20568-p1-plan.md 「계약 2」가 정본이다.
   이 파일은 화면을 만지지 않고, 실리는 것만으로는 저장에 쓰지 않는다(모든 화면과 별도 창이 web/mark.js 바로 앞에 싣는다).

   - 같은 출처의 문서 여럿이 한 저장을 쓴다. 그래서 값을 들고 있지 않고 부를 때마다 다시 읽는다. `update` 는 읽고 바로 쓴다(사이에 기다림이 없다).
   - 차례는 자리 먼저, 그림 나중이다. `putPic` 은 저장이 모르는 마크의 그림을 안 받고, 적는 사이에 임자가 사라졌으면 도로 지운다.
   - 저장이 막힌 문서(리포트 창의 CSP, 비공개 창, 꽉 찬 저장소)는 이 문서의 메모리로 물러난다. 부른 쪽으로 던지지 않는다. */
(function(){
  if(window.wdMarkStore)return;
  var WDB=window.WD_BASE||'',KEY='wd.mark'+WDB,PRE=WDB+'|';
  var DAY=24*3600e3,GRACE=10*60e3,WAIT=5000,SWEEP=3000;
  var mem=null,seen=null;          /* 메모리로 물러난 값과, 그때 저장에 있던 글자 */
  var probed=null,picBad=false;    /* 써 본 결과, 그림을 못 적은 적이 있나 */
  var pics={},ears=[],last;

  function rand(){return Date.now().toString(36)+Math.random().toString(36).slice(2,10)+Math.random().toString(36).slice(2,6);}
  function copy(v){return v==null?null:JSON.parse(JSON.stringify(v));}

  /* ── 글과 좌표 */
  function raw(){try{return window.localStorage.getItem(KEY);}catch(x){return undefined;}}   /* undefined = 못 읽는다 */
  function decode(r){
    if(r==null)return null;
    try{var s=JSON.parse(r);return s&&s.v===1?s:null;}catch(x){return null;}
  }
  function good(m){return !!m&&typeof m.id==='string'&&!!m.id&&Array.isArray(m.places)&&Array.isArray(m.screens);}
  function parse(r){
    var s=decode(r)||{},d=s.drop;
    return {v:1,mark:good(s.mark)?s.mark:null,drop:d&&good(d.mark)&&Date.now()-d.t<=DAY?d:null,asked:typeof s.asked==='string'?s.asked:''};
  }
  /* 물러난 뒤에 저장의 글자가 바뀌었으면 다른 문서가 쓴 것이다 — 그쪽을 따른다. 안 그러면 거기서 담은 마크가 여기서 되살아난다 */
  function load(){
    var r=raw();
    if(mem){if(r===seen)return parse(JSON.stringify(mem));mem=null;}
    return parse(r);
  }
  function save(s,before){
    var str=JSON.stringify(s);
    try{window.localStorage.setItem(KEY,str);}
    catch(x){mem=s;seen=raw();return;}
    mem=null;if(probed===false)probed=true;     /* 꽉 찼던 저장소에 자리가 났다 */
    if(before===last)last=str;     /* 놓친 남의 변화가 있으면 그대로 두어 다음 `look` 이 알린다 */
  }
  function update(fn){
    var before=raw(),s=load(),all=JSON.stringify(s),mark=JSON.stringify(s.mark),out=fn(s);
    if(JSON.stringify(s)===all)return out;     /* 안 바뀌었으면 안 쓴다 — `on` 안에서 불러도 두 문서가 서로를 계속 깨우지 않는다 */
    if(s.mark&&JSON.stringify(s.mark)!==mark)s.mark.t=Date.now();
    save(copy(s),before);
    return out;
  }
  function holder(s,id){return s.mark&&s.mark.id===id?s.mark:s.drop&&s.drop.mark.id===id?s.drop.mark:null;}
  function known(id){return !!holder(load(),id);}

  /* ── 그림. 값은 {b: Blob, t: 적은 때} */
  function pk(id,n){return PRE+id+'|'+n;}
  /* 트랜잭션 하나. 던지지 않고 {ok, val} 로 끝난다. 답이 없는 IndexedDB 에 보내기가 매달리지 않게 `WAIT` 뒤에는 못 쓴 것으로 본다 */
  function idb(mode,work){
    return new Promise(function(res){
      var done=false,box={ok:false,val:null},tm;
      function fin(ok){if(done)return;done=true;clearTimeout(tm);if(!ok)picBad=true;box.ok=ok;res(box);}
      tm=setTimeout(function(){fin(false);},WAIT);
      try{
        var rq=window.indexedDB.open('watchdog-mark',1);
        rq.onupgradeneeded=function(){var d=rq.result;if(!d.objectStoreNames.contains('pics'))d.createObjectStore('pics');};
        rq.onerror=function(){fin(false);};
        rq.onsuccess=function(){
          var db=rq.result;
          if(done){db.close();return;}
          try{
            var t=db.transaction('pics',mode);
            t.oncomplete=function(){db.close();fin(true);};
            t.onabort=t.onerror=function(){db.close();fin(false);};
            work(t.objectStore('pics'),box);
          }catch(x){db.close();fin(false);}
        };
      }catch(x){fin(false);}
    });
  }
  function rm(k){delete pics[k];return idb('readwrite',function(os){os['delete'](k);}).then(function(r){return r.ok;});}
  function putPic(id,n,blob){
    var k=pk(id,n);
    if(!known(id))return Promise.resolve(false);
    /* 메모리로 물러난 마크는 다른 문서가 모른다. 그림만 적으면 그쪽 치우기에 지워지니 함께 메모리에 둔다 */
    var put=mem?Promise.resolve({ok:false}):idb('readwrite',function(os){os.put({b:blob,t:Date.now()},k);});
    return put.then(function(r){
      if(!known(id)){rm(k);return false;}
      if(r.ok){delete pics[k];return true;}
      rm(k);                       /* 다시 찍은 것을 못 적었으면 옛 그림도 지운다 — 다른 문서가 옛 그림을 보내지 않게 */
      pics[k]=blob;
      return true;
    });
  }
  function getPic(id,n){
    var k=pk(id,n);
    if(pics[k])return Promise.resolve(pics[k]);
    return idb('readonly',function(os,box){var q=os.get(k);q.onsuccess=function(){box.val=q.result;};})
      .then(function(r){return r.ok&&r.val&&r.val.b||null;});
  }
  /* `pick(열쇠의 마크 id, 열쇠)` 가 참인 그림을 지운다. 이 `WD_BASE` 의 것만 본다 */
  function each(os,pick){
    var q=os.getAllKeys();
    q.onsuccess=function(){q.result.forEach(function(k){
      if(typeof k==='string'&&k.indexOf(PRE)===0)pick(k.slice(PRE.length).split('|')[0],k);
    });};
  }
  function rmAll(id){
    Object.keys(pics).forEach(function(k){if(k.indexOf(PRE+id+'|')===0)delete pics[k];});
    idb('readwrite',function(os){each(os,function(i,k){if(i===id)os['delete'](k);});});
  }

  /* 주인 없는 그림 치우기 — 문서가 뜨고 조금 뒤 한 번. 임자는 지우기 직전에 저장을 다시 읽어 가린다. 다른 창이 갓 적은 마크는 이 창의
     `localStorage` 에 늦게 보일 수 있어 `GRACE` 안에 든 그림은 둔다. 저장을 못 읽거나 모르는 꼴이면 임자를 모르니 안 지운다 */
  function sure(){var r=raw();return !mem&&(r===null||!!decode(r));}
  function sweep(){
    if(!sure())return;
    var r=raw(),s=decode(r);
    if(s&&s.drop&&!load().drop)save(load(),r);     /* 하루 지난 drop 은 읽을 때 이미 빠진다. 저장에서도 뺀다 */
    idb('readwrite',function(os){each(os,function(id,k){
      var q=os.get(k);
      q.onsuccess=function(){
        var v=q.result,age=v&&v.t?Date.now()-v.t:Infinity;
        if(Math.abs(age)>GRACE&&sure()&&!known(id))os['delete'](k);
      };
    });});
  }

  /* ── 다른 문서의 변화 */
  function call(){last=raw();ears.slice().forEach(function(f){f();});}
  function look(){if(raw()!==last)call();}
  last=raw();
  window.addEventListener('storage',function(e){if(e.key===KEY||e.key==null)call();});
  /* 뒤로 가기로 되살아난 문서와 가려졌던 폰 앱은 `storage` 를 놓친다 */
  window.addEventListener('pageshow',look);
  document.addEventListener('visibilitychange',function(){if(document.visibilityState!=='hidden')look();});
  setTimeout(sweep,SWEEP);

  window.wdMarkStore={
    me:rand(),
    blank:function(){var t=Date.now();return {id:rand(),t0:t,t:t,seq:0,memo:'',cur:0,screens:[],places:[],send:0,box:''};},
    ok:function(){
      if(probed===null){
        try{var l=window.localStorage;l.setItem(KEY+'.try','1');l.removeItem(KEY+'.try');probed=true;}catch(x){probed=false;}
        try{if(!window.indexedDB)picBad=true;}catch(x){picBad=true;}
      }
      return probed&&!mem&&!picBad;
    },
    get:function(){return load().mark;},
    dropped:function(){return load().drop;},
    update:update,
    place:function(id,n,fn){
      return update(function(s){
        var m=holder(s,id),p=m&&m.places.filter(function(x){return x.n===n;})[0];
        if(!p)return false;
        fn(p,m);
        return true;
      });
    },
    discard:function(){
      var old='',did=update(function(s){
        if(!s.mark)return false;
        old=s.drop?s.drop.mark.id:'';
        s.mark.box='';s.drop={mark:s.mark,t:Date.now()};s.mark=null;
        return true;
      });
      if(old)rmAll(old);
      return did;
    },
    undrop:function(){
      return update(function(s){if(s.mark||!s.drop)return false;s.mark=s.drop.mark;s.drop=null;return true;});
    },
    clear:function(id){
      var gone=update(function(s){
        var m=id?holder(s,id):s.mark;
        if(!m)return '';
        if(m===s.mark)s.mark=null;else s.drop=null;
        return m.id;
      });
      if(gone)rmAll(gone);
      return !!gone;
    },
    putPic:putPic,
    getPic:getPic,
    delPic:function(id,n){return rm(pk(id,n));},
    asked:function(day){return update(function(s){if(s.asked===day)return true;s.asked=day;return false;});},
    on:function(fn){ears.push(fn);}
  };
})();
