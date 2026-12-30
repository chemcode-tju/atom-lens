/* Optional Chrome/Playwright check of the shared display panel. Only an in-memory
 * host and the bundled viewer are loaded. No user preferences or network service. */
'use strict';
const assert=require('node:assert/strict');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'..');
const widget=execFileSync('python3',[],{
  cwd:path.join(root,'plugin'),input:'import server\nprint(server.widget_html())\n',
  env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'},encoding:'utf8',maxBuffer:8000000
});
const host='<!doctype html><body style="margin:0"><iframe src="/viewer" style="width:100%;height:100vh;border:0;display:block"></iframe>'+
  '<script>addEventListener("message",e=>{if(e.data.method==="ui/initialize")e.source.postMessage('+
  '{jsonrpc:"2.0",id:e.data.id,result:{hostCapabilities:{atomLensTabs:true},hostContext:{atomLensLanguage:"en"}}},location.origin)})</script>';
const protein=[
  'ATOM      1  N   GLY A   1       0.000   0.000   0.000  1.00  5.00           N',
  'ATOM      2  CA  GLY A   1       1.450   0.000   0.000  1.00  5.00           C',
  'ATOM      3  C   GLY A   1       2.010   1.400   0.000  1.00  5.00           C',
  'ATOM      4  O   GLY A   1       2.460   1.900   1.020  1.00  5.00           O',
  'ATOM      5  N   ALA A   2       2.100   2.040  -1.000  1.00  5.00           N',
  'ATOM      6  CA  ALA A   2       2.600   3.410  -1.110  1.00  5.00           C',
  'ATOM      7  C   ALA A   2       4.120   3.500  -1.040  1.00  5.00           C',
  'ATOM      8  O   ALA A   2       4.520   4.650  -1.010  1.00  5.00           O',
  'HETATM    9  O   HOH A 102       9.000   7.000   6.000  1.00  5.00           O'
].join('\n');

