'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {randomBytes} = require('node:crypto');
const {gzipSync} = require('node:zlib');
const os = require('node:os');
const path = require('node:path');
const {File} = require('node:buffer');
const resources = process.env.ATOM_LENS_TEST_RESOURCES;
const downloads = require(resources ? path.join(resources, 'atom-lens/plugin/web/structure-downloads.js')
                                    : '../plugin/web/structure-downloads.js');
const {StructureSaves, validName} = require(resources ? path.join(resources, 'app/structure-save.cjs')
                                                      : '../native/windows/structure-save.cjs');

async function test(folder) {
  const writer = new StructureSaves();
  const target = name => path.join(folder, name);
  const pending = () => fs.readdirSync(folder).filter(name => name.endsWith('.partial'));
  for (const name of ['unsafe.json','report.lens.json.sh','.DS_Store', 'foo.exe', 'POSCAR.exe', '../structure.xyz', 'sub\\test.xyz', 'C:Z.xyz',
                      'test.xyz:ads.txt', 'nul.extxyz', 'CON.XYZ', 'name.gz', 'x.xyz\n']) {
    assert.equal(validName(name, 42), false, name);
  }
  for (const name of ['report.lens.json','POSCAR', 'POSCAR_2', 'POSCAR-slab', 'CONTCAR_opt', '水.XYZ.gz', 'sample.lammpstrj.gz', 'md.trr', 'traj.dump.GZ', 'Cu.vasp']) {
    assert.equal(validName(name, 9), true, name);
  }
  const begin = {name:'data.xyz',size:2};
  const {handle} = writer.begin(target(begin.name), begin);
  assert.throws(()=>writer.process('structureAppend',{handle,offset:1,data:'YWI='}));
  assert.throws(()=>writer.process('structureAppend',{handle,offset:0,data:'YWJj'}));
  assert.throws(()=>writer.process('structureAppend',{handle,offset:0,data:'!!=='}));
  assert.throws(()=>writer.process('structureFinish',{handle}));
  assert.deepEqual(writer.process('structureAppend',{handle,offset:0,data:'YWI='}), {next:2});
  fs.writeFileSync(target(begin.name), 'untouched');
  assert.throws(()=>writer.process('structureFinish',{handle}));
  assert.equal(fs.readFileSync(target(begin.name),'utf8'), 'untouched');
  assert.throws(()=>writer.begin(target(begin.name), begin));
  assert.deepEqual(pending(), []);
  writer.begin(target('cancel.xyz'),begin);
  writer.close();
  assert.deepEqual(pending(), []);

  global.readGeneration = 7;
  global.fileRef = {name:'real.lammpstrj.gz',token:'selected-by-host'};
  global.originalPick = null;
  global.doc = {source:{version:'opened'}};
  const original = gzipSync(randomBytes(1700087));
  let malformed = false;
  global.StructureHostFiles = {async call(args) {
    assert.equal(args.token, fileRef.token);
    assert.equal(args.action, 'original');
    if (!args.version) {
      assert.equal(args.openedVersion, 'opened');
      return {supported:true,version:'pinned',size:original.length};
    }
    assert.equal(args.version, 'pinned');
    assert.ok(args.length <= 786432);
    return {size:original.length,version:malformed?'wrong':'pinned',offset:args.offset,
            data:original.subarray(args.offset,args.offset+args.length).toString('base64')};
  }};
  let choose = true;
  const actions = {append:'structureAppend',finish:'structureFinish',cancel:'structureCancel'};
  global.request = async (method, params) => {
    assert.equal(method, 'atomlens/structure-file');
    if (params.operation === 'begin')
      return choose ? writer.begin(target(params.name), params) : {cancelled:true};
    return writer.process(actions[params.operation], params);
  };
  downloads.capabilities({atomLensSaveStructure:true});
  const checkpoints = [];
  const result = await downloads.saveOriginal((offset,total) => {
    checkpoints.push(offset);
    assert.equal(total,original.length);
    assert.ok(!fs.existsSync(target(fileRef.name)));
  });
  assert.deepEqual(checkpoints,[0,786432,1572864,original.length]);
  assert.equal(result.path,target(fileRef.name));
  assert.deepEqual(fs.readFileSync(result.path), original);
  await assert.rejects(downloads.saveOriginal(),/already exists/);
  fileRef.name='aborted.xyz.gz';
  const cancelled = await downloads.saveOriginal(offset => {if (offset) downloads.cancel();});
  assert.ok(cancelled.cancelled);
  assert.ok(!fs.existsSync(target(fileRef.name)));
  await assert.rejects(downloads.saveOriginal(offset=>{if (offset) readGeneration++;}),/取消/);
  malformed = true;
  await assert.rejects(downloads.saveOriginal(),/无效/);
  assert.deepEqual(pending(), []);
  const report = await downloads.saveStructure('analysis.lens.json','{"format":"atom-lens.analysis/1"}');
  assert.equal(JSON.parse(fs.readFileSync(report.path)).format,'atom-lens.analysis/1');
  assert.throws(()=>downloads.saveStructure('analysis.json','{}'));
  choose = false;
  assert.ok((await downloads.saveStructure('water.extxyz','1\n\nH 0 0 0\n')).cancelled);
  choose = true;
  const text='2\n水\nH 1 0 0\nO 1 1 1\n';
  const textFile = await downloads.saveStructure('水.extxyz',new Blob([text]));
  assert.equal(fs.readFileSync(textFile.path,'utf8'),text);
  assert.throws(()=>downloads.saveStructure('../x.xyz', 'untrusted'));
  originalPick = new File([Buffer.from([0,255,1,255])], 'dump.exe');
  assert.equal(downloads.sourceName(), 'dump.exe');
  const picked = await downloads.saveOriginal();
  assert.equal(path.basename(picked.path),'dump.exe.txt');
  assert.deepEqual(fs.readFileSync(picked.path),Buffer.from([0,255,1,255]));
  downloads.capabilities({});
  await assert.rejects(downloads.saveOriginal(),/桌面版/);
  downloads.capabilities({downloadFile:{}});
  originalPick = new File([original],'sample.dump.gz');
  global.request = async (method,params)=>{
    assert.equal(method,'ui/download-file');
    const resource=params.contents[0].resource;
    assert.deepEqual(Buffer.from(resource.blob,'base64'),original);
    assert.ok(resource.uri.endsWith('sample.dump.gz'));
    return {};
  };
  assert.equal((await downloads.saveOriginal()).cancelled,false);
  assert.deepEqual(pending(), []);
  console.log('Structure downloads: exact gzip, chunks, cancellation, stale bindings, atomic publication and host fallback passed.');
}

async function main() {
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),'atomlens-save-test-'));
  try { await test(folder); }
  finally { fs.rmSync(folder,{recursive:true,force:true}); }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
