"use strict";
const $ = id => document.getElementById(id);
const pending = new Map();
let nextId = 1, hostName = "当前主机", fileRef, doc, frameIndex = 0, frameData, views;
let selection = [], timer = null, loading = false, readGeneration = 0;
let displayState = new StructureSelection.DisplayState();
let streamComplete = true, binaryTrajectory = false, pickedFile = false;
let originalPick = null;
let drift = null, paintTicket = 0, selectionTicket = 0, snapshotTicket = 0, snapshotData = null;
let snapshotHost = null, activeRecord = null, snapshotSaving = false;
let navigationTarget = null, navigationTask = null;
let playbackGeneration = 0, framePress=null;
let timelineSeek=null,viewVisible=true,resumeWhenVisible=false,tickLayout='';
let comparisonView=false;
let concurrentIndex=false;
let desktopLanguage=false;
let desktopTabs=false;
let inspector,analysis;
let ionScope=null;
const repeatControl=StructureRepeat.controls($("cell-repeat"),applyRepeat);
function applyRepeat(counts) {
  views.changeRepeat(counts);
  // A wider water grid may switch between a contour and individual atoms.
  repeatControl.setVisible(views.visibleIndices.length);
  sceneControls.sync(frameData,views.solvent);
}
const sceneControls=StructureSceneControls.create($,patch=>views?.changeMaterials(patch),()=>{
  if(savedAtomicControls)syncProteinControls();
  scheduleRender();
});
let playback = {fps:60, speed:1, step:1, loop:true};
function afterPaint(callback) { requestAnimationFrame(() => setTimeout(callback, 0)); }
function scheduleRender(reset = false) { const ticket=++paintTicket; afterPaint(() => { if(ticket===paintTicket)render(reset); }); }
function clearFollow() { drift=null;$("drift-enabled").checked=false;$("drift-state").textContent="未启用"; }
const defaultAtoms={style:"sphere",palette:"jmol",scale:1,labels:false};
const atomDefaults={...defaultAtoms};
let savedAtomicControls=null;
function syncProteinControls() {
  const active=!!savedAtomicControls;
  $("palette").parentElement.hidden=active&&!selection.length&&$("protein-color").value!=="element";
  $("protein-key").hidden=!active||$("protein-color").value!=="structure";
  const skeleton=StructureProtein.cartoons.has(atomDefaults.style);
  $("protein-sidechains").parentElement.hidden=!skeleton;
  const detail=selection.length||analysis?.near||$("protein-sidechains").checked||
    (savedAtomicControls?.hasWater&&$("solvent-mode").value==="atoms")||($("protein-ligands").checked&&savedAtomicControls?.ligandHydrogen);
  $("protein-hydrogens").parentElement.hidden=!savedAtomicControls?.hasHydrogen||(skeleton&&!detail);
}
function setupProtein(frame) {
  const protein=frame?.protein;
  if(!protein&&!savedAtomicControls)return;
  $("protein-controls").hidden=$("protein-styles").hidden=$("protein-summary").hidden=!protein;
  if(!protein) {
    atomDefaults.style=savedAtomicControls.style;atomDefaults.labels=savedAtomicControls.labels;
    for(const id of ["cell","wrap","hbonds"]) {
      $(id).checked=savedAtomicControls[id];$(id).disabled=false;
    }
    savedAtomicControls=null;
  } else {
    savedAtomicControls={style:atomDefaults.style,labels:atomDefaults.labels,hasHydrogen:protein.hasHydrogen,hasWater:protein.hasWater,
      ligandHydrogen:protein.hasHydrogen&&frame.atoms.some(a=>a.kind==='ligand'&&StructureProteinBonds.hydrogen(a.elem))};
    atomDefaults.labels=false;
    for(const id of ["cell","wrap","hbonds"]){
      savedAtomicControls[id]=$(id).checked;$(id).checked=false;
    }
    $("cell").disabled=$("wrap").disabled=!frame.cell;
    const chains=[...protein.chains.values()];
    const count=chains.reduce((n,c)=>n+c.count,0);
    $("protein-summary").textContent=protein.unknownChains?count+" 个残基 · 未标链":chains.length+" 条链 · "+count+" 个残基"+(!protein.md&&doc.count>1?" · "+doc.count+" 个模型":"");
    atomDefaults.style=protein.defaultStyle;
    $("protein-color").value=protein.unknownChains?"sequence":chains.length===1?"structure":"chain";
    const chain=$("protein-chain");
    chain.replaceChildren(chain.options[0],...chains.map(c=>{
      const option=new Option([c.name||"未命名链",c.polymer,c.count].filter(Boolean).join(" · "),String(c.index));
      option.dataset.chain=c.name;
      return option;
    }));
    chain.selectedIndex=0;chain.parentElement.hidden=chains.length===1;
    for(const [i,color] of Object.values(StructureProtein.secondary).entries())
      $("protein-key").children[i].style.setProperty("--key-color","#"+color.toString(16).padStart(6,"0"));
    $("protein-ligands").parentElement.hidden=!protein.hasLigand;
    $("protein-ligands").checked=true;
    $("protein-sidechains").checked=$("protein-hydrogens").checked=false;
  }
  syncProteinControls();
  $("style").value=atomDefaults.style;
}
function proteinSettings() {
  if(!frameData?.protein)return null;
  return Object.freeze({chain:$("protein-chain").selectedOptions[0]?.dataset.chain??null,
    color:$("protein-color").value,sidechains:$("protein-sidechains").checked,
    ligands:$("protein-ligands").checked,water:$("solvent-mode").value!=="hidden",
    hydrogens:$("protein-hydrogens").checked});
}
function sceneSettings() {
  return StructureScene.settings(frameData,{...atomDefaults,...analysis?.settings(),light:$("lighting").value,
    water:$("ion-enabled").checked?{cutoff:Number($("ion-cutoff").value),only:$("ion-only").checked,scope:ionScope}:null,
    protein:proteinSettings(),cell:$("cell").checked,repeat:repeatControl.value,
    cellStyle:sceneControls.cellStyle(),solvent:sceneControls.solvent(),
    hbonds:$("hbonds").checked,wrap:$("wrap").checked,drift,display:displayState});
}
function send(method, params) { window.parent.postMessage({ jsonrpc: "2.0", method, params }, "*"); }
function request(method, params, timeoutMs = 60000) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => { pending.delete(id); reject(Error(`请求超时：${method}`)); }, timeoutMs);
    pending.set(id, { resolve, reject, timeout });
    window.parent.postMessage({ jsonrpc: "2.0", id, method, params }, "*");
  });
}
function gridProgress(generation) {
  return ratio=>{
    if(generation!==readGeneration)throw Error('结构文件已关闭');
    $("status").hidden=false;$("status").classList.add("loading-grid");
    $("status").textContent="正在读取体数据 · "+Math.round(100*ratio)+"%";
  };
}
function showImportNote(text) {
  const fragments=document.createDocumentFragment();
  for(const [i,part] of text.split(/ · |；(?=部分元素|未提供 units)/).entries()) {
    if(i)fragments.append(' · ');
    const span=document.createElement('span');
    if(part.startsWith('配套：')){
      // A companion may have a literal name like “设置”. Only translate the label.
      const names=document.createElement('span');
      names.setAttribute('data-no-i18n','');
      names.textContent=part.slice(3);
      span.append('配套：',names);
    }else span.textContent=part;
    fragments.append(span);
  }
  $("import-note").replaceChildren(fragments);
}
function status(text, error = false) { $("status").classList.remove("loading-grid"); $("status").textContent = error ? text : ""; $("status").hidden = !error; }
function displayPlayback(playing) {
  const button = $("play"), label = playing ? "暂停轨迹" : "播放轨迹";
  button.querySelector("use").setAttribute("href", "#i-" + (playing ? "pause" : "play"));
  button.setAttribute("aria-label", label);
  button.title = label;
}
function stop() {
  if(framePress){
    clearTimeout(framePress.delay);framePress=null;
    $("speed-label").textContent=playback.speed+"×";
  }
  ++playbackGeneration; cancelAnimationFrame(timer); timer = null; timelineSeek=null;resumeWhenVisible=false;doc?.setPlayback?.(frameIndex,false);displayPlayback(false); }
