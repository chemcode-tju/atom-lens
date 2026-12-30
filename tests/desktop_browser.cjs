/* Real desktop HTTP host for Playwright. The caller provides a temporary HOME
 * so a second invocation can test on-disk behavior after a full restart. */
'use strict';
const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {once}=require('node:events');
const path=require('node:path');
const {createInterface}=require('node:readline');

module.exports=async function withDesktopPage(browser,home,options,verify){
  const env={...process.env,HOME:home,USERPROFILE:home,LOCALAPPDATA:path.join(home,'AppData/Local'),
    CODEX_HOME:path.join(home,'.codex'),DSH_HOME:path.join(home,'.dsh')};
  const host=spawn(process.env.ATOM_LENS_TEST_PYTHON||'python3',['-I','-B','-u','native/desktop_host.py'],
    {cwd:path.resolve(__dirname,'..'),env,stdio:['pipe','pipe','inherit']});
  const lines=createInterface({input:host.stdout});
  try{
    const [base]=await once(lines,'line',{signal:AbortSignal.timeout(15000)});
    assert(base.startsWith('http://127.0.0.1:'));
    const page=await browser.newPage(options);
    try{
      page.setDefaultTimeout(10000);
      await verify(page,base);
    }finally{await page.close();}
  }finally{
    lines.close();
    if(host.exitCode===null&&host.signalCode===null){
      const exit=once(host,'exit');
      host.stdin.end();
      await exit;
    }
  }
};
