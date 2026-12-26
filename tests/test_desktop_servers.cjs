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
  addEventListener(name,handler){if(name==='close')this.onclose=handler;}
  remove(){this.isConnected=false;}
  showModal(){this.open=true;}
  close(){this.open=false;if(this.onclose)setImmediate(this.onclose);}
  focus(){}
}
const elements=new Map();
const element=id=>{
  if(!elements.has(id))elements.set(id,Object.assign(new Element(),{isConnected:true}));
  return elements.get(id);
};
const initialProfiles=[
  {id:'first',host:'hpc3',name:'实验室',config:'/tmp/ssh-config',python:'/env/a/python3',codex:true},
  {id:'second',host:'hpc2',name:'备用服务器',config:'/tmp/ssh-config',python:'/env/b/python3',codex:false}
];
let profiles=structuredClone(initialProfiles),failConnection=false;
const calls=[],listeners={};
const notifications=[];
const localState={host:'本地',remote:false,session:'local',profile:null};
let connections=[localState],current=localState;
const state=()=>({...current,connections});
let finishStartup;
let hold;
function delayNext(route,session){
  let release;
  const wait=new Promise(resolve=>{release=resolve;});
  hold={route,session,wait};
  return release;
}
const pendingStartup=new Promise(resolve=>{finishStartup=resolve;});
const context=vm.createContext({
  setTimeout,clearTimeout,
  document:{getElementById:element,createElement:()=>new Element(),createElementNS:()=>new Element(),body:new Element(),addEventListener(){}},
  window:{innerWidth:1100,addEventListener(name,handler){listeners[name]=handler;}},
  location:{href:'http://127.0.0.1:1234/private/',origin:'http://127.0.0.1:1234'},URL,
  Option:function(text,value){this.text=text;this.value=value;this.setAttribute=()=>{};},
  StructureI18n:{language:'zh-CN',setLanguage(language){this.language=language;},translate(text,language){return language==='en'&&text==='当前查看'?'Viewing':text;}},
  fetch:async(url,options)=>{
    const route=url.pathname.split('/').at(-1),body=JSON.parse(options.body);calls.push({route,body});
    if(hold?.route===route&&hold.session===body.session){
      const pending=hold;hold=null;await pending.wait;
    }
    let result,ok=true;
    if(route==='state')result=state();
    else if(route==='location')result={directory:'/home/'+body.session};
    else if(route==='player-pin')result={playerPinned:body.pinned};
    else if(route==='startup')result=await pendingStartup;
    else if(route==='restore'){
      const restoredConnection=connections.find(item=>item.profile?.id===body.id);
      result=restoredConnection?{restoredConnection}:{error:'SSH unavailable'};ok=!!restoredConnection;
    }
    else if(route==='local-codex')result={installed:null};
    else if(route==='integration'&&body.integration==='antigravity')result={
      pythonVersion:'3.9.6',agyVersion:'1.6.4',agyStatus:'ready',pluginInstalled:body.install,pluginManaged:true,
      pluginVersion:body.install?'0.13.7':'',pluginVerified:body.install,registered:body.install
    };
    else if(route==='bootstrap'||route==='integration')result={
      system:'Linux',architecture:'x86_64',pythonVersion:'3.11',python:'/opt/env/bin/python',version:'0.13.5',
      codexCliPath:'/opt/bin/codex',codexCliVersion:'codex-cli 0.177.3',codexCliStatus:'ready',
      codexInstalled:true,codexManaged:true,codexNeedsLink:!body.install,
      codexVersion:body.install?'0.13.5':'0.13.3',codexVerified:body.install
    };
    else if(route==='hosts')result={hosts:['hpc2','hpc3','new-host'],config:'/tmp/ssh-config',
      codexHosts:[{name:'Codex lab',host:'me@lab',port:'2201',identity:'/tmp/my key'}]};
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
    else if(route==='rpc'&&body.method==='atomlens/list-directory'){
      const directory=body.params.path;
      result=directory.endsWith('.xyz')?{file:directory}:{
        path:directory,parent:path.dirname(directory),next:null,
        entries:[{name:'trajectory.xyz',path:directory+'/trajectory.xyz',directory:false}]
      };
    }
    else if(route==='rpc'&&body.params?.name==='open_structure_path'){
      const filename=body.params.arguments.path;
      if(filename.endsWith('/forbidden'))result={isError:true,content:[{text:'Permission denied'}]};
      else if(filename.endsWith('/ambiguous'))result={content:[],structuredContent:{directory:filename,choices:[
        {label:'ions.xyz.gz · XYZ',file:{name:'ions.xyz.gz',path:filename+'/ions.xyz.gz'}},
        {label:'md.lammpstrj.gz · LAMMPS dump ＋ system.data',file:{
          name:'md.lammpstrj.gz',path:filename+'/md.lammpstrj.gz',resourceUri:'opaque-grant',
          companions:[{name:'system.data.metadata.in',metadataText:'Masses'}]
        }}
      ]}};
      else result={content:[],structuredContent:{file:{name:path.basename(filename),path:filename,resourceUri:filename}}};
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
const changeLocation=session=>{
  const host=element('desktop-host');host.value=session;
  return host.onchange({target:host});
};
const locationButton=(session,id='browser-locations')=>element(id).children.find(button=>button.value===session);
const clickTab=viewer=>element('tabs').children.find(tab=>tab.dataset.id===viewer.id).children[0].onclick();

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
  assert.equal(element('guide-path-example').hidden,false);
  assert.equal(element('guide-path-example').textContent,'打开水层示例');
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
  const restored={host:'hpc3',remote:true,session:'hpc3',profile:initialProfiles[0]};
  connections.push(restored);finishStartup({restoreProfiles:[initialProfiles[0],initialProfiles[1]]});
  await settle();
  assert.equal(run('activeViewer().label'),'early-local.xyz','A late reconnect cannot steal a local tab');
  assert.equal(run("connectionFor('hpc3').host"),'hpc3','The restored host is available for switching');
  assert.equal(run("restoreErrors.get('second')"),'SSH unavailable','A failed restore does not hide successful hosts');
  assert.equal(calls.filter(c=>c.route==='activate'||c.route==='local-codex').length,0);
  const initialViewer=run('activeViewer()');
  const resumeLocation=delayNext('location','hpc3');
  const delayedLocation=changeLocation('hpc3');
  assert.equal(element('browser-dialog').open,true,'A newly restored server is immediately browsable');
  assert.equal(element('desktop-host').value,'local');
  element('browser-close').onclick();
  resumeLocation();await delayedLocation;
  assert.equal(run('viewers.size'),1,'Cancellation on a new host never creates a blank viewer');
  assert.equal(run('activeViewer()'),initialViewer);
  assert.equal(calls.filter(c=>c.body.method==='atomlens/list-directory').length,0,'Ignore late location responses');
  run('closeViewer(activeViewer())');
  element('ssh-config').value='/tmp/ssh-config';
  await run('loadServers()');
  assert.equal(element('server-list').value,'','Opening the list must not preselect a host');
  assert.equal(calls.filter(c=>c.route==='connect'||c.route==='bootstrap').length,0);
  element('server-list').value='saved:first';element('server-list').onchange();await settle();
  assert.equal(element('ssh-python').value,'/env/a/python3');
  await run("serverAction('connect')");
  assert.match(element('connection-status').textContent,/hpc3/);
  assert.equal(element('server-status').textContent,'','Do not retain a connecting status after success');
  const connectionCalls=calls.filter(c=>c.route==='connect').length;
  element('server-list').value='saved:second';element('server-list').onchange();await settle();
  assert.equal(element('ssh-python').value,'/env/b/python3');
  assert.equal(calls.filter(c=>c.route==='connect').length,connectionCalls,'Selecting must not reconnect');
  assert.match(element('connection-status').textContent,/hpc3/,'Selection must not change the current connection label');
  await element('check').onclick();
  const report=()=>element('server-report').children.map(row=>row.children[1].textContent);
  assert.deepEqual(report(),['3.11 · Linux · x86_64','0.13.5']);
  assert.equal(calls.filter(c=>c.route==='integration').length,0,'Opening SSH cannot inspect plugins');
  assert.equal(Object.hasOwn(calls.find(c=>c.route==='connect').body.profile,'codex'),false);
  const countBefore=calls.filter(c=>['connect','disconnect','activate'].includes(c.route)).length;
  await run('window.atomLensShowPlugins()');
  assert.equal(calls.filter(c=>c.route==='integration').length,0);
  element('plugin-location').value='saved:second';element('plugin-location').onchange();
  await element('plugin-check').onclick();
  const plugins=()=>element('plugin-report').children.map(row=>row.children[1].textContent);
  assert.deepEqual(plugins(),['3.11 · Linux · x86_64','codex-cli 0.177.3','0.13.3 · 待同步']);
  assert.equal(element('plugin-report').children[1].children[1].children[0].textContent,'/opt/bin/codex');
  await element('plugin-install').onclick();
  const update=calls.filter(c=>c.route==='integration').at(-1).body;
  assert.equal(update.install,true);assert.equal(update.integration,'codex');
  assert.equal(update.profile.host,'hpc2');assert.equal(update.location,'ssh');
  assert.match(plugins()[2],/^0\.13\.5 · 已同步并验证/);
  element('plugin-antigravity').onclick();element('plugin-location').value='local';element('plugin-location').onchange();
  await element('plugin-install').onclick();
  const agy=calls.filter(c=>c.route==='integration').at(-1).body;
  assert.equal(agy.integration,'antigravity');assert.equal(agy.location,'local');assert.ok(!agy.profile);
  assert.match(plugins()[2],/启动验证通过/);
  assert.equal(calls.filter(c=>['connect','disconnect','activate'].includes(c.route)).length,countBefore);
  element('plugin-close').onclick();
  run("showServerReport({pythonVersion:'3.9.6',codexInstalled:null,codexCliStatus:'not-found'})");
  assert.deepEqual(report().slice(1),['首次连接时自动配置']);
  assert.equal(run("remotePluginStatus({codexInstalled:true,codexVersion:'0.13.5',codexManaged:false})"),'0.13.5 · 其他来源，未修改');
  assert.equal(run("remotePluginStatus({codexInstalled:true,codexVersion:'0.13.5',codexSynced:true,codexEnabled:false})"),'0.13.5 · 已同步 · 未启用');
  assert.match(run("remotePluginStatus({codexInstalled:true,codexVerified:true,codexLive:{reloaded:2}})"),/已重载 × 2/);
  assert.match(run("remotePluginStatus({codexInstalled:true,codexVerified:true,codexLive:{legacy:1,needsReconnect:true}})"),/请在 Codex 中重新连接/);
  run("renderSync({supported:true,running:false,targets:[{id:'local',name:'Local',status:'verified',plugin:true,live:{reloaded:2}},{id:'second',name:'hpc3',status:'failed',error:'SSH unavailable'}]})");
  assert.equal(element('sync-alert').hidden,false);
  assert.match(element('sync-results').children[0].children[1].textContent,/已重载 × 2/);
  assert.equal(element('sync-results').children[1].children.at(-1).textContent,'重试');
  run("renderSync({supported:true,running:false,targets:[{id:'second',name:'hpc3',status:'verified',plugin:true,live:{reloaded:1}}]})");
  assert.equal(element('sync-alert').hidden,true);
  failConnection=true;await run("serverAction('connect')");
  assert.match(element('connection-status').textContent,/hpc3/,'Failed connections keep the previous session');
  assert.match(element('server-status').textContent,/SSH unavailable/);
  failConnection=false;await run("serverAction('connect')");
  assert.match(element('connection-status').textContent,/hpc2/);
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
  assert.equal(run('state.host'),'hpc2','Cancelled native picker must leave the server active');
  await changeLocation('hpc3');
  assert.equal(run('activeViewer()'),remoteView,'Browsing another host also preserves the initial empty view');
  element('browser-close').onclick();
  await run("openPaths(['/hpc2/active.xyz'],'hpc2')");
  await context.window.atomLensOpenPaths(['/tmp/water.xyz']);
  const localView=run('activeViewer()');
  assert.equal(run('currentConnection().host'),'本地');
  assert.equal(run('viewers.size'),3,'Local plus both remote views stay alive');
  await changeLocation('hpc2');
  assert.equal(run('activeViewer()'),localView,'Opening a location never jumps to an existing tab');
  assert.equal(element('directory').value,'/hpc2');
  assert.equal(locationButton('hpc2').attributes['aria-pressed'],'true');
  assert.equal(element('desktop-host').value,'local');
  assert.equal(calls.filter(c=>c.route==='activate').length,0);
  run("selected.add('/hpc2/active.xyz');updateFileActions()");
  assert.equal(element('browser-open').disabled,false);
  await locationButton('hpc3').onclick();
  assert.equal(run('selected.size'),0,'Selections never leak between servers');
  assert.equal(element('browser-open').disabled,true);
  assert.equal(element('directory').value,'/home/hpc3');
  await run("listDirectory('/hpc3/other')");
  const resumeList=delayNext('rpc','hpc3');
  const delayedList=run("listDirectory('/hpc3/stale')");
  await locationButton('hpc2').onclick();
  resumeList();await delayedList;
  assert.equal(element('directory').value,'/hpc2','A late SSH response cannot replace another location');
  const resumeOpen=delayNext('rpc','hpc2');
  const delayedOpen=run("openBrowserPath('/hpc2/late.xyz')");
  await locationButton('hpc3').onclick();
  resumeOpen();await delayedOpen;
  assert.equal(element('directory').value,'/hpc3/other','Each host remembers its last browsed directory');
  assert.equal(element('browser-dialog').open,true);
  assert.equal(run('viewers.size'),3,'A late open from another server cannot create a tab');
  element('browser-close').onclick();
  clickTab(remoteView);
  assert.equal(run('activeViewer()'),remoteView,'Returning to a server preserves its iframe and frame/camera state');
  await element('new-tab').onclick();
  await settle();
  assert.equal(element('directory').value,'/hpc2','+ starts on the active tab, even after a queued close event');
  assert.equal(run('browserSession'),'hpc2');
  const resumeEditing=delayNext('rpc','hpc2');
  const slowDirectory=run("listDirectory('/hpc2/subfolder')");
  element('directory').value='/hpc2/copied-path.xyz';element('directory').oninput();
  resumeEditing();await slowDirectory;
  assert.equal(element('directory').value,'/hpc2/copied-path.xyz','Do not overwrite text entered during a slow SSH request');
  const localCalls=[];
  context.fakeNative=async(action,options)=>{localCalls.push([action,options.directory]);return {paths:[]};};
  run('const originalNative=native;native=fakeNative');
  await locationButton('local').onclick();
  assert.deepEqual(localCalls,[['openFiles','/home/local']]);
  assert.equal(element('browser-dialog').open,false);
  assert.equal(run('activeViewer()'),remoteView,'Cancelling the system picker keeps the remote structure');
  const resumeNative=delayNext('location','local');
  const slowNative=changeLocation('local');
  await changeLocation('hpc3');
  resumeNative();await slowNative;
  assert.equal(localCalls.length,1,'A superseded location request must not summon a late native panel');
  element('browser-close').onclick();
  run('native=originalNative');
  element('new-tab').getBoundingClientRect=()=>({left:93,bottom:34});
  element('open-location').offsetWidth=174;
  for(const action of ['oncontextmenu','onclick','onkeydown']){
    let prevented=false;
    element('new-tab')[action]({altKey:action==='onclick',key:'ArrowDown',preventDefault(){prevented=true;}});
    assert.equal(prevented,true);
    assert.equal(element('open-location').open,true);
    assert.equal(locationButton('hpc2','location-options').attributes['aria-current'],'true');
    await locationButton('hpc3','location-options').onclick();
    assert.equal(element('open-location').open,false);
    assert.equal(element('directory').value,'/hpc3/other');
    element('browser-close').onclick();
  }
  clickTab(localView);
  await message('atomlens/player-pin',{pinned:false});
  assert.equal(run('playerPinned'),true,'Hidden viewers cannot change the pin preference');
  await message('atomlens/language',{language:'zh-CN'});
  assert.equal(context.StructureI18n.language,'en','An inactive viewer cannot change the desktop language');
  await listeners.message({source:remoteView.frame.contentWindow,origin:context.location.origin,data:{jsonrpc:'2.0',id:99,method:'ping'}});
  assert.equal(calls.at(-1).body.session,'hpc2','An inactive iframe must still route to its own worker');
  await changeLocation('hpc3');
  await run("openBrowserPath('/hpc3/forbidden')");
  assert.equal(element('browser-status').textContent,'Permission denied');
  assert.equal(element('browser-dialog').open,true);
  assert.equal(run('activeViewer()'),localView,'A failed grant leaves the old file intact');
  const ambiguous=run("openBrowserPath('/hpc3/ambiguous')");
  await settle();
  const chooser=context.document.body.children.at(-1);
  assert.equal(chooser.className,'structure-choices');
  assert.equal(chooser.open,true);
  assert.equal(run('activeViewer()'),localView,'No viewer is allocated until the file is confirmed');
  chooser.close();await ambiguous;
  assert.equal(run('activeViewer()'),localView);
  assert.equal(run('structureTabs().length'),2);
  await changeLocation('hpc3');
  const chooseDump=run("openBrowserPath('/hpc3/ambiguous')");
  await settle();
  context.document.body.children.at(-1).children[2].children[1].onclick();
  await chooseDump;
  assert.equal(run('activeViewer().label'),'md.lammpstrj.gz');
  const picked=run('activeViewer().pendingOpen.params.structuredContent');
  assert.equal(picked.choices,undefined);
  assert.equal(picked.file.resourceUri,'opaque-grant');
  assert.equal(picked.file.companions[0].metadataText,'Masses','Choosing a compressed dump preserves the worker-provided companion');
  run('closeViewer(activeViewer())');
  clickTab(localView);
  await element('connect').onclick();await settle();
  assert.equal(run('activeViewer()'),localView,'Connecting while viewing a document retains that document');
  assert.equal(run('browserSession'),'hpc2','A connection opens the requested file browser');
  assert.equal(element('directory').value,'/hpc2/subfolder');
  await element('disconnect').onclick();
  assert.equal(run("[...viewers.values()].some(viewer=>viewer.session==='hpc2')"),false);
  assert.equal(element('browser-dialog').open,false);
  assert.equal(run("lastDirectories.has('hpc2')"),false);
  assert.equal(run('activeViewer()'),localView);
  assert.equal(run('state.host'),'本地');
  await changeLocation('hpc3');
  element('directory').value='/run/remote.xyz';element('go').onclick();await settle();
  assert.equal(run('activeViewer().label'),'remote.xyz');
  assert.equal(element('desktop-host').value,'hpc3');
  assert.equal(element('browser-dialog').open,false);
  element('server-list').value='codex:0';element('server-list').onchange();
  assert.equal(element('ssh-host').value,'me@lab');
  assert.equal(element('ssh-port').value,'2201');
  assert.equal(element('ssh-identity').value,'/tmp/my key');
  assert.equal(element('server-report').hidden,true);
  run('newProfile()');assert.equal(element('ssh-host').value,'');assert.equal(element('ssh-python').value,'');
  assert.equal(run('profile().python'),'python3');assert.equal(run('profile().identity'),'');
  element('server-name').value='第三台';element('ssh-host').value='user@third';await element('server-save').onclick();
  assert.equal(profiles.length,3);assert.match(element('connection-status').textContent,/hpc3/);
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
  await changeLocation('hpc3');
  element('browser-close').onclick();await settle();
  assert.deepEqual(Array.from(run('shown')),[after.id,remote.id],'Cancelling preserves both split panes');
  assert.equal(run('activeViewer()'),after);
  assert.equal(calls.filter(call=>call.route==='rpc'&&call.body.params?.arguments?.path==='/run/remote.xyz').at(-1).body.session,'hpc3');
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
  const nativeFiles=[];
  context.native=async(action,params)=>{
    nativeFiles.push({action,params});
    if(action==='structureBegin')return {handle:'unique'};
    if(action==='structureAppend')return {next:4};
    if(action==='structureFinish')return {path:'test.extxyz'};
    return {cancelled:true};
  };
  context.notifyNative=context.native;
  const owner=run('activeViewer()'),other=run('structureTabs()[0]');
  const begin={operation:'begin',name:'test.extxyz',size:4,id:80,action:'unexpected',path:'/not-a-target'};
  const append={operation:'append',handle:'unique',offset:0,data:'YWJjZA=='};
  const finish={operation:'finish',handle:'unique'};
  await assert.rejects(context.structureFile(other,begin));
  await assert.rejects(context.structureFile(owner,{...begin,name:'../unsafe.xyz'}));
  await context.structureFile(owner,begin);
  assert.deepEqual(Object.keys(nativeFiles[0].params).sort(),['name','size']);
  await assert.rejects(context.structureFile(owner,begin));
  context.focusViewer(other);
  await assert.rejects(context.structureFile(other,append));
  await assert.rejects(context.structureFile(other,finish));
  await context.structureFile(owner,append);
  await context.structureFile(owner,finish);
  assert.equal(owner.structureHandle,null);
  await context.structureFile(other,begin);
  context.closeViewer(other);
  assert.equal(nativeFiles.at(-1).action,'structureCancel');
  const closed=run('activeViewer()');
  const choosing=context.structureFile(closed,begin);
  context.closeViewer(closed);
  assert.ok((await choosing).cancelled);
  assert.equal(nativeFiles.at(-1).action,'structureCancel');
  console.log('Desktop: host switching, stale requests, directory choices, grouped files and cross-host split panes passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
