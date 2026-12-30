/* Optional desktop acceptance test. Playwright serves the shell and inert
 * viewer documents in process, without opening any files or SSH connections. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');

const root=path.resolve(__dirname,'..');
const read=name=>fs.readFileSync(path.join(root,name),'utf8');
const output=path.join(root,'output/playwright/tabs');
const shell=require('./desktop_source.cjs').replace('<!--desktop-icons-->',read('plugin/web/ui-icons.svg'));
const assets={
  'theme.css':read('plugin/web/theme.css'),
  'theme.js':read('plugin/web/theme.js'),
  'i18n.js':read('plugin/web/i18n.js').replace('/*__LOCALES__*/{}',read('plugin/web/locales.json'))
};
const local={session:'local',host:'本地',remote:false};
const connections=[local,...['hpc2','hpc3'].map(host=>({session:host,host,remote:true,profile:{name:host,host}}))];
async function fixture(route){
  const request=route.request(),name=new URL(request.url()).pathname.slice(1);
  if(!name)return route.fulfill({contentType:'text/html',body:shell});
  if(name in assets)return route.fulfill({contentType:name.endsWith('.css')?'text/css':'text/javascript',body:assets[name]});
  if(name==='widget')return route.fulfill({contentType:'text/html',body:'<!doctype html><body data-ready></body>'});
  if(name==='state')return route.fulfill({json:{...local,connections}});
  if(name==='guide')return route.fulfill({json:{seen:true}});
  if(name==='update-check')return route.fulfill({json:{update:false}});
  if(name==='startup')return route.fulfill({json:{}});
  if(name==='profiles')return route.fulfill({json:{profiles:[]}});
  if(name==='location')return route.fulfill({json:{directory:'/home/'+request.postDataJSON().session}});
  if(name==='rpc'){
    const {session,method,params}=request.postDataJSON();
    if(method==='atomlens/list-directory'){
      const entries=['md.lammpstrj.gz',session+'.xyz'].map(name=>({name,path:params.path+'/'+name}));
      return route.fulfill({json:{path:params.path,parent:'/',entries,next:null}});
    }
    const filename=params.arguments.path;
    if(filename==='/test'){
      const choices=['md.lammpstrj.gz',session+'.xyz'].map(name=>({label:name,file:{name,path:filename+'/'+name}}));
      return route.fulfill({json:{structuredContent:{directory:filename,choices}}});
    }
    return route.fulfill({json:{structuredContent:{file:{name:path.basename(filename),path:filename}}}});
  }
  throw Error('Unexpected request: '+name);
}

