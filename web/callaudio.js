/* 통화의 마이크와 소리(이슈 #20871) — `window.WDCallAudio`. 통화가 무엇인지(주소, 차례, 다시 잇기)는 모른다. 그것은 web/call.js 가 안다.
   마이크: 되울림을 지운 소리를 AudioWorklet 이 20ms(960표본, 48kHz)로 끊어 크기와 함께 넘기고, WebCodecs 가 Opus 24kbps 패킷으로 줄이고, 열 개(0.2초)를
   한 조각으로 싼다(`[u16 큰끝 길이][패킷]` 의 되풀이). MediaRecorder 를 안 쓰는 까닭은 그 조각이 앞 조각 없이는 안 풀려, 하나만 빠져도 뒤가 다 죽기 때문이다.
   소리: 서버가 문장마다 Ogg Opus 하나를 준다. 푸는 데 걸리는 시간이 제각각이라 줄에 세워 두고, 앞 문장이 끝나는 때에 다음 문장을 미리 걸어 틈 없이 잇는다.
   쪽이 스스로 하는 말(「다시 이어졌어요.」)도 그 줄에 선다 — 폰은 소리 길을 바꾸는 동안 소리 시계가 서서, 끝나는 때를 벽시계로 어림하면 두 목소리가 겹친다.
   받은 소리도 마이크 소리도 어디에도 적지 않는다. */
