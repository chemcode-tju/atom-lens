const assert=require('node:assert/strict');
global.StructureParser=require('../plugin/web/parser.js');
global.StructureTrajectory=require('../plugin/web/trajectory-store.js');
global.StructureLammps=require('../plugin/web/lammps-metadata.js');
global.StructureMD=require('../plugin/web/md-stream.js');
global.StructurePaired=require('../plugin/web/paired.js');
const {open}=require('../plugin/web/import.js');
const {capture,serialize}=require('../plugin/web/structure-export.js');

function trrFrame(step,width,{coords=true,n=1}={}){
  const data=Buffer.alloc(76+2*width+(9+(coords?3*n:0))*width);
  [1993,13,12].forEach((v,i)=>data.writeInt32BE(v,4*i));data.write('GMX_trn_file',12);
  data.writeInt32BE(9*width,32);data.writeInt32BE(coords?3*n*width:0,52);
  data.writeInt32BE(n,64);data.writeInt32BE(step,68);
  data[width===8?'writeDoubleBE':'writeFloatBE'](.25*step,76);
  const values=[2,0,0,.1,3,0,0,0,4,...Array.from({length:coords?3*n:0},(_,i)=>i+step)];
  values.forEach((v,i)=>data[width===8?'writeDoubleBE':'writeFloatBE'](v,76+(2+i)*width));
  return data;
}

