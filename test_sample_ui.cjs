const fs = require('fs'), vm = require('vm'), assert = require('assert');
const code=fs.readFileSync('ui.js','utf8');
const panel=code.slice(code.indexOf('function renderSample('),code.indexOf('function renderLegs('));
for (const [lg,days,n,open] of [['NBA',2,25,false],['NBA',11,25,true],['NFL',11,25,false],['NFL',22,25,true],['NBA',2,4,true]]){
 const list=[];
 const context={el:(p,t,text,cls)=>{let a={t,text,cls};list.push(a);return a}};
 vm.runInNewContext(panel,context);
 context.renderSample({},undefined,lg);
 assert.equal(list.length,0);
 context.renderSample({},{newest:'2026-10-10',gap_days:days,games:36,effective_games:n,recent:[0,1,2]},lg);
 assert.equal(Boolean(list[0].open),open);
 assert.deepEqual(list.filter(x=>x.t==='span').map(x=>x.text),['0','1','2']);
}
console.log('Panel checks passed');
