'use strict';
const assert=require('node:assert/strict');
const {capture,serialize,blocks,hasVolume,filename,suggestedStem}=require('../plugin/web/structure-export.js');
const parser=global.StructureParser=require('../plugin/web/parser.js');
const geometry=require('../plugin/web/geometry.js');
const read=(text,name='frame.extxyz')=>new parser.StructureDocument(name,text).frame(0);

// Reordered fields, mixed types, a missing float and nonorthogonal slab.
const source=read([
  '4',
  'Lattice="4 0 0 1 5 0 0 0 9" pbc="T T F" step=1000 time="5.4" time_unit=ps energy=-10.8 comment="/private/test" Properties=forces:R:3:id:I:1:Z:I:1:pos:R:3:charge:R:1:mask:L:1:label:S:1',
  '.1 .2 .3 90 29 4.5 0 0 1 T surf',
  '10 20 30 10 8 1.5 0 1 -1 F "ion label"',
  '2 3 4 88 29 2.5 1 2 NaN T surf',
  '3 6 9 40 1 3.5 0 3 .4 T "quoted\\"value"',
].join('\n'));
const visible=[3,1,3,0],selection=[2,0,2];
const data=capture(source,{number:4,display:geometry.wrap(source),selected:selection,visible});
visible.pop();selection.length=0;
assert.deepEqual(data.counts,{all:4,selected:2,visible:3});
const complete=read(serialize(data));
assert.deepEqual(complete.cell,source.cell);
assert.deepEqual(complete.pbc,source.pbc);
assert.deepEqual(complete.atoms,source.atoms);
for(const [key,{width,type,data:values}] of source.fields){
  const column=complete.fields.get(key);
  assert.equal(column.width,width);
  assert.equal(column.type,type);
  assert.deepEqual(column.data,values);
}
assert.equal(complete.info.energy,'-10.8');
assert.equal(complete.info.comment,undefined);
const selected=read(serialize(data,{scope:'selected',coordinates:'display'}));
assert.deepEqual(selected.atoms.map(a=>a.id),['90','88']);
assert.equal(selected.atoms[0].x,.5);
assert.equal(source.atoms[0].x,4.5);
assert.deepEqual([...selected.fields.get('forces').data],[.1,.2,.3,2,3,4]);
assert.ok(Number.isNaN(selected.fields.get('charge').data[1]));
assert.equal(selected.info.energy,undefined);
assert.deepEqual([selected.info.step,selected.info.time,selected.info.time_unit],['1000','5.4','ps']);
const visibleFrame=read(serialize(data,{scope:'visible'}));
assert.deepEqual(visibleFrame.atoms.map(a=>a.id),['90','10','40']);
const plain=read(serialize(data,{format:'xyz',scope:'visible'}),'frame.xyz');
assert.equal(plain.cell,null);
assert.equal(plain.fields.size,0);
assert.deepEqual(plain.atoms.map(a=>a.elem),['Cu','O','H']);

// POSCAR groups in first-species order, retaining source order within each group.
const poscar=read(serialize(data,{format:'vasp'}),'frame.vasp');
assert.deepEqual(poscar.cell,source.cell);
assert.deepEqual(poscar.atoms.map(a=>[a.elem,a.x]),[['Cu',4.5],['Cu',2.5],['O',1.5],['H',3.5]]);
const molecule=read('1\nplain\nC 1 2 3\n');
assert.equal(read(serialize(capture(molecule))).cell,null);
assert.throws(()=>serialize(capture(molecule),{format:'vasp'}),/POSCAR/);
assert.ok(!hasVolume([[1,0,0],[2,0,0],[0,0,1]]));
assert.throws(()=>serialize(capture(molecule),{scope:'selected'}));
assert.throws(()=>capture(molecule,{visible:[1]}));
assert.throws(()=>serialize(capture(molecule),{coordinates:'display'}));
assert.throws(()=>serialize(capture(source,{display:{atoms:[...source.atoms].reverse()}}),{coordinates:'display'}));
assert.throws(()=>serialize(capture({atoms:[{elem:'O',x:NaN,y:0,z:0}]})));
assert.throws(()=>serialize(capture({atoms:source.atoms.slice(0,2),fields:source.fields})));
assert.throws(()=>serialize(capture({...source,pbc:['F','F','F']})));
assert.throws(()=>serialize(data,{format:'unknown'}));

