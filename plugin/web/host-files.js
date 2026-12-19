/* File-like access only to a resource selected by Codex or explicitly opened by path. */
const StructureHostFiles = (() => {
  async function call(args) {
    const reply = await request('tools/call', {name:'structure_import', arguments:args}, 180000);
    if (reply.isError || !reply.structuredContent) throw Error(reply.content?.find(item=>item.text)?.text || '结构读取失败');
    return reply.structuredContent;
  }
  async function open(ref) {
    if(typeof ref.metadataText==='string')return new File([ref.metadataText],ref.name);
    const binding = ref.token ? {token:ref.token} : {};
    const meta = await call({...binding,action:'stat'});
    if (!meta.supported) return null;
    const gzip=meta.compression==='gzip';
    if(/\.gz$/i.test(ref.name)&&!gzip)throw Error('当前后端不支持 gzip 轨迹，请更新后端并重新连接。');
    const read = args => call({...binding,version:meta.version,...args});
    const file = {
      name:ref.name, size:meta.size, frozen:!!meta.frozen, compression:meta.compression, version:meta.version,
      topology(){return read({action:"topology"});},
      cellBinding:ref.token?{cellToken:ref.token,cellVersion:meta.version}:null,
      async xyzSource(cellBinding){
        const batch=async args=>{
          const reply=await request('tools/call',{name:'read_trajectory_frames',arguments:{...binding,...cellBinding,version:meta.version,...args}});
          if(reply.isError)throw Error(reply.content?.[0]?.text || 'XYZ read failed');
          return reply.structuredContent;
        };
        const first=await batch({offset:0,frameLimit:1});
        const source=new StructureTrajectory.HostSource(batch,first);
        const fetchFrame=source.read.bind(source);
        let seed=first.text;
        source.read=async index=>{
          if(index!==0 || seed===null)return fetchFrame(index);
          const text=seed;seed=null;return text;
        };
        if(cellBinding)source.seriesMany=async(index,limit)=>{
          const result=await batch({offset:source.offsets[index],frameLimit:limit});
          const parsed=new StructureParser.StructureDocument('preview.extxyz',result.text);
          return Array.from({length:parsed.count},(_,i)=>parsed.frameText(i)+parsed.newline);
        };
        return source;
      },
      convert(options){return read({action:"convert",...options});},
      xtcIndex(offset,limit){return read({action:'frames',format:'xtc',offset,indexOnly:limit>1,frameLimit:Math.min(limit,64)});},
      trrIndex:meta.trrIndex ? (offset,limit)=>read({action:'frames',format:'trr',offset,indexOnly:true,frameLimit:Math.min(limit,64)}) : null,
      slice(start=0,end) {
        // For gzip the stat size is physical, but indexed frame slices are logical.
        if(gzip){
          if(!Number.isSafeInteger(end)||end<start||end-start>1048576)throw Error('gzip 轨迹请使用分帧读取。');
        }else end=Math.min(end??meta.size,meta.size);
        const bytes=async()=>{
          const output=new Uint8Array(end-start);
          for(let pos=start;pos<end;pos+=1048576) {
            const length=Math.min(1048576,end-pos);
            const part=await read({action:'range',offset:pos,length});
            const chunk=Uint8Array.from(atob(part.data),c=>c.charCodeAt(0));
            output.set(chunk,pos-start);
            if(chunk.length<length)return output.buffer.slice(0,pos-start+chunk.length);
          }
          return output.buffer;
        };
        return {arrayBuffer:bytes, text:async()=>new TextDecoder().decode(await bytes())};
      },
      text(){return this.slice().text();},
      async openMD(format) {
        const batch=args=>read({action:'frames',format,offset:args.offset,indexOnly:!!args.indexOnly,frameLimit:args.frameLimit||1});
        const first=await batch({offset:0});
        const source=new StructureTrajectory.HostSource(batch,{...first,version:meta.version});
        let seed=first.text;
        const fetchFrame=source.read.bind(source);
        source.raw=async index=>index===0 && seed!==null ? seed : fetchFrame(index);
        source.format=format;
        source.read=async index=>{
          const text=await source.raw(index);
          seed=null;
          return format==='gromacs'?StructureMD.parseGro(text):StructureMD.parseDump(text,source.metadata);
        };
        return source;
      }
    };
    return file;
  }
  return {open,call};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=StructureHostFiles;
