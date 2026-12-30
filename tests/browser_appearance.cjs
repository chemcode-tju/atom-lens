/* Optional Chrome test of the real host and viewer. Reuses only the private test
 * profile across host restarts. No installation, network login or updater. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const withDesktopPage=require('./desktop_browser.cjs');
const {chromium}=require('playwright');

const root=path.resolve(__dirname,'..');
const output=path.join(root,'output/playwright/ui-refresh');
const editors=['github','tokyo-night','catppuccin','nord','solarized','atom-one'];
const palettes=['prism','graphite','ocean','jade','pine','iris','amber','clay','rose',...editors];
const settings='[data-menu=interface-settings]';
const active='iframe[data-focused]';

async function withDesktop(browser,home,verify){
  const options={viewport:{width:1080,height:690},colorScheme:'light',locale:'zh-CN'};
  await withDesktopPage(browser,home,options,async(page,base)=>{
    const errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.route('**/*',route=>{
      const url=route.request().url();
      if(!url.startsWith(base))return route.abort();
      const endpoint=url.slice(base.length);
      if(endpoint==='update-check')return route.fulfill({json:{update:false}});
      if(['project','connect','bootstrap','restore','integration'].includes(endpoint)){
        errors.push('Unexpected '+endpoint);return route.abort();
      }
      return route.continue();
    });
    // Keep storage disabled for appearance so desktop persistence and direct
    // cross-frame broadcasts are exercised even on restricted WebViews.
    await page.addInitScript(()=>{
      const write=Storage.prototype.setItem;
      Storage.prototype.setItem=function(key,value){
        if(key==='chemistry.appearance')throw new DOMException('Blocked','SecurityError');
        return write.call(this,key,value);
      };
    });
    await page.goto(base);
    await page.locator(settings+':enabled').waitFor();
    const frame=page.frameLocator(active);
    await frame.locator('#start-pane').waitFor();
    await verify(page,frame);
    assert.deepEqual(errors,[]);
  });
}

async function shot(page,name){
  await page.mouse.move(5,100);
  await page.screenshot({path:path.join(output,name+'.png'),animations:'disabled'});
}
async function persist(page,action){
  const response=page.waitForResponse(r=>r.url().endsWith('/appearance')&&r.request().method()==='POST');
  await action();
  const result=await response;
  assert.equal(result.status(),200);
  await result.finished();
}
async function choose(page,frame,name,value){
  if(name==='uiPalette'){
    const picker=frame.locator('#theme-palette');
    if(await picker.inputValue()!==value)await persist(page,()=>picker.selectOption(value));
    assert.equal(await picker.inputValue(),value);
    return;
  }
  const radio=frame.locator('input[name='+name+'][value="'+value+'"]');
  if(!await radio.isChecked())await persist(page,()=>radio.check());
  assert(await radio.isChecked());
}

async function verifyPalette(page,frame,palette,mode){
  await choose(page,frame,'uiPalette',palette);
  await page.waitForFunction(({palette,mode})=>[document,...Array.from(document.querySelectorAll('iframe'),f=>f.contentDocument)]
    .every(d=>d.documentElement.dataset.uiPalette===palette&&d.documentElement.dataset.theme===mode),{palette,mode});
  const colors=await frame.locator('#open-empty').evaluate(button=>{
    const style=getComputedStyle(button);
    const values=c=>c.match(/[\d.]+/g).slice(0,3).map(v=>Number(v)/255);
    const luminance=c=>values(c).map(n=>n<=.04045?n/12.92:((n+.055)/1.055)**2.4)
      .reduce((sum,n,i)=>sum+n*[.2126,.7152,.0722][i],0);
    const fg=luminance(style.color),bg=luminance(style.backgroundColor);
    const swatches=Array.from(document.querySelectorAll('#element-list button'),el=>el.style.getPropertyValue('--element-color'));
    const surfaces={
      title:getComputedStyle(parent.document.querySelector('#tab-strip')).backgroundColor,
      shell:getComputedStyle(parent.document.body).backgroundColor,
      menu:getComputedStyle(document.querySelector('#settings-card')).backgroundColor,
      inspector:getComputedStyle(document.querySelector('#structure-inspector')).backgroundColor,
      player:getComputedStyle(document.querySelector('.bottom-toolbar'),'::before').backgroundColor,
      canvas:getComputedStyle(document.querySelector('.view-canvas canvas')).backgroundColor,
    };
    const tile=document.getElementById('theme-sample');
    if(tile.dataset.sample!==document.documentElement.dataset.uiPalette)throw Error('Stale window theme swatch');
    const preview=getComputedStyle(tile).backgroundColor;
    if(getComputedStyle(tile,'::after').backgroundColor!==surfaces.canvas)throw Error('Model preview differs from actual canvas');
    return {surfaces,preview,accent:style.backgroundColor,contrast:(Math.max(fg,bg)+.05)/(Math.min(fg,bg)+.05),swatches,
      palette:document.getElementById('palette').value};
  });
  assert(colors.contrast>=4.5,mode+' / '+palette+' contrast '+colors.contrast);
  assert.equal(colors.preview,colors.surfaces.title,'Preview matches live title bar');
  assert.equal(colors.preview,colors.surfaces.shell,'The sidebar shares the window material');
  return colors;
}