// Preserve physical atoms only. Explicit molecular dynamics virtual sites
// and display copies are not new physical atoms.
const water=read('2\nProperties=species:S:1:pos:R:3:atom_name:S:1:residue:S:1\nO 1 1 1 OW SOL\nX 1 1 1 MW SOL\n');
const real=capture(water,{selected:[1,0,0],visible:[0,1]});
assert.deepEqual(real.counts,{all:1,selected:1,visible:1});
assert.deepEqual(read(serialize(real)).atoms.map(a=>a.elem),['O']);
const unlabeled=read('3\nplain\nAg 0 0 0\nO 0 0 1\nH 0 1 1\n');
const partial=read(serialize(capture(unlabeled,{selected:[2,0]}),{scope:'selected'}));
assert.deepEqual([...partial.fields.get('source_index').data],[1,3]);
assert.equal(partial.atoms[0].id,undefined);

// Match the LAMMPS decoder's convention for a shifted cell. XYZ is absolute,
// extxyz retains the cell offset, and VASP starts at the lattice origin.
global.StructureTrajectory=require('../plugin/web/trajectory-store.js');
global.StructureLammps=require('../plugin/web/lammps-metadata.js');
const md=require('../plugin/web/md-stream.js');
const meta=StructureLammps.resolve([{name:'input',text:'units real\ndump_modify v element Cu O sort id'}],['1','2']);
const dump='ITEM: TIMESTEP\n750\nITEM: NUMBER OF ATOMS\n2\nITEM: BOX BOUNDS pp ff pp\n-2 8\n-3 17\n4 34\nITEM: ATOMS id type x y z fx fy fz\n2 2 6 8 10 1 2 3\n1 1 -1 -3 4 0 0 0\n';
const mdFrame=read(md.parseDump(dump,meta)),mdSelection=capture(mdFrame,{selected:[1]});
const ext=read(serialize(mdSelection,{scope:'selected'}));
assert.deepEqual(ext.origin,[-2,-3,4]);
assert.deepEqual(ext.pbc,[true,false,true]);
assert.deepEqual([...ext.fields.get('forces').data],[1,2,3]);
const point=(text,name)=>{const {x,y,z}=read(text,name).atoms[0];return [x,y,z];};
assert.deepEqual(point(serialize(mdSelection,{scope:'selected',format:'xyz'}),'x.xyz'),[6,8,10]);
assert.deepEqual(point(serialize(mdSelection,{scope:'selected',format:'vasp'}),'x.vasp'),[8,11,6]);

// Long frames are split into bounded chunks and join without lost rows.
const large=capture({atoms:new Array(100001).fill(molecule.atoms[0])});
const chunks=Array.from(blocks(large,{format:'xyz'}));
assert.ok(chunks.length>20);
assert.equal(chunks.at(-1).done,100001);
assert.equal(chunks.map(c=>c.text).join('').trimEnd().split('\n').length,100003);
assert.equal(suggestedStem('run.01.lammpstrj.gz',33),'run.01-f33');
assert.equal(filename('银水 (2)','extxyz'),'银水 (2).extxyz');
assert.equal(filename('Ag.xyz','xyz'),'Ag.xyz');
assert.equal(filename(suggestedStem('Cu'.repeat(200)+'水.xyz',4),'xyz').endsWith('-f4.xyz'),true);
for(const bad of ['','.','..','/path','a\\b','a:b','A|B','.hidden',' filename','name.','\0','\n','CON','银'.repeat(74)]){
  assert.throws(()=>filename(bad,'xyz'));
}
console.log('Structure export passed: extxyz fields, selection, wrapping, VASP grouping, LAMMPS origins, virtual sites, names and large frames.');
