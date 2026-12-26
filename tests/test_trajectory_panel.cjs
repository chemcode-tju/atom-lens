'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('plugin/web/app.js','utf8'),elements=new Map();
const element=id=>{
 if(!elements.has(id)){const classes=new Set();elements.set(id,{value:0,clientWidth:0,
  classList:{contains:name=>classes.has(name),toggle(name,on){if(on)classes.add(name);else classes.delete(name);}},
  closest:()=>({style:{setProperty(){}}})});}return elements.get(id);
};
let resizes=0;
const context=vm.createContext({$:element,doc:{count:1},frameIndex:0,streamComplete:true,timelineSeek:null,
 views:{resizeToLayout(){resizes++;}},document:{activeElement:null}});
vm.runInContext(source.slice(source.indexOf('function updateTimeline()'),source.indexOf('function render(')),context);
context.updateTimeline();assert(element('trajectory-tools').classList.contains('single-frame'));assert.equal(resizes,0);
context.doc.count=2;context.updateTimeline();assert(!element('trajectory-tools').classList.contains('single-frame'));assert.equal(resizes,0);
context.doc.count=100;context.updateTimeline();assert.equal(resizes,0,'Index progress does not resize the canvas');
context.doc.source={incompleteTail:true};context.updateTimeline();
assert.equal(element('frame-total').textContent,'100');
assert(element('frame-total').classList.contains('partial'));
assert.match(element('frame-total').title,/末帧/);
assert.equal(element('trajectory-warning').hidden,false);
assert.equal(element('tail-indicator').hidden,false);
assert.equal(element('tail-indicator').title,element('frame-total').title);
context.doc.source.incompleteGzip=true;context.updateTimeline();
assert.match(element('frame-total').title,/gzip/);
context.doc.source={};context.updateTimeline();
assert(!element('frame-total').classList.contains('partial'));
assert.equal(element('trajectory-warning').hidden,true);
assert.equal(element('tail-indicator').hidden,true);
assert.equal(element('frame-total').title,'');
context.doc.count=1;context.streamComplete=false;context.updateTimeline();assert(!element('trajectory-tools').classList.contains('single-frame'),'A growing first frame is not a confirmed static structure');
context.streamComplete=true;context.updateTimeline();assert(element('trajectory-tools').classList.contains('single-frame'));
assert.equal(element('play').disabled,true);assert.equal(element('frame-number').readOnly,true);
console.log('Single-frame transport hides only after indexing completes; multiframe controls and hidden ruler updates remain valid.');

// A hidden floating player must release input without changing the current frame,
// selection, camera or playback. Test the production timers without sleeping.
{
 const stageEvents={},barEvents={},keys={},button={},timeouts=new Map(),writes=[];
 const pin={setAttribute(key,value){this[key]=value;}};
 let timer=0,visible=false,hover=false,editing=false;
 const stage={clientHeight:500,getBoundingClientRect:()=>({bottom:500}),
  addEventListener:(name,callback)=>{stageEvents[name]=callback;}};
 const bar={
  addEventListener:(name,callback)=>{barEvents[name]=callback;},
  setAttribute(){visible=true;},removeAttribute(){visible=false;},hasAttribute:()=>visible,
  matches:()=>hover,querySelector:()=>editing,querySelectorAll:()=>[],contains:()=>false
 };
 const playerContext=vm.createContext({doc:{count:5001},timelineSeek:null,$:id=>id==='pin-player'?pin:button,
  desktopTabs:true,send:(method,{pinned})=>writes.push([method,pinned]),
  document:{querySelector:()=>null,activeElement:null},window:{addEventListener:(name,callback)=>{keys[name]=callback;}},
  clearTimeout:id=>timeouts.delete(id),setTimeout:callback=>{timeouts.set(++timer,callback);return timer;}});
 vm.runInContext(source.slice(source.indexOf('function installPlayer('),source.indexOf('const player=installPlayer')),playerContext);
 const player=playerContext.installPlayer(stage,bar);
 const move=(y,buttons=0)=>stageEvents.pointermove({clientY:y,buttons});
 const flush=()=>{const pending=Array.from(timeouts.values());timeouts.clear();pending.forEach(fn=>fn());};
 player.show();assert(visible);flush();assert(!visible&&bar.inert);
 move(495,1);assert(!visible,'Dragging the structure cannot open the player');
 move(495);assert(visible&&!bar.inert);
 hover=true;flush();assert(visible);
 hover=false;editing=true;barEvents.pointerleave();flush();assert(visible,'Keep a partially edited frame visible');
 editing=false;barEvents.focusout();flush();assert(!visible);
 move(495);button.onclick();move(494);assert(!visible,'Do not reopen under the dismiss button');
 move(20);move(490);assert(visible);
 const key={code:'KeyH',target:{closest:()=>null},preventDefault(){}};
 keys.keydown(key);assert(!visible);keys.keydown(key);assert(visible);
 playerContext.timelineSeek={};flush();assert(visible);
 playerContext.timelineSeek=null;flush();assert(!visible);
 player.setPinned(true);flush();
 assert(visible);assert.equal(pin['aria-pressed'],'true');
 assert.equal(writes.length,0,'Restoring preferences must not write them back');
 barEvents.pointerleave();flush();assert(visible,'A pinned toolbar stays visible');
 keys.keydown(key);assert(!visible,'Manual hide still works');
 move(20);move(490);flush();assert(visible,'Manual hide retains pinning');
 pin.onclick();flush();assert(!visible);assert.equal(pin['aria-pressed'],'false');
 move(490);pin.onclick();flush();assert(visible);
 assert.deepEqual(writes,[['atomlens/player-pin',false],['atomlens/player-pin',true]]);
}
