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
assert.throws(()=>Scene.build({...next,atoms:[{elem:'C',x:0,y:0,z:0}]},settings),/对应/);
console.log('Shared scene: frozen display settings, ID remapping, drift then wrap, identical lighting and unchanged input coordinates passed.');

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
