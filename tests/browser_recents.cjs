/* Optional end-to-end regression for the saved local board. Three real host
 * processes share one temporary profile. No SSH, plugin update or user files. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {chromium}=require('playwright');
const withDesktopPage=require('./desktop_browser.cjs');

const output=path.resolve(__dirname,'../output/playwright/desktop-tour');
const active='iframe[data-focused]';

function fixtures(home){
  const files=[];
  for(const [folder,xyz] of [
    ['Cu surface','3\nsurface\nCu 0 0 0\nCu 2.4 0 0\nO 1.2 0 1.6\n'],
    ['水溶液','3\nwater\nO 0 0 0\nH .96 0 0\nH -.24 0 .93\n'],
    ['private','2\nprivate\nC 0 0 0\nO 0 0 1.1\n']
  ]){
    const file=path.join(home,folder,'run 01','frame.xyz');
    fs.mkdirSync(path.dirname(file),{recursive:true});
    fs.writeFileSync(file,xyz);files.push({file,xyz});
  }
  return files;
}
async function inspectPictures(frame){
  const images=frame.locator('#recent-items img');
  assert.equal(await images.count(),2,'Expected a cached thumbnail on both cards');
  for(const image of await images.all()){
    await image.scrollIntoViewIfNeeded();
    assert(await image.evaluate(async img=>{
      await img.decode();
      if(!img.src.startsWith('data:image/png;base64,')||img.naturalWidth>400||!img.clientWidth)return false;
      const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
      canvas.width=48;canvas.height=27;ctx.drawImage(img,0,0,48,27);
      const pixels=ctx.getImageData(0,0,48,27).data;
      let occupied=0;
      for(let i=3;i<pixels.length;i+=4)if(pixels[i]>32)occupied++;
      return occupied>10&&occupied<48*27;
    }),'Preview should contain atoms and transparent margins');
  }
}
async function checkWidth(frame){
  assert.deepEqual(await frame.locator('#start-pane,.start-actions button,#recent-structures,#recent-items,.recent-open,#recent-dialog[open]').evaluateAll(elements=>
    elements.filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>el.id||el.className)),[]);
  assert.ok(await frame.locator('#recent-items li').evaluateAll(rows=>rows.every(row=>{
    const bounds=selector=>row.querySelector(selector).getBoundingClientRect();
    const name=bounds('.recent-name'),button=bounds('.recent-more');
    return name.width>0&&button.width>0&&button.right<=innerWidth+1&&button.left>=name.left;
  })),'A narrow window clipped a recent file action');
}
async function checkDismissed(page){
  // close events fire asynchronously after HTMLDialogElement.close().
  await page.waitForFunction(()=>{
    const doc=document.querySelector('iframe[data-focused]')?.contentDocument;
    return doc&&!doc.querySelector('#recent-dialog').open&&!doc.querySelector('#recent-path').value&&
      !doc.querySelector('#recent-host').textContent;
  },null,{timeout:1800});
}
async function phase(page,base,step,files,readHistory){
  const [metal,water,privateFile]=files.map(item=>item.file);
  const frame=page.frameLocator(active);
  const rows=frame.locator('#recent-items li');
  const errors=[],reads=[],records=[];
  const shot=async name=>{
    await page.mouse.move(4,4);
    await page.screenshot({path:path.join(output,'recent-'+name+'.png'),animations:'disabled',scale:'css'});
  };
  let allowFiles=false;
  page.on('pageerror',error=>{errors.push(error.message);console.error(error.message);});
  await page.route('**/*',route=>{
    const request=route.request(),url=request.url();
    if(!url.startsWith(base))return route.abort();
    const endpoint=url.slice(base.length).split('?')[0];
    if(endpoint==='startup')return route.fulfill({json:{}});
    if(endpoint==='update-check')return route.fulfill({json:{update:false}});
    if(endpoint==='recents'&&request.postDataJSON()?.action==='record')records.push(request.postDataJSON().path);
    if(endpoint==='rpc'){
      const rpc=request.postDataJSON();
      if(!allowFiles){
        errors.push('Structure RPC without a user open action: '+rpc.method);
        return route.abort();
      }
      if(rpc.params?.name==='open_structure_path')reads.push(rpc.params.arguments.path);
    }
    if(['restore','connect','integration','bootstrap','path-example','project-link'].includes(endpoint)){
      errors.push('Unexpected '+endpoint);return route.abort();
    }
    return route.continue();
  });
  await page.addInitScript(language=>{
    localStorage.setItem('chemistry.language',language);
    // Inspect the copy button without placing a path on the system clipboard.
    Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.testCopy=text;}}});
  },step===2?'zh-CN':'en');
  const responseFor=action=>page.waitForResponse(r=>r.url()===base+'recents'&&
    (r.request().postDataJSON()?.action||'list')===action);
  const change=async(action,perform)=>{
    const response=responseFor(action);
    await perform();
    const result=await response;
    assert.equal(result.status(),200,'Recent board response for '+action);
    return result.json();
  };
  const open=async(file,click,expectRecord=true)=>{
    allowFiles=true;
    try{
      const perform=click||(()=>page.evaluate(file=>window.atomLensOpenPaths([file]),file));
      if(expectRecord){
        const result=await change('record',perform);
        assert.equal(result.item.path,file);
      }else await perform();
      await frame.locator('body.has-structure').waitFor();
    }finally{allowFiles=false;}
  };
  const menu=async()=>{
    if(!await frame.locator('#file-menu[open]').count())await page.click('[data-menu=file-menu]');
    await frame.locator('#keep-recent').waitFor();
  };
  const home=async()=>{
    await menu();await frame.locator('#show-recent').click();
    await frame.locator('#recent-structures').waitFor();
  };
  const closeModel=async()=>{
    const tab=page.locator('#tabs .structure-tab').filter({hasText:'frame.xyz'});
    await tab.hover();
    assert.equal(await tab.locator('.tab-icon').evaluate(node=>getComputedStyle(node).opacity),'1');
    await tab.locator('.tab-icon').click();
    await tab.waitFor({state:'detached'});
  };
  const checkClosed=async(file,expected)=>{
    await page.click('#tab-search');
    await page.fill('#tab-query','frame.xyz');
    const paths=await page.locator('#tab-results .finder-tab small').allTextContents();
    assert.equal(paths.length,expected?1:0,'Incorrect number of saved tabs after a history edit');
    if(expected)assert.ok(paths[0].includes(file));
    await page.click('#tab-finder-close');
    await page.locator('#tab-finder').waitFor({state:'hidden'});
  };
  const history=await change('list',()=>page.goto(base));
  await frame.locator('#start-pane').waitFor();
  if(step===1){
    assert.deepEqual(history.items,[]);
    assert.ok(await frame.locator('#recent-structures').isHidden());
    await open(metal);
    const metalTab=await page.locator(active).getAttribute('id');
    assert.ok(metalTab);
    await open(water);await home();
    // The local history route must not hand file names to ordinary web requests.
    const denied=await page.request.post(base+'recents',{data:{action:'list'}});
    assert.equal(denied.status(),403);
    assert.ok(!(await denied.text()).includes('frame.xyz'));
    assert.deepEqual(await frame.locator('.recent-name').allTextContents(),['frame.xyz','frame.xyz']);
    assert.deepEqual(await frame.locator('.recent-directory').allTextContents(),['水溶液/run 01','Cu surface/run 01']);
    await inspectPictures(frame);await checkWidth(frame);await shot('grid');
    const actions=frame.locator('.start-actions button');
    const positions=()=>actions.evaluateAll(nodes=>nodes.map(el=>[el.offsetLeft,el.offsetTop,el.offsetWidth,el.offsetHeight]));
    const resting=await positions();
    assert.equal(resting.length,3);
    assert(resting.every(([,top,,height])=>top===resting[0][1]&&height===resting[0][3]));
    for(const action of await actions.all()){
      await action.hover();
      assert.deepEqual(await positions(),resting,'Hover changed the home layout');
      assert(await action.locator('svg').evaluate(el=>el.getBBox().width>0),'Missing home icon');
    }
    assert.equal(await frame.locator('.recent-modes button[aria-pressed=true]').getAttribute('id'),'recent-grid');
    assert.deepEqual(readHistory().items.map(item=>item.path),[water,metal]);
    await change('record',()=>rows.nth(1).locator('.recent-open').click());
    assert.equal(await page.locator(active).getAttribute('id'),metalTab,'Reopening an existing tab created another viewer');
    assert.deepEqual(reads,[metal,water],'Reopening an existing tab reread the file');
    await home();
    assert.equal(await rows.first().locator('.recent-open').getAttribute('title'),'Local · '+metal);
    await rows.first().locator('.recent-more').click();
    assert.equal(await frame.locator('#recent-path').inputValue(),metal);
    await frame.locator('#recent-copy').click();
    assert.equal(await page.evaluate(()=>window.testCopy),metal);
    await frame.locator('#recent-cancel').click();
    await checkDismissed(page);
    await change('layout',()=>frame.locator('#recent-list').click());
    await frame.locator('#recent-list[aria-pressed=true]').waitFor();
    assert.equal(await frame.locator('#recent-grid').getAttribute('aria-pressed'),'false');
    assert.deepEqual(await positions(),resting,'Changing recents layout moved the home buttons');
    assert.equal(readHistory().layout,'list');
    assert.equal(readHistory().items.length,2);
  }else if(step===2){
    assert.equal(history.layout,'list');
    await frame.locator('#recent-items[data-layout=list] .recent-open').first().waitFor();
    assert.equal(await rows.count(),2);
    assert.deepEqual(reads,[],'Startup should not open the last structure');
    assert.deepEqual(await frame.locator('.recent-directory').allTextContents(),[metal,water].map(file=>path.dirname(file)));
    await checkWidth(frame);
    await page.setViewportSize({width:320,height:540});
    await checkWidth(frame);
    await change('layout',()=>frame.locator('#recent-grid').click());
    await page.setViewportSize({width:1040,height:680});
    await inspectPictures(frame);
    await shot('dark');
    await page.setViewportSize({width:386,height:610});
    await checkWidth(frame);await shot('compact');
    await rows.last().locator('.recent-more').click();
    assert.equal(await frame.locator('#recent-path').inputValue(),water);
    await checkWidth(frame);
    await change('remove',()=>frame.locator('#recent-remove').click());
    await rows.nth(1).waitFor({state:'detached'});
    await checkDismissed(page);
    assert.deepEqual(readHistory().items.map(item=>item.path),[metal]);
    await frame.locator('#recent-clear').click();
    await frame.locator('#recent-cancel').click();
    assert.equal(await rows.count(),1);
    await page.setViewportSize({width:980,height:620});
    await open(metal,()=>rows.first().locator('.recent-open').click());
    assert.deepEqual(reads,[metal]);
    await menu();await frame.locator('#keep-recent').click();
    await frame.locator('#recent-cancel').click();
    assert.equal(readHistory().enabled,true);
    await page.click('#new-tab');
    await frame.locator('#recent-structures').waitFor();
    await closeModel();await checkClosed(metal,true);
    await menu();await frame.locator('#keep-recent').click();
    await change('enable',()=>frame.locator('#recent-confirm').click());
    assert.deepEqual(readHistory().items,[]);
    assert.equal(readHistory().enabled,false);
    await frame.locator('#recent-structures').waitFor({state:'hidden'});
    await checkClosed(metal,false);
    await open(privateFile,null,false);
    await menu();
    assert.ok(!await frame.locator('#keep-recent').isChecked());
    assert.ok(await frame.locator('#show-recent').isHidden());
    assert.deepEqual(records,[metal],'Disabled history recorded another file');
    assert.deepEqual(reads,[metal,privateFile]);
    assert.ok(await page.locator('iframe').evaluateAll(frames=>frames.every(el=>
      !el.contentDocument.querySelector('#recent-items li'))),'Disabled history retained hidden cards');
    await page.click('[data-menu=file-menu]');
    await closeModel();await checkClosed(privateFile,false);
  }else{
    assert.equal(history.enabled,false);
    assert.deepEqual(history.items,[]);
    assert.ok(await frame.locator('#recent-structures').isHidden());
    await menu();
    assert.ok(!await frame.locator('#keep-recent').isChecked());
    await change('enable',()=>frame.locator('#keep-recent').click());
    if(await frame.locator('#file-menu[open]').count())await page.click('[data-menu=file-menu]');
    assert.deepEqual(readHistory().items,[],'Enabling history resurrected deleted paths');
    await open(water);await home();
    await closeModel();await checkClosed(water,true);
    await rows.first().locator('.recent-more').click();
    await change('remove',()=>frame.locator('#recent-remove').click());
    await frame.locator('#recent-structures').waitFor({state:'hidden'});
    await checkClosed(water,false);
    await open(water);await home();
    await closeModel();await checkClosed(water,true);
    await frame.locator('#recent-clear').click();
    await change('clear',()=>frame.locator('#recent-confirm').click());
    await frame.locator('#recent-structures').waitFor({state:'hidden'});
    await checkClosed(water,false);
    assert.deepEqual(readHistory().items,[]);
    assert.equal(readHistory().enabled,true);
  }
  assert.deepEqual(errors,[]);
}
(async()=>{
  fs.mkdirSync(output,{recursive:true});
  const home=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'lens-recent-')));
  const history=path.join(home,process.platform==='win32'?'AppData/Local':'Library/Application Support','Atom Lens/recent-structures.json');
  const readHistory=()=>JSON.parse(fs.readFileSync(history,'utf8'));
  let browser;
  try{
    browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
    const files=fixtures(home);
    for(const step of [1,2,3]){
      // Simulate an offline volume. Restart and history edits must need no file.
      if(step===2)fs.renameSync(files[1].file,files[1].file+'.offline');
      if(step===3)fs.renameSync(files[1].file+'.offline',files[1].file);
      await withDesktopPage(browser,home,{viewport:{width:1040,height:680},colorScheme:step===2?'dark':'light'},
        (page,base)=>phase(page,base,step,files,readHistory));
    }
    for(const {file,xyz} of files)assert.equal(fs.readFileSync(file,'utf8'),xyz,'History operation changed a source file');
  }finally{
    try{await browser?.close();}finally{fs.rmSync(home,{recursive:true,force:true});}
  }
  console.log('Recent structures: three starts, offline board, thumbnails, paths, local-only access and privacy controls passed.');
})().catch(error=>{
  console.error(error.stack?.replace(/http:\/\/127\.0\.0\.1:\d+\/[^/]+/g,'[test desktop]').slice(0,850));
  process.exitCode=1;
});
