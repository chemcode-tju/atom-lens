/* Exercise the regular file picker, not the browse dialog opened from a script.
 * Substitute a local directory worker for SSH. Preserve the session in the UI. */
'use strict';
const assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {chromium}=require('playwright');
const withDesktopPage=require('./desktop_browser.cjs');

async function exercise(page,base,folder){
  let local,started=0;
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',async route=>{
    const req=route.request();
    if(!req.url().startsWith(base))return route.abort();
    const name=req.url().slice(base.length);
    if(name==='update-check')return route.fulfill({json:{update:false}});
    if(['project','connect','bootstrap','restore','integration'].includes(name))return route.abort();
    if(name==='analysis-scripts'&&req.postDataJSON().action==='begin')started++;
    if(name==='rpc'){
      const msg=req.postDataJSON();
      if(msg.session==='cluster-a'){
        assert.equal(msg.method,'atomlens/list-directory');
        return route.continue({postData:JSON.stringify({...msg,session:local})});
      }
    }
    await route.continue();
  });
  await page.goto(base);
  const viewer=page.frameLocator('iframe[data-focused]');
  await viewer.locator('#start-pane').waitFor();
  await page.waitForSelector('[data-menu=interface-settings]:enabled');
  local=await page.evaluate(folder=>{
    StructureI18n.setLanguage('en');
    state.connections.push({remote:true,session:'cluster-a',host:'cluster-a',profile:{host:'cluster-a'}});
    lastDirectories.set('cluster-a',folder);
    return localSession();
  },folder);
  const browse=async()=>{
    await page.evaluate(()=>showBrowser('cluster-a'));
    await page.waitForSelector('#files input[aria-label=OUTCAR]');
  };
  const choose=name=>page.locator('#files input[aria-label="'+name+'"]').check();
  const close=async()=>{
    await page.click('#scripts-close');
    await page.waitForSelector('#scripts',{state:'hidden'});
  };
  const ionic='#scripts-list [data-id="examples.ionic-steps"]';
  const checkInput=async(name,session='cluster-a')=>{
    await page.waitForSelector('#script-path');
    assert.equal(await page.inputValue('#script-path'),path.join(folder,name));
    const active='#script-locations [aria-pressed=true], #script-locations[data-compact=true] button';
    assert.equal(await page.getAttribute(active,'value'),session);
  };
  await browse();
  await page.locator('#files label:has(input[aria-label=OUTCAR])').dblclick();
  await checkInput('OUTCAR');
  assert.equal(await page.getAttribute(ionic,'data-match'),'true');
  assert.equal(await page.getAttribute(ionic,'aria-pressed'),'true');
  assert.equal(await page.locator('#scripts-list [data-id="examples.neb-path"]').count(),0);
  assert.equal(await page.getAttribute('#script-server','aria-pressed'),'true');
  assert.match(await page.innerText('#script-run'),/Run on server/i);
  await page.click('#script-desktop');
  await checkInput('OUTCAR');
  assert.match(await page.innerText('#script-run'),/Download and analyze/i);
  await page.click('#script-server');
  await checkInput('OUTCAR');
  assert.equal(started,0);
  await page.click('#script-browse');
  await choose('sample.OUTCAR');
  await page.click('#browser-open');
  await checkInput('sample.OUTCAR');
  const alternate='#scripts-list [data-id="test.alternate"]';
  assert.equal(await page.getAttribute(alternate,'data-match'),'true');
  await page.click(alternate);
  await checkInput('sample.OUTCAR');
  await page.click(ionic);
  await checkInput('sample.OUTCAR');
  await page.locator('#script-locations button').first().click();
  assert.equal(await page.inputValue('#script-path'),'');
  assert(await page.isDisabled('#script-run'));
  await close();

  await page.evaluate(()=>{connectionFor('cluster-a').profile.sftp=true;});
  await browse();
  await page.locator('#files label:has(input[aria-label=OUTCAR])').dblclick();
  await checkInput('OUTCAR');
  assert(await page.isHidden('#script-server'));
  assert.match(await page.innerText('#script-run'),/Download and analyze/i);
  assert.match(await page.innerText('#script-transfer'),/SFTP/);
  await close();
  await page.evaluate(()=>{connectionFor('cluster-a').profile.sftp=false;});

  await browse();
  await page.keyboard.press(process.platform==='darwin'?'Meta+l':'Control+l');
  await page.fill('#directory',path.join(folder,'DOSCAR'));
  await page.press('#directory','Enter');
  await page.waitForSelector('#script-unmatched');
  assert.equal(await page.textContent('#script-file-name'),'DOSCAR');
  assert(await page.isHidden('#script-run'));
  await page.locator('#script-file').setInputFiles({name:'custom.py',mimeType:'text/x-python',buffer:Buffer.from(
    'analysis_id="test.inspect"\ntitle="Density"\nversion="1"\nmode="file"\ndescription="Inspect only"\nfile_patterns="DOSCAR"\nraise RuntimeError("never run")\ndef analyze(ctx): pass\n')});
  await page.waitForSelector('#script-trust');
  assert(await page.isDisabled('#script-run'));
  await page.click('#script-cancel');
  await page.waitForSelector('#script-unmatched');
  await page.click(ionic);
  await checkInput('DOSCAR');
  await close();

  await browse();
  await choose('COLVAR');
  assert(await page.isHidden('#browser-analysis'));
  assert.match(await page.innerText('#browser-open'),/Analyze file/);
  await page.click('#browser-open');
  await checkInput('COLVAR');
  assert(await page.isVisible('#script-current'));
  assert(await page.isDisabled('#script-run'));
  await close();

  await browse();
  await choose('model.xyz');
  assert(await page.isVisible('#browser-analysis'));
  assert.match(await page.innerText('#browser-open'),/Open File/i);
  await choose('COLVAR');
  assert(await page.isHidden('#browser-analysis'));
  assert.match(await page.innerText('#browser-open'),/2/);
  await page.uncheck('#files input[aria-label=COLVAR]');
  await page.click('#browser-analysis');
  await page.waitForSelector('#script-unmatched');
  await page.click(ionic);
  await checkInput('model.xyz');
  await close();

  await viewer.locator('#start-path').click();
  await viewer.locator('#structure-path').fill(path.join(folder,'sample.OUTCAR'));
  await viewer.locator('#path-load').click();
  await checkInput('sample.OUTCAR',local);
  await close();
  await viewer.locator('#path-dialog').waitFor({state:'hidden'});
  await page.evaluate(file=>window.atomLensOpenPaths([file]),path.join(folder,'OUTCAR'));
  await checkInput('OUTCAR',local);
  assert.equal(started,0);
  await page.click('#script-run');
  const canvas=viewer.locator('#linked-canvas');
  await canvas.waitFor();
  assert.equal(started,1);
  await canvas.focus();
  for(let i=0;i<8;i++)await canvas.press('ArrowLeft');
  const readout=viewer.locator('#linked-readout');
  const reference=viewer.locator('#linked-energy');
  assert.equal(await reference.inputValue(),'first');
  assert.match(await readout.innerText(),/-273\.10091 eV/);
  assert.match(await readout.getAttribute('title'),/-273\.10090513/);
  await canvas.press('ArrowRight');
  assert.match(await readout.getAttribute('title'),/-273\.10090514/);
  assert.match(await readout.innerText(),/ΔE −0\.01 μeV/);
  await canvas.press('Enter');
  await page.waitForFunction(()=>activeViewer().frame.contentDocument.getElementById('frame-number').value==='2');
  const original=await canvas.evaluate(async()=> (await analysis.linked.portable()).text());
  await reference.selectOption('pick');
  assert.equal(await reference.inputValue(),'pin');
  assert.match(await readout.innerText(),/ΔE 0 eV/);
  await canvas.press('ArrowLeft');
  assert.match(await readout.innerText(),/ΔE \+0\.01 μeV/);
  await canvas.press('Enter');
  await page.waitForFunction(()=>activeViewer().frame.contentDocument.getElementById('frame-number').value==='1');
  await viewer.locator('#linked-plot').selectOption('1');
  assert(await reference.isHidden());
  await viewer.locator('#linked-plot').selectOption('0');
  assert.equal(await reference.inputValue(),'pin');
  assert.match(await readout.innerText(),/ΔE \+0\.01 μeV/);
  await reference.selectOption('min');
  assert.equal(await canvas.evaluate(async()=> (await analysis.linked.portable()).text()),original);
  await canvas.evaluate(()=>StructureI18n.setLanguage('zh-CN'));
  await reference.selectOption('raw');
  await canvas.press('ArrowRight');
  assert.match(await readout.innerText(),/较前一点 −0\.01 μeV/);
  await canvas.evaluate(()=>StructureI18n.setLanguage('en'));
  await canvas.press('ArrowRight');
  assert.match(await readout.innerText(),/vs prev\. −0\.01 μeV/);
  assert.equal(started,1);
  assert.deepEqual(errors,[]);
}

