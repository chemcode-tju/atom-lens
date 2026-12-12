'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

class Element {
  constructor(){this.value='';this.children=[];this.checked=false;this.disabled=false;this.textContent='';this.style={setProperty(){}};this.dataset={};this.attributes={};this.contentWindow={postMessage(){}};this.isConnected=false;}
  append(...items){this.children.push(...items);}
  before(item){item.isConnected=true;}
  replaceChildren(...items){this.children=items;if(items[0]?.value)this.value=items[0].value;}
  querySelector(){return null;}
  querySelectorAll(){return [];}
  setAttribute(name,value){this.attributes[name]=value;}
  addEventListener(){}
  remove(){this.isConnected=false;}
  showModal(){this.open=true;}
  close(){this.open=false;}
  focus(){}
}
const elements=new Map();
const element=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id);};
const initialProfiles=[
  {id:'first',host:'nd3',name:'实验室',config:'/tmp/ssh-config',python:'/env/a/python3',codex:true},
  {id:'second',host:'nd2',name:'备用服务器',config:'/tmp/ssh-config',python:'/env/b/python3',codex:false}
];
let profiles=structuredClone(initialProfiles),failConnection=false;
const calls=[],listeners={};
const notifications=[];
const localState={host:'本地',remote:false,session:'local',profile:null};
let connections=[localState],current=localState;
const state=()=>({...current,connections});
let finishStartup;
const pendingStartup=new Promise(resolve=>{finishStartup=resolve;});
const context=vm.createContext({
  setTimeout,clearTimeout,
  document:{getElementById:element,createElement:()=>new Element(),createElementNS:()=>new Element(),body:new Element(),addEventListener(){}},
  window:{addEventListener(name,handler){listeners[name]=handler;}},
  location:{href:'http://127.0.0.1:1234/private/',origin:'http://127.0.0.1:1234'},URL,
  Option:function(text,value){this.text=text;this.value=value;this.setAttribute=()=>{};},
  StructureI18n:{language:'zh-CN',setLanguage(language){this.language=language;},translate(text,language){return language==='en'&&text==='当前查看'?'Viewing':text;}},
  fetch:async(url,options)=>{
    const route=url.pathname.split('/').at(-1),body=JSON.parse(options.body);calls.push({route,body});
    let result,ok=true;
    if(route==='state')result=state();
    else if(route==='player-pin')result={playerPinned:body.pinned};
    else if(route==='startup')result=await pendingStartup;
    else if(route==='restore'){
      const restoredConnection=connections.find(item=>item.profile?.id===body.id);
      result=restoredConnection?{restoredConnection}:{error:'SSH unavailable'};ok=!!restoredConnection;
    }
    else if(route==='local-codex')result={installed:null};
    else if(route==='hosts')result={hosts:['nd2','nd3','new-host'],config:'/tmp/ssh-config'};
    else if(route==='profiles'){
      if(body.action==='save'){
        const saved={...body.profile,id:body.profile.id||'new-profile'};
        profiles=profiles.some(p=>p.id===saved.id)?profiles.map(p=>p.id===saved.id?saved:p):[...profiles,saved];
        result={saved,profiles};
      }else result={profiles};
    }else if(route==='connect'){
      if(failConnection){ok=false;result={error:'SSH unavailable'};}
      else{const profile=body.profile;current=profile?(connections.find(item=>item.host===profile.host)||{host:profile.host,remote:true,session:profile.host,profile}):localState;if(!connections.includes(current))connections.push(current);result=state();}
    }else if(route==='activate'){current=connections.find(item=>item.session===body.session);result=state();}
    else if(route==='disconnect'){connections=connections.filter(item=>item.session!==body.session);if(current.session===body.session)current=localState;result=state();}
    else if(route==='rpc'&&body.params?.name==='open_structure_path'){
      const filename=body.params.arguments.path;
      result={content:[],structuredContent:{file:{name:path.basename(filename),path:filename,resourceUri:filename}}};
    }
    else if(route==='rpc')result={content:[],structuredContent:{}};
    else throw Error('Unexpected API call: '+route);
    return {ok,json:async()=>structuredClone(result)};
  }
});
const shell=fs.readFileSync(path.join(__dirname,'../native/desktop.html'),'utf8');
const source=shell.match(/<script>([\s\S]*?)<\/script>/)[1];
vm.runInContext(source,context);
const run=code=>vm.runInContext(code,context);
const settle=()=>new Promise(resolve=>setImmediate(resolve));