async function verify(){
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const page=await browser.newPage({viewport:{width:850,height:680},reducedMotion:'reduce'}),errors=[];
    page.on('pageerror',err=>errors.push(err.message));
    await page.route('**/*',route=>route.fulfill({contentType:'text/html',body:route.request().url().endsWith('/viewer')?widget:host}));
    await page.goto('https://lens-display.localhost/');
    const frame=page.frames()[1];
    await frame.waitForFunction(()=>typeof desktopTabs!=='undefined'&&desktopTabs);
    await frame.evaluate(()=>document.body.classList.add('desktop-viewer'));
    const settle=()=>frame.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    const fold=id=>frame.locator('#view-card button[aria-controls="'+id+'"]');
    const load=async(name,text)=>{
      await frame.evaluate(()=>{$('view-menu').open=false;});
      const file=text?{name,mimeType:'text/plain',buffer:Buffer.from(text)}:path.join(root,'examples',name);
      await frame.setInputFiles('#file-picker',file);
      await frame.waitForFunction(()=>doc?.count>0&&!loading&&!!activeRecord);
      await frame.evaluate(()=>{$('view-menu').open=true;});
      await settle();
    };
    const inside=async()=>{
      await settle();
      const result=await frame.locator('#view-card').evaluate(el=>{
        const box=el.getBoundingClientRect();
        return {overflow:el.scrollWidth-el.clientWidth,visible:box.x>=0&&box.y>=0&&
          box.right<=innerWidth+1&&box.bottom<=innerHeight+1,height:el.scrollHeight};
      });
      assert(result.visible&&result.overflow<=1,JSON.stringify(result));
      return result.height;
    };

    await load('aqueous-interface.extxyz');
    assert(await inside()<400,'A normal aqueous scene should fit without a long controls list');
    for(const id of ['style','palette','radius-scale','labels','cell','wrap','hbonds','lighting','solvent-mode','ion-enabled']){
      assert(await frame.isVisible('#'+id),id+' should be available immediately');
    }
    assert(!await frame.isVisible('#show-elements'));
    await frame.locator('#element-list button').first().click();
    assert(await frame.isVisible('#show-elements'));
    await frame.click('#show-elements');
    assert.equal(await frame.evaluate(()=>displayState.hiddenElements.size),0);
    await fold('atom-display').press('Space');
    assert.equal(await fold('atom-display').getAttribute('aria-expanded'),'false');
    await frame.evaluate(()=>{selection=[0,1,2];selectionChanged();});
    assert.equal(await fold('atom-display').getAttribute('aria-expanded'),'true');
    assert.match(await frame.textContent('#display-scope'),/3/);
    assert(await frame.isVisible('#atom-visible')&&!await frame.isVisible('#element-list'));
    await frame.selectOption('#radius-scale','1.25');
    assert.deepEqual(await frame.evaluate(()=>[atomDefaults.scale,displayState.overrides.get(0).scale]),[1,1.25]);
    await frame.click('#scope-clear');
    assert.equal(await frame.inputValue('#radius-scale'),'mixed');
    await frame.click('#reset-display');
    assert.equal(await frame.inputValue('#radius-scale'),'1');

    await frame.click('#cell-edges>summary');await frame.click('#cell-dashed');
    await frame.click('#cell-repeat>summary');
    assert(!await frame.isVisible('#cell-width'),'Only one detailed lattice editor needs to be open');
    await frame.click('[data-repeat="221"]');
    assert.equal(await frame.evaluate(()=>views.images.total),4);
    await fold('scene-display').press('Enter');
    assert(!await frame.isVisible('#cell')&&await frame.isVisible('#lighting'));
    await frame.click('#lighting');
    await frame.evaluate(async()=>{
      const samples=[...document.querySelectorAll('.choice-menu [data-lighting]')];
      const styles=samples.map(option=>getComputedStyle(option,'::before'));
      const src=styles[0].backgroundImage.slice(5,-2);
      if(!src.startsWith('data:image/png;base64,'))throw Error('Lighting samples should be embedded offline');
      const strip=new Image();strip.src=src;await strip.decode();
      if(strip.naturalWidth!==strip.naturalHeight*samples.length)throw Error('Wrong lighting strip length');
      const targets=Object.keys(StructureScene.lights);
      if(samples.some((option,index)=>option.dataset.lighting!==targets[index]||
        parseFloat(styles[index].backgroundPositionX)!==100*index/(targets.length-1)))throw Error('Lighting samples out of order');
    });
    await frame.click('.choice-menu [data-lighting=porcelain]');
    await fold('scene-display').click();
    assert(await frame.isChecked('#cell-dashed'));
    assert.equal(await frame.evaluate(()=>views.images.total),4);
    await frame.click('[data-repeat="111"]');await frame.click('#cell-repeat>summary');
    await fold('water-display').click();
    await frame.selectOption('#solvent-mode','gel');
    assert.equal(await fold('water-display').getAttribute('aria-expanded'),'true');
    await frame.waitForFunction(()=>views?.solvent?.count>0);
    await frame.click('#solvent-options [data-color="#37c7ac"]');
    await frame.check('#ion-enabled');
    assert(await frame.isVisible('#ion-options'));
    await fold('water-display').click();
    assert(!await frame.isVisible('#ion-options')&&await frame.isVisible('#solvent-mode'));
    await fold('water-display').click();
    assert(await frame.isChecked('#ion-enabled'));
    assert.equal(await frame.inputValue('#solvent-color'),'#37c7ac');
    await frame.uncheck('#ion-enabled');
    for(const [width,height,mode,lang] of [[276,430,'dark','en'],[242,340,'light','zh-CN'],[370,470,'dark','zh-CN'],[900,690,'light','en']]){
      await page.setViewportSize({width,height});
      await frame.evaluate(({mode,lang})=>{chemistryTheme.apply({...chemistryTheme.read(),mode});StructureI18n.setLanguage(lang);},{mode,lang});
      await inside();
      await frame.click('#cell-edges>summary');
      await inside();await frame.click('#cell-edges>summary');
    }
    await load('property-wave.extxyz');
    assert(!await frame.isVisible('#hbonds')&&!await frame.isVisible('#solvent-field'));
    assert(await frame.isVisible('#cell')&&await frame.isVisible('#cell-repeat'));
    await load('protein.pdb',protein);
    assert(await frame.isVisible('#protein-color')&&!await frame.isVisible('#palette'));
    await frame.selectOption('#protein-color','element');
    assert(await frame.isVisible('#palette'));
    await fold('protein-display').click();
    assert(!await frame.isVisible('#protein-color')&&await frame.isVisible('#style'));
    await load('plain.xyz','2\nno cell\nC 0 0 0\nF 2 1 2\n');
    assert(!await frame.isVisible('#protein-controls')&&!await frame.isVisible('#cell')&&!await frame.isVisible('#wrap'));
    assert(await frame.isVisible('#lighting')&&await inside()<240);
    assert.deepEqual(errors,[]);
    console.log('Display: context, local scope, keyboard folds, lattice, water, proteins and narrow panes passed.');
  }finally{await browser.close();}
}
verify().catch(error=>{console.error(error);process.exitCode=1;});
