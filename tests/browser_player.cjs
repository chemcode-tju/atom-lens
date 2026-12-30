/* Optional Chrome/Playwright acceptance test for the shared viewer. The host
 * and iframe are served in memory, with no accounts, listeners or user data. */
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
  '{jsonrpc:"2.0",id:e.data.id,result:{hostCapabilities:{atomLensTabs:true,atomLensSavePaths:true},hostContext:{atomLensLanguage:"en"}}},location.origin)})</script>';
const fixture=fs.readFileSync(path.join(root,'examples/property-wave.extxyz'),'utf8');

async function checkSize(page,viewer,width,height){
  await page.setViewportSize({width,height});
  await viewer.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  const dimensions=await viewer.evaluate(()=>{
    const rect=id=>document.getElementById(id).getBoundingClientRect();
    const player=rect('bottom-toolbar'),stage=rect('stage');
    const overflow=['bottom-toolbar','atom-panel'].filter(id=>$(id).scrollWidth>$(id).clientWidth+1);
    const buttons=[...$('bottom-toolbar').querySelectorAll('.playback button,.view-actions>button,.view-rail>button,summary')];
    const collisions=[];
    for(const button of buttons){
      const r=button.getBoundingClientRect();
      if(!r.width)continue;
      const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
      if(!hit||!button.contains(hit))collisions.push(button.id||button.parentElement.id);
      for(const svg of button.querySelectorAll('.icon')){
        const icon=svg.getBoundingClientRect();
        if(icon.width&&(icon.left<r.left-1||icon.right>r.right+1||icon.top<r.top-1||icon.bottom>r.bottom+1))
          overflow.push(button.id||button.parentElement.id);
      }
    }
    return {overflow,collisions,inside:player.top>=stage.top&&player.bottom<=stage.bottom,
      height:player.height,seek:rect('timeline').width,search:rect('particle-filter').width};
  });
  const detail=JSON.stringify({width,height,dimensions});
  assert.deepEqual(dimensions.overflow,[],detail);
  assert.deepEqual(dimensions.collisions,[],detail);
  assert(dimensions.inside&&dimensions.seek>55&&dimensions.search>80,detail);
  if(width===820&&height===395)assert(dimensions.height<50,detail);
  await viewer.hover('#timeline');
  const tip=await viewer.locator('#scrub-label').boundingBox(),bar=await viewer.locator('#bottom-toolbar').boundingBox();
  assert(tip&&tip.y+tip.height<=bar.y+1,'The frame preview must not cover the playback controls');
  for(const menu of ['playback-menu','viewport-menu','mode-menu']){
    await viewer.click('#'+menu+'>summary');
    const popup=await viewer.locator('#'+menu+' .tool-card').boundingBox();
    const stage=await viewer.locator('#stage').boundingBox();
    assert(popup&&popup.x>=0&&popup.x+popup.width<=width+1&&popup.y>=stage.y-1&&
      popup.y+popup.height<=stage.y+stage.height+1,menu+' '+JSON.stringify({popup,stage}));
    if(menu==='playback-menu'&&width===440)await viewer.click('#playback-dialog .menu-dismiss');
    else await page.keyboard.press('Escape');
    assert.equal(await viewer.getAttribute('#'+menu,'open'),null,menu+' did not close');
  }
  const initial=(await viewer.locator('#structure-inspector').boundingBox()).height;
  for(const id of ['types','cell','workbench','particles']){
    await viewer.click('#'+id+'-tab');
    const panel=await viewer.locator('#structure-inspector').boundingBox();
    assert(Math.abs(panel.height-initial)<2,id+' changed the inspector height at '+width);
  }
}
async function verify(){
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const page=await browser.newPage({viewport:{width:1050,height:705},reducedMotion:'reduce'});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/*',route=>route.fulfill({contentType:'text/html',body:route.request().url().endsWith('/viewer')?widget:host}));
    await page.goto('https://lens-player.localhost/');
    const viewer=page.frames()[1];
    await viewer.waitForFunction(()=>typeof desktopTabs!=='undefined'&&desktopTabs);
    assert.equal(await viewer.getAttribute('#lab-path-obj use','href'),'#i-download');
    assert.match(await viewer.innerText('#lab-path-obj'),/OBJ/);
    await viewer.evaluate(()=>document.body.classList.add('desktop-viewer'));
    const load=async(text,count)=>{
      await viewer.setInputFiles('#file-picker',{name:'test.extxyz',mimeType:'text/plain',buffer:Buffer.from(text)});
      await viewer.waitForFunction(n=>doc?.count===n&&streamComplete&&!loading,count);
      await viewer.evaluate(()=>player.show());
    };
    await load(fixture,41);
    await viewer.click('#pin-player');
    await viewer.click('#hide-player');
    assert(!await viewer.isVisible('#bottom-toolbar'));
    await viewer.press('#stage','h');
    assert.equal(await viewer.getAttribute('#pin-player','aria-pressed'),'true');
    await viewer.click('#next');
    await viewer.waitForFunction(()=>frameIndex===1);
    await viewer.press('#stage','ArrowLeft');
    await viewer.waitForFunction(()=>frameIndex===0);
    await viewer.hover('#next');await page.mouse.down();
    await viewer.waitForFunction(()=>$('speed-label').textContent==='2×'&&frameIndex>0);
    await page.mouse.up();
    await viewer.waitForFunction(()=>$('speed-label').textContent==='1×'&&timer===null);
    await viewer.click('#playback-settings');
    await page.emulateMedia({contrast:'more'});
    for(const [id,pseudo] of [['bottom-toolbar','::before'],['playback-dialog',null]]){
      const style=await viewer.evaluate(([id,pseudo])=>{
        const css=getComputedStyle($(id),pseudo);
        return [css.backdropFilter,css.backgroundImage,css.backgroundColor];
      },[id,pseudo]);
      assert.deepEqual(style.slice(0,2),['none','none']);
      assert.match(style[2],/^rgb\(/,'High contrast needs an opaque player and menu');
    }
    await page.emulateMedia({contrast:'no-preference'});
    await viewer.selectOption('#playback-speed','0.5');
    assert.equal(await viewer.textContent('#speed-label'),'0.5×');
    await viewer.uncheck('#playback-loop');
    assert.deepEqual(await viewer.evaluate(()=>[playback.speed,playback.loop]),[.5,false]);
    await page.keyboard.press('Escape');
    await viewer.fill('#frame-number','7');await viewer.press('#frame-number','Enter');
    await viewer.waitForFunction(()=>frameIndex===6);
    assert.equal(await viewer.getAttribute('#timeline','aria-valuetext'),'7 / 41');
    assert.equal(await viewer.locator('.ruler').evaluate(element=>getComputedStyle(element).getPropertyValue('--played').trim()),'0.15');
    await viewer.click('#inspector-toggle');
    const row=viewer.locator('#inspector-content tbody tr').first();
    const xCell=await row.locator('td').nth(4).elementHandle(),previous=await xCell.textContent();
    await row.locator('button').focus();
    await page.keyboard.press('ArrowRight');
    await viewer.waitForFunction(()=>$('inspector-frame').textContent==='Frame 8');
    assert(await xCell.evaluate(cell=>cell.isConnected&&cell.parentElement.contains(document.activeElement)));
    assert.notEqual(await xCell.textContent(),previous,'Coordinates must update when reusing the current page');
    await viewer.click('#inspector-next');
    assert.equal(await row.locator('button').textContent(),'51');
    await row.locator('button').click();
    await viewer.check('#inspector-selected');
    assert.equal(await row.locator('button').getAttribute('aria-pressed'),'true');
    await viewer.fill('#particle-filter','missing-atom');
    assert.equal(await viewer.textContent('.inspector-empty'),'No matching particles');
    await viewer.fill('#particle-filter','');
    await viewer.click('#clear-selection');
    assert.equal(await viewer.textContent('.inspector-empty'),'No particles selected');
    await viewer.evaluate(()=>{selection=[9,2,4];selectionChanged();});
    assert.deepEqual(await viewer.locator('#inspector-content tbody button').allTextContents(),['3','5','10']);
    await viewer.uncheck('#inspector-selected');
    await viewer.evaluate(()=>{selection=[0,1];selectionChanged();});
    const schemes=await viewer.evaluate(()=>['prism','graphite','ocean','jade','amber','rose'].map(uiPalette=>{
      chemistryTheme.save({...chemistryTheme.read(),mode:'light',uiPalette});
      return [getComputedStyle($('play')).backgroundColor,getComputedStyle($('timeline')).accentColor];
    }));
    assert(new Set(schemes.map(s=>s[0])).size>=4);
    assert.equal(new Set(schemes.map(s=>s[1])).size,1,'The scrubber stays neutral across palettes');
    await viewer.click('#coordination-tab');
    await page.setViewportSize({width:320,height:565});
    await viewer.waitForFunction(()=>{
      const tab=$('coordination-tab'),bounds=tab.parentElement.getBoundingClientRect(),item=tab.getBoundingClientRect();
      return innerWidth===320&&item.left>=bounds.left-1&&item.right<=bounds.right+1;
    });
    await viewer.click('#particles-tab');
    for(const [width,height] of [[1050,705],[440,407],[275,405],[820,395],[360,592],[640,525]]){
      await viewer.evaluate(mode=>chemistryTheme.save({...chemistryTheme.read(),mode}),width>=600?'dark':'light');
      await checkSize(page,viewer,width,height);
    }
    await viewer.evaluate(()=>StructureI18n.setLanguage('zh-CN'));
    await checkSize(page,viewer,315,560);
    assert.match(await viewer.textContent('#inspector-frame'),/第 8 帧/);
    await viewer.click('#inspector-close');
    await load(fixture.split('\n').slice(0,62).join('\n')+'\n',1);
    assert(!await viewer.isVisible('#play'));
    assert(await viewer.isVisible('#pin-player'));
    assert.deepEqual(errors,[]);
    console.log('Player: frame navigation, long press, pin, themes, responsive menus and live inspector passed.');
  }finally{await browser.close();}
}
verify().catch(error=>{console.error(error);process.exitCode=1;});
