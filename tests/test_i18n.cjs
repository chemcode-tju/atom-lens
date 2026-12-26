const assert=require('node:assert/strict');
const fs=require('node:fs');
const {translate,catalog}=require('../plugin/web/i18n.js');
assert.equal(translate('显示设置'),'Display settings');
assert.equal(translate('自动识别：XYZ'),'Detected XYZ');
assert.equal(translate('自动识别：LAMMPS dump'),'Detected LAMMPS dump');
assert.equal(translate('配套：'),'Companions: ');
assert.equal(translate('元素按 GRO 原子名识别'),'Elements inferred from GRO atom names');
assert.equal(translate('Linux x86_64 · Python 3.11\n后端：0.13.5\nCodex：0.13.3 · 待同步'),
 'Linux x86_64 · Python 3.11\nBackend: 0.13.5\nCodex: 0.13.3 · Sync required');
assert.equal(translate('0.13.5 · 已同步并验证，新启动的插件将使用此版本 · 未启用'),
 '0.13.5 · Verified and synced for new plugin processes · Disabled');
assert.equal(translate(' 显示设置 '),' Display settings ');
assert.equal(translate('显示设置','zh-CN'),'显示设置');
assert.equal(translate('已应用：8 个原子 · 参考帧 0'),'Applied: 8 atoms · reference frame 0');
assert.equal(translate('加载停止：第 4 帧不完整（保留已加载的 3 帧）'),'Loading stopped: Incomplete frame 4 (3 loaded frames retained)');
assert.equal(translate('完整读取失败：当前主机 nd3 上没有此文件：/data/结构/POSCAR'),'Could not read full file: File not found on nd3: /data/结构/POSCAR');
assert.equal(translate('距离 1–2：1.2500 Å'),'Distance 1–2: 1.2500 Å');
assert.equal(translate('/data/结构/POSCAR'),'/data/结构/POSCAR');
assert.equal(translate('已保存：/data/结构/快照.png'),'Saved: /data/结构/快照.png');
// Every static UI text/tooltip must have an English translation. Do not test
// user data (filenames, chemical symbols or source) as translatable strings.
const html=['plugin/web/index.html','plugin/web/workbench.html','native/desktop.html','native/about.html'].map(path=>fs.readFileSync(path,'utf8').split('<script src="i18n.js">')[0].split('<script>')[0]).join('\n');
for(const match of html.matchAll(/>([^<>]*[\p{Script=Han}][^<>]*)<|(?:title|aria-label|placeholder|alt|label)="([^"]*[\p{Script=Han}][^"]*)"/gu)){
 const text=(match[1]||match[2]).trim();if(text==='简体中文')continue;
 assert.ok(!/[\p{Script=Han}]/u.test(translate(text)),`Missing UI translation: ${text}`);
}
for(const [key,en] of Object.entries(catalog)){
 assert.ok(!/[\p{Script=Han}]/u.test(en),key);
 assert.deepEqual([...key.matchAll(/\{\d+\}/g)].map(m=>m[0]).sort(),[...en.matchAll(/\{\d+\}/g)].map(m=>m[0]).sort(),key);
}
console.log('Localization: static UI coverage, parameterized errors, nested diagnostics and user paths passed.');