(function(){
  if(window.WDCallAudio)return;
  var RATE=48000,FRAME=960,PIECE=10;
  /* 끼어들기 — LOUD 를 넘는 소리가 HOLD 초 이어지면 대답을 줄인다. 말소리는 낱말 사이에서 잠깐씩 꺼지므로 GAP 까지는 이어진 것으로 친다. 되돌리라는 말(`unduck`)은
     서버가 사람 소리로 들었을 때만 온다 — 책상 소리처럼 서버가 못 들은 것에 줄어든 채 남지 않게, 조용해진 지 CALM 초나 줄인 지 LONG 초면 스스로 되돌린다. */
  var LOUD=-40,HOLD=.25,GAP=.1,CALM=1.5,LONG=3;
  var DUCK=.2,FADE=.08;
  var WORK='registerProcessor("wdcall",class extends AudioWorkletProcessor{constructor(){super();this.b=new Float32Array('+FRAME+');this.n=0}'
    +'process(a){const d=a[0]&&a[0][0];let k=0;while(d&&k<d.length){const t=Math.min(d.length-k,'+FRAME+'-this.n);this.b.set(d.subarray(k,k+t),this.n);this.n+=t;k+=t;'
    +'if(this.n==='+FRAME+'){let s=0;for(const x of this.b)s+=x*x;const f=this.b;this.port.postMessage({d:f,db:10*Math.log10(s/'+FRAME+'+1e-12)},[f.buffer]);'
    +'this.b=new Float32Array('+FRAME+');this.n=0}}return true}})';

  function can(){
    return !!(window.isSecureContext&&window.AudioContext&&window.AudioWorkletNode&&window.AudioEncoder&&window.AudioData
      &&navigator.mediaDevices&&navigator.mediaDevices.getUserMedia);
  }
  function context(){return new window.AudioContext({latencyHint:'interactive',sampleRate:RATE});}

  function pack(packets){
    var n=0,at=0,i,p;
    for(i=0;i<packets.length;i++)n+=2+packets[i].length;
    var out=new Uint8Array(n);
    for(i=0;i<packets.length;i++){p=packets[i];out[at]=p.length>>8;out[at+1]=p.length&255;out.set(p,at+2);at+=2+p.length;}
    return out;
  }
  function bytes(b64){
    var s=atob(b64||''),u=new Uint8Array(s.length);
    for(var i=0;i<s.length;i++)u[i]=s.charCodeAt(i);
    return u;
  }

  /* 소리 크기(dB)를 차례로 먹이면 'duck'(줄여라) · 'back'(되돌려라) · '' 를 준다. `on` 은 지금 대답을 트는 중인가 */
  function barge(){
    var loud=0,quiet=0,since=0,down=false,spent=false;
    function clear(){down=false;since=0;}
    return {
      feed:function(db,dt,on){
        if(db>LOUD){loud+=dt;quiet=0;}
        else{quiet+=dt;if(quiet>GAP){loud=0;spent=false;}}
        if(!on){clear();return '';}
        if(down){
          since+=dt;
          if(quiet<CALM&&since<LONG)return '';
          clear();spent=true;return 'back';
        }
        if(spent||loud<HOLD)return '';
        down=true;since=0;return 'duck';
      },
      /* 서버가 소음이라고 했다 — 같은 소리가 이어지는 동안은 다시 줄이지 않는다 */
      calm:function(){clear();spent=true;}
    };
  }

  /* 허용을 거절당했나 — 물러서서 또 청하면 묻는 창이 두 번 뜬다 */
  function denied(x){return !!x&&(x.name==='NotAllowedError'||x.name==='SecurityError');}
  /* 되울림 지우기는 폰의 마이크(`phone`)를 집을 때만 끈다. `id` 가 있으면 그 장치를 연다 */
  function grab(at,id){
    var a={echoCancellation:at!=='phone',noiseSuppression:true,autoGainControl:true,channelCount:1};
    if(id)a.deviceId={exact:id};
    return navigator.mediaDevices.getUserMedia({audio:a});
  }
  /* 이름에 speaker 가 든 마이크의 번호, 못 찾으면 빈 글. 장치 이름은 그 문서에서 마이크를 한 번 연 뒤에야 보이므로, 비어 있으면 한 번 열어 읽고 닫는다.
     그때 허용을 거절당하면 그대로 거절이다 */
  function speakerId(){
    function inputs(){return navigator.mediaDevices.enumerateDevices().then(function(l){return l.filter(function(d){return d.kind==='audioinput';});});}
    return Promise.resolve().then(inputs).then(function(l){
      if(l.some(function(d){return !!d.label;}))return l;
      return grab('phone').then(function(s){
        function stop(){s.getTracks().forEach(function(t){t.stop();});}
        return inputs().then(function(seen){stop();return seen;},function(x){stop();throw x;});
      });
    }).then(function(l){
      var d=l.filter(function(x){return /speaker/i.test(x.label);})[0];
      return d?d.deviceId:'';
    }).catch(function(x){if(denied(x))throw x;return '';});
  }

  /* 마이크를 연다 — `on.piece(조각)` · `on.level(dB, 초)` · `on.lost()`(마이크가 사라졌다). 못 열면 거절이다.
     `at` 은 어느 마이크인가다: 없으면 브라우저가 고른 것, `ear` 는 이어폰, `phone`·`speaker` 는 폰의 마이크를 집는다(`speaker` 는 되울림을 지우며 열어 소리도 스피커로 간다).
     집을 것이 없거나 집은 것이 안 열리면 `ear` 로 연다(허용을 거절당한 것은 그대로 거절이다). 돌려주는 것의 `at` 이 실제로 연 것이다(`at` 없이 열면 그 칸이 없다) */
  function mic(ctx,on,at){
    var got=at,shut=false,quiet=false,track=null,stream=null,node=null,src=null,enc=null,packets=[],stamp=0,broken=0;
    function piece(){if(packets.length){var p=packets;packets=[];on.piece(pack(p));}}
    function encoder(){
      var e=new window.AudioEncoder({
        output:function(c){
          if(shut||enc!==e)return;
          var u=new Uint8Array(c.byteLength);c.copyTo(u);packets.push(u);
          if(packets.length>=PIECE)piece();
        },
        error:function(){if(shut||enc!==e)return;if(++broken>3)gone();else enc=encoder();}
      });
      e.configure({codec:'opus',sampleRate:RATE,numberOfChannels:1,bitrate:24000,opus:{frameDuration:20000}});
      return e;
    }
    function gone(){if(shut)return;close();on.lost();}
    function close(){
      if(shut)return;
      shut=true;packets=[];
      if(node){node.port.onmessage=null;try{node.disconnect();}catch(x){}}
      if(src)try{src.disconnect();}catch(x){}
      if(stream)stream.getTracks().forEach(function(t){t.onended=null;t.stop();});
      if(enc&&enc.state!=='closed')try{enc.close();}catch(x){}
    }
    /* 싸던 소리까지 조각으로 내보낸 뒤 끝나는 약속. 마이크는 그대로 듣는다 */
    function flush(){return enc.state==='configured'?enc.flush().then(piece,function(){}):Promise.resolve();}
    function take(){
      if(at!=='phone'&&at!=='speaker')return grab(at);
      function ear(){got='ear';return grab(got);}
      return speakerId().then(function(id){
        if(!id)return ear();
        return grab(at,id).catch(function(x){
          if(denied(x))throw x;
          return ear();
        });
      });
    }
    return take().then(function(s){
      stream=s;track=s.getAudioTracks()[0];
      var url=URL.createObjectURL(new Blob([WORK],{type:'text/javascript'}));
      /* 같은 ctx 에 두 번째로 여는 때(이어 하기)에는 이미 등록한 이름이다 */
      var ready=ctx.wdCallWork||(ctx.wdCallWork=ctx.audioWorklet.addModule(url));
      return ready.then(function(){URL.revokeObjectURL(url);});
    }).then(function(){
      enc=encoder();
      node=new window.AudioWorkletNode(ctx,'wdcall');
      src=ctx.createMediaStreamSource(stream);src.connect(node);
      node.port.onmessage=function(v){
        var d=v.data.d;
        if(shut||quiet)return;
        on.level(v.data.db,d.length/RATE);
        if(shut||enc.state!=='configured')return;
        var a=new window.AudioData({format:'f32',sampleRate:RATE,numberOfFrames:d.length,numberOfChannels:1,timestamp:Math.round(stamp/RATE*1e6),data:d});
        stamp+=d.length;enc.encode(a);a.close();
      };
      track.onended=gone;
      if(track.readyState==='ended')throw new Error('ended');
      var me={
        /* 실제로 열린 마이크의 설정 — 말이 안 들릴 때 무엇을 켜고 들었나를 안다(`plugins/call/call_trace.py`) */
        info:function(){
          var o={},k,g=track.getSettings?track.getSettings():{};
          for(k in {echoCancellation:1,noiseSuppression:1,autoGainControl:1,sampleRate:1,channelCount:1,latency:1})if(g[k]!=null)o[k]=g[k];
          o.label=track.label||'';o.ctx=ctx.sampleRate;
          if(got)o.at=got;
          return o;
        },
        /* 음소거면 조용한 소리를 보내지 않고 아무것도 안 보낸다. 싸던 것까지 내보낸 뒤 끝나는 약속을 준다 */
        mute:function(b){
          quiet=!!b;track.enabled=!b;
          return b?flush():Promise.resolve();
        },
        flush:flush,
        close:close
      };
      if(got)me.at=got;
      return me;
    }).catch(function(x){close();throw x;});
  }

  /* 대답 소리의 줄 — `on.heard({line,i,n,none})` 는 그 문장을 끝까지 틀었을 때(`none` 은 소리가 없던 문장), `on.busy(참거짓)` 은 소리가 나기 시작하고 그칠 때다.
     쪽이 하는 말(`aside`)은 같은 줄에 서지만 대답이 아니라 `line`, `busy`, `on.busy`, `on.heard` 에 안 든다. `on.aside(초)` 는 그것을 건 때(끝까지 남은 만큼)와 다 낸 때(0)다 */
  function player(ctx,on){
    var q=[],out=ctx.createGain(),gains={},cut={},end=0,busy=false,dead=false,held=false;
    out.connect(ctx.destination);
    function ramp(p,v,sec){var t=ctx.currentTime;p.cancelScheduledValues(t);p.setValueAtTime(p.value,t);p.linearRampToValueAtTime(v,t+sec);}
    function gain(line){
      if(!gains[line]){gains[line]=ctx.createGain();gains[line].connect(out);}
      return gains[line];
    }
    function sounds(it){return !it.aside&&!!it.src;}
    /* 걸어 둔 것이 다 나는 때 */
    function tail(){end=ctx.currentTime;q.forEach(function(it){if(it.src)end=it.end;});}
    function tell(){
      var b=q.some(sounds);
      if(b!==busy){busy=b;if(!b)ramp(out.gain,1,.01);on.busy(b);}
    }
    function drop(it,at){
      var s=it.src;it.src=null;
      if(!s)return;
      s.forEach(function(x){x.onended=null;try{x.stop(at||0);}catch(e){}});
    }
    function pump(){
      if(dead||held)return;
      while(q.length&&q[0].bad)on.heard(q.shift());     /* 못 푸는 소리 — 서버가 이 문장을 기다리며 서지 않게 들은 것으로 친다 */
      for(var k=0;k<q.length;k++){
        if(q[k].src||q[k].bad)continue;
        if(!q[k].bufs)break;                             /* 앞 문장이 아직 안 풀렸다 — 차례를 앞지르지 않는다 */
        play(q[k]);
      }
      tell();
    }
    /* 한 덩이 — 음 하나(쪽의 말에만 있다)와 소리들을 잇달아 건다. 문장은 소리 하나다 */
    function play(it){
      var t=it.at=Math.max(ctx.currentTime+.02,end),last;
      it.src=it.k?notes(ctx,it.k,t):[];
      if(it.k)t+=TONES[it.k].reduce(function(m,n){return Math.max(m,n[1]+n[2]+.1);},0);
      it.bufs.forEach(function(b){
        var s=ctx.createBufferSource();
        s.buffer=b;s.connect(it.aside?ctx.destination:gain(it.line));s.start(t);
        t+=b.duration;it.src.push(s);
      });
      it.end=end=t;last=it.src[it.src.length-1];
      last.onended=function(){
        if(!it.src||it.src.indexOf(last)<0)return;
        it.src=null;q.splice(q.indexOf(it),1);
        if(it.aside)on.aside(0);else on.heard(it);
        pump();
      };
      if(it.aside)on.aside(t-ctx.currentTime);
    }
    return {
      add:function(line,i,n,snd){
        if(dead||cut[line])return;                       /* 멈춘 대답의 소리가 늦게 왔다 */
        var it={line:line,i:i,n:n,bufs:null,none:!snd,bad:!snd,src:null,at:0,end:0};
        q.push(it);
        if(it.bad){pump();return;}
        ctx.decodeAudioData(bytes(snd).buffer).then(function(b){it.bufs=[b];pump();},function(){it.bad=true;pump();});
      },
      /* 음 `k`(없으면 빈 글)와 풀어 둔 말들을 한 덩이로 끼운다 — 나오는 문장이 있으면 그 바로 뒤, 없으면 맨 앞이다. 먼저 끼운 것보다는 뒤다 */
      aside:function(k,bufs){
        var now=ctx.currentTime,n=0;
        if(dead||!k&&!bufs.length)return;
        while(n<q.length&&(q[n].aside||q[n].src&&q[n].at<=now))n++;
        q.slice(n).forEach(function(it){drop(it);});
        q.splice(n,0,{aside:true,k:k,bufs:bufs,src:null,at:0,end:0});
        tail();pump();
      },
      /* 끼운 것이 나거나 차례를 기다린다 */
      saying:function(){return q.some(function(it){return !!it.aside;});},
      duck:function(){ramp(out.gain,DUCK,.05);},
      unduck:function(){ramp(out.gain,1,.1);},
      /* 그 대답을 끈다 → 틀던 문장이면 {i, part: 튼 만큼(0~1)}, 아니면 null. 뒤에 걸어 둔 다른 대답은 당겨서 다시 건다 */
      hush:function(line){
        var now=ctx.currentTime,was=null,left=[];
        if(cut[line]||dead)return null;
        cut[line]=true;
        q.forEach(function(it){
          var on=it.src&&it.at<=now;
          if(it.line!==line){if(it.src&&!on)drop(it);left.push(it);return;}
          if(on)was={i:it.i,part:Math.min(1,(now-it.at)/it.bufs[0].duration)};
          drop(it,on?now+FADE:0);
        });
        if(gains[line]){ramp(gains[line].gain,0,FADE);delete gains[line];}
        q=left;tail();
        if(was){end=Math.max(end,now+FADE);out.gain.cancelScheduledValues(now);out.gain.setValueAtTime(out.gain.value,now);out.gain.setValueAtTime(1,now+FADE);}
        /* `tell` 이 바로 1 로 되돌리면 꺼지는 소리가 커졌다 꺼진다 — 위에서 이미 걸었다 */
        if(!q.some(sounds)&&busy){busy=false;on.busy(false);}
        pump();
        return was;
      },
      /* 줄을 세운다(참). 소리 통로는 그대로 돈다. 풀면 끊긴 문장을 처음부터 다시 튼다. 끼워 둔 말은 이미 선 줄의 것까지 버린다 — 멎은 사이 낡는다.
         `keep` 은 소리 길만 잠깐 기다리는 것이라 말도 남기고, 풀면 그것부터 난다 */
      hold:function(b,keep){
        if(dead)return;
        if(b&&!keep)q=q.filter(function(it){if(it.aside)drop(it);return !it.aside;});
        if(held===b)return;
        held=b;end=0;
        if(b){q.forEach(function(it){drop(it);});tell();}else pump();
      },
      held:function(){return held;},
      line:function(){for(var k=0;k<q.length;k++)if(!q[k].aside)return q[k].line;return null;},
      busy:function(){return busy;},
      close:function(){if(dead)return;dead=true;q.forEach(function(it){drop(it);});q=[];}
    };
  }

  /* 소리 신호 — [높이, 시작, 길이] 들. 침묵이 생각인지 끊김인지 귀로 가른다: 이어짐은 오르고, 끊김은 내리고, 음소거는 한 번(켜면 낮게 끄면 높게), 늦음은 같은 높이 둘이다.
     잇달아 못 들음은 짧게 내리는 둘 — 길게 셋이 내리는 끊김보다 반 넘게 짧다.
     `tick` 은 듣고 있으니 이어 말하라는 「똑」(아이디어 통화만), `rest` 는 화면이 가려져 멎은 것이다 — 이어짐을 거꾸로 했다. `over` 는 끝난 것이고 같은 높이 셋이다 */
  var TONES={link:[[523,0,.09],[784,.1,.14]],lost:[[440,0,.14],[330,.16,.14],[247,.32,.22]],mute:[[330,0,.09]],unmute:[[587,0,.09]],slow:[[392,0,.07],[392,.18,.07]],miss:[[494,0,.07],[370,.1,.12]],
    tick:[[1250,0,.07]],rest:[[784,0,.1],[523,.11,.16]],over:[[523,0,.1],[523,.2,.1],[523,.4,.1]]};
  function tone(ctx,k){if(ctx.state==='running')notes(ctx,k,ctx.currentTime+.01);}
  /* 음들을 `t` 초부터 건다 → 건 것들 */
  function notes(ctx,k,t){
    return (TONES[k]||[]).map(function(n){
      var o=ctx.createOscillator(),g=ctx.createGain(),a=t+n[1],b=a+n[2];
      o.frequency.value=n[0];o.connect(g);g.connect(ctx.destination);
      g.gain.setValueAtTime(0,a);g.gain.linearRampToValueAtTime(.12,a+.015);g.gain.setValueAtTime(.12,b-.03);g.gain.linearRampToValueAtTime(0,b);
      o.start(a);o.stop(b);
      return o;
    });
  }

  /* 들리지 않는 소리 — 40Hz 를 아주 작게 계속 낸다. 앱이 쥔 통화가 말이 없는 동안에도 소리를 내는 중으로 남게 한다. `stop()` 이 끈다 */
  function floor(ctx){
    var o=ctx.createOscillator(),g=ctx.createGain(),off=false;
    o.frequency.value=40;g.gain.value=.001;o.connect(g);g.connect(ctx.destination);
    o.start(ctx.currentTime);
    return {stop:function(){
      if(off)return;
      off=true;
      try{o.stop(ctx.currentTime);g.disconnect();}catch(x){}
    }};
  }
  /* 글자로 온 소리를 푼다 → 약속(`player` 의 `aside` 가 낼 것) */
  function decode(ctx,b64){return ctx.decodeAudioData(bytes(b64).buffer);}

  /* 대기음 — 맡긴 일이나 늦는 대답을 기다리는 동안 되풀이한다. 이름 → {every 되풀이(초), notes:[꼴, 높이, 시작, 길이, 크기]}. 꼴 `hum` 은 고르게 이어지는 소리, `sine`·`triangle` 은 튕기는 소리다.
     높이와 크기를 바꾸지 마라: 되울림이 덜 지워져도 통화 엔진이 사람 말로 안 잡는 값이다(440Hz 연결음은 20초에 4.6초를 말로 잡혔다,
     specs/2026-12-31-voice-call-20871-mockups/waiting/sound/vad.py). `mute` 는 음소거하고 있는 동안의 것이라 그 값이 아니다 — 켤 때의 음과 높이가 같고, 마이크가 막혀 있을 때만 난다 */
  var HOLDS={ring:{every:4,notes:[['hum',1050,0,.9,.045],['hum',1100,0,.9,.045]]},drop:{every:4,notes:[['sine',784,0,.5,.11],['sine',1175,.17,.7,.09]]},
    tick:{every:2.5,notes:[['triangle',1250,0,.07,.14],['triangle',1000,.2,.07,.14]]},
    song:{every:6.4,notes:[262,330,392,494,440,349,294,392].map(function(f,i){return ['sine',f*3,i*.8,1.7,.05];})},
    mute:{every:8,notes:[['sine',330,0,.6,.05]]}};
  /* `set(이름, 초)` 은 어느 소리인가(빈 글이면 안 낸다)와 되풀이(안 주면 표의 것), `on(참거짓)` 은 켜고 끄기. 음은 AHEAD 초 앞까지만 걸어 둔다 — 가려진 탭은 시계가 1초에 한 번으로 느려지므로 그보다는 길다.
     끄면 OFF 초에 줄여 걸어 둔 음까지 걷고, 다시 켜면 첫 음부터다. 게인은 켤 때마다 새것이다: 꺼지는 중에 다시 켜도 앞 소리가 되살아나지 않는다 */
  var AHEAD=1.3,STEP=300,OFF=.04;
  function holder(ctx){
    var name='',every=0,run=null;
    function note(n,at){
      var o=ctx.createOscillator(),g=ctx.createGain(),p=g.gain,b=at+n[3];
      o.type=n[0]==='hum'?'sine':n[0];o.frequency.value=n[1];o.connect(g);g.connect(run.out);
      p.setValueAtTime(0,at);
      if(n[0]==='hum'){p.linearRampToValueAtTime(n[4],at+.06);p.setValueAtTime(n[4],b-.1);p.linearRampToValueAtTime(0,b);}
      else{p.linearRampToValueAtTime(n[4],at+.006);p.exponentialRampToValueAtTime(.0005,b);}
      o.start(at);o.stop(b+.02);
      run.notes.push({o:o,end:b});
    }
    function pump(){
      var now=ctx.currentTime,h=run.hold,at;
      run.notes=run.notes.filter(function(x){return x.end>now;});
      for(;;){
        at=run.from+h.notes[run.i][2];
        if(at>now+AHEAD)break;
        if(at<now){run.from+=now+.05-at;at=now+.05;}      /* 시계가 밀렸다 — 지나간 음을 한꺼번에 내지 않는다 */
        note(h.notes[run.i],at);
        if(++run.i===h.notes.length){run.i=0;run.from+=run.every;}
      }
      run.t=setTimeout(pump,STEP);
    }
    function start(){
      if(run||!HOLDS[name]||ctx.state!=='running')return;
      run={hold:HOLDS[name],every:every||HOLDS[name].every,out:ctx.createGain(),from:ctx.currentTime+.05,i:0,notes:[],t:0};
      pump();
      run.out.connect(ctx.destination);
    }
    function stop(){
      var t=ctx.currentTime,r=run,p;
      if(!r)return;
      run=null;clearTimeout(r.t);
      p=r.out.gain;p.cancelScheduledValues(t);p.setValueAtTime(p.value,t);p.linearRampToValueAtTime(0,t+OFF);
      r.notes.forEach(function(x){try{x.o.stop(t+OFF);}catch(e){}});
    }
    return {
      set:function(k,sec){if(k===name)return;name=k;every=sec||0;if(run){stop();start();}},
      on:function(b){if(b)start();else stop();}
    };
  }

  window.WDCallAudio={can:can,context:context,mic:mic,player:player,holder:holder,barge:barge,pack:pack,tone:tone,floor:floor,decode:decode,TONES:TONES,HOLDS:HOLDS};
})();
