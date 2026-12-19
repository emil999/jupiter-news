// Размеры измеряются после загрузки Onest в том же браузере, который пишет кадры.
window.checkFrames = async () => {
  await Promise.all([500,700].map(w=>document.fonts.load(w+" 50px Onest")));
  await document.fonts.ready;
  await Promise.all(Array.from(document.images, i=>i.decode()));
  sizeStudies();
  const issues=[];
  for(const [index,card] of studies.entries()){
    const start=+card.dataset.start, end=+card.dataset.end;
    const settled=Math.min(start+2,end-.16);
    render(settled);
    const subtitle=card.querySelector('.subtitle');
    let px=parseFloat(getComputedStyle(subtitle).fontSize);
    while(px>38 && subtitle.scrollHeight>193) subtitle.style.fontSize=(--px)+'px';
    const problem=msg=>issues.push((index+1)+' '+msg);
    for(const t of [start,start+.32,settled,end-.16]){
      render(t);
      let bottom=0;
      for(const cls of ['signature','headline','stage','take','subtitle','ruler']){
        const block=card.querySelector('.'+cls);
        const box=block.getBoundingClientRect();
        if(box.left<70 || box.right>948 || box.top<220 || box.bottom>1555 ||
           cls!=='stage' && block.scrollWidth>block.clientWidth+2 || box.top<bottom-1) problem(cls+' outside safe area or overlap');
        bottom=box.bottom;
      }
      for(const el of card.querySelectorAll('.ticket,.tile strong,.tile span,.entry,.sum,.metric,.chart strong,.answer>*,.task,.task span')){
        const box=el.getBoundingClientRect(), parent=el.parentNode.getBoundingClientRect();
        if(box.left<parent.left-1 || box.right>parent.right+1 || box.top<parent.top-1 ||
           box.bottom+Math.max(0,el.scrollHeight-el.clientHeight)>parent.bottom+1 || el.scrollWidth>el.clientWidth+2)
          problem(el.className+' overflow '+el.textContent.trim().slice(0,42));
      }
    }
  }
  return [...new Set(issues)];
};