function updateTimeline() {
  if (!doc) return;
  const slider=$("timeline"),field=$("frame-number");
  if(Number(slider.max)!==doc.count-1)slider.max=doc.count-1;
  if(!timelineSeek)slider.value=frameIndex;
  if(slider.disabled!==(doc.count<2))slider.disabled=doc.count<2;
  if(Number(field.max)!==doc.count)field.max=doc.count;
  if(!timelineSeek?.finishing&&document.activeElement!==field)field.value=frameIndex+1;
  const fraction=doc.count>1 ? Number(slider.value)/(doc.count-1) : 0;
  slider.parentElement?.style?.setProperty("--played", String(fraction));
  const total = String(doc.count) + (streamComplete ? "" : "+");
  // The document and range use zero-based offsets. Expose the visible frame number.
  slider.setAttribute?.("aria-valuetext",`${Number(slider.value)+1} / ${total}`);
  const countChanged=$("frame-total").textContent!==total;
  const tailHint=doc.source?.incompleteGzip?'gzip 数据尚未写完或已截断，仅显示完整帧。请重新打开以读取新增帧。':
    doc.source?.incompleteTail?'轨迹末帧尚未写完，仅显示完整帧。请重新打开以读取新增帧。':'';
  const notice=$("trajectory-warning");
  if(notice.tailHint!==tailHint){
    notice.tailHint=tailHint;notice.textContent=tailHint;notice.hidden=!tailHint;
    $("tail-indicator").hidden=!tailHint;
    $("tail-indicator").title=tailHint;
    $("frame-total").title=tailHint;
    $("frame-total").classList.toggle("partial",!!tailHint);
  }
  if(countChanged){
    $("frame-total").textContent=total;
    $("frame-number").style?.setProperty("--frame-width",Math.max(3,String(doc.count).length)+"ch");
  }
  const single = streamComplete && doc.count === 1;
  $("trajectory-tools").classList.toggle("single-frame", single);
  $("frame-number").readOnly = single;
  $("first").disabled = $("previous").disabled = frameIndex === 0;
  $("next").disabled = $("last").disabled = frameIndex === doc.count - 1;
  $("play").disabled = !doc.count || single;
  if (!single&&countChanged)updateTicks();
}
function updateTicks() {
  const width=$("ticks").clientWidth;
  if(!doc||!width)return;
  const key=doc.count+'-'+width;
  if(tickLayout===key)return;tickLayout=key;
  const marks=StructureControls.timelineTicks(doc.count,width,()=>0);
  $("ticks").replaceChildren(...marks.slice(1,-1).map(({tickX})=>{
    const mark=document.createElement('span');mark.style.left=tickX+'px';return mark;
  }));
}
function render(reset = false, strict = false, refreshControls = true) {
  if (!doc) return;
  try {
    if(!activeRecord)return;
    frameData = activeRecord.frame;
    $("cell").disabled=!frameData.cell;
    $("wrap").disabled=!StructureGeometry.hasPeriodicCell(frameData);
    if (!views) views = new StructureViews($("viewports"), chooseAtom, chooseBox, comparisonView);
    selection = selection.filter(i => i < frameData.atoms.length);
    repeatControl.sync(frameData);
    const scene=StructureScene.build(frameData,sceneSettings());
    views.renderScene(scene,selection,reset);
    repeatControl.setVisible(views.visibleIndices.length);
    sceneControls.sync(frameData,views.solvent);
    analysis?.rendered();
    const ions=scene.options.ions;
    $("ion-summary").hidden=!ions;
    if(ions)for(const kind of ["plus","minus","shared"]){
      const counter=$("ion-"+kind),text=String(ions.counts[kind]);
      if(counter.textContent!==text)counter.textContent=text;
    }
    updateTimeline();
    if (!$("source-panel").hidden) $("source").value = doc.source?.original??activeRecord.text;
    $("source-title").textContent = doc.source?.original ? "文件源码" :
      doc.source?.modelCoordinates ? `第 ${frameIndex + 1} 个模型的坐标` :
      doc.vaspPreview ? `第 ${frameIndex + 1} 帧 VASP 源码` : doc.xyz ? `第 ${frameIndex + 1} 帧源码` : "VASP 文件源码";
    updateSelection(refreshControls);
    inspector?.update(frameData,frameIndex,selection,false,ions);
  } catch (error) { stop(); status(error.message, true); if(strict)throw error; }
}
function describeSelection(atoms,indices) {
  const count=indices.length,panel=$("atom-panel");
  panel.hidden=!count;
  if(!count)return;
  const single=count===1,group=count>4;
  const title=$("atom-title"),measurement=$("measurement"),list=$("atom-list");
  const first=atoms[indices[0]];
  const identity=a=>a.kind?[a.chain,a.residue+a.resid,a.name].filter(Boolean).join(" · "):null;
  title.textContent=single?identity(first)||`${first.elem} #${indices[0]+1}`:group?`已选 ${count}`:'';
  const pbc=views.scene?.options.measurePbc;
  measurement.textContent=single||group?'':StructureSelection.measure(frameData.atoms,indices,StructureFields.image(frameData,pbc));
  measurement.title=pbc?'按最近周期镜像测量':'按原始坐标测量';
  if(single){
    if(panel.dataset.kind!=='atom'){
      list.replaceChildren(...['X','Y','Z'].map(axis=>{
        const pair=document.createElement('span'),label=document.createElement('b');
        label.textContent=axis;
        pair.append(label,document.createTextNode(''));return pair;
      }),document.createTextNode('Å'));
    }
    ['x','y','z'].forEach((axis,i)=>{list.children[i].lastChild.data=(first[axis]+(frameData.origin?.[i]??0)).toFixed(4);});
  }else{
    list.textContent=group?StructureSelection.formula(atoms,indices):
      indices.map(i=>identity(atoms[i])||`${atoms[i].elem} #${i+1}`).join('  →  ');
  }
  panel.dataset.kind=single?'atom':group?'group':'measure';
}
function updateSelection(refreshControls = true) {
  if(!frameData)return;
  $("ion-scope").disabled=!ionScope&&!selection.some(i=>frameData.atoms[i]?.elem==='O');
  const atoms=views?.scene?.frame.atoms||frameData.atoms;
  describeSelection(atoms,selection);
  analysis?.selectionInfo();
  $("clear-selection").disabled=!selection.length;
  if(refreshControls && $("view-menu").open){
    syncDisplayControls();
    displayGroups.sync();
  }
}
function selectionChanged() {
  stop();
  updateSelection();
  inspector?.update(frameData,frameIndex,selection,true);
  const ticket=++selectionTicket;
  afterPaint(()=>{if(ticket===selectionTicket)views?.updateSelection(selection);});
}
function chooseAtom(index, shortcut = false) {
  if(!shortcut&&views?.mode!=="select")return;
  selection=StructureContext.toggle(frameData,selection,[index],$("select-unit").value);selectionChanged();
}
function chooseBox(indices) {
  if(!indices.length)return;
  selection=StructureContext.toggle(frameData,selection,indices,$("select-unit").value);selectionChanged();
}
function resetDisplayState() {
  displayState = new StructureSelection.DisplayState(); selection = [];
  $("atom-panel").hidden = true;
}
// Form values reflect the current target. Never use a selection's values as scene defaults.
const atomFields = {style:"style",palette:"palette","radius-scale":"scale",labels:"labels","atom-visible":"visible"};
function syncDisplayControls(){
  const local=selection.length>0;
  $("display-scope").textContent=local?"选中原子 · "+selection.length:"全部原子";
  $("scope-clear").hidden=!local;
  $("atom-visible").parentElement.hidden=!local;
  $("show-elements").hidden=local||!frameData;
  $("element-list").hidden=local||!frameData;
  for(const [id,field] of Object.entries(atomFields)){
    if(!local&&field==="visible")continue;
    const value=displayState.valueFor(frameData,selection,atomDefaults,field);
    const control=$(id);
    if(control.type==="checkbox"){
      control.indeterminate=value==="mixed";
      control.checked=value===true;
    }else{
      if(field==='scale'&&control.options){
        const custom=control.querySelector('option[data-custom]');
        if(custom&&custom.value!==String(value))custom.remove();
        if(Number.isFinite(value)&&![...control.options].some(o=>o.value===String(value))){
          const option=new Option(Number((value*100).toPrecision(5))+'%',String(value));
          option.dataset.custom='';control.append(option);
        }
      }
      control.value=String(value);
    }
  }
  if(savedAtomicControls)syncProteinControls();
  if(!local&&frameData)populateElements();
}
function populateElements(){
  // Aggregate in a single pass only while the menu is open.
  const elements=new Map();
  for(const [i,atom] of frameData.atoms.entries()){
    if(atom.virtual)continue;
    const visible=displayState.overrides.get(i)?.visible??!displayState.hiddenElements.has(atom.elem);
    elements.set(atom.elem,(elements.get(atom.elem)||0)|(visible?1:2));
  }
  const list=$("element-list");
  $("show-elements").disabled=![...elements.values()].some(mask=>mask&2);
  const names=[...elements.keys()].sort();
  if(list.dataset.elements!==names.join(" ")){
    list.dataset.elements=names.join(" ");
    list.replaceChildren(...names.map(elem=>{
      const button=document.createElement('button');
      button.type='button';button.dataset.noI18n='';button.textContent=elem;
      button.onclick=()=>{
        displayState.setElement(frameData,elem,button.getAttribute('aria-pressed')!=='true');
        syncDisplayControls();scheduleRender();
      };
      return button;
    }));
  }
  // The swatches identify the element preset, independent of UI themes.
  const colors=StructureAppearance.palette(atomDefaults.palette,$3Dmol.elementColors);
  for(const button of list.children){
    const elem=button.textContent;
    const mask=elements.get(elem);
    const color=colors[elem==='D'||elem==='T'?'H':elem]??0xff1493;
    button.style.setProperty('--element-color','#'+color.toString(16).padStart(6,'0'));
    button.setAttribute('aria-pressed',mask===3?'mixed':String(mask===1));
  }
}
$("clear-selection").onclick=$("scope-clear").onclick=()=>{selection=[];selectionChanged();};
$("show-elements").onclick=()=>{displayState.showAll();syncDisplayControls();scheduleRender();};
for(const [id,field] of Object.entries(atomFields)){
  const control=$(id);
  control.onchange=()=>{
    const value=control.type==="checkbox"?control.checked:field==="scale"?Number(control.value):control.value;
    if(value==="mixed"||(field==="scale"&&!Number.isFinite(value)))return;
    if(selection.length){
      displayState.apply(frameData,selection,{[field]:value});
    }else if(field!=="visible"){
      atomDefaults[field]=value;
      // An all-atoms edit replaces only this field, preserving other overrides.
      displayState.clearField(field);
    }
    syncDisplayControls();scheduleRender();
  };
}
$("reset-display").onclick=()=>{
  if(selection.length)displayState.reset(frameData,selection);
  else {
    displayState=new StructureSelection.DisplayState();
    Object.assign(atomDefaults,defaultAtoms);
    if(savedAtomicControls)atomDefaults.style=frameData.protein.defaultStyle;
  }
  syncDisplayControls();scheduleRender();
};
async function go(index) {
  if(!doc)return;
  navigationTarget=Math.max(0,Math.min(doc.count-1,Math.trunc(Number(index)||0)));
  go.target=navigationTarget;
  if(navigationTask)return navigationTask;
  const currentDoc=doc,generation=readGeneration;
  navigationTask=(async()=>{
    try {
      while(navigationTarget!==null&&doc===currentDoc&&generation===readGeneration) {
        const target=navigationTarget;navigationTarget=null;
        const record=await currentDoc.get(target);
        if(doc!==currentDoc||generation!==readGeneration)return;
        if(navigationTarget!==null&&navigationTarget!==target)continue;
        navigationTarget=null; // A final change event can repeat the last slider input.
        // Coordinates change every frame. Rebuild the open display menu only if its targets change.
        const nextAtoms=record.frame.atoms;
        const refreshControls=$("view-menu").open && (frameData.atoms.length!==nextAtoms.length ||
          frameData.atoms.some((a,i)=>a.elem!==nextAtoms[i].elem || a.id!==nextAtoms[i].id));
        selection=StructureSelection.remap(frameData,record.frame,selection);
        displayState.transition(frameData,record.frame);
        activeRecord=record;frameData=record.frame;frameIndex=target;status("");
        let driftStopped=false;
        if(drift&&StructureSelection.remap(drift.referenceFrame,frameData,drift.indices).length!==drift.indices.length){clearFollow();driftStopped=true;}
        render(false,false,refreshControls);
        if(driftStopped)status('当前帧的原子无法与参考帧对应，已停用质心校正',true);
      }
    }catch(error){if(doc===currentDoc){stop();status(error.message,true);}}
    finally{if(generation===readGeneration)navigationTask=null;}
  })();
  return navigationTask;
}
function discardDocument() {
  $("structure-dialog")?.close();
  globalThis.StructureDownloads?.cancel();
  originalPick=null;
  StructureViewerSync.close();
  repeatControl.sync(null);
  StructureSolvent.clear();
  ionScope=null;
  $("ion-enabled").checked=$("ion-only").checked=false;
  $("ion-controls").hidden=$("ion-summary").hidden=$("ion-options").hidden=true;
  $("ion-scope").textContent="限定到所选氧";
  setupProtein(null);
  doc?.dispose(); doc=null; activeRecord=null; frameData=null; navigationTarget=null; navigationTask=null;
  document.body.classList.remove("has-structure");
  $("analysis-menu").open=false;
  $("analysis-menu").hidden=true;
  $("drift-settings").disabled = true;
  inspector?.clear();
}
async function showDocument(store,generation) {
  if(generation!==readGeneration){store.dispose();return;}
  doc=store;store.setActive?.(viewVisible);store.concurrentIndex=concurrentIndex&&!pickedFile;
  const record=await store.get(0);
  if(generation!==readGeneration)return;
  activeRecord=record;
  const elements=new Set(record.frame.atoms.map(atom=>atom.elem));
  sceneControls.setup(record.frame,elements);
  setupProtein(record.frame);
  if(!StructureGeometry.hasPeriodicCell(record.frame))$("wrap").checked=false;
  analysis.setup(store,record.frame);
  $("ion-controls").hidden=!!record.frame.protein||!elements.has("O")||!(elements.has("H")||elements.has("D")||elements.has("T"));
  displayGroups.setup(elements);
  document.body.classList.add("has-structure");$("drift-settings").disabled=false;
  $("analysis-menu").hidden=false;
  frameIndex=0;streamComplete=store.complete;render(true,true);status('');loading=false;player.show();
  if(store.linked)analysis.open('linked');
  if(record.frame.volume){analysis.open('volume');views.setOrientation('perspective');}
  if(desktopTabs)send('atomlens/first-frame',{});
  // Render the first frame before starting any background index batch.
  afterPaint(()=>store.scan(()=>{if(doc===store){streamComplete=store.complete;updateTimeline();analysis.indexing();}})
    .catch(error=>{if(doc===store){stop();streamComplete=true;updateTimeline();status(`加载停止：${error.message}（保留已加载的 ${store.count} 帧）`,true);}}));
}
async function loadFile(file, reload = false) {
  if (!file?.resourceUri || (!reload && (fileRef?.resourceUri === file.resourceUri || fileRef?.linkUri === file.resourceUri) && (doc || loading))) return;
  if(desktopTabs)send('atomlens/file',{name:file.name,path:file.path});
  pickedFile=false; binaryTrajectory=/\.traj$/i.test(file.name); clearFollow(); resetDisplayState();
  const generation = ++readGeneration;
  stop(); loading = true; streamComplete = false;
  fileRef = file; discardDocument(); frameIndex = 0; selection = [];
  $("source-toggle").hidden = binaryTrajectory; $("source-panel").hidden = true;
  $("filename").removeAttribute("data-empty-title"); $("filename").textContent = file.name; $("import-note").textContent=""; status("正在读取第一帧…");
  try {
    if (file.resourceUri.startsWith('antigravity-file://') && !file.token) {
      // Only the host can read its opaque per-view grant. Never guess a path from the file name.
      const resource=await request('resources/read',{uri:file.resourceUri});
      if(generation!==readGeneration)return;
      const part=resource.contents?.find(item=>item.uri===file.resourceUri);
      if(!part||!(typeof part.text==='string'||typeof part.blob==='string'))throw Error('宿主未返回所选文件');
      const bytes=part.text??Uint8Array.from(atob(part.blob),c=>c.charCodeAt(0));
      const selected=new File([bytes],file.name);
      const imported=await StructureImport.open([selected],{progress:gridProgress(generation),format:$('import-format').value});
      if(generation!==readGeneration){imported.store.dispose();return;}
      originalPick=selected;
      await showDocument(imported.store,generation);
      if(generation===readGeneration)showImportNote(imported.note);
      return;
    }
    const linkedTrajectory = /\.svtraj$/i.test(file.name);
    if (linkedTrajectory) {
      const reply = await request('tools/call', {name:'resolve_lammps_link', arguments:file.token?{token:file.token}:{}});
      if (generation!==readGeneration) return;
      if (!reply.structuredContent?.file) throw Error(reply.content?.[0]?.text || '无效的 Atom Lens 轨迹链接。');
      file = {...reply.structuredContent.file, linkUri:file.resourceUri};
      fileRef = file;
      $("filename").textContent = file.name;
      if(desktopTabs)send('atomlens/file',{name:file.name,path:file.path});
    }
    if($("import-format").value!=="auto" || StructureDensity.type(file.name) || !/^(POSCAR|CONTCAR|XDATCAR)$|\.(?:traj|vasp|(?:ext)?xyz(?:\.gz)?)$/i.test(file.name) || file.companions?.length) {
      const files=await Promise.all([file,...(file.companions||[])].map(StructureHostFiles.open));
      if(generation!==readGeneration)return;
      if(!files[0] && files.length===1) {
        if(/\.gz$/i.test(file.name))throw Error('请使用「按路径打开」读取 gzip 轨迹。');
        const resource=await request('resources/read',{uri:file.resourceUri});
        const part=resource.contents?.[0];
        if (!part) throw Error('Codex 未返回文件内容');
        files[0]=new File([part.text ?? Uint8Array.from(atob(part.blob),c=>c.charCodeAt(0))],file.name);
      }
      const imported=await StructureImport.open(files,{progress:gridProgress(generation),format:linkedTrajectory ? "lammps-dump-text" : $("import-format").value});
      if(generation===readGeneration){
        if(files[0] instanceof Blob)originalPick=files[0];
        else fileRef={...file,openedVersion:files[0]?.version};
      }
      await showDocument(imported.store,generation);
      if(generation===readGeneration)showImportNote([file.discoveryNote,imported.note].filter(Boolean).join(' · '));
      return;
    }
    const call=async args=>{
      const result=await request('tools/call',{name:'read_trajectory_frames',arguments:{...(file.token?{token:file.token}:{}),...args}});
      if(result.isError)throw Error(result.content?.find(c=>c.text)?.text||'分段读取失败');
      return result.structuredContent;
    };
    const batch=await call({offset:0,frameLimit:1});
    if(generation!==readGeneration)return;
    if(batch?.supported===false)return loadFullFile(file);
    await showDocument(StructureTrajectory.host(file.name,call,batch),generation);
    if(generation===readGeneration && file.discoveryNote)showImportNote(file.discoveryNote);
    if(!file.token)request('resources/subscribe',{uri:file.resourceUri}).catch(()=>{});
  }catch(error){if(generation===readGeneration)status(`加载停止：${error.message}`,true);}
  finally{if(generation===readGeneration)loading=false;}
}
async function loadFullFile(file) {
  if (!file?.resourceUri) return;
  if (/\.gz$/i.test(file.name)) { status("请使用「按路径打开」读取 gzip 轨迹。", true); return; }
  if (/\.traj$/i.test(file.name)) { status("当前宿主不支持轨迹分段读取，请使用“打开”选择本地 .traj 文件", true); return; }
  loading = true; const generation = ++readGeneration; stop();
  $("source-toggle").hidden=false;
  fileRef = file; $("filename").removeAttribute("data-empty-title"); $("filename").textContent = file.name; $("import-note").textContent=""; status("");
  try {
    const result = file.token ? await request('tools/call',{name:'read_structure_source',arguments:{token:file.token}}) : await request("resources/read", { uri: file.resourceUri, _meta: { "openai/resource": { representation: "text" } } });
    if(result.isError)throw Error(result.content?.find(c=>c.text)?.text||'结构读取失败');
    if (generation !== readGeneration) return;
    const content = file.token ? result.structuredContent : (result.contents?.find(c => c.uri === file.resourceUri) || result.contents?.[0]);
    if (!content) throw Error("Codex 未返回文件内容");
    let text = content.text;
    if (text === undefined && content.blob) text = new TextDecoder().decode(Uint8Array.from(atob(content.blob), c => c.charCodeAt(0)));
    if (typeof text !== "string") throw Error("文件超过宿主读取限制或不是文本文件");
    if(!file.token&&content.blob)originalPick=new File([Uint8Array.from(atob(content.blob),c=>c.charCodeAt(0))],file.name);
    else if(!file.token&&typeof text==='string')originalPick=new File([text],file.name);
    await showDocument(await StructureTrajectory.local(new Blob([text]),file.name),generation);
    if(!file.token)request("resources/subscribe", { uri: file.resourceUri }).catch(() => {});
  } catch (error) { if (generation === readGeneration) status(`完整读取失败：${error.message}`, true); }
  finally { if (generation === readGeneration) { loading = false; } }
}
window.addEventListener("message", event => {
  if (event.source !== window.parent || event.data?.jsonrpc !== "2.0") return;
  const message = event.data;
  if(message.method==='atomlens/player-pin'&&desktopTabs){player.setPinned(message.params?.pinned===true);return;}
  if(message.method==='atomlens/toggle-controls'&&desktopTabs){player.toggle();return;}
  if(message.method==='atomlens/import'&&desktopTabs){openStructure(message.params.files);return;}
  if(message.method==='atomlens/remote-analysis'&&desktopTabs){
    const {name,report}=message.params;
    openStructure([{name}],'auto',report);
    return;
  }
  if(message.method==='atomlens/language'&&desktopLanguage){StructureI18n.setLanguage(message.params?.language);return;}
  if(message.method==='atomlens/visibility'){
    comparisonView=Boolean(message.params?.comparison);
    views?.setComparison(comparisonView);
    if(viewVisible===Boolean(message.params?.visible))return;
    viewVisible=Boolean(message.params?.visible);doc?.setActive?.(viewVisible);
    if(!viewVisible){const playing=framePress?framePress.resume:timer!==null||timelineSeek?.playing;stop();resumeWhenVisible=playing;}
    else if(resumeWhenVisible){resumeWhenVisible=false;startPlayback(false);}
    return;
  }
  if (pending.has(message.id)) {
    const p = pending.get(message.id); pending.delete(message.id); clearTimeout(p.timeout);
    message.error ? p.reject(Error(message.error.message || "宿主请求失败")) : p.resolve(message.result); return;
  }
  if (message.method === "ui/notifications/tool-input" && message.params?.arguments?.file) loadFile(message.params.arguments.file);
  if (message.method === "ui/notifications/tool-result") {
    const result=message.params?.structuredContent;
    if(result?.host){hostName=result.host;$("path-host").textContent=`${hostName} 上的完整路径`;}
    if(result?.file || result?.choices)openSelectionResult(result);
    else if(result?.browser&&!doc){
      browserSession=result.session;
      $("path-dialog").showModal();
    }
  }
  if (message.method === "notifications/resources/updated" && message.params?.uri === fileRef?.resourceUri) {
    // Keep this opening fixed. A growing source must not reset its index/camera.
    // Reopen explicitly to include newly written frames.
  }
  if (message.method === "ui/resource-teardown" && message.id !== undefined) {
    stop(); discardDocument(); window.parent.postMessage({ jsonrpc: "2.0", id: message.id, result: {} }, "*");
  }
});
function beginTimelineSeek() {
  if(timelineSeek)return;
  const playing=timer!==null;stop();
  timelineSeek={playing,document:doc,generation:readGeneration};doc?.setPlayback?.(frameIndex,true);displayPlayback(playing);
}
async function finishTimelineSeek(target=$("timeline").value) {
  const seek=timelineSeek;if(!seek||seek.finishing)return;
  seek.finishing=true;
  await go(target);
  if(timelineSeek!==seek||seek.document!==doc||seek.generation!==readGeneration)return;
  timelineSeek=null;updateTimeline();
  if(seek.playing&&viewVisible)startPlayback(false);else {doc?.setPlayback?.(frameIndex,false);displayPlayback(false);}
}
$("timeline").addEventListener("pointerdown",beginTimelineSeek);
$("timeline").addEventListener("input",e=>{beginTimelineSeek();go(e.target.value);});
for(const event of ["change","blur"])$("timeline").addEventListener(event,()=>finishTimelineSeek());
for(const event of ["pointerup","pointercancel"])window.addEventListener(event,()=>finishTimelineSeek());
function seekFrameNumber(input) {
  if(!doc||!/^\d+$/.test(input.value)){
    input.value=frameIndex+1;
    return;
  }
  input.value=Math.max(1,Math.min(doc.count,Number(input.value)));
  beginTimelineSeek();
  return finishTimelineSeek(Number(input.value)-1);
}
$("frame-number").addEventListener("change", e => seekFrameNumber(e.target));
$("frame-number").addEventListener("keydown", e => {
  if(e.isComposing)return;
  if(e.key==="Escape"){
    e.preventDefault();e.target.value=frameIndex+1;e.target.blur();return;
  }
  if(e.key!=="Enter")return;
  e.preventDefault();
  const seek=seekFrameNumber(e.target);
  e.target.blur();
  return seek;
});
function singleStep(direction){
  if(!doc)return;
  const base=navigationTask?go.target:frameIndex;
  stop();go(base+direction);
}
function beginFramePress(direction,source){
  if(!viewVisible||!doc||doc.count<2||framePress||timelineSeek)return;
  const resume=timer!==null;
  stop();
  const press=framePress={direction,source,resume,held:false};
  press.delay=setTimeout(()=>{
    if(framePress!==press)return;
    press.held=true;
    $("speed-label").textContent=direction<0?"−2×":"2×";
    startPlayback(false,direction);
  },300);
}
function endFramePress(source,cancel=false){
  if(!framePress||source!==framePress.source)return;
  const {direction,held,resume}=framePress;
  stop();
  if(!held&&!cancel)singleStep(direction);
  else if(resume&&viewVisible)startPlayback(false);
}
for(const [id,direction] of [["previous",-1],["next",1]]){
  const button=$(id);
  button.addEventListener("pointerdown",event=>{
    if(event.button!==0||!event.isPrimary||button.disabled)return;
    button.setPointerCapture(event.pointerId);
    beginFramePress(direction,event.pointerId);
  });
  button.addEventListener("pointerup",e=>endFramePress(e.pointerId));
  for(const type of ["pointercancel","lostpointercapture"])button.addEventListener(type,e=>endFramePress(e.pointerId,true));
  // Keyboard activation and assistive clicks have no pointer sequence.
  button.onclick=event=>{if(!event.detail)singleStep(direction);};
}
function transportKey(code,down){
  if(!down){endFramePress(code);return;}
  if(!doc||!viewVisible||document.querySelector("dialog[open],.header-menu[open],.bottom-menu[open],#chem-choice-menu"))return;
  if(code==="KeyW"){
    if(frameData?.cell&&!$("wrap").disabled)$("wrap").click();
  }else if(code==="Space")$("play").click();
  else if(code==="ArrowLeft"||code==="ArrowRight"){
    beginFramePress(code==="ArrowLeft"?-1:1,code);
    player.show();
  }
}
window.atomLensTransportKey=transportKey;
window.addEventListener("keyup",event=>endFramePress(event.code));
window.addEventListener("blur",()=>{if(framePress)endFramePress(framePress.source,true);});
document.addEventListener("visibilitychange",()=>{if(document.hidden&&framePress)endFramePress(framePress.source,true);});
function startPlayback(restart=true,shuttle=0) {
  if (timer!==null||!viewVisible||!doc?.count || (doc.count < 2 && streamComplete)) return;
  if(restart&&frameIndex===doc.count-1 && streamComplete)go(0);
  displayPlayback(true);
  doc.setPlayback?.(frameIndex,true);doc.prefetch?.(frameIndex,shuttle||playback.step);
  const run=++playbackGeneration;
  let previous=performance.now(), accumulator=0;
  const tick=async now=>{
    if(timer===null||run!==playbackGeneration)return;
    if(streamComplete&&doc.count===1){stop();return;}
    accumulator+=Math.max(0,Math.min(now-previous,250))*playback.fps*(shuttle?2:playback.speed)/1000;previous=now;
    const steps=Math.floor(accumulator);
    if(steps>0){
      accumulator-=steps;
      let target=frameIndex+steps*(shuttle||playback.step);
      if(shuttle)target=Math.min(doc.count-1,Math.max(0,target));
      else if(target>=doc.count){
        if(!streamComplete){target=doc.count-1;accumulator=0;}
        else if(playback.loop)target%=doc.count;
        else {go(doc.count-1);stop();return;}
      }
      if(target!==frameIndex){await go(target);}
    }
    if(timer!==null&&run===playbackGeneration){doc.setPlayback?.(frameIndex,true);doc.prefetch?.(frameIndex,shuttle||playback.step);timer=requestAnimationFrame(tick);}
  };
  timer=requestAnimationFrame(tick);
}
$("play").onclick=()=>{if(timer!==null||timelineSeek?.playing)return stop();startPlayback();};
function updatePlaybackSettings(){
  const fps=Number($("animation-fps").value),step=Number($("playback-step").value),speed=Number($("playback-speed").value);
  if(!Number.isInteger(fps)||fps<1||fps>120||!Number.isInteger(step)||step<1||step>10000||!Number.isFinite(speed)||speed<=0)return;
  playback={fps,speed,step,loop:$("playback-loop").checked};
  $("speed-label").textContent=speed+"×";
}
for(const id of ['animation-fps','playback-speed','playback-step','playback-loop'])$(id).addEventListener('input',updatePlaybackSettings);
$("reset").onclick = () => views?.fit();
$("view-reset").onclick = () => views?.fit();
$("orientation").onchange = event => views?.setOrientation(event.target.value);
$("layout").onchange = event => views?.setLayout(event.target.value);
$("expand").onclick = () => views?.toggleExpand();
for (const mode of ["rotate", "pan", "zoom", "select"]) $(mode).onclick = () => views?.setMode(mode);
$("first").onclick = () => { stop(); go(0); };
$("last").onclick = () => { stop(); if (doc) go(doc.count - 1); };
// Display changes repaint the current scene without altering playback intent.
// The existing playback loop reads these same settings for subsequent frames.
$("lighting").onchange = () => views?.changeLighting($("lighting").value);
for (const id of ["cell", "hbonds", "wrap", "protein-chain",
  "protein-color", "protein-ligands", "protein-sidechains", "protein-hydrogens"]) {
  $(id).onchange=()=>{
    status("");
    if(savedAtomicControls)syncProteinControls();
    if(id==="wrap"&&$("wrap").checked)$("protein-whole").checked=false;
    if(id==="protein-chain"){
      selection=[];render();
      for(const pane of views.panes)views.fit(pane);
    }else scheduleRender();
  };
}
function openPanel(panel) { if(!panel.open)panel.show(); }
StructureControls.draggable($('drift-dialog'));
new ResizeObserver(updateTicks).observe($("ticks"));
inspector=new StructureInspector.Panel(()=>views?.resizeToLayout(),async(index,locate,target)=>{
  if(locate){
    const source=doc;
    stop();
    // The table refreshes less often than the canvas. Locate the displayed row.
    if(target!==frameIndex||navigationTask)await go(target);
    if(source!==doc||target!==frameIndex)return;
    const atom=views.scene.frame.atoms[index],viewer=views.panes[views.active].viewer;
    const view=viewer.getView();
    view.splice(0,3,-atom.x,-atom.y,-atom.z);view[8]=view[9]=0;
    viewer.setView(view);viewer.render();
  }
  selection=locate?[index]:StructureContext.expand(frameData,[index],$("select-unit").value);selectionChanged();
});
analysis=inspector.analysis=new StructureAnalysis.Panel(inspector,{
  get frame(){return frameData;},get index(){return frameIndex;},get views(){return views;},
  get selection(){return selection;},select(ids,rebuild=false){
    selection=ids;
    if(!rebuild){selectionChanged();return;}
    stop();selectionTicket++;render();
    inspector.update(frameData,frameIndex,selection,true);
  },
  go,stop,render,status,scheduleRender
});
// Desktop reads a snapshot through the same decoder and immutable source as playback.
window.atomLensAnalysis={
  available(){return !!doc&&!!frameData&&doc.complete&&!loading;},
  indexing(){return !!doc&&!doc.complete;},
  summary(){return this.available()?{count:doc.count,selected:selection.length}:null;},
  serverInput(){
    if(!this.available()||pickedFile||!fileRef?.path||$("import-format").value!=="auto")return null;
    const inputs=[fileRef,...(fileRef.companions||[])];
    if(inputs.some(f=>!f.path||!f.sourceVersion))return null;
    return {initial:frameIndex,files:inputs.map(f=>({path:f.path,version:f.sourceVersion,
      metadata:typeof f.metadataText==='string'}))};
  },
  capture(stride=1){
    if(!this.available())throw Error('请先打开已完成索引的轨迹');
    stop();
    const store=doc,generation=readGeneration,initial=frameData,indices=selection.slice(),count=doc.count;
    const read=store.seriesReader?.(count-1,stride)??(index=>store.get(index));
    const valid=()=>doc===store&&generation===readGeneration&&count===store.count;
    return {
      valid,count,selection:indices.map(i=>i+1),
      async read(index){
        if(!valid())throw Error('轨迹已切换，请重新分析');
        const {frame}=await read(index);
        const remapped=StructureSelection.remap(initial,frame,indices);
        if(remapped.length!==indices.length)throw Error('无法跨帧跟踪所选原子');
        return StructureLinkedData.record(frame,index,remapped);
      },
      attach(report){
        if(!valid())throw Error('轨迹已切换，请重新分析');
        analysis.linked.install(StructureLinkedData.validate(report,count),store);
        analysis.open('linked');
      }
    };
  }
};
for(const [kind,color] of Object.entries(StructureWaterIons.colors)){
  $("ion-"+kind).parentElement.style.setProperty("--mark","#"+color.toString(16).padStart(6,"0"));
}
$("ion-summary").onclick=()=>{
  inspector.tab="ions";inspector.page=0;inspector.open(true);
};
$("ion-enabled").onchange=()=>{
  $("ion-options").hidden=!$("ion-enabled").checked;
  render();
};
$("ion-only").onchange=()=>render();
$("ion-cutoff").onchange=event=>{
  const value=event.target.valueAsNumber;
  event.target.value=Number.isFinite(value)?Math.max(1,Math.min(value,2)):1.35;
  render();
};
$("ion-scope").onclick=()=>{
  ionScope=ionScope?null:{frame:frameData,indices:selection.filter(i=>frameData.atoms[i]?.elem==='O')};
  $("ion-scope").textContent=ionScope?"恢复全部氧":"限定到所选氧";
  render();
};
$("drift-settings").onclick=()=>{
  $("drift-reference").max=Math.max(0,(doc?.count||1)-1);
  openPanel($("drift-dialog"));
};
$("drift-close").onclick=()=>$("drift-dialog").close();
$("drift-use-selection").onclick=()=>{
  $("drift-atoms").value=selection.map(i=>i+1).join(', ');
  $("drift-source").value='indices';
};
$("drift-apply").onclick=async()=>{
  if(!doc)return;
  if(!$("drift-enabled").checked){clearFollow();$("drift-error").textContent='';render();return;}
  $("drift-apply").disabled=true;
  try {
    const reference=Number($("drift-reference").value);
    if(!Number.isInteger(reference)||reference<0||reference>=doc.count)throw Error('参考帧尚未加载或超出范围');
    const currentDoc=doc,generation=readGeneration,currentFrame=frameData;
    const currentIndices=$("drift-source").value==='all'?currentFrame.atoms.map((_,i)=>i):StructureControls.atomIndices($("drift-atoms").value,currentFrame.atoms.length);
    const referenceFrame=(await currentDoc.get(reference)).frame;
    if(doc!==currentDoc||generation!==readGeneration)return;
    let candidate=null;
    if($("drift-enabled").checked){
      const indices=StructureSelection.remap(currentFrame,referenceFrame,currentIndices);
      if(indices.length!==currentIndices.length)throw Error('所指定原子无法与参考帧对应');
      candidate={reference,referenceFrame,indices};
      StructureGeometry.removeDrift(frameData,referenceFrame,StructureSelection.remap(referenceFrame,frameData,indices),indices);
    }
    drift=candidate;$("drift-error").textContent='';render();
    $("drift-state").textContent=drift?`已应用：${drift.indices.length} 个原子 · 参考帧 ${reference}`:'未启用';
  }catch(error){$("drift-error").textContent=error.message;}finally{$("drift-apply").disabled=false;}
};
$("source-toggle").onclick = () => {
  stop();
  const panel=$("source-panel");
  panel.hidden=!panel.hidden;
  if(!panel.hidden&&activeRecord)$("source").value=doc.source?.original??activeRecord.text;
};
$("source-close").onclick=$("tail-indicator").onclick=$("source-toggle").onclick;
request("ui/initialize", { protocolVersion: "2026-01-26", appInfo: { name: "Atom Lens", version: "__ATOM_LENS_VERSION__" }, appCapabilities: {} })
  .then(result => {
    SaveTargets.capabilities(result?.hostCapabilities);
    globalThis.StructureDownloads?.capabilities(result?.hostCapabilities);
    concurrentIndex=result?.hostCapabilities?.atomLensConcurrentIndex===true;
    desktopTabs=result?.hostCapabilities?.atomLensTabs===true;
    if(desktopTabs&&result?.hostCapabilities?.atomLensShareTab)StructureViewerSync.enableSharing();
    if(desktopTabs&&result?.hostCapabilities?.atomLensSavePaths){
      $('lab-path-obj').dataset.native='true';
      StructureLabCharts.note('path-obj','保存 OBJ…','#i-download');
      $('lab-path-obj').title='保存当前显示的三维路径';
    }
    if(!desktopTabs){
      try{player.setPinned(localStorage.getItem('atomLens.playerPinned')==='true');}catch{}
    }
    desktopLanguage=['en','zh-CN'].includes(result?.hostContext?.atomLensLanguage);
    if(desktopLanguage)StructureI18n.setLanguage(result.hostContext.atomLensLanguage);
    send("ui/notifications/initialized", {});
  })
  .catch(error => status(`连接失败：${error.message}`, true));
