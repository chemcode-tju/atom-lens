/* Offline, frame-by-frame export through the plugin's FFmpeg encoder. */
async function mediaCall(arguments_) {
  const response=await request('tools/call',{name:'structure_media_export',arguments:arguments_},660000);
  if(response.isError||!response.structuredContent)throw Error(response.content?.find(c=>c.text)?.text||'导出失败');
  return response.structuredContent;
}
async function uploadMedia(id,bytes,cancelled=()=>false){
  const size=65536;
  for(let offset=0,chunk=0;offset<bytes.length;offset+=size,chunk++){
    if(cancelled())throw Error('已取消导出');
    const data=btoa(String.fromCharCode(...bytes.subarray(offset,offset+size)));
    await mediaCall({action:'append',id,chunk,data,last:offset+size>=bytes.length});
  }
}
async function exportContext(){
  const response=await request('tools/call',{name:'snapshot_context',arguments:fileRef?.token?{token:fileRef.token}:{}});
  if(response.isError||!response.structuredContent)throw Error('无法读取保存位置');
  return {...response.structuredContent,pickedFile};
}

async function downloadHere(id,output){
  // Only use this when ui/initialize explicitly advertises downloadFile.
  const types={png:'image/png',jpeg:'image/jpeg',pdf:'application/pdf',gif:'image/gif',mov:'video/quicktime',mp4:'video/mp4'};
  const parts=[];
  let name='',size=0;
  for(let chunk=0;;chunk++){
    const part=await mediaCall({action:'download',id,chunk});
    if(!chunk){name=part.name;size=part.size;}
    if(!Number.isSafeInteger(size)||size<1||size>64*1024*1024)throw Error('文件过大，请配对保存助手或保存到服务器');
    if(!/^(?!\.)[\p{L}\p{N}_ .()\-]{1,100}\.(png|jpeg|pdf|gif|mov|mp4)$/u.test(name)||
        part.name!==name||part.size!==size||chunk*196608>=size||typeof part.data!=='string'||
        part.data.length!==4*Math.ceil(Math.min(196608,size-chunk*196608)/3))throw Error('无效的导出分块');
    parts.push(part.data);
    if(part.last){
      if((chunk+1)*196608<size)throw Error('无效的导出分块');
      break;
    }
  }
  const resource={uri:'file:///'+encodeURIComponent(name),mimeType:types[name.split('.').pop()],blob:parts.join('')};
  const reply=await request('ui/download-file',{contents:[{type:'resource',resource}]},660000);
  if(!reply||reply.isError)throw Error('本机下载已取消或被拒绝');
  output.textContent='已交给本机下载';
}

