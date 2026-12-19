/* A Mac pairing belongs to one browser. Server results never select another device. */
'use strict';
const assert=require('node:assert/strict');
const {createHash,webcrypto}=require('node:crypto');
const fs=require('node:fs'),vm=require('node:vm');
const code=fs.readFileSync('plugin/web/snapshot.js','utf8');

function client(store,readable=true){
  const window={get localStorage(){
    if(!readable)throw Error('sandbox');
    return {getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
  }};
  const sandbox={window,module:{exports:{}},crypto:webcrypto,TextEncoder};
  vm.runInNewContext(code,sandbox);
  return sandbox.module.exports.SaveTargets;
}
function device(model,ch,secret){
  const pairHash=createHash('sha256').update('atom-lens-v2:'+secret).digest('hex');
  return {model,receiver:ch.repeat(64),session:ch.repeat(32),pairHash};
}
async function main(){
  const miniCode='1'.repeat(32),airCode='2'.repeat(32);
  const mini=device('Mac mini','a',miniCode),air=device('MacBook Air','b',airCode);
  const host={receivers:[air,mini]},left=new Map(),right=new Map();
  let m=client(left),a=client(right);
  assert.equal(m.resolve(host,'local'),null);
  assert.equal(m.resolve({receivers:[air]},'local'),null);
  await assert.rejects(m.pair(host,'123'),/配对/);
  await assert.rejects(m.pair(host,'3'.repeat(32)),/不匹配/);
  await assert.rejects(m.pair({receivers:[mini,{...air,pairHash:mini.pairHash}]},miniCode),/不匹配/);
  await assert.rejects(m.pair({receivers:[{...mini,model:'<img>'}]},miniCode),/不匹配/);
  assert(m.remember(await m.pair(host,miniCode)));
  assert(a.remember(await a.pair(host,airCode)));
  assert.deepEqual([...left.values()],[mini.receiver]);
  assert.deepEqual([...right.values()],[air.receiver]);
  m=client(left);a=client(right);
  assert.equal(m.resolve(host,'local').receiver,mini.receiver);
  assert.equal(a.resolve(host,'local').receiver,air.receiver);
  assert.equal(m.resolve(host,air.receiver).receiver,air.receiver);
  assert.equal(m.resolve(host,'local').receiver,mini.receiver);
  assert.equal(m.resolve({receivers:[air]},'local'),null);
  assert.equal(a.resolve({receivers:[air]},mini.receiver),null);
  assert.equal(m.resolve({receivers:[mini,mini]},'local'),null);
  assert.equal(m.resolve({nativePicker:true},'local').destination,'native');
  assert.equal(m.resolve({...host,desktopPicker:true},air.receiver).receiver,air.receiver);
  assert.equal(a.resolve(host,'server').destination,'server');
  const guest=client(new Map(),false);
  guest.capabilities({downloadFile:{}});
  assert.equal(guest.resolve(host,'local').destination,'download');
  assert.equal(guest.resolve({host:'old'},'local'),null);
  assert.equal(guest.remember(mini.receiver),false);
  assert.equal(guest.resolve(host,'local').receiver,mini.receiver);
  assert.equal(guest.resolve({receivers:[air]},'local'),null);
  console.log('Mac pairing, private browser state, one-off target, direct download and no failover passed.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
