/* Optional Playwright regression for the desktop shell. The native bridges,
 * viewer menus, and paged remote directories are all simulated in-process. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');

const root=path.resolve(__dirname,'..');
const output=path.join(root,'output/playwright/desktop-polish');
const read=name=>fs.readFileSync(path.join(root,name),'utf8');
const shell=require('./desktop_source.cjs')
  .replace('<!--desktop-icons-->',read('plugin/web/ui-icons.svg'))
  .replace('<!--about-->',read('native/about.html'))
  .replace(/brand:(codex|antigravity|deepseek)/g,(_,id)=>
    'data:image/svg+xml;base64,'+Buffer.from(read('native/brands/'+id+'.svg')).toString('base64'));
const assets={
  'theme.css':read('plugin/web/theme.css'),
  'theme.js':read('plugin/web/theme.js'),
  'i18n.js':read('plugin/web/i18n.js').replace('/*__LOCALES__*/{}',read('plugin/web/locales.json'))
};
const controls=['workspace-menu','file-menu','view-menu','analysis-menu','export-menu','interface-settings'];
const buttons=['desktop-tools','browse','open-empty','open-file','local-open','servers','show-about','show-guide','window-shot','manage-plugins','orientation-key'];
const viewer='<!doctype html><style>section{position:fixed;right:var(--menu-right);width:min(324px,100vw - 16px);height:100px}</style><main><header>'+
  controls.map(id=>'<details class="header-menu" id="'+id+'" '+(id==='analysis-menu'?'hidden':'')+'><summary hidden></summary><section></section></details>').join('')+
  '</header><div hidden>'+buttons.map(id=>'<button id="'+id+'"></button>').join('')+
  ['snapshot-destination','animation-destination','orientation'].map(id=>'<select id="'+id+'"><option></option></select>').join('')+'</div></main>';
const local={host:'本地',session:'local',remote:false};
const profiles=['cluster-a','cluster-b','workspace-long-name-with-an-alias'].map(host=>({host,name:host,id:host,config:'~/.ssh/config',python:'python3'}));
const connections=[local,...profiles.map(profile=>({profile,host:profile.host,session:profile.host,remote:true}))];

