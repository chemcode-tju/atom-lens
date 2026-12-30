/* Typed, session-bound MCP Apps bridge. All commands run against the same
 * document, selection and scene as user interactions. Never evaluate text
 * from file metadata or from an MCP tool as code, markup or selectors. */
const StructureViewerSync=(()=>{
  'use strict';
  const pages=['map','plot','paths','surface','compare','slice'];
  const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const one=i=>i+1;
  const set=(id,x)=>{
    const input=$(id);
    if(input.type==='checkbox')input.checked=x;
    else input.value=String(x);
  };
  const values=(prefix,patch,keys)=>{
    for(const key of keys)if(key in patch)set(prefix+key,patch[key]);
  };
  const describeError=e=>StructureI18n.translate(e?.message||String(e),'en').slice(0,500);
  const own=(obj,key)=>Object.prototype.hasOwnProperty.call(obj,key);
  let current=null,summaryFrame=null,summary;
  function state(){
    const options=views.scene.options,lab=analysis.workbench,data=options.labData;
    if(frameData!==summaryFrame){
      summary=StructureQuery.describe(frameData);summaryFrame=frameData;
    }
    const panel=$('structure-inspector').hidden?'closed':inspector.tab==='workbench'?lab.page:inspector.tab;
    const m=selection.length>=2&&selection.length<=4?StructureSelection.measurement(frameData.atoms,selection,
      StructureFields.image(frameData,options.measurePbc)):null;
    return {ready:true,name:$('filename').textContent.slice(0,240),frame:frameIndex+1,...StructureQuery.frameCounts(doc),
      atomCount:summary.atomCount,elements:summary.elements,periodic:summary.pbc,
      fields:summary.fields.slice(0,48).map(f=>f.key),fieldCount:summary.fieldCount,
      repeat:options.repeat,visibleImages:views.visibleIndices.length*(views.images?.total||1),
      visible:views.visibleIndices.length,selectionCount:selection.length,selection:selection.slice(0,128).map(one),
      measurement:Number.isFinite(m)?{value:m,unit:selection.length===2?'Å':'°',periodic:options.measurePbc}:null,
      panel,layout:views.layout,pane:views.active+1,orientation:views.panes[views.active].preset,
      camera:cameraView(views.panes[views.active].viewer),mouse:views.mode,
      ...atomDefaults,light:options.light,cell:options.cell,cellStyle:options.cellStyle,wrap:options.wrap,hbonds:options.hbonds,
      solvent:{...options.solvent,count:views.solvent?.count,triangles:views.solvent?.mesh?.triangles,
        spacing:views.solvent?.mesh?.spacing,fallback:!!views.solvent?.fallback},
      hiddenElements:[...displayState.hiddenElements],localStyleCount:displayState.overrides.size,
      mapping:options.lab?.mapping,section:options.lab?.section,sectionCount:data?.section?.count,
      arrows:data?.arrowStats,errors:data?.errors?.slice(0,4),trailAtoms:data?.trail?.map(t=>t.i+1),
      trails:lab.trail?{first:lab.trail.first,last:lab.trail.last,step:lab.trail.step,samples:lab.trail.frames.length,
        periodic:lab.trail.periodic,trailMode:lab.trail.trailMode,colorBy:lab.trail.colorBy,radius:lab.trail.radius,
        contextElement:lab.trail.contextElement,focus:lab.trail.focus,lengths:lab.trail.lengths,displacement:lab.trail.displacement,
        siteElement:lab.trail.siteElement}:null,
      surface:data?.surface?{...data.surface.options,area:data.surface.result.total,unit:'Å²',
        atomsCount:data.surface.result.indices.length,exposed:data.surface.result.exposed,
        triangles:data.surface.mesh?.triangles,spacing:data.surface.mesh?.spacing}:null,
      overlays:lab.overlays.map((layer,index)=>{
        const r=data?.overlays.find(o=>o.index===index);
        return {name:layer.name.slice(0,160),mode:layer.options.mode,count:r?.count,rmsd:r?.rmsd,hidden:!!layer.hidden};
      }),
      chart:panel==='metrics'&&analysis.metrics.result?{kind:analysis.metrics.mode,samples:analysis.metrics.result.rmsd.length}:
        lab.result?{kind:lab.result.kind,field:lab.result.field,samples:lab.result.samples}:null,
      protein:options.protein?{...options.protein,whole:options.whole}:null,coordination:options.coordination,
      ions:options.ions?.counts,neighborhood:options.local?{atoms:options.local.members.size}:null,
      volume:options.volume?{...options.volume,channel:options.volume.channel+1,
        axis:Number($('volume-axis').value),plane:Number($('volume-slice').value),
        guide:$('volume-guide').checked,view:$('volume-view').value}:null,
      playback:{...playback,play:timer!==null}};
  }
  function active(handle){
    return !!handle&&doc===handle.store&&!doc?.disposed&&(handle.example?!current:handle===current);
  }
  function alive(handle){
    if(!active(handle))throw Error('Document changed or closed.');
  }
  async function indexed(handle,target){
    const deadline=Date.now()+180000;
    while(!doc.complete&&doc.count<target){
      alive(handle);
      if(streamComplete||Date.now()>deadline)throw Error('Indexing stopped before the requested frame.');
      await delay(40);
    }
    alive(handle);
    if(target!==Infinity&&target>doc.count)throw Error('Frame outside this document.');
  }
  async function external(file){
    const files=await Promise.all([file,...(file.companions||[])].map(StructureHostFiles.open));
    const result=await StructureImport.open(files);
    try{return (await result.store.get(0)).frame;}finally{result.store.dispose();}
  }
  function validateScene(frame,scene,selected){
    if((scene.protein||[scene.style,scene.selectedStyle?.style].some(s=>StructureProtein.cartoons.has(s)))&&!frame.protein)
      throw Error('Protein settings require a protein structure.');
    if(scene.protein?.chain&&!Array.from($('protein-chain').options).some(o=>o.dataset.chain===scene.protein.chain))
      throw Error('Unknown protein chain.');
    if(scene.protein?.whole&&(!frame.protein?.md||!frame.cell))throw Error('Whole-chain display needs periodic protein MD.');
    if(scene.repeat)StructureRepeat.check(frame,scene.repeat);
    if(scene.solvent?.mode==='gel'&&$('solvent-field').hidden)throw Error('Water gel needs water residues or O and H atoms.');
    if(scene.protein?.water!=null&&scene.solvent?.mode&&scene.protein.water!==(scene.solvent.mode!=='hidden'))
      throw Error('Conflicting protein.water and solvent.mode settings.');
    if(scene.wrap&&!StructureGeometry.hasPeriodicCell(frame))throw Error('Wrap requires periodic coordinates.');
    if(scene.measurePbc&&!StructureFields.periodic(frame))throw Error('Periodic measurements require a cell and periodic boundaries.');
    if(scene.wrap&&scene.protein?.whole)throw Error('Choose Wrap or whole-chain display.');
    if(scene.ions?.enabled!==false&&scene.ions&&$('ion-controls').hidden)throw Error('Water analysis requires O and H atoms.');
    if(scene.coordination&&frame.protein)throw Error('Use a coordination property field on proteins.');
    if(scene.mapping?.color&&scene.coordination?.enabled!==false&&scene.coordination)throw Error('Choose one color source.');
    if((scene.selectedStyle||scene.focus||scene.neighborhood&&scene.neighborhood.enabled!==false)&&!selected.length)
      throw Error('This operation needs selected atoms.');
    if(scene.exportDialog==='animation'&&doc.count<2)throw Error('Animation export requires a trajectory.');
    if(scene.exportDialog==='animation')StructureSeries.range(doc,scene.exportSettings||{});
    if(scene.volume){
      const channel=scene.volume.channel??Number($('volume-channel').value)+1;
      const block=frame.volume?.blocks[channel-1];
      if(!block)throw Error('Unknown volume channel.');
      const axis=scene.volume.axis??Number($('volume-axis').value);
      if(scene.volume.plane>=block.size[axis])throw Error('Plane outside grid.');
    }
    if(scene.camera&&Math.abs(Math.hypot(...scene.camera.slice(4,8))-1)>1e-4)throw Error('Expected a unit camera quaternion.');
    if(scene.pane&&(scene.layout||views.layout)==='dual'&&scene.pane>2)throw Error('Dual layout has two panes.');
    if(scene.panel&&!pages.includes(scene.panel)&&scene.panel!=='closed'&&scene.panel!=='ions'&&$(scene.panel+'-tab').hidden)
      throw Error('The requested panel is unavailable on this structure.');
    if(scene.panel==='ions'&&!(scene.ions?.enabled??(scene.ions||$('ion-enabled').checked)))throw Error('Enable ion analysis first.');
    if(scene.mapping?.neighbor&&scene.mapping.neighbor!=='*'&&!frame.atoms.some(a=>a.elem===scene.mapping.neighbor))
      throw Error('No matching neighbor element.');
    if(scene.trails){
      for(const e of [scene.trails.siteElement,scene.trails.contextElement]){
        if(e&&!['*','none'].includes(e)&&!frame.atoms.some(a=>a.elem===e))throw Error('Unknown path element.');
      }
    }
    if(scene.surface?.shell===false&&scene.surface.atoms==='none')throw Error('Show atoms or the surface.');
    if(scene.coordination){
      for(const k of ['element','neighbor'])if(scene.coordination[k]&&![...$('cn-'+k).options].some(o=>o.value===scene.coordination[k]))
        throw Error('Unknown coordination element.');
      const cutoff=scene.coordination.cutoff;
      if(cutoff!=null&&(cutoff<.1||cutoff>20))throw Error('Cutoff must be between 0.1 and 20 Å.');
    }
  }
  async function prepare(handle,scene){
    const lab=analysis.workbench;
    const target=scene.frame??frameIndex+1;
    await indexed(handle,Math.max(target,...(scene.overlays||[]).map(item=>item.frame??1),
      scene.trails?.last??(scene.trails?Infinity:0),scene.exportDialog==='animation'?scene.exportSettings?.last??Infinity:0));
    const frame=(await doc.get(target-1)).frame;
    const selected=scene.selection?StructureQuery.select(frame,scene.selection,{reference:lab.overlays[0]?.frame||lab.first}):
      StructureSelection.remap(frameData,frame,selection);
    validateScene(frame,scene,selected);
    const overlays=[];
    for(const spec of scene.overlays||[]){
      const reference=spec.file?await external(spec.file):(await doc.get(spec.frame-1)).frame;
      alive(handle);
      const options=StructureQuery.alignment(spec,frame,selected);
      StructureLayers.align(frame,reference,options);
      overlays.push({frame:reference,name:spec.file?.name||StructureLabCharts.ui('帧')+' '+spec.frame,hidden:spec.hidden,options});
    }
    const activeRefs=scene.overlays?overlays:lab.overlays;
    const section=scene.clearSection?null:scene.section??lab.settings()?.section;
    if(section)StructureLayers.section(frame,section);
    if(scene.orientation==='section'&&!section)throw Error('Set the section plane first.');
    if(scene.mapping||scene.overlays||scene.exportSettings?.legend){
      const preview=StructureFieldRender.build(frame,frame,{mapping:scene.mapping??lab.mapping(),reference:lab.first,overlays:activeRefs});
      if(preview.errors.length)throw Error(preview.errors[0]);
      if(scene.exportSettings?.legend&&!Number.isFinite(preview.legend?.min))throw Error('Choose a numeric color field first.');
    }
    let surface,trail;
    if(scene.surface){
      surface=surfaceRecipe(frame,selected,scene.surface);
      StructureSurfaceMesh.build(frame,frame,surface);
    }
    if(scene.trails){
      trail=await StructureSeries.analyze(doc,frame,selected,{kind:'trails',...scene.trails},{cancelled:()=>!active(handle)});
    }
    alive(handle);
    return {target,selected,overlays,trail,surface};
  }
  function display(scene){
    if(scene.resetStyles){displayState=new StructureSelection.DisplayState();Object.assign(atomDefaults,defaultAtoms);}
    for(const key of ['style','palette','scale','labels'])if(own(scene,key)){
      atomDefaults[key]=scene[key];displayState.clearField(key);
    }
    if(scene.hiddenElements)displayState.hiddenElements=new Set(scene.hiddenElements);
    if(scene.selectedStyle)displayState.apply(frameData,selection,scene.selectedStyle);
    values('',scene,['cell','hbonds','wrap']);
    if(scene.repeat)repeatControl.set(scene.repeat);
    if(scene.wrap)set('protein-whole',false);
    if(scene.light)set('lighting',scene.light);
    if(scene.cellStyle||scene.solvent||scene.protein?.water!=null)sceneControls.patch(scene);
    if(scene.protein){
      const p=scene.protein;
      values('protein-',p,['ligands','sidechains','hydrogens','color','whole']);
      if(p.whole)set('wrap',false);
      if(p.chain!=null)$('protein-chain').selectedIndex=p.chain?[...$('protein-chain').options].findIndex(o=>o.dataset.chain===p.chain):0;
    }
    if(scene.ions){
      set('ion-enabled',scene.ions.enabled!==false);values('ion-',scene.ions,['cutoff','only']);
      ionScope=null;$('ion-options').hidden=!$('ion-enabled').checked;
    }
    if(scene.coordination){
      const cn=scene.coordination;
      values('cn-',cn,['element','neighbor','cutoff','side','axis','bulk','only']);
      set('cn-enabled',cn.enabled!==false);analysis.coordination.first=false;analysis.coordination.filter=cn.filter??null;
      if($('cn-enabled').checked)set('lab-color','');
    }
    if(scene.volume){
      const v=scene.volume;
      if(v.channel!=null){set('volume-channel',v.channel-1);analysis.volume.channel();}
      values('volume-',v,['axis','view','level','visible','both','guide','atoms','fine']);
      if(v.axis!=null||v.channel!=null)analysis.volume.position();
      if(v.plane!=null)set('volume-slice',v.plane);
      if(v.opacity!=null)set('volume-opacity',Math.round(100*v.opacity));
    }
    if(scene.neighborhood){
      const local=scene.neighborhood;
      if(local.enabled===false){const prior=selection.slice();analysis.exit();selection=prior;}
      else{
        analysis.enter(selection);
        values('near-',local,['radius','water','fixed','only']);
      }
    }
    syncDisplayControls();
  }
  function openPanelFor(page){
    if(!page)return;
    if(page==='closed'){inspector.open(false);return;}
    if(pages.includes(page))analysis.workbench.open(page);
    else analysis.open(page);
  }
  async function control(handle,scene){
    // A repeat-only command shares the UI fast path, including during playback.
    if(scene.repeat&&Object.keys(scene).length===1&&views?.scene){
      alive(handle);
      StructureRepeat.check(frameData,scene.repeat);
      if(scene.repeat.some((value,i)=>value!==repeatControl.value[i])){
        applyRepeat(scene.repeat);
        repeatControl.set(scene.repeat);
      }
      return {frame:frameIndex+1,visible:views.visibleIndices.length,selectionCount:selection.length};
    }
    const lab=analysis.workbench;
    const resume=timer!==null;
    stop();
    let plan;
    try{plan=await prepare(handle,scene);}
    catch(error){
      if(current===handle&&resume)startPlayback(false);
      throw error;
    }
    if(plan.target!==frameIndex+1)await go(plan.target-1);
    alive(handle);
    if(frameIndex!==plan.target-1)throw Error('Could not seek to requested frame.');
    selectionTicket++;selection=plan.selected;
    lab.ensure();lab.error('');
    if(own(scene,'measurePbc')){
      lab.measurePbc=scene.measurePbc;
      if($('lab-kind').value==='geometry'){
        set('lab-pbc',scene.measurePbc);lab.cancel(false);lab.result=null;
      }
    }
    if(scene.mapping)lab.setMapping(scene.mapping);
    if(scene.clearSection||scene.section)lab.setSection(scene.section);
    if(scene.overlays){
      lab.overlays=plan.overlays;
      const options=plan.overlays[0]?.options;
      if(options){
        set('lab-match',options.match);set('lab-fit',options.mode);set('lab-group',options.scope);
        set('lab-image',options.periodic);
      }
    }
    if(scene.clearTrails||plan.trail){
      if(lab.busy==='trails')lab.cancel(false);
      lab.motion.setTrail(plan.trail);
    }
    if(scene.clearSurface||plan.surface)lab.motion.setSurface(plan.surface);
    display(scene);
    if(scene.pane)views.activate(scene.pane-1);
    if(scene.layout||scene.pane)views.setLayout(scene.layout||views.layout);
    if(scene.mouse)views.setMode(scene.mouse);
    render(false,true);
    inspector.update(frameData,frameIndex,selection,true,views.scene.options.ions);
    if(views.scene.options.labData?.errors?.length)throw Error(views.scene.options.labData.errors[0]);
    openPanelFor(scene.panel);
    if(scene.panel)await new Promise(resolve=>afterPaint(resolve));
    alive(handle);
    if(scene.orientation==='section')views.faceNormal(views.scene.options.labData.section.normal);
    else if(scene.orientation)views.setOrientation(scene.orientation);
    if(scene.camera){
      const pane=views.panes[views.active];pane.viewer.setView(scene.camera.slice());pane.viewer.render();
    }
    if(plan.trail?.focus&&!scene.camera)lab.motion.fit();
    else if(scene.fit)views.fit();
    if(scene.focus)views.focus(selection);
    else if(scene.neighborhood?.enabled!==false&&scene.neighborhood)analysis.focus();
    if(scene.playback){
      const play=scene.playback;
      values('playback-',play,['step','speed','loop']);
      if(play.fps)set('animation-fps',play.fps);
      updatePlaybackSettings();
    }
    if(scene.exportDialog){
      const movie=scene.exportDialog==='animation';
      $(movie?'animation-export':'snapshot').click();
      if(!$(movie?'animation-dialog':'snapshot-dialog').open)throw Error('Export dialog is unavailable.');
      const opts=scene.exportSettings||{};
      if(movie){
        values('animation-',opts,['format','edge','freeze','legend']);
        for(const [k,to] of Object.entries({first:'start',last:'end',step:'stride',fps:'rate'}))
          if(own(opts,k))set('animation-'+to,opts[k]);
        if(own(opts,'fps'))set('animation-speed',1);
        // Programmatic values do not fire the input/change events used by the dialog.
        updateAnimationSummary();
      }else{
        values('snapshot-',opts,['format','legend','dpi','crop','transparent']);
        $('snapshot-transparent').disabled=$('snapshot-format').value!=='png';
      }
    }else if(scene.playback?.play??(resume&&!scene.frame&&!scene.selection))startPlayback(false);
    return {frame:frameIndex+1,visible:views.visibleIndices.length,selectionCount:selection.length};
  }
  function surfaceRecipe(source,selected,spec){
    const {scope='all',excludeWater,element,atoms='all',opacity=.42,shell=true,wireframe=false}=spec;
    const options={scope,excludeWater,element,atoms,opacity,shell,wireframe,...StructureSASA.parameters(source,spec)};
    return {source,selected:scope==='selected'?selected.slice():[],options,cacheKey:{}};
  }
  function showAnalysis(result,spec,selected){
    const lab=analysis.workbench;
    lab.ensure();
    if(result.kind==='trails'){
      lab.cancel(false);lab.motion.setTrail(result);
      lab.changed();lab.open('paths');lab.motion.fit();return;
    }
    if(result.kind==='sasa'||result.kind==='sasaSeries'){
      const recipe=surfaceRecipe(frameData,selected,spec);
      lab.motion.setSurface(recipe);lab.changed();
      if(result.kind==='sasa'){lab.open('surface');views.fit();return;}
    }
    lab.cancel(false);lab.result=lab.hover=lab.plotContext=null;
    const events=result.kind==='coordinationEvents';
    const page=events||['property','geometry','rdf','sasaSeries'].includes(result.kind);
    if(page){
      const group=events||spec.scope&&spec.scope!=='all';
      if(!events&&group&&spec.scope!=='selected')selected=StructureMetrics.scope(frameData,spec.scope);
      const scope=group?'selected':'all';
      if(result.kind==='property'){
        const old=lab.mapping();
        const usesNeighbors=[spec.field,spec.filter?.field].some(key=>/^@(cn|gained|lost|deltaCN)$/.test(key));
        if(spec.filter||usesNeighbors){
          lab.setMapping({...old,...(spec.filter?{filter:spec.filter}:{}),
            ...(usesNeighbors?{cutoff:spec.cutoff??3.05,neighbor:spec.neighbor??'*'}:{})});
          lab.changed();
        }
      }
      set('lab-kind',result.kind);
      if(spec.field)set('lab-field',StructureFields.canonical(frameData,spec.field));
      if(StructureFields.describe(frameData,spec.field)?.category)
        lab.countChoices(frameData,$('lab-field').value,spec.category??'');
      else set('lab-op',spec.op??'mean');
      set('lab-scope',spec.filter?(group?'intersection':'filter'):scope);
      set('lab-first',spec.first??1);set('lab-last',spec.last??doc.count);set('lab-step',spec.step??1);
      $('lab-last').dataset.manual=spec.last?'yes':'';
      set('lab-pbc',spec.periodic??StructureFields.periodic(frameData));
      if(events){
        set('lab-event-neighbor',result.neighbor);set('lab-event-cutoff',result.cutoff);
        set('lab-event-min',result.minFrames);$('lab-event-min').dataset.manual=spec.minFrames?'yes':'';
      }
      if(result.kind==='rdf'){
        set('lab-a',spec.a||'*');set('lab-b',spec.b||'*');set('lab-bins',spec.bins??100);set('lab-rmax',spec.rMax??5);
        set('lab-selected-centers',!!group);
      }
      if(result.kind==='geometry')lab.measurePbc=$('lab-pbc').checked;
      if(result.kind==='geometry'||group&&result.kind!=='sasaSeries')analysis.app.select(selected.slice(),true);
      lab.bindPlot({...spec,scope});lab.result=result;
      lab.open('plot');
    }else{
      // Keep RMS results in their dedicated inspector rather than presenting
      // a curve under a mismatched property selector.
      const metric=analysis.metrics;
      if(!$('metrics-tab').hidden){
        const r=result.metricsResult;
        if(spec.scope==='selected'||spec.align==='selected')analysis.app.select(selected.slice());
        set('metric-reference',r.ref+1);set('metric-stride',r.stride);
        set('metric-mode',r.mode);set('metric-measure',r.measure);
        set('metric-align',r.align);set('metric-pbc',r.periodic);
        metric.cancel();metric.graph=null;metric.message='';metric.result=r;
        metric.mode=result.kind;metric.hover=null;analysis.open('metrics');
      }
    }
  }
  async function execute(handle,command){
    const {name,args}=command;
    alive(handle);
    if(name==='control_structure')return {result:await control(handle,args.scene)};
    if(name==='render_structure'){
      const capture=views.captureScene();
      if(!capture.width||!capture.height)throw Error('The viewer must be visible.');
      const frame=frameIndex+1,legend=!!args.legend;
      const dpi=args.dpi??Math.min(96,96*1280/Math.max(capture.width,capture.height));
      const image=await StructureSnapshot.capture(views,{format:'png',dpi,legend,crop:args.crop!==false,
        transparent:!!args.transparent,encodeOnly:true},capture);
      if(image.bytes.length>3500000)throw Error('PNG exceeds 3.5 MB. Lower the DPI or open the image export dialog.');
      const chunks=[];
      for(let i=0;i<image.bytes.length;i+=32768)chunks.push(String.fromCharCode(...image.bytes.subarray(i,i+32768)));
      return {result:{frame,width:image.width,height:image.height,dpi,legend},png:btoa(chunks.join(''))};
    }
    if(name!=='analyze_structure'&&name!=='inspect_structure')throw Error('Unsupported command.');
    const spec=args.analysis;
    const target=args.frame??frameIndex+1;
    await indexed(handle,StructureQuery.requiredFrames(args,target));
    const frame=(await doc.get(target-1)).frame;
    const reference=args.referenceFile?await external(args.referenceFile):undefined;
    alive(handle);
    const useSelection=spec&&(spec.scope==='selected'||spec.align==='selected'||['geometry','trails','contacts','coordinationEvents'].includes(spec.kind));
    const selected=!args.selection&&useSelection?StructureMetrics.correspondence(frameData,frame,selection):undefined;
    const show=spec&&args.show!==false&&(StructureSeries.kinds.includes(spec.kind)||spec.kind==='sasa');
    if(show)stop();
    const result=await StructureQuery.query(doc,{...args,frame:target},{
      sourceName:$('filename').textContent,reference,selected,cancelled:()=>current!==handle,
      displayFrame:source=>source===frameData?views.scene.frame:
        StructureScene.build(source,{...views.scene.options,lab:null,coordination:null,water:null}).frame,
      plot:show?async (result,indices,scope)=>{
        alive(handle);
        if(frameIndex+1!==target)await go(target-1);
        alive(handle);showAnalysis(result,{...spec,scope},indices);
      }:undefined,
    });
    return {result};
  }
  async function sync(handle,extra){
    const args={session:handle.id,client:handle.client,...extra};
    const result=handle.desktop?await request('atomlens/sync-tab',args,15000):
      await request('tools/call',{name:'structure_session_sync',arguments:args},15000);
    if(!result?.structuredContent||result.isError)throw Error('Viewer session is unavailable.');
    return result.structuredContent;
  }
  function close(){
    const handle=current;
    current=summary=summaryFrame=null;
    if(!handle)return;
    clearTimeout(handle.timer);
    if(handle.desktop){
      shareStatus(false);
      request('atomlens/unshare-tab',{session:handle.id}).catch(()=>{});
    }else sync(handle,{close:true}).catch(()=>{});
  }
  async function pump(handle){
    if(current!==handle)return;
    let wait=1000;
    try{
      const snapshot=state();
      const signature=JSON.stringify(snapshot);
      const payload={};
      if(handle.sent!==signature)payload.state=snapshot;
      if(handle.ack)payload.ack=handle.ack;
      const response=await sync(handle,payload);
      if(current!==handle)return;
      handle.sent=signature;handle.failures=0;handle.ack=null;
      if(response.command){
        const {ticket}=response.command;
        try{
          const ack=await execute(handle,response.command);
          if(JSON.stringify(ack.result).length>800000)throw Error('Reduce the number of atoms or samples requested.');
          handle.ack={ticket,...ack};
        }catch(error){handle.ack={ticket,error:describeError(error)};}
        handle.activeUntil=Date.now()+12000;wait=0;
      }else wait=document.hidden?4000:Date.now()<handle.activeUntil?500:2000;
    }catch{
      if(++handle.failures>=4){if(current===handle)close();return;}
      wait=1500*handle.failures;
    }
    if(current===handle)handle.timer=setTimeout(()=>pump(handle),wait);
  }
  function connect(id,desktop=false){
    if(!id||desktop!==desktopTabs||current?.id===id)return;
    close();
    const client=Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('');
    const handle={id,client,desktop,store:doc,failures:0,activeUntil:Date.now()+12000};
    if(!doc||!views?.scene){
      sync(handle,{state:{error:$('status').textContent.slice(0,512)||'Structure did not open.'}}).catch(()=>{});return;
    }
    current=handle;if(desktop)shareStatus(true);pump(handle);
  }
  function shareStatus(active){
    $('stop-sharing').hidden=!active;
    $('share-tab').querySelector('span').textContent=active?'停止共享此标签页':'共享给 Codex…';
  }
  function enableSharing(){
    const open=$('share-tab'),dialog=$('share-dialog'),accept=$('share-accept');
    open.hidden=false;
    $('stop-sharing').onclick=close;
    open.onclick=()=>{
      if(current?.desktop){close();return;}
      if(!doc||!views?.scene)return;
      $('share-name').textContent=$('filename').textContent;
      $('share-message').textContent='';
      dialog.showModal();
    };
    $('share-cancel').onclick=()=>dialog.close();
    accept.onclick=async()=>{
      const store=doc;
      accept.disabled=true;
      try{
        const {session}=await request('atomlens/share-tab',{});
        if(doc!==store||!dialog.open){
          await request('atomlens/unshare-tab',{session});return;
        }
        connect(session,true);dialog.close();
      }catch(error){$('share-message').textContent=error.message;}
      finally{accept.disabled=false;}
    };
  }
  // The local tutorial reuses the scene pipeline without opening a
  // shared session or accepting a command supplied by a structure file.
  function guideExample(name){
    const handle={store:doc,example:true};
    if(name==='co')return control(handle,{
      frame:31,selection:{indices:[37,39]},measurePbc:true,orientation:'xz',fit:true,cell:false,
      selectedStyle:{labels:true}
    });
    if(name==='events')return control(handle,{
      frame:1,selection:{indices:[37]},orientation:'xy',fit:true,cell:false,wrap:true
    });
    if(name==='water')return control(handle,{
      orientation:'xz',fit:true,cell:true,light:'porcelain',
      cellStyle:{color:'#6989a5',width:.07,dashed:true},
      solvent:{mode:'gel',color:'#51b6d9',opacity:.27,sigma:1.65}
    });
    if(name==='paths')return control(handle,{
      frame:31,selection:{indices:[37]},panel:'paths',orientation:'xy',wrap:true,cell:false,
      trails:{focus:true,siteElement:'Cu',contextElement:'Cu',colorBy:'time'}
    });
  }
  return {connect,close,enableSharing,guideExample};
})();