async function verify(page){
  const errors=[];
  page.setDefaultTimeout(5000);
  page.on('pageerror',error=>{errors.push(error.message);console.error(error);});
  await page.route('**/*',fixture);
  await page.addInitScript(()=>{
    window.webkit={messageHandlers:{atomLens:{postMessage:message=>{
      if(message.action==='titlebarSpace')window.dragArea=message;
      if(message.id)queueMicrotask(()=>window.atomLensNativeResult(message.id,{language:'en'}));
    }}}};
  });
  await page.goto('https://atom-lens.test/');
  await page.waitForSelector('#panes iframe');
  await page.evaluate(async()=>{
    await openPaths(['/local/reference.xyz'],'local');
    await openPaths(['/test/run.xyz'],'hpc2');
    await openPaths(['/test/run.xyz'],'hpc3');
  });
  await page.waitForFunction(()=>[...viewers.values()].every(item=>item.frame.contentDocument?.body?.hasAttribute('data-ready')));
  await page.evaluate(()=>{for(const context of viewers.values())context.frame.contentWindow.camera='saved-'+context.id;});
  const tab=id=>page.locator('.structure-tab[data-id="'+id+'"]');
  const name=id=>tab(id).locator('.tab-name');
  const order=()=>page.locator('.structure-tab').evaluateAll(tabs=>tabs.map(item=>item.dataset.id));
  const layout=()=>page.evaluate(()=>[$('panes').dataset.layout,...shown,activeTab]);
  const box=locator=>locator.boundingBox();
  const start=async id=>{
    const {x,y,width,height}=await box(name(id));
    await page.mouse.move(x+width/2,y+height/2);
    await page.mouse.down();
  };
  const drag=async(id,target,xFraction,yFraction=.5)=>{
    const {x,y,width,height}=await box(target);
    await start(id);
    await page.mouse.move(x+width*xFraction,y+height*yFraction,{steps:8});
    assert(await page.locator('#tab-drag').isVisible());
  };
  const panes=page.locator('#panes');
  const screenshot=async(file,height=90)=>page.screenshot({path:path.join(output,file+'.png'),clip:{x:0,y:0,width:1000,height}});
  assert.deepEqual(await order(),['1','2','3']);
  assert.deepEqual(await page.locator('.tab-host').allTextContents(),['hpc2','hpc3']);
  assert.equal(await page.locator('#tab-strip #tab-layout').count(),0);
  // The iframe can be ready before ResizeObserver has reported the new
  // titlebar geometry to the macOS bridge after the last tab was inserted.
  await page.waitForFunction(()=>window.dragArea?.left===$('titlebar-space').getBoundingClientRect().left,
    undefined,{timeout:3000});
  assert(await page.evaluate(()=>dragArea.left>=$('new-tab').getBoundingClientRect().right));
  for(const mode of ['dark','light']){
    await page.evaluate(value=>chemistryTheme.apply({mode:value}),mode);
    const close=tab(3).locator('.tab-icon');
    await close.hover();
    await screenshot(mode);
    assert.deepEqual(await close.evaluate(element=>[getComputedStyle(element).backgroundColor,
      getComputedStyle(element,'::before').borderRadius]),['rgba(0, 0, 0, 0)','50%']);
  }
  // Insert before another tab, then drop onto its middle for side-by-side.
  await drag(3,tab(1),.1);
  assert(await page.locator('#tab-target[data-insert]').isVisible());
  await page.mouse.up();
  assert.deepEqual(await order(),['3','1','2']);
  await drag(1,page.locator('#titlebar-space'),.5);
  await page.mouse.up();
  assert.deepEqual(await order(),['3','2','1']);
  assert.deepEqual(await layout(),['single','3','3'],'Reordering in the empty strip must not activate the dragged tab');
  await drag(1,tab(2),.1);
  await page.mouse.up();
  assert.deepEqual(await order(),['3','1','2']);
  await drag(2,tab(3),.5);
  assert(await tab(3).evaluate(item=>item.hasAttribute('data-pair')));
  assert.equal(await page.locator('#drag-name').textContent(),'run.xyz · hpc2');
  await screenshot('pair',430);
  await page.mouse.up();
  assert.deepEqual(await layout(),['side','3','2','2']);
  assert.equal(await page.locator('#desktop-host').getAttribute('value'),'hpc2');
  // Opening a location cannot replace an existing tab or either pane on cancel.
  const add=page.locator('#new-tab'),files=page.locator('#files');
  await add.click({button:'right'});
  assert.equal(await page.locator('#location-options [aria-current]').textContent(),'hpc2');
  await screenshot('locations',225);
  await page.locator('#location-options [value=hpc3]').click();
  await files.getByText('hpc3.xyz').waitFor();
  await screenshot('browser',600);
  await page.locator('#browser-locations [value=hpc2]').click();
  await files.getByText('hpc2.xyz').waitFor();
  await page.keyboard.press('Escape');
  await add.click({modifiers:['Shift']});
  await files.getByText('hpc2.xyz').waitFor();
  await page.locator('#browser-folder').click();
  await page.locator('.structure-choices').waitFor();
  assert(!await page.locator('#browser-dialog').isVisible(),'Present one file picker at a time');
  await screenshot('structure-choices',600);
  await page.keyboard.press('Escape');
  await page.locator('#browser-dialog[open]').waitFor({state:'detached'});
  await add.click({modifiers:['Alt']});
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await files.getByText('hpc3.xyz').waitFor();
  await page.locator('#browser-close').click();
  await page.locator('#desktop-host').click();
  await page.locator('#location-options [value=hpc3]').click();
  await files.getByText('hpc3.xyz').waitFor();
  await page.locator('#browser-close').click();
  assert.equal(await page.locator('#desktop-host').getAttribute('value'),'hpc2');
  assert.deepEqual(await layout(),['side','3','2','2']);
  assert.deepEqual(await order(),['3','1','2']);
  const divider=page.locator('#divider');
  await divider.focus();
  await page.keyboard.press('ArrowLeft');
  await name(2).click({button:'right'});
  assert.equal(await page.locator('#compare-tab').inputValue(),'3');
  await screenshot('menu',270);
  await page.locator('#tab-arrange').click();
  await page.locator('#split-swap').click();
  assert.deepEqual(await layout(),['side','2','3','2']);
  await drag(3,panes,.5,.05);
  await page.mouse.up();
  assert.deepEqual(await layout(),['stack','3','2','3']);
  assert.equal(await divider.getAttribute('aria-valuenow'),'45');
  await name(2).dblclick();
  assert.deepEqual(await layout(),['single','2','2']);
  await name(1).click({button:'right'});
  assert.equal(await page.locator('#compare-tab').inputValue(),'2');
  await page.keyboard.press('Escape');
  assert(!await page.locator('#tab-layout').isVisible());
  assert.deepEqual(await layout(),['single','2','2']);
  await name(1).click({button:'right'});
  await page.locator('#tab-arrange').click();
  await page.locator('#split-stack').click();
  assert.deepEqual(await layout(),['stack','1','2','1']);
  await drag(2,panes,.5);
  await page.mouse.up();
  assert.deepEqual(await layout(),['single','2','2']);
  for(const [x,y,expected] of [[.96,.5,['side','2','1','1']],[.06,.5,['side','1','2','1']],[.5,.94,['stack','2','1','1']]]){
    await drag(1,panes,x,y);
    await page.mouse.up();
    assert.deepEqual(await layout(),expected);
  }
  await drag(3,panes,.5,.05);
  await page.keyboard.press('Escape');
  await page.mouse.up();
  assert.deepEqual(await layout(),['stack','2','1','1']);
  assert(!await page.locator('#tab-drag').isVisible());
  await drag(3,panes,.5,.05);
  await page.evaluate(()=>window.dispatchEvent(new Event('blur')));
  await page.mouse.up();
  assert.deepEqual(await layout(),['stack','2','1','1']);
  assert(!await page.locator('#tab-drag').isVisible());
  await name(1).focus();
  await page.keyboard.press('Shift+F10');
  await page.locator('#tab-arrange').click();
  await page.locator('#split-close').click();
  assert.deepEqual(await layout(),['single','1','1']);
  await page.keyboard.press('Control+Shift+ArrowRight');
  assert.deepEqual(await order(),['3','2','1']);
  assert(await page.evaluate(()=>[...viewers.values()].every(item=>item.frame.contentWindow.camera==='saved-'+item.id)));
  await tab(1).locator('.tab-icon').click();
  assert.deepEqual(await layout(),['single','2','2']);
  await page.setViewportSize({width:600,height:550});
  await page.evaluate(()=>{for(let index=0;index<9;index++)addStructure('local','trajectory-'+index+'.extxyz','/test','test',{});});
  const tabs=page.locator('#tabs');
  const end=await tabs.evaluate(element=>element.scrollLeft);
  assert(end>0);
  await drag(12,tabs,.01);
  await page.waitForFunction(()=>!$('tabs').scrollLeft);
  await page.mouse.up();
  assert.equal((await order())[0],'12');
  // Real external drops are forwarded by the embedded viewer with File objects.
  await page.frameLocator('#structure-12').locator('body').evaluate(()=>{
    window.parent.postMessage({jsonrpc:'2.0',method:'atomlens/drop',params:{
      files:[new File(['1\n\nH 0 0 0\n'],'dropped.xyz')]
    }},location.origin);
  });
  await page.waitForFunction(()=>activeViewer().label==='dropped.xyz');
  assert.equal(await page.locator('#desktop-host').getAttribute('value'),'local');
  assert.deepEqual(errors,[]);
}

(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({channel:'chrome'});
  try{await verify(await browser.newPage({viewport:{width:1000,height:610}}));}
  finally{await browser.close();}
  console.log('Desktop tabs: locations, file picker cancellation, reorder, split, swap, keyboard, overflow and viewer identity passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
