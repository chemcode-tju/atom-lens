'use strict';
// Exercise the actual Electron main-process shortcut and menu handlers without
// spawning a backend, creating a browser profile, or touching app preferences.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../native/windows/main.cjs'), 'utf8');
const electron = {
  app: {setAppUserModelId() {}, requestSingleInstanceLock: () => false, quit() {}},
  Menu: {buildFromTemplate: template => template},
};
const workspace = vm.runInNewContext(source + '\n' + String.raw`
  ({
    attach(owner, locale) {
      window = owner; ready = true; baseURL = 'http://127.0.0.1/test/'; language = locale;
      setWorkspaceMenu(owner);
      return onWorkspaceInput.bind(null, owner);
    },
    update(value) {updateInProgress = value;},
  })
`, {
  process: {resourcesPath: __dirname, execPath: process.execPath},
  require(name) {
    if (name === 'electron') return electron;
    if (name === './structure-save.cjs') return {StructureSaves: class {}};
    if (name === './window-helpers.cjs') return {};
    return require(name);
  },
  console: {warn() {}},
});
const actions = [];
let modal = false, frameModal = false, frameVisible = true, focused = true, enabled = true;
let closes = 0, menu, url = 'http://127.0.0.1/test/';
const renderer = {
  CSS: {supports: () => true},
  document: {
    querySelector: selector => selector === 'dialog:modal' && modal,
    querySelectorAll: () => [{
      getClientRects: () => frameVisible ? [{}] : [],
      contentDocument: {querySelector: () => frameModal},
    }],
  },
  window: {
    atomLensTabAction: action => { actions.push(action); return true; },
    atomLensOpenLocal: () => actions.push('open'),
    atomLensShowServers: () => actions.push('servers'),
  },
};
const owner = {
  isDestroyed: () => false, isFocused: () => focused, isEnabled: () => enabled,
  setMenu(value) { menu = value; }, setMenuBarVisibility: value => assert.equal(value, false),
  close() { closes++; },
  webContents: {isDestroyed: () => false, getURL: () => url, executeJavaScript: code => vm.runInNewContext(code, renderer)},
};
const handle = workspace.attach(owner, 'en');
async function press(key, options = {}, consumed = true) {
  let prevented = 0;
  handle({preventDefault() {prevented++;}}, {type: 'keyDown', control: true, key, ...options});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(prevented, Number(consumed), key);
}

(async () => {
  for (const [key, shift, action] of [
    ['t', false, 'new'], ['W', false, 'close'], ['T', true, 'reopen'], ['a', true, 'search'], ['L', true, 'fold'],
    ['Tab', false, 'next'], ['Tab', true, 'previous'], ['o', false, 'open'], ['k', false, 'servers'],
    ...Array.from('123456789', digit => [digit, false, digit]),
  ]) {
    await press(key, {shift});
    assert.deepEqual(actions.splice(0), [action]);
  }
  assert.equal(closes, 0);
  for (const options of [{type: 'keyUp'}, {alt: true}, {control: false}, {meta: true}, {isComposing: true}])
    await press('t', options, false);
  for (const key of ['0', 'a', 'z', 'Tab']) await press(key, {control: key !== 'Tab'}, false);
  await press('w', {isAutoRepeat: true});
  await press('w', {shift: true}, false);
  modal = true; await press('w'); modal = false;
  frameModal = true; await press('w');
  enabled = false; frameModal = false; await press('w'); enabled = true;
  workspace.update(true); await press('w'); workspace.update(false);
  focused = false; await press('w'); focused = true;
  const trusted = url; url = 'about:blank'; await press('w'); url = trusted;
  assert.deepEqual(actions, []);
  frameVisible = false; frameModal = true; await press('w');
  assert.deepEqual(actions.splice(0), ['close']);
  frameModal = false;
  for (const item of menu.flatMap(group => group.submenu).filter(item => item.click)) {
    assert.equal(item.registerAccelerator, false);
    await item.click();
  }
  assert.deepEqual(actions.splice(0), ['new', 'open', 'servers', 'close', 'reopen', 'search', 'next', 'previous', 'vertical', 'fold']);
  workspace.attach(owner, 'zh-CN');
  assert.match(menu[1].label, /标签页/);
  delete renderer.window.atomLensTabAction;
  await press('w');
  renderer.window.atomLensTabAction = () => { throw new Error('renderer unavailable'); };
  await press('w');
  renderer.window.atomLensTabAction = async () => false;
  await press('t');
  assert.equal(closes, 0);
  await press('w');
  assert.equal(closes, 1);
  renderer.window.atomLensTabAction = async () => { workspace.attach({...owner}, 'en'); return false; };
  await press('w');
  assert.equal(closes, 1, 'pending close must not touch a replacement workspace');
  console.log('Windows tab menus and keyboard dispatch passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