document.addEventListener('atomlens-language-change',event=>{
  if(desktopLanguage)send('atomlens/language',{language:event.detail});
});

async function openStructure(files, format = $("import-format").value, remoteReport = null) {
  const file = files[0];
  pickedFile=true;fileRef=null;
  const generation = ++readGeneration;
  stop(); clearFollow(); resetDisplayState(); discardDocument();
  ++snapshotTicket; snapshotData = null;
  for (const id of ["snapshot-dialog", "drift-dialog"]) $(id).close();
  frameIndex = 0; frameData = null; loading = true; streamComplete = false;
  if (views) {
    for (const pane of views.panes) {
      if(!pane.ready)continue;
      pane.ready = false;
      pane.viewer.removeAllModels(); pane.viewer.removeAllShapes(); pane.viewer.removeAllLabels();
      pane.viewer.render();
    }
  }
  $("atom-title").textContent = $("measurement").textContent = $("atom-list").textContent = "";
  delete $("atom-panel").dataset.kind;
  $("frame-total").textContent = "—"; $("timeline").disabled = true;
  $("source-panel").hidden = true; $("source-toggle").hidden = /\.traj$/i.test(file.name);
  $("filename").removeAttribute("data-empty-title"); $("filename").textContent = file.name; $("import-note").textContent=""; status("");
  try {
    const imported = remoteReport ? StructureLinkedData.remote(file.name,remoteReport,
      number=>request('atomlens/analysis-frame',{number}),()=>send('atomlens/analysis-release',{})) :
      await StructureImport.open(files, {format,progress:gridProgress(generation)});
    if (generation !== readGeneration) { imported.store.dispose(); return; }
    $("filename").textContent = imported.name;
    originalPick = remoteReport ? null : files.find(item=>item.name===imported.name) || null;
    $("source-toggle").hidden = /\.traj$/i.test(imported.name);
    await showDocument(imported.store, generation);
    if (generation !== readGeneration) return;
    if(desktopTabs)send('atomlens/file',{name:imported.name});
    showImportNote(imported.note);
    return {name: imported.name};
  } catch (error) {
    if (generation !== readGeneration) return;
    if(remoteReport&&!doc)send('atomlens/analysis-release',{});
    discardDocument();
    status(error.message, true);
    return {name: file.name, error: error.message};
  } finally { if (generation === readGeneration) loading = false; }
}
$("open-empty").onclick = $("open-file").onclick = () => $("file-picker").click();
$("start-path").onclick = () => $("open-path").click();
$("file-picker").onchange = () => {
  const files = Array.from($("file-picker").files); $("file-picker").value = "";
  if (files.length) openStructure(files);
};
document.addEventListener("dragover", event => event.preventDefault());
document.addEventListener("drop", event => {
  event.preventDefault(); const files = Array.from(event.dataTransfer.files);
  if(files.length){
    if(desktopTabs)send('atomlens/drop',{files});else openStructure(files);
  }
});
window.addEventListener("pagehide", () => { stop(); discardDocument(); });
function snapshotOptions(){
  return {dpi:Number($("snapshot-dpi").value),format:$("snapshot-format").value,
    transparent:$("snapshot-transparent").checked,crop:$("snapshot-crop").checked,
    legend:!$("snapshot-legend").parentElement.hidden&&$("snapshot-legend").checked};
}
function syncSnapshotButton() {
  const button=$("snapshot-save");
  const target=SaveTargets.selected('snapshot');
  button.disabled=snapshotSaving||!snapshotHost||!snapshotData||!target;
  if(snapshotSaving)button.textContent='正在保存…';
  else if(!snapshotHost)button.textContent='保存快照';
  else if(!snapshotData&&!$("snapshot-result").textContent)button.textContent='正在生成预览…';
  else if($("snapshot-destination").value==='server')button.textContent='保存到服务器';
  else button.textContent=$("snapshot-destination").value==='local'?'保存到本机…':'发送并保存…';
}
function refreshSnapshot() {
  const ticket=++snapshotTicket;
  snapshotData=null;$("snapshot-result").textContent='';syncSnapshotButton();
  afterPaint(async()=>{
    if(ticket!==snapshotTicket||!$("snapshot-dialog").open||!snapshotHost)return;
    try {
      const result=await StructureSnapshot.capture(views,snapshotOptions());
      if(ticket!==snapshotTicket)return;
      snapshotData=result;$("snapshot-preview").src=result.preview;$("snapshot-preview").hidden=false;
    }catch(error){
      if(ticket!==snapshotTicket)return;
      $("snapshot-preview").hidden=true;$("snapshot-result").textContent=error.message;
    }
    syncSnapshotButton();
  });
}
$("snapshot").onclick=async()=>{
  if(!views||!doc)return;stop();$("snapshot-name").value=$("filename").textContent.replace(/\.[^.]+$/,'').replace(/[^\p{L}\p{N}_ .()\-]/gu,'_')+'-frame-'+(frameIndex+1);
  const ticket=++snapshotTicket;
  snapshotData=null;snapshotSaving=false;$("snapshot-controls").disabled=true;$("snapshot-preview").hidden=true;
  $("snapshot-legend").parentElement.hidden=!StructureSnapshot.hasScale(views.scene);
  $("snapshot-dialog").showModal();snapshotHost=null;
  $("snapshot-result").textContent='';syncSnapshotButton();
  try {
    const host=await exportContext();
    if(ticket!==snapshotTicket||!$("snapshot-dialog").open)return;
    snapshotHost=host;
    $("snapshot-directory").value=pickedFile?'':snapshotHost.directory;
    $("snapshot-controls").disabled=false;
    SaveTargets.setup('snapshot',host,exportContext);
    refreshSnapshot();
  }catch(error){if(ticket===snapshotTicket)$("snapshot-result").textContent=error.message;}
};
for(const id of ["snapshot-format","snapshot-dpi","snapshot-transparent","snapshot-crop","snapshot-legend"])$(id).onchange=()=>{
  $("snapshot-transparent").disabled=$("snapshot-format").value!=='png';refreshSnapshot();
};
$("snapshot-close").onclick=()=>$("snapshot-dialog").close();
$("snapshot-dialog").addEventListener("cancel",event=>{if(snapshotSaving)event.preventDefault();});
$("snapshot-dialog").addEventListener("close",()=>{
  if(!$("snapshot-dialog").open){++snapshotTicket;SaveTargets.reset('snapshot');}
});
$("snapshot-save").onclick=async()=>{
  const target=SaveTargets.selected('snapshot');
  if(snapshotSaving||!snapshotData||!snapshotHost||!target)return;
  const result=snapshotData,format=$("snapshot-format").value,name=$("snapshot-name").value+'.'+format;
  if(!/^[\p{L}\p{N}_ .()\-]{1,100}\.(png|jpeg|pdf)$/u.test(name)||name.startsWith('.')){$("snapshot-result").textContent='请使用字母、数字、中文、空格、下划线或短横线命名';return;}
  snapshotSaving=true;$("snapshot-controls").disabled=true;$("snapshot-close").disabled=true;syncSnapshotButton();
  let job;
  try {
    job=await mediaCall({action:'begin',kind:'image',name});
    await uploadMedia(job.id,result.bytes);
    await saveMedia(job.id,target,'snapshot');
  }catch(error){$("snapshot-result").textContent=error.message;}
  finally{if(job)await mediaCall({action:'cancel',id:job.id}).catch(()=>{});snapshotSaving=false;$("snapshot-controls").disabled=false;$("snapshot-close").disabled=false;syncSnapshotButton();}
};