async function verify(page,platform,language){
  const errors=[],requests=[];
  page.setDefaultTimeout(4500);
  page.on('pageerror',error=>{errors.push(error.message);console.error(error);});
  await page.route('**/*',async route=>{
    const request=route.request(),name=new URL(request.url()).pathname.slice(1);
    if(!name||name==='widget')return route.fulfill({contentType:'text/html',body:name?viewer:shell});
    if(name in assets)return route.fulfill({contentType:name.endsWith('.css')?'text/css':'text/javascript',body:assets[name]});
    if(name==='app-icon.png')return route.fulfill({path:path.join(root,'design/app-icon.png')});
    if(name==='state')return route.fulfill({json:{...local,connections,preferences:{automaticUpdates:false}}});
    if(name==='guide'||name==='startup'||name==='appearance')return route.fulfill({json:{seen:true}});
    if(name==='hosts')return route.fulfill({json:{hosts:['hpc','test-host'],config:'~/.ssh/config',codexHosts:[{name:'Analysis',host:'analysis'}]}});
    if(name==='profiles')return route.fulfill({json:{profiles}});
    if(name==='diagnostics')return route.fulfill({json:{version:'dev',engine:'test',code:'',report:'Atom Lens · Example report'}});
    if(name==='location')return route.fulfill({json:{directory:'/simulation'}});
    if(name==='rpc'){
      const {session,method,params}=request.postDataJSON();
      assert.equal(method,'atomlens/list-directory');
      requests.push([session,params.path,params.offset]);
      const files=params.offset?['Delta.xyz']:['water','run.lammpstrj.gz','α-Surface.extxyz','Molecule.pdb'];
      const entries=files.map(name=>({name,path:params.path+'/'+name,directory:name==='water'}));
      return route.fulfill({json:{entries,path:params.path,parent:'/',next:params.offset?null:files.length}});
    }
    throw Error('Unexpected route: '+name);
  });
  await page.addInitScript(({platform,language})=>{
    if(platform==='mac')window.webkit={messageHandlers:{atomLens:{postMessage:message=>{
      if(message.id)queueMicrotask(()=>window.atomLensNativeResult(message.id,{language}));
    }}}};
    else window.atomLensDesktop={invoke:async()=>({language})};
  },{platform,language});
  const shot=async name=>page.screenshot({path:path.join(output,platform+'-'+name+'.png')});
  const checkWidth=async selectors=>assert.deepEqual(await page.evaluate(selectors=>
    [...document.querySelectorAll(selectors)].filter(element=>element.clientWidth&&element.scrollWidth>element.clientWidth+1)
      .map(element=>element.id||element.className),selectors),[],'Unexpected horizontal overflow in '+selectors);
  await page.goto('https://atom-lens.test/');
  await page.waitForSelector('[data-menu=view-menu]:enabled');
  const analysis=page.locator('[data-menu=analysis-menu]');
  assert.ok(await analysis.isHidden());
  await page.evaluate(()=>activeViewer().frame.contentDocument.getElementById('analysis-menu').hidden=false);
  await analysis.click();
  await page.waitForSelector('[data-menu=analysis-menu][aria-expanded=true]');
  await page.evaluate(()=>activeViewer().frame.contentDocument.getElementById('analysis-menu').hidden=true);
  await analysis.waitFor({state:'hidden'});
  assert.equal(await analysis.getAttribute('aria-expanded'),'false');
  await page.evaluate(()=>addStructure('local','trajectory.extxyz',null,'atomlens/import',{}));
  await page.evaluate(()=>addStructure('cluster-b','trajectory.extxyz',null,'atomlens/import',{}));
  await page.waitForFunction(()=>[...viewers.values()].every(item=>item.controls));
  await page.evaluate(()=>activeViewer().frame.contentDocument.getElementById('analysis-menu').hidden=false);
  await analysis.waitFor({state:'visible'});
  await page.locator('.structure-tab').first().locator('.tab-name').click();
  assert.ok(await analysis.isHidden());
  await page.locator('.structure-tab').last().locator('.tab-name').click();
  assert.ok(await analysis.isVisible());
  for(const [width,height] of [[1100,700],[620,440],[500,560],[386,620],[320,560]]){
    await page.setViewportSize({width,height});
    await checkWidth('#tab-strip,#workspace-tools');
    await page.waitForFunction(()=>{
      const strip=document.querySelector('#tabs').getBoundingClientRect();
      const tab=document.querySelector('.structure-tab[data-active]').getBoundingClientRect();
      return tab.left>=strip.left-1&&tab.right<=strip.right+1;
    });
    await analysis.click();
    assert.ok(await page.evaluate(()=>{
      const frame=activeViewer().frame,rect=frame.contentDocument.querySelector('#analysis-menu section').getBoundingClientRect();
      return rect.left>=7&&rect.right<=frame.clientWidth-7;
    }),'Menu clipped at '+width);
    await page.keyboard.press('Escape');
    await page.locator('[data-menu=workspace-menu]').click();
    await page.click('#server-list button[value="saved:cluster-a"]');
    assert.equal(await page.locator('#server-list button[aria-pressed=true]').getAttribute('value'),'saved:cluster-a');
    await checkWidth('#server-dialog,.server-grid,.server-fields,.server-footer,.server-footer .actions');
    if(width>=620){
      assert.equal(await page.locator('#check').evaluate(el=>el.offsetTop),
        await page.locator('#connect').evaluate(el=>el.offsetTop),'Primary action wraps on the desktop');
    }
    await shot('server-'+width);
    await page.click('#server-advanced summary');
    await page.fill('#ssh-python','/example/bin/python3');
    await checkWidth('#server-dialog,.server-advanced');
    await page.click('#server-advanced summary');
    await page.click('#server-close');
    await page.evaluate(()=>window.atomLensAbout());
    await checkWidth('#about,#about-home');
    await page.click('#about-diagnose');
    await checkWidth('#about-report,.report-actions');
    await page.keyboard.press('Escape');
    assert.ok(await page.isVisible('#about-home'));
    await page.keyboard.press('Escape');
  }
  await page.setViewportSize({width:620,height:440});
  await page.click('#new-tab',{modifiers:['Shift']});
  await page.waitForSelector('#files input');
  const count=requests.length;
  await page.check('#files input >> nth=0');
  await page.keyboard.press(platform==='mac'?'Meta+f':'Control+f');
  assert.ok(await page.locator('#browser-filter').evaluate(input=>input===document.activeElement));
  await page.fill('#browser-filter','XYZ');
  assert.equal(await page.locator('#files li:visible').count(),1);
  assert.equal(requests.length,count,'Filtering sent an SSH request');
  await page.fill('#browser-filter','Delta');
  assert.ok(await page.isHidden('#browser-no-match'),'The server still has unloaded rows');
  await page.click('#files .file-tree-more');
  await page.waitForFunction(()=>document.querySelector('#browser-filter-count').textContent==='1 / 5');
  await page.fill('#browser-filter','XYZ');
  await page.waitForFunction(()=>document.querySelector('#browser-filter-count').textContent==='2 / 5');
  assert.equal(await page.locator('#files li:visible').count(),2);
  await shot('browser-filter');
  await page.fill('#browser-filter','missing');
  assert.ok(await page.isVisible('#browser-no-match'));
  await page.keyboard.press('Escape');
  assert.ok(await page.isVisible('#browser-dialog'));
  assert.ok(await page.isHidden('#browser-filterbar'));
  assert.equal(await page.evaluate(()=>document.activeElement.id),'browser-find');
  assert.equal(await page.locator('#files input:checked').count(),1);
  await page.click('#browser-find');
  await page.fill('#browser-filter','water');
  await page.click('#files li:visible .file-browser-entry');
  await page.waitForFunction(()=>document.querySelector('#directory').value.endsWith('/water'));
  assert.ok(await page.isHidden('#browser-filterbar'));
  await page.click('#browser-find');
  await page.fill('#browser-filter','gz');
  assert.equal(await page.locator('#browser-locations button').count(),1);
  await page.click('#browser-locations [value="cluster-b"]');
  await page.fill('#location-search','CLUSTER');
  await page.keyboard.press('ArrowDown');
  assert.equal(await page.evaluate(()=>document.activeElement.value),'cluster-b','Current source stays at the top');
  await page.keyboard.press('ArrowDown');
  assert.equal(await page.evaluate(()=>document.activeElement.value),'cluster-a');
  assert.ok(await page.isVisible('#browser-filterbar'),'Moving focus changed the session');
  await page.keyboard.press('Enter');
  await page.waitForSelector('#files input');
  assert.ok(await page.isHidden('#browser-filterbar'));
  assert.ok(await page.isDisabled('#browser-open'));
  await page.setViewportSize({width:386,height:620});
  await checkWidth('#browser-dialog,.file-list,.file-browser-toolbar,#files');
  await shot('browser-narrow');
  await page.keyboard.press('Escape');
  await page.evaluate(()=>window.atomLensGuide());
  await page.waitForSelector('#guide[open] #guide-welcome:visible');
  await checkWidth('#guide,#guide header,#guide-steps,#guide footer');
  assert.ok(await page.locator('#guide').evaluate(el=>el.getBoundingClientRect().bottom<=innerHeight));
  await page.keyboard.press('Escape');
  assert(await page.isHidden('#guide'));
  assert.deepEqual(errors,[]);
}
(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({channel:'chrome'});
  try{
    for(const [platform,language,colorScheme] of [['mac','en','light'],['windows','zh','dark']]){
      const page=await browser.newPage({colorScheme});
      await verify(page,platform,language);await page.close();
    }
    console.log('Desktop layout: menu lifecycle, responsive dialogs, filtering, paging, keyboard and selection passed.');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