async function checkMacTitlebar(){
  const controls=new Map(),resize=new Map(),messages=[],metrics={};
  const get=id=>{
    if(!controls.has(id))controls.set(id,new Element());
    return controls.get(id);
  };
  const strip=get('tab-strip');
  strip.classList={add:name=>assert.equal(name,'mac')};
  strip.style.setProperty=(key,value)=>metrics[key]=value;
  const mac={addEventListener(){},webkit:{messageHandlers:{atomLens:{postMessage:message=>messages.push(message)}}}};
  vm.runInNewContext(source,{
    window:mac,document:{...context.document,getElementById:get},
    location:context.location,URL,StructureI18n:context.StructureI18n,
    fetch:()=>new Promise(()=>{}), // Only exercise the shell before the backend is ready.
    ResizeObserver:class {
      constructor(callback){this.callback=callback;}
      observe(target){resize.set(target,this.callback);}
    }
  });
  const request=messages.find(message=>message.action==='readLanguage');
  mac.atomLensNativeResult(request.id,{language:'zh-CN',titlebar:{left:92,height:42}});
  await settle();
  assert.deepEqual(metrics,{'--bar-left':'92px','--bar-height':'42px'});
  mac.atomLensTitlebar({left:10,height:38});
  assert.equal(metrics['--bar-left'],'10px','Fullscreen reclaims the space for window buttons');
  const space=get('titlebar-space');
  space.getBoundingClientRect=()=>({left:291,width:117});
  resize.get(get('workspace-tools'))();
  assert.deepEqual({...messages.at(-1)},{action:'titlebarSpace',left:291,width:117});
  let revealed=false;
  get('tabs').querySelector=selector=>selector==='[data-active]'?{scrollIntoView(){revealed=true;}}:null;
  resize.get(get('tabs'))();
  assert(revealed,'Resizing keeps the entire active tab visible, including its close button');
}

