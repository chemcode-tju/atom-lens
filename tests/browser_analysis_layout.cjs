/* Exercise the real shared viewer without installing the app or connecting
 * to a server. Playwright serves the host and widget in memory. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..');
const widget=execFileSync('python3',[],{
  cwd:path.join(root,'plugin'),input:'import server\nprint(server.widget_html())\n',
  env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'},encoding:'utf8',maxBuffer:8000000
});
const host='<!doctype html><body style="margin:0"><iframe src="/viewer" style="width:100%;height:100vh;border:0;display:block"></iframe>'+
  '<script>addEventListener("message",e=>{if(e.data.jsonrpc==="2.0"&&e.data.id!==undefined)e.source.postMessage('+
  '{jsonrpc:"2.0",id:e.data.id,result:{hostCapabilities:{atomLensTabs:true},hostContext:{atomLensLanguage:"en"}}},location.origin)})</script>';
const field='per_atom_local_order_parameter_for_each_nearest_neighbor_shell_in_the_reference_structure';
const fixture=fs.readFileSync(path.join(root,'examples/property-wave.extxyz'),'utf8').replaceAll('local_order',field);

async function checkLayout(page,viewer,width,height){
  await page.setViewportSize({width,height});
  await viewer.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  const layout=await viewer.evaluate(()=>{
    const active=document.querySelector('.inspector-heading [aria-selected=true]');
    const tab=active.getBoundingClientRect(),list=active.parentElement.getBoundingClientRect();
    const overflow=[...document.querySelectorAll('#structure-inspector,.inspector-filters,#analysis-content,.analysis-tools,.analysis-extra,.lab-form,.lab-preview,#lab-event-list,.lab-event')]
      .filter(el=>el.clientWidth&&el.scrollWidth>el.clientWidth+1).map(el=>el.id||el.className);
    return {active:active.id,fullyVisible:tab.left>=list.left-1&&tab.right<=list.right+1,overflow};
  });
  const context=JSON.stringify({width,height,...layout});
  assert(layout.fullyVisible,context);
  assert.deepEqual(layout.overflow,[],context);
}
async function run(){
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const page=await browser.newPage({viewport:{width:1120,height:810},reducedMotion:'reduce'});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/*',route=>route.fulfill({contentType:'text/html',body:route.request().url().endsWith('/viewer')?widget:host}));
    await page.goto('https://lens-analysis.localhost/');
    const viewer=page.frames()[1];
    page.setDefaultTimeout(7000);
    await viewer.waitForFunction(()=>typeof desktopTabs!=='undefined'&&desktopTabs);
    await viewer.evaluate(()=>document.body.classList.add('desktop-viewer'));
    await viewer.setInputFiles('#file-picker',{name:'fixture.extxyz',mimeType:'text/plain',buffer:Buffer.from(fixture)});
    await viewer.waitForFunction(()=>doc?.count===41&&streamComplete&&!loading);
    await viewer.evaluate(()=>player.show());
    await viewer.click('#inspector-toggle');
    const panel=viewer.locator('#structure-inspector'),table=viewer.locator('#inspector-content');
    const compact=(await panel.boundingBox()).height;
    assert(!(await table.locator('th').allTextContents()).includes(field));
    const row=table.locator('tbody tr').first();
    const source=await row.locator('td').allTextContents();
    await viewer.click('#inspector-columns');
    const fields=await table.locator('th').allTextContents();
    assert(fields.includes(field)&&fields.some(name=>name.startsWith('forces')));
    assert.deepEqual((await row.locator('td').allTextContents()).slice(0,source.length),source);
    assert.equal(await row.locator('td').nth(fields.indexOf(field)).textContent(),'0.98962');
    await viewer.click('#inspector-expand');
    const expanded=(await panel.boundingBox()).height;
    assert(expanded>compact+100);
    await viewer.click('#cell-tab');
    assert.equal((await panel.boundingBox()).height,expanded);
    assert.match(await viewer.innerText('#cell-volume'),/2314\.546 Å³/);
    await viewer.selectOption('#cell-mode','parameters');
    assert.match(await table.innerText(),/90/);
    await viewer.click('#workbench-tab');
    assert(await viewer.isHidden('#lab-small')&&await viewer.isHidden('#lab-bounds'));
    await viewer.selectOption('#lab-size',field);
    assert(await viewer.isVisible('#lab-small'));
    await viewer.click('#lab-reset');
    assert(await viewer.isHidden('#lab-small'));
    await viewer.click('[data-lab=plot]');
    await viewer.selectOption('#lab-field',field);
    await viewer.click('#lab-run');
    await viewer.waitForFunction(()=>!!analysis.workbench.result);
    assert.match(await viewer.getAttribute('#lab-curve-title','title'),new RegExp(field));
    const samples=await viewer.evaluate(()=>StructureSeries.csv(analysis.workbench.result));
    await viewer.click('#inspector-expand');
    assert.equal((await panel.boundingBox()).height,compact);
    assert.equal(await viewer.evaluate(()=>StructureSeries.csv(analysis.workbench.result)),samples);
    assert(await viewer.isHidden('#lab-energy'));
    await viewer.selectOption('#lab-field','@frame/energy');
    await viewer.click('#lab-run');
    await viewer.waitForFunction(()=>analysis.workbench.result?.field==='@frame/energy');
    const energyCSV=await viewer.evaluate(()=>StructureSeries.csv(analysis.workbench.result));
    await viewer.selectOption('#lab-energy','min');
    assert.match(await viewer.innerText('#lab-curve-title'),/ΔE/);
    await viewer.press('#lab-curve','ArrowRight');
    assert.match(await viewer.innerText('#lab-probe'),/ΔE.*eV/);
    await viewer.press('#lab-curve','Enter');
    await viewer.waitForFunction(()=>frameIndex===1);
    await viewer.selectOption('#lab-energy','pick');
    assert.match(await viewer.innerText('#lab-probe'),/ΔE 0 eV/);
    assert.equal(await viewer.evaluate(()=>StructureSeries.csv(analysis.workbench.result)),energyCSV);
    for(const width of [1120,840,536,360,275])await checkLayout(page,viewer,width,740);
    await viewer.selectOption('#lab-kind','coordinationEvents');
    assert(await viewer.isHidden('#lab-energy'));
    assert.ok(await viewer.isDisabled('#lab-run'));
    await viewer.evaluate(()=>{selection=[0];selectionChanged();});
    await viewer.selectOption('#lab-event-neighbor','Cu');
    await viewer.click('#lab-run');
    await viewer.waitForFunction(()=>analysis.workbench.result?.kind==='coordinationEvents');
    assert.ok(await viewer.isVisible('#lab-event-list .lab-event'));
    for(const width of [275,360,560,840,1120])await checkLayout(page,viewer,width,740);
    await viewer.evaluate(()=>{selection=[];selectionChanged();});
    await viewer.waitForFunction(()=>document.querySelector('#lab-run').disabled);
    assert.equal(await viewer.locator('#lab-event-list .lab-event').count(),0);
    for(const [tab,prefix,field] of [['metrics','metric','stride'],['coordination','cn','cutoff']]){
      await viewer.click('#'+tab+'-tab');
      if(tab==='metrics'){
        const selected=viewer.locator('.metric-modes [aria-pressed=true]');
        const paint=()=>selected.evaluate(el=>{
          el.getAnimations().forEach(animation=>animation.finish());
          return getComputedStyle(el).backgroundColor;
        });
        const initial=await paint();
        await selected.hover();
        assert.equal(await paint(),initial,'Hover must preserve the selected metric');
      }
      const settings='#'+prefix+'-options',input='#'+prefix+'-'+field;
      assert(await viewer.isHidden(input));
      await viewer.click(settings);
      assert(await viewer.isVisible(input));
      await viewer.fill(input,'2');await viewer.press(input,'Tab');
      for(const width of [275,360,560,840,1120])await checkLayout(page,viewer,width,740);
      await viewer.click(settings);
      assert(await viewer.isHidden(input));
      assert.equal(await viewer.inputValue(input),'2');
    }
    await viewer.evaluate(()=>StructureI18n.setLanguage('zh-CN'));
    await viewer.click('#particles-tab');
    assert.equal(await viewer.getAttribute('#inspector-columns','aria-label'),'全部列');
    assert.equal(await viewer.getAttribute('#inspector-columns','aria-pressed'),'true');
    await checkLayout(page,viewer,320,560);
    await viewer.click('#inspector-columns');
    assert(!(await table.locator('th').allTextContents()).includes(field));
    assert.deepEqual(errors,[]);
    console.log('Inspector: compact and complete columns, expanded height, long properties, chart persistence and settings passed.');
  }finally{await browser.close();}
}
run().catch(error=>{console.error(error);process.exitCode=1;});
