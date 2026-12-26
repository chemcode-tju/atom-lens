const assert=require('node:assert/strict');
global.StructureSelection=require('../plugin/web/selection.js');
global.StructureGeometry=require('../plugin/web/geometry.js');
const Scene=require('../plugin/web/scene.js');
const reference={atoms:[{elem:'H',id:1,x:1,y:0,z:0},{elem:'O',id:2,x:5,y:0,z:0}],cell:[[10,0,0],[0,10,0],[0,0,10]],pbc:[true,true,true]};
const next={...reference,atoms:[{...reference.atoms[1],x:16},{...reference.atoms[0],x:3}]};
const display=new StructureSelection.DisplayState();display.apply(reference,[0],{style:'stick',palette:'rasmol'});
const settings=Scene.settings(reference,{display,wrap:true,scale:1,drift:{referenceFrame:reference,indices:[0]}});
display.apply(reference,[0],{style:'sphere'});display.hiddenElements.add('H');
const preview=Scene.build(reference,settings),exported=Scene.build(next,settings);
assert.equal(preview.options.display.resolve(reference.atoms[0],0,{}).style,'stick');
assert.equal(exported.options.display.resolve(next.atoms[1],1,{}).style,'stick');
assert.equal(exported.options.display.resolve(next.atoms[1],1,{}).visible,true);
assert.equal(exported.frame.atoms[1].x,1);assert(Math.abs(exported.frame.atoms[0].x-4)<1e-9);
assert.equal(next.atoms[0].x,16);assert.equal(reference.atoms[0].x,1);
assert.equal(preview.options.lighting,exported.options.lighting);
assert.deepEqual(Scene.build(reference,settings),preview);
// Movie settings are frozen once, even when a frame omits its lattice.
const movie=Scene.settings(reference,{wrap:true});
for(const invalid of [{cell:null},{pbc:[false,false,false]},{cell:[[0,0,0],[0,0,0],[0,0,0]]}]){
  const record={...next,...invalid};
  const result=Scene.build(record,movie);
  assert.equal(result.frame,record);
  assert.equal(result.options.wrap,false);
  assert.equal(movie.wrap,true);
}
const slab={...next,cell:[[10,0,0],[0,10,0],[0,0,0]],pbc:[true,true,false]};
assert.equal(Scene.build(slab,movie).options.wrap,true);
assert(Math.abs(Scene.build(slab,movie).frame.atoms[0].x-6)<1e-9);
assert.throws(()=>Scene.build({...next,atoms:[{elem:'C',x:0,y:0,z:0}]},settings),/对应/);
console.log('Shared scene: frozen display settings, ID remapping, drift then wrap, identical lighting and unchanged input coordinates passed.');