(async()=>{
  const xyz=new File(['1\n i = 28, time = 0\nC 1 2 3\n1\n i = 30, time = 1\nC 4 5 6\n'],'pos.xyz');
  const row=(step,len)=>step+' 0 '+[len,0,0,0,3,0,0,.2,4].join(' ')+' 12\n';
  const cell=s=>new File([s],'sim.cell');
  const r=await open([cell(row(30,5)+row(29,8)+row(28,2)),xyz]);
  await r.store.scan(()=>{});
  assert.deepEqual((await r.store.get(0)).frame.cell,[[2,0,0],[0,3,0],[0,.2,4]]);
  assert.equal((await r.store.get(1)).frame.cell[0][0],5);
  const xyzMany=new File([xyz,'1\n i = 31, time = 2\nC 7 8 9\n'],'pos.xyz');
  const paired=await open([xyzMany,cell(row(30,5)+row(31,6)+row(28,2))]);
  await paired.store.scan(()=>{});
  const readPair=paired.store.seriesReader(2,1);
  assert.equal((await readPair(1)).frame.cell[0][0],5);
  assert.equal((await readPair(2)).frame.cell[0][0],6);
  await assert.rejects(open([xyz,cell(row(29,2))]),/No CELL row.*28/);
  await assert.rejects(open([xyz,cell(row(28,2)+row(28,3))]),/Duplicate/);

  // A CP2K fragment exported before loading the CELL file has no explicit
  // boundary condition. Pairing later must not be masked by a synthetic F F F.
  const source='3\n i = 28, time = 1.25D+2, E = -5.0 time_unit=fs\nCu 0.1 0 0\nO 3.9 0 0\nH 2 0 1\n';
  const fragment=header=>{
    const frame=new StructureParser.StructureDocument('pos.xyz',source.replace('time_unit=fs',header)).frame(0);
    return serialize(capture(frame,{selected:[0,1]}),{scope:'selected'});
  };
  const slice=new File([fragment('time_unit=fs')],'part.extxyz');
  const standalone=await open([slice]);
  assert.deepEqual((await standalone.store.get(0)).frame.pbc,[false,false,false]);
  standalone.store.dispose();
  const restored=await open([slice,cell(row(30,6)+row(28,4))]);
  const pair=(await restored.store.get(0)).frame;
  assert.deepEqual(pair.pbc,[true,true,true]);
  assert.equal(pair.cell[0][0],4);
  const measurement=await require('../plugin/web/series.js').analyze(restored.store,pair,[0,1],{kind:'geometry',last:1});
  assert.ok(Math.abs(measurement.values[0]-.2)<1e-10);
  assert.deepEqual(measurement.axis,[125]);
  assert.equal(measurement.axisUnit,'fs');
  restored.store.dispose();
  // Read through the playback queue, export a fragment, reopen with CELL,
  // and read through the analysis queue after cache eviction.
  const steps=[28,30,36,49],widths=[4,5,6,7];
  const body=steps.map((step,k)=>source.replace('i = 28','I = '+step)
    .replace('1.25D+2',String(step/2)).replace('3.9',String(widths[k]-.1)));
  const variableCell=cell(steps.map((step,k)=>row(step,widths[k])).reverse().join(''));
  const originalPair=await open([new File(body,'run.xyz'),variableCell]);
  await originalPair.store.scan(()=>{});
  originalPair.store.maxFrames=2;
  const fragments=[];
  for(const k of [3,0,2,1]){
    const {frame}=await originalPair.store.get(k);
    await originalPair.store.prefetch(k,k%2?-1:1);
    fragments[k]=serialize(capture(frame,{selected:[0,1]}),{scope:'selected'});
    assert.ok(!fragments[k].includes('E='));
  }
  originalPair.store.dispose();
  const roundTrip=await open([new File(fragments,'selected.extxyz'),variableCell]);
  await roundTrip.store.scan(()=>{});
  const first=(await roundTrip.store.get(0)).frame;
  const series=await require('../plugin/web/series.js').analyze(roundTrip.store,first,[0,1],{kind:'geometry'});
  assert.deepEqual(series.axis,steps.map(step=>step/2));
  assert.equal(series.axisUnit,'fs');
  assert.ok(series.values.every(value=>Math.abs(value-.2)<1e-10));
  roundTrip.store.dispose();
  const slab=new File([fragment('pbc="T T F"')],'slab.extxyz');
  const explicit=await open([slab,cell(row(28,4))]);
  assert.deepEqual((await explicit.store.get(0)).frame.pbc,[true,true,false]);
  explicit.store.dispose();

  // An external CELL must not silently disagree with a previously saved cell.
  const bohr=()=>cell('# Ax [bohr]\n28 0 8 0 0 1 6 0 0 0 10\n29 0 10 0 0 1 6 0 0 0 10\n');
  const embedded='1\ni=28 step=28 Lattice="4.233418D0 0 0 0.529177 3.175063 0 0 0 5.291772" pbc="T T F"\nCu 0 0 0\n';
  const ext=text=>new File([text],'saved.extxyz');
  await assert.rejects(open([ext(embedded.replace('0.529177','0.1')),bohr()]),/Lattice.*CELL.*step 28/);
  const checked=await open([ext(embedded+embedded.replaceAll('28','29')),bohr()]);
  assert.equal((await checked.store.get(0)).text,embedded);
  await checked.store.scan(()=>{});
  await assert.rejects(checked.store.get(1),/Lattice.*CELL.*step 29/);
  checked.store.dispose();
  const quoted=await open([ext('1\ncomment="ignore i=29 Lattice=0" i = 28, time = 0\nCu 0 0 0\n'),bohr()]);
  assert.equal((await quoted.store.get(0)).frame.info.step,'28');
  quoted.store.dispose();

  global.StructureHostFiles={call:async()=>({atoms:[{number:6,mass:13,type:'0',typeName:'CT',name:'C1',residue:'MOL',resid:2,charge:.25}],pbc:[true,true,false]})};
  const tpr=new File(['metadata tested independently with gmx dump'],'top.tpr');
  const trr=(...parts)=>new File(parts,'sim.trr');
  for(const width of [4,8]){
    const original=trrFrame(1,width);
    original.writeInt32BE(3*width,56);original.writeInt32BE(3*width,60);
    const payload=Buffer.alloc(6*width);
    [1.25,.5,-.5,12,13,14].forEach((v,i)=>payload[width===4?'writeFloatBE':'writeDoubleBE'](v,i*width));
    const data=await open([tpr,trr(original,payload)]);
    const model=(await data.store.get(0)).frame;
    assert.deepEqual([...model.fields.get('velocity').data],[1.25,.5,-.5]);
    assert.deepEqual([...model.fields.get('forces').data],[12,13,14]);
    assert.equal(model.info.forces_unit,'kJ/(mol nm)');
  }
  const b=await open([tpr,trr(trrFrame(5,4),trrFrame(6,8,{coords:false}),trrFrame(7,8))]);
  await b.store.scan(()=>{});
  assert.equal(b.store.count,2);
  const frame=(await b.store.get(1)).frame;
  assert.equal(Number((await b.store.get(0)).frame.info.time),1.25);
  assert.equal(Number(frame.info.time),1.75);
  assert.equal(frame.atoms[0].elem,'C');assert.equal(frame.atoms[0].x,70);
  assert.equal(frame.atoms[0].type,'0');assert.equal(frame.atoms[0].typeName,'CT');assert.equal(frame.atoms[0].mass,13);
  assert.equal(frame.atoms[0].residue,'MOL');assert.equal(frame.atoms[0].charge,.25);
  assert.deepEqual(frame.cell,[[20,0,0],[1,30,0],[0,0,40]]);
  assert.deepEqual(frame.pbc,[true,true,false]);
  await assert.rejects(open([tpr,trr(trrFrame(1,4,{n:2}))]),/atom count mismatch/);
  await assert.rejects(open([tpr,trr(trrFrame(1,4).subarray(0,-3))]),/Truncated/);
  for(const tail of [trrFrame(2,8).subarray(0,30),trrFrame(2,8).subarray(0,-3)]) {
    const growing=trr(trrFrame(1,4),tail);growing.frozen=true;
    const opened=await open([tpr,growing]);await opened.store.scan(()=>{});
    assert.equal(opened.store.count,1);assert.equal(opened.store.complete,true);
    assert.equal((await opened.store.get(0)).frame.atoms[0].x,10);
  }
  const gro=new File(['water\n1\n    1SOL     OW    1   0.100   0.200   0.300\n   2.0   3.0   4.0\n'],'conf.gro');
  const trrGro=await open([gro,trr(trrFrame(3,4))]);
  const groFrame=(await trrGro.store.get(0)).frame;
  assert.equal(groFrame.atoms[0].elem,'O');
  assert.equal(groFrame.atoms[0].residue,'SOL');
  assert.equal(groFrame.atoms[0].x,30);
  assert.deepEqual(groFrame.pbc,[true,true,true]);
  assert.equal(groFrame.info.source_format,'GROMACS TRR + GRO');
  console.log('Paired imports: step alignment, missing/duplicate CELL rows, mixed TRR precision, frame skipping, PBC and invalid data passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
