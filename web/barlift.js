(function(){
  /* 폰의 짜임·필터 단추(이슈 #20619) — 머리의 보는 저장소 이름표(「다른」 칩) 바로 뒤, 같은 줄 오른쪽 끝으로 올려 도구 줄 한 줄을
     아낀다. 폰 판정이 아니면 도구 줄로 되돌린다. 이름표가 없는 문서(`chrome=0`)와 머리를 감춘 단계 칸(`body.stage`)은 옮기지 않는다 —
     그때 단추는 도구 줄에 선다. 스크립트가 없어도 같다(`flow_view._TOOLS_NOSCRIPT`). */
  var bar=document.querySelector('.wf-bar');
  if(!bar||!window.matchMedia)return;
  var mq=matchMedia('(max-width:1179px) and (pointer:coarse)'),box=null;
  var lay=bar.querySelector(':scope>.wf-lay'),find=bar.querySelector(':scope>.wf-find');
  if(!lay&&!find)return;
  function place(){
    var top=document.querySelector('.top'),
        after=top&&(top.querySelector(':scope>.topother')||top.querySelector(':scope>.topscope'));
    var up=mq.matches&&!!after&&!document.body.classList.contains('stage');
    if(up===!!box)return;
    if(up){
      box=document.createElement('span');box.className='wf-ctl';
      if(lay)box.appendChild(lay);
      if(find)box.appendChild(find);
      top.insertBefore(box,after.nextSibling);
    }else{
      if(lay)bar.insertBefore(lay,bar.firstChild);
      if(find)bar.insertBefore(find,bar.querySelector(':scope>[data-wd-fline]'));
      box.remove();box=null;
    }
    bar.classList.toggle('wf-lifted',up);
  }
  if(mq.addEventListener)mq.addEventListener('change',place);
  place();
})();
