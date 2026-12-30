// Real desktop shell with isolated preferences and a synthetic fleet. Never contact SSH.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {chromium}=require('playwright');
const withDesktopPage=require('./desktop_browser.cjs');
const output=path.resolve(__dirname,'../output/playwright/server-picker');
const snapshot=(page,name)=>page.screenshot({path:path.join(output,name+'.png')});
const profiles=Array.from({length:100},(_,i)=>({
  id:'lab-'+(i+1),name:'Compute '+(i+1),host:'research@node'+(i+1)+'.example.org',port:String(2201+i),
  config:'~/.ssh/config',python:'python3',sftp:false
}));
profiles[1].name=profiles[2].name='Dynamics';
profiles[2].host=profiles[1].host;
profiles[3].name='Production molecular dynamics – interfacial water and metal surfaces';
profiles[4].sftp=true;
profiles[5].name='工作站 6';
profiles[8].name='Test <button> & "quoted"';
profiles[11].name='AIMD · water';
profiles[12].name='AIMD · copper';
profiles[16].name='AIMD · NEB';
profiles[17].name='AIMD · electrodes';
profiles[34].name='AIMD · sampling';
profiles[99].name='Saddle point';
const online=profiles.slice(0,16).map(profile=>({session:profile.id,host:profile.host,profile,remote:true}));

