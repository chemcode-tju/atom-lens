/* UI theme migration, persistence and SVG coverage. No browser required. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const read=filename=>fs.readFileSync(path.resolve(__dirname,'..',filename),'utf8');
const source=read('plugin/web/theme.js');
const key='chemistry.appearance';
function session(saved,blocked=false){
  const listeners={},events=[],attributes={},style=new Map();
  const root={dataset:attributes,style:{setProperty:(name,value)=>style.set(name,value)}};
  const os={matches:false,addEventListener:(name,fn)=>listeners[name]=fn};
  const page=vm.createContext({
    document:{documentElement:root,dispatchEvent:e=>events.push(e.type)},
    CustomEvent:class{constructor(type,{detail}){this.type=type;this.detail=detail;}},
    localStorage:{
      getItem(k){assert.equal(k,key);if(blocked)throw Error('No storage');return saved;},
      setItem(k,v){assert.equal(k,key);if(blocked)throw Error('No storage');saved=v;}
    },
    matchMedia:()=>os,addEventListener:(name,fn)=>listeners[name]=fn
  });
  vm.runInContext(source,page);
  return {theme:page.chemistryTheme,attributes,events,style,
    setDark(value){os.matches=value;listeners.change();},
    load(data){saved=data;listeners.storage({key});},
    getSaved(){return JSON.parse(saved);}};
}

const legacy=session('{"mode":"dark","fontSize":18}');
assert.deepEqual(legacy.attributes,{theme:'dark',uiPalette:'prism'});
assert.equal(legacy.style.get('--reading-size'),'18px');
assert(legacy.theme.save({uiPalette:'jade'}));
assert.deepEqual(legacy.getSaved(),{mode:'dark',fontSize:18,uiPalette:'jade'});
legacy.events.length=0;
legacy.setDark(false);
legacy.load(JSON.stringify(legacy.getSaved()));
assert.deepEqual(legacy.events,[],'Idempotent storage broadcasts should not redraw charts or write preferences');
legacy.load('{"mode":"light","uiPalette":"rose","fontSize":16}');
assert.deepEqual(legacy.events,['atomlens-theme-change']);
assert.deepEqual(legacy.attributes,{theme:'light',uiPalette:'rose'});
legacy.load('{"uiPalette":"not-a-theme","mode":1,"fontSize":999}');
assert.deepEqual(legacy.attributes,{theme:'light',uiPalette:'prism'});
assert.equal(legacy.style.get('--reading-size'),'14px');

const restricted=session(null,true);
assert.equal(restricted.theme.save({fontSize:20,uiPalette:'amber'}),false);
assert(restricted.events.includes('atomlens-appearance-save'));
restricted.setDark(true);
assert.deepEqual(restricted.attributes,{theme:'dark',uiPalette:'amber'});
assert.equal(restricted.style.get('--reading-size'),'20px');
const selection=restricted.theme.read();
selection.uiPalette='rose';
assert.equal(restricted.theme.read().uiPalette,'amber');

const sprite=read('plugin/web/ui-icons.svg');
const ids=[...sprite.matchAll(/<symbol id="(i-[a-z0-9-]+)"/g)].map(match=>match[1]);
assert(ids.length&&new Set(ids).size===ids.length,'Symbol ids must be unique');
const pages=['plugin/web/index.html','plugin/web/workbench.html','native/desktop.html','native/about.html'];
for(const file of pages){
  for(const [,id] of read(file).matchAll(/href="#(i-[a-z0-9-]+)"/g))assert(ids.includes(id),file+' requires '+id);
}
const widget=read(pages[0]);
const picker=widget.match(/<select id="theme-palette"[^>]*>([\s\S]*?)<\/select>/)[1];
assert(!widget.includes('type="radio" name="uiPalette"'));
const choices=[...picker.matchAll(/<option value="([\w-]+)"/g)].map(match=>match[1]);
assert.equal(choices.length,15);
assert.equal(new Set(choices).size,choices.length);
const tokens=read('plugin/web/theme.css');
for(const uiPalette of choices){
  assert(tokens.includes('[data-sample='+uiPalette+']'), 'Missing preview for '+uiPalette);
  legacy.theme.save({uiPalette});
  assert.equal(legacy.getSaved().uiPalette,uiPalette);
}
console.log('UI: theme migration, unavailable storage, cross-tab sync, OS switching and icon references passed.');