$("open-path").onclick=async()=>{
  if(!desktopTabs)stop();
  $("companion-paths").value='';$("structure-path").value=fileRef?.directory||fileRef?.path||'';$("path-error").textContent='';$("path-dialog").showModal();
  if(desktopTabs&&!$("structure-path").value){
    const previous=await request('atomlens/location',{}).catch(()=>null);
    if($("path-dialog").open&&!$("structure-path").value&&previous?.directory!=='~')$("structure-path").value=previous?.directory||'';
  }
  try {const r=await request('tools/call',{name:'open_structure_path',arguments:{}});if(r.structuredContent?.host){hostName=r.structuredContent.host;$("path-host").textContent=`${hostName} 上的完整路径`;}}catch(e){$("path-error").textContent=e.message;}
};
$("path-close").onclick=()=>$("path-dialog").close();
$("path-load").onclick=async()=>{
  const stripQuotes=text=>text.trim().replace(/^(["'])(.+)\1$/,'$2').trim();
  const path=stripQuotes($("structure-path").value);if(!path)return;
  $("path-load").disabled=true;$("path-error").textContent='';
  try {
    const args={path,companions:$("companion-paths").value.split(/\r?\n/).map(stripQuotes).filter(Boolean)};
    const result=desktopTabs?await request('atomlens/open-path',args):await request('tools/call',{name:'open_structure_path',arguments:args});
    if(result.isError)throw Error(result.content?.find(c=>c.text)?.text||'打开失败');
    if(desktopTabs&&result.structuredContent?.analysisFile){$("path-dialog").close();return;}
    if(!result.structuredContent?.file && !result.structuredContent?.choices)throw Error('未返回结构文件');
    $("path-dialog").close();
    if(!desktopTabs){
      const data=result.structuredContent;
      // An MCP open without a path returned its session before the file picker.
      // Keep that original handle so the caller can still control this view.
      if(!doc&&browserSession)data.session=browserSession;
      browserSession=undefined;
      await openSelectionResult(data);
    }
  }catch(e){$("path-error").textContent=e.message;}finally{$("path-load").disabled=false;}
};
$("structure-path").onkeydown=event=>{if(event.key==='Enter'){event.preventDefault();$("path-load").click();}};

let discoveredChoices=[];
function discoveryRow(item,index){
  const row=document.createElement('label'),radio=document.createElement('input');
  radio.type='radio';radio.name='discovered-file';radio.value=String(index);radio.checked=index===0;
  const name=document.createElement('strong'),detail=document.createElement('span');
  name.textContent=item.file?.name||item.label.split(' · ')[0];
  const prefix=name.textContent+' · ';
  detail.textContent=item.label.startsWith(prefix)?item.label.slice(prefix.length):item.label;
  row.append(radio,name,detail);
  row.ondblclick=()=>{radio.checked=true;$("discovery-open").click();};
  return row;
}
async function mountSelection(file,session,example=null){
  const task=loadFile(file),generation=readGeneration;
  await task;
  if(generation!==readGeneration)return;
  if(session&&!desktopTabs)StructureViewerSync.connect(session);
  if(desktopTabs&&example&&doc)try{await StructureViewerSync.guideExample(example);}
  catch(error){if(generation===readGeneration)status(error.message,true);}
}
let discoveredSession,browserSession;
async function openSelectionResult(result){
  if(result.file)return mountSelection(result.file,result.session,result.guideExample??(result.pathExample?'paths':null));
  discoveredSession=result.session;
  discoveredChoices=result.choices||[];
  if(!discoveredChoices.length)return;
  $("discovery-path").textContent=result.directory||'';
  $("discovery-options").replaceChildren(...discoveredChoices.map(discoveryRow));
  $("discovery-dialog").showModal();
  $("discovery-options").scrollTop=0;
}
$("discovery-options").onkeydown=event=>{
  if(event.key==='Enter'&&!event.isComposing){event.preventDefault();$("discovery-open").click();}
};
$("discovery-close").onclick=()=>$("discovery-dialog").close();
$("discovery-open").onclick=()=>{
  const choice=discoveredChoices[$("discovery-options").querySelector(':checked')?.value];
  if(choice){$("discovery-dialog").close();mountSelection(choice.file,discoveredSession);}
};

// Folds are local to this view and document. Collapsing a section must never
// reset its settings or change the scene, playback, or selection.
const displayGroups=(()=>{
  const card=$('view-card');
  const buttons=[...card.querySelectorAll('.display-fold')];
  const body=button=>$(button.getAttribute('aria-controls'));
  const toggleFor=id=>card.querySelector('[aria-controls="'+id+'"]');
  const atoms=toggleFor('atom-display'),scene=toggleFor('scene-display'),water=toggleFor('water-display');
  let selected=false,canBond=false;
  function reveal(section){
    if(!$('view-menu').open)return;
    requestAnimationFrame(()=>{
      if(!$('view-menu').open||!section.getClientRects().length)return;
      const area=card.getBoundingClientRect(),target=section.getBoundingClientRect();
      // Scroll only this menu. Keep the heading available when the section
      // itself is taller than the remaining space in a split pane.
      const offset=Math.min(target.top-area.top-8,target.bottom-area.bottom+8);
      if(offset>0)card.scrollTop+=offset;
    });
  }
  function expand(button,open){
    body(button).hidden=!open;
    button.setAttribute('aria-expanded',String(open));
  }
  function available(button,enabled){
    if(button.disabled===!enabled)return;
    button.disabled=!enabled;
    expand(button,enabled);
    if(!enabled)button.removeAttribute('aria-expanded');
  }
  function sync(){
    const local=selection.length>0;
    if(local!==selected){
      selected=local;
      atoms.querySelector('.display-symbol use').setAttribute('href',local?'#i-cursor':'#i-model');
      expand(atoms,true);
      card.scrollTop=0;
    }
    const cell=$('cell'),wrap=$('wrap'),bonds=$('hbonds');
    cell.parentElement.hidden=cell.disabled;
    wrap.parentElement.hidden=wrap.disabled;
    bonds.parentElement.hidden=!canBond&&!bonds.checked;
    available(scene,!cell.disabled||!wrap.disabled||!bonds.parentElement.hidden);
    available(water,!$('ion-controls').hidden||!$('solvent-options').hidden);
  }
  function setup(elements){
    canBond=['H','D','T'].some(e=>elements.has(e))&&['O','N','F'].some(e=>elements.has(e));
    for(const button of buttons){button.disabled=false;expand(button,true);}
    $('cell-repeat').open=$('cell-edges').open=false;
    card.scrollTop=0;
  }
  for(const button of buttons)button.addEventListener('click',()=>{
    expand(button,body(button).hidden);
    if(!body(button).hidden)reveal(button.closest('.display-section'));
  });
  for(const section of [$('cell-edges'),$('cell-repeat')])section.addEventListener('toggle',()=>{
    if(section.open)reveal(section);
  });
  $('solvent-mode').addEventListener('change',()=>{
    sync();
    if(!$('solvent-options').hidden){
      expand(water,true);
      reveal($('solvent-field'));
    }
  });
  $('ion-enabled').addEventListener('change',()=>{if($('ion-enabled').checked)reveal($('ion-controls'));});
  return {setup,sync};
})();
const headerMenus = [...document.querySelectorAll(".header-menu,.bottom-menu")];
// Only the controls fade. The scene, playback and camera keep their current state.
function installPlayer(stage,bar) {
  let idleTimer, dismissed=false, pinned=false;
  const pin=$('pin-player');
  function setPinned(value) {
    if(value===pinned)return;
    pinned=value;
    pin.setAttribute('aria-pressed',String(pinned));
    pin.title=pinned?'取消固定工具栏':'固定工具栏';
    if(pinned)show();else delayHide();
    if(typeof views!=='undefined')views?.refitForControls?.();
  }
  pin.onclick=()=>{
    setPinned(!pinned);
    if(desktopTabs)send('atomlens/player-pin',{pinned});
    else try{localStorage.setItem('atomLens.playerPinned',String(pinned));}catch{}
  };
  function hide(manual=false) {
    clearTimeout(idleTimer);
    if(!manual&&pinned)return;
    if(!manual&&timelineSeek){delayHide();return;}
    if(!manual&&(bar.matches(':hover')||
      bar.querySelector('details[open],#frame-number:focus,:focus-visible')))return;
    dismissed=manual;
    for(const menu of bar.querySelectorAll('details[open]'))menu.open=false;
    if(bar.contains(document.activeElement))stage.focus({preventScroll:true});
    bar.removeAttribute('data-visible');
    bar.inert=true;
  }
  function delayHide(delay=950) {
    clearTimeout(idleTimer);
    if(!pinned)idleTimer=setTimeout(()=>hide(),delay);
  }
  function show(){
    if(!doc)return;
    dismissed=false;
    bar.inert=false;
    bar.setAttribute('data-visible','');
    delayHide(2600);
  }
  function reveal(event) {
    if(!doc||event.buttons||bar.contains(event.target))return;
    const distance=stage.getBoundingClientRect().bottom-event.clientY;
    if(distance>Math.min(104,stage.clientHeight*.35)){
      dismissed=false;
      return;
    }
    if(!dismissed&&!bar.hasAttribute('data-visible'))show();
  }
  stage.addEventListener('pointermove',reveal);
  stage.addEventListener('pointerleave',()=>{dismissed=false;delayHide();});
  stage.addEventListener('pointerup',event=>{
    if(event.pointerType==='touch'&&!bar.contains(event.target))show();
    if(bar.hasAttribute('data-visible'))delayHide();
  });
  bar.addEventListener('pointerleave',()=>delayHide());
  bar.addEventListener('focusout',()=>delayHide());
  bar.addEventListener('toggle',event=>{if(!event.target.open)delayHide();},true);
  const toggle=()=>bar.hasAttribute('data-visible')?hide(true):show();
  $('hide-player').onclick=()=>hide(true);
  window.addEventListener('keydown',event=>{
    if(!doc||event.repeat||event.defaultPrevented||event.isComposing||event.altKey||event.ctrlKey||event.metaKey||
      event.target.closest('input,select,textarea,dialog,[contenteditable]')||
      document.querySelector('dialog[open],.header-menu[open],.bottom-menu[open],#chem-choice-menu'))return;
    const visible=bar.hasAttribute('data-visible');
    if(event.key==='Escape'&&analysis?.near){
      event.preventDefault();analysis.exit();return;
    }
    if(event.code==='KeyH'||(event.key==='Escape'&&visible)){
      event.preventDefault();
      toggle();
    }
  });
  return {show,toggle,setPinned};
}
const player=installPlayer($('stage'),$('bottom-toolbar'));
$('timeline').addEventListener('pointermove',event=>{
  if(!doc)return;
  const rect=event.currentTarget.getBoundingClientRect();
  const x=Math.min(rect.width-6,Math.max(6,event.clientX-rect.left));
  const fraction=(x-6)/Math.max(1,rect.width-12);
  const preview=$('scrub-label');
  const label=String(1+Math.round(fraction*(doc.count-1)));
  if(preview.textContent!==label)preview.textContent=label;
  preview.style.left=x+'px';
});
$('timeline').addEventListener('pointerleave',()=>{$('scrub-label').textContent='';});
$("compact-inspector").onclick=()=>inspector.open($("structure-inspector").hidden);
for (const menu of headerMenus) {
  menu.addEventListener("toggle", () => {
    if(menu.open){
      if(menu===$("view-menu")){
        syncDisplayControls();
        displayGroups.sync();
      }
      for(const other of headerMenus)if(other!==menu)other.open=false;
    }
  });
  menu.addEventListener("click", event => {
    // Leave selects and checkboxes open for repeated adjustments. An action
    // can open its own dialog; do not steal focus back from that dialog.
    if(event.target.closest("[data-close-menu]"))menu.open=false;
  });
}
document.addEventListener("pointerdown", event => {
  if(event.target.closest("#chem-choice-menu"))return;
  for(const menu of headerMenus)if(menu.open&&!menu.contains(event.target))menu.open=false;
});
window.addEventListener("keydown", event => {
  const wrapKey=event.code==="KeyW"&&event.altKey;
  const arrow=!event.altKey&&["ArrowLeft","ArrowRight"].includes(event.code);
  if((wrapKey||arrow)&&doc&&!event.defaultPrevented&&!event.isComposing&&!event.metaKey&&!event.ctrlKey&&!event.shiftKey&&
     !event.target.closest("input,select,textarea,dialog,summary,[contenteditable],[role=tab],[role=listbox]")&&
     !document.querySelector("dialog[open],.header-menu[open],.bottom-menu[open],#chem-choice-menu")){
    event.preventDefault();if(!event.repeat)transportKey(event.code,true);return;
  }
  if(event.code==="Space"&&doc&&!event.repeat&&!event.altKey&&!event.ctrlKey&&!event.metaKey&&
      !event.target.closest("input,select,textarea,button,summary,dialog,[contenteditable]")&&!document.querySelector("dialog:modal")){
    event.preventDefault();$("play").click();return;
  }
  const preset=axisShortcut(event);
  if(preset && views?.panes[views.active].ready && !document.querySelector("dialog:modal")){
    event.preventDefault();
    views.setOrientation(preset);
  }
  if (event.key === "Escape" && !document.querySelector("#chem-choice-menu")) {
    const menu=headerMenus.find(menu=>menu.open);
    if(menu){
      menu.open=false;const summary=menu.querySelector("summary");
      (summary.getClientRects().length?summary:$("more-tools")).focus();event.preventDefault();
    }
  }
});
const themeModes = document.querySelectorAll("#theme-mode input");
function syncThemeControls() {
  const settings = chemistryTheme.read();
  for (const option of themeModes) option.checked = option.value === settings.mode;
  $("theme-palette").value = settings.uiPalette;
  $("theme-sample").dataset.sample = settings.uiPalette;
  $("theme-size").value = String(settings.fontSize);
}
for (const option of themeModes) option.onchange = () => {
  if (option.checked) chemistryTheme.save({mode:option.value});
};
$("theme-palette").onchange = event => chemistryTheme.save({uiPalette:event.target.value});
$("theme-size").onchange = event => chemistryTheme.save({fontSize:Number(event.target.value)});
syncThemeControls();
document.addEventListener('atomlens-theme-change',event=>{
  syncThemeControls();
  views?.setDark(event.detail.dark);
});
window.addEventListener('storage',event=>{
  if(!desktopTabs&&event.key==='atomLens.playerPinned')player.setPinned(event.newValue==='true');
});
