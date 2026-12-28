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
const INITIALS=new Set(['aj','cj','dj','dk','jj','jk','jr','kj','lj','og','pj','rj','tj','ii','iii','iv']);
function capName(s){
  if(!s)return s;
  return s.split(/\s+/).map(w=>{
    const low=w.toLowerCase();
    if(INITIALS.has(low)||/^[a-z]\.[a-z]\.?$/i.test(w))return w.toUpperCase();
    return w.replace(/(^|[-'’])([a-z])/g,(_,p,c)=>p+c.toUpperCase());
  }).join(' ');
}
function capLegLabel(label){
  // Capitalize leading player name before side/colon (leaves stat names natural)
  const m=label.match(/^(?:(yes|no)\s*[·•:\-]\s*)?(.+?)(\s+(?:over|under|higher|lower|more|less|\d+\+|:).*)$/i);
  if(!m)return label;
  return (m[1]?m[1][0].toUpperCase()+m[1].slice(1).toLowerCase()+' · ':'')+capName(m[2])+m[3];
}
const NFL_CODES={
  'Arizona Cardinals':'ARI','Atlanta Falcons':'ATL','Baltimore Ravens':'BAL','Buffalo Bills':'BUF',
  'Carolina Panthers':'CAR','Chicago Bears':'CHI','Cincinnati Bengals':'CIN','Cleveland Browns':'CLE',
  'Dallas Cowboys':'DAL','Denver Broncos':'DEN','Detroit Lions':'DET','Green Bay Packers':'GB',
  'Houston Texans':'HOU','Indianapolis Colts':'IND','Jacksonville Jaguars':'JAX','Kansas City Chiefs':'KC',
  'Las Vegas Raiders':'LV','Los Angeles Chargers':'LAC','Los Angeles Rams':'LAR','Miami Dolphins':'MIA',
  'Minnesota Vikings':'MIN','New England Patriots':'NE','New Orleans Saints':'NO','New York Giants':'NYG',
  'New York Jets':'NYJ','Philadelphia Eagles':'PHI','Pittsburgh Steelers':'PIT','San Francisco 49ers':'SF',
  'Seattle Seahawks':'SEA','Tampa Bay Buccaneers':'TB','Tennessee Titans':'TEN','Washington Commanders':'WAS',
};
const NFL_CODE_RE=new RegExp('\\b('+Object.keys(NFL_CODES).sort((a,b)=>b.length-a.length).map(k=>k.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|')+')\\b','gi');
const NFL_CODE_MAP_LOW=Object.fromEntries(Object.entries(NFL_CODES).map(([k,v])=>[k.toLowerCase(),v]));
function abbrevNflTeams(text){
  if(!text)return text;
  let s=text.replace(NFL_CODE_RE,m=>NFL_CODE_MAP_LOW[m.toLowerCase()]||m);
  // Also tidy partial OCR strings like "MIN Vikings to win" -> "MIN to win"
  s=s.replace(/\b(ARI|ATL|BAL|BUF|CAR|CHI|CIN|CLE|DAL|DEN|DET|GB|HOU|IND|JAX|KC|LV|LAC|LAR|MIA|MIN|NE|NO|NYG|NYJ|PHI|PIT|SF|SEA|TB|TEN|WAS)\s+(?:Cardinals|Falcons|Ravens|Bills|Panthers|Bears|Bengals|Browns|Cowboys|Broncos|Lions|Packers|Texans|Colts|Jaguars|Chiefs|Raiders|Chargers|Rams|Dolphins|Vikings|Patriots|Saints|Giants|Jets|Eagles|Steelers|49ers|Seahawks|Buccaneers|Titans|Commanders)\b/gi,(_,c)=>c.toUpperCase());
  return s;
}
const COMPACT_STATS={
  'points':'Pts','pts':'Pts','rebounds':'Reb','reb':'Reb','assists':'Ast','ast':'Ast',
  'made threes':'3PM','threes':'3PM','3pm':'3PM','3-pt attempts':'3PA','3pa':'3PA',
  'steals':'Stl','blocks':'Blk','steals+blocks':'Stl+Blk','stocks':'Stl+Blk',
  'turnovers':'TO','offensive rebounds':'OReb','defensive rebounds':'DReb','minutes':'Min',
  'fg attempts':'FGA','fg made':'FGM','ft attempts':'FTA','ft made':'FTM','fouls':'PF',
  'plus/minus':'+/-','double-double':'DD','triple-double':'TD',
  'pts+reb+ast':'PRA','pts+reb':'P+R','pts+ast':'P+A','reb+ast':'R+A',
  'pass yards':'Pass Yds','passyd':'Pass Yds','rush yards':'Rush Yds','rushyd':'Rush Yds',
  'receiving yards':'Rec Yds','recyd':'Rec Yds','pass + rush yards':'Pass+Rush Yds',
  'rush + rec yards':'Rush+Rec Yds','pass tds':'Pass TD','rush tds':'Rush TD',
  'receiving tds':'Rec TD','total tds':'Total TD','anytime td':'Anytime TD',
  'receptions':'Rec','pass attempts':'Pass Att','rush attempts':'Rush Att','targets':'Tgt',
  'completions':'Comp','interceptions thrown':'INT','sacks':'Sacks','def_sacks':'Sacks',
  'sacks taken':'Sacks Taken','tackles':'Tkl','solo tackles':'Solo Tkl',
  'tackles for loss':'TFL','def interceptions':'Def INT','passes defended':'PD',
  'qb hits':'QB Hits','forced fumbles':'FF','fumbles lost':'Fum',
  'field goals made':'FGM','extra points made':'XP','kicking points':'Kick Pts',
  'longest rush':'Long Rush','longest reception':'Long Rec','longest fg':'Long FG',
  'offensive snaps':'Off Snaps','defensive snaps':'Def Snaps',
  'passing 1st downs':'Pass 1st','rushing 1st downs':'Rush 1st','receiving 1st downs':'Rec 1st',
  'shots on goal':'SOG','goals':'Goals','saves':'Saves','power play points':'PP Pts',
  'strikeouts':'K','hits':'Hits','home runs':'HR','total bases':'TB','rbi':'RBI',
};
function shortStatLabel(stat,col){
  const k=(stat||'').toLowerCase().trim();
  if(COMPACT_STATS[k])return COMPACT_STATS[k];
  const ck=(col||'').toLowerCase().trim();
  if(COMPACT_STATS[ck])return COMPACT_STATS[ck];
  return fmtStatTitle(stat||'');
}
function statNoun(stat){
  const k=(stat||'').toLowerCase().trim();
  const map={
    'made threes':'3-pointers','3-pt attempts':'3-point attempts',
    'pts+reb+ast':'points + rebounds + assists','pts+reb':'points + rebounds',
    'pts+ast':'points + assists','reb+ast':'rebounds + assists',
    'pass yards':'passing yards','rush yards':'rushing yards','receiving yards':'receiving yards',
    'pass tds':'passing TDs','rush tds':'rushing TDs','receiving tds':'receiving TDs',
    'anytime td':'touchdowns','total tds':'total TDs',
    'def interceptions':'interceptions','fg attempts':'field goal attempts',
  };
  return map[k]||k||'this stat';
}
function confWord(c){
  return c==='high'?'reliable sample':(c==='medium'?'moderate sample':'small sample');
}
function confLabel(c){
  return c==='high'?'solid data':(c==='medium'?'moderate data':'limited data');
}
function verdictLabel(v){
  return v==='value'?'good value':(v==='fade'?'overpriced':'fair price');
}
function liftPlain(lift){
  if(lift==null||!isFinite(lift))return '';
  const diff=Math.round((lift-1)*100);
  if(lift>=1.01)return `${lift.toFixed(2)}× boost ≈ ~${diff}% more likely to hit together than separate picks`;
  if(lift<=0.99)return `${lift.toFixed(2)}× drag ≈ ~${Math.abs(diff)}% less likely because picks pull against each other`;
  return `${lift.toFixed(2)}× neutral — about the same as separate picks`;
}
function liftShort(lift){
  if(lift==null||!isFinite(lift))return '—';
  const diff=Math.round((lift-1)*100);
  if(lift>=1.01)return `${lift.toFixed(2)}× (+${diff}% boost)`;
  if(lift<=0.99)return `${lift.toFixed(2)}× (${diff}% drag)`;
  return `${lift.toFixed(2)}× (neutral)`;
}
function corrLabel(r){
  const mag=Math.abs(r), str=mag>=0.40?'Strong':(mag>=0.25?'Moderate':'Mild');
  const dir=r>=0?'hit together':'trade off';
  return `${str} · ${dir} (${r>=0?'+':''}${r.toFixed(2)})`;
}
function oppNote(opp,mult,side,stat){
  if(!opp||mult==null||mult===1)return '';
  const pct=Math.abs((mult-1)*100).toFixed(1);
  if(parseFloat(pct)<0.1)return '';
  const more=mult>1;
  const helps=(side==='over'||side==='yes')?more:!more;
  const noun=statNoun(stat);
  return `${opp} gives up ${pct}% ${more?'more':'fewer'} ${noun} to this position than an average team (${helps?'better spot':'tougher spot'})`;
}
function laymanFactor(raw){
  if(!raw)return '';
  let s=String(raw).trim();
  // Convert shorthand team strength jargon into plain English
  s=s.replace(/SOS-adj(?:usted)?\s+rating\s*([+\-]?\d+(?:\.\d+)?)\s*vs\s*([+\-]?\d+(?:\.\d+)?)/i,(_,a,b)=>{
    const va=parseFloat(a), vb=parseFloat(b);
    return `Strength vs schedule: this team scores ~${Math.abs(va).toFixed(1)} pts/g ${va>=0?'above':'below'} average, opponent is ~${Math.abs(vb).toFixed(1)} pts/g ${vb>=0?'above':'below'} average`;
  });
  s=s.replace(/^Schedule-adjusted strength:\s*/i,'Strength vs schedule: ');
  s=s.replace(/\bH2H\s+vs\s+([A-Z]{2,3}):\s*(\d+)[-–](\d+)/i,(_,opp,w,l)=>`Recent head-to-head vs ${opp}: ${w} win${w==='1'?'':'s'}, ${l} loss${l==='1'?'':'es'}`);
  s=s.replace(/\bopp\s+allows\s+([+\-]?)(\d+(?:\.\d+)?)%/i,(_,sg,p)=>`opponent gives up ${p}% ${sg==='-'?'less':'more'} than average`);
  s=s.replace(/\bHigh-scoring env\b/i,'Fast, high-scoring game expected');
  s=s.replace(/\bLow-scoring grind\b/i,'Lower-scoring, slower game expected');
  s=s.replace(/\s*\(usage vacuum\)/i,' (could open up extra touches/minutes)');
  s=s.replace(/\bBack-to-back\b/i,'Playing on a back-to-back');
  s=s.replace(/\b(\d+)h timezone shift\b/i,'$1-hour time-zone change');
  return s;
}
function formatOutList(list){
  return (list||[]).map(p=>`${p.name} (${p.status}${p.key?' · starter':''})`).join(', ');
}
function probTier(p){
  if(p==null)return {cls:'c-info',card:'tier-mid',label:'LIMITED DATA'};
  if(p<0.45)return {cls:'c-bad',card:'tier-bad',label:'WEAK'};
  if(p<0.65)return {cls:'c-mid',card:'tier-mid',label:'TOSS-UP'};
  return {cls:'c-good',card:'tier-good',label:'STRONG'};
}
function shortLegTitle(l){
  const teamKinds=['moneyline','spread','puck line','run line','game total'];
  if(teamKinds.includes(l.stat)){
    return l.league==='NFL'?abbrevNflTeams(l.player):l.player;
  }
  const sideCap=l.side?l.side[0].toUpperCase()+l.side.slice(1).toLowerCase():'';
  const statTag=shortStatLabel(l.stat,l.col);
  return `${capName(l.player)} ${sideCap} ${l.line}${statTag?' '+statTag:''}`;
}
function fmtStatTitle(s){
  if(!s)return '';
  return s.replace(/\b[a-z]/g,c=>c.toUpperCase());
}
function renderSnapshot(r){
  const legs=r.legs||[];if(!legs.length)return;
  const sim=r.combo?.sim;
  const topP=sim?.blended_prob??sim?.correlated_prob??r.combo?.independent_product??(legs.length===1?(legs[0].model?.prob??legs[0].historical_rate??null):null);
  const st=probTier(topP);
  const pct=x=>x==null?'—':(100*x).toFixed(x<0.01?2:1)+'%';
  const oneIn=x=>x>0&&x<1?'~1 in '+Math.max(1,Math.round(1/x)).toLocaleString():'';
  let good=0,mid=0,bad=0,info=0;
  for(const l of legs){
    const p=l.model?.prob??l.historical_rate??null;
    if(p==null)info++;else if(p<0.45)bad++;else if(p<0.65)mid++;else good++;
  }
  const snap=el(out,'article','','snapshot '+st.card);
  const snapHdr=el(snap,'h2','Parlay Snapshot','snap-title '+st.cls);
  el(snapHdr,'span',st.label,'badge '+st.cls);
  const row=el(snap,'div','','snap-top');
  const hero=el(row,'div','','snap-hero');
  el(hero,'strong',topP!=null?pct(topP):'—',st.cls);
  const sub=oneIn(topP);
  if(sub)el(hero,'span',sub,'quiet');
  const counts=el(row,'div','','snap-counts');
  if(good)el(counts,'span',good+' Strong','badge c-good');
  if(mid)el(counts,'span',mid+' Toss-up','badge c-mid');
  if(bad)el(counts,'span',bad+' Weak','badge c-bad');
  if(info)el(counts,'span',info+' Limited','badge c-info');
  // Plain-English snapshot summary explaining WHY it is weak, toss-up, or strong — naming the exact legs
  const scored=legs.map(l=>({title:shortLegTitle(l),p:l.model?.prob??l.historical_rate??null,g:l.games??0})).filter(x=>x.p!=null).sort((a,b)=>a.p-b.p);
  const weakLegs=scored.filter(x=>x.p<0.45);
  const midLegs=scored.filter(x=>x.p>=0.45&&x.p<0.65);
  const strongLegs=scored.filter(x=>x.p>=0.65).slice().reverse();
  const fmtList=arr=>arr.slice(0,3).map(x=>`${x.title} (${(100*x.p).toFixed(0)}%)`).join(', ')+(arr.length>3?` +${arr.length-3} more`:'');
  const parts=[];
  if(legs.length===1){
    const s=scored[0];
    if(!s)parts.push('Limited game history — too early for a confident read.');
    else if(s.p<0.45)parts.push(`Weak because projected chance is only ${(100*s.p).toFixed(1)}%${s.g<20?' with limited history ('+s.g+'g)':''}.`);
    else if(s.p<0.65)parts.push(`Toss-up because projected chance is ${(100*s.p).toFixed(1)}% — close to a coin flip.`);
    else parts.push(`Strong because projected chance is ${(100*s.p).toFixed(1)}% with consistent backing.`);
  }else if(topP!=null){
    if(topP<0.45){
      if(weakLegs.length)parts.push(`Weak because ${fmtList(weakLegs)} ${weakLegs.length===1?'is':'are'} dragging the slip down.`);
      else if(midLegs.length)parts.push(`Weak overall — no single bad leg, but combining ${legs.length} legs (incl. ${fmtList(midLegs)}) multiplies the risk.`);
      else parts.push(`Weak combined odds simply from stacking ${legs.length} legs together.`);
    }else if(topP<0.65){
      if(weakLegs.length)parts.push(`Toss-up because ${fmtList(weakLegs)} ${weakLegs.length===1?'pulls':'pull'} it down against ${strongLegs.length?fmtList(strongLegs):'the rest'}.`);
      else if(midLegs.length)parts.push(`Toss-up because ${fmtList(midLegs)} keep${midLegs.length===1?'s':''} this slip near a coin flip.`);
      else parts.push(`Toss-up overall — solid legs, lowered by combining ${legs.length} picks.`);
    }else{
      if(strongLegs.length)parts.push(`Strong because ${fmtList(strongLegs)} ${strongLegs.length===1?'leads':'lead'} this slip.`);
      else parts.push(`Strong combined outlook across all ${legs.length} legs.`);
    }
    if(info)parts.push(`${info} leg${info===1?' has':'s have'} limited game history.`);
    if(sim?.corr_lift!=null&&sim.used_legs>1){
      if(sim.corr_lift>=1.08)parts.push(`Same-game picks tend to hit together (${sim.corr_lift.toFixed(2)}× boost).`);
      else if(sim.corr_lift<=0.92)parts.push(`Some picks pull against each other (${sim.corr_lift.toFixed(2)}×).`);
    }
  }
  if(parts.length)el(snap,'p',parts.join(' '),'snap-summary');
  const strip=el(snap,'div','','snap-pills');
  legs.forEach((l,idx)=>{
    const p=l.model?.prob??l.historical_rate??null;
    const t=probTier(p);
    const pill=button(strip,`${shortLegTitle(l)}${p!=null?' · '+(100*p).toFixed(0)+'%':''}`,()=>{
      const target=document.getElementById('leg-'+idx);
      if(target)target.scrollIntoView({behavior:'smooth',block:'center'});
    },'snap-pill '+t.cls);
    pill.title='Jump to '+shortLegTitle(l);
  });
  if(lastSlipText){
    const acts=el(snap,'div','','snap-acts');
    const addBtn=button(acts,'+ Add another screenshot',()=>{
      appendMode=true;
      if(picEl)picEl.click();
    },'mini-btn');
    addBtn.title='Merge another screenshot into this slip';
  }
}
function renderWarnings(r){
  const legs=r.legs||[];
  if(!legs.length)return;
  const flagged=[];
  let totalFlags=0;
  legs.forEach((l,idx)=>{
    const ws=Array.isArray(l.warnings)?l.warnings.filter(Boolean):[];
    if(ws.length){
      totalFlags+=ws.length;
      const p=l.model?.prob??l.historical_rate??null;
      flagged.push({idx,title:shortLegTitle(l),p,tier:probTier(p),warnings:ws});
    }
  });
  if(!flagged.length){
    const clean=el(out,'article','','warnings-card warnings-clean');
    el(clean,'span','✓ No major red flags across these picks.');
    return;
  }
  const hasBad=flagged.some(x=>x.p!=null&&x.p<0.45);
  const card=el(out,'article','','warnings-card '+(hasBad?'tier-bad':'tier-mid'));
  const d=el(card,'details');
  const sum=el(d,'summary');
  const titleWrap=el(sum,'span','','warn-title');
  el(titleWrap,'span',`Warnings (${flagged.length})`,hasBad?'c-bad':'c-mid');
  el(titleWrap,'span',`${totalFlags} flag${totalFlags===1?'':'s'}`,'badge '+(hasBad?'c-bad':'c-mid'));
  el(sum,'span','Tap to view data-backed risks & jump to pick','warn-hint');
  const list=el(d,'div','','warn-list');
  for(const item of flagged){
    const box=el(list,'div','','warn-item');
    const jump=button(box,'',()=>{
      const target=document.getElementById('leg-'+item.idx);
      if(target)target.scrollIntoView({behavior:'smooth',block:'center'});
    },'warn-jump');
    el(jump,'span',item.title+(item.p!=null?' · '+(100*item.p).toFixed(0)+'%':''),item.tier.cls);
    el(jump,'span',item.tier.label,'badge '+item.tier.cls);
    const ul=el(box,'ul','','warn-bullets');
    for(const w of item.warnings)el(ul,'li',w);
  }
}
function renderCombo(combo){
  if(!combo)return;
  const box=el(out,'article','','combo-top');
  const grid=el(box,'div','','cards');
  const pct=x=>x==null?'—':(100*x).toFixed(x<0.01?2:1)+'%';
  const oneIn=x=>x>0&&x<1?' (~1 in '+Math.max(1,Math.round(1/x)).toLocaleString()+')':'';
  const cells=[];
  const sim=combo.sim;
  if(sim?.correlated_prob!=null)cells.push(['Correlated odds',pct(sim.correlated_prob)+oneIn(sim.correlated_prob)]);
  if(sim?.market_corr_prob!=null)cells.push(['Market correlated odds',pct(sim.market_corr_prob)+oneIn(sim.market_corr_prob)]);
  if(sim?.blended_prob!=null)cells.push(['Blended estimate',pct(sim.blended_prob)+oneIn(sim.blended_prob)]);
  if(sim?.combo_edge!=null){
    const e=sim.combo_edge;
    const hint=e>=0.002?' (model likes it)':(e<=-0.002?' (price looks high)':' (close to price)');
    cells.push(['Slip value',(e>=0?'+':'')+(100*e).toFixed(2)+'%'+hint]);
  }
  if(combo.market_implied!=null)cells.push(['Last trade implied',pct(combo.market_implied)+oneIn(combo.market_implied)]);
  if(combo.independent_product!=null&&sim?.market_corr_prob==null)cells.push(['Simple 50-game odds',pct(combo.independent_product)+oneIn(combo.independent_product)]);
  if(sim?.corr_lift!=null&&sim.used_legs>1)cells.push(['Same-game boost',sim.corr_lift.toFixed(2)+'× · ~'+sim.expected_misses+' misses']);
  if(combo.ask_price!=null)cells.push(['Current '+combo.side.toUpperCase()+' ask','$'+combo.ask_price.toFixed(4)]);
  if(!cells.length)cells.push(['Slip summary','Not enough player data']);
  for(const [name,value] of cells){const tile=el(grid,'div');el(tile,'span',name);el(tile,'strong',value)}
  if(sim?.correlated_prob!=null||sim?.corr_lift!=null){
    const liftMsg=sim?.corr_lift!=null&&sim.used_legs>1?` Same-game boost: ${liftPlain(sim.corr_lift)}.`:'';
    el(box,'p',`Correlated odds adjust for picks in the same game moving together instead of treating every pick as separate.${liftMsg}`,'combo-note');
  }
  if(combo.iffy?.length){
    const realWeak=combo.iffy.filter(x=>x.rate!=null);
    const lowData=combo.iffy.filter(x=>x.rate==null);
    if(realWeak.length){
      el(box,'h3','Weak strength','c-bad');
      table(box,['Pick','Status'],realWeak.map(x=>{
        const t=probTier(x.rate);
        return [td=>{el(td,'span',capLegLabel(x.label),t.cls)},td=>{el(td,'span',x.detail.replace(/\bModel\b/g,'Projected').replace(/\braw\b/g,'past 50'),t.cls)}];
      }))
    }
    if(lowData.length){
      el(box,'h3','Limited history','c-info');
      table(box,['Pick','Why uncertain'],lowData.map(x=>[
        td=>{el(td,'span',capLegLabel(x.label),'c-info')},
        td=>{el(td,'span',x.detail.replace(/\bmodel\b/gi,'projected'),'c-info')}
      ]))
    }
  }
  const notes=[];
  if(combo.unsupported?.length)notes.push('Not in stats: '+combo.unsupported.map(capLegLabel).join('; '));
  if(notes.length)el(box,'p',notes.join(' · ')+'.','quiet');
  if(sim?.groups?.length){
    for(const g of sim.groups){
      const gt=probTier(g.correlated_prob);
      const gc=el(out,'article','','group-card '+gt.card);
      const gh=el(gc,'div','','group-head');
      const gTitleWrap=el(gh,'div');
      const titleTxt=(g.matchup||g.label||'Same-game group')+(g.legs?` · ${g.legs} legs`:'');
      el(gTitleWrap,'h3',g.lg==='NFL'?abbrevNflTeams(titleTxt):titleTxt,gt.cls);
      if(g.lg)el(gTitleWrap,'div',`${g.lg} correlated cluster · independent of other games`,'group-sub');
      el(gh,'span',gt.label,'badge '+gt.cls);

      const gGrid=el(gc,'div','','cards');
      const gTiles=[
        ['Correlated chance',pct(g.correlated_prob)+oneIn(g.correlated_prob),gt.cls],
        ['If separate',pct(g.independent_prob),''],
        ['Same-game link',liftShort(g.lift),g.lift>=1.08?'c-good':(g.lift<=0.92?'c-mid':'')],
      ];
      for(const [k,v,cls] of gTiles){const t=el(gGrid,'div');el(t,'span',k);el(t,'strong',v,cls)}
      if(g.lift!=null)el(gc,'p',`In this game, ${liftPlain(g.lift)}.`,'snap-summary');

      if(g.leg_labels?.length){
        el(gc,'div','','quiet').textContent='Picks in this game:';
        const glWrap=el(gc,'div','','group-legs');
        for(const lbl of g.leg_labels){
          const txt=g.lg==='NFL'?abbrevNflTeams(capLegLabel(lbl)):capLegLabel(lbl);
          el(glWrap,'span',txt,'group-leg-chip');
        }
      }
      const keyOuts=g.key_outs||{};
      const outTeams=Object.entries(keyOuts).filter(([,arr])=>Array.isArray(arr)&&arr.length);
      if(outTeams.length){
        const ob=el(gc,'div','','group-outs');
        el(ob,'strong','Key starters out: ');
        const parts=outTeams.map(([club,arr])=>`${club}: ${formatOutList(arr)}`);
        el(ob,'span',parts.join(' · '));
      }
      if(g.pairs?.length){
        const ph=el(gc,'div','','corr-head');
        el(ph,'h3','How picks in this game move together');
        const key=el(ph,'div','','corr-key');
        el(key,'span','+ Hit together','c-good');
        el(key,'span','·','quiet');
        el(key,'span','− Trade off','c-mid');
        table(gc,['Picks','Trend'],g.pairs.map(x=>{
          const pairTxt=x.pair.split(' ↔ ').map(s=>g.lg==='NFL'?abbrevNflTeams(capLegLabel(s)):capLegLabel(s)).join(' ↔ ');
          return [pairTxt,td=>{el(td,'span',corrLabel(x.corr),x.corr>=0?'c-good':'c-mid')}];
        }));
      }
    }
    if(sim.groups.length>1){
      el(out,'p','Each game card above is independent of the others — outcomes in one game do not affect another.','groups-note');
    }
  }else if(sim?.top_pairs?.length){
    const ct=probTier(sim.correlated_prob);
    const cbox=el(out,'article','',ct.card);
    const ph=el(cbox,'div','','corr-head');
    el(ph,'h3','How these picks move together');
    const key=el(ph,'div','','corr-key');
    el(key,'span','+ Hit together','c-good');
    el(key,'span','·','quiet');
    el(key,'span','− Trade off','c-mid');
    table(cbox,['Picks','Trend','Based on'],sim.top_pairs.map(x=>[
      x.pair.split(' ↔ ').map(capLegLabel).join(' ↔ '),
      td=>{el(td,'span',corrLabel(x.corr),x.corr>=0?'c-good':'c-mid')},
      x.source.replace('data (','past ').replace('g) + prior',' games').replace('domain prior','sport trend')
    ]));
  }
}
function legReason(l,refP,isTeam){
  const md=l.model;
  if(refP==null)return `Limited data — only ${l.games} game${l.games===1?'':'s'} on record so far, too early to call reliably.`;
  const cues=[];
  if(l.hits!=null&&l.historical_rate!=null){
    const hrPct=Math.round(100*l.historical_rate);
    if(md?.last10_rate!=null){
      const l10Pct=Math.round(100*md.last10_rate);
      const diff=md.last10_rate-l.historical_rate;
      const trend=diff>=0.10?' — hot lately':(diff<=-0.10?' — cooling off':'');
      cues.push(`hit ${hrPct}% of past ${l.games} games (${l10Pct}% last ${md.sample?.recent?.length??Math.min(10,l.games||10)}${trend})`);
    }else{
      cues.push(`hit ${hrPct}% of past ${l.games} games`);
    }
  }else if(isTeam&&l.mean_value!=null){
    if(l.stat==='game total')cues.push(`projected game total is ${l.mean_value} vs ${l.line}`);
    else cues.push(`projected win margin is ${l.mean_value>=0?'by ~'+l.mean_value:'trailing by ~'+Math.abs(l.mean_value)} pts`);
  }else{
    cues.push(`projected chance is ${(100*refP).toFixed(1)}%`);
  }
  if(md?.opp&&md?.opp_mult!=null&&md.opp_mult!==1){
    const pctD=Math.abs((md.opp_mult-1)*100).toFixed(1);
    const more=md.opp_mult>1;
    const helps=(l.side==='over'||l.side==='yes')?more:!more;
    if(parseFloat(pctD)>=2)cues.push(`${md.opp} allows ${pctD}% ${more?'more':'fewer'} ${statNoun(l.stat)} than average (${helps?'better spot':'tougher spot'})`);
  }
  if(md?.edge!=null&&Math.abs(md.edge)>=0.03){
    const ePct=Math.abs(100*md.edge).toFixed(1);
    cues.push(md.edge>0?`${ePct}% above market price`:`${ePct}% below market price`);
  }
  const f0=md?.factors?.[0];
  if(f0&&cues.length<3&&!f0.toLowerCase().startsWith('projected '))cues.push(laymanFactor(f0));
  if(l.games<20)cues.push(`small sample (${l.games} games)`);
  const lead=refP<0.45?'Weak because':(refP<0.65?'Toss-up because':'Strong because');
  return `${lead} ${cues.join('; ')}.`;
}
function renderThingsToConsider(card,l,isTeam){
  const md=l.model||{};
  const items=[];
  const outs=[];
  if(Array.isArray(l.team_out)&&l.team_out.length){
    outs.push(`${md.club||'Team'} out: ${formatOutList(l.team_out)}`);
  }
  if(Array.isArray(l.opp_out)&&l.opp_out.length){
    outs.push(`${md.opp||'Opponent'} out: ${formatOutList(l.opp_out)}`);
  }
  const sampleParts=[];
  if(l.games!=null){
    const confStr=md.confidence?` (${confWord(md.confidence)})`:'';
    sampleParts.push(`Based on ${l.games} past game${l.games===1?'':'s'}${confStr}`);
  }
  if(md.ci95)sampleParts.push(`Typical hit-rate range: ${(100*md.ci95[0]).toFixed(0)}%–${(100*md.ci95[1]).toFixed(0)}%`);
  if(l.mean_value!=null){
    if(l.stat==='game total'){
      sampleParts.push(`Projected total: ~${l.mean_value}`);
    }else if(isTeam){
      const teamCode=md.club||'';
      const u=l.league==='NHL'?'goals':(l.league==='MLB'?'runs':'pts');
      sampleParts.push(l.mean_value>=0
        ?`Projected win margin: ${teamCode?teamCode+' ':''}by ~${l.mean_value} ${u}`
        :`Projected win margin: ${teamCode?teamCode+' ':''}trails by ~${Math.abs(l.mean_value)} ${u}`);
    }else{
      sampleParts.push(`Average: ${l.mean_value} ${statNoun(l.stat)} per game`);
    }
  }
  if(sampleParts.length)items.push({text:sampleParts.join('. ')+'.',cls:''});

  const oNote=oppNote(md.opp,md.opp_mult,l.side,l.stat);
  if(oNote)items.push({text:oNote+'.',cls:''});

  if(l.mean_attempts!=null)items.push({text:`Takes about ${l.mean_attempts} 3-point attempts per game.`,cls:''});

  if(md.two_stage){
    const ts=md.two_stage;
    const per=ts.unit==='min'?'min':'snap';
    const statUnit=shortStatLabel(l.stat,l.col).toLowerCase();
    items.push({text:`Role estimate: ~${ts.load} ${ts.unit}/game × ${ts.rate} ${statUnit}/${per} ≈ ${ts.proj} ${statUnit}.`,cls:''});
  }
  if(Array.isArray(md.factors)){
    for(const f of md.factors){
      const clean=laymanFactor(f);
      if(clean)items.push({text:clean+(clean.endsWith('.')?'':'.'),cls:''});
    }
  }
  if(md.hidden_delta){
    const shift=(100*md.hidden_delta).toFixed(1);
    const sign=md.hidden_delta>=0?'+':'−';
    items.push({text:`Game context adjustment (rest, venue, weather, role trend): ${sign}${Math.abs(parseFloat(shift))}%.`,cls:'consider-muted'});
  }
  if(!outs.length&&!items.length)return;
  const box=el(card,'details','','consider-box');
  const sum=el(box,'summary');
  el(sum,'span','Things to consider');
  const metaParts=[];
  if(outs.length)metaParts.push('Injuries listed');
  metaParts.push(`${outs.length+items.length} note${outs.length+items.length===1?'':'s'}`);
  el(sum,'span',metaParts.join(' · '),'consider-meta');
  const ul=el(box,'ul','','consider-list');
  for(const o of outs)el(ul,'li',o,'out-item');
  for(const it of items)el(ul,'li',it.text,it.cls);
}
function renderSample(card, sample, league){
  if(!sample?.recent?.length)return;
  const box=el(card,'details','','sample-info');
  const lag=sample.gap_days;
  const caution=lag>(league==='NFL'?21:10)||sample.effective_games<10;
  const label=sample.games+' games · latest '+sample.newest;
  el(box,'summary',label,caution?'c-mid':'');
  if(caution)box.open=true;
  el(box,'p','Last recorded game was '+lag+' day'+(lag===1?'':'s')+' before the analysis date. A gap can reflect missing data, rest or the offseason.');
  el(box,'strong','Recent results · newest first');
  const values=el(box,'div','','sample-values');
  for(const v of sample.recent)el(values,'span',String(v));
  el(box,'p','After weighting by recency and team, the sample is equivalent in size to '+sample.effective_games+' equally weighted games. This does not measure forecast accuracy.');
}
function renderLegs(r){
  out.replaceChildren();msg.textContent=r.summary;
  renderSnapshot(r);
  renderWarnings(r);
  renderCombo(r.combo);
  const teamKinds=['moneyline','spread','puck line','run line','game total'];
  (r.legs||[]).forEach((l,idx)=>{
    const md=l.model;
    const refP=md?.prob??l.historical_rate??null;
    const tier=probTier(refP);
    const card=el(out,'article','',tier.card);
    card.id='leg-'+idx;
    const head=el(card,'div','','leg-head');
    const titleWrap=el(head,'div','','leg-title');
    const isTeam=teamKinds.includes(l.stat);
    const mainTxt=isTeam?l.player:capName(l.player);
    el(titleWrap,'h2',mainTxt,tier.cls);
    const sideCap=l.side?l.side[0].toUpperCase()+l.side.slice(1).toLowerCase():'';
    const subParts=isTeam
      ?[fmtStatTitle(l.stat),l.league]
      :[`${sideCap} ${l.line} ${fmtStatTitle(l.stat)}`,l.league];
    const subRow=el(titleWrap,'div',subParts.filter(Boolean).join(' · '),'leg-sub');
    if(l.games<20)el(subRow,'span','Limited data ('+l.games+'g)','badge c-info');
    const right=el(head,'div','','leg-right');
    if(refP!=null)el(right,'span',(100*refP).toFixed(1)+'%','leg-pct '+tier.cls);
    el(right,'span',tier.label,'badge '+tier.cls);
    const acts=el(right,'span','','leg-actions');
    if(l.pid&&l.col){
      button(acts,'Ladder',async()=>{
        let box=card.querySelector('.ladder-box');
        if(box){box.remove();return}
        box=el(card,'div','','ladder-box');
        el(box,'h3','Alternate lines');
        try{
          const ld=await api('/ladder',{league:l.league,pid:l.pid,col:l.col,side:l.side,line:l.line,day:todayIso()});
          if(ld.lines?.length){
            table(box,['Line','Projected','Past 50g'],ld.lines.map(x=>{
              const lt=probTier(x.prob);
              return [(x.current?'▸ ':'')+sideCap+' '+x.line,td=>{el(td,'span',x.prob!=null?(100*x.prob).toFixed(1)+'%':'—',lt.cls)},x.raw_rate!=null?(100*x.raw_rate).toFixed(1)+'%':'—'];
            }));
          }
        }catch{el(box,'p','Ladder unavailable.','quiet')}
      },'mini-btn');
    }
    if(r.legs.length>1&&l.source_line&&lastSlipText){
      button(acts,'×',()=>{
        const target=l.source_line.trim().toLowerCase();
        const kept=lastSlipText.split('\n').filter(ln=>ln.trim().toLowerCase()!==target).join('\n').trim();
        if(kept)run({},false,kept);
      },'mini-btn drop');
    }
    el(card,'p',legReason(l,refP,isTeam),'snap-summary');
    if(l.hits==null&&!md){
      el(card,'p','Only '+l.games+' games on record so far — too early for a reliable trend.','c-info');
    }else{
      const grid=el(card,'div','','cards');
      const items=[];
      if(md?.prob!=null)items.push(['Projected chance',(100*md.prob).toFixed(1)+'%',tier.cls]);
      if(l.market_prob!=null)items.push(['Market chance',(100*l.market_prob).toFixed(1)+'%','']);
      if(md?.edge!=null){
        const e=md.edge, esign=e>=0?'+':'', edir=e>=0.03?'higher than market · value':(e<=-0.03?'lower than market · overpriced':'close to market · fair');
        items.push(['vs. Market',esign+(100*e).toFixed(1)+'% ('+edir+')',e>=0.03?'c-good':(e<=-0.03?'c-bad':'c-mid')]);
      }
      if(l.hits!=null)items.push(['Past '+l.games+' games',(100*l.historical_rate).toFixed(1)+'% ('+l.hits+'/'+l.games+')',probTier(l.historical_rate).cls]);
      if(md?.last10_rate!=null)items.push(['Last '+(md.sample?.recent?.length??Math.min(10,l.games||10))+' games',(100*md.last10_rate).toFixed(1)+'%',probTier(md.last10_rate).cls]);
      if(md?.club_rate!=null&&items.length<4)items.push([md.club+' ('+md.club_n+' games)',(100*md.club_rate).toFixed(1)+'%',probTier(md.club_rate).cls]);
      if(!items.length)items.push(['Games played',l.games+' games','']);
      for(const [k,v,cls] of items){
        const tile=el(grid,'div');el(tile,'span',k);el(tile,'strong',v,cls)
      }
    }
    if(!isTeam)renderSample(card,md?.sample,l.league);
    renderThingsToConsider(card,l,isTeam);
  });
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
      const mnote=md?.prob!=null?` · Projected ${(100*md.prob).toFixed(1)}% (${confLabel(md.confidence)}${md.ci95?`, range ${(100*md.ci95[0]).toFixed(0)}–${(100*md.ci95[1]).toFixed(0)}%`:''}${md.market_prob!=null?`, market ${(100*md.market_prob).toFixed(1)}%, ${md.edge>=0?'+':''}${(100*md.edge).toFixed(1)}% ${md.edge>=0?'higher':'lower'} (${verdictLabel(md.verdict)})`:''}, last 10 games ${(100*md.last10_rate).toFixed(1)}%, ${md.club} ${(100*md.club_rate).toFixed(1)}%${md.opp&&md.opp_mult!==1?`, ${oppNote(md.opp,md.opp_mult,p.side,p.field)}`:''})`:'';
      el(card,'p',capName(p.name)+' · '+p.team+' · Avg '+p.average+' over '+p.games+' games through '+p.last+mnote+'.');
      if(md?.factors?.length){
        const cbox=el(card,'details','','consider-box');
        el(el(cbox,'summary'),'span','Things to consider');
        const ul=el(cbox,'ul','','consider-list');
        for(const f of md.factors)el(ul,'li',laymanFactor(f));
        if(md.hidden_delta)el(ul,'li',`Game context adjustment: ${md.hidden_delta>=0?'+':'−'}${Math.abs(100*md.hidden_delta).toFixed(1)}%.`,'consider-muted');
      }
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
function todayIso(){const d=new Date();return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0')}
function isSingleUrl(text){return /^https:\/\/\S+$/.test(text.trim())}
function setBusy(on,title='Checking Slip',sub=''){
  if(drop)drop.hidden=on;
  if(loadingEl)loadingEl.hidden=!on;
  if(loadTitle)loadTitle.textContent=title;
  if(loadSub)loadSub.textContent=sub;
  const go=$('.go');if(go)go.disabled=on;
}
async function shrinkImage(file){
  // Convert HEIC (on Safari), auto-invert dark-mode screenshots, and resize to <=1400px PNG for crisp OCR
  try{
    const url=URL.createObjectURL(file);
    const img=await new Promise((res,rej)=>{const i=new Image();i.onload=()=>res(i);i.onerror=rej;i.src=url});
    URL.revokeObjectURL(url);
    const maxW=1400, scale=img.width>maxW?maxW/img.width:1;
    const c=document.createElement('canvas');
    c.width=Math.round(img.width*scale);c.height=Math.round(img.height*scale);
    const ctx=c.getContext('2d');ctx.fillStyle='#fff';ctx.fillRect(0,0,c.width,c.height);ctx.drawImage(img,0,0,c.width,c.height);
    // Sample average brightness; invert dark-mode screenshots (white text on dark bg) so Tesseract reads accurately
    const imd=ctx.getImageData(0,0,c.width,c.height), px=imd.data;
    let sum=0, step=4*16, cnt=0;
    for(let i=0;i<px.length;i+=step){sum+=0.299*px[i]+0.587*px[i+1]+0.114*px[i+2];cnt++}
    if(cnt&&sum/cnt<115){
      for(let i=0;i<px.length;i+=4){
        const lum=255-(0.299*px[i]+0.587*px[i+1]+0.114*px[i+2]);
        const v=lum<120?Math.max(0,lum-25):Math.min(255,lum+25);
        px[i]=px[i+1]=px[i+2]=v;
      }
      ctx.putImageData(imd,0,0);
    }
    const blob=await new Promise(res=>c.toBlob(res,'image/png'));
    return blob||file;
  }catch{return file}
}
let serial=0, lastUrl='', lastSlipText='', appendMode=false;
async function run(choice={},sample=false,overrideText=null){
  const isChoice=Object.keys(choice).length>0;
  const text=(overrideText??(isChoice?lastUrl:input.value)).trim();
  if(!sample&&!text){msg.textContent='Paste a link, slip text, or screenshot first.';return}
  const isUrl=isChoice||isSingleUrl(text);
  if(!sample&&isUrl){lastUrl=text;lastSlipText=''}
  else if(!sample){lastSlipText=text}
  const id=++serial;out.replaceChildren();msg.textContent='';
  setBusy(true,'Checking Slip',isUrl?'Fetching market details & running model…':'Running correlated model…');
  try{
    let r;
    if(sample)r=await api('/example',{});
    else if(isUrl)r=await api('/import',{url:text,...choice});
    else r=await api('/analyze',{text,day:todayIso(),confirmed:true});
    if(id===serial){
      render(r);
      if(r.legs?.length)trackSave(r.legs,todayIso());
      input.value='';input.rows=3;
    }
  }catch{if(id===serial)msg.textContent='The request failed. Check your connection and try again.'}
  finally{if(id===serial)setBusy(false)}
}
function dedupeLines(chunks){
  // Drop exact/whitespace-normalized overlapping lines between scrolled parlay screenshots
  const seen=new Set(), out=[];
  for(const block of chunks){
    for(const raw of block.split('\n')){
      const line=raw.trim();
      if(!line)continue;
      const key=line.toLowerCase().replace(/[^a-z0-9+.]+/g,' ').trim();
      if(!key||seen.has(key))continue;
      seen.add(key);
      out.push(line);
    }
  }
  return out.join('\n');
}
async function readImages(fileList){
  const files=[...fileList].filter(Boolean);
  const merging=appendMode&&Boolean(lastSlipText);
  appendMode=false;
  if(!files.length)return;
  const id=++serial;out.replaceChildren();msg.textContent='';
  const total=files.length, chunks=merging?[lastSlipText]:[]; let lastErr='';
  setBusy(true,'Checking Slip',total>1?`Reading screenshot 1 of ${total}…`:(merging?'Adding screenshot to slip…':'Reading screenshot…'));
  try{
    for(let i=0;i<total;i++){
      if(id!==serial)return;
      if(total>1)setBusy(true,'Checking Slip',`Reading screenshot ${i+1} of ${total}…`);
      const payload=await shrinkImage(files[i]);
      const res=await fetch('/ocr',{method:'POST',headers:{'X-Local':'1'},body:payload,signal:AbortSignal.timeout(60000)});
      const data=await res.json();
      if(id!==serial)return;
      if(res.ok&&data.text)chunks.push(data.text);
      else lastErr=data.summary||'Could not read text from one of the images.';
    }
    const combined=dedupeLines(chunks);
    if(!combined){msg.textContent=lastErr||'Could not read text from those images. Try cropping closer to the picks.';return}
    input.value='';
    input.rows=3;
    await run({},false,combined);
  }catch{if(id===serial)msg.textContent='Screenshot read failed or timed out. Try cropping closer to the picks.'}
  finally{if(id===serial)setBusy(false)}
}
input.oninput=()=>{serial++;out.replaceChildren();msg.textContent='';$('.go').disabled=false};
input.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&isSingleUrl(input.value)){e.preventDefault();run()}};
$('form').onsubmit=e=>{e.preventDefault();run()};
input.onpaste=e=>{
  const imgs=[...(e.clipboardData?.items||[])].filter(i=>i.type.startsWith('image/')).map(i=>i.getAsFile()).filter(Boolean);
  if(imgs.length){e.preventDefault();readImages(imgs);return}
  const text=e.clipboardData.getData('text');
  if(isSingleUrl(text)){e.preventDefault();input.value=text.trim();run()}
};
if(picEl)picEl.onchange=()=>{if(picEl.files.length)readImages(picEl.files);else appendMode=false;picEl.value=''};
const topFileBtn=document.querySelector('.filebtn');
if(topFileBtn)topFileBtn.addEventListener('click',()=>{appendMode=false});
if(drop){
  ['dragenter','dragover'].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.add('drag')}));
  ['dragleave','drop'].forEach(ev=>drop.addEventListener(ev,e=>{e.preventDefault();drop.classList.remove('drag')}));
  drop.addEventListener('drop',e=>{const fs=[...(e.dataTransfer?.files||[])].filter(x=>x.type.startsWith('image/')||/\.(heic|heif)$/i.test(x.name));if(fs.length)readImages(fs)});
}
const TRACK_KEY='slipcheck_track_v1';
function loadTrack(){try{return JSON.parse(localStorage.getItem(TRACK_KEY)||'[]')}catch{return []}}
function saveTrackList(items){try{localStorage.setItem(TRACK_KEY,JSON.stringify(items.slice(0,250)))}catch{}}
function trackSave(legs,day){
  const teamStats=new Set(['moneyline','spread','puck line','run line','game total']);
  const cur=loadTrack();
  const seen=new Set(cur.map(x=>x.key));
  let added=false;
  for(const l of legs||[]){
    const prob=l.model?.prob;
    if(prob==null)continue;
    const isTeam=teamStats.has(l.stat);
    const pid=String(l.pid||l.model?.club||l.player||'');
    const key=[day,l.league,pid,l.stat,l.side,l.line].join('|');
    if(seen.has(key))continue;
    seen.add(key);
    const label=isTeam?l.player:`${capName(l.player)} ${l.side} ${l.line} ${l.stat}`;
    const tier=prob<0.45?'WEAK':(prob<0.65?'TOSS-UP':'STRONG');
    cur.unshift({key,day,lg:l.league,kind:isTeam?'team':'prop',pid,stat:l.stat,side:l.side,line:l.line,label,prob,tier,hit:null,actual:null});
    added=true;
  }
  if(added){saveTrackList(cur);trackRefresh()}
}
function renderTrack(items){
  const area=$('#track');if(!area)return;area.replaceChildren();
  if(!items.length){
    el(area,'p','No picks tracked in this browser yet. Check a slip and it will stay saved here and auto-grade once games go final.','quiet');
    return;
  }
  const graded=items.filter(x=>x.hit!=null);
  const pending=items.length-graded.length;
  if(!graded.length){
    el(area,'p',`${items.length} pick${items.length===1?'':'s'} saved in this browser. Results grade automatically once games go final.`,'quiet');
    table(area,['Date','Pick','Proj.','Tier'],items.slice(0,12).map(x=>[x.day,x.label,(100*x.prob).toFixed(1)+'%',x.tier]));
    return;
  }
  const hits=graded.reduce((a,x)=>a+(x.hit?1:0),0);
  const brier=(graded.reduce((a,x)=>a+Math.pow(x.prob-(x.hit?1:0),2),0)/graded.length).toFixed(4);
  const kpis=el(area,'div','','cards');
  for(const [k,v] of [['Graded',graded.length],['Hit rate',(100*hits/graded.length).toFixed(1)+'%'],['Brier score',brier],['Pending',pending]]){
    const d=el(kpis,'div');el(d,'span',k);el(d,'strong',v);
  }
  const tiers=['STRONG','TOSS-UP','WEAK'].map(t=>{
    const ts=graded.filter(x=>x.tier===t);if(!ts.length)return null;
    const th=ts.reduce((a,x)=>a+(x.hit?1:0),0);
    const tp=ts.reduce((a,x)=>a+x.prob,0)/ts.length;
    return [t,th+'/'+ts.length,(100*th/ts.length).toFixed(1)+'%',(100*tp).toFixed(1)+'%'];
  }).filter(Boolean);
  if(tiers.length)table(area,['Tier','Graded','Hit rate','Avg projected'],tiers);
  table(area,['Date','Pick','Proj.','Result'],graded.slice(0,12).map(x=>[x.day,x.label,(100*x.prob).toFixed(1)+'%',x.hit?'✓ HIT':'✗ MISS']));
}
async function trackRefresh(){
  const items=loadTrack();
  renderTrack(items);
  if(!items.some(x=>x.hit==null))return;
  try{
    const res=await api('/grade',{items});
    if(res?.items?.length){saveTrackList(res.items);renderTrack(res.items)}
  }catch{}
}
trackRefresh();
api('/database').then(r=>{
  const area=$('#audit');
  table(area,['Season','Finals','Player rows','Teams covered¹','Last box'],r.games.map(g=>{
    const x=r.boxes.find(b=>b.league===g.league&&b.season===g.season);
    return [g.league+' '+g.season,g.games,x?.lines,x?x.team_games+' / '+x.expected:'—',x?.last]
  }));
  el(area,'p','¹ Team games with at least one player row. Season labels use the starting year. Regular season only.');
  for(const [l,a,b] of r.injuries)el(area,'p',l+' public availability summaries • '+a+' to '+b+'. Gaps are possible.')
}).catch(()=>{});
api('/screen.json').then(r=>{
  const area=$('#screen');el(area,'p','Exploratory tests only. Each candidate is added separately to a season win-rate baseline. Lower validation scores are better. No automatic changes to ticket estimates.');
  for(const [league,x] of Object.entries(r)){
    el(area,'h3',league+' · '+x.validation+' validation games');
    table(area,['Candidate','Brier','Log loss'],[{name:'Baseline',...x.baseline},...x.candidates.slice(0,3)].map(y=>[y.name,y.brier.toFixed(4),y.loss.toFixed(4)]))
  }
  el(area,'p','35 candidates per league. Training seasons 2021–23, validation 2024. The 2025 test season remains untouched. Results may reflect multiple comparisons.')
}).catch(()=>{});

function showMonitor(area,data){
  area.replaceChildren();
  const pct=x=>(100*x).toFixed(1)+'%';
  const names={pts:'Points',ast:'Assists',reb:'Rebounds',triples:'Made threes',recyd:'Receiving yards'};
  const perf=data.performance;
  el(area,'p','Public pregame benchmarks · independent of your saved slips. Lines are the prior median rounded down plus 0.5, not sportsbook prices.','quiet');
  if(perf.requests)el(area,'p','Last '+perf.requests+' POSTs on this server · p95 '+perf.p95_ms+' ms · '+perf.errors+' server errors','quiet');
  if(!data.markets.length){el(area,'p','Waiting for the first model refresh.');return}
  const age=Date.now()-Date.parse(data.updated);
  el(area,'p','Updated '+new Date(data.updated).toLocaleString()+(age>12*3600000?' · Refresh overdue':''),age>12*3600000?'c-mid':'quiet');
  const menu=el(area,'select');
  menu.setAttribute('aria-label','Sport and statistic');
  data.markets.forEach((m,i)=>{el(menu,'option',m.lg+' · '+names[m.stat]).value=String(i)});
  const box=el(area,'div');
  function draw(){
    box.replaceChildren();
    const m=data.markets[+menu.value],h=m.history;
    el(box,'p','Serving '+(m.active?m.version+' on eligible lines':'baseline')+' · '+m.reason);
    el(box,'p','Last box score '+(data.last_box[m.lg]||'unknown')+' · availability '+(data.last_injury[m.lg]||'unknown'),'quiet');
    const cards=el(box,'div','','cards');
    for(const [key,val] of [['Graded',m.all?.n||0],['Pending',m.pending],['Voided',m.void]]){
      const tile=el(cards,'div');el(tile,'span',key);el(tile,'strong',String(val));
    }
    if(m.drift.length)el(box,'p','Input shift vs training: '+m.drift.join(', ').replaceAll('_',' '),'c-mid');
    if(m.all){
      const rows=[];
      for(const [label,group] of [['All',m.all],['Recent',m.recent]]){
        if(label==='Recent'&&group.n===m.all.n)continue;
        for(const [key,title] of [['baseline','Baseline'],['candidate',m.version]]){
          const v=group[key];
          rows.push([label+' '+group.n,title,v.brier.toFixed(4),v.loss.toFixed(4),pct(v.accuracy),pct(v.bias)]);
        }
      }
      table(box,['Sample','Model','Brier','Log loss','Accuracy','Bias'],rows);
      el(box,'p','Lower Brier and log loss are better. Accuracy uses a 50% cutoff. Positive bias means the model predicted overs too often.','quiet');
      const byPlayer=details(box,'By player · Brier score');
      table(byPlayer,['Player','Games','Baseline',m.version],m.players.map(p=>[p.name,p.n,p.baseline.brier.toFixed(4),p.candidate.brier.toFixed(4)]));
    }else el(box,'p','No graded forecasts yet. Results appear after final scores and player stats arrive.');
    const comparison=details(box,'Workload ensemble · evaluation only');
    const paired=m.blend?.scores;
    el(comparison,'p',(m.blend?.pending||0)+' pending · '+(paired?.n||0)+' graded on matching lines. User forecasts are unchanged.','quiet');
    if(paired)table(comparison,['Model','Brier','Log loss'],[['Baseline',paired.baseline.brier,paired.baseline.loss],['Blend',paired.candidate.brier,paired.candidate.loss]]);
    const study=details(box,'Historical validation · separate from live results');
    el(study,'p',h.train_n.toLocaleString()+' training examples · '+h.validation_n.toLocaleString()+' held out. Lower Brier is better.');
    for(const [title,value] of [['Constant',h.constant_brier],[m.version,h.validation_brier]]){
      const line=el(study,'div','','lab-bar');
      el(line,'span',title);
      const bar=el(line,'meter');bar.min=0;bar.max=Math.max(h.constant_brier,h.validation_brier);bar.value=value;
      bar.setAttribute('aria-label',title+' Brier score');
      el(line,'strong',value.toFixed(4));
    }
  }
  menu.onchange=draw;draw();
}
$('#monitor').addEventListener('toggle',async function(){
  if(!this.open)return;
  const area=$('#model-report');area.textContent='Loading performance…';
  try{showMonitor(area,await api('/monitor'))}
  catch{area.textContent='Performance unavailable. Close and reopen to retry.'}
});
