/* 기술지원 시작(`/field`, 이슈 #20028 판 2) — 안내 칸과 되말하는 단추(pan2 결정 69~73). `fieldstart.render_page` 의 폼(`form[data-field]`)에
   붙고 글과 주소는 쪽에 실린 JSON(`[data-fd-data]`)의 것을 그대로 쓴다: `repos` 는 띄울 수 있는 저장소마다 단추 글(`at`)과 이름(`to`),
   `issues` 는 「<날짜> <사이트>」마다 열린 이슈다.
   - 저장소를 안 골랐으면 단추를 잠근다. 스크립트가 없으면 잠기지 않고 서버가 거절한다.
   - 사이트·날짜·저장소가 다 차고 그 이슈의 저장소가 다를 때만 안내 칸이 선다.
   - 산 세션이 있으면 단추가 「열기」를 말하고 숨은 칸 `open=1` 을 싣는다. 서버는 그 제출을 띄우지 않는다.
   칸을 고칠 때마다 처음부터 다시 정한다. 뒤로 가기로 돌아오면 브라우저가 칸을 되살린 뒤(`pageshow`) 한 번 더 정한다 — 보내는 동안의 단추
   잠금은 셸의 `submit_guard.js` 가 걸고 푼다. */
(function(){
  var START='support_agent',EDIT='edit';

  /* 지금 칸의 값 → 단추(`icon`·`say`·`off`·`open`)와 안내 칸(`note`, 안 서면 null). 사이트는 서버(`clean_site`)처럼 공백을 줄인다 */
  function plan(d,site,date,key){
    var r=d.repos[key],it=d.issues[date+' '+site.trim().replace(/\s+/g,' ')];
    if(!r)return {icon:START,say:'저장소를 고르면 시작한다',off:true,open:false,note:null};
    if(!it)return {icon:START,say:r.at,off:false,open:false,note:null};
    var differs=it.key!==key;
    return {icon:it.live&&differs?EDIT:START,say:!it.live?r.at:(differs?r.to+' 바꾸고 ':'')+'#'+it.id+' 열기',off:false,open:it.live,
      note:differs?{head:it.head,text:it.say[key],href:it.live?it.href:'',keep:'안 바꾸고 #'+it.id+' 열기'}:null};
  }
  window.esqField={plan:plan};

  var form=document.querySelector('form[data-field]'),src=document.querySelector('[data-fd-data]');
  if(!form||!src)return;
  var data=JSON.parse(src.textContent),box=form.querySelector('[data-fd-note]'),go=form.querySelector('button[type=submit]');
  function el(tag,cls,text){var n=document.createElement(tag);if(cls)n.className=cls;n.textContent=text;return n;}
  function set(n,text){if(n.textContent!==text)n.textContent=text;}
  function draw(){
    var on=form.querySelector('input[name=repo]:checked'),p=plan(data,form.elements.site.value,form.elements.date.value,on?on.value:'');
    var ic=el('span','msr',p.icon);ic.setAttribute('aria-hidden','true');
    go.replaceChildren(ic,el('span','',p.say));
    go.disabled=p.off;form.elements.open.value=p.open?'1':'';
    form.toggleAttribute('data-launch',!p.open);
    box.hidden=!p.note;
    if(!p.note)return;
    var a=box.querySelector('a');
    set(box.querySelector('h3>span:last-child'),p.note.head);set(box.querySelector('p'),p.note.text);
    set(a,p.note.keep);a.hidden=!p.note.href;a.setAttribute('href',p.note.href||'#');
  }
  form.addEventListener('input',draw);
  form.addEventListener('change',draw);
  window.addEventListener('pageshow',function(){setTimeout(draw,0);});
  draw();
})();
