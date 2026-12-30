/* Optional end-to-end acceptance test. Needs Playwright and Chrome. No
 * listening port: Playwright serves the two test pages in process. */
'use strict';
const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path');
const {execFileSync,spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const assert=require('node:assert/strict');
const root=process.cwd();
const out=path.join(root,'output/playwright/analysis');
const fixture=path.join(root,'examples/property-wave.extxyz');
const movies=process.env.ATOM_LENS_TEST_MOVIE==='1';
// In the optional movie suite, check the file on disk independently of the encoder.
function verifyMovie(summary,outcome){
  const filename=path.join(out,path.basename(outcome));
  const [stream]=JSON.parse(execFileSync('ffprobe',['-v','error','-select_streams','v:0','-show_entries',
    'stream=nb_frames,avg_frame_rate,duration','-of','json',filename],{encoding:'utf8'})).streams;
  const [a,b]=stream.avg_frame_rate.split('/').map(Number);
  const match=summary.match(/^(\d+) frames · ([\d.]+) fps · ([\d.]+) s$/);
  assert(match,summary);
  assert.equal(Number(match[1]),Number(stream.nb_frames));
  assert.equal(Number(match[2]),Number((a/b).toPrecision(4)));
  assert(Math.abs(Number(match[3])-Number(stream.duration))<=.0051,summary);
}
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
// The fixture has 60 source atoms. Mapping leaves only its 30 upper atoms.
// Exercise both control paths and sample the exported pixels of all images.
async function verifyRepeats(page,frame,control,send){
  await frame.evaluate(()=>{globalThis.initialModel=views.panes[views.active].viewer.getModel();});
  const {state}= (await control({repeat:[2,2,1]})).structuredContent;
  assert.deepEqual(state.repeat,[2,2,1]);
  assert.equal(state.atomCount,60);
  assert.equal(state.visible,30);
  assert.equal(state.visibleImages,120);
  assert.deepEqual(state.selection,[1,2,8]);
  assert.equal(state.arrows.drawn,30);
  const points=await frame.evaluate(()=>{
    const {viewer,canvas}=views.panes[views.active],rect=canvas.getBoundingClientRect();
    if(initialModel!==viewer.getModel())throw Error('Repeat rebuilt the model');
    delete globalThis.initialModel;
    const atomIndex=views.visibleIndices[14],atom=views.scene.frame.atoms[atomIndex];
    return Array.from({length:4},(_,i)=>{
      const [dx,dy,dz]=StructureRepeat.offset(views.images,i);
      const {x,y}=viewer.modelToScreen({x:atom.x+dx,y:atom.y+dy,z:atom.z+dz});
      return {x,y,u:(x-rect.left)/rect.width,v:(y-rect.top)/rect.height,atomIndex};
    });
  });
  const result=await send('render_structure',{transparent:true,crop:false,dpi:96});
  const data=result.content.find(item=>item.type==='image').data;
  const pixels=await frame.evaluate(async ({points,data})=>{
    const image=new Image();image.src='data:image/png;base64,'+data;await image.decode();
    const canvas=document.createElement('canvas');
    canvas.width=image.width;canvas.height=image.height;
    const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);
    return points.map(p=>ctx.getImageData(p.u*image.width,p.v*image.height,1,1).data[3]);
  },{points,data});
  assert(pixels.every(alpha=>alpha>220),'A repeated atom is missing from the PNG: '+pixels);
  // Click the last copy, then box-select it again to undo the toggle.
  const {x,y,atomIndex}=points[3];
  await page.keyboard.down('Shift');
  try{
    await page.mouse.click(x,y);
    assert.deepEqual(await frame.evaluate(()=>selection),[0,1,7,atomIndex]);
    await page.mouse.move(x-5,y-5);await page.mouse.down();
    await page.mouse.move(x+5,y+5,{steps:3});await page.mouse.up();
    assert.deepEqual(await frame.evaluate(()=>selection),[0,1,7]);
  }finally{await page.keyboard.up('Shift');}
  await frame.click('#view-menu>summary');
  assert.equal(await frame.textContent('#repeat-summary'),'2 × 2 × 1');
  await frame.click('#cell-repeat>summary');
  await frame.waitForFunction(()=>$('repeat-summary').textContent==='120 atoms shown');
  assert.equal(await frame.inputValue('#repeat-x'),'2');
  await frame.fill('#repeat-z','2');
  await frame.press('#repeat-z','Enter');
  assert.equal(await frame.evaluate(()=>views.images.total),8);
  await frame.click('[data-repeat="111"]');
  assert.equal(await frame.evaluate(()=>views.images),null);
  await frame.click('[data-repeat="221"]');
  await frame.click('#view-menu>summary');
  assert.equal(await frame.evaluate(()=>views.images.total),4);

  // One complete frame submission when the camera is unchanged and there
  // are no labels or visible selection markers. Avoid blank intermediate passes.
  const passes=await frame.evaluate(()=>{
    const renderer=views.panes[views.active].viewer.getRenderer();
    const submit=renderer.render;
    let calls=0;
    try{
      renderer.render=function(...args){calls++;return submit.apply(this,args);};
      views.renderScene(views.scene,selection);
      return calls;
    }finally{renderer.render=submit;}
  });
  assert.equal(passes,1);
}
async function verifyWorkbench(page,frame){
  await frame.click('#inspector-close');
  await frame.click('#analysis-menu>summary');
  assert(await frame.isVisible('#analysis-menu [data-analysis=metrics] svg'));
  assert(await frame.isHidden('#analysis-menu [data-analysis=sequence]'));
  assert(await frame.isHidden('#analysis-menu [data-analysis=volume]'));
  await frame.click('#analysis-menu [data-analysis=workbench]');
  assert(await frame.isHidden('#analysis-card'));
  const toolbar=frame.locator('#lab-nav');
  await toolbar.locator('[data-lab="map"]').focus();
  await page.keyboard.press('ArrowDown');
  assert.equal(await frame.evaluate(()=>document.activeElement.dataset.lab),'plot');
  assert(await frame.isVisible('#lab-plot'));
  await page.keyboard.press('End');
  assert(await frame.isVisible('#lab-slice'));
  await page.keyboard.press('ArrowRight');
  assert(await frame.isVisible('#lab-map'));
  assert.equal(await toolbar.locator('[aria-pressed=true]').count(),1);
  assert.equal(await toolbar.locator('[tabindex="0"]').count(),1);
  // Keyboard brushing uses the same exact sample bounds as a pointer drag.
  const hist=frame.locator('#lab-hist');
  await frame.selectOption('#lab-distribution','charge');
  await hist.press('Home');await hist.press('Shift+ArrowRight');
  assert(await frame.isVisible('#lab-bin-preview'));
  const [a,b]=await frame.evaluate(()=>analysis.workbench.bins.filter(bin=>bin.count));
  await hist.press('Enter');
  assert.equal(await frame.inputValue('#lab-filter'),'charge');
  assert.equal(Number(await frame.inputValue('#lab-min')),a.min);
  assert.equal(Number(await frame.inputValue('#lab-max')),b.max);
  assert.equal(await frame.evaluate(()=>views.visibleIndices.length),a.count+b.count);
  assert(await frame.isVisible('#lab-select svg'));
  await hist.press('Escape');
  assert.equal(await frame.inputValue('#lab-filter'),'');
  assert.equal(await frame.evaluate(()=>views.visibleIndices.length),60);
  assert(await frame.isHidden('#lab-select svg'));
  await frame.selectOption('#lab-distribution','layer');
  await hist.press('End');await hist.press('Enter');
  assert.equal(await frame.inputValue('#lab-filter'),'layer');
  assert.equal(await frame.evaluate(()=>views.visibleIndices.length),30);
  await hist.press('Escape');
  await frame.selectOption('#lab-distribution','charge');
  const box=await hist.boundingBox();
  await page.mouse.move(box.x+3,box.y+15);await page.mouse.down();
  await page.mouse.move(box.x+box.width*.42,box.y+15,{steps:4});await page.mouse.up();
  assert.equal(await frame.inputValue('#lab-filter'),'charge');
  await hist.dblclick();
  assert.equal(await frame.inputValue('#lab-filter'),'');
  assert(await frame.isVisible('#lab-nav'));
  assert.equal(await frame.evaluate(()=>frameIndex),0);
}
async function checkIncompleteFrame(frame,shot) {
  const first='1\nlabel="设置"\nCu 1 2 3\n';
  const upload=text=>frame.setInputFiles('#file-picker',{name:'test.extxyz',mimeType:'text/plain',buffer:Buffer.from(text)});
  await upload(first+'1\nProperties=species:S:1:pos:R:3:forces:R:3\nCu 1 2 3 4 5 1e-');
  await frame.waitForFunction(()=>!loading && (doc?.complete && doc.source.incompleteTail || !$('status').hidden));
  assert.equal(await frame.textContent('#status'),'');
  assert.equal(await frame.evaluate(()=>doc.count),1);
  assert(await frame.isDisabled('#wrap'));
  assert(!await frame.isChecked('#wrap'));
  await frame.evaluate(()=>player.show());
  assert(await frame.isHidden('#trajectory-tools'));
  await frame.click('#tail-indicator',{timeout:5000});
  assert(await frame.isVisible('#trajectory-warning'));
  assert.match(await frame.textContent('#trajectory-warning'),/last frame is incomplete/i);
  assert.equal(await frame.inputValue('#source'),first);
  await frame.evaluate(()=>showImportNote('自动识别：XYZ · 配套：设置'));
  assert.equal(await frame.textContent('#import-note'),'Detected XYZ · Companions: 设置');
  await frame.evaluate(()=>StructureI18n.setLanguage('zh-CN'));
  assert.equal(await frame.textContent('#import-note'),'自动识别：XYZ · 配套：设置');
  assert.match(await frame.textContent('#trajectory-warning'),/末帧/);
  await frame.evaluate(()=>StructureI18n.setLanguage('en'));
  assert.equal(await frame.textContent('#import-note'),'Detected XYZ · Companions: 设置');
  await shot('mcp-incomplete');
  assert.equal(await frame.evaluate(()=>analysis.workbench.warning),'');
  assert(await frame.isHidden('#lab-message'));
  await frame.click('#source-close');
  assert(await frame.isHidden('#source-panel'));
  await upload(first+first);
  await frame.waitForFunction(()=>doc?.complete && doc.count===2);
  assert(await frame.isHidden('#tail-indicator'));
  assert(await frame.isHidden('#trajectory-warning'));
  assert.equal(await frame.getAttribute('#frame-total','title'),'');
  assert.equal(await frame.evaluate(()=>analysis.workbench.warning),'');
}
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
  let {session}=open.structuredContent;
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
    await verifyRepeats(page,frame,control,send);
    if(movies){
      await control({exportDialog:'animation',exportSettings:{format:'mp4',edge:1920,legend:true,
        first:1,last:41,step:2,fps:20,freeze:true}});
      await frame.waitForFunction(()=>typeof animationHost!=='undefined'&&animationHost?.directory);
      assert.equal(await frame.inputValue('#animation-destination'),'local');
      await frame.selectOption('#animation-destination','server');
      assert.equal(await frame.inputValue('#animation-directory'),out);
      assert.equal(await frame.inputValue('#animation-edge'),'1920');
      assert(await frame.isChecked('#animation-legend'));
      const summary=await frame.textContent('#animation-summary');
      assert.equal(summary,'21 frames · 10 fps · 2.1 s');
      await shot('mcp-movie-settings');
      await frame.click('#animation-save');
      await frame.waitForFunction(()=>!animationBusy&&$('animation-result').textContent,null,{timeout:120000});
      const outcome=await frame.textContent('#animation-result');
      assert(outcome.includes(out),outcome);
      verifyMovie(summary,outcome);
      console.log('MP4',path.basename(outcome));
      await frame.click('#animation-close');
      assert.equal(await frame.evaluate(()=>frameIndex),10);
    }
    await control({repeat:[1,1,1]});
    const data=(await send('inspect_structure',{limit:2,fields:['charge','forces','local_order']})).structuredContent.result;
    assert.equal(data.name,path.basename(fixture));
    assert.equal(data.totalFrames,41);assert(data.indexComplete);
    assert.equal(data.atoms.length,2);assert.equal(data.atoms[0].values[1].length,3);
    const direct=await call('analyze_structure',{path:fixture,selection:{indices:[1,2,8]},analysis:{kind:'geometry'}});
    const plot=(await send('analyze_structure',{analysis:{kind:'geometry'}})).structuredContent.result;
    assert.deepEqual(plot.values,direct.structuredContent.values);assert.equal(plot.frame,11);
    // A cached trace must pick up a new palette without changing its samples.
    const recolored=await frame.evaluate(async()=>{
      const original=chemistryTheme.read(),chart=$('lab-curve');
      const csv=()=>StructureSeries.csv(analysis.workbench.result);
      const before=chart.toDataURL(),samples=csv();
      try{
        chemistryTheme.apply({...original,uiPalette:original.uiPalette==='jade'?'rose':'jade'});
        await new Promise(requestAnimationFrame);
        return {changed:chart.toDataURL()!==before,sameData:csv()===samples};
      }finally{chemistryTheme.apply(original);}
    });
    assert.deepEqual(recolored,{changed:true,sameData:true});
    const pair={kind:'geometry',pairs:[[1,2]],first:1,last:41,step:10};
    const short=(await send('analyze_structure',{analysis:pair,show:false})).structuredContent.result;
    assert.deepEqual(short.frames,[1,11,21,31,41]);
    assert(Math.abs(short.values[2]-2.6045680798)<1e-8);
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
    await verifyWorkbench(page,frame);
    await frame.click('#lab-reset');
    await page.waitForTimeout(900);
    const final=(await call('get_structure_state',{session})).structuredContent;
    assert(!final.state.mapping?.color);
    // Run the documented JSON examples against the same mounted scene.
    const guide=fs.readFileSync(path.join(root,'docs/mcp.md'),'utf8');
    const recipes=Array.from(guide.matchAll(/```json\n([\s\S]*?)\n```/g),m=>JSON.parse(m[1]));
    assert.equal(recipes.length,5);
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
    assert.equal(await frame.getAttribute('#lab-path-obj use','href'),'#i-copy');
    assert.equal(await frame.getAttribute('#lab-path-csv use','href'),'#i-copy');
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

    // A real path query and a mounted session must agree on time, identities,
    // persistence and onset. Seeking the event must keep the selection alive.
    const sitePath=path.resolve('examples/path-sites.extxyz');
    const eventSpec={kind:'coordinationEvents',neighbor:'Cu',cutoff:2.5,minFrames:2};
    const eventCenters={indices:[37]};
    const directEvents=await call('analyze_structure',{path:sitePath,selection:eventCenters,analysis:eventSpec});
    assert(!directEvents.isError,directEvents.content?.[0].text);
    assert.deepEqual(directEvents.structuredContent.events.map(e=>[e.frame,e.time]),[[17,160],[22,210],[35,340],[41,400]]);
    const sites=await call('open_structure_path',{path:sitePath,scene:{orientation:'xz',selection:eventCenters}});
    session=sites.structuredContent.session;
    await page.evaluate(params=>document.querySelector('iframe').contentWindow.postMessage(
      {jsonrpc:'2.0',method:'ui/notifications/tool-result',params},location.origin),sites);
    await ack(sites);
    const eventView=(await send('analyze_structure',{analysis:eventSpec})).structuredContent;
    assert.deepEqual(eventView.result.events,directEvents.structuredContent.events);
    assert.equal(await frame.inputValue('#lab-kind'),'coordinationEvents');
    const rows=frame.locator('#lab-event-list .lab-event');
    assert.equal(await rows.count(),4);
    assert.match(await rows.first().innerText(),/160 fs/);
    await rows.first().click();
    await frame.waitForFunction(()=>frameIndex===16&&!loading);
    await frame.locator('#lab-event-list [aria-current=true]').waitFor();
    assert.equal(await rows.first().getAttribute('aria-current'),'true');
    assert.deepEqual(await frame.evaluate(()=>selection.slice()),[36]);
    await shot('mcp-events');
    await frame.click('#lab-run');
    await frame.waitForFunction(()=>!analysis.workbench.busy&&analysis.workbench.result?.events?.length===4);
    await rows.nth(1).click();
    await frame.waitForFunction(()=>frameIndex===21);
    await frame.click('#clear-selection');
    assert.equal(await rows.count(),0);
    assert(await frame.isDisabled('#lab-run'));

    // Exercise the shared widget with mobile protons. The last frame has
    // no visible atom model, just the translucent water and unit cell.
    const edges={color:'#08ad72',width:.12,dashed:true};
    const water=await call('open_structure_path',{path:path.resolve('examples/proton-transfer.extxyz'),
      scene:{orientation:'xz',cell:true,cellStyle:edges,light:'porcelain',
        solvent:{mode:'gel',opacity:.32,sigma:1.45,color:'#469ae2'},fit:true}});
    session=water.structuredContent.session;
    await page.evaluate(params=>document.querySelector('iframe').contentWindow.postMessage(
      {jsonrpc:'2.0',method:'ui/notifications/tool-result',params},location.origin),water);
    const wet=(await ack(water)).structuredContent.state;
    assert.equal(wet.visible,6);
    assert.equal(wet.solvent.count,2);assert.ok(wet.solvent.triangles>0);
    assert.deepEqual(wet.cellStyle,edges);
    assert.equal(wet.light,'porcelain');
    const shared=(await control({frame:2,ions:{enabled:true},light:'alloy'})).structuredContent.state;
    assert.equal(shared.solvent.count,2);assert.equal(shared.ions.shared,1);
    assert.equal(shared.visible,6);
    const neutral=(await control({frame:3,light:'rim'})).structuredContent.state;
    assert.equal(neutral.solvent.count,4);assert.equal(neutral.visible,0);
    const transparent=await send('render_structure',{transparent:true,crop:false,dpi:96});
    const pixels=await frame.evaluate(async data=>{
      const image=new Image();image.src='data:image/png;base64,'+data;await image.decode();
      const canvas=document.createElement('canvas');
      canvas.width=image.width;canvas.height=image.height;
      const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);
      const rgba=ctx.getImageData(0,0,image.width,image.height).data;
      let edges=0,gel=0,clear=0;
      for(let i=0;i<rgba.length;i+=4){
        if(!rgba[i+3])clear++;
        if(rgba[i+3]===255&&Math.abs(rgba[i]-8)<3&&Math.abs(rgba[i+1]-173)<3&&Math.abs(rgba[i+2]-114)<3)edges++;
        if(rgba[i+3]>25&&rgba[i+3]<240&&rgba[i+2]-rgba[i]>45)gel++;
      }
      return {edges,gel,clear};
    },transparent.content.find(c=>c.type==='image').data);
    assert.ok(pixels.edges>300&&pixels.gel>500&&pixels.clear>500,JSON.stringify(pixels));
    if(movies){
      await control({exportDialog:'animation',exportSettings:{format:'mp4',edge:1280,legend:false,
        first:1,last:3,step:1,fps:2,freeze:false}});
      await frame.waitForFunction(()=>animationHost?.directory);
      await frame.selectOption('#animation-destination','server');
      const protonSummary=await frame.textContent('#animation-summary');
      await frame.click('#animation-save');
      await frame.waitForFunction(()=>!animationBusy&&$('animation-result').textContent,null,{timeout:120000});
      const movie=await frame.textContent('#animation-result');
      assert(movie.includes(out),movie);
      verifyMovie(protonSummary,movie);
      await frame.click('#animation-close');
      assert.equal(await frame.evaluate(()=>frameIndex),2);
      assert.equal(await frame.evaluate(()=>views.solvent.count),4);
    }
    await control({frame:1,light:'ink',ions:{enabled:false}});
    await frame.click('#view-menu>summary');
    await frame.click('#cell-edges>summary');
    await frame.evaluate(()=>{
      const p=views.panes[views.active];
      window.checkMaterials={mesh:views.solvent.mesh,model:p.viewer.getModel(),camera:p.viewer.getView()};
    });
    await frame.click('#cell-edges [data-color="#e3a038"]');
    await frame.click('#solvent-options [data-color="#37c7ac"]');
    await frame.press('#solvent-opacity','ArrowRight');
    await frame.click('#cell-dashed');
    await frame.press('#cell-width','ArrowRight');
    await frame.click('#lighting');
    await frame.click('.choice-menu [data-lighting=porcelain]');
    const changed=await frame.evaluate(()=>{
      const p=views.panes[views.active],test=window.checkMaterials;
      delete window.checkMaterials;
      return {sameMesh:test.mesh===views.solvent.mesh,sameModel:test.model===p.viewer.getModel(),
        sameCamera:JSON.stringify(test.camera)===JSON.stringify(p.viewer.getView()),color:views.cellColor,
        width:views.scene.options.cellStyle.width,dashed:views.scene.options.cellStyle.dashed,
        water:views.scene.options.solvent,light:views.scene.options.light,error:p.viewer.getRenderer().getContext().getError()};
    });
    assert.deepEqual(changed,{sameMesh:true,sameModel:true,sameCamera:true,color:'#e3a038',width:.13,dashed:false,
      water:{mode:'gel',color:'#37c7ac',opacity:.33,sigma:1.45},light:'porcelain',error:0});
    await shot('mcp-water-gel');
    await frame.selectOption('#solvent-mode','atoms');
    await frame.waitForFunction(()=>views.visibleIndices.length===12&&!views.solvent);
    await frame.selectOption('#solvent-mode','hidden');
    await frame.waitForFunction(()=>views.visibleIndices.length===6&&!views.solvent.mesh);
    await frame.click('#view-menu>summary');

    // Keep the demonstration file and the exact documented settings usable.
    const demo=await call('open_structure_path',{path:path.resolve('examples/aqueous-interface.extxyz'),scene:recipes[4]});
    session=demo.structuredContent.session;
    await page.evaluate(params=>document.querySelector('iframe').contentWindow.postMessage(
      {jsonrpc:'2.0',method:'ui/notifications/tool-result',params},location.origin),demo);
    const aqueous=(await ack(demo)).structuredContent.state;
    assert.deepEqual(aqueous.cellStyle,recipes[4].cellStyle);
    assert.equal(aqueous.solvent.count,76);
    assert.equal(aqueous.visible,78);
    const ion=await frame.evaluate(()=>{
      const index=frameData.atoms.findIndex(a=>a.elem==='K');
      const {x,y}=views.panes[views.active].viewer.modelToScreen(frameData.atoms[index]);
      return {index,x,y};
    });
    await page.keyboard.down('Shift');
    try{
      await page.mouse.click(ion.x,ion.y);
      assert.deepEqual(await frame.evaluate(()=>selection),[ion.index]);
    }finally{await page.keyboard.up('Shift');}
    // The MCP repeat-only path rebuilds just the water contour, preserves
    // the selected solute, and never expands the view bounds a second time.
    await frame.evaluate(()=>{globalThis.waterModel=views.panes[views.active].viewer.getModel();});
    for(const counts of [[2,1,1],[5,4,1],[1,1,1]]){
      const state=(await control({repeat:counts})).structuredContent.state;
      assert.deepEqual(state.repeat,counts);
      assert.equal(state.solvent.count,76);
      assert.equal(state.solvent.fallback,false);
      assert.equal(state.visibleImages,78*counts[0]*counts[1]);
      assert.deepEqual(state.selection,[ion.index+1]);
      const result=await frame.evaluate(()=>{
        const {viewer,solventShapes}=views.panes[views.active];
        const mesh=views.solvent.mesh;
        return {sameModel:viewer.getModel()===waterModel,edge:frameData.cell[0][0],
          span:mesh.max.x-mesh.min.x,width:views.bounds.max[0]-views.bounds.min[0],
          patches:solventShapes.map(s=>s.geo.lensCopies),error:viewer.getRenderer().getContext().getError()};
      });
      assert.ok(result.sameModel&&result.error===0);
      assert.ok(Math.abs(result.span-result.edge*counts[0])<6);
      assert.ok(Math.abs(result.width-result.span)<1);
      if(counts[0]===5){
        assert.ok(result.patches.some(p=>p[0]>1));
        const snapshot=await send('render_structure',{transparent:true,crop:false,dpi:96});
        assert.ok(snapshot.content.find(item=>item.type==='image')?.data.length>1000);
        await shot('mcp-tiled-water');
      }else assert.deepEqual(result.patches,[[1,1,1]]);
    }
    await frame.evaluate(()=>{delete globalThis.waterModel;});
    await control({wrap:true});
    assert(await frame.isChecked('#wrap'));
    await checkIncompleteFrame(frame,shot);
    // A cell may be absent in one MD snapshot. A saved Wrap preference must
    // not block seeking or exporting, and must resume with the next cell.
    const scratch=fs.mkdtempSync(path.join(require('node:os').tmpdir(),'lens-wrap-'));
    const mixedFile=path.join(scratch,'mixed-cells.extxyz');
    const lattice='Lattice="10 0 0 0 10 0 0 0 0" pbc="T T F"';
    const mixed=[11,2,13].map((x,i)=>'2\n'+(i===1?'molecule':lattice)+'\nCu '+x+' 0 0\nO 4 0 0\n').join('');
    fs.writeFileSync(mixedFile,mixed);
    try{
      const run=await call('open_structure_path',{path:mixedFile,scene:{wrap:true,orientation:'xy',panel:'closed'}});
      session=run.structuredContent.session;
      await page.evaluate(params=>document.querySelector('iframe').contentWindow.postMessage(
        {jsonrpc:'2.0',method:'ui/notifications/tool-result',params},location.origin),run);
      await ack(run);
      for(const i of [1,2,3]){
        const active=(await control({frame:i})).structuredContent.state;
        assert.equal(active.wrap,i!==2);
        assert.equal(await frame.isDisabled('#wrap'),i===2);
        assert.equal(await frame.evaluate(()=>frameData.atoms[0].x),[11,2,13][i-1]);
        assert(Math.abs(await frame.evaluate(()=>views.scene.frame.atoms[0].x)-i)<1e-9);
        if(i===2)await control({wrap:true},true);
      }
      await control({frame:1});
      await frame.evaluate(()=>{
        $('animation-fps').value='3';
        $('playback-step').value='1';
        $('playback-speed').value='1';
        $('playback-loop').checked=false;
        updatePlaybackSettings();
        player.show();
      });
      await frame.click('#play');
      await frame.waitForFunction(()=>frameIndex===1&&!views.scene.options.wrap,null,{timeout:5000});
      await frame.waitForFunction(()=>frameIndex===2&&timer===null,null,{timeout:5000});
      assert(await frame.evaluate(()=>views.scene.options.wrap));
      assert.equal(await frame.textContent('#status'),'');
      if(movies){
        await control({exportDialog:'animation',exportSettings:{format:'mp4',edge:1280,legend:false,
          first:1,last:3,step:1,fps:3,freeze:false}});
        await frame.waitForFunction(()=>animationHost?.directory);
        await frame.selectOption('#animation-destination','server');
        const mixedSummary=await frame.textContent('#animation-summary');
        await frame.click('#animation-save');
        await frame.waitForFunction(()=>!animationBusy&&$('animation-result').textContent,null,{timeout:120000});
        const movie=await frame.textContent('#animation-result');
        assert(movie.includes(out),movie);
        verifyMovie(mixedSummary,movie);
        console.log('Mixed-cell MP4',path.basename(movie));
        await frame.click('#animation-close');
        assert.equal(await frame.evaluate(()=>frameIndex),2);
      }
      assert.equal(fs.readFileSync(mixedFile,'utf8'),mixed);
    }finally{
      fs.unlinkSync(mixedFile);fs.rmdirSync(scratch);
    }
    assert.deepEqual(errors,[]);
    console.log('MCP browser protocol, headless parity, interactive commands and preview passed.');
  }catch(e){await shot('mcp-failure');throw e;}
  finally{await browser.close();}
}
main().catch(e=>{console.error(e.stack?.slice(0,560));process.exitCode=1;}).finally(()=>{
  for(const job of jobs.values())clearTimeout(job.timer);server.stdin.end();
});
