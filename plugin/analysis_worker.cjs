/* One job per process. The parent retains the filesystem bindings and the
 * read-only snapshot policy. The JS code gets the same host APIs as the UI. */
'use strict';
const readline=require('node:readline');
const {File}=require('node:buffer');
const input=readline.createInterface({input:process.stdin,crlfDelay:Infinity});
const {translate}=require('./web/i18n');
const query=require('./web/structure-query');
const send=value=>process.stdout.write(JSON.stringify(value)+'\n');
const pending=new Map();
let next=0,started=false;
global.request=(method,params)=>new Promise((resolve,reject)=>{
  if(method!=='tools/call')return reject(Error('Read request expected.'));
  const id=++next;
  pending.set(id,{resolve,reject});
  send({id,name:params.name,args:params.arguments});
});
global.File=global.File||File;
global.StructureParser=require('./web/parser');
global.StructureGeometry=require('./web/geometry');
global.StructureTrajectory=require('./web/trajectory-store');
global.StructureLammps=require('./web/lammps-metadata');
global.StructureTopology=require('./web/topology');
global.StructureMD=require('./web/md-stream');
global.StructurePaired=require('./web/paired');
global.StructureXtcDecoder=require('./web/vendor/xtc-decoder');
global.StructureXtc=require('./web/xtc');
global.StructureDensity=require('./web/density');
global.StructureProtein=require('./web/protein');
global.StructureSelection=require('./web/selection');
global.StructureAppearance=require('./web/appearance');
global.StructureHostFiles=require('./web/host-files');
global.VASPStream=require('./web/vasp-stream');
global.ASETrajectory=require('./web/ase-traj');
const importer=require('./web/import');

async function source(file,previewIndex=false){
  if(!file.companions?.length&&!StructureDensity.type(file.name)&&importer.localName(file.name)){
    const call=async options=>(await request('tools/call',{name:'read_trajectory_frames',
      arguments:{...options,token:file.token}})).structuredContent;
    const first=await call({offset:0,frameLimit:1,previewIndex});
    if(first.supported!==false){
      const store=StructureTrajectory.host(file.name,call,first);
      if(first.previewIndex)store.source.accept(first.previewIndex);
      return store;
    }
  }
  const refs=[file,...(file.companions||[])];
  if(refs.some(f=>/\.(pdb|mmcif|cif)$/i.test(f.name))&&!global.$3Dmol){
    // The bundled parser checks for browser globals during initialization.
    // It never receives an HTML document, a URL or a 3D renderer here.
    global.window=global;global.self=global;global.document={};
    global.$3Dmol=require('./web/vendor/3Dmol-min.js');
  }
  const files=await Promise.all(refs.map(StructureHostFiles.open));
  if(files.some(f=>!f))throw Error('This format requires a mounted Atom Lens session.');
  return (await importer.open(files)).store;
}
async function capture(store,snapshot){
  const {count,selection,initial,first,last,stride}=snapshot;
  await store.scan(()=>{});
  if(store.count!==count)throw Error('Trajectory changed. Reopen it before analyzing.');
  const {record}=require('./web/linked-data');
  const base=(await store.get(initial)).frame,indices=selection.map(i=>i-1);
  const read=store.seriesReader(count-1,stride);
  for(let i=first-1;i<last;i+=stride){
    const {frame}=await read(i);
    const mapped=StructureSelection.remap(base,frame,indices);
    if(mapped.length!==indices.length)throw Error('无法跨帧跟踪所选原子');
    await request('tools/call',{name:'script-record',arguments:record(frame,i,mapped)});
  }
  send({result:{count}});
}
async function main({file,reference,args,snapshot}){
  const store=await source(file,!args.analysis&&args.indexAll==null);
  let referenceStore;
  try{
    if(snapshot)return await capture(store,snapshot);
    const target=query.requiredFrames(args);
    if(target===Infinity)await store.scan(()=>{});
    else while(!store.complete&&target>store.count)await store.source.advance(Math.min(4096,target-store.count));
    const hooks={sourceName:file.name};
    if(reference){
      referenceStore=await source(reference);
      hooks.reference=(await referenceStore.get(0)).frame;
    }
    const result=await query.query(store,args,hooks);
    send({result});
  }finally{
    referenceStore?.dispose();store.dispose();
  }
}
input.on('line',line=>{
  const payload=JSON.parse(line);
  if(!started){
    started=true;
    main(payload).catch(e=>send({error:translate(e.message)})).finally(()=>input.close());
    return;
  }
  const task=pending.get(payload.id);
  if(!task)return;
  pending.delete(payload.id);
  if(payload.error)task.reject(Error(payload.error));else task.resolve({structuredContent:payload.data});
});
