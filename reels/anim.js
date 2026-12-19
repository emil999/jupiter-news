const els=[...document.querySelectorAll('.a')];
const ease=x=>x<=0?0:x>=1?1:1-Math.pow(1-x,3);
const cl=x=>Math.max(0,Math.min(1,x));
window.render=function(t){
  drawStudy(t);
  for(const e of els){const i=+e.dataset.in,o=+e.dataset.out;const pi=ease(cl((t-i)/0.55)),po=ease(cl((t-o)/0.35));
    e.style.opacity=pi*(1-po); e.style.transform=`translateY(${(1-pi)*50-po*30}px)`;}
  document.querySelectorAll('.grow').forEach(g=>{const k=ease(cl((t-g.dataset.t0)/2.6)); g.style.height=(12+88*k)+'%';});
  document.querySelectorAll('.cnt').forEach(c=>{const k=ease(cl((t-c.dataset.t0)/2.6)); const v=+c.dataset.from+(c.dataset.to-c.dataset.from)*k; c.textContent=Math.round(v)+' '+c.dataset.unit;});
  if(!studies.length)document.getElementById('prog').firstChild.style.width=(cl(t/TOTAL)*100)+'%';
  if(!studies.length)document.getElementById('glow').style.transform=`translate(${Math.sin(t/5)*60}px,${Math.cos(t/6)*50}px)`;
};

// Детерминированная анимация для экспорта в кадры, без системных таймеров.
const studies = Array.from(document.querySelectorAll('.study'));
function sizeStudies(){
  for(const card of studies){
    card.style.display="block";
    for(const node of card.querySelectorAll('.headline,.answer b,.chart strong,.entry,.sum,.tile strong,.answer div,.task,.take')){
      let px=parseFloat(getComputedStyle(node).fontSize);
      const maxH=node.matches('.task')?168:node.matches('.take')?128:node.matches('.tile strong')?118:node.matches('.answer div')?150:Infinity;
      const maxW=node.matches('.answer b')?789:node.clientWidth;
      while(px>34 && (node.scrollWidth>maxW+1 || node.scrollHeight>maxH)){
        node.style.fontSize=(--px)+'px';
      }
    }
    card.style.display="none";
  }
}
function drawStudy(t){
  for(const el of studies){
    const age=t-Number(el.dataset.start),left=Number(el.dataset.end)-t;
    if(age<0 || left<=0){el.style.display='none';continue;}
    el.style.display="block";
    const k=ease(age/1.7), enter=el.dataset.start==='0.00'?1:ease(age/.32);
    el.style.opacity=cl(left/.13);
    const progress=(studies.indexOf(el)+ease(age/.8))/studies.length;
    document.getElementById('prog').firstChild.style.width=(progress*100)+'%';
    el.style.setProperty('--underline',ease((age-.45)/.7));
    const stage=el.querySelector('.stage');
    stage.style.transform='translateY('+((1-enter)*34)+'px)';
    el.style.setProperty('--trace',1000*(1-ease((age-.15)/1.9)));
    el.style.setProperty('--bar',ease((age-.1)/1.1));
    for(const obj of el.querySelectorAll('.object')){
      const swing=el.classList.contains('view-pair')?0:1;
      obj.style.rotate=(swing*(k-.5)*8)+'deg';
      obj.style.scale=(1+.09*k*swing).toString();
    }
    for(const n of el.querySelectorAll('.tile,.entry,.sum,.answer b,.ticket,.chart strong,.task')){
      const delay=n.classList.contains('task')?.38:n.classList.contains('tile')?.19:n.classList.contains('entry')?.10:.12;
      const idx=Array.prototype.indexOf.call(n.parentNode.children,n);
      const f=el.classList.contains('view-cover')?1:ease((age-idx*delay)/.42);
      n.style.translate=(n.classList.contains('tile')?((1-f)*42)+'px 0':'0 '+(1-f)*21+'px');
      n.style.opacity=f;
      if(n.matches('.answer b,.sum,.chart strong'))n.style.scale=String(.92+.08*f);
    }
  }
}
render(0);
