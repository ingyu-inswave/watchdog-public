/* 사진을 관제소에 올리기(이슈 #20792) — `window.WdPhotoSend`. 회의록 화면의 「사진 붙이기」와 「어디에 넣을까」가 함께 쓴다. 화면은 건드리지 않고,
   아는 주소는 `/app/share/photo/…`(`photonote.py`) 하나다. 넣을 자리(`to`)의 뜻은 부르는 쪽과 서버가 안다.
   올리기의 쉼과 시한은 `esqFeel.K`(web/feel.js)에 있다 — 싣는 문서는 그 모듈을 먼저 싣는다.

     takenAt(file)  찍은 때 "YYYY-MM-DDTHH:MM:SS" — 사진 안의 시각(EXIF DateTimeOriginal), 없으면 파일의 때. 둘 다 벽시계다
     shrink(file)   보낼 꼴 — 긴 변 3000px 의 JPEG, 방향은 구워 넣는다. 이미 JPEG 이고 크기와 방향이 맞으면 그 파일 그대로다. 브라우저가 못 여는
                    HEIC 도 그대로 보낸다(관제소가 바꾼다). 그림이 아니면 사람이 읽을 글로 던진다
     send(files, {to, src, token, onStep(i, n), stop(), onCommit()}) → {ok, go, line, why}
                    한 장씩 차례로 올리고 `to` 에 세운다. 던지지 않는다. `onStep` 은 i 번째(1부터)를 보내기 시작할 때다. 끊기거나 서버가 5xx 면 같은
                    id 로 두 번까지 다시 한다. 지고 나서 **같은 파일들과 같은 `to`** 로 다시 부르면 받은 것은 건너뛰고 같은 묶음을 잇는다 — 답만 못
                    들은 것이면 묶음이 둘이 되지 않는다. 고른 것이나 자리가 바뀌면 새 묶음이다. `stop` 이 참이면 다음 장이나 「넣기」를 부르지 않고
                    `{ok:false, why:''}` 로 끝난다(받은 것은 남는다). `onCommit` 은 「넣기」를 부르기 바로 앞이다 — 그 뒤에는 못 물린다
     pure           node 시험이 부르는 순수 함수 */
