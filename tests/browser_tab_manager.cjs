/* Chrome integration: real desktop worker, renderer and private temporary
 * preferences. The two extra host headings use dummy sessions and no SSH. */
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {chromium}=require('playwright');
const withDesktopPage=require('./desktop_browser.cjs');
const root=path.resolve(__dirname,'..');
const out=path.join(root,'output/playwright/tabs');
const scene='iframe[data-focused]';
const options={viewport:{width:1190,height:725},locale:'zh-CN',colorScheme:'light'};
const image=async(page,name)=>{
  await page.mouse.move(660,14);
  await page.screenshot({path:path.join(out,name+'.png'),animations:'disabled',scale:'css'});
};

async function prepare(page,base,errors){
  page.on('pageerror',error=>{errors.push(error.message);console.error(error.message);});
  await page.route('**/*',route=>{
    const req=route.request(),url=req.url();
    if(!url.startsWith(base))return route.abort();
    const op=url.slice(base.length).split('?')[0];
    if(op==='startup')return route.fulfill({json:{}});
    if(op==='update-check')return route.fulfill({json:{update:false}});
    if(['restore','connect','bootstrap','integration','project-link'].includes(op)){
      errors.push('Unexpected '+op);return route.abort();
    }
    return route.continue();
  });
  await page.goto(base);
  await page.frameLocator(scene).locator('#open-empty').waitFor();
  await page.waitForFunction(()=>!!activeViewer()?.controls);
}
async function checkViewport(page){
  const issues=await page.evaluate(()=>{
    const selectors=['#tab-strip','#workspace-tools','#tab-deck','#panes','#tab-root','#rail-options[open]','#tab-finder[open]','.tab-submenu:not([hidden])'];
    const failures=[];
    for(const node of document.querySelectorAll(selectors.join(','))){
      const rect=node.getBoundingClientRect();
      if(!rect.width||getComputedStyle(node).visibility==='hidden')continue;
      if(rect.left< -1||rect.right>innerWidth+1||rect.top< -1||rect.bottom>innerHeight+1||node.scrollWidth>node.clientWidth+1)
        failures.push([node.id,rect.toJSON(),node.clientWidth,node.scrollWidth]);
    }
    return failures;
  });
  assert.deepEqual(issues,[]);
}
async function exercise(page,base){
  const errors=[];
  await prepare(page,base,errors);
  const active=page.frameLocator(scene);
  const tab=id=>page.locator('.structure-tab[data-id="'+id+'"]');
  const name=id=>tab(id).locator('.tab-name');
  const menu=async id=>{await name(id).click({button:'right'});await page.locator('#tab-root').waitFor();};
  const action=key=>page.evaluate(key=>window.atomLensTabAction(key),key);
  const readOrder=()=>page.locator('.structure-tab').evaluateAll(tabs=>tabs.map(t=>t.dataset.id));
  const readCurrent=()=>page.evaluate(()=>activeViewer().id);
  const setMode=async mode=>{
    if(await page.locator('#tab-collapse').isHidden())await page.hover('#tab-deck');
    await page.click('#tab-collapse');await page.click('[data-rail-mode='+mode+']');
    await page.evaluate(()=>preferenceWrites);
  };
  const open=async file=>{
    await page.evaluate(p=>window.atomLensOpenPaths([p]),path.join(root,'examples',file));
    await active.locator('body.has-structure').waitFor();
    await page.waitForFunction(()=>activeViewer()?.recentId);
    return readCurrent();
  };
  const first=await open('property-wave.extxyz');
  const original=page.frames().find(frame=>frame.url().includes('/widget?'));
  await original.waitForFunction(()=>doc.count===41);
  await original.evaluate(()=>{
    $('frame-number').value='11';$('frame-number').dispatchEvent(new Event('change'));
    views.setOrientation('xy');
  });
  await original.waitForFunction(()=>frameIndex===10);
  await original.evaluate(()=>{selection=[0,2,3];selectionChanged();});
  const status=()=>original.evaluate(()=>[frameIndex,views.panes[views.active].preset,selection.slice()]);
  const before=await status();
  assert.deepEqual(before,[10,'xy',[0,2,3]]);
  const second=await open('water.xyz');
  const third=await open('aqueous-interface.extxyz');
  const fourth=await open('proton-transfer.extxyz');
  assert.deepEqual(await readOrder(),[first,second,third,fourth]);
  assert.equal(await action('fold'),false);
  assert.ok(await page.locator('#rail-toggle').isHidden());
  await action('vertical');
  assert.equal(await page.locator('.host-row:visible').count(),0,'Local files do not need a host header');
  for(const key of ['Control+Shift+l','Meta+Shift+l']){
    await page.keyboard.press(key);
    assert.equal(await page.locator('#rail-toggle').getAttribute('aria-expanded'),'false');
    await page.keyboard.press(key);
    assert.equal(await page.locator('#rail-toggle').getAttribute('aria-expanded'),'true');
    assert.equal(await readCurrent(),fourth);
  }
  await action('vertical');
  await image(page,'top');
  const inactiveClose=tab(second).locator('.tab-icon');
  const visibleClose=()=>inactiveClose.evaluate(node=>getComputedStyle(node).opacity);
  const rest=await tab(second).boundingBox();
  assert.equal(await visibleClose(),'0');
  await name(second).hover();
  assert.equal(await visibleClose(),'1');
  assert.deepEqual(await tab(second).boundingBox(),rest,'Showing a close button must not shift the other tabs');
  await page.mouse.move(660,14);
  await name(second).focus();
  assert.equal(await visibleClose(),'1');
  await page.click('#new-tab');await active.locator('#recent-items li').nth(3).waitFor();
  assert.equal(await page.locator('.structure-tab').count(),5);
  assert.equal(await page.locator('.structure-tab[data-active] .tab-mark use').getAttribute('href'),'#i-quad');
  await page.evaluate(()=>document.dispatchEvent(new KeyboardEvent('keydown',{key:'t',metaKey:true,repeat:true})));
  assert.equal(await page.locator('.structure-tab').count(),5,'Holding new-tab should not create dozens of tabs');
  await active.locator('.recent-open').filter({hasText:'property-wave'}).click();
  await page.waitForFunction(id=>activeViewer().id===id,first);
  assert.equal(await page.locator('.structure-tab').count(),4);
  assert.deepEqual(await status(),before);
  await menu(second);await page.click('#tab-pin');
  assert.deepEqual(await readOrder(),[second,first,third,fourth]);
  assert(await tab(second).locator('.tab-icon').isHidden());
  await name(third).click();await name(fourth).click({modifiers:['Shift']});
  assert.equal(await page.locator('.structure-tab[data-selected]').count(),2);
  await menu(third);await page.click('#tab-group-row');await page.click('#tab-group-new');
  await page.fill('#group-name','Aqueous');await page.locator('#group-colors button').nth(4).click();
  await page.click('#group-save');
  const group=page.locator('.tab-group').first();
  await group.waitFor();assert.equal(await group.textContent(),'Aqueous');
  await group.click();assert.equal(await readCurrent(),second);
  assert.equal(await page.locator('.structure-tab').count(),2);
  await action('search');await page.fill('#tab-query','aqueous');
  assert.equal(await page.locator('.finder-tab').count(),2);
  await page.keyboard.press('Enter');
  assert.equal(await readCurrent(),third);
  assert.equal(await page.locator('.structure-tab').count(),4);
  await group.click({button:'right'});await page.fill('#group-name','Water');
  await page.press('#group-name','Enter');assert.equal(await group.textContent(),'Water');
  assert.ok(await page.locator('#rail-toggle').isHidden(),'No sidebar control in the top tab strip');
  await menu(first);await page.click('#tab-toggle-side');
  await page.locator('body[data-vertical]').waitFor();
  assert.ok(await page.locator('#tab-deck input[type=search]:visible').count()===0,'Search has no permanent input row');
  const checkControls=async compact=>{
    const boxes=await page.evaluate(()=>['#tab-strip','#rail-toggle','#tab-collapse','#tab-search','#tabs','#new-tab']
      .map(id=>document.querySelector(id).getBoundingClientRect().toJSON()));
    const [title,toggle,groups,search,rows,plus]=boxes;
    assert.ok(toggle.top>=title.bottom&&toggle.top<title.bottom+12,'Toggle should be just below the traffic lights');
    if(compact){
      assert.ok(toggle.bottom<=groups.top&&groups.bottom<=search.top);
      assert.equal(await page.locator('#tab-deck').evaluate(n=>n.innerText.trim()),'');
    }else{
      assert.ok(toggle.right<=groups.left&&groups.right<=search.left);
      assert.equal(toggle.top,search.top);
    }
    assert.ok(rows.top>=search.bottom&&plus.top>=rows.bottom&&plus.top<=rows.bottom+10);
  };
  await checkControls(false);
  assert.equal(await page.locator('.project-tabs .structure-tab').count(),2);
  assert.equal(await page.locator('.host-heading').count(),2);
  await group.click();
  assert.ok(await name(third).isHidden());
  await page.click('#tab-collapse');
  const shortcut=page.locator('#rail-group-list button');
  assert.equal(await shortcut.textContent(),'Water');
  await shortcut.click();
  assert.equal(await readCurrent(),third);
  assert.ok(await name(fourth).isVisible());
  assert.ok(await page.locator('#rail-options').isHidden());
  await checkViewport(page);
  const pinnedName=tab(second).locator('.tab-caption');
  assert.ok(await pinnedName.isVisible(),'Pinned filenames stay readable when the rail is open');
  const heading=page.locator('.host-heading').first();
  assert.ok((await heading.locator('.disclosure').boundingBox()).x-(await heading.boundingBox()).x<12);
  const beforeHover=await tab(fourth).locator('.tab-caption').boundingBox();
  await name(fourth).hover();
  assert.deepEqual(await tab(fourth).locator('.tab-caption').boundingBox(),beforeHover);
  await page.click('#rail-toggle');
  assert.ok(await pinnedName.isHidden());await checkControls(true);
  await page.click('#rail-toggle');
  assert.ok(await pinnedName.isVisible());
  assert.deepEqual(await status(),before);
  await page.click('#tab-search');
  assert.ok(await page.locator('#tab-query').evaluate(node=>document.activeElement===node));
  await page.fill('#tab-query','proton');
  assert.equal(await page.locator('.finder-tab').count(),1);
  await page.press('#tab-query','Enter');assert.equal(await readCurrent(),fourth);
  assert.ok(await page.locator('#tab-finder').isHidden());
  await page.click('.host-heading:not([data-session=pinned])');
  assert.deepEqual(await readOrder(),[second]);
  await page.click('.host-heading:not([data-session=pinned])');
  await image(page,'grouped');
  await menu(first);await page.hover('#tab-arrange');await page.locator('#tab-compare').waitFor();
  await checkViewport(page);
  await page.selectOption('#compare-tab',third);await page.click('#split-side');
  assert.equal(await page.locator('iframe:visible').count(),2);
  assert.equal(await page.locator(scene).evaluate(f=>getComputedStyle(f).outlineStyle),'none');
  const paneLabels=()=>page.locator('iframe:visible').evaluateAll(frames=>frames.map(frame=>{
    const root=frame.contentDocument.documentElement;
    return [root.dataset.splitPane||'',root.style.getPropertyValue('--split-caption')];
  }));
  const labels=await paneLabels();
  assert.deepEqual(labels.map(row=>row[0]).sort(),['focused','secondary']);
  assert.deepEqual(labels.map(row=>JSON.parse(row[1])).sort(),['aqueous-interface.extxyz','property-wave.extxyz']);
  assert.deepEqual(await status(),before);
  await image(page,'split-rail');
  await page.locator('#tab-sizer').focus();await page.keyboard.press('ArrowRight');
  assert.equal(await page.locator('#tab-sizer').getAttribute('aria-valuenow'),'194');
  await setMode('collapsed');await page.locator('body[data-rail-compact]').waitFor();
  const width=async()=>Math.round((await page.locator('#panes').boundingBox()).width);
  const narrow=await width();
  await setMode('hover');
  await page.mouse.move(900,350);
  const restingY=(await name(first).boundingBox()).y;
  await page.hover('#tab-deck');await page.locator('body:not([data-rail-compact]) #rail-toggle[aria-expanded=true]').waitFor();
  assert.ok(await page.locator('#tab-finder').isHidden());
  assert.equal(await width(),narrow,'Hover must not resize the 3D canvas');
  assert.equal((await name(first).boundingBox()).y,restingY,'Expanding must not move the file under the cursor');
  await page.mouse.move(900,350);
  await page.locator('body[data-rail-compact]').waitFor();
  assert.equal(await width(),narrow);
  await setMode('pinned');assert((await width())<narrow);
  await name(first).dblclick();
  assert.equal(await page.locator('iframe:visible').count(),1);
  assert.deepEqual(await paneLabels(),[['','']]);
  assert.deepEqual(await status(),before);
  await menu(fourth);await page.click('#tab-duplicate');
  await page.waitForFunction(()=>structureTabs().length===5&&!!activeViewer()?.recentId);
  const duplicate=await readCurrent();
  await action('close');assert.equal(await page.locator('.structure-tab').count(),4);
  await action('reopen');
  await page.waitForFunction(()=>structureTabs().length===5&&!!activeViewer()?.recentId);
  assert.notEqual(await readCurrent(),duplicate);assert.equal(await page.evaluate(()=>activeViewer().label),'proton-transfer.extxyz');
  await action('previous');await action('next');await action('1');
  assert.equal(await readCurrent(),second);
  await page.evaluate(()=>{
    for(const [host,labels] of [['hpc',['Ag-water.extxyz','trajectory.xyz','md.lammpstrj']],['gpu',['Cu-CO.extxyz','final.xyz']]]){
      state.connections.push({host,session:host,remote:true,profile:{host,name:host}});
      for(const label of labels){
        const context=createViewer(host);context.label=label;context.path='/research/'+label;
      }
    }
    renderTabs();
  });
  assert.equal(await page.locator('.connected-dot').count(),2);
  const hostRow=page.locator('.host-row[data-session=gpu]');
  await hostRow.hover();
  await hostRow.locator('.host-new').click();
  assert.equal(await page.evaluate(()=>activeViewer().session),'gpu');
  assert.ok(await page.evaluate(()=>activeViewer().homeTab));
  await action('close');
  assert.equal(await page.locator('.structure-tab').count(),10);
  assert.deepEqual(await status(),before);
  const placements=await page.evaluate(()=>{
    const [origin,destination]=tabSequence().filter(tab=>tab.session==='hpc');
    const neighbor=tabSequence().find(tab=>tab.session==='gpu');
    const target=(tab,fraction)=>{
      const rect=document.querySelector('.structure-tab[data-id="'+tab.id+'"]').getBoundingClientRect();
      return tabStripDrop(origin.id,rect.top+rect.height*fraction,$('tabs').getBoundingClientRect(),true);
    };
    return [target(destination,.9)?.index===structureTabs().indexOf(destination),
      target(neighbor,.1)===null,target(neighbor,.5)?.ids?.length===2];
  });
  assert.deepEqual(placements,[true,true,true],'Host membership stays fixed during reorder and split');
  const hpc=page.locator('.tab-name[aria-label*="hpc"]');
  const hpcOrder=await hpc.allTextContents();
  await hpc.nth(1).press('Control+Shift+ArrowUp');
  assert.deepEqual(await hpc.allTextContents(),[hpcOrder[1],hpcOrder[0],hpcOrder[2]]);
  await hpc.first().press('Control+Shift+ArrowDown');
  assert.deepEqual(await hpc.allTextContents(),hpcOrder);
  await page.click('.host-heading[data-session=gpu]');assert.equal(await page.locator('.structure-tab').count(),8);
  await page.click('.host-heading[data-session=gpu]');assert.equal(await page.locator('.structure-tab').count(),10);
  await page.click('#tab-search');
  await page.fill('#tab-query','hpc');assert.equal(await page.locator('.finder-tab').count(),3);
  await page.press('#tab-query','Escape');
  assert.ok(await page.locator('#tab-finder').isHidden());
  await page.click('.host-heading[data-session=hpc]');
  assert.equal(await page.evaluate(()=>{
    selectionAnchor=structureTabs().find(t=>t.session==='hpc').id;
    const selected=markSelection(displayedTabs()[0],{shiftKey:true});clearTabSelection();return selected;
  }),false,'An invisible selection anchor must not select hidden tabs');
  await page.click('.host-heading[data-session=hpc]');
  await page.click('#tab-collapse');await page.click('#rail-group');
  assert.equal(await page.locator('.host-heading').count(),0);
  await page.click('#tab-collapse');await page.click('#rail-group');
  await name(third).click();
  await image(page,'servers');
  await page.emulateMedia({colorScheme:'dark'});await image(page,'servers-dark');
  for(const width of [825,680,650,560,390,320,275]){
    await page.setViewportSize({width,height:535});
    await checkViewport(page);
    await menu(first);
    await page.locator('#tab-arrange').click();
    await checkViewport(page);
    await page.keyboard.press('Escape');await page.keyboard.press('Escape');
    await page.click('#tab-collapse');await checkViewport(page);
    await page.keyboard.press('Escape');
  }
  await page.setViewportSize(options.viewport);
  await action('vertical');await checkViewport(page);
  assert.ok(await page.locator('#rail-toggle').isHidden());
  assert.deepEqual(await status(),before);
  await page.click('[data-menu=interface-settings]');
  await active.locator('#tab-position').selectOption('left');
  await active.locator('#side-mode').selectOption('hover');
  await active.locator('#side-group').uncheck();
  await page.evaluate(()=>preferenceWrites);
  assert.deepEqual(errors,[]);
}
async function restart(page,base){
  const errors=[];
  await prepare(page,base,errors);
  const preferences=await page.evaluate(()=>tabPrefs);
  assert.deepEqual(preferences,{tabPosition:'left',tabWidth:194,tabMode:'hover',tabGroupByHost:false});
  assert(await page.locator('body[data-vertical][data-rail-compact]').count());
  assert.equal(await page.locator('#tab-search use').getAttribute('href'),'#i-rail-search');
  assert.equal(await page.evaluate(()=>window.atomLensTabAction('close')),false);
  const dump=path.join(root,'examples','lammps','water.dump');
  await page.evaluate(p=>window.atomLensOpenPaths([p]),dump);
  await page.waitForFunction(()=>activeViewer()?.recentId);
  const autoPaired=await page.evaluate(()=>activeViewer().sourceFiles);
  assert.equal(autoPaired.autoPaired,true);
  await page.evaluate(()=>openSavedTab(activeViewer(),true));
  await page.waitForFunction(()=>structureTabs().length===2&&activeViewer()?.recentId);
  assert.deepEqual(await page.evaluate(()=>activeViewer().sourceFiles),autoPaired);
  await page.evaluate(()=>{closeTabs(structureTabs());openHomeTab();});
  const recent=page.frameLocator(scene).locator('.recent-open').filter({hasText:'water.dump'});
  await recent.click();
  await page.waitForFunction(()=>activeViewer()?.recentId);
  assert.deepEqual(await page.evaluate(()=>activeViewer().sourceFiles),autoPaired);
  assert.deepEqual(errors,[]);
}
(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'atom-lens-tabs-'));
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    await withDesktopPage(browser,home,options,exercise);
    await withDesktopPage(browser,home,options,restart);
  }finally{await browser.close();fs.rmSync(home,{recursive:true,force:true});}
  console.log('Tab manager: real frame, orientation, selection, history, groups, search, sidebar modes, split, narrow windows and restart passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