async function exercise(page,base){
 const errors=[],requests=[];
 page.on('pageerror',error=>{errors.push(error.message);console.error(error.message);});
 await page.route('**/*',async route=>{
  const request=route.request(),url=request.url();
  if(!url.startsWith(base))return route.abort();
  const name=url.slice(base.length);
  if(name==='update-check')return route.fulfill({json:{update:false}});
  if(name==='profiles'){
   assert(!request.postDataJSON().action);
   return route.fulfill({json:{profiles,reconnectIds:[]}});
  }
  if(name==='hosts')return route.fulfill({json:{hosts:['ssh-farm'],config:'~/.ssh/config',codexHosts:[{name:'My lab',host:'codex-farm'}]}});
  if(['project','connect','bootstrap','restore','integration'].includes(name)){
   errors.push('Unexpected '+name);return route.abort();
  }
  if(name==='location')return route.fulfill({json:{directory:'/work/'+request.postDataJSON().session}});
  if(name==='rpc'){
   const {method,session,params}=request.postDataJSON();
   if(method==='atomlens/list-directory'){
    requests.push(session);
    const dir=params.path,entries=[{name:'atoms.xyz',path:dir+'/atoms.xyz',size:123}];
    return route.fulfill({json:{path:dir,parent:'/work',entries,next:null}});
   }
  }
  return route.continue();
 });
 await page.goto(base);
 await page.evaluate(()=>StructureI18n.setLanguage('en'));
 await page.frameLocator('iframe[data-focused]').locator('#start-pane').waitFor();
 await page.locator('[data-menu=interface-settings]:enabled').waitFor();
 await page.evaluate(servers=>{state.connections.push(...servers);updateHost();},online);
 const rows=page.locator('#location-options button:visible'),field=page.locator('#location-search');
 const count=async n=>page.waitForFunction(n=>Number(document.getElementById('location-count').textContent)===n,n);
 const assertFits=async selector=>{
  const result=await page.locator(selector).evaluateAll(items=>items.filter(item=>{
   const r=item.getBoundingClientRect();
   return r.width&&(r.right>innerWidth+1||r.left<0||r.top<0||r.bottom>innerHeight+1||item.scrollWidth>item.clientWidth+1);
  }).map(item=>item.id));
  assert.deepEqual(result,[]);
 };
 await page.click('#desktop-host');
 await count(101);
 assert.equal(await rows.count(),101);
 assert.equal(await rows.locator('button').count(),0);
 assert(await field.evaluate(el=>el===document.activeElement));
 await assertFits('#open-location,#location-options,#location-filter');
 await snapshot(page,'workspace');
 await field.fill('compute');
 assert.deepEqual(await rows.evaluateAll(items=>items.slice(0,4).map(i=>i.value)),['lab-1','lab-5','lab-7','lab-8']);
 await field.fill('DYNaMiCS  2203');
 assert.equal(await rows.count(),1);
 assert.equal(await rows.first().getAttribute('value'),'lab-3');
 await field.fill('Dynamics');
 await page.keyboard.press('Enter');
 assert.equal(await page.evaluate(()=>document.activeElement.value),'lab-2');
 assert(await page.isVisible('#open-location'));
 assert.deepEqual(requests,[]);
 await page.keyboard.press('Escape');
 assert.equal(await rows.count(),101);
 await field.fill('not-found');
 await page.keyboard.press('Enter');
 assert(await page.isVisible('#location-empty'));
 await field.fill('ＳＦＴＰ');
 assert.equal(await rows.count(),1);
 await field.fill('point');
 await page.keyboard.press('Enter');
 await page.waitForFunction(()=>document.getElementById('ssh-host').value==='research@node100.example.org');
 assert.equal(await page.inputValue('#ssh-port'),'2300');
 assert.deepEqual(requests,[]);
 assert.equal(await page.textContent('#server-count'),'102');
 await page.fill('#server-search','farm');
 assert.equal(await page.innerText('#server-count'),'2 / 102');
 assert.equal(await page.locator('#server-list h3:visible').count(),2);
 await snapshot(page,'management');
 await page.fill('#server-search','nothing-here');
 assert(await page.isVisible('#server-empty'));
 await page.fill('#server-search','node2.example.org:2202');
 await page.keyboard.press('Enter');
 assert.equal(await page.inputValue('#ssh-port'),'2202');
 assert(await page.isVisible('#server-dialog'));
 await page.click('#server-close');
 await page.click('#desktop-host');
 await field.fill('工作站');
 await page.keyboard.press('ArrowDown');
 assert.equal(await page.evaluate(()=>document.activeElement.value),'lab-6');
 await page.keyboard.press('Enter');
 await page.waitForSelector('#files input');
 assert.deepEqual(requests,['lab-6']);
 assert.equal(await page.locator('#browser-locations button').count(),1);
 await page.check('#files input');
 await page.click('#browser-locations button');
 await count(17);
 await field.fill('dynamics 220');
 await snapshot(page,'browser');
 await page.keyboard.press('Escape');
 await page.keyboard.press('Escape');
 assert(await page.isChecked('#files input'));
 await page.click('#browser-locations button');
 await field.fill('coordination');
 await page.evaluate(()=>updateHost());
 assert.equal(await field.inputValue(),'coordination');
 await field.fill('2204');
 await page.keyboard.press('Enter');
 await page.waitForFunction(()=>document.getElementById('directory').value==='/work/lab-4');
 assert.equal(await page.locator('#browser-locations button').getAttribute('value'),'lab-4');
 await page.waitForSelector('#files input');
 assert(!(await page.isChecked('#files input')));
 await page.setViewportSize({width:390,height:600});
 await assertFits('#browser-dialog,#browser-locations,#browser-locations button');
 await page.click('#browser-locations button');
 await assertFits('#open-location,#location-options');
 await snapshot(page,'narrow');
 await field.fill('2203');
 await page.keyboard.press('Enter');
 await page.waitForSelector('#files input');
 await page.setViewportSize({width:1060,height:740});
 await page.click('#browser-analysis');
 await page.waitForSelector('#script-run:enabled');
 const pathInput=page.locator('#script-path');
 assert.equal(await pathInput.inputValue(),'/work/lab-3');
 await page.click('#script-locations button');
 await field.fill('2203');
 await page.keyboard.press('Enter');
 assert.equal(await pathInput.inputValue(),'/work/lab-3');
 await page.click('#script-locations button');
 await field.fill('2202');
 await page.keyboard.press('Enter');
 assert.equal(await pathInput.inputValue(),'');
 assert(await page.isDisabled('#script-run'));
 assert.equal(await page.locator('#script-locations button').getAttribute('value'),'lab-2');
 await page.click('#script-locations button');
 await field.fill('node1');
 await snapshot(page,'scripts');
 await page.keyboard.press('Escape');
 await page.keyboard.press('Escape');
 await page.click('#script-browse');
 await page.waitForSelector('#files input',{state:'attached'});
 assert.equal(requests.at(-1),'lab-2');
 assert(await page.isHidden('#browser-locations'));
 await page.click('#browser-close');
 await page.click('#scripts-close');
 await page.evaluate(()=>StructureI18n.setLanguage('zh-CN'));
 await page.click('#desktop-host');
 await count(101);
 await field.fill('AIMD');
 assert.equal(await rows.count(),5);
 assert(await page.isVisible('#location-online')&&await page.isVisible('#location-saved'));
 await snapshot(page,'saved');
 const popup=await page.locator('#open-location').boundingBox();
 await page.screenshot({path:path.join(output,'picker-preview.png'),clip:{
  x:popup.x-6,y:0,width:popup.width+12,height:popup.y+popup.height+2
 }});
 await page.click('#location-manage');
 await page.waitForSelector('#server-list button:visible');
 assert.equal(await page.inputValue('#server-search'),'AIMD');
 await page.fill('#server-search','');
 await page.setViewportSize({width:386,height:620});
 await assertFits('#server-dialog,#server-list,#server-filter');
 await snapshot(page,'manager-small');
 await page.click('#server-close');
 await page.setViewportSize({width:1060,height:740});
 await page.evaluate(async()=>{
  chemistryTheme.save({...chemistryTheme.read(),mode:'light'});
  state.connections=state.connections.filter(c=>!c.remote||['lab-1','lab-6'].includes(c.session));
  updateHost();await showBrowser('lab-6');
 });
 assert.equal(await page.locator('#browser-locations button').count(),3);
 await page.focus('#browser-locations [value="lab-6"]');
 await page.keyboard.press('ArrowLeft');
 assert.equal(await page.evaluate(()=>document.activeElement.value),'lab-1');
 await page.setViewportSize({width:390,height:585});
 await page.waitForSelector('#browser-locations [aria-haspopup]');
 assert.equal(await page.locator('#browser-locations button').count(),1);
 await page.click('#browser-locations button');
 assert(await field.isVisible());
 await assertFits('#open-location,#browser-locations');
 await snapshot(page,'light');
 await page.keyboard.press('Escape');
 await page.setViewportSize({width:990,height:700});
 await page.waitForSelector('#browser-locations [aria-pressed=true]');
 assert.equal(await page.locator('#browser-locations button').count(),3);
 await page.evaluate(()=>{state.connections[2].profile.name='long-hpc-login-alias.example.org';updateHost();});
 assert.equal(await page.locator('#browser-locations button').count(),1);
 await page.click('#browser-locations button');
 await field.fill('long-hpc');
 await page.keyboard.press('Enter');
 assert.equal(await page.evaluate(()=>browserSession),'lab-6');
 assert.deepEqual(errors,[]);
}
(async()=>{
 const home=fs.mkdtempSync(path.join(os.tmpdir(),'atom-lens-picker-'));
 fs.mkdirSync(output,{recursive:true});
 const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
 try{
  await withDesktopPage(browser,home,{viewport:{width:1060,height:740},locale:'en-US',colorScheme:'dark'},async(page,base)=>{
   try{await exercise(page,base);}catch(error){await snapshot(page,'failure');throw error;}
  });
  console.log('Server picker: 16 online, 100 profiles, SSH and Codex discovery, narrow dialogs, input isolation and keyboard passed.');
 }finally{await browser.close();fs.rmSync(home,{recursive:true,force:true});}
})().catch(error=>{console.error(error);process.exitCode=1;});
