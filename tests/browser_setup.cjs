/* Optional Chrome acceptance test. Only the temporary desktop profile is changed.
 * No remote login, model launch, public issue or update request is permitted. */
'use strict';
const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {createInterface}=require('node:readline');
const {chromium}=require('playwright');

const root=path.resolve(__dirname,'..');
const resources=process.env.ATOM_LENS_TEST_RESOURCES || root;
const python=process.env.ATOM_LENS_TEST_PYTHON || 'python3';
const output=path.join(root,'output/playwright/ssh-onboarding');

async function verify(page,base,home) {
  const errors=[],agentRequests=[];
  page.setDefaultTimeout(6500);
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',route=>{
    const request=route.request(),url=request.url();
    if(!url.startsWith(base)){
      if(!url.endsWith('/favicon.ico'))errors.push('Unexpected external request');
      return route.abort();
    }
    const endpoint=url.slice(base.length);
    if(endpoint==='update-check')return route.fulfill({json:{update:false}});
    if(endpoint==='integration'){
      const body=request.postDataJSON();
      if(body.assistant){
        agentRequests.push(body);
        return route.fulfill({json:{plan:{operation:'manual',reason:'Review your settings.'}}});
      }
      if(body.integration!=='deepseek'||body.location!=='local'){
        errors.push('Unexpected integration');
        return route.abort();
      }
    }
    if(['project','diagnose','connect','bootstrap','restore'].includes(endpoint)){
      errors.push('Unexpected '+endpoint);
      return route.abort();
    }
    return route.continue();
  });
  await page.addInitScript(()=>localStorage.setItem('chemistry.language','zh-CN'));
  await page.goto(base);
  const dialog=page.locator('#plugins-dialog');
  const select=(key,value)=>page.locator('#'+key).selectOption(value);
  const click=id=>page.locator('#'+id).click();
  const run=async id=>{
    const response=page.waitForResponse(r=>r.url()===base+'integration',{timeout:30000});
    await click(id);
    const data=await (await response).json();
    await dialog.locator('#plugin-install:enabled').waitFor({timeout:30000});
    return data;
  };
  const shot=async (name,element=dialog)=>{
    assert(await element.evaluate(el=>el.clientWidth>=el.scrollWidth-1));
    await element.screenshot({path:path.join(output,name+'.png'),animations:'disabled'});
  };
  const verifyHover=async()=>{
    const button=page.locator('#plugin-install');
    await button.hover();
    const contrasts=await button.evaluate(element=>{
      const style=getComputedStyle(element);
      // Computed colors may be rgb() or color(srgb ...) for mixed accents.
      const pixel=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
      const luminance=value=>{
        pixel.fillStyle=value;
        pixel.fillRect(0,0,1,1);
        const [r,g,b]=Array.from(pixel.getImageData(0,0,1,1).data).slice(0,3).map(channel=>{
          const n=channel/255;
          return n<=.04045?n/12.92:Math.pow((n+.055)/1.055,2.4);
        });
        return .2126*r+.7152*g+.0722*b;
      };
      const ratio=()=>{
        const fg=luminance(style.color),bg=luminance(style.backgroundColor);
        return (Math.max(fg,bg)+.05)/(Math.min(fg,bg)+.05);
      };
      // Inspect the first painted colors as well as settled hover colors.
      const root=document.documentElement,initial=root.dataset.theme;
      const normal=ratio();
      try{
        root.dataset.theme=initial==='dark'?'light':'dark';
        return [normal,ratio()];
      }finally{root.dataset.theme=initial;}
    });
    assert(contrasts.every(value=>value>=4.5),'Low contrast on the primary action: '+contrasts);
    await page.mouse.move(5,5);
  };
  const menu=page.locator('[data-menu=interface-settings]');
  await menu.click();
  await page.frameLocator('iframe:visible').first().locator('#manage-plugins').click();
  await dialog.locator('#plugin-check:enabled').waitFor();
  assert(await dialog.locator('#plugins-title').evaluate(el=>el===document.activeElement));
  await page.keyboard.press('Tab');
  assert(await dialog.locator('#plugin-close').evaluate(el=>
    el.matches(':focus-visible')&&getComputedStyle(el).outlineStyle!=='none'),'Keyboard focus must remain visible');
  await page.keyboard.press('Shift+Tab');
  const choices=await page.locator('#plugin-location option').allTextContents();
  assert(choices.some(label=>label.includes('fixture-direct')));
  assert(choices.some(label=>label.includes('fixture-codex')));
  assert.equal(await page.locator('#plugin-location').inputValue(),'local');
  assert.equal(await dialog.locator('img:visible').evaluateAll(images=>images.filter(img=>img.naturalWidth).length),3);
  await verifyHover();
  await shot('plugins-light');
  await click('plugin-deepseek');
  assert.match(await page.locator('#plugin-hint').innerText(),/Papilot/);
  await select('plugin-profile','desktop');
  await shot('deepseek-light');
  await click('plugin-assist');
  assert.deepEqual(agentRequests,[]);
  await shot('assist-light');
  await page.keyboard.press('Escape');
  await page.locator('#plugin-assist:visible').waitFor();
  await click('plugin-assist');
  await run('plugin-use-codex');
  assert.equal(agentRequests[0].assistant,'codex');
  assert.equal(agentRequests[0].confirmed,true);
  assert.equal(agentRequests[0].options.dshProfile,'desktop');
  const patchFile=path.join(home,'.dsh/profiles/desktop/cordis.patch.yml');
  assert(!fs.readFileSync(patchFile,'utf8').includes('mcp-atom-lens'));
  await select('plugin-location','manual');
  assert(await page.locator('#plugin-install').isDisabled());
  await page.locator('#plugin-address').fill('ssh -p 2222 user@fixture-host');
  await select('plugin-profile','acp');
  await click('plugin-assist');
  await run('plugin-use-agy');
  assert.equal(agentRequests.length,2);
  const remote=agentRequests[1];
  assert.equal(remote.assistant,'antigravity');
  assert.equal(remote.location,'ssh');
  assert.equal(remote.profile.dshProfile,'acp');
  assert.equal(remote.profile.host,'ssh -p 2222 user@fixture-host');
  assert.equal(remote.confirmed,true);
  assert.equal(remote.remember,true);
  await page.locator('#plugin-address').fill('other-host');
  assert(await page.locator('#plugin-details').isHidden());
  await select('plugin-location','local');
  await select('plugin-profile','desktop');
  const check=await run('plugin-check');
  assert.equal(check.dshStatus,'ready');
  assert(!check.pluginInstalled);
  assert.deepEqual(await page.locator('#plugin-profile option').evaluateAll(options=>options.map(item=>item.value)),
    ['','desktop','acp','project-acp']);
  for(let i=0;i<2;i++){
    const result=await run('plugin-install');
    assert(result.pluginVerified && result.registered);
    assert.equal(result.dshProfile,'desktop');
    const content=fs.readFileSync(patchFile,'utf8');
    assert(content.includes('# default: []'));
    assert.equal(content.split('mcp-atom-lens').length,2);
    assert.match(await page.locator('#plugin-status').innerText(),/DeepSeek/);
  }
  const desktopProfile=fs.readFileSync(patchFile,'utf8');
  await select('plugin-profile','acp');
  assert(await page.locator('#plugin-details').isHidden());
  // Switching assistants or locations must not silently retarget an ACP install.
  await click('plugin-codex');
  await click('plugin-deepseek');
  assert.equal(await page.locator('#plugin-profile').inputValue(),'acp');
  await select('plugin-location','manual');
  assert.equal(await page.locator('#plugin-profile').inputValue(),'');
  await select('plugin-location','local');
  assert.equal(await page.locator('#plugin-profile').inputValue(),'acp');
  assert(await page.locator('#plugin-details').isHidden());
  assert.equal(await page.locator('#plugin-profile option[value="project-acp"]').count(),1);
  const acpCheck=await run('plugin-check');
  assert.equal(acpCheck.dshProfile,'acp');
  assert(!acpCheck.pluginInstalled);
  assert((await run('plugin-install')).pluginVerified);
  assert.match(await page.locator('#plugin-status').innerText(),/Papilot/);
  assert.equal(fs.readFileSync(patchFile,'utf8'),desktopProfile);
  const acpPatch=path.join(home,'.dsh/profiles/acp/cordis.patch.yml');
  assert.equal(fs.readFileSync(acpPatch,'utf8').split('mcp-atom-lens').length,2);
  await select('plugin-profile','desktop');
  assert((await run('plugin-check')).registered);
  await page.emulateMedia({colorScheme:'dark'});
  await page.locator('html[data-theme=dark]').waitFor();
  await verifyHover();
  await shot('plugins-dark');
  await select('plugin-profile','project-acp');
  assert(await page.locator('#plugin-details').isHidden());
  await click('plugin-antigravity');
  await click('plugin-deepseek');
  assert.equal(await page.locator('#plugin-profile').inputValue(),'project-acp');
  await page.locator('#plugin-advanced summary').click();
  await page.locator('#plugin-dsh-home').fill(path.join(home,'empty'));
  assert.equal(await page.locator('#plugin-profile').inputValue(),'');
  assert.equal((await run('plugin-check')).dshStatus,'incomplete');
  await click('plugin-help');
  const about=page.locator('#about');
  await page.waitForFunction(()=>document.querySelector('#about-code').textContent==='DEEPSEEK_PROFILE');
  const report=await page.locator('#diagnostic-text').innerText();
  assert(report.includes('local.deepseek.check'));
  for(const secret of ['fixture-host','fixture-direct','fixture-codex',home,'/Users/','user@',base]){
    assert(!report.includes(secret),'Diagnostic report contains private data');
  }
  await shot('diagnostics-dark',about);
  await click('about-back');
  await shot('about-dark',about);
  await click('about-close');
  if(!await dialog.isVisible())await page.evaluate(()=>window.atomLensShowPlugins());
  await page.evaluate(()=>StructureI18n.setLanguage('en'));
  await page.setViewportSize({width:386,height:632});
  await click('plugin-antigravity');
  await shot('plugins-narrow');
  assert(await page.locator('#plugin-deepseek-profile').isHidden());
  assert.equal(await page.locator('#plugin-install').innerText(),'Install');
  assert.deepEqual(errors,[]);
}