async function saveMedia(id,target,prefix){
  const output=$(prefix+'-result');
  if(target.destination==='download')return downloadHere(id,output);
  const args={action:'save',id,language:StructureI18n.language,destination:target.destination,
    ...(fileRef?.token?{token:fileRef.token}:{})};
  if(target.destination==='helper'){
    args.receiver=target.receiver;args.session=target.session;
  }else args.directory=$(prefix+'-directory').value.trim();
  const saved=await mediaCall(args);
  if(target.destination!=='helper'){
    if(!saved.cancelled&&!saved.path)throw Error('宿主未确认保存结果');
    output.textContent=saved.cancelled?'已取消保存':'已保存：'+saved.path;return;
  }
  if(!saved.id||saved.receiver!==target.receiver||saved.session!==target.session)throw Error('无法确认保存目标');
  output.textContent='请在 '+target.label+' 上确认保存';
  const ticket={id:saved.id,receiver:target.receiver,session:target.session};
  for(let attempt=0;attempt<330;attempt++){
    await new Promise(resolve=>setTimeout(resolve,2000));
    const reply=await request('tools/call',{name:'snapshot_save_status',arguments:ticket});
    if(reply.isError)throw Error('无法确认保存状态');
    const state=reply.structuredContent?.status;
    if(state==='saved'||state==='cancelled'){output.textContent=state==='saved'?'已保存到 '+target.label:'已取消保存';return;}
    if(['error','disconnected','expired'].includes(state))throw Error('Mac 保存失败或助手已断开，请检查保存助手');
  }
  throw Error('等待 Mac 保存结果超时，请检查系统窗口');
}
let animationTicket=0;
let animationHost=null,animationBusy=false,animationCancelled=false;
// Use the encoder's frame selection and timing for the live readout too.
function animationPlan(frameCount){
  const start=Number($('animation-start').value)-1,end=Number($('animation-end').value)-1;
  const stride=Number($('animation-stride').value);
  const fps=Number($('animation-rate').value),speed=Number($('animation-speed').value);
  if(![start,end,stride].every(Number.isSafeInteger)||start<0||end>=frameCount||end<start||stride<1)return null;
  const rate=fps*speed/stride;
  if(!Number.isFinite(rate)||rate<=0)return null;
  // GIF encodes durations in centiseconds, capped here at 100 FPS.
  const encodedRate=$('animation-format').value==='gif'?100/Math.max(1,Math.round(100/rate)):rate;
  if(!(encodedRate>0))return null;
  return {start,end,stride,encodedRate,total:Math.floor((end-start)/stride)+1};
}
function updateAnimationSummary(){
  const plan=animationPlan(doc.count);
  const summary=$('animation-summary');
  if(!plan){summary.textContent='请填写有效的已加载帧范围、帧率和间隔';return;}
  const duration=plan.total/plan.encodedRate;
  const seconds=duration<.01?'<0.01':String(Number(duration.toFixed(2)));
  const rate=Number(plan.encodedRate.toPrecision(4));
  summary.textContent=plan.total===1?'单帧 · '+rate+' fps · '+seconds+' s':plan.total+' 帧 · '+rate+' fps · '+seconds+' s';
}
for(const field of ['start','end','stride','rate','speed','format']){
  const control=$('animation-'+field);
  control.addEventListener(control.tagName==='SELECT'?'change':'input',updateAnimationSummary);
}
$('animation-export').onclick=async()=>{
  if(!doc||!views)return;
  const data=views.scene.options.labData;
  $('animation-legend').parentElement.hidden=!StructureSnapshot.hasScale(views.scene);
  $('animation-freeze').parentElement.hidden=!(StructureSnapshot.hasScale(views.scene)||data?.sizeDomain||data?.arrowStats);
  animationHost=null;
  stop();$('animation-start').value=1;$('animation-end').value=doc.count;
  $('animation-start').max=$('animation-end').max=doc.count;
  $('animation-rate').value=playback.fps;$('animation-stride').value=playback.step;
  updateAnimationSummary();
  $('animation-name').value=$('filename').textContent.replace(/\.[^.]+$/,'').replace(/[^\p{L}\p{N}_ .()\-]/gu,'_')+'-trajectory';
  $('animation-result').textContent='';$('animation-dialog').showModal();
  const ticket=++animationTicket;
  $('animation-save').disabled=true;
  try{
    const host=await exportContext();
    if(ticket!==animationTicket||!$('animation-dialog').open)return;
    animationHost=host;
    $('animation-directory').value=pickedFile?'':host.directory;
    SaveTargets.setup('animation',host,exportContext);
  }catch(error){if(ticket===animationTicket)$('animation-result').textContent=error.message;}
};
$('animation-dialog').addEventListener('close',()=>{
  if(!$('animation-dialog').open){++animationTicket;SaveTargets.reset('animation');}
});
$('animation-close').onclick=()=>{if(animationBusy){animationCancelled=true;$('animation-result').textContent='正在取消…';}else $('animation-dialog').close();};
$('animation-dialog').addEventListener('cancel',event=>{if(animationBusy){event.preventDefault();animationCancelled=true;}});
$('animation-save').onclick=async()=>{
  const target=SaveTargets.selected('animation');
  if(animationBusy||!animationHost||!target)return;
  const plan=animationPlan(doc.count);
  if(!plan){$('animation-result').textContent='请填写有效的已加载帧范围、帧率和间隔';return;}
  const {start,end,stride,encodedRate,total}=plan;
  const format=$('animation-format').value,name=$('animation-name').value+'.'+format;
  const exportDoc=doc,generation=readGeneration;
  let job;const settings=sceneSettings(),capture=views.captureScene();
  const edge=Number($('animation-edge').value);
  const dpi=edge?96*edge/Math.max(capture.width,capture.height):96;
  const legend=$('animation-legend').checked&&!$('animation-legend').parentElement.hidden;
  const lab=settings.lab&&$('animation-freeze').checked?
    {...settings.lab,mapping:StructureFieldRender.freeze(settings.lab.mapping,capture.scene.options.labData)}:settings.lab;
  animationBusy=true;animationCancelled=false;$('animation-save').disabled=true;$('animation-fields').disabled=true;$('animation-close').textContent='取消导出';
  try{
    job=await mediaCall({action:'begin',kind:'animation',name,fps:encodedRate});
    let count=0;
    const read=exportDoc.seriesReader?.(end,stride)??(i=>exportDoc.get(i));
    for(let index=start;index<=end;index+=stride){
      if(animationCancelled)throw Error('已取消导出');
      if(doc!==exportDoc||readGeneration!==generation)throw Error('结构文件在导出期间改变，请重新导出');
      const record=await read(index);
      if(doc!==exportDoc||readGeneration!==generation)throw Error('结构文件在导出期间改变，请重新导出');
      const scene=StructureScene.build(record.frame,lab?{...settings,lab:{...lab,index}}:settings);
      const issue=scene.options.labData?.errors?.[0];
      if(issue)throw Error(StructureI18n.translate('帧',StructureI18n.language)+' '+(index+1)+' · '+issue);
      const image=await StructureSnapshot.capture(views,{dpi,crop:false,transparent:false,format:'png',legend,encodeOnly:true},{...capture,scene});
      await uploadMedia(job.id,image.bytes,()=>animationCancelled);
      $('animation-result').textContent=`渲染 ${++count} / ${total}`;
      await new Promise(resolve=>setTimeout(resolve,0));
    }
    if(animationCancelled)throw Error('已取消导出');
    let result=await mediaCall({action:'finish',id:job.id});
    while(result.state==='encoding'){
      if(animationCancelled)throw Error('已取消导出');
      $('animation-result').textContent='正在编码动画…';await new Promise(resolve=>setTimeout(resolve,500));
      result=await mediaCall({action:'status',id:job.id});
    }
    if(result.state!=='ready')throw Error(result.error||'编码失败');
    $('animation-close').disabled=true;
    await saveMedia(job.id,target,'animation');
  }catch(error){$('animation-result').textContent=error.message;}
  finally{
    if(job)await mediaCall({action:'cancel',id:job.id}).catch(()=>{});
    animationBusy=false;$('animation-save').disabled=false;$('animation-fields').disabled=false;$('animation-close').disabled=false;$('animation-close').textContent='关闭';
  }
};