async function verifyNewTabPaint(page,frame,layout){
  // Stop the incoming document at about:blank, independent of local load speed.
  if(layout!=='single')await page.evaluate(layout=>{
    const ids=structureTabs().map(tab=>tab.id);
    setTabLayout(ids,ids[1],layout);
  },layout);
  const slot=layout==='single'?'0':'1',layer=slot==='0'?'::before':'::after';
  const other=page.locator('iframe[data-slot="0"]');
  const previous=layout==='single'?null:await other.boundingBox();
  const surface=await frame.locator('body').evaluate(el=>getComputedStyle(el).backgroundColor);
  let resume;
  const blocked=new Promise(resolve=>{resume=resolve;});
  await page.route(url=>url.pathname.endsWith('/widget'),async route=>{
    await blocked;
    await route.continue();
  },{times:1});
  try{
    const requested=page.waitForRequest(req=>new URL(req.url()).pathname.endsWith('/widget'));
    await page.click('#new-tab');
    await requested;
    const pending=await page.locator(active).evaluate((el,layer)=>{
      const placeholder=getComputedStyle(el.parentElement,layer);
      return [el.dataset.slot,getComputedStyle(el).visibility,placeholder.content!=='none',placeholder.backgroundColor];
    },layer);
    assert.deepEqual(pending,[slot,'hidden',true,surface],'An unthemed new tab must not cover the dark workspace');
    if(previous)assert.deepEqual(await other.boundingBox(),previous,'The other pane moved during loading');
  }finally{resume();}
  await frame.locator('#open-empty').waitFor();
  assert.equal(await page.locator('#panes').evaluate((el,layer)=>getComputedStyle(el,layer).content,layer),'none');
  assert.equal(await frame.locator('body').evaluate(el=>getComputedStyle(el).backgroundColor),surface);
  assert.equal(await frame.locator('html').getAttribute('data-ui-palette'),'jade');
  await page.evaluate(()=>window.atomLensTabAction('close'));
}
async function verifyCommands(page,frame){
  // Compare actual paints across the web viewer and the desktop shell.
  const paint=button=>button.evaluate(el=>{
    const {backgroundColor,color,borderRadius}=getComputedStyle(el);
    return [backgroundColor,color,borderRadius];
  });
  const primary=await paint(frame.locator('#open-empty'));
  const secondary=await paint(frame.locator('#start-path'));
  assert.notEqual(primary[0],secondary[0]);
  await frame.locator('#start-path').click();
  await frame.locator('#path-dialog[open]').waitFor();
  const close=frame.locator('#path-close'),load=frame.locator('#path-load');
  assert.deepEqual(await paint(load),primary);
  assert.deepEqual(await paint(close),secondary);
  await page.emulateMedia({reducedMotion:'reduce'});
  try{
    const initial=await close.boundingBox(),adjacent=await load.boundingBox();
    await close.hover();
    assert.notEqual((await paint(close))[0],secondary[0]);
    await page.mouse.down();
    assert.deepEqual(await close.boundingBox(),initial,'Reduced motion keeps the button still');
    assert.deepEqual(await load.boundingBox(),adjacent,'Pressing a button must not shift its neighbour');
  }finally{
    await page.mouse.up();
    await page.emulateMedia({reducedMotion:'no-preference'});
  }
  await frame.locator('#path-dialog').waitFor({state:'hidden'});
  await page.evaluate(()=>window.atomLensShowServers());
  const save=page.locator('#server-save'),connect=page.locator('#connect');
  await page.locator('#ssh-host:enabled').fill('');
  assert(await connect.isDisabled()&&await save.isDisabled());
  assert.notEqual((await paint(connect))[0],primary[0]);
  await page.locator('#ssh-host').fill('fixture.invalid');
  await page.locator('#connect:enabled').waitFor();
  await save.evaluate(el=>Promise.all(el.getAnimations().map(animation=>animation.finished)));
  assert.deepEqual(await paint(save),secondary);
  assert.deepEqual(await paint(connect),primary);
  await page.keyboard.press('Escape');
  await save.waitFor({state:'hidden'});
}
async function verifyAppearance(page,frame){
  assert.equal(await page.locator('html').getAttribute('data-ui-palette'),'prism');
  assert(await page.locator('[data-menu=analysis-menu]').isHidden());
  await shot(page,'start');
  await verifyCommands(page,frame);
  assert.equal(await frame.locator('#start-sample').count(),0);
  await page.evaluate(()=>openExample('water',document.createElement('button')));
  await frame.locator('body.has-structure').waitFor();
  await page.locator('[data-menu=analysis-menu]:visible').waitFor();
  await frame.locator('#solvent-mode').evaluate(el=>{
    if(el.value!=='gel')throw Error('Water sample should use its preset');
  });
  await shot(page,'sample');
  await page.locator('[data-menu=export-menu]').click();
  await frame.locator('#structure-export').click();
  await frame.locator('#structure-dialog[open]').waitFor();
  const suffix=frame.locator('#structure-extension');
  assert.equal(await suffix.textContent(),'.extxyz');
  assert(await suffix.evaluate(el=>{
    const text=document.createRange();
    text.selectNodeContents(el);
    return text.getClientRects().length===1&&el.parentElement.scrollWidth<=el.parentElement.clientWidth+1;
  }),'Keep the entire file extension beside the filename');
  await frame.locator('#structure-cancel').click();
  await page.locator('[data-menu=view-menu]').click();
  await frame.locator('#element-list button').first().waitFor();
  await shot(page,'display');
  await page.locator(settings).click();
  await frame.locator('#theme-mode').waitFor();
  await shot(page,'prism-light');
  const picker=frame.locator('#theme-palette'),menu=frame.locator('#chem-choice-menu');
  const font=await frame.locator('#theme-size').boundingBox(),theme=await picker.boundingBox();
  for(const key of ['x','width','height'])assert(Math.abs(font[key]-theme[key])<1,key+' aligned with font control');
  assert.equal(await frame.locator('#settings-card input[name=uiPalette]').count(),0);
  await picker.click();
  await menu.waitFor();
  assert.equal(await menu.locator('[role=option] .color-sample').count(),palettes.length);
  assert.equal(await menu.locator('[aria-selected=true] [data-sample=prism]').count(),1);
  assert.equal(await menu.locator('.choice-group').count(),2);
  await page.keyboard.press('Home');
  await page.keyboard.press('Escape');
  assert.equal(await picker.inputValue(),'prism');
  assert(await picker.isVisible());
  await picker.click();
  await persist(page,()=>menu.locator('[role=option]:has([data-sample=github])').click());
  assert.equal(await picker.inputValue(),'github');
  await picker.press('t');
  await persist(page,()=>page.keyboard.press('Enter'));
  assert.equal(await picker.inputValue(),'tokyo-night');
  await choose(page,frame,'uiPalette','graphite');
  await picker.press('ArrowDown');
  await persist(page,()=>page.keyboard.press('Enter'));
  assert.equal(await picker.inputValue(),'ocean');
  await page.locator(settings).click();
  const demo=path.join(root,'examples/property-wave.extxyz');
  await page.evaluate(file=>window.atomLensOpenPaths([file]),demo);
  await page.waitForFunction(()=>document.querySelectorAll('iframe').length>=2&&
    document.querySelector('iframe[data-focused]')?.contentDocument?.body?.classList.contains('has-structure'));
  assert.equal(await frame.locator('html').getAttribute('data-ui-palette'),'ocean');
  await page.locator('[data-menu=view-menu]').click();
  await frame.locator('#element-list button').first().waitFor();
  await page.locator(settings).click();
  for(const mode of ['dark','light']){
    await choose(page,frame,'mode',mode);
    const accents=new Set(),surfaces=new Map(),samples={};
    let reference;
    for(const palette of palettes){
      const {accent,contrast,surfaces:tones,preview,...scene}=await verifyPalette(page,frame,palette,mode);
      for(const [key,color] of Object.entries(tones)){
        if(!surfaces.has(key))surfaces.set(key,new Set());
        surfaces.get(key).add(color);
      }
      accents.add(accent);
      samples[palette]=[preview,tones.canvas];
      if(reference)assert.deepEqual(scene,reference);
      else reference=scene;
      if(mode==='dark'&&palette==='jade')await shot(page,'jade-dark');
    }
    await picker.click();
    const swatches=await menu.locator('[data-sample]').evaluateAll(nodes=>Object.fromEntries(nodes.map(n=>[
      n.dataset.sample,[getComputedStyle(n).backgroundColor,getComputedStyle(n,'::after').backgroundColor]
    ])));
    assert.deepEqual(swatches,samples,'Every menu sample matches its own title bar and canvas');
    await page.keyboard.press('Escape');
    assert.equal(accents.size,palettes.length);
    for(const [key,colors] of surfaces)assert.equal(colors.size,palettes.length,mode+' '+key+' must follow each window theme');
    assert(reference.swatches.length>0);
  }
  await choose(page,frame,'mode','system');
  await page.emulateMedia({colorScheme:'dark'});
  await verifyPalette(page,frame,'rose','dark');
  await frame.locator('#language').selectOption('en');
  await persist(page,()=>frame.locator('#theme-size').selectOption('20'));
  await frame.locator('#settings-card h2').filter({hasText:'Settings'}).waitFor();
  await choose(page,frame,'uiPalette','tokyo-night');
  for(const width of [620,390,320,275]){
    await page.setViewportSize({width,height:425});
    await picker.click();
    const bounds=await menu.boundingBox();
    assert(bounds.x>=0&&bounds.x+bounds.width<=width+1&&bounds.y+bounds.height<=426,'Theme menu inside narrow window');
    assert.equal(await menu.locator('.choice-group').first().textContent(),'Editor themes');
    await page.keyboard.press('Escape');
    const layout=await frame.locator('#settings-card').evaluate(card=>{
      const rect=card.getBoundingClientRect();
      const labels=[...card.querySelectorAll('fieldset label')];
      const clipped=labels.filter(n=>n.scrollWidth>n.clientWidth+1).map(el=>el.innerText);
      const theme=card.querySelector('#theme-palette'),style=getComputedStyle(theme);
      const context=document.createElement('canvas').getContext('2d');
      context.font=style.fontSize+' '+style.fontFamily;
      const available=theme.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight);
      const name=theme.selectedOptions[0].label;
      if(context.measureText(name).width>available+1)clipped.push(name);
      return {left:rect.left,right:rect.right-innerWidth,overflow:card.scrollWidth-card.clientWidth,clipped};
    });
    assert(layout.left>=0&&layout.right<=1&&layout.overflow<=1&&!layout.clipped.length,JSON.stringify({width,layout}));
  }
  await choose(page,frame,'mode','dark');
  await verifyPalette(page,frame,'jade','dark');
  await page.setViewportSize({width:1160,height:780});
  await page.locator(settings).click();
  for(const layout of ['single','side','stack'])await verifyNewTabPaint(page,frame,layout);
  await page.locator(settings).click();
  await choose(page,frame,'uiPalette','tokyo-night');
}
async function verifyRestart(page,frame){
  const expected={mode:'dark',fontSize:20,uiPalette:'tokyo-night'};
  assert.deepEqual(await page.evaluate(()=>chemistryTheme.read()),expected);
  assert.deepEqual(await frame.locator('html').evaluate(()=>chemistryTheme.read()),expected);
  await page.locator(settings).click();
  assert.equal(await frame.locator('#theme-palette').inputValue(),'tokyo-night');
  assert.equal(await frame.locator('#theme-size').inputValue(),'20');
  await shot(page,'restart');
}
async function run(){
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'atom-lens-appearance-'));
  fs.mkdirSync(output,{recursive:true});
  let browser;
  try{
    browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
    await withDesktop(browser,home,verifyAppearance);
    await withDesktop(browser,home,verifyRestart);
    console.log('Appearance: 15 window and canvas palettes, both modes, OS changes, keyboard, stable atom colors, small screens and restart passed.');
  }finally{
    await browser?.close();
    fs.rmSync(home,{recursive:true,force:true});
  }
}
run().catch(error=>{console.error(error);process.exitCode=1;});
