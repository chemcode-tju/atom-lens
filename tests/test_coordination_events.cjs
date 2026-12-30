/* Compare neighbor identities, not just nearest sites or total CN. */
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const Series=require('../plugin/web/series.js');
const Query=require('../plugin/web/structure-query.js');
const spec={kind:'coordinationEvents',neighbor:'Cu',cutoff:2.5,minFrames:2};
const atom=(id,x,elem='Cu',z=0)=>({x,y:0,z,elem,...(id==null?{}:{id})});
function site(i,old=2,next=4,flicker=4){
  return {atoms:[atom('C1',0,'C'),atom('Fixed',1),atom('Old',old),atom('New',next),
    atom('Edge',flicker),atom('Solvent',1.1,'O')],info:{time_fs:i*12.5}};
}
const store=frames=>({count:frames.length,complete:true,get:async index=>({frame:frames[index]})});
const run=(frames,options={},centers=[0])=>Series.analyze(store(frames),frames[0],centers,{...spec,...options});
async function main(){
  const frames=[site(0),site(1,2,4,2),site(2,4,2),site(3,4,2,2),site(4,4,2),site(5,2,2)];
  frames[2].atoms.reverse();frames[4].atoms.reverse();
  const result=await run(frames);
  assert.deepEqual(result.events,[{index:2,time:25,center:0,before:2,after:2,
    gained:[{index:3,count:1}],lost:[{index:2,count:1}]}]);
  assert.equal(result.pending,1);
  assert.equal(result.timeUnit,'fs');
  assert.equal(result.samples,6);
  const csv=Series.csv(result).trim().split('\n');
  assert.equal(csv.length,3);
  assert.match(csv[1],/^3,25,4,1,"C1","C",2,2,lost,3,"Old"/);
  assert.match(csv[2],/gained,4,"New","Cu",1,2.5,2,0/);
  assert.equal((await run(frames,{first:3})).events.length,0,'The range starts with a new baseline');
  assert.equal((await run(frames,{minFrames:1})).events.length,5);
  const query=await Query.query(store(frames),{analysis:spec,selection:{ids:['C1']}});
  assert.equal(query.events[0].frame,3);assert.equal(query.events[0].confirmedFrame,4);
  assert.equal(query.events[0].gained[0].id,'New');assert.equal(query.events[0].lost[0].index,3);
  assert.equal(Query.requiredFrames({analysis:spec}),Infinity);
  assert.equal(Query.requiredFrames({analysis:{...spec,last:5}}),5);
  const now=await Query.query(store(frames),{frame:3,selection:{ids:['C1']},analysis:spec});
  assert.equal(now.events[0].center.index,6);
  assert.equal(now.events[0].lost[0].id,'Old');
  const changing=Array.from({length:153},(_,i)=>site(i,i%2?4:2));
  const page=await Query.query(store(changing),{analysis:{...spec,minFrames:1},selection:{indices:[1]},offset:80,limit:100});
  assert.equal(page.total,152);assert.equal(page.events[0].frame,82);
  assert.equal(page.events.length,64);
  for(const info of [{},{time:30},{time_ps:1},{time_fs:0}]){
    const r=await run([site(0),{...site(1,4),info},site(2,4)]);
    assert.equal(r.timed,false);assert(!('time' in r.events[0]));
    assert(!Series.csv(r).includes('time_'));
  }
  assert.equal((await run(frames,{timeAxis:'frame'})).timed,false);
  const rowAligned=[site(0),site(1,4)];
  for(const frame of rowAligned)for(const a of frame.atoms)delete a.id;
  const auto=await run(rowAligned,{minFrames:undefined});
  assert.equal(auto.minFrames,1);assert.equal(auto.events[0].lost[0].index,2);
  const sheet=[site(0),site(1,4),site(2,4)];
  for(const frame of sheet)frame.atoms[2].id='=5+4';
  assert.match(Series.csv(await run(sheet)),/"'=5\+4"/);
  const slab=(x,z=0)=>({atoms:[atom('C',0,'C'),atom('Cu',x,'Cu',z)],
    cell:[[10,0,0],[0,10,0],[0,0,10]],pbc:[true,true,false]});
  const edge=[slab(9),slab(-1),slab(9,10),slab(9,10)];
  assert.equal((await run(edge,{periodic:true})).events[0].index,2,'Only XY wrap');
  assert.equal((await run(edge,{periodic:false})).events.length,0);
  const images=await run([slab(3),slab(5)],{cutoff:5.1,minFrames:1});
  assert.equal(images.events[0].before,1);assert.equal(images.events[0].after,2);
  assert.deepEqual(images.events[0].gained,[{index:1,count:1}]);
  for(const change of [f=>f.atoms.pop(),f=>f.atoms[2].id='unknown',f=>f.atoms[3].id='Old',
    f=>delete f.atoms[2].id,f=>f.atoms[3].elem='Ag']){
    const broken=site(1);change(broken);
    await assert.rejects(run([site(0),broken],{minFrames:1}),/原子|身份|ID/);
  }
  const changed=slab(2);changed.pbc[2]=true;
  await assert.rejects(run([slab(1),changed],{minFrames:1}),/周期边界/);
  await assert.rejects(run(frames,{step:2}),/步长/);
  await assert.rejects(run(frames,{cutoff:0}),/截断/);
  await assert.rejects(run(frames,{minFrames:6}),/连续帧数/);
  await assert.rejects(run(frames,{neighbor:'Kr'}),/邻居/);
  await assert.rejects(run(frames,{},[]),/原子/);
  await assert.rejects(run([site(0)]),/两帧/);
  await assert.rejects(Query.query(store(frames),{analysis:spec}),/central atoms/);
  const many={atoms:Array.from({length:66},(_,i)=>atom(i,i))};
  await assert.rejects(run([many,many,many],{},many.atoms.map((_,i)=>i)),/64/);
  let reads=0;
  await assert.rejects(Series.analyze({...store(frames),seriesReader:(last,step)=>{
    assert.deepEqual([last,step],[5,1]);return async i=>{reads++;return {frame:frames[i]};};
  }},frames[0],[0],spec,{cancelled:()=>reads>=2}),/已取消/);
  assert.equal(reads,2);
  global.StructureParser=require('../plugin/web/parser.js');
  const filename='path-sites.extxyz';
  const file=new File([fs.readFileSync(path.join(__dirname,'../examples',filename))],filename);
  const data=await require('../plugin/web/trajectory-store.js').local(file);
  await data.scan(()=>{});
  const actual=await Query.query(data,{analysis:spec,selection:{indices:[37]}});
  assert.deepEqual(actual.events.map(e=>[e.frame,e.time,e.after]),[[17,160,2],[22,210,1],[35,340,2],[41,400,1]]);
  console.log('Coordination events: exchanges, flicker, identity, PBC, units, range, cancellation, CSV, paging and Cu–CO example passed.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
