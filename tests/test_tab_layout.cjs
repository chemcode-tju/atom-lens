/* Fast drop-target checks. tests/browser_tabs.cjs also exercises pointer
 * capture, keyboard navigation, menus and iframe preservation in Chrome. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const source=fs.readFileSync(path.join(__dirname,'../native/desktop.html'),'utf8');
const viewers=new Map(['a','b','c'].map(id=>[id,{id,label:'run.xyz',session:id}]));
const children=Array.from(viewers.keys(),(id,i)=>({
  dataset:{id},scrollIntoView(){},
  getBoundingClientRect:()=>({left:i*103,right:i*103+100,width:100})
}));
const context=vm.createContext({viewers,nextTab:3,activeTab:'a',shown:['a'],renderTabs(){},$:()=>({children})});
for(const name of ['structureTabs','moveTab','tabStripDrop','paneDrop']){
  const start=source.indexOf('function '+name+'(');
  assert.notEqual(start,-1);
  vm.runInContext(source.slice(start,source.indexOf('\n}',start)+2),context);
}
const pane=(id,x,y)=>structuredClone(context.paneDrop(id,x,y));
const strip=(id,x)=>context.tabStripDrop(id,x,{left:0,right:306});
assert.equal(strip('b',1).index,0);
assert.equal(strip('a',101),null,'Dropping in the existing gap has no effect');
assert.equal(strip('a',201).index,1);
assert.equal(strip('a',404).index,2);
assert.equal(strip('b',153),null,'A tab cannot pair with itself');
assert.deepEqual([...strip('a',153).ids],['a','b'],'Centre drops keep the tab order in both directions');
assert.deepEqual([...strip('b',50).ids],['a','b']);
assert.equal(strip('a',153).paired,children[1]);
assert.equal(strip('c',102).index,1);
assert.equal(pane('b',.5,.5),null);
assert.equal(pane('b',-1,.5),null);
assert.equal(pane('b',NaN,.5),null);
assert.deepEqual(pane('b',.75,.25),{ids:['a','b'],layout:'side'},'An exact corner tie must not reverse the drop side');
assert.deepEqual(pane('b',.8,.1),{ids:['b','a'],layout:'stack'});
assert.deepEqual(pane('a',.5,.9),{ids:['b','a'],layout:'stack'});
context.shown=['b','a'];
assert.deepEqual(pane('a',.5,.5),{ids:['a']});
assert.equal(pane('c',.5,.5),null,'An inactive tab dropped away from the edges leaves the split intact');
assert.deepEqual(pane('c',.1,.5),{ids:['c','a'],layout:'side'});
context.moveTab('a',2);
context.moveTab('b',-1);
assert.deepEqual(Array.from(context.structureTabs(),tab=>tab.id),['b','c','a']);
assert.deepEqual([...viewers.keys()],['a','b','c'],'Reordering leaves the viewer registry intact');
assert.deepEqual(context.shown,['b','a']);
console.log('Tab layout: insertion, edge choice, pairing, cancellation and independent ordering passed.');