(async()=>{
  await settle();
  assert.equal(context.window.atomLensTitlebar,undefined,'A standard window needs no macOS inset');
  await checkMacTitlebar();
  assert.equal(run('activeViewer().session'),'local','The local viewer opens before the SSH restore responds');
  const steps=element('guide-steps');
  steps.children=Array.from(shell.matchAll(/<article([^>]*)>/g),match=>({
    id:match[1].match(/id="([^"]+)"/)?.[1]
  }));
  assert.equal(steps.children.length,10);
  context.window.atomLensGuide();
  assert.equal(element('guide-codex-install').hidden,true);
  for(let i=0;i<3;i++)element('guide-next').onclick();
  assert.equal(steps.children[3].id,'guide-selection');
  element('guide-next').onclick();
  assert.equal(steps.children[4].id,'guide-analysis');
  assert.equal(element('guide-codex-install').hidden,true);
  element('guide-next').onclick();
  assert.equal(steps.children[5].id,'guide-properties');
  assert.equal(element('guide-codex-install').hidden,true);
  element('guide-next').onclick();
  assert.equal(steps.children[6].id,'guide-paths');
  assert.equal(element('guide-path-example').hidden,false);
  assert.equal(element('guide-codex-install').hidden,true);
  element('guide-next').onclick();
  assert.equal(steps.children[7].id,'guide-keys');
  assert.equal(element('guide-path-example').hidden,true);
  assert.equal(element('guide-codex-install').hidden,true);
  element('guide-next').onclick();
  assert.equal(steps.children[8].id,'guide-codex');
  assert.equal(element('guide-codex-install').hidden,false);
  assert.equal(element('guide-servers').hidden,true);
  element('guide-next').onclick();
  assert.equal(element('guide-codex-install').hidden,true);
  assert.equal(element('guide-servers').hidden,false);
  await context.window.atomLensOpenPaths(['/tmp/early-local.xyz']);
  const restored={host:'nd3',remote:true,session:'nd3',profile:initialProfiles[0]};
  connections.push(restored);finishStartup({restoreProfiles:[initialProfiles[0],initialProfiles[1]]});
  await settle();
  assert.equal(run('activeViewer().label'),'early-local.xyz','A late reconnect cannot steal a local tab');
  assert.equal(run("connectionFor('nd3').host"),'nd3','The restored host is available for switching');
  assert.equal(run("restoreErrors.get('second')"),'SSH unavailable','A failed restore does not hide successful hosts');
  assert.equal(calls.filter(c=>c.route==='activate'||c.route==='local-codex').length,0);
  run('closeViewer(activeViewer())');
  element('ssh-config').value='/tmp/ssh-config';
  await run('loadServers()');
  assert.equal(element('server-list').value,'','Opening the list must not preselect a host');
  assert.equal(calls.filter(c=>c.route==='connect'||c.route==='bootstrap').length,0);
  element('server-list').value='saved:first';element('server-list').onchange();await settle();
  assert.equal(element('ssh-python').value,'/env/a/python3');assert.equal(element('remote-codex').checked,true);
  await run("serverAction('connect')");
  assert.match(element('connection-status').textContent,/nd3/);
  assert.equal(element('server-status').textContent,'','Do not retain a connecting status after success');
  const connectionCalls=calls.filter(c=>c.route==='connect').length;
  element('server-list').value='saved:second';element('server-list').onchange();await settle();
  assert.equal(element('ssh-python').value,'/env/b/python3');assert.equal(element('remote-codex').checked,false);
  assert.equal(calls.filter(c=>c.route==='connect').length,connectionCalls,'Selecting must not reconnect');
  assert.match(element('connection-status').textContent,/nd3/,'Selection must not change the current connection label');
  failConnection=true;await run("serverAction('connect')");
  assert.match(element('connection-status').textContent,/nd3/,'Failed connections keep the previous session');
  assert.match(element('server-status').textContent,/SSH unavailable/);
  failConnection=false;await run("serverAction('connect')");
  assert.match(element('connection-status').textContent,/nd2/);
  const remoteView=run('activeViewer()');
  remoteView.frame.contentWindow.postMessage=value=>notifications.push(value);
  const message=(method,params={},id)=>listeners.message({source:remoteView.frame.contentWindow,origin:context.location.origin,data:{jsonrpc:'2.0',method,params,id}});
  await message('ui/initialize',{},10);
  assert.equal(notifications.at(-1).result.hostContext.atomLensLanguage,'zh-CN');
  await message('ui/notifications/initialized');
  await message('atomlens/player-pin',{pinned:true});
  await run('preferenceWrites');
  assert.equal(run('playerPinned'),true);
  assert.equal(notifications.at(-1).method,'atomlens/player-pin');
  assert.equal(notifications.at(-1).params.pinned,true);
  assert.equal(calls.at(-1).route,'player-pin');
  assert.equal(calls.at(-1).body.pinned,true);
  await message('atomlens/language',{language:'en'});
  assert.equal(notifications.at(-1).method,'atomlens/language');
  assert.equal(context.StructureI18n.language,'en');
  await context.window.atomLensOpenPaths([]);
  assert.equal(run('state.host'),'nd2','Cancelled native picker must leave the server active');
  await context.window.atomLensOpenPaths(['/tmp/water.xyz']);
  assert.equal(run('currentConnection().host'),'本地');
  assert.equal(run('viewers.size'),3,'Local plus both remote views stay alive');
  await run("activate('nd2')");
  assert.equal(run('activeViewer()'),remoteView,'Returning to a server preserves its iframe and frame/camera state');
  await run("activate('local')");
  await message('atomlens/player-pin',{pinned:false});
  assert.equal(run('playerPinned'),true,'Hidden viewers cannot change the pin preference');
  await message('atomlens/language',{language:'zh-CN'});
  assert.equal(context.StructureI18n.language,'en','An inactive viewer cannot change the desktop language');
  await listeners.message({source:remoteView.frame.contentWindow,origin:context.location.origin,data:{jsonrpc:'2.0',id:99,method:'ping'}});
  assert.equal(calls.at(-1).body.session,'nd2','An inactive iframe must still route to its own worker');
  await run("activate('nd2')");
  await element('disconnect').onclick();
  assert.equal(run("[...viewers.values()].some(viewer=>viewer.session==='nd2')"),false);
  assert.equal(run('state.host'),'本地');
  await run("activate('nd3')");
  run('newProfile()');assert.equal(element('ssh-host').value,'');assert.equal(element('ssh-python').value,'python3');
  element('server-name').value='第三台';element('ssh-host').value='user@third';await element('server-save').onclick();
  assert.equal(profiles.length,3);assert.match(element('connection-status').textContent,/nd3/);
  await run("openPaths(['/run/remote.xyz'],'nd3')");
  const remote=run('activeViewer()');
  await context.window.atomLensOpenPaths(['/tmp/before.xyz','/tmp/after.xyz']);
  await element('separate-open').onclick();
  const after=run('activeViewer()');
  assert.equal(after.label,'after.xyz');
  assert.equal(run('[...viewers.values()].filter(viewer=>viewer.label).length'),4);
  element('compare-tab').value=remote.id;
  element('split-side').onclick();
  assert.deepEqual(Array.from(run('shown')),[after.id,remote.id]);
  assert.equal(remote.visible,true);
  assert.equal(calls.filter(call=>call.route==='rpc'&&call.body.params?.arguments?.path==='/run/remote.xyz').at(-1).body.session,'nd3');
  element('split-swap').onclick();
  assert.deepEqual(Array.from(run('shown')),[remote.id,after.id]);
  run('closeViewer(activeViewer())');
  assert.equal(run('activeViewer()'),remote);
  assert.deepEqual(Array.from(run('shown')),[remote.id]);
  const opening='/tmp/server/dump.lammpstrj';
  const before=run('viewers.size');
  const matching=()=>calls.filter(call=>call.route==='rpc'&&call.body.params?.arguments?.path===opening);
  await Promise.all([context.window.atomLensOpenPaths([opening]),context.window.atomLensOpenPaths([opening])]);
  assert.equal(matching().length,1);
  assert.equal(run('viewers.size'),before+1,'Only one tab opens for repeated pending requests');
  assert.equal(element('opening').textContent,'');
  await context.window.atomLensOpenPaths([opening]);
  assert.equal(run('viewers.size'),before+2,'Intentional reopen after completion remains supported');
  await context.window.atomLensOpenPaths([opening,'/tmp/server/slab.data']);
  assert.equal(element('primary-path').children[0].text,'dump.lammpstrj');
  const waiting=element('primary-open').onclick();
  element('primary-close').onclick();
  await waiting;
  assert.equal(run('viewers.size'),before+2,'Cancelling an in-flight group must not open a late tab');
  await context.window.atomLensOpenPaths([opening,'/tmp/server/slab.data']);
  await element('primary-open').onclick();
  assert.equal(run('viewers.size'),before+3);
  assert.deepEqual(matching().at(-1).body.params.arguments.companions,['/tmp/server/slab.data']);
  assert.equal(run('pendingOpens.size'),0);
  console.log('Desktop: independent server connections, grouped file selection, separate tabs, cross-host comparison and closing a pane passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
