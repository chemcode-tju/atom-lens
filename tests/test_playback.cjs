'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('plugin/web/app.js','utf8');
const elements=new Map(),windowEvents=new Map(),scheduled=new Map();
let sequence=0,playing=false,releaseSeek;
const element=id=>{
  if(!elements.has(id))elements.set(id,{value:0,events:new Map(),addEventListener(name,callback){this.events.set(name,callback);}});
  return elements.get(id);
};
const doc={count:100,setPlayback(){},prefetch(){}};
const delays=new Map();
const context=vm.createContext({$:element,doc,frameIndex:2,timer:null,readGeneration:1,
  framePress:null,navigationTask:null,document:{addEventListener(){},querySelector(){return null;}},
  setTimeout(callback,ms){delays.set(++sequence,{callback,ms});return sequence;},
  clearTimeout(id){delays.delete(id);},player:{show(){}},
  playbackGeneration:0,timelineSeek:null,resumeWhenVisible:false,viewVisible:true,streamComplete:true,views:null,
  playback:{fps:60,speed:1,step:1,loop:true},performance:{now:()=>0},
  window:{addEventListener:(name,callback)=>windowEvents.set(name,callback)},
  requestAnimationFrame(callback){const id=++sequence;scheduled.set(id,callback);return id;},
  cancelAnimationFrame(id){scheduled.delete(id);},displayPlayback:value=>{playing=value;},updateTimeline(){},
  async go(index){if(releaseSeek)await new Promise(resolve=>{releaseSeek=resolve;});context.frameIndex=Number(index);}
});
vm.runInContext(source.slice(source.indexOf('function stop()'),source.indexOf('function updateTimeline()')),context);
vm.runInContext(source.slice(source.indexOf('function beginTimelineSeek()'),source.indexOf('$("reset").onclick')),context);
const event=name=>element('timeline').events.get(name);

