/* Real widget and MCP tools, two private browser profiles and two isolated
 * SSH-stdio-compatible test receivers. No public ports or real user dialogs. */
'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {createHash,randomBytes}=require('node:crypto');
const {once}=require('node:events');
const {createInterface}=require('node:readline');
const {spawn}=require('node:child_process');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');

function rpcClient(server){
  let sequence=0;
  const calls=new Map();
  createInterface({input:server.stdout}).on('line',line=>{
    const message=JSON.parse(line),job=calls.get(message.id);
    if(!job)return;
    calls.delete(message.id);clearTimeout(job.timer);
    if(message.error)job.reject(Error(message.error.message));else job.resolve(message.result);
  });
  return (method,params={})=>new Promise((resolve,reject)=>{
    const id=++sequence;
    const timer=setTimeout(()=>{calls.delete(id);reject(Error('RPC timeout '+method));},30000);
    calls.set(id,{resolve,reject,timer});
    server.stdin.write(JSON.stringify({jsonrpc:'2.0',method,params,id})+'\n');
  });
}

async function close(child){
  if(child.exitCode!==null||child.signalCode!==null)return;
  const done=once(child,'exit');
  child.stdin.end();
  const timer=setTimeout(()=>child.kill(),8000);
  try{await done;}finally{clearTimeout(timer);}
}

async function startMac(launch,model){
  const code=randomBytes(16).toString('hex'),receiver=randomBytes(32).toString('hex');
  const pairHash=createHash('sha256').update('atom-lens-v2:'+code).digest('hex');
  const child=launch('receiver');
  const lines=createInterface({input:child.stdout});
  const packets=[],failures=[];
  const send=value=>child.stdin.write(JSON.stringify(value)+'\n');
  const init=once(lines,'line');
  send({protocol:2,model,receiver,pairHash});
  const timer=setTimeout(()=>child.kill(),20000);
  let ready;
  try{
    const [line]=await Promise.race([init,once(child,'exit').then(()=>{throw Error('No receiver handshake');})]);
    ready=JSON.parse(line);
    assert.equal(ready.kind,'ready');assert.equal(ready.receiver,receiver);
  }finally{clearTimeout(timer);}
  lines.on('line',line=>{
    const p=JSON.parse(line);
    try{
      assert.equal(p.receiver,receiver);assert.equal(p.session,ready.session);
      assert.equal(p.kind,'snapshot');
      const bytes=Buffer.from(p.data,'base64');
      assert(bytes.length>80);
      assert.equal(p.name.endsWith('.gif')?bytes.toString('ascii',0,4):bytes.toString('ascii',1,4),
                   p.name.endsWith('.gif')?'GIF8':'PNG');
      packets.push(p.name);
    }catch(error){failures.push(error);}
    send({id:p.id,receiver,session:p.session,status:p.name.startsWith('cancel')?'cancelled':'saved'});
  });
  return {code,receiver,packets,failures,child};
}

