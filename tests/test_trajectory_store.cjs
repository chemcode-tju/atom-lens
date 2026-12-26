const assert=require('node:assert/strict');
global.StructureParser=require('../plugin/web/parser.js');
global.ASETrajectory=require('../plugin/web/ase-traj.js');
const {local,host,FrameStore}=require('../plugin/web/trajectory-store.js');
const frame=i=>`1\r\n中文 ${i}\r\nH ${i} 0 0\r\n`;
async function main(){
  const blob=new Blob(Array.from({length:120},(_,i)=>frame(i)));
  const store=await local(blob,'sample.extxyz',{maxFrames:3});
  assert.equal(store.count,1);assert.equal(store.complete,false);
  assert.equal((await store.get(0)).frame.atoms[0].x,0);
  await store.scan(()=>{});assert.equal(store.count,120);
  for(const i of [119,48,6,95,0])assert.equal((await store.get(i)).frame.atoms[0].x,i);
  assert.equal(store.cache.size,3);assert(!store.cache.has(48));
  assert.equal((await store.get(48)).text,frame(48)); // exact refetch after eviction
  const stream=store.seriesReader(117,1);
  for(let i=0;i<=117;i++)assert.equal((await stream(i)).text,frame(i),'Multi-byte UTF-8 and CRLF must survive batch splitting');
  assert.equal(store.cache.size,3);
  const limited=await local(blob,'sample.xyz',{maxBytes:1});
  await limited.scan(()=>{});await limited.get(8);assert.equal(limited.cache.size,1);
  const wide='1\nProperties=species:S:1:pos:R:3:tensor:R:100\nH 0 0 0'+' 1'.repeat(100)+'\n';
  const stages=new FrameStore('extra.extxyz',{count:2,complete:true,modelNumbers:[10,20]},{maxBytes:4600});
  stages.put(0,wide,false);stages.put(1,wide,false);
  assert.equal(stages.cache.size,2);
  const materialized=await stages.get(1);
  assert.equal(materialized.frame.modelNumber,20);
  assert(materialized.bytes>wide.length*2+512+1024+799);
  assert.equal(stages.cache.size,1);
  assert.equal(stages.bytes,materialized.bytes);
  const broken=await local(new Blob([frame(0),'broken trailing frame']),'x.xyz');
  assert.equal(broken.count,1);await assert.rejects(broken.scan(()=>{}));
  assert.equal((await broken.get(0)).frame.atoms.length,1);
  const wideTail='1\nProperties=species:S:1:pos:R:3:site:S:1:energy:R:1\nCu 1 2 3 "fcc site"';
  for(const tail of ['1\n\nC 1 2 3e-\n\n',wideTail,'2\n\nH 0 1 2\n','1\n']){
    const partial=await local(new Blob([frame(0),tail]),'live.extxyz');
    await partial.scan(()=>{});
    assert.equal(partial.count,1);assert(partial.complete&&partial.source.incompleteTail);
    assert.equal((await partial.get(0)).frame.atoms[0].elem,'H');
  }
  const quoted=await local(new Blob([frame(0),wideTail+' 1.2D-3']),'ok.extxyz');
  await quoted.scan(()=>{});assert.equal(quoted.count,2);
  assert.equal((await quoted.get(1)).frame.fields.get('site').data[0],'fcc site');
  const middle=await local(new Blob([frame(0),wideTail+'\n',frame(1)]),'invalid.extxyz');
  await assert.rejects(middle.scan(()=>{}),/不完整/);
  for(const name of ['POSCAR','CONTCAR','XDATCAR']) {
    const header='Cu O\n1\n10 0 0\n0 10 0\n0 0 15\nCu O\n1 1\n';
    const file=new Blob([header+(name==='XDATCAR'?'Direct configuration= 1\n0 0 0\n.1 .2 .3\nDirect configuration= 2\n.1 0 0\n.1 .2 .4':'Selective dynamics\nCartesian\n0 0 0 T T T\n1 2 3 F F F')]);
    const parsed=new StructureParser.StructureDocument(name,await file.text());
    const indexed=await local(file,name,{maxFrames:1});await indexed.scan(()=>{});
    assert.equal(indexed.count,parsed.count);
    for(let i=indexed.count-1;i>=0;i--)assert.deepEqual((await indexed.get(i)).frame,parsed.frame(i));
  }
  const boundary=await local(new Blob(['1\n'+'a'.repeat(65532)+'中文\nH 2 3 4\n',frame(1)]),'boundary.xyz');
  await boundary.scan(()=>{});assert.equal((await boundary.get(1)).frame.atoms[0].x,1);
  let reads=0;
  const fake=new FrameStore('x.xyz',{count:2,async read(i){reads++;await new Promise(r=>setTimeout(r,1));return frame(i);}}, {maxFrames:1});
  const [a,b]=await Promise.all([fake.get(0),fake.get(0)]);assert.equal(a,b);assert.equal(reads,1);
  fake.dispose();await assert.rejects(fake.get(0),/关闭/);
  const calls=[];
  const remote=host('x.extxyz',async args=>{
    calls.push(args);
    if(args.indexOnly)return {offsets:[100,200],nextOffset:300,eof:true};
    return {text:frame(args.offset/100)};
  },{offsets:[0],text:frame(0),nextOffset:100,version:'v1',eof:false},{maxFrames:1});
  assert.equal(calls.length,0);await remote.scan(()=>{});
  assert.equal(remote.count,3);await remote.get(2);await remote.get(0);
  assert.equal(calls[0].indexOnly,true);
  assert.deepEqual(calls[2],{offset:0,frameLimit:1,version:'v1'});
  const binary=host('x.traj',async args=>({text:frame(args.offset)}),{offsets:[0],text:frame(0),nextOffset:1,totalFrames:800,eof:false});
  assert.equal(binary.complete,true);assert.equal(binary.count,800);
  assert.equal((await binary.get(799)).frame.atoms[0].x,799);
  const batches=[];
  const buffered=host('x.extxyz',async args=>{
    batches.push(args);return {text:Array.from({length:args.frameLimit},(_,i)=>frame(args.offset/100+i)).join('')};
  },{offsets:Array.from({length:30},(_,i)=>i*100),text:frame(0),nextOffset:3000,version:'frozen',eof:true});
  await buffered.prefetch(0);assert.equal(batches.length,1);assert.equal(batches[0].frameLimit,8);
  assert.equal(buffered.cache.get(1).frame,null,'Neighbors must not all decode on the animation thread');
  await buffered.prefetch(1);assert.equal(batches.length,1,'Do not refill one neighbor on every frame');
  for(let i=1;i<=8;i++)assert.equal((await buffered.get(i)).frame.atoms[0].x,i);
  assert.equal(batches.length,1,'Eight foreground frames use one transport call');
  await buffered.prefetch(8);assert(buffered.cache.size<=16);assert(buffered.bytes<=buffered.maxBytes);
  buffered.setActive(false);await buffered.prefetch(20);assert.equal(batches.length,2);
  buffered.setActive(true);await buffered.prefetch(29,-1);
  assert.equal(batches[2].offset,2100);
  assert.equal(batches[2].frameLimit,8);
  for(let i=28;i>=21;i--)assert.equal((await buffered.get(i)).frame.atoms[0].x,i);
  await buffered.prefetch(0,-1);
  assert.equal(batches.length,3,'Reverse playback does not prefetch before frame zero');
  const seriesCalls=[];
  const large=host('pass.extxyz',async args=>{
    const from=args.offset/100;
    seriesCalls.push([from,args.frameLimit]);
    assert.equal(args.version,'stable');
    // The transport can return fewer frames than requested due to a byte budget.
    const count=Math.min(11,args.frameLimit);
    return {text:Array.from({length:count},(_,k)=>frame(from+k)).join('')};
  },{offsets:Array.from({length:137},(_,i)=>100*i),text:frame(0),nextOffset:13700,version:'stable',eof:true},{maxFrames:2});
  const read=large.seriesReader(98,1);
  for(let i=0;i<=98;i++)assert.equal((await read(i)).frame.atoms[0].x,i);
  assert.equal(seriesCalls.length,9);
  assert(seriesCalls.every(([from,n])=>from+n<=99&&n<=32));
  assert.equal(large.cache.size,2);
  const sparse=large.seriesReader(136,10);
  await sparse(110);await sparse(120);
  assert.deepEqual(seriesCalls.slice(-2),[[110,1],[120,1]]);
  let done;
  const disposable=new FrameStore('pass.xyz',{count:10,complete:true,readMany:()=>new Promise(resolve=>{done=resolve;})});
  const interrupted=disposable.seriesReader(9,1)(0);
  disposable.dispose();done([frame(0)]);
  await assert.rejects(interrupted,/关闭/);
  assert.equal(disposable.cache.size,0);
  const vaspHeader='Cu\n1\n10 0 0\n0 10 0\n0 0 10\nCu\n1\n';
  const vasp=host('XDATCAR',async args=>({text:vaspHeader+Array.from({length:args.frameLimit},(_,i)=>`Direct configuration= ${i+2}\n${(i+1)/10} 0 0\n`).join('')}),
    {offsets:[0,100,200],headerOffsets:[0,0,0],text:vaspHeader+'Direct configuration= 1\n0 0 0\n',nextOffset:300,eof:true});
  await vasp.prefetch(0);assert.equal((await vasp.get(2)).frame.atoms[0].x,2);
  const limits=[];
  const scanning=new FrameStore('test.xyz',{count:100,complete:false,async advance(limit){limits.push(limit);this.count+=16;this.complete=limits.length===2;}});
  scanning.setPlayback(0,true);const scan=scanning.scan(()=>{});
  await new Promise(resolve=>setTimeout(resolve,65));assert.deepEqual(limits,[16],'Indexing makes progress while playing, then yields');
  scanning.setPlayback(100,true);await scan;assert.deepEqual(limits,[16,16],'Near the frontier indexing resumes without waiting for the next background batch');
  let releasePrefetch;
  const seeking=new FrameStore('test.xyz',{count:100,read:async i=>frame(i),readMany:()=>new Promise(resolve=>{releasePrefetch=resolve;})});
  const speculative=seeking.prefetch(0);
  assert.equal((await seeking.get(90)).frame.atoms[0].x,90,'Seeking elsewhere proceeds without waiting for speculative work');
  releasePrefetch([frame(1)]);await speculative;
  const hidden=new FrameStore('test.xyz',{count:1,complete:false,async advance(){throw Error('Hidden scanner ran');}});
  hidden.setActive(false);const background=hidden.scan(()=>{});await new Promise(resolve=>setTimeout(resolve,50));hidden.dispose();await background;
  console.log('Frame store: early first frame, byte offsets, bounded LRU, eviction/refetch, deduplication, VASP, binary logical offsets and partial-tail retention passed.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
