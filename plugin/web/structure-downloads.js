/* Keep originals byte-for-byte, including binary formats and compressed streams.
 * Only the native save panel chooses a desktop path. The viewer only sees an
 * opaque save handle and can send one ordered chunk at a time. */
(function(root){
  'use strict';
  const chunkSize=768*1024; // multiple of 3, so base64 blocks join without extra padding
  const encodedLimit=64*1024*1024;
  let nativeSave=false,hostDownload=false,active=null;
  function capabilities(host){
    nativeSave=host?.atomLensSaveStructure===true;
    hostDownload=!!host?.downloadFile;
  }
  function sourceName(){return originalPick?.name||fileRef?.name||'';}
  function originalName(input){
    let name=input.replace(/[\u0000-\u001f\u007f<>:"/\\|?*]/g,'_').replace(/^[. ]+|[. ]+$/g,'')||'structure';
    // A custom dump name can end in an executable suffix. Save its bytes
    // as plain text, preserving known structure names and compound suffixes.
    if(!/^(?:POSCAR|CONTCAR|XDATCAR|CHG|CHGCAR|CHGDIFF|AECCAR[012]|PARCHG|LOCPOT|ELFCAR|dump|data)(?:[_ -][A-Za-z0-9_+-]+)*$|\.(?:(?:ext)?xyz|dump|lammpstrj)(?:\.gz)?$|\.(?:vasp|traj|gro|data|lmp|lammps|trr|xtc|pdb|cif|mmcif|chg|chgcar|chgdiff|parchg|locpot|elfcar|txt|lens\.json)$/i.test(name))
      name+='.txt';
    if(/^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)/i.test(name))name='_'+name;
    const encoder=new TextEncoder();
    if(encoder.encode(name).length>220){
      if(/\.lens\.json$/i.test(name))return 'analysis.lens.json';
      const tail=name.match(/(?:\.[a-z0-9]+)?(?:\.gz)?$/i)[0];
      name='structure'+tail;
    }
    return name;
  }
  function encode(bytes){
    let binary='';
    for(let i=0;i<bytes.length;i+=32768)binary+=String.fromCharCode(...bytes.subarray(i,i+32768));
    return btoa(binary);
  }
  function fromBlob(blob){
    return {size:blob.size,async read(offset,length){
      return encode(new Uint8Array(await blob.slice(offset,offset+length).arrayBuffer()));
    }};
  }
  async function original(){
    if(originalPick)return fromBlob(originalPick);
    if(!fileRef)throw Error('请先打开结构');
    const binding=fileRef.token?{token:fileRef.token}:{};
    const call=args=>StructureHostFiles.call({action:'original',...binding,...args});
    const openedVersion=fileRef.openedVersion||doc?.source?.version;
    const meta=await call(openedVersion?{openedVersion}:{});
    if(!meta.supported||!meta.version)throw Error('当前后端无法读取源文件，请更新后端并按路径重新打开。');
    return {size:meta.size,async read(offset,length){
      const part=await call({offset,length,version:meta.version});
      if(part.size!==meta.size||part.version!==meta.version||part.offset!==offset)throw Error('无效的导出分块');
      return part.data;
    }};
  }
  const bridge=(operation,params={})=>request('atomlens/structure-file',{operation,...params},660000);
  function cancel(){
    const job=active;
    if(!job||job.committing)return;
    job.cancelled=true;
    if(job.handle)bridge('cancel',{handle:job.handle}).catch(()=>{});
  }
  function ensureCurrent(job){
    if(job.cancelled||job.generation!==readGeneration)throw Error('已取消导出');
  }
  async function transfer(name,source,progress){
    if(active)throw Error('已有文件正在保存');
    const job=active={generation:readGeneration};
    try{
      const {size,read}=await source();
      ensureCurrent(job);
      if(!Number.isSafeInteger(size)||size<1)throw Error('无效的导出分块');
      progress?.(0,size);
      if(nativeSave){
        const start=await bridge('begin',{name,size});
        if(start.cancelled)return {cancelled:true};
        if(!start.handle)throw Error('宿主未确认保存结果');
        job.handle=start.handle;
      }else if(!hostDownload||size>encodedLimit){
        throw Error('当前宿主不支持此文件的直接下载，请用 Atom Lens 桌面版保存。');
      }
      const parts=[];
      for(let offset=0;offset<size;){
        ensureCurrent(job);
        const length=Math.min(chunkSize,size-offset);
        const data=await read(offset,length);
        ensureCurrent(job);
        if(typeof data!=='string'||data.length!==4*Math.ceil(length/3)||
           data.length/4*3-(data.endsWith('==')?2:data.endsWith('=')?1:0)!==length)
          throw Error('无效的导出分块');
        if(job.handle){
          const reply=await bridge('append',{handle:job.handle,offset,data});
          if(reply.next!==offset+length)throw Error('无效的导出分块');
        }else parts.push(data);
        offset+=length;
        progress?.(offset,size);
      }
      ensureCurrent(job);
      job.committing=true;
      if(job.handle){
        const result=await bridge('finish',{handle:job.handle});
        if(!result.path)throw Error('宿主未确认保存结果');
        job.handle=null;
        return result;
      }
      const resource={uri:'file:///'+encodeURIComponent(name),mimeType:'application/octet-stream',blob:parts.join('')};
      const reply=await request('ui/download-file',{contents:[{type:'resource',resource}]},660000);
      if(!reply||reply.isError)throw Error('本机下载已取消或被拒绝');
      return {cancelled:!!reply.cancelled};
    }catch(error){
      if(job.cancelled)return {cancelled:true};
      throw error;
    }finally{
      if(job.handle)await bridge('cancel',{handle:job.handle}).catch(()=>{});
      if(active===job)active=null;
    }
  }
  function saveOriginal(progress){return transfer(originalName(sourceName()),original,progress);}
  function saveStructure(name,text,progress){
    if(!(typeof text==='string'||text instanceof Blob)||typeof name!=='string'||originalName(name)!==name||
       !/\.(?:xyz|extxyz|vasp|lens\.json)$/i.test(name))throw Error('无效的结构文件名');
    return transfer(name,()=>fromBlob(text instanceof Blob?text:new Blob([text])),progress);
  }
  const api={capabilities,canSave:()=>nativeSave||hostDownload,saveOriginal,saveStructure,cancel,sourceName};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.StructureDownloads=api;
})(globalThis);
