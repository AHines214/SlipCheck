'use strict';
const $=s=>document.querySelector(s), out=$('#results'), input=$('#url'), msg=$('#msg');
function el(parent,tag,text='',cls=''){
  const x=document.createElement(tag);x.textContent=text??'—';if(cls)x.className=cls;parent.append(x);return x;
}
function button(parent,text,action,cls){
  const b=el(parent,'button',text,cls);b.type='button';b.onclick=action;return b;
}
function details(parent,name){const d=el(parent,'details');el(d,'summary',name);return d}
function table(parent,labels,rows){
  const tbl=el(el(parent,'div','','scroll'),'table');
  const head=el(el(tbl,'thead'),'tr');for(const label of labels)el(head,'th',label);
  const body=el(tbl,'tbody');
  for(const row of rows){
    const tr=el(body,'tr');
    for(const cell of row){const td=el(tr,'td');if(typeof cell==='function')cell(td);else td.textContent=cell??'—'}
  }
}
async function api(path,body){
  const r=await fetch(path,{...(body?{method:'POST',headers:{'Content-Type':'application/json','X-Local':'1'},body:JSON.stringify(body)}:{}),signal:AbortSignal.timeout(34000)});
  if(!r.ok)throw Error('Request failed');return r.json()
}
function tabs(parent,labels,render){
  const bar=el(parent,'div','','tabs'),pane=el(parent,'div');
  const buttons=labels.map((v,i)=>button(bar,v,()=>show(i)));
  function show(i){buttons.forEach((b,j)=>b.setAttribute('aria-pressed',String(j===i)));pane.replaceChildren();render(pane,i)}
  show(0)
}
function featureView(parent,t){
  const features=t.features;
  const counts=s=>features.filter(x=>s.includes(x.state)).length;
  const known=counts(['computed','reported']),estimated=counts(['estimated']),missing=counts(['missing']),na=counts(['n/a']);
  const seg=el(parent,'div','','segment');
  for(const [n,color] of [[known,'#b4ee8c'],[estimated,'#f2c479'],[missing,'#52646d'],[na,'#303d43']]){
    if(n){const bar=el(seg,'span');bar.style.flex=n;bar.style.background=color}
  }
  const key=el(parent,'div','','kpi');
  for(const [n,label,cls] of [[known,'calculated / reported','computed'],[estimated,'estimated','estimated'],[missing,'missing','missing'],[na,'N/A','']])el(key,'span',n+' '+label,cls);
  const bar=el(parent,'div','','tabs'),area=el(parent,'div');
  const filter=el(bar,'select');filter.setAttribute('aria-label','Feature status');
  for(const [v,k] of [['known','Available'],['all','All 80'],['missing','Missing'],['estimated','Estimated'],['n/a','N/A']])el(filter,'option',k).value=v;
  const group=el(bar,'select');group.setAttribute('aria-label','Feature category');
  for(const v of ['All categories',...new Set(features.map(x=>x.group))])el(group,'option',v);
  function draw(){
    area.replaceChildren();let last;
    for(const x of features){
      if(group.selectedIndex&&group.value!==x.group)continue;
      if(filter.value==='known'?['missing','n/a'].includes(x.state):filter.value!=='all'&&filter.value!==x.state)continue;
      if(last!==x.group){el(area,'h3',x.group);last=x.group}
      const item=el(area,'div','','feature'),row=el(item,'div','','row');
      el(row,'b',String(x.id).padStart(2,'0')+'  '+x.label);el(row,'strong',x.value,x.state);
      el(item,'p',x.state+' · '+x.note)
    }
    if(!last)el(area,'p','No features match these filters.')
  }
  group.onchange=filter.onchange=draw;draw()
}
function playersView(area,t,c){
  const nba=c.league==='NBA',unit=nba?'Min':'Snaps';
  el(area,'p','Players from the last five recorded team games. Tap a name for up to 50 appearances across teams. Latest box score '+(t.latest_box||'unavailable')+'.');
  const log=el(area,'div','','log');
  async function open(p){
    log.replaceChildren();const box=el(log,'div');el(box,'h3',p.name);
    try{
      const rows=await api('/log',{league:c.league,pid:p.id,cutoff:c.cutoff});
      table(box,['Date','Team','vs',unit,...(nba?['Pts','Reb','Ast','3PM','3PA']:['Pass yd','Rush yd','Rec yd','Rec'])],
        rows.map(r=>[r.day,r.club,r.opponent,r.load,...(nba?[r.pts,r.reb,r.ast,r.triples,r.tpa]:[r.passyd,r.rushyd,r.recyd,r.catches])]));
      if(box.isConnected)log.scrollIntoView({block:'nearest'})
    }catch{el(box,'p','Could not load player history.')}
  }
  if(!nba)t.players.sort((a,b)=>((b.passing||0)+(b.rushing||0)+(b.receiving||0))-((a.passing||0)+(a.rushing||0)+(a.receiving||0)));
  table(area,['Player','Pos','G',unit,...(nba?['Pts','3PM','3PA']:['Pass yd','Rush yd','Rec yd']),unit+' / 14d'],
    t.players.map(p=>[td=>button(td,p.name,()=>open(p)),p.pos,p.games,p.load,...(nba?[p.points,p.threes,p.attempts]:[p.passing,p.rushing,p.receiving]),p.work14]));
  el(area,'p','Per recorded appearance, except games and 14-day total. Missing stats are excluded. Recent participation does not guarantee availability.')
}
function context(card,c,ticker){
  const teams=c.teams, where=[c.venue,c.start?new Date(c.start).toLocaleString(undefined,{dateStyle:'medium',timeStyle:'short'}):''].filter(Boolean);
  el(card,'p',where.join(' · ')+(c.start?' local time':''),'quiet');
  const strip=el(card,'div','','strip');
  for(const t of teams){
    const row=el(strip,'div','','row');el(row,'b',t.team);el(row,'span',t.features[2].value+' games / 14d');
    el(row,'span',t.features[9].value+' rest gap');el(row,'span',t.features[10].value+' est. trip')
  }
  const feat=details(card,'Context • 80 variables per team');
  el(feat,'p','Regular-season results before '+c.cutoff+'. Estimates use scheduled venues. No flight itineraries or private information.');
  const show=()=>{const pane=el(feat,'div');tabs(pane,teams.map(t=>t.team),(a,i)=>featureView(a,teams[i]));return pane};
  let view=show();
  if(c.league==='NFL' && teams[0].features[60].value==='Open air'){
    const btn=button(feat,'Check outdoor forecast',async()=>{
      btn.disabled=true;btn.textContent='Loading…';
      try{const fc=await api('/forecast',{ticker});if(!fc.values){btn.textContent=fc.summary;return}
      for(const t of teams)for(const [i,v] of Object.entries(fc.values))Object.assign(t.features[+i-1],{value:v,note:'Open-Meteo • '+fc.hour+' UTC near the home city. Forecast only.',state:'estimated'});
      view.remove();view=show();btn.textContent='Updated forecast • '+fc.hour+' UTC'
      }catch{btn.textContent='Forecast unavailable. Retry'}finally{btn.disabled=false}
    });el(feat,'p','Optional. Sends approximate home city coordinates to Open-Meteo.')
  }
  const p=details(card,'Players & workload');
  tabs(p,teams.map(t=>t.team),(a,i)=>playersView(a,teams[i],c));
  const g=details(card,'Recent games & venues');
  tabs(g,teams.map(t=>t.team),(a,i)=>table(a,['Date','vs','Score','Venue',...(c.league==='NFL'?['°F','Wind mph']:[])],teams[i].past.map(r=>[r.day,r.opponent,r.points+'–'+r.allowed,r.venue,...(c.league==='NFL'?[r.temp||'—',r.wind||'—']:[])])))
}
function probTier(p){
  if(p==null)return {cls:'c-bad',card:'tier-bad',label:'LOW DATA'};
  if(p<0.45)return {cls:'c-bad',card:'tier-bad',label:'IFFY'};
  if(p<0.65)return {cls:'c-mid',card:'tier-mid',label:'TOSS-UP'};
  return {cls:'c-good',card:'tier-good',label:'STRONG'};
}
function renderCombo(combo){
  if(!combo)return;
  const box=el(out,'article','','combo-top');
  el(box,'small','SLIP OUTLOOK');
  const grid=el(box,'div','','cards');
  const pct=x=>x==null?'—':(100*x).toFixed(x<0.01?2:1)+'%';
  const oneIn=x=>x>0&&x<1?' (~1 in '+Math.max(1,Math.round(1/x)).toLocaleString()+')':'';
  const cells=[];
  const sim=combo.sim;
  if(sim?.correlated_prob!=null)cells.push(['Model (correlated)',pct(sim.correlated_prob)+oneIn(sim.correlated_prob)]);
  if(sim?.market_corr_prob!=null)cells.push(['Your % (correlated)',pct(sim.market_corr_prob)+oneIn(sim.market_corr_prob)]);
  if(sim?.blended_prob!=null)cells.push(['Model + market blend',pct(sim.blended_prob)+oneIn(sim.blended_prob)]);
  if(sim?.combo_edge!=null)cells.push(['Combo edge',(sim.combo_edge>=0?'+':'')+(100*sim.combo_edge).toFixed(2)+'%']);
  if(combo.market_implied!=null)cells.push(['Last trade implied',pct(combo.market_implied)+oneIn(combo.market_implied)]);
  if(combo.independent_product!=null&&sim?.market_corr_prob==null)cells.push(['Raw 50g product ('+combo.used_legs+'/'+combo.total_legs+')',pct(combo.independent_product)+oneIn(combo.independent_product)]);
  if(sim?.corr_lift!=null&&sim.used_legs>1)cells.push(['Correlation lift',sim.corr_lift.toFixed(2)+'× · '+sim.expected_misses+' avg misses']);
  if(combo.ask_price!=null)cells.push(['Current '+combo.side.toUpperCase()+' ask','$'+combo.ask_price.toFixed(4)]);
  if(!cells.length)cells.push(['Combined metrics','Insufficient leg history']);
  for(const [name,value] of cells){const tile=el(grid,'div');el(tile,'span',name);el(tile,'strong',value)}
  if(combo.iffy?.length){
    el(box,'small','IFFY & TOSS-UP LEGS (WEAKEST FIRST)','c-bad');
    table(box,['Leg','Status / detail'],combo.iffy.map(x=>{
      const t=probTier(x.rate);
      return [td=>{const sp=el(td,'span',x.label,t.cls)},td=>{el(td,'span',x.detail,t.cls)}];
    }))
  }
  if(sim?.top_pairs?.length){
    el(box,'small','KEY SAME-GAME CORRELATIONS (GAUSSIAN COPULA, '+sim.n_sims.toLocaleString()+' SIMS)','quiet');
    table(box,['Pair','Signed r','Source'],sim.top_pairs.map(x=>[x.pair,(x.corr>=0?'+':'')+x.corr.toFixed(2),x.source]))
  }
  if(combo.overlaps?.length){
    el(box,'small','EMPIRICAL SAME-GAME OVERLAPS','quiet');
    table(box,['Group','Hit rate','Overlap games'],combo.overlaps.map(o=>[o.label,o.hits+'/'+o.games+' ('+(100*o.rate).toFixed(1)+'%)',o.games]))
  }
  const notes=[];
  if(combo.low_sample?.length)notes.push('Low sample (<20g): '+combo.low_sample.join('; '));
  if(combo.unsupported?.length)notes.push('Unsupported stat (not in weekly box scores): '+combo.unsupported.join('; '));
  if(!combo.low_sample&&!combo.unsupported&&combo.skipped?.length)notes.push('Excluded from raw product: '+combo.skipped.join('; '));
  if(notes.length)el(box,'p',notes.join(' · ')+'.','quiet');
}
function renderLegs(r){
  out.replaceChildren();msg.textContent=r.summary;
  renderCombo(r.combo);
  for(const l of r.legs||[]){
    const md=l.model;
    const refP=md?.prob??l.historical_rate??null;
    const tier=probTier(refP);
    const card=el(out,'article','',tier.card);
    const top=el(card,'small',[l.league,l.side,l.stat].filter(Boolean).join(' • ').toUpperCase());
    el(top,'span',tier.label,'badge '+tier.cls);
    el(card,'h2',l.player+' — '+l.side+' '+l.line+' '+(l.stat||''));
    if(l.hits==null&&!md){
      el(card,'p','Only '+l.games+' eligible appearances (minimum 20 for a rate).','c-bad');
    }else{
      const grid=el(card,'div','','cards');
      const items=[];
      if(md?.prob!=null)items.push(['Model ('+md.confidence+')',(100*md.prob).toFixed(1)+'%',tier.cls]);
      if(l.market_prob!=null)items.push(['Your % (market)',(100*l.market_prob).toFixed(1)+'%','']);
      if(md?.edge!=null)items.push(['Edge ('+md.verdict+')',(md.edge>=0?'+':'')+(100*md.edge).toFixed(1)+'%',md.edge>=0.03?'c-good':(md.edge<=-0.03?'c-bad':'c-mid')]);
      if(l.hits!=null)items.push(['Raw 50g',(100*l.historical_rate).toFixed(1)+'% ('+l.hits+'/'+l.games+')',probTier(l.historical_rate).cls]);
      if(md?.last10_rate!=null)items.push(['Last 10',(100*md.last10_rate).toFixed(1)+'%',probTier(md.last10_rate).cls]);
      if(md?.club_rate!=null&&items.length<4)items.push([md.club+' ('+md.club_n+'g)',(100*md.club_rate).toFixed(1)+'%',probTier(md.club_rate).cls]);
      if(!items.length)items.push(['Record',l.games+' games','']);
      for(const [k,v,cls] of items){
        const tile=el(grid,'div');el(tile,'span',k);el(tile,'strong',v,cls)
      }
      const extra=[l.first&&l.last?l.first+' to '+l.last:'',l.mean_value!=null?'avg '+l.mean_value:'',md?.opp&&md.opp_mult!==1?'vs '+md.opp+' ('+(md.opp_mult>1?'+':'')+((md.opp_mult-1)*100).toFixed(1)+'%)':'',l.mean_attempts!=null?l.mean_attempts+' 3PA/g':''].filter(Boolean).join(' · ');
      el(card,'p',extra+'. Historical appearances + statistical model, not a guarantee.','quiet')
    }
  }
}
function render(r){
  if(r.legs)return renderLegs(r);
  out.replaceChildren();msg.textContent=r.summary;
  renderCombo(r.items?.[0]?.combo);
  for(const m of r.items||[]){
    const mp=m.player?.model?.prob??m.player?.rate??null;
    const tier=m.player?probTier(mp):null;
    const card=el(out,'article','',m.switch?'parent':(tier?tier.card:''));
    const v=m.record;
    const top=el(card,'small',[v?.league,m.side,m.status].filter(Boolean).join(' • ').toUpperCase());
    if(tier)el(top,'span',tier.label,'badge '+tier.cls);
    el(card,'h2',v?v.team+' vs '+v.opponent:m.label);
    if(v)el(card,'div',m.label+' · '+v.day,'quiet');
    if(m.quote)el(card,'p',m.quote,'quiet');
    if(v){
      const grid=el(card,'div','','cards');
      for(const [name,value] of [['Season',v.season],['Last 10',v.last_10],[v.venue==='home'?'Home':'Away',v.venue_record],['vs '+v.opponent,v.meetings]]){
        const box=el(grid,'div');el(box,'span',name);el(box,'strong',value)
      }
      el(card,'div',v.team+' wins–losses'+(v.league==='NFL'?'–ties':'')+' through '+(v.as_of||'unknown')+'. Head-to-head spans all available seasons.','quiet')
    }
    if(m.history)el(card,'p',m.history);
    if(m.player){
      const p=m.player, md=p.model;
      const mnote=md?.prob!=null?` · Model ${(100*md.prob).toFixed(1)}% (${md.confidence}${md.market_prob!=null?`, mkt ${(100*md.market_prob).toFixed(1)}%, edge ${md.edge>=0?'+':''}${(100*md.edge).toFixed(1)}% ${md.verdict}`:''}, last 10 ${(100*md.last10_rate).toFixed(1)}%, ${md.club} ${(100*md.club_rate).toFixed(1)}%${md.opp&&md.opp_mult!==1?`, vs ${md.opp} ${md.opp_mult>1?'+':''}${((md.opp_mult-1)*100).toFixed(1)}%`:''})`:'';
      el(card,'p',p.name+' · '+p.team+' · Mean '+p.average+' across '+p.games+' recorded games through '+p.last+mnote+'.');
      const logs=details(card,'Player game log');
      logs.ontoggle=async()=>{
        if(!logs.open||logs.dataset.loaded)return;logs.dataset.loaded='true';
        try{
          const rows=await api('/log',{league:p.league,pid:p.id,cutoff:p.cutoff});
          table(logs,['Date','Team','Opponent',p.league==='NBA'?'Minutes':'Snaps',p.field],rows.map(r=>[r.day,r.club,r.opponent,r.load,r[p.field]]));
        }catch{el(logs,'p','Log unavailable.')}
      }
    }
    if(m.context)context(card,m.context,m.game_key||m.ticker);
    if(m.choose)for(const side of ['yes','no'])button(card,side.toUpperCase(),()=>run({ticker:m.ticker,side}),'pick');
    if(m.switch)button(card,'Review '+m.switch.toUpperCase()+' instead',()=>run({ticker:m.ticker,side:m.switch}),'pick');
    if(m.rules||m.ticker){const d=details(card,'Market details & rules');el(d,'p',m.ticker);el(d,'p',m.rules)}
  }
}
const picEl=$('#pic'), drop=$('#dropzone'), loadingEl=$('#loading'), loadTitle=$('#loadtitle'), loadSub=$('#loadsub');
function todayIso(){return new Date().toISOString().slice(0,10)}
function isSingleUrl(text){return /^https:\/\/\S+$/.test(text.trim())}
function setBusy(on,title='Checking Slip',sub=''){
  if(drop)drop.hidden=on;
  if(loadingEl)loadingEl.hidden=!on;
  if(loadTitle)loadTitle.textContent=title;
  if(loadSub)loadSub.textContent=sub;
  const go=$('.go');if(go)go.disabled=on;
}
async function shrinkImage(file){
  // Convert HEIC (on Safari) / downscale huge 4K iPhone screenshots to <=1400px PNG for fast, reliable OCR
  try{
    const url=URL.createObjectURL(file);
    const img=await new Promise((res,rej)=>{const i=new Image();i.onload=()=>res(i);i.onerror=rej;i.src=url});
    URL.revokeObjectURL(url);
    const maxW=1400, scale=img.width>maxW?maxW/img.width:1;
    const c=document.createElement('canvas');
    c.width=Math.round(img.width*scale);c.height=Math.round(img.height*scale);
    const ctx=c.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(img,0,0,c.width,c.height);
    const blob=await new Promise(res=>c.toBlob(res,'image/png'));
    return blob||file;
  }catch{return file}
}
let serial=0, lastUrl='';
async function run(choice={},sample=false,overrideText=null){
  const isChoice=Object.keys(choice).length>0;
  const text=(overrideText??(isChoice?lastUrl:input.value)).trim();
  if(!sample&&!text){msg.textContent='Paste a link, slip text, or screenshot first.';return}
  if(!sample&&(isChoice||isSingleUrl(text)))lastUrl=text;
  const id=++serial;out.replaceChildren();msg.textContent='';
  setBusy(true,'Checking Slip',isSingleUrl(text)?'Fetching market details & running model…':'Running correlated model…');
  try{
    let r;
    if(sample)r=await api('/example',{});
    else if(isChoice||isSingleUrl(text))r=await api('/import',{url:text,...choice});
    else r=await api('/analyze',{text,day:todayIso(),confirmed:true});
    if(id===serial){
      render(r);
      input.value='';input.rows=3;
    }
  }catch{if(id===serial)msg.textContent='The request failed. Check your connection and try again.'}
  finally{if(id===serial)setBusy(false)}
}
async function readImage(file){
  if(!file)return;
  const id=++serial;out.replaceChildren();msg.textContent='';
  setBusy(true,'Checking Slip','Reading screenshot…');
  try{
    const payload=await shrinkImage(file);
    const res=await fetch('/ocr',{method:'POST',headers:{'X-Local':'1'},body:payload,signal:AbortSignal.timeout(60000)});
    const data=await res.json();
    if(id!==serial)return;
    if(!res.ok||!data.text){msg.textContent=data.summary||'Could not read text from that image. Try cropping closer to the picks.';return}
    input.value='';
    input.rows=3;
    await run({},false,data.text);
  }catch{if(id===serial)msg.textContent='Screenshot read failed or timed out. Try cropping closer to the picks.'}
  finally{if(id===serial)setBusy(false)}
}
input.oninput=()=>{serial++;out.replaceChildren();msg.textContent='';$('.go').disabled=false};
input.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&isSingleUrl(input.value)){e.preventDefault();run()}};
$('form').onsubmit=e=>{e.preventDefault();run()};
input.onpaste=e=>{
  const item=[...(e.clipboardData?.items||[])].find(i=>i.type.startsWith('image/'));
  if(item){e.preventDefault();readImage(item.getAsFile());return}
  const text=e.clipboardData.getData('text');
  if(isSingleUrl(text)){e.preventDefault();input.value=text.trim();run()}
};
if(picEl)picEl.onchange=()=>{if(picEl.files[0])readImage(picEl.files[0]);picEl.value=''};
if(drop){
  ['dragenter','dragover'].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.add('drag')}));
  ['dragleave','drop'].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.remove('drag')}));
  drop.addEventListener('drop',e=>{const f=[...(e.dataTransfer?.files||[])].find(x=>x.type.startsWith('image/')||/\.(heic|heif)$/i.test(x.name));if(f)readImage(f)});
}
api('/database').then(r=>{
  const sum=(a,key)=>a.reduce((s,v)=>s+v[key],0).toLocaleString();
  $('#totals').textContent=sum(r.games,'games')+' games · '+sum(r.boxes,'lines')+' player records';
  const area=$('#audit');
  table(area,['Season','Finals','Player rows','Teams covered¹','Last box'],r.games.map(g=>{
    const x=r.boxes.find(b=>b.league===g.league&&b.season===g.season);
    return [g.league+' '+g.season,g.games,x?.lines,x?x.team_games+' / '+x.expected:'—',x?.last]
  }));
  el(area,'p','¹ Team games with at least one player row. Season labels use the starting year. Regular season only.');
  for(const [l,a,b] of r.injuries)el(area,'p',l+' public availability summaries • '+a+' to '+b+'. Gaps are possible.')
}).catch(()=>{$('#totals').textContent='Coverage unavailable'});
api('/screen.json').then(r=>{
  const area=$('#screen');el(area,'p','Exploratory tests only. Each candidate is added separately to a season win-rate baseline. Lower validation scores are better. No automatic changes to ticket estimates.');
  for(const [league,x] of Object.entries(r)){
    el(area,'h3',league+' · '+x.validation+' validation games');
    table(area,['Candidate','Brier','Log loss'],[{name:'Baseline',...x.baseline},...x.candidates.slice(0,3)].map(y=>[y.name,y.brier.toFixed(4),y.loss.toFixed(4)]))
  }
  el(area,'p','35 candidates per league. Training seasons 2021–23, validation 2024. The 2025 test season remains untouched. Results may reflect multiple comparisons.')
}).catch(()=>{});
