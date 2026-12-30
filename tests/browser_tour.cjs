/* Optional Playwright test of the real desktop host, widget, and tour.
 * A fresh temporary HOME contains all preferences. Native dialogs are simulated. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const withDesktopPage=require('./desktop_browser.cjs');
const {chromium}=require('playwright');

const root=path.resolve(__dirname,'..');
const output=path.join(root,'output/playwright/desktop-tour/cards');
const active='iframe[data-focused]';
const trajectory=path.join(root,'examples/property-wave.extxyz');

async function verify(page,base,home,platform){
  const file=path.join(home,'sample.xyz');
  fs.writeFileSync(file,'3\nwater\nO 0 0 0\nH .96 0 0\nH -.24 0 .93\n');
  const errors=[],writes=[],actions=[];let samples=0;
  const frame=page.frameLocator(active);
  const intro=page.locator('#guide');
  const next=page.locator('#guide-next');
  const shot=name=>page.screenshot({path:path.join(output,platform+'-'+name+'.png'),animations:'disabled',scale:'css'});
  page.on('pageerror',error=>{errors.push(error.message);console.error(error.message);});
  await page.route('**/*',route=>{
    const request=route.request(),url=request.url();
    if(!url.startsWith(base))return route.abort();
    const endpoint=url.slice(base.length);
    if(endpoint==='update-check')return route.fulfill({json:{update:false}});
    if(endpoint==='startup')return route.fulfill({json:{}});
    if(endpoint==='guide'&&request.postDataJSON()?.dismiss)writes.push('guide');
    if(endpoint==='analysis-scripts')actions.push(request.postDataJSON().action);
    if(endpoint==='path-example')samples++;
    if(['player-pin','connect','integration','bootstrap','restore','project-link'].includes(endpoint)){
      errors.push('Unexpected '+endpoint);return route.abort();
    }
    return route.continue();
  });
  await page.addInitScript(({platform,file})=>{
    if(window.top!==window)return;
    window.openCount=0;
    Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.copiedPrompt=text;}}});
    const respond=action=>{
      if(action==='readLanguage')return {language:platform==='mac'?'en':'zh-CN'};
      if(action==='openFiles'){window.openCount++;return {paths:[file]};}
      return {};
    };
    if(platform==='mac')window.webkit={messageHandlers:{atomLens:{postMessage:message=>{
      if(message.id)queueMicrotask(()=>window.atomLensNativeResult(message.id,respond(message.action)));
    }}}};
    else window.atomLensDesktop={invoke:async action=>respond(action)};
  },{platform,file});
  await page.goto(base);
  const english=platform==='mac',action=page.locator('#guide-action');
  const replay=async()=>{
    await page.locator('[data-menu=interface-settings]').click();
    await frame.locator('#show-guide').click();
    await intro.waitFor();
  };
  const current=()=>page.locator('#guide-steps article:not([hidden])').getAttribute('id');
  const go=async name=>{
    await page.selectOption('#guide-topic','guide-'+name);
    assert.equal(await current(),'guide-'+name);
  };
  await intro.waitFor();
  const topics=await page.locator('#guide-topic option').evaluateAll(options=>options.map(el=>el.value));
  assert.equal(topics.length,14);
  assert.equal(await page.innerText('#guide-count'),'1 / 14');
  assert(await page.locator('#guide-back').isHidden());
  assert.equal(await page.locator('#guide-alt').textContent(),english?'Option':'Alt');
  assert.equal(await page.locator('#guide-welcome p[data-os]:not([hidden])').getAttribute('data-os'),english?'mac':'windows');
  await shot('start');
  await page.keyboard.press('ArrowRight');
  assert.equal(await current(),'guide-servers');
  await page.keyboard.press('ArrowLeft');
  assert.equal(await current(),'guide-welcome');
  const checkSize=async()=>{
    const rect=await intro.boundingBox(),size=page.viewportSize();
    assert(rect.x>=0&&rect.y>=0&&rect.x+rect.width<=size.width+1&&rect.y+rect.height<=size.height+1);
    assert(await intro.evaluate(el=>[el,el.querySelector('footer'),el.querySelector('#guide-steps')].every(
      node=>node.scrollWidth<=node.clientWidth+1)),'Clipped guide');
    return rect;
  };
  const initial=await checkSize();
  for(const topic of topics){
    assert.equal(await current(),topic);
    const rect=await checkSize();
    assert.equal(initial.height,rect.height,topic);
    if(english)assert(!/\p{Script=Han}/u.test(await intro.innerText()),topic+' contains untranslated text');
    assert(await intro.evaluate(el=>{
      const steps=el.querySelector('#guide-steps');
      return steps.scrollHeight<=steps.clientHeight+2;
    }),topic+' needs scrolling at normal size');
    if(topic!==topics.at(-1))await next.click();
  }
  assert.equal(await next.innerText(),english?'Done':'完成');
  await page.click('#guide-back');
  assert.equal(await current(),'guide-codex');
  await page.setViewportSize({width:320,height:460});
  await page.emulateMedia({reducedMotion:'reduce'});
  for(const topic of topics){
    await page.selectOption('#guide-topic',topic);
    await checkSize();
  }
  await go('scripts');
  await shot('compact');
  await action.click();
  await page.waitForFunction(()=>window.copiedPrompt?.includes('ctx.line'));
  const task=await page.evaluate(()=>window.copiedPrompt);
  for(const part of ['co_distance.py','time_fs','frame["number"]'])assert(task.includes(part));
  assert(!task.includes(home)&&!task.includes(trajectory)&&!task.includes(base));
  if(english)assert(!/\p{Script=Han}/u.test(task));
  await page.evaluate(()=>navigator.clipboard.writeText=async()=>{throw Error('clipboard unavailable');});
  await action.click();
  await page.locator('#guide-prompt').waitFor();
  assert.equal(await page.inputValue('#guide-prompt'),task);
  await next.click();
  assert(await page.locator('#guide-prompt').isHidden());
  assert.equal(samples,0);
  assert.equal(await page.evaluate(()=>window.openCount),0);
  assert.deepEqual(actions,[]);
  await page.keyboard.press('Escape');
  await intro.waitFor({state:'hidden'});
  await page.setViewportSize({width:1100,height:735});
  await frame.locator('#open-empty').click();
  await frame.locator('body.has-structure').waitFor();
  await page.evaluate(file=>window.atomLensOpenPaths([file]),trajectory);
  await frame.locator('#play').waitFor();
  await page.evaluate(()=>setTabLayout(structureTabs().map(tab=>tab.id),activeViewer().id));
  const workspace=()=>page.evaluate(()=>({shown,activeTab,tabs:structureTabs().map(t=>t.id),layout:splitLayout,
    name:activeViewer().label,frame:activeViewer().frame.contentDocument.getElementById('frame-number').value}));
  const original=await workspace();
  await replay();
  await go('scripts');
  await shot('scripts');
  await go('keys');
  await next.click();
  await intro.waitFor({state:'hidden'});
  assert.deepEqual(await workspace(),original);
  assert.equal(samples,0);
  await replay();
  await go('curve');
  await shot('curve');
  await action.click();
  await intro.waitFor({state:'hidden'});
  await page.waitForFunction(()=>activeViewer()?.frame.contentWindow.atomLensAnalysis?.summary()?.selected===2);
  assert.equal(samples,1);
  assert.equal(await page.evaluate(()=>!!activeViewer().sourceFiles),false);
  assert.equal(await frame.locator('#frame-number').inputValue(),'31');
  assert.equal(await frame.locator('#frame-total').textContent(),'61');
  assert.deepEqual(actions,[],'Opening an example cannot install or execute Python');
  const run=page.locator('#script-run');
  const canvas=frame.locator('#linked-canvas');
  const script=async()=>{
    await page.click('[data-menu=analysis-menu]');
    await frame.locator('#analysis-scripts').click();
    await page.locator('#scripts-list [data-id="examples.co-distance"]').click();
    assert(await run.isEnabled(),await page.innerText('#scripts-status'));
  };
  await script();
  await page.click('#script-source summary');
  await page.waitForFunction(()=>$('script-code').textContent.includes('ctx.line'));
  assert(!actions.includes('run')&&!actions.includes('install'));
  async function plot(){
    const answer=page.waitForResponse(r=>r.url()===base+'analysis-scripts'&&r.request().postDataJSON().action==='run');
    await run.click();
    const response=await (await answer).json();
    const line=response.plots[0];
    assert.equal(response.provenance.analysis_id,'examples.co-distance');
    assert.deepEqual(response.provenance.selection,[37,39]);
    assert.equal(line.kind,'line');
    assert.equal(line.xLabel,'Time (fs)');
    assert.equal(line.x.length,61);
    assert.deepEqual(line.links,Array.from({length:61},(_,i)=>i+1));
    await canvas.waitFor();
  }
  const checkFrame=n=>page.waitForFunction(n=>{
    const doc=activeViewer().frame.contentDocument;
    return doc.getElementById('linked-frame').value===String(n)&&doc.getElementById('frame-number').value===String(n);
  },n);
  await plot();
  await checkFrame(31);
  assert.match(await frame.locator('#linked-readout').innerText(),/300.*4\.7269/);
  const box=await canvas.boundingBox();
  await canvas.click({position:{x:box.width-28,y:box.height-40}});
  await checkFrame(61);
  assert.match(await frame.locator('#linked-readout').innerText(),/600.*1\.4535/);
  await shot('point');
  if(english){
    await script();
    const file=page.locator('#script-file');
    let releaseReview;
    const reviewPending=new Promise(resolve=>{releaseReview=resolve;});
    const inspecting=page.waitForRequest(r=>r.url()===base+'analysis-scripts'&&r.postDataJSON().action==='inspect');
    await page.route('**/analysis-scripts',async route=>{await reviewPending;await route.continue();},{times:1});
    await file.setInputFiles(path.join(root,'plugin/recipes/co_distance.py'));
    await inspecting;
    assert(await run.isDisabled(),'A pending import left the previous script enabled');
    releaseReview();
    await page.locator('#script-review').waitFor();
    assert(await run.isDisabled());
    await page.click('#script-cancel');
    assert(await page.locator('#script-review').isHidden());
    await file.setInputFiles(path.join(root,'plugin/recipes/co_distance.py'));
    await page.locator('#script-review').waitFor();
    await page.check('#script-trust');
    // Identical to the bundled script, so this runs the real import without
    // needing to grant a native trust prompt for any new executable code.
    await run.click();
    await page.locator('#script-review').waitFor({state:'hidden'});
    assert.equal(actions.filter(a=>a==='install').length,1);
    assert.equal(actions.filter(a=>a==='run').length,1);
    await plot();
    await checkFrame(61);
  }
  await replay();
  await go('events');
  await action.click();
  await page.waitForFunction(()=>activeViewer()?.frame.contentWindow.atomLensAnalysis?.summary()?.selected===1&&
    activeViewer().frame.contentDocument.getElementById('frame-number').value==='1');
  assert.equal(samples,2);
  await page.click('[data-menu=analysis-menu]');
  await frame.locator('[data-analysis=workbench]').click();
  await frame.locator('[data-lab=plot]').click();
  await frame.locator('#lab-kind').selectOption('coordinationEvents');
  await frame.locator('#lab-event-neighbor').selectOption('Cu');
  await frame.locator('#lab-event-cutoff').fill('2.5');
  await frame.locator('#lab-event-min').fill('2');
  await frame.locator('#lab-run').click();
  const rows=frame.locator('#lab-event-list .lab-event');
  await rows.first().waitFor();
  assert.equal(await rows.count(),4);
  await rows.first().click();
  await page.waitForFunction(()=>activeViewer().frame.contentDocument.getElementById('frame-number').value==='17');
  await replay();
  await go('library');
  await action.click();
  await page.locator('#scripts-list [data-id="examples.neb-path"]').waitFor();
  await page.click('#scripts-close');
  await replay();
  await go('paths');
  await action.click();
  await frame.locator('#lab-paths').waitFor();
  assert.equal(await frame.locator('#lab-path-site').inputValue(),'Cu');
  await replay();
  await go('selection');
  await action.click();
  await page.waitForFunction(()=>activeViewer().frame.contentDocument.getElementById('solvent-mode')?.value==='gel');
  assert.equal(samples,4);
  await replay();
  await go('servers');
  await action.click();
  await page.locator('#server-dialog[open]').waitFor();
  await page.click('#server-close');
  await replay();
  await go('codex');
  await action.click();
  await page.locator('#plugins-dialog[open]').waitFor();
  await page.click('#plugin-close');
  assert.deepEqual(writes,['guide']);
  await page.reload();
  await frame.locator('#start-pane').waitFor();
  await page.waitForFunction(()=>guideSeen);
  assert(await intro.isHidden(),'Dismissal survives a restart');
  assert.deepEqual(errors,[]);
}
async function run(browser,platform){
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'lens-tour-'));
  try{
    await withDesktopPage(browser,home,{
      viewport:{width:1080,height:690},colorScheme:platform==='mac'?'light':'dark',deviceScaleFactor:platform==='mac'?2:1
    },(page,base)=>verify(page,base,home,platform));
  }finally{
    fs.rmSync(home,{recursive:true,force:true});
  }
}

(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{for(const platform of ['mac','windows'])await run(browser,platform);}
  finally{await browser.close();}
  console.log('Desktop tour: illustrated cards, topics, split preservation, script import, linked frames and replay passed.');
})().catch(error=>{
  console.error(error.stack?.replace(/http:\/\/127\.0\.0\.1:\d+\/[^/]+/g,'[test desktop]').slice(0,760));
  process.exitCode=1;
});