(async()=>{
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'lens-file-analysis-'));
  const folder=path.join(home,'calculation');
  fs.mkdirSync(folder);
  // An already reviewed file script can offer a second analysis of the same input.
  const library=path.join(home,process.platform==='win32'?'AppData/Local':'Library/Application Support','Atom Lens/analysis-scripts');
  fs.mkdirSync(library,{recursive:true});
  const alternate='analysis_id="test.alternate"\ntitle="Stress"\nversion="1"\nmode="file"\ndescription="Test"\nfile_patterns="*.outcar"\ndef analyze(ctx): pass\n';
  fs.writeFileSync(path.join(library,createHash('sha256').update(alternate).digest('hex')+'.py.txt'),alternate);
  for(const name of ['sample.OUTCAR','DOSCAR','COLVAR','model.xyz'])fs.writeFileSync(path.join(folder,name),'');
  const example=fs.readFileSync(path.resolve(__dirname,'../examples/analysis/OUTCAR'),'utf8');
  let step=0;
  fs.writeFileSync(path.join(folder,'OUTCAR'),example.replace(/-41\.\d+/g,()=>'-273.100905'+(13+step++)));
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    await withDesktopPage(browser,home,{viewport:{width:960,height:680},locale:'en-US'},async(page,base)=>{
      try{await exercise(page,base,folder);}catch(error){
        await page.screenshot({path:path.resolve(__dirname,'../output/playwright/analyze-file/regression.png')});throw error;
      }
    });
    console.log('File analysis routing, script review, source isolation and high precision chart passed');
  }finally{await browser.close();fs.rmSync(home,{recursive:true,force:true});}
})().catch(error=>{console.error(error);process.exitCode=1;});
