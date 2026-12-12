/* Optional end-to-end acceptance test. Needs Playwright and Chrome. No
 * listening port: Playwright serves the two test pages in process. */
'use strict';
const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path');
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const assert=require('node:assert/strict');
const root=process.cwd();
const out=path.join(root,'output/playwright/analysis');
const fixture=path.join(root,'examples/property-wave.extxyz');
const movies=process.env.ATOM_LENS_TEST_MOVIE==='1';
const server=spawn('python3',['plugin/server.py'],{cwd:root,stdio:['pipe','pipe','inherit']});
const jobs=new Map();
let id=0;
createInterface({input:server.stdout}).on('line',line=>{
  const data=JSON.parse(line),job=jobs.get(data.id);
  if(job){
    jobs.delete(data.id);clearTimeout(job.timer);
    if(data.error)job.reject(Error(data.error.message));else job.resolve(data.result);
  }
});
function rpc(method,params={}){
  const target=++id;
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(Error('Request timed out: '+method)),20000);
    jobs.set(target,{resolve,reject,timer});
    server.stdin.write(JSON.stringify({jsonrpc:'2.0',method,id:target,params})+'\n');
  });
}
const call=(name,args)=>rpc('tools/call',{name,arguments:args});
const html='<!doctype html><body style="margin:0"><iframe style="width:100%;height:100vh;display:block;border:0"></iframe></body>';
async function main(){
  fs.mkdirSync(out,{recursive:true});
  await rpc('initialize',{protocolVersion:'2025-11-25',capabilities:{},clientInfo:{name:'lens-test',version:'1'}});
  const tools=(await rpc('tools/list')).tools;
  const uri=tools.find(t=>t.name==='open_structure_path')._meta.ui.resourceUri;
  const widget=(await rpc('resources/read',{uri})).contents[0].text;
  assert(!widget.includes('/*__'));
  const open=await call('open_structure_path',{path:fixture,scene:{frame:11,orientation:'xy',panel:'map',
      scale:.60,cell:false,selection:{indices:[1,2,8]},mapping:{color:{field:'charge',min:-.5,max:.5},
        vector:{field:'forces'},size:{field:'local_order',small:.75,large:1.15},filter:{field:'layer',equals:'upper'}}}});
  const {session}=open.structuredContent;
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  const page=await browser.newPage({viewport:{width:1140,height:805}});
  const errors=[];
  page.on('pageerror',err=>{console.error('page error',err.stack?.slice(0,330));errors.push(err.message);});
  await page.route('**/*',route=>route.fulfill({contentType:'text/html',body:route.request().url().endsWith('/widget')?widget:html}));
  await page.exposeFunction('hostTool',async params=>{
    try{
      const reply=await rpc('tools/call',params);
      // Exercise the server save path in a dedicated test directory. Never
      // display an OS picker or write alongside source data in this test.
      if(params.name==='snapshot_context'){
        reply.structuredContent.nativePicker=false;
        reply.structuredContent.directory=out;
      }
      return reply;
    }
    catch(e){console.error('app error',params.name,e.message);throw e;}
  });
  await page.goto('https://atom-lens.test/');
  await page.evaluate(result=>{
    const iframe=document.querySelector('iframe');
    window.addEventListener('message',async e=>{
      const m=e.data;
      if(iframe.contentWindow!==e.source||m.jsonrpc!=='2.0')return;
      function post(data){e.source.postMessage({jsonrpc:'2.0',...data},location.origin);}
      if(m.method==='ui/notifications/initialized'){
        post({method:'ui/notifications/tool-result',params:result});return;
      }
      if(m.id===undefined)return;
      try{
        const response=m.method==='ui/initialize'?{protocolVersion:'2026-01-26',hostInfo:{name:'MCP test',version:'1'},
          hostCapabilities:{},hostContext:{displayMode:'fullscreen',atomLensLanguage:'en'}}:
          m.method==='tools/call'?await window.hostTool(m.params):{};
        post({id:m.id,result:response});
      }catch(e){post({id:m.id,error:{code:-32602,message:e.message}});}
    });
    iframe.src='/widget';
  },open);
  async function ack(tool,fail=false){
    const {ticket,status}=tool.structuredContent;
    assert.equal(status,'queued');
    for(let i=0;i<100;i++){
      const message=await call('get_structure_state',{session,ticket});
      const r=message.structuredContent;
      if(r.status==='applied'||r.status==='failed'){
        assert.equal(r.status,fail?'failed':'applied',r.error);
        console.log(r.status,r.state.frame,r.state.panel,r.state.visible,r.result?.kind||r.error||'');
        return message;
      }
      if(r.connection==='closed')throw Error(r.state.error||'Session closed');
      await page.waitForTimeout(125);
    }
    const state=(await call('get_structure_state',{session,ticket})).structuredContent;
    throw Error('No acknowledgement '+state.connection+' '+state.status);
  }
  const send=async(name,args,fail=false)=>ack(await call(name,{session,...args}),fail);
  const control=(scene,fail=false)=>send('control_structure',{scene},fail);
  const shot=async name=>{await page.waitForTimeout(270);await page.screenshot({path:path.join(out,name+'.png')});};
  try{
    const first=(await ack(open)).structuredContent;
    assert.equal(first.state.frame,11);assert.equal(first.state.visible,30);
    assert.equal(first.state.arrows.drawn,30);
    await shot('mcp-1');
    const image=await send('render_structure',{transparent:true,dpi:300,legend:true});
    const raw=Buffer.from(image.content.find(c=>c.type==='image').data,'base64');
    assert(raw.length>2000);assert.equal(raw.subarray(1,4).toString(),'PNG');
    assert.equal(raw.readUInt32BE(raw.indexOf('pHYs')+4),Math.round(300/.0254));
    assert.equal(image.structuredContent.result.legend,true);
    fs.writeFileSync(path.join(out,'mcp-viewport.png'),raw);
    const frame=page.frames().find(f=>f.url().endsWith('/widget'));
    if(movies){
      await control({exportDialog:'animation',exportSettings:{format:'mp4',edge:1920,legend:true,
        first:1,last:41,step:2,fps:20,freeze:true}});
      await frame.waitForFunction(()=>typeof animationHost!=='undefined'&&animationHost?.directory);
      assert.equal(await frame.inputValue('#animation-destination'),'server');
      assert.equal(await frame.inputValue('#animation-directory'),out);
      assert.equal(await frame.inputValue('#animation-edge'),'1920');
      assert(await frame.isChecked('#animation-legend'));
      await shot('mcp-movie-settings');
      await frame.click('#animation-save');
      await frame.waitForFunction(()=>!animationBusy&&$('animation-result').textContent,null,{timeout:120000});
      const outcome=await frame.textContent('#animation-result');
      assert(outcome.includes(out),outcome);
      console.log('MP4',path.basename(outcome));
      await frame.click('#animation-close');
      assert.equal(await frame.evaluate(()=>frameIndex),10);
    }
    const data=(await send('inspect_structure',{limit:2,fields:['charge','forces','local_order']})).structuredContent.result;
    assert.equal(data.name,path.basename(fixture));
    assert.equal(data.atoms.length,2);assert.equal(data.atoms[0].values[1].length,3);
    const direct=await call('analyze_structure',{path:fixture,selection:{indices:[1,2,8]},analysis:{kind:'geometry'}});
    const plot=(await send('analyze_structure',{analysis:{kind:'geometry'}})).structuredContent.result;
    assert.deepEqual(plot.values,direct.structuredContent.values);assert.equal(plot.frame,11);
    await shot('mcp-2');
    const counts=(await send('analyze_structure',{analysis:{kind:'property',field:'layer',category:'upper'}})).structuredContent.result;
    assert.deepEqual(counts.values,Array(41).fill(30));
    assert.equal(await frame.inputValue('#lab-count-value'),'upper');
    await frame.click('#lab-run');
    await frame.waitForFunction(()=>!analysis.workbench.busy&&analysis.workbench.result);
    assert.deepEqual(await frame.evaluate(()=>analysis.workbench.result.values),counts.values);
    const property={kind:'property',field:'energy',scope:'selected',filter:{field:'charge',min:0}};
    const intersection=(await send('analyze_structure',{analysis:property})).structuredContent.result;
    assert.equal(await frame.inputValue('#lab-scope'),'intersection');
    assert.equal(await frame.inputValue('#lab-filter'),'charge');
    await frame.click('#lab-run');
    await frame.waitForFunction(()=>!analysis.workbench.busy&&analysis.workbench.result);
    assert.deepEqual(await frame.evaluate(()=>analysis.workbench.result.values),intersection.values);
    await send('analyze_structure',{analysis:{kind:'rdf',rMax:3,bins:30,scope:'selected'}});
    assert(await frame.isChecked('#lab-selected-centers'));
    assert.equal(await frame.evaluate(()=>analysis.workbench.spec().scope),'selected');
    await shot('mcp-rdf');
    const ref=await control({frame:20,overlays:[{frame:1,mode:'rigid'},{path:fixture,mode:'translate'}],
      mapping:{vector:{field:'@displacement'}},trails:{first:1,last:41,step:2},panel:'compare'});
    assert.equal(ref.structuredContent.state.overlays.length,2);assert.equal(ref.structuredContent.state.trailAtoms.length,3);
    const slice=await control({section:{basis:'hkl',normal:[0,1,1],width:4},orientation:'section',panel:'slice',clearTrails:true,overlays:[]});
    assert(slice.structuredContent.state.visible<60&&slice.structuredContent.state.visible>0);
    const plane={basis:'hkl',normal:[0,1,1],width:4};
    const sliced=(await send('analyze_structure',{analysis:{kind:'section',section:plane}})).structuredContent.result;
    assert.equal(sliced.coordinateSpace,'display');
    assert.equal(sliced.total,slice.structuredContent.state.sectionCount);
    await shot('mcp-3');
    await control({mapping:{color:{field:'missing-column'}}},true);
    const reset=await control({clearSection:true,mapping:{},layout:'dual',pane:2,orientation:'yz',selection:{elements:['Cu']},panel:'closed'});
    assert.equal(reset.structuredContent.state.visible,60);
    await control({layout:'single',selection:{clear:true},coordination:{element:'Cu',cutoff:3.05,side:'all'},panel:'coordination'});
    const rms=await send('analyze_structure',{analysis:{kind:'rmsf',step:2}});
    assert.equal(rms.structuredContent.result.values.length,60);
    assert.equal(rms.structuredContent.state.chart.kind,'rmsf');
    assert.equal(await frame.locator('#metric-rmsf').getAttribute('aria-pressed'),'true');
    await shot('mcp-4');
    await control({panel:'closed',playback:{play:true,loop:true,speed:2,fps:10}});
    await page.waitForTimeout(425);
    const paused=(await control({playback:{play:false}})).structuredContent.state;
    assert.equal(paused.playback.play,false);
    await control({frame:1,layout:'single',panel:'map',coordination:{enabled:false},mapping:{color:{field:'charge'}}});
    await frame.click('#lab-reset');
    await page.waitForTimeout(900);
    const final=(await call('get_structure_state',{session})).structuredContent;
    assert(!final.state.mapping?.color);
    // Run the documented JSON examples against the same mounted scene.
    const guide=fs.readFileSync(path.join(root,'docs/mcp.md'),'utf8');
    const recipes=Array.from(guide.matchAll(/```json\n([\s\S]*?)\n```/g),m=>JSON.parse(m[1]));
    assert.equal(recipes.length,4);
    const atoms=(await call('inspect_structure',{...recipes[0],path:fixture})).structuredContent;
    assert.deepEqual(atoms.atoms.map(a=>String(a.id)),['31','33']);
    assert(Math.abs(atoms.atoms[0].values[0]+.427975)<1e-6);
    const charges=(await call('analyze_structure',{...recipes[1],path:fixture})).structuredContent;
    assert.equal(charges.samples,41);
    assert(charges.values.every(value=>Math.abs(value)<1e-6));
    const mapped=(await control(recipes[2].scene)).structuredContent;
    assert.equal(mapped.state.arrows.drawn,30);
    assert.equal(mapped.state.frame,9);
    const section=(await control(recipes[3].scene)).structuredContent;
    assert.equal(section.state.overlays[0].count,60);
    assert.equal(section.state.panel,'slice');
    assert(section.state.sectionCount>0&&section.state.sectionCount<60);
    const filtered=(await control({mapping:{filter:{field:'layer',equals:'upper'}}})).structuredContent.state;
    assert(filtered.visible>0&&filtered.visible<filtered.sectionCount);
    await frame.click('#lab-cross-select');
    assert.deepEqual(await frame.evaluate(()=>selection),await frame.evaluate(()=>views.visibleIndices));
    await frame.click('[data-lab="map"]');
    assert((await frame.innerText('#lab-select')).includes(String(filtered.visible)));
    await frame.evaluate(()=>analysis.app.select([]));
    await frame.click('#lab-select');
    assert.deepEqual(await frame.evaluate(()=>selection),await frame.evaluate(()=>views.visibleIndices));
    // Selections may change independently of the persistent path and
    // surface layers. Use real controls for edits and a mounted session
    // for verification, then compare to the standalone analysis worker.
    await control({frame:11,panel:'closed',selection:{indices:[31]},mapping:{},clearSection:true,overlays:[],
      wrap:true,cell:false,orientation:'xy',fit:true});
    await frame.click('#trail-selection');
    await frame.waitForFunction(()=>analysis.workbench.trail?.frames.length===41&&!analysis.workbench.busy);
    await frame.click('#clear-selection');
    await frame.click('#lab-path-focus');
    const pathScene=(await control({frame:20})).structuredContent.state;
    assert.deepEqual(pathScene.trailAtoms,[31]);assert.equal(pathScene.selectionCount,0);
    assert.equal(pathScene.trails.colorBy,'time');assert.equal(pathScene.trails.focus,true);
    assert.equal(pathScene.panel,'paths');assert.equal(pathScene.trails.siteElement,'Cu');
    await shot('mcp-paths');
    await frame.click('#lab-visits',{position:{x:2,y:5}});
    await frame.waitForFunction(()=>frameIndex===0);
    await frame.selectOption('#lab-path-mode','growing');
    await control({frame:15});
    assert.equal(await frame.evaluate(()=>analysis.workbench.data.trail[0].path.length),15);
    const track=(await send('analyze_structure',{selection:{indices:[31,32]},analysis:{
      kind:'trails',first:1,last:41,step:6,siteElement:'Cu'}})).structuredContent;
    assert.equal(track.result.frames.at(-1),41);assert.equal(track.state.trails.colorBy,'atom');
    assert.equal(track.result.sites[0].length,8);
    const shell={element:'Cu',probe:1.4,points:960,side:'top',periodic:true};
    const surfaceState=(await control({clearTrails:true,surface:{...shell,atoms:'none',opacity:.42},
      panel:'surface',orientation:'xy',fit:true})).structuredContent.state.surface;
    assert(surfaceState.area>0&&surfaceState.triangles>0);
    const opacity=await frame.evaluate(()=>{
      const gl=views.panes[views.active].viewer.getRenderer().getContext();
      const pixel=new Uint8Array(4);
      gl.readPixels(Math.floor(gl.drawingBufferWidth/2),gl.drawingBufferHeight-1-Math.floor(gl.drawingBufferHeight/2),1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel);
      return Array.from(pixel);
    });
    assert(Math.abs(opacity[3]/255-.42)<.015&&opacity[1]>opacity[0]*2,'Incorrect surface alpha '+opacity);
    // Compare actual PNG pixels with the interactive framebuffer. A
    // transparent white WebGL clear used to erase the free-standing shell.
    for(const transparent of [true,false]){
      const snapshot=await send('render_structure',{transparent,crop:false,dpi:96});
      const png=snapshot.content.find(c=>c.type==='image')?.data;
      assert(png?.length>1000);
      const pixel=await frame.evaluate(async source=>{
        const image=new Image();
        image.src='data:image/png;base64,'+source;await image.decode();
        const ctx=document.createElement('canvas').getContext('2d');
        ctx.drawImage(image,-Math.floor(image.width/2),-Math.floor(image.height/2));
        return Array.from(ctx.getImageData(0,0,1,1).data);
      },png);
      const expected=opacity.slice(0,3).map(x=>transparent?x*255/opacity[3]:x+255-opacity[3]);
      expected.push(transparent?opacity[3]:255);
      assert(pixel.every((n,k)=>Math.abs(n-expected[k])<6),'PNG '+pixel+' vs '+expected);
    }
    const numeric=(await call('analyze_structure',{path:fixture,frame:15,analysis:{kind:'sasa',...shell}})).structuredContent;
    assert.equal(numeric.area,surfaceState.area);
    await frame.selectOption('#lab-surface-atoms','target');
    await frame.click('#lab-surface-pick');
    assert.equal(await frame.evaluate(()=>selection.length),surfaceState.exposed);
    await shot('mcp-sasa');
    await frame.click('#lab-surface-plot');
    await frame.waitForFunction(()=>analysis.workbench.result?.kind==='sasaSeries');
    assert.equal(await frame.evaluate(()=>analysis.workbench.result.values[14]),numeric.area);
    const areaPlot=await send('analyze_structure',{analysis:{kind:'sasaSeries',...shell,first:1,last:29,step:7}});
    assert.equal(areaPlot.structuredContent.result.values[2],numeric.area);
    assert.equal(areaPlot.structuredContent.state.chart.kind,'sasaSeries');
    const cleared=(await control({clearSurface:true,selection:{clear:true},panel:'closed'})).structuredContent.state;
    assert.equal(cleared.surface,null);assert.equal(cleared.visible,60);
    await control({panel:'surface',surface:{element:'Cu'}});
    await frame.selectOption('#lab-surface-scope','selected');
    assert.equal(await frame.innerText('#lab-area'),'—','Invalid scope must clear the previous area');
    assert.equal(await frame.evaluate(()=>analysis.workbench.surface),null);
    assert(await frame.isDisabled('#lab-surface-csv'));
    assert.deepEqual(errors,[]);
    console.log('MCP browser protocol, headless parity, interactive commands and preview passed.');
  }catch(e){await shot('mcp-failure');throw e;}
  finally{await browser.close();}
}
main().catch(e=>{console.error(e.stack?.slice(0,560));process.exitCode=1;}).finally(()=>{
  for(const job of jobs.values())clearTimeout(job.timer);server.stdin.end();
});