async function makeWindow(browser,widget,rpc,fixture,macs,options={}){
  const page=await browser.newPage({viewport:{width:990,height:780},colorScheme:options.en?'dark':'light'});
  page.setDefaultTimeout(15000);
  const errors=[],downloads=[],calls=[];
  page.on('pageerror',e=>{errors.push(e.message);console.error('Widget exception',e.message.slice(0,170));});
  const wrapper='<!DOCTYPE html><style>body{margin:0}iframe{border:0;display:block;width:100%;height:100vh}</style><iframe></iframe>';
  await page.route('**/*',route=>route.fulfill({contentType:'text/html',body:route.request().url().endsWith('/view')?widget:wrapper}));
  await page.exposeFunction('appCall',async(method,params)=>{
    assert(!macs.some(m=>JSON.stringify(params).includes(m.code)),'Code must never leave the widget');
    if(method==='ui/download-file'){
      const file=params.contents[0].resource;
      assert(file.uri.startsWith('file:///')&&file.mimeType==='image/png');
      assert.equal(Buffer.from(file.blob,'base64').toString('ascii',1,4),'PNG');
      downloads.push(file.uri);
      return {isError:options.decline===true};
    }
    if(method!=='tools/call')return {};
    const args=params.arguments||{};
    if(params.name==='structure_media_export'&&args.action==='save')calls.push(args);
    const reply=await rpc(method,params);
    if(options.legacy&&params.name==='snapshot_context')delete reply.structuredContent.receivers;
    return reply;
  });
  async function reload(){
    const open=await rpc('tools/call',{name:'open_structure_path',arguments:{path:fixture}});
    await page.goto('https://atom-lens.test/');
    await page.evaluate(({open,options})=>{
      const iframe=document.querySelector('iframe');
      window.addEventListener('message',async e=>{
        const m=e.data;
        if(e.source!==iframe.contentWindow||m.jsonrpc!=='2.0')return;
        const reply=result=>e.source.postMessage({jsonrpc:'2.0',...result},location.origin);
        if(m.method==='ui/notifications/initialized'){
          reply({method:'ui/notifications/tool-result',params:open});return;
        }
        if(m.id===undefined)return;
        try{
          const result=m.method==='ui/initialize'?{protocolVersion:'2026-01-26',
            hostCapabilities:options.download?{downloadFile:{}}:{},
            hostContext:{displayMode:'fullscreen',atomLensLanguage:options.en?'en':'zh-CN'}}:await window.appCall(m.method,m.params);
          reply({id:m.id,result});
        }catch(error){reply({id:m.id,error:{code:-32602,message:error.message}});}
      });
      iframe.src='/view';
    },{open,options});
    await page.frameLocator('iframe').locator('#filename').filter({hasText:'water.xyz'}).waitFor({state:'attached'});
    const frame=page.frame({url:'https://atom-lens.test/view'});
    await frame.waitForFunction(()=>typeof doc!=='undefined'&&doc?.count>=2&&views?.scene);
    return frame;
  }
  return {page,errors,downloads,calls,reload};
}

async function openExport(frame,kind='snapshot'){
  await frame.click('#export-menu > summary');
  await frame.click(kind==='snapshot'?'#snapshot':'#animation-export');
  await frame.locator('#'+kind+'-mac-tools').waitFor({state:'attached'});
  if(kind==='snapshot'){
    await frame.selectOption('#snapshot-dpi','96');
    await frame.waitForFunction(()=>!!snapshotData);
  }else{
    await frame.selectOption('#animation-format','gif');
  }
  assert.equal(await frame.inputValue('#'+kind+'-destination'),'local');
}

async function pair(frame,mac){
  assert(await frame.isDisabled('#snapshot-save'));
  await frame.fill('#snapshot-mac-tools input',mac.code);
  await frame.click('#snapshot-mac-tools .mac-link');
  await frame.waitForFunction(()=>!$('snapshot-save').disabled);
  assert.equal(await frame.inputValue('#snapshot-mac-tools input'),'');
  assert.equal(await frame.evaluate(()=>SaveTargets.selected('snapshot').receiver),mac.receiver);
}

async function save(frame,name,kind='snapshot'){
  await frame.fill('#'+kind+'-name',name);
  await frame.click('#'+kind+'-save');
  await frame.waitForFunction(prefix=>!$(prefix+'-close').disabled&&
    !$(prefix+'-fields')?.disabled&&$(prefix+'-result').textContent&&
    (prefix==='snapshot'?!snapshotSaving:!animationBusy),kind,{timeout:60000});
  const result=await frame.textContent('#'+kind+'-result');
  await frame.click('#'+kind+'-close');
  return result;
}

