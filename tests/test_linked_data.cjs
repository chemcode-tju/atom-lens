'use strict';
const assert=require('node:assert/strict');
global.StructureParser=require('../plugin/web/parser');
global.StructureTrajectory=require('../plugin/web/trajectory-store');
const linked=require('../plugin/web/linked-data');
const {open}=require('../plugin/web/import');
const heat={kind:'heatmap',title:'Free coordinates',xLabel:'Δx',yLabel:'Δy',colorLabel:'Samples',
  x:[-1,0,0.5,2],y:[2,3,8],values:[2,1,0,0,0,1],links:[[3,1],2,null,null,null,[1]]};
const report={format:'atom-lens.analysis/1',title:'Independent observable',source:{kind:'embedded',count:3},
  frames:[1,2,3].map(i=>'1\nProperties=species:S:1:pos:R:3\nCu '+i+' 0 0\n'),
  plots:[heat,{kind:'scatter',title:'Not time',xLabel:'X',yLabel:'Y',x:[.1,.1,.1],y:[8,7,8],links:[3,2,1]}]};
const file=data=>new File([JSON.stringify(data)],'result.lens.json');
(async()=>{
  assert.equal(linked.gridIndex(heat,-1,2),0);
  assert.equal(linked.gridIndex(heat,0,2),1);
  assert.equal(linked.gridIndex(heat,0.5,3),5);
  assert.equal(linked.gridIndex(heat,2,8),5);
  assert.equal(linked.gridIndex(heat,2.1,8),-1);
  assert.deepEqual(linked.reverse(heat).get(1),[0,5]);
  assert.deepEqual(linked.hits(heat.links[0]),[3,1]);
  assert.deepEqual(linked.summary(report,3).plots[1].points,[{x:.1,y:8}]);
  const current={...report,source:{kind:'current',count:3}};
  delete current.frames;
  linked.validate(current,3);
  linked.validate({...current,frameLabels:['00','01','02']},3);
  assert.throws(()=>linked.validate({...current,frameLabels:['00','01']},3));
  assert.throws(()=>linked.validate(current,4));
  await assert.rejects(open(file(current)));
  await assert.rejects(open(file({...report,format:'atom-lens.analysis/2'})));
  await assert.rejects(open(file({...report,frames:report.frames.map(frame=>frame+frame)})));
  for(const invalid of [{kind:'script'},{values:[1]},{x:[.5,.5,2]}, {x:[-1,0,1,Infinity]},
    ...[0,1.2,4,-1,[1,1],'1'].map(link=>({links:[link,...heat.links.slice(1)]}))]){
    assert.throws(()=>linked.validate({...report,plots:[{...heat,...invalid}]}));
  }
  const {store}=await open(file(report));
  assert.equal(store.count,3);
  assert.equal((await store.get(2)).frame.atoms[0].x,3);
  assert.deepEqual(store.linked.plots[0].links[0],[3,1]);
  store.dispose();
  console.log('Data-only reports, many-to-many links and nonuniform bins passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
