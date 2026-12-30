/* Isolated desktop server, real browser, Python worker and WebGL viewer. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const withDesktopPage=require('./desktop_browser.cjs');
const {chromium}=require('playwright');
const examples=path.resolve(__dirname,'../examples'),folder=path.join(examples,'analysis');
const output=path.resolve(__dirname,'../output/playwright/analysis-scripts');
const active='iframe[data-focused]';
const shots=async(page,name)=>page.screenshot({path:path.join(output,name+'.png')});

async function exercise(page,base){
  const errors=[],reports=[];
  page.on('pageerror',error=>{errors.push(error.message);console.error(error);});
  await page.route('**/*',async route=>{
    const request=route.request(),url=request.url();
    if(!url.startsWith(base))return route.abort();
    const routeName=url.slice(base.length);
    if(routeName==='update-check')return route.fulfill({json:{update:false}});
    if(['project','connect','bootstrap','restore','integration'].includes(routeName))return route.abort();
    if(routeName==='rpc'){
      const {session,method,params}=request.postDataJSON();
      if(session==='cluster-a'&&method==='atomlens/list-directory'){
        assert.equal(params.includeSizes,true);
        const dir=params.path==='~'?'/work':params.path;
        const entries=['production','coords.extxyz','md.lammpstrj.gz','neb.lens.json'].map((name,i)=>({
          name,path:dir+'/'+name,directory:!i,size:i?i*1048576:undefined
        }));
        return route.fulfill({json:{entries,path:dir,parent:'/work',next:null}});
      }
    }
    return route.continue();
  });
  page.on('response',async response=>{
    if(response.url()===base+'analysis-scripts'&&response.request().postDataJSON().action==='run'){
      reports.push(await response.json());
    }
  });
  await page.goto(base);
  await page.evaluate(()=>StructureI18n.setLanguage('en'));
  const viewer=page.frameLocator(active);
  await viewer.locator('#start-pane').waitFor();
  await page.locator('[data-menu=interface-settings]:enabled').waitFor();
  await page.evaluate(async()=>{
    state.connections.push({remote:true,session:'cluster-a',host:'cluster-a',profile:{host:'cluster-a'}});
    lastDirectories.set('cluster-a','/work/runs');
    await showBrowser('cluster-a');
  });
  await page.locator('#files input').first().check();
  assert.match(await page.locator('#files').innerText(),/1(\.0)? MiB/);
  await page.locator('#crumbs button[title="/work"]').click();
  await page.locator('#files input[value="/work/coords.extxyz"]').check();
  assert.equal(await page.locator('#browser-selection button').count(),2);
  assert.deepEqual(await page.locator('#browser-selection button').allTextContents(),['runs/coords.extxyz','work/coords.extxyz']);
  await page.locator('#browser-back').click();
  await page.locator('#files input[value="/work/runs/coords.extxyz"]').waitFor();
  assert(await page.locator('#files input').first().isChecked());
  await page.locator('#browser-forward').click();
  await page.locator('#files input[value="/work/coords.extxyz"]').waitFor();
  await page.locator('#browser-selection button').first().click();
  assert.equal(await page.locator('#browser-selection button').count(),1);
  await page.keyboard.press('Control+l');
  assert(await page.locator('#directory').evaluate(input=>document.activeElement===input));
  await page.keyboard.press('Escape');
  assert(await page.locator('#browser-dialog').isVisible());
  await page.locator('#browser-selection button').click();
  assert.equal(await page.locator('#browser-analysis').innerText(),'Analyze folder');
  await page.locator('#browser-analysis').click();
  await page.waitForSelector('#script-run:enabled');
  assert.equal(await page.inputValue('#script-path'),'/work');
  assert.equal(await page.locator('#script-locations [aria-pressed=true]').getAttribute('value'),'cluster-a');
  await page.click('#script-browse');
  await page.click('#files button.file-browser-entry');
  await page.waitForFunction(()=>directoryPage?.path==='/work/production');
  await page.click('#browser-folder');
  assert.equal(await page.inputValue('#script-path'),'/work/production');
  await page.locator('#script-locations button').first().click();
  assert.equal(await page.inputValue('#script-path'),'');
  assert(await page.isDisabled('#script-run'));
  await page.click('[data-id="examples.ionic-steps"]');
  await page.click('#script-locations [value="cluster-a"]');
  await page.click('#script-browse');
  await page.locator('#files input').first().check();
  await page.locator('#files input').last().check();
  assert.equal(await page.locator('#files input:checked').count(),1);
  await page.click('#browser-open');
  assert.match(await page.inputValue('#script-path'),/neb\.lens\.json$/);
  await page.click('#scripts-close');
  const waitName=async name=>page.waitForFunction(name=>{
    const ctx=activeViewer();
    return ctx.label===name&&ctx.frame.contentWindow.atomLensAnalysis?.available();
  },name);
  async function open(name){
    await page.evaluate(path=>window.atomLensOpenPaths([path]),path.join(folder,name));
    await waitName(path.basename(name));
  }
  async function library(name,file=false){
    await page.locator('[data-menu='+(file?'file':'analysis')+'-menu]').click();
    await viewer.locator(file?'#file-scripts':'#analysis-scripts').click();
    await page.locator('#scripts-list button').filter({hasText:name}).first().click();
  }
  async function run(input){
    if(input)await page.fill('#script-path',input);
    const start=reports.length;
    await page.click('#script-run');
    await page.waitForFunction(()=>!$('scripts').open||$('scripts-status').classList.contains('error'));
    assert.equal(await page.locator('#scripts').isVisible(),false,await page.locator('#scripts-status').textContent());
    assert.equal(reports.length,start+1);
    return reports.at(-1);
  }
  const frame=async n=>page.waitForFunction(n=>{
    const win=activeViewer().frame.contentWindow;
    return win.document.getElementById('frame-number').value===String(n)&&win.document.getElementById('linked-frame').value===String(n);
  },n);
  await library('NEB',true);
  await page.locator('#script-file').setInputFiles({name:'dryrun.py',mimeType:'text/x-python',buffer:Buffer.from(
    'analysis_id="test.no-run"\ntitle="Dry run"\nversion="1"\nmode="file"\ndescription="Only inspect"\nraise RuntimeError("never run")\ndef analyze(ctx): pass\n')});
  await page.locator('#script-trust').waitFor();
  assert(await page.locator('#script-run').isDisabled());
  await page.click('#script-cancel');
  await page.locator('#scripts-list button').filter({hasText:'NEB'}).click();
  const neb=await run(path.join(folder,'neb'));
  await waitName('examples.neb-path.lens.json');
  const canvas=viewer.locator('#linked-canvas');
  await canvas.waitFor();
  assert.equal(neb.frames.length,5);
  const rect=await canvas.boundingBox();
  await canvas.click({position:{x:rect.width*.43,y:13}});
  await frame(3);
  assert.match(await viewer.locator('#linked-frame option:checked').textContent(),/NEB 02/);
  await page.waitForTimeout(280);
  await shots(page,'neb');
  await library('Ionic');
  const ionic=await run(path.join(folder,'OUTCAR'));
  await waitName('examples.ionic-steps.lens.json');
  assert.equal(ionic.frames.length,8);
  await viewer.locator('#linked-warning').waitFor();
  await canvas.click({position:{x:(await canvas.boundingBox()).width-28,y:(await canvas.boundingBox()).height-40}});
  await frame(8);
  await open('interface.extxyz');
  await library('XY occupancy');
  await page.fill('#script-form input','4');
  const occupied=await run();
  const plot=occupied.plots[0];
  assert.equal(plot.values.length,16);
  assert.equal(Math.max(...plot.values),121);
  await canvas.waitFor();
  const size=await canvas.boundingBox();
  await canvas.click({position:{x:size.width*.62,y:10+(size.height-45)*.38}});
  assert.equal(await viewer.locator('#linked-frame option').count(),121);
  await viewer.locator('#linked-next').click();
  await frame(2);
  await viewer.locator('#linked-frame').evaluate(el=>{el.value='87';el.dispatchEvent(new Event('change'));});
  await frame(87);
  await viewer.locator('#linked-prev').click();
  await frame(86);
  await canvas.click({position:{x:80,y:20}});
  assert.equal(await viewer.locator('#linked-frame').inputValue(),'-1');
  assert.equal(await viewer.locator('#frame-number').inputValue(),'86');
  await library('Coordination');
  const sites=await run();
  assert.equal(sites.plots[0].values.length,16*121);
  await library('Proton');
  const proton=await run();
  assert(proton.plots[0].y.some(v=>v<0)&&proton.plots[0].y.some(v=>v>0));
  await viewer.locator('#linked-plot').evaluate(el=>{el.value=String(el.options.length-1);el.dispatchEvent(new Event('change'));});
  await page.waitForTimeout(200);
  await shots(page,'transfer');
  // Use the same data emitted to the native save bridge and re-open through host grants.
  const portable=await viewer.locator('body').evaluate(async()=>{
    const blob=await analysis.linked.portable();
    return blob.text();
  });
  const resultFile=path.join(output,'proton.lens.json');
  const portableReport=JSON.parse(portable);
  assert.equal(portableReport.frames.length,121);
  assert.deepEqual(portableReport.plots,proton.plots);
  fs.writeFileSync(resultFile,portable);
  await open(path.relative(folder,resultFile));
  assert.equal(await viewer.locator('#linked-plot option').count(),2);
  await viewer.locator('#linked-canvas').focus();
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Enter');
  await frame(2);
  await viewer.locator('body').evaluate(async()=>{
    const old=window.atomLensAnalysis.capture();
    const file=new File(['1\\nfoo\\nH 0 0 0\\n'.repeat(old.count)],'other.xyz');
    await openStructure([file]);
    if(old.valid())throw Error('A same-length replacement must invalidate old links');
    let rejected=false;
    try{old.attach({});}catch(error){rejected=error.message.includes('轨迹');}
    if(!rejected)throw Error('A stale analysis was applied to a different trajectory');
  });
  await open('../path-sites.extxyz');
  await library('Adsorbate');
  await page.click('#script-range summary');
  await page.fill('#script-stride','5');
  const co=await run();
  assert.deepEqual(co.plots[0].links,Array.from({length:13},(_,i)=>i*5+1));
  assert(co.plots[0].x[0]>8&&co.plots[0].x.at(-1)<1.5);
  await canvas.focus();
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Enter');
  await frame(6);
  assert.equal(reports.length,6);
  assert.deepEqual(errors,[]);
}
(async()=>{
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'atom-lens-scripts-'));
  fs.mkdirSync(output,{recursive:true});
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    await withDesktopPage(browser,home,{viewport:{width:1100,height:740},locale:'en-US'},async(page,base)=>{
      try{await exercise(page,base);}catch(error){await shots(page,'failure');throw error;}
    });
    console.log('Picker, script review, 6 real Python runs and chart-to-structure navigation passed');
  }finally{await browser.close();fs.rmSync(home,{recursive:true,force:true});}
})().catch(error=>{console.error(error);process.exitCode=1;});
