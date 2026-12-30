/* Inlined by DesktopHost. History never enters the MCP widget or an SSH RPC. */
function createRecentBoard(){
 'use strict';
 let history={enabled:true,layout:'grid',items:[]},queue=Promise.resolve(),loaded=false;
 const call=request=>api('recents',request);
 const boardFor=context=>context.frame.contentDocument;
 const labelFor=item=>item.label||translated(localLabel);
 const visibleHomes=()=>[...viewers.values()].filter(item=>item.visible&&!item.label);
 const directory=path=>path.slice(0,Math.max(path.lastIndexOf('/'),path.lastIndexOf('\\')))||'/';

 // Downsample the existing transparent canvas once. Neither a new WebGL context
 // nor an extra structure read is needed, even for very large trajectories.
 function thumbnail(doc){
  const canvas=doc?.querySelector('.viewport.active .view-canvas canvas, .viewport:not([hidden]) .view-canvas canvas');
  if(!canvas?.width||!canvas.height)return '';
  const raster=doc.createElement('canvas'),scale=Math.min(1,400/Math.max(canvas.width,canvas.height));
  const w=raster.width=Math.max(1,Math.round(canvas.width*scale));
  const h=raster.height=Math.max(1,Math.round(canvas.height*scale));
  const ctx=raster.getContext('2d',{willReadFrequently:true});
  ctx.drawImage(canvas,0,0,w,h);
  // Remove only empty margins. Preserve the aspect and the user's view.
  const pixels=ctx.getImageData(0,0,w,h).data;
  let left=w,right=-1,top=h,bottom=-1;
  for(let y=0,i=3;y<h;y++)for(let x=0;x<w;x++,i+=4){
   if(pixels[i]<8)continue;
   left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=y;
  }
  if(right<left)return '';
  const width=right-left+1,height=bottom-top+1,output=doc.createElement('canvas');
  for(const size of [320,208,144]){
   output.width=size;output.height=size*9/16;
   const ratio=.88*Math.min(size/width,output.height/height);
   output.getContext('2d').drawImage(raster,left,top,width,height,(size-width*ratio)/2,
    (output.height-height*ratio)/2,width*ratio,height*ratio);
   const png=output.toDataURL('image/png');
   if(png.length<=98304)return png;
  }
  return '';
 }

 function serialize(task){
  const result=queue.then(task);
  queue=result.catch(()=>{});
  return result;
 }
 function update(request={}){
  return serialize(async()=>{
   const next=await call(request);
   if(!Array.isArray(next?.items))return;
   history=next;loaded=true;
   if(!history.enabled||request.action==='clear')forgetClosed();
   if(request.action==='remove')forgetClosed(request.id);
   sync();
  });
 }
 function modify(request){
  return update(request).catch(error=>{sync();showError(error);});
 }
 function sync(){
  for(const context of viewers.values()){
   const doc=boardFor(context),control=doc?.getElementById('keep-recent');
   if(!control)continue;
   control.checked=history.enabled;
   doc.getElementById('recent-preference').hidden=!loaded;
   doc.getElementById('show-recent').hidden=!history.enabled||!history.items.length;
   if(context.label||!context.visible){
    doc.getElementById('recent-items').replaceChildren();
    doc.getElementById('recent-structures').hidden=true;
   }
   else if(context.visible)render(context);
  }
 }

 async function target(item){
  const resolved=await call({action:'resolve',id:item.id});
  if(resolved.profile){
   // Only a deliberate click may reconnect; the host matched the saved endpoint.
   const connected=await api('connect',{profile:resolved.profile,remember:true});
   state=connected;
   updateHost();
   resolved.session=connected.session;
  }
  if(!connectionFor(resolved.session))throw Error('连接已关闭，请重新连接服务器');
  return resolved;
 }
 async function reopen(item,home){
  allowStartupFocus=false;
  const existing=[...viewers.values()].find(tab=>tab.recentId===item.id);
  if(existing){
   focusFromHome(existing);
   if(existing.sourceFiles)record(existing);
   return;
  }
  const {path,companions,session,autoPaired}=await target(item);
  const wanted=()=>viewers.has(home.id)&&!home.label&&activeViewer()===home;
  if(wanted())await openFromPicker(path,companions,session,{wanted,autoPaired});
 }
 function sheet(context,action,item){
  const doc=boardFor(context),get=id=>doc.getElementById(id),dialog=get('recent-dialog');
  const inspect=action==='inspect',disable=action==='enable';
  get('recent-heading').textContent=inspect?'结构路径':disable?'停用最近记录？':'清空最近记录？';
  get('recent-explain').hidden=inspect;
  get('recent-confirm').hidden=inspect;
  get('recent-info').hidden=get('recent-copy').hidden=get('recent-remove').hidden=!inspect;
  get('recent-confirm').textContent=disable?'停用并清空':'清空记录';
  get('recent-confirm').onclick=()=>{dialog.close();void modify({action,enabled:false});};
  get('recent-cancel').onclick=()=>dialog.close();
  const area=get('recent-path'),copy=get('recent-copy');
  area.value=inspect?item.path:'';
  get('recent-host').textContent=inspect?labelFor(item):'';
  copy.textContent='复制路径';
  copy.onclick=async()=>{
   try{
    if(navigator.clipboard?.writeText)await navigator.clipboard.writeText(item.path);
    else{area.select();if(!doc.execCommand('copy'))throw Error();}
    copy.textContent='已复制';
   }catch{area.focus();area.select();copy.textContent='无法复制，请手动复制路径。';}
  };
  get('recent-remove').onclick=()=>{dialog.close();void modify({action:'remove',id:item.id});};
  dialog.onclose=()=>{
   area.value='';get('recent-host').textContent='';
   copy.onclick=get('recent-remove').onclick=get('recent-confirm').onclick=null;
   dialog.onclose=null;
  };
  dialog.showModal();get(inspect?'recent-copy':'recent-cancel').focus();
 }

 function tile(context,item){
  const doc=boardFor(context);
  function el(tag,cls,text){
   const node=doc.createElement(tag);
   if(cls)node.className=cls;
   if(text!==undefined)node.textContent=text;
   return node;
  }
  const row=el('li'),open=el('button','recent-open'),more=el('button','recent-more');
  const picture=el('span','recent-picture'),where=el('span','recent-location');
  const name=fileLabel(item.path),label=labelFor(item),folder=directory(item.path);
  open.setAttribute('data-no-i18n','');
  open.title=label+' · '+item.path;
  const fallback=()=>picture.replaceChildren(doc.importNode(fileIcon('structures'),true));
  if(item.preview){
   const image=el('img');
   image.alt='';image.draggable=false;image.loading='lazy';image.decoding='async';
   image.onerror=fallback;image.src=item.preview;picture.append(image);
  }else fallback();
  const source=el('span','recent-source',label);
  source.classList.toggle('is-local',!item.label);
  const parent=el('span','recent-directory');
  parent.append(el('bdi','',history.layout==='list'?folder:folder.split(/[\\/]/).filter(Boolean).slice(-2).join('/')||'/'));
  where.append(source,el('span','','·'),parent);
  // Keep the file format visible when the middle of a long name is elided.
  const title=el('span','recent-name'),suffix=name.match(/\.[a-z][a-z\d]{0,11}(?:\.gz)?$/i);
  if(suffix?.index)title.append(el('span','',name.slice(0,suffix.index)),el('span','',suffix[0]));
  else title.append(el('span','',name));
  open.append(picture,title,where);
  open.onclick=async()=>{
   if(open.disabled)return;
   open.disabled=true;
   try{await reopen(item,context);}catch(error){showError(error);}finally{open.disabled=false;}
  };
  more.append(doc.importNode(fileIcon('more'),true));
  more.title=translated('显示路径')+' · '+name;
  more.setAttribute('aria-label',more.title);more.setAttribute('aria-haspopup','dialog');
  more.onclick=()=>sheet(context,'inspect',item);
  row.append(open,more);
  return row;
 }

 function render(context){
  const doc=boardFor(context),get=id=>doc?.getElementById(id),list=get('recent-items');
  if(!list||context.label)return;
  const visible=history.enabled&&history.items.length>0;
  get('start-pane').classList.toggle('with-recent',visible);
  get('recent-structures').hidden=!visible;
  for(const mode of ['grid','list'])get('recent-'+mode).setAttribute('aria-pressed',String(history.layout===mode));
  list.dataset.layout=history.layout;
  list.replaceChildren(...history.items.map(item=>tile(context,item)));
 }

 function install(context,get){
  if(!get('recent-structures'))return;
  get('show-recent').onclick=()=>home(context.session);
  get('keep-recent').onchange=event=>{
   const control=event.target,enabled=control.checked;
   if(!enabled&&history.items.length){
    control.checked=true;closeTools(context);sheet(context,'enable');
   }else void modify({action:'enable',enabled});
  };
  get('recent-grid').onclick=()=>modify({action:'layout',layout:'grid'});
  get('recent-list').onclick=()=>modify({action:'layout',layout:'list'});
  get('recent-clear').onclick=()=>sheet(context,'clear');
  if(!loaded)update().catch(()=>{});else sync();
 }

 function home(session){return openHomeTab(session,true);}
 function record(context){
  const files=context.sourceFiles;
  if(!files?.path||!history.enabled)return;
  return serialize(async()=>{
   if(!history.enabled)return;
   let preview='';
   if(context.visible&&viewers.has(context.id)){
    try{preview=thumbnail(boardFor(context));}catch{/* Keep the path on restricted WebViews. */}
   }
   const result=await call({action:'record',session:context.session,...files,preview});
   if(result.enabled===false){history.enabled=false;history.items=[];sync();return;}
   const item=result.item;
   if(!item)return;
   context.recentId=item.id;
   context.needsPreview=!item.preview;
   history.items=[item,...history.items.filter(previous=>previous.id!==item.id)].slice(0,20);
   sync();
   if(context.visible)visible(context);
  }).catch(()=>{/* History is optional and must never interrupt loading a structure. */});
 }
 function visible(context){
  if(!context.recentId||!context.needsPreview||!history.enabled)return;
  // Let the renderer resize after a background tab becomes visible.
  requestAnimationFrame(()=>requestAnimationFrame(()=>serialize(async()=>{
   if(!context.visible||!viewers.has(context.id)||!history.enabled)return;
   const saved=history.items.find(item=>item.id===context.recentId);
   if(!saved||saved.preview)return;
   const preview=thumbnail(boardFor(context));
   if(!preview)return;
   const {item}=await call({action:'preview',id:saved.id,preview});
   if(item?.preview){saved.preview=item.preview;context.needsPreview=false;sync();}
  }).catch(()=>{})));
 }
 function present(context){
  if(!context.sourceFiles||context.presented)return;
  context.presented=true;
  // Process after the first paint. Capture only the structure, never labels or UI.
  requestAnimationFrame(()=>record(context));
 }
 return {install,present,visible,home,render,target,enabled:()=>history.enabled,
  refresh:()=>{for(const context of visibleHomes())render(context);}};
}