async function run(launch,fixture){
  const server=launch('server'),rpc=rpcClient(server);
  const macs=[],clients=[];
  let browser;
  try{
    await rpc('initialize',{protocolVersion:'2025-11-25',capabilities:{},clientInfo:{name:'lens-save',version:'1'}});
    const uri=(await rpc('resources/list')).resources[0].uri;
    const widget=(await rpc('resources/read',{uri})).contents[0].text;
    assert.equal(widget.split('const SaveTargets =').length,2);
    const mini=await startMac(launch,'Mac mini');macs.push(mini);
    const air=await startMac(launch,'MacBook Air');macs.push(air);
    browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
    const make=async options=>{
      const client=await makeWindow(browser,widget,rpc,fixture,macs,options);
      clients.push(client);return client;
    };
    const first=await make(),second=await make();
    let left=await first.reload(),right=await second.reload();
    await openExport(left);await openExport(right);
    await left.locator('#snapshot-dialog').screenshot({path:'output/playwright/save-routing/first-use.png'});
    await left.fill('#snapshot-mac-tools input','0'.repeat(32));
    await left.click('.mac-link');
    await left.waitForFunction(()=>$('snapshot-result').textContent.includes('不匹配'));
    assert(await left.isDisabled('#snapshot-save'));
    await pair(left,mini);await pair(right,air);
    console.log('Two private browser profiles paired with different Macs.');
    assert.match(await save(left,'mini'),/已保存到 Mac mini/);
    assert.match(await save(right,'air'),/已保存到 MacBook Air/);
    assert.deepEqual(mini.packets,['mini.png']);assert.deepEqual(air.packets,['air.png']);
    await openExport(left);
    await left.selectOption('#snapshot-destination',air.receiver);
    await left.locator('#snapshot-dialog').screenshot({path:'output/playwright/save-routing/other-mac.png'});
    assert.match(await save(left,'once'),/已保存到 MacBook Air/);
    await openExport(right);
    await right.selectOption('#snapshot-destination',mini.receiver);
    assert.match(await save(right,'return'),/已保存到 Mac mini/);
    left=await first.reload();
    await openExport(left);
    assert.match(await save(left,'cancel-mini'),/已取消保存/);
    await openExport(left,'animation');
    assert.match(await save(left,'mini-movie','animation'),/已保存到 Mac mini/);
    assert.deepEqual(mini.packets,['mini.png','return.png','cancel-mini.png','mini-movie.gif']);
    assert.deepEqual(air.packets,['air.png','once.png']);
    console.log('Actual PNG and GIF rendered. Local defaults, explicit cross-Mac export, reload and cancellation passed.');
    await openExport(right);
    await close(mini.child);
    await right.selectOption('#snapshot-destination',mini.receiver);
    assert.match(await save(right,'offline'),/离线|重连/);
    await openExport(left);
    assert(await left.isDisabled('#snapshot-save'));
    assert.equal(await left.inputValue('#snapshot-destination'),'local');
    assert.equal(first.calls.length,4);
    assert.equal(second.calls.length,3);
    assert.equal(air.packets.length,2);
    await first.page.close();await second.page.close();
    console.log('Offline before submit and offline on open both stopped. No silent failover.');
    const direct=await make({download:true,decline:true});
    const directFrame=await direct.reload();
    await openExport(directFrame);
    assert.match(await save(directFrame,'decline'),/取消或被拒绝/);
    assert.deepEqual(direct.downloads,['file:///decline.png']);assert.deepEqual(direct.calls,[]);
    await direct.page.close();
    const english=await make({download:true,en:true});
    const en=await english.reload();
    await openExport(en);
    await en.locator('#snapshot-dialog').screenshot({path:'output/playwright/save-routing/host-download.png'});
    assert.match(await en.textContent('#snapshot-destination option[value=local]'),/This Mac/);
    assert.match(await save(en,'local-download'),/Sent to the local download/);
    assert.deepEqual(english.downloads,['file:///local-download.png']);assert.deepEqual(english.calls,[]);
    await english.page.close();
    const legacy=await make({legacy:true});
    const old=await legacy.reload();
    await openExport(old);
    assert(await old.isDisabled('#snapshot-save'));
    assert.match(await old.textContent('.mac-hint'),/旧版/);
    assert.deepEqual(legacy.calls,[]);
    for(const c of clients)assert.deepEqual(c.errors,[]);
    for(const mac of macs)assert.deepEqual(mac.failures,[]);
    console.log('English host download, declined download without fallback and safe legacy detection passed.');
  }finally{
    if(browser)await browser.close();
    for(const mac of macs)await close(mac.child);
    await close(server);
  }
}

async function local(){
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'lens-isolated-'));
  const env={...process.env,HOME:home,CODEX_HOME:path.join(home,'.codex')};
  const launch=kind=>{
    const source='import sys;sys.path.insert(0,"plugin");'+(kind==='server'?
      'import snapshot,types;snapshot.platform=types.SimpleNamespace(system=lambda:"Linux");import server;server.main()':
      'import snapshot_queue;snapshot_queue.poll_interval=0.1;snapshot_queue.watch()');
    return spawn('python3',['-I','-B','-u','-c',source],{env,stdio:['pipe','pipe','inherit']});
  };
  try{await run(launch,path.resolve('examples/water.xyz'));}
  finally{fs.rmSync(home,{recursive:true,force:true});}
}
module.exports=run;
if(require.main===module)local().catch(error=>{console.error(error.stack?.slice(0,920));process.exitCode=1;});
