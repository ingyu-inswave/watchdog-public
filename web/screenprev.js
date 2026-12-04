
(function(){
  var b=document.getElementById('wsqprevbtn');if(!b)return;
  b.addEventListener('click',function(){
    if(b.dataset.on)return;b.dataset.on='1';
    var f=document.createElement('iframe');
    f.src=location.protocol+'//'+location.hostname+b.dataset.src;
    f.title=b.dataset.name||'';
    b.parentNode.appendChild(f);
    b.disabled=true;
  });
})();