async function main(){
  const home=fs.mkdtempSync(path.join(os.tmpdir(),'lens-plugin-'));
  const write=(name,content)=>{
    const file=path.join(home,name);
    fs.mkdirSync(path.dirname(file),{recursive:true});
    fs.writeFileSync(file,content);
  };
  const config=process.platform==='win32'?'AppData/Local':'Library/Application Support';
  write(config+'/Atom Lens/intro-v1.seen','yes');
  write('.ssh/config','Host fixture-direct\n  HostName localhost\n');
  write('.codex/.codex-global-state.json',JSON.stringify({
    'codex-managed-remote-connections':[{displayName:'Fixture',alias:'fixture-codex'}]
  }));
  write('.dsh/profiles/desktop/cordis.patch.yml','# default: []\n[]\n');
  write('.dsh/profiles/acp/cordis.patch.yml','[]\n');
  write('.dsh/profiles/project-acp/cordis.patch.yml','[]\n');
  fs.mkdirSync(output,{recursive:true});
  const env={...process.env,HOME:home,USERPROFILE:home,LOCALAPPDATA:path.join(home,'AppData/Local'),
    CODEX_HOME:path.join(home,'.codex'),DSH_HOME:path.join(home,'.dsh')};
  const host=spawn(python,['-I','-B','-u',path.join(resources,'native/desktop_host.py')],
    {cwd:resources,env,stdio:['pipe','pipe','inherit']});
  const lines=createInterface({input:host.stdout});
  let browser;
  try{
    const [base]=await once(lines,'line',{signal:AbortSignal.timeout(15000)});
    assert(base.startsWith('http://127.0.0.1:'));
    browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
    await verify(await browser.newPage({viewport:{width:1140,height:780},colorScheme:'light',locale:'zh-CN'}),base,home);
  }finally{
    if(browser)await browser.close();
    lines.close();
    if(host.exitCode===null){
      const exit=once(host,'exit');
      host.stdin.end();
      await exit;
    }
    fs.rmSync(home,{recursive:true,force:true});
  }
  console.log('Plugin manager, isolated DeepSeek registration, agent consent, diagnostics and layout passed.');
}
main().catch(error=>{
  console.error(error.stack?.replace(/http:\/\/127\.0\.0\.1:\d+\/[^/]+/g,'[local desktop]').slice(0,700));
  process.exitCode=1;
});