// A movie must retain the same color, radius and arrow length for Cu #17
// even after both row order and the extrema of all three fields change.
{
  const Parser=require('../plugin/web/parser');
  const R=global.StructureFieldRender=require('../plugin/web/field-render');
  const L=require('../plugin/web/layers');
  const read=rows=>new Parser.StructureDocument('movie.extxyz',
    '3\nProperties=species:S:1:pos:R:3:id:I:1:q:R:1:e:R:1:f:R:3\n'+rows).frame(0);
  const a=read('Cu 0 0 0 17 .2 2 1 0 0\nCu 3 0 0 18 -.6 0 2 0 0\nCu 0 3 0 19 .6 4 1 1 0\n');
  const b=read('Cu 0 3 0 19 1 8 4 2 0\nCu 0 0 0 17 .2 2 1 0 0\nCu 3 0 0 18 -1 -1 6 0 0\n');
  const rules=new StructureSelection.DisplayState();
  rules.apply(a,[0],{scale:.66});rules.apply(a,[1],{visible:false});
  const mapping={color:{field:'q'},size:{field:'e'},vector:{field:'f'}};
  const initial=Scene.settings(a,{display:rules,lab:{mapping}});
  function render(frame,settings){
    const {options:{labData:data,display}}=Scene.build(frame,settings);
    assert.deepEqual(data.errors,[]);
    const style=frame.atoms.map((atom,i)=>display.resolve(atom,i,{scale:1,style:'sphere'}));
    R.apply(data,style);
    const visible=style.flatMap((r,i)=>r.visible?[i]:[]);
    const geometry=R.prepare(data,frame,visible,style,false,()=>{});
    return {data,style,arrows:geometry.arrows.output};
  }
  const before=render(a,initial);
  const frozen=R.freeze(mapping,before.data);
  assert.ok(Math.abs(frozen.vector.scale-Math.SQRT2)<1e-12);
  assert.equal(mapping.vector.scale,undefined);
  const after=render(b,{...initial,lab:{mapping:frozen}});
  assert.deepEqual(after.style[1],before.style[0]);
  assert.equal(after.style[2].visible,false);
  assert.deepEqual(after.arrows[1],before.arrows[0]);
  assert.deepEqual(after.data.legend,before.data.legend);
  assert.notEqual(render(b,initial).style[1].color,before.style[0].color);
  assert.deepEqual([...L.align(b,a,{source:a,pairs:[[0,0]]}).mapping],[-1,0,-1]);
  assert.deepEqual([...L.align(b,a,{source:a,scope:'selected',selected:[0],match:'order'}).mapping],[2,0,1]);
  for(const bad of [{id:'17'},{id:null},{elem:'Ag'}]){
    const invalid={atoms:b.atoms.map((atom,i)=>i===2?{...atom,...bad}:atom)};
    assert.deepEqual(StructureSelection.remap(a,invalid,[1]),[]);
    const moved=Scene.build(invalid,Scene.settings(a,{display:rules}));
    assert.equal(moved.options.display.overrides.has(2),false);
  }
  console.log('Movie frames preserve mapped styles, scales, vectors and alignment through row reordering.');
}

global.StructureScene=Scene;
const {StructureViews}=require('../plugin/web/viewport.js');
const ui=require('node:fs').readFileSync(require.resolve('../plugin/web/index.html'),'utf8');
const selector=ui.match(/<select id="lighting"[^>]*>(.+?)<\/select>/)[1];
assert.deepEqual(Array.from(selector.matchAll(/value="([^"]+)"/g),m=>m[1]),Object.keys(Scene.lights));
assert.equal(Scene.lightingFor('unknown'),Scene.lights.studio);
assert.equal(Scene.lightingFor('constructor'),Scene.lights.studio);
const renderer={isWebGL1:()=>false},updates=[];
const viewer={getRenderer:()=>renderer,render(){},setViewStyle:style=>updates.push(style)};
const views=Object.create(StructureViews.prototype);
Object.assign(views,{scene:preview,latest:[preview.frame,preview.options,[0]],panes:[
  {element:{hidden:false},ready:true,viewer},{element:{hidden:true},ready:true}
]});
for (const [light,profile] of Object.entries(Scene.lights)) {
  views.changeLighting(light);
  assert.equal(views.scene.frame,preview.frame);
  assert.equal(views.scene.options.display,preview.options.display);
  assert.equal(views.latest[1],views.scene.options);
  assert.equal(preview.options.lighting,Scene.lights.studio);
  assert.equal(views.scene.options.lighting,profile);
  assert.equal(renderer.atomLight,profile.material);
  assert.equal(updates.at(-1).style,profile.occlusion?'ambientOcclusion':'');
  assert.ok(Object.isFrozen(profile.material)&&Object.isFrozen(profile.direction));
  assert.equal(Scene.build(next,Scene.settings(reference,{light,display})).options.lighting,profile);
}
renderer.isWebGL1=()=>true;
views.changeLighting('depth');
assert.equal(updates.at(-1).style,'');
assert.equal(renderer.atomLight,Scene.lights.depth.material);
console.log('Lighting controls update visible panes in place and keep exported scenes immutable.');
