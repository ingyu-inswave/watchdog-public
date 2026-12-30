/* 고객 이름 폼(`customer_page.name_form`)의 칩, 더하기, 빼기 단추의 되묻기 — 고객 화면과 「지난번 이야기」가 함께 싣는다. 보내는 일과 닫는 일은 화면의 몫이다.
   달리 부르는 이름의 정본은 숨은 글 칸(줄마다 하나)이고 단추는 그것을 비출 뿐이다.
     wdNameForm.ready(form)   폼이 선 뒤 한 번 — 쓰던 글을 되살리고 칩을 그린다
     wdNameForm.values(form)  보낼 값 `{cid,name,aliases}`. 더하기를 안 누르고 남긴 이름도 든다
     wdNameForm.no(form,글)   까닭을 폼 안에 세운다. 빈 글이면 걷는다
     wdNameForm.sure(단추)    한 번 더 눌러야 참이다. 다른 데로 가면 도로 선다 */
(function(){
  'use strict';
  var W=window,D=document;
  function one(s,r){return (r||D).querySelector(s);}
  function all(s,r){return [].slice.call((r||D).querySelectorAll(s));}
  function fold(s){return s.normalize('NFKC').toLowerCase().replace(/\s/g,'');}
  function ready(f){
    if(W.wdKeep)wdKeep.restore(f);
    chips(f);
    /* 되살린 글을 「비우기」로 걷으면 숨은 칸도 처음으로 돌아간다 */
    f.addEventListener('click',function(e){if(e.target.closest('.kp-x'))setTimeout(function(){chips(f);},0);},true);
  }
  function aka(f){return f.elements.aliases.value.split('\n').filter(Boolean);}
  function setAka(f,l){var t=f.elements.aliases;t.value=l.join('\n');t.dispatchEvent(new Event('input',{bubbles:true}));chips(f);}
  function chips(f){
    var box=one('.pm-chips',f);box.textContent='';
    aka(f).forEach(function(n){
      var b=D.createElement('button'),i=D.createElement('span');
      b.type='button';b.className='pm-chip';b.setAttribute('data-pm-cut',n);b.setAttribute('aria-label',n+' 빼기');b.title=n+' 빼기';b.textContent=n;
      i.className='msr';i.setAttribute('aria-hidden','true');i.textContent='delete_outline';b.appendChild(i);box.appendChild(b);
    });
  }
  function add(f){
    var box=f.elements.add,n=box.value.trim().replace(/\s+/g,' '),l=aka(f);
    if(n&&!l.some(function(x){return fold(x)===fold(n);}))l.push(n);
    box.value='';box.dispatchEvent(new Event('input',{bubbles:true}));setAka(f,l);box.focus();
  }
  function cut(b){
    var f=b.closest('form'),l=aka(f),i=l.indexOf(b.getAttribute('data-pm-cut'));
    l.splice(i,1);setAka(f,l);
    (all('.pm-chip',f)[Math.min(i,l.length-1)]||f.elements.add).focus();
  }
  function no(f,text){var p=one('[data-pm-no]',f);p.lastElementChild.textContent=text;p.hidden=!text;if(text)p.scrollIntoView({block:'nearest'});}
  function values(f){return {cid:f.elements.cid.value,name:f.elements.name.value,aliases:aka(f).concat(f.elements.add.value).join('\n')};}
  function sure(b){
    var said=b.lastElementChild,was=said.textContent;
    if(b.hasAttribute('data-armed'))return true;
    b.setAttribute('data-armed','');said.textContent='한 번 더 누르면 뺀다';
    b.addEventListener('blur',function(){b.removeAttribute('data-armed');said.textContent=was;},{once:true});
    return false;
  }
  D.addEventListener('click',function(e){
    var b=e.target.closest&&e.target.closest('[data-pm-add],[data-pm-cut]');
    if(b){if(b.hasAttribute('data-pm-add'))add(b.closest('form'));else cut(b);}
  });
  D.addEventListener('keydown',function(e){      /* 이름 더하기 칸의 Enter 는 저장이 아니라 더하기다 */
    var t=e.target;
    if(e.key==='Enter'&&!e.isComposing&&e.keyCode!==229&&t.matches('[data-pm-name] [name=add]')&&t.value.trim()){e.preventDefault();add(t.form);}
  },true);      /* 뜨는 판이 글자 키를 제 안에서 멈춘다 — 그 앞에서 듣는다 */
  W.wdNameForm={ready:ready,values:values,no:no,sure:sure};
})();
