
(function(){
  function off(u){try{var x=new URL(u,location.href);if(x.origin!==location.origin)return u;
    if(x.searchParams.get('chrome')!=='0')x.searchParams.set('chrome','0');
    return x.pathname+x.search+x.hash;}catch(e){return u;}}
  window.__off=off;
  document.addEventListener('click',function(e){
    var a=e.target&&e.target.closest?e.target.closest('a[href]'):null;if(!a)return;
    if(a.target||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||e.button)return;
    var h=a.getAttribute('href')||'';
    if(!h||h[0]==='#'||h.indexOf('//')===0||/^[a-z][a-z0-9+.-]*:/i.test(h))return;
    a.setAttribute('href',off(h));
  },true);
  document.addEventListener('submit',function(e){
    var f=e.target;if(!f||f.tagName!=='FORM')return;
    if((f.getAttribute('method')||'get').toLowerCase()==='get'){
      if(!f.querySelector('input[name="chrome"]')){var i=document.createElement('input');i.type='hidden';i.name='chrome';i.value='0';f.appendChild(i);}
    }else{f.setAttribute('action',off(f.getAttribute('action')||(location.pathname+location.search)));}
  },true);
})();
