
(function(){
  var b=document.getElementById('wsqprevbtn');if(!b)return;
  b.addEventListener('click',function(){
    if(b.dataset.on)return;b.dataset.on='1';
    var f=document.createElement('iframe');
    var u=b.dataset.src;
    /* '/' 로 시작하면 사외 길의 관제소 /screen/ 주소(그대로), ':' 로 시작하면 사내 :포트/p/ 주소(호스트를 붙인다) */
    f.src=u.charAt(0)==='/'?u:location.protocol+'//'+location.hostname+u;
    f.title=b.dataset.name||'';
    b.parentNode.appendChild(f);
    b.disabled=true;
  });
})();