(function(){
  if(window.WdPhotoSend)return;
  var W=window;
  /* 관제소가 받는 한도와 같다(`photos.py` 의 EDGE·SIZE_MAX·HEIC_MAX·SHOT_MAX) — 보내기 전에 말하려고 여기에도 둔다 */
  var EDGE=3000,MAX=10*1024*1024,HEIC_MAX=20*1024*1024,SHOTS=20;
  var FAR='지금 관제소에 안 닿는다',NO='관제소가 받지 못했다';

  /* ── 순수 함수 ── 바이트는 `Uint8Array` 다 */
  function kind(b){
    var s=String.fromCharCode.apply(null,b.subarray(4,12));
    if(b[0]===0xFF&&b[1]===0xD8&&b[2]===0xFF)return 'jpeg';
    return /^ftyp(hei[cxms]|hev[cx]|mif1|msf1)$/.test(s)?'heic':'';
  }
  /* JPEG 의 조각을 걷는다 → {w, h, tiff}. `tiff` 는 EXIF 가 시작하는 자리(없으면 -1)다 */
  function walk(b){
    var out={w:0,h:0,tiff:-1},i=2,m,n;
    while(i+4<=b.length&&b[i]===0xFF){
      m=b[i+1];
      if(m===0xFF){i++;continue;}
      if(m===0xDA||m===0xD9)break;
      n=b[i+2]*256+b[i+3];
      if(m>=0xC0&&m<=0xCF&&m!==0xC4&&m!==0xC8&&m!==0xCC&&i+9<=b.length){out.h=b[i+5]*256+b[i+6];out.w=b[i+7]*256+b[i+8];}
      if(m===0xE1&&out.tiff<0&&exifAt(b,i+4))out.tiff=i+10;
      i+=2+n;
    }
    return out;
  }
  function exifAt(b,i){return b[i]===0x45&&b[i+1]===0x78&&b[i+2]===0x69&&b[i+3]===0x66&&b[i+4]===0&&b[i+5]===0;}
  function tiffAt(b,i){return b[i]===0x49&&b[i+1]===0x49&&b[i+2]===42&&b[i+3]===0||b[i]===0x4D&&b[i+1]===0x4D&&b[i+2]===0&&b[i+3]===42;}
  /* JPEG 이 아닌 그릇(HEIC)은 뜯지 않고 `Exif\0\0` 뒤의 머리를 찾는다 */
  function seek(b){
    for(var i=b.indexOf(0x45);i>=0;i=b.indexOf(0x45,i+1))if(exifAt(b,i)&&tiffAt(b,i+6))return i+6;
    return -1;
  }
  /* EXIF → {at, turn}. `at` 은 DateTimeOriginal(없거나 날짜가 아니면 ""), `turn` 은 방향 표식(없으면 1)이다. 깨진 표는 있는 데까지만 읽는다 */
  function exif(b){
    var out={at:'',turn:1},t=kind(b)==='jpeg'?walk(b).tiff:seek(b),v,le,sub=0;
    if(t<0||t+8>b.length||!tiffAt(b,t))return out;
    v=new DataView(b.buffer,b.byteOffset,b.byteLength);le=b[t]===0x49;
    function table(off,fn){
      var p=t+off,n,i;
      if(!off||p+2>b.length)return;
      n=v.getUint16(p,le);
      for(i=0;i<n&&p+14+i*12<=b.length;i++)fn(v.getUint16(p+2+i*12,le),p+2+i*12);
    }
    table(v.getUint32(t+4,le),function(tag,p){
      if(tag===0x0112)out.turn=v.getUint16(p+8,le);
      if(tag===0x8769)sub=v.getUint32(p+8,le);
    });
    table(sub,function(tag,p){
      if(tag!==0x9003||v.getUint32(p+4,le)<19)return;
      var q=t+v.getUint32(p+8,le);
      if(q+19<=b.length)out.at=stamp(String.fromCharCode.apply(null,b.subarray(q,q+19)));
    });
    if(!(out.turn>=1&&out.turn<=8))out.turn=1;
    return out;
  }
  function two(n){return (n<10?'0':'')+n;}
  function say(d){return d.getFullYear()+'-'+two(d.getMonth()+1)+'-'+two(d.getDate())+'T'+two(d.getHours())+':'+two(d.getMinutes())+':'+two(d.getSeconds());}
  /* "2027:01:04 15:02:33" → "2027-01-04T15:02:33". 시계를 안 맞춘 카메라의 0 과 없는 날짜는 "" */
  function stamp(s){
    var m=/^(\d{4}):(\d\d):(\d\d) (\d\d):(\d\d):(\d\d)$/.exec(s),d,t;
    if(!m)return '';
    t=m[1]+'-'+m[2]+'-'+m[3]+'T'+m[4]+':'+m[5]+':'+m[6];
    d=new Date(+m[1],m[2]-1,+m[3],+m[4],+m[5],+m[6]);
    return +m[1]>=1970&&d.getMonth()===m[2]-1&&d.getDate()===+m[3]&&+m[4]<24&&+m[5]<60&&+m[6]<60?t:'';
  }
  /* 긴 변을 EDGE 안으로 → [폭, 높이] */
  function fit(w,h){
    var k=Math.min(1,EDGE/Math.max(w,h));
    return [Math.max(1,Math.round(w*k)),Math.max(1,Math.round(h*k))];
  }
  /* 손대지 않고 보내도 되나 */
  function plain(b){
    var g;
    if(kind(b)!=='jpeg'||b.length>MAX)return false;
    g=walk(b);
    return g.w>0&&g.h>0&&Math.max(g.w,g.h)<=EDGE&&exif(b).turn===1;
  }

  /* ── 파일 ── */
  function bytes(file){return file.arrayBuffer().then(function(a){return new Uint8Array(a);});}
  function when(file,b){return exif(b).at||say(new Date(file.lastModified||Date.now()));}
  function takenAt(file){return bytes(file).then(function(b){return when(file,b);},function(){return say(new Date(file.lastModified||Date.now()));});}
  /* `<img>` 로 연다 — 방향 표식을 어느 브라우저나 그릴 때 반영한다 */
  function load(file){
    var u=URL.createObjectURL(file),im=new Image();
    im.src=u;
    return im.decode().then(function(){if(!im.naturalWidth)throw new Error('empty');return {im:im,free:function(){URL.revokeObjectURL(u);}};},
                            function(e){URL.revokeObjectURL(u);throw e;});
  }
  function bake(im){
    var s=fit(im.naturalWidth,im.naturalHeight),c=document.createElement('canvas'),x;
    c.width=s[0];c.height=s[1];x=c.getContext('2d');
    x.fillStyle='#fff';x.fillRect(0,0,s[0],s[1]);      /* 투명한 곳은 JPEG 에서 검어진다 */
    x.imageSmoothingQuality='high';x.drawImage(im,0,0,s[0],s[1]);
    function out(q){
      return new Promise(function(ok,no){c.toBlob(function(b){if(b)ok(b);else no(new Error('blob'));},'image/jpeg',q);})
        .then(function(b){return b.size>MAX&&q>0.6?out(q-0.1):b;});
    }
    return out(0.9).then(function(b){c.width=c.height=0;return b;});      /* iOS 는 놓아 준 캔버스의 몫을 늦게 거둔다 */
  }
  function small(file,b){
    if(plain(b))return Promise.resolve(file);
    return Promise.resolve(file).then(load).then(function(g){return bake(g.im).then(function(x){g.free();return x;},function(e){g.free();throw e;});}).catch(function(){
      if(kind(b)==='heic'){
        if(b.length>HEIC_MAX)throw new Error('사진이 너무 크다');
        return file;
      }
      throw new Error('그림이 아니거나 깨져 읽지 못한다');
    });
  }
  function shrink(file){return bytes(file).then(function(b){return small(file,b);});}

  /* ── 보내기 ── */
  function newId(){
    var a=new Uint8Array(16),s='';
    crypto.getRandomValues(a);
    a.forEach(function(x){s+=(x<16?'0':'')+x.toString(16);});
    return s;
  }
  function rest(ms){return new Promise(function(f){setTimeout(f,ms);});}
  /* 한 번 부른다 → {ok, body} | {ok:0, why, again, word}. 던지지 않는다 */
  function once(path,body,type,token,ms){
    var c=new AbortController(),t=setTimeout(function(){c.abort();},ms);
    return fetch((W.WD_BASE||'')+'/app/share/photo/'+path,{method:'POST',body:body,credentials:'same-origin',cache:'no-store',signal:c.signal,
                 headers:{'X-Watchdog-Token':token||'','Content-Type':type}})
      .then(function(r){return r.text().then(function(s){
        var j=null;
        try{j=JSON.parse(s);}catch(e){}
        if(r.ok&&j&&j.ok)return {ok:1,body:j};
        /* 공통 거절(403·413)에는 `error` 문장만 온다. 로그인 화면으로 돌려보낸 200 은 JSON 이 아니다 */
        return {ok:0,why:j&&(j.message||j.error)||NO+(r.ok?'':'('+r.status+')'),word:j&&j.message?j.error:'',again:r.status>=500&&r.status!==507};
      });})
      .catch(function(){return {ok:0,why:FAR,word:'',again:true};})
      .then(function(g){clearTimeout(t);return g;});
  }
  function call(path,body,type,token,ms,n){
    var again=W.esqFeel.K.sendAgain;
    n=n||0;
    return once(path,body,type,token,ms).then(function(g){
      return g.ok||!g.again||n>=again.length?g:rest(again[n]).then(function(){return call(path,body,type,token,ms,n+1);});
    });
  }
  var kept=null;                    /* 지고 남은 것 — {files, to, id, up: 받은 수} */
  function same(k,files,to){return !!k&&k.to===to&&k.files.length===files.length&&k.files.every(function(f,i){return f===files[i];});}
  function send(files,o){
    var list=Array.prototype.slice.call(files||[]),n=list.length,k;
    if(!n)return Promise.resolve({ok:false,why:'고른 사진이 없다'});
    if(n>SHOTS)return Promise.resolve({ok:false,why:'사진은 한 번에 '+SHOTS+'장까지 받는다'});
    k=same(kept,list,o.to)?kept:{files:list,to:o.to,id:newId(),up:0};
    kept=k;
    function lost(g){
      if(g.word==='gone')kept=null;                     /* 그 묶음은 지웠다 — 다음에는 새로 올린다 */
      return {ok:false,why:g.why};
    }
    function next(){
      var i=k.up,f=list[i];
      if(o.stop&&o.stop())return Promise.resolve({ok:false,why:''});
      if(i>=n){
        if(o.onCommit)o.onCommit();
        return call(k.id,JSON.stringify({to:o.to,src:o.src}),'application/json',o.token,W.esqFeel.K.sendPut).then(function(g){
          if(!g.ok)return lost(g);
          kept=null;
          return {ok:true,go:g.body.go,line:g.body.line};
        });
      }
      if(o.onStep)o.onStep(i+1,n);
      return bytes(f).then(function(b){
        return small(f,b).then(function(x){
          return call(k.id+'/'+(i+1)+'?at='+encodeURIComponent(when(f,b)),x,'application/octet-stream',o.token,W.esqFeel.K.sendShot);
        },function(e){return {ok:0,why:'사진 '+(i+1)+': '+e.message};});
      },function(){return {ok:0,why:'사진 '+(i+1)+' 파일을 열지 못했다'};}).then(function(g){
        if(!g.ok)return lost(g);
        k.up=i+1;
        return next();
      });
    }
    return next();
  }

  W.WdPhotoSend={takenAt:takenAt,shrink:shrink,send:send,
                 pure:{kind:kind,walk:walk,exif:exif,stamp:stamp,fit:fit,plain:plain,EDGE:EDGE,MAX:MAX,HEIC_MAX:HEIC_MAX,SHOTS:SHOTS}};
})();