(async()=>{
  const hold=async(code,ms)=>{
    context.transportKey(code,true);
    const delay=delays.get(context.framePress.delay);
    assert.equal(delay.ms,300);delay.callback();
    const tick=scheduled.get(context.timer);
    scheduled.delete(context.timer);await tick(ms);
    context.transportKey(code,false);
  };
  context.frameIndex=40;
  context.playback.step=4;context.playback.speed=.5;
  context.transportKey('ArrowLeft',true);context.transportKey('ArrowLeft',false);
  assert.equal(context.frameIndex,39);assert.equal(delays.size,0);
  await hold('ArrowRight',100);
  assert.equal(context.frameIndex,51);assert(!playing);
  element('play').onclick();await hold('ArrowLeft',100);
  assert.equal(context.frameIndex,39);assert(playing);assert.equal(element('speed-label').textContent,'0.5×');
  context.stop();context.frameIndex=2;await hold('ArrowLeft',100);
  assert.equal(context.frameIndex,0,'Rewinding clamps at the first frame');
  context.transportKey('ArrowRight',true);windowEvents.get('blur')();
  assert.equal(delays.size,0);assert.equal(context.frameIndex,0);
  context.playback.step=1;context.playback.speed=1;
  element('play').onclick();assert(playing);
  event('pointerdown')();assert.equal(context.timer,null);assert(playing);
  element('timeline').value=52;await event('input')({target:element('timeline')});
  await windowEvents.get('pointerup')();
  assert(playing);assert.notEqual(context.timer,null);assert.equal(context.frameIndex,52);
  // A late duplicate change/blur must not restart or rewind playback.
  const timer=context.timer;await event('change')();await event('blur')();assert.equal(context.timer,timer);
  context.stop();event('pointerdown')();element('timeline').value=21;await event('change')();
  assert(!playing);assert.equal(context.timer,null);assert.equal(context.frameIndex,21);
  element('play').onclick();element('timeline').value=22;event('input')({target:element('timeline')});await event('change')();
  assert(playing,'Keyboard seeking also preserves playback intent');
  event('pointerdown')();releaseSeek=true;
  const pending=context.finishTimelineSeek();context.stop();releaseSeek();releaseSeek=null;await pending;
  assert(!playing,'Explicit pause while a seek is loading wins');
  element('play').onclick();event('pointerdown')();context.readGeneration++;
  await event('change')();assert.equal(context.timer,null,'Old seek completion must not restart a new document');
  context.stop();
  const frameNumber=element('frame-number');
  context.document={activeElement:frameNumber};
  for(const id of ['trajectory-tools','frame-number','frame-total']){
    element(id).classList={toggle(){},contains(){return false;}};element(id).closest=()=>({style:{setProperty(){}}});
  }
  // A background index callback must not replace a partly typed frame number.
  vm.runInContext(source.slice(source.indexOf('function updateTimeline()'),source.indexOf('function render(')),context);
  frameNumber.value='75';context.doc.count=500;context.updateTimeline();assert.equal(frameNumber.value,'75');
  frameNumber.blur=()=>{
    // Enter must commit even when the browser does not emit a change on blur.
    context.document.activeElement=null;
    context.updateTimeline();
  };
  await frameNumber.events.get('keydown')({key:'Enter',preventDefault(){},target:frameNumber});
  assert.equal(context.frameIndex,74);assert.equal(Number(frameNumber.value),75);
  assert.equal(context.timer,null,'Entering a frame while paused must stay paused');
  context.startPlayback();
  frameNumber.value='110';
  await frameNumber.events.get('change')({target:frameNumber});
  assert.equal(context.frameIndex,109);
  assert(playing,'Entering a frame while playing must resume at that frame');
  context.stop();

  // Exercise the real display handlers against the running animation loop.
  // They must preserve both playing and paused states, including an async
  // reference-frame read for drift correction while the trajectory advances.
  let repaints=0;
  context.status=()=>{};context.scheduleRender=context.render=()=>{repaints++;};
  context.openPanel=panel=>{panel.open=true;};context.updateSelection=()=>{};
  context.StructureSelection=require('../plugin/web/selection.js');
  context.StructureGeometry=require('../plugin/web/geometry.js');
  context.displayState=new context.StructureSelection.DisplayState();
  context.frameData={atoms:[{elem:'O',x:0,y:0,z:0},{elem:'H',x:1,y:0,z:0}]};
  context.selection=[0];
  context.StructureAppearance=require('../plugin/web/appearance.js');
  context.$3Dmol={elementColors:{Jmol:{O:0xff0000,H:0xffffff}}};
  context.document.createElement=()=>({dataset:{},style:{setProperty(key,value){this[key]=value;}},
    setAttribute(key,value){this[key]=value;},getAttribute(key){return this[key];}});
  element('element-list').dataset={};
  element('atom-visible').parentElement={};
  for(const id of ['labels','atom-visible'])element(id).type='checkbox';
  context.document.createTextNode=text=>({textContent:text});
  element('element-list').replaceChildren=function(...children){this.children=children;};
  element('radius-scale').value='1';
  vm.runInContext(source.slice(source.indexOf('function clearFollow()'),source.indexOf('function sceneSettings()')),context);
  vm.runInContext(source.slice(source.indexOf('function resetDisplayState()'),source.indexOf('async function go(')),context);
  vm.runInContext(source.slice(source.indexOf('for (const id of ["cell", "hbonds"'),source.indexOf('function openPanel(')),context);
  vm.runInContext(source.slice(source.indexOf('$("drift-settings").onclick='),source.indexOf('$("source-toggle").onclick')),context);
  const displayIds=['style','palette','radius-scale','cell','labels','hbonds','wrap'];
  const changeDisplay=()=>{
    context.selection=[0];context.syncDisplayControls();
    element('style').value='ballstick';element('style').onchange();
    element('radius-scale').value='1.25';element('radius-scale').onchange();
    for(const id of displayIds)element(id).onchange();
    context.selection=[];context.syncDisplayControls();
    assert.equal(element('style').value,'mixed');
    element('style').value='sphere';element('style').onchange();
    assert.equal(context.displayState.overrides.get(0).style,undefined);
    assert.equal(context.displayState.overrides.get(0).scale,1.25);
    const oxygen=element('element-list').children.find(button=>button.textContent==='O');
    assert.equal(oxygen.style['--element-color'],'#ff0000');
    oxygen.onclick();assert(context.displayState.hiddenElements.has('O'));
    element('show-elements').onclick();assert.equal(context.displayState.hiddenElements.size,0);
    context.selection=[0];element('style').value='stick';element('style').onchange();
    assert.equal(context.displayState.overrides.get(0).style,'stick');
    element('reset-display').onclick();assert.equal(context.displayState.overrides.size,0);
    context.selection=[];element('reset-display').onclick();
  };
  let tickTime=100;
  const advance=async()=>{
    const before=context.frameIndex,callback=scheduled.get(context.timer);
    assert(callback,'Playback still has a scheduled tick');scheduled.delete(context.timer);
    await callback(tickTime+=100);assert.notEqual(context.frameIndex,before,'Frames continue advancing');
  };
  context.startPlayback();const playbackRun=context.playbackGeneration;
  element('animation-fps').value=10;element('playback-speed').value=2;element('playback-step').value=3;element('playback-loop').checked=true;
  element('playback-step').events.get('input')();
  const beforeSettings=context.frameIndex,settingsTick=scheduled.get(context.timer);scheduled.delete(context.timer);
  await settingsTick(100);assert.equal(context.frameIndex,beforeSettings+6,'New rate, speed and stride apply on the next tick');
  assert.equal(context.playbackGeneration,playbackRun,'Live settings must not restart the loop');
  element('animation-fps').value='';element('animation-fps').events.get('input')();assert.equal(context.playback.fps,10,'Partial numeric edits keep the last valid setting');
  element('animation-fps').value=10;
  changeDisplay();assert(playing);assert.equal(context.playbackGeneration,playbackRun);assert(repaints>displayIds.length);
  await advance();
  element('drift-settings').onclick();assert(element('drift-dialog').open);
  element('drift-reference').value=0;element('drift-source').value='all';element('drift-enabled').checked=true;
  let releaseReference;context.doc.get=()=>new Promise(resolve=>{releaseReference=resolve;});
  const applying=element('drift-apply').onclick();await advance();
  releaseReference({frame:context.frameData});await applying;
  assert.equal(element('drift-error').textContent,'');assert(context.drift);assert(playing);
  assert.equal(context.playbackGeneration,playbackRun);
  element('drift-enabled').checked=false;await element('drift-apply').onclick();assert.equal(context.drift,null);
  context.stop();changeDisplay();element('playback-speed').events.get('input')();assert(!playing);assert.equal(context.timer,null);
  console.log('Timeline: playing/paused scrubs, keyboard seek, duplicate completion, explicit pause and stale-file guards passed.');
  console.log('Display controls: scoped edits, reset and async drift correction preserve playback intent.');
})().catch(error=>{console.error(error);process.exitCode=1;});
