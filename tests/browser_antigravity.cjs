/* Offline host for the file grants and side pane notifications sent to MCP Apps. */
'use strict';
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..');
const file={name:'opaque sample.xyz',resourceUri:'antigravity-file://fixture/3b8d7c19'};
const source=fs.readFileSync(path.join(root,'examples/water.xyz'));
const calls=[
 ['initialize',{protocolVersion:'2025-11-25',capabilities:{extensions:{'com.google.antigravity/ui':{}}}}],
 ['tools/list',{}],
 ['resources/read',{uri:'ui://structure-viewer/editor.html'}],
 ['tools/call',{name:'open_structure',arguments:{file}}]
];
const input=calls.map(([method,params],id)=>JSON.stringify({jsonrpc:'2.0',method,params,id})).join('\n')+'\n';
const [,catalog,widget,result]=execFileSync('python3',['-B','plugin/server.py'],{
 cwd:root,input,encoding:'utf8',maxBuffer:16*1024*1024,env:{...process.env,ATOM_LENS_CLIENT:'antigravity'}
}).trim().split('\n').map(line=>JSON.parse(line).result);
assert.deepEqual(result.structuredContent.file,file);
assert(!catalog.tools.some(tool=>tool.name==='list_shared_structures'));
const html=widget.contents[0].text;

async function main(){
 const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
 try{
  const page=await browser.newPage();
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',route=>route.fulfill({contentType:'text/html',
   body:route.request().url().endsWith('/widget')?html:'<!doctype html><iframe width="900" height="580"></iframe>'}));
  for(const representation of ['text','blob','mismatch']){
   await page.goto('https://lens.test/');
   const part=representation==='blob'?{blob:source.toString('base64')}:{text:source.toString()};
   await page.evaluate(({result,part,bad})=>{
    const frame=document.querySelector('iframe'),file=result.structuredContent.file;
    window.reads=[];
    window.addEventListener('message',event=>{
     const message=event.data;
     if(event.source!==frame.contentWindow||message?.jsonrpc!=='2.0')return;
     const send=data=>event.source.postMessage({jsonrpc:'2.0',...data},location.origin);
     if(message.method==='ui/notifications/initialized'){
      send({method:'ui/notifications/tool-input',params:{arguments:{file}}});
      send({method:'ui/notifications/tool-result',params:result});
      return;
     }
     if(message.id==null)return;
     let response={};
     if(message.method==='ui/initialize')response={protocolVersion:'2026-01-26',
      hostInfo:{name:'Antigravity fixture',version:'1'},hostCapabilities:{},
      hostContext:{displayMode:'fullscreen',atomLensLanguage:'en'}};
     if(message.method==='resources/read'){
      window.reads.push(message.params.uri);
      response={contents:[{uri:bad?'antigravity-file://different':file.resourceUri,...part}]};
     }
     send({id:message.id,result:response});
    });
    frame.src='/widget';
   },{result,part,bad:representation==='mismatch'});
   await page.waitForFunction(()=>window.reads.length>0,null,{timeout:5000});
   const frame=page.frames().find(item=>item.url().endsWith('/widget'));
   if(representation==='mismatch'){
    await frame.waitForFunction(()=>!loading,null,{timeout:5000});
    assert.equal(await frame.evaluate(()=>!!doc),false);
   }else{
    await frame.waitForFunction(()=>doc?.count===2&&streamComplete,null,{timeout:8000});
    assert.equal(await frame.locator('#frame-number').getAttribute('max'),'2');
    assert.equal(await frame.evaluate(()=>document.body.classList.contains('has-structure')),true);
   }
   assert.deepEqual(await page.evaluate(()=>window.reads),[file.resourceUri]);
  }
  assert.deepEqual(errors,[]);
  console.log('Antigravity file grants, base64, text, duplicate notifications and mismatched URIs passed.');
 }finally{await browser.close();}
}
main().catch(error=>{console.error(error.stack?.slice(0,450));process.exitCode=1;});
