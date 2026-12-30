/* A growing byte index plus a bounded LRU of decoded frames. No all-frame text. */
(function(root) {
  'use strict';
  const pause=(ms=0)=>new Promise(resolve=>setTimeout(resolve,ms));
  class FrameStore {
    constructor(name,source,{maxFrames=16,maxBytes=64*1024*1024}={}) {
      this.name=name;this.source=source;this.maxFrames=maxFrames;this.maxBytes=maxBytes;
      this.cache=new Map();this.pending=new Map();this.bytes=0;this.disposed=false;
      this.active=true;this.playing=false;this.playhead=0;this.prefetchJob=null;
      this.vaspPreview=/^(POSCAR|CONTCAR|XDATCAR)$/i.test(name)||/\.vasp$/i.test(name);
      this.xyz=!this.vaspPreview;
    }
    get count(){return this.source.count;}
    get complete(){return this.source.complete;}
    decode(text) {
      if(this.source.decode)return this.source.decode(text);
      const frame=new StructureParser.StructureDocument(this.vaspPreview?'POSCAR':'preview.extxyz',text).frame(0);
      return typeof StructureTopology==='undefined'?frame:StructureTopology.decorate(frame,this.source);
    }
    record(index,text,decode=true) {
      const frame=decode?this.decode(text):null;
      if(frame&&this.source.modelNumbers)frame.modelNumber=this.source.modelNumbers[index];
      const atomCount=frame?frame.atoms.length:this.vaspPreview?text.split(/\r?\n/,7)[6].trim().split(/\s+/).reduce((sum,n)=>sum+Number(n),0):Number(text.slice(0,text.indexOf('\n')).trim());
      // Conservative accounting, not a JavaScript heap measurement. One oversized
      // frame is allowed so the cache budget never becomes a file-size limit.
      let columns=0;
      for(const {data} of frame?.fields?.values()||[]){
        columns+=256+(data.byteLength??data.length*32);
      }
      return {frame,text,bytes:text.length*2+atomCount*512+columns+1024};
    }
    put(index,text,decode=true,keep=null) {
      const record=this.record(index,text,decode),{bytes}=record;
      if(keep){
        // Atom counts can change within a batch. Only foreground reads may
        // exceed the budget; never evict the playhead to admit a neighbor.
        let remaining=this.maxBytes;
        for(const key of keep)remaining-=this.cache.get(key)?.bytes??0;
        if(!(bytes<=remaining))return null;
      }
      if(this.cache.has(index))this.bytes-=this.cache.get(index).bytes;
      this.cache.delete(index);this.cache.set(index,record);this.bytes+=bytes;
      for(const [oldest,item] of this.cache){
        if(this.cache.size<=1||(this.cache.size<=this.maxFrames&&this.bytes<=this.maxBytes))break;
        if(keep?.has(oldest))continue;
        this.bytes-=item.bytes;this.cache.delete(oldest);
      }
      return record;
    }
    finishRead(index,text){
      if(this.disposed)throw Error('结构文件已关闭');
      // A caller that joined a prefetch may still need its result after a
      // seek. Return it, but don't give it the new playhead's cache budget.
      return this.requested===index?this.put(index,text):this.record(index,text);
    }
    async get(index) {
      if(this.disposed)throw Error('结构文件已关闭');
      if(!Number.isInteger(index)||index<0||index>=this.count)throw Error('帧尚未索引或超出范围');
      this.requested=index;
      const job=this.prefetchJob;
      if(job&&!job.window.has(index))job.stale=true;
      const record=this.cache.get(index);
      if(record){
        if(!record.frame)return this.put(index,record.text);
        this.cache.delete(index);this.cache.set(index,record);return record;
      }
      if(job?.targets.includes(index)){
        await job.task;
        if(this.disposed)throw Error('结构文件已关闭');
        if(this.requested===index&&this.cache.has(index))return this.get(index);
        // The requested frame may have been too large for speculative caching.
        const text=job.texts?.[index-job.start];
        if(text!==undefined)return this.finishRead(index,text);
      }
      if(!this.pending.has(index)) {
        const task=this.source.read(index).then(text=>this.finishRead(index,text)).finally(()=>this.pending.delete(index));
        this.pending.set(index,task);
      }
      return this.pending.get(index);
    }
    // A single analysis pass owns at most one batch of raw text. Decode a
    // frame only on demand. Sharing the playback prefetch queue here would
    // evict the next sample before it was used on a small cache.
    seriesReader(last,step) {
      const batch=this.source.seriesMany||this.source.readMany;
      if(step!==1||!batch||this.source.decode)return index=>this.get(index);
      let start=-1,texts=[];
      const budget=Math.min(1024*1024,this.maxBytes/4);
      let estimate=Math.max(1,...Array.from(this.cache.values(),r=>r.text.length*2));
      return async index=>{
        if(this.disposed||!Number.isInteger(index)||index<0||index>=this.count||
          this.cache.has(index)||this.pending.has(index)||this.prefetchJob?.targets.includes(index))
          return this.get(index);
        if(index<start||index>=start+texts.length){
          let limit=Math.min(32,Math.floor(budget/estimate),last-index+1,this.count-index);
          for(let i=1;i<limit;i++)if(this.cache.has(index+i)){limit=i;break;}
          if(limit<2)return this.get(index);
          start=index;
          texts=await batch.call(this.source,index,limit);
          if(this.disposed)throw Error('结构文件已关闭');
          if(!texts.length)return this.get(index);
          estimate=Math.max(1,...texts.map(s=>s.length*2));
        }
        if(this.cache.has(index)||this.pending.has(index))return this.get(index);
        const text=texts[index-start];
        return this.put(index,this.source.seriesText?this.source.seriesText(text,index):text);
      };
    }
    setActive(active){
      this.active=active;
      if(!active&&this.prefetchJob)this.prefetchJob.stale=true;
    }
    setPlayback(index,playing){this.playhead=index;this.playing=playing;}
    prefetch(index,step=1) {
      if(this.source.onDemand||this.source.decode||this.disposed||!this.active||this.prefetchJob||this.pending.size||this.maxFrames<2)return;
      const largest=Math.max(1024,...[...this.cache.values()].map(record=>record.bytes));
      // Retain room for the displayed frame. A large structure never turns
      // read-ahead into an unbounded trajectory download.
      const capacity=Math.min(8,this.maxFrames-1,Math.floor(this.maxBytes/largest)-1);
      const targets=[];
      for(let i=index+step;step&&i>=0&&i<this.count&&targets.length<capacity;i+=step)targets.push(i);
      const first=targets.find(i=>!this.cache.has(i));
      if(first===undefined)return;
      // Refill at a low watermark, rather than sending one new SSH request
      // after every displayed frame when most of the window is already cached.
      if(targets.indexOf(first)>=Math.min(3,capacity))return;
      const batch=this.source.readMany&&Math.abs(step)===1;
      const start=batch&&step<0?targets.at(-1):first;
      const job={start,targets:batch?targets.slice(targets.indexOf(first)):[first],
        window:new Set([index,...targets]),stale:false};
      this.prefetchJob=job;
      job.task=(async()=>{
        const texts=batch?await this.source.readMany(start,job.targets.length):[await this.source.read(first)];
        if(this.disposed)return;
        job.texts=texts;
        if(job.stale)return;
        // The source always reads forward. Admit raw neighbors in playback
        // order, skipping cached frames even when a batch spans a cache hit.
        for(const target of job.targets){
          const text=texts[target-start];
          if(text===undefined||this.cache.has(target))continue;
          if(!this.put(target,text,false,job.window))break;
        }
      })().catch(()=>{/* A foreground read reports errors; speculation does not stop playback. */}).finally(()=>{
        this.prefetchJob=null;
      });
      return job.task;
    }
    async scan(onProgress) {
      let nextBackgroundBatch=0;
      while(!this.disposed&&!this.complete) {
        await pause();if(this.disposed)return;
        if(!this.active||(this.playing&&!this.concurrentIndex&&this.count>this.playhead+64&&performance.now()<nextBackgroundBatch)){
          await pause(40);continue;
        }
        // Legacy hosts serialize everything. The desktop worker can index while
        // a foreground frame is in flight, without holding up playback.
        if(!this.concurrentIndex){
          if(this.pending.size){await Promise.allSettled([...this.pending.values()]);continue;}
          if(this.prefetchJob){await this.prefetchJob.task;continue;}
        }
        await this.source.advance(this.playing?(this.concurrentIndex?64:16):4096);
        nextBackgroundBatch=performance.now()+250;
        if(!this.disposed)onProgress();
      }
    }
    dispose(){this.disposed=true;this.cache.clear();this.bytes=0;this.source.dispose?.();}
  }
  class HostSource {
    constructor(call,batch) {
      this.call=call;this.version=batch.version;this.offsets=[];this.offset=0;this.count=0;this.complete=false;
      this.accept(batch);
    }
    accept(batch) {
      if(!Array.isArray(batch.offsets)||!Number.isSafeInteger(batch.nextOffset)||batch.nextOffset<this.offset||(!batch.eof&&batch.nextOffset===this.offset))throw Error('分段读取返回无效数据');
      if(batch.headerOffsets){this.headerOffsets ||= [];this.headerOffsets.push(...batch.headerOffsets);}
      this.offsets.push(...batch.offsets);this.offset=batch.nextOffset;this.complete=batch.eof;
      this.incompleteGzip=!!batch.incompleteGzip;
      this.incompleteTail=!!batch.incompleteTail;
      this.binary=Number.isSafeInteger(batch.totalFrames);
      this.count=this.binary?batch.totalFrames:this.offsets.length;
      if(this.binary)this.complete=true;
    }
    async read(index){const batch=await this.call({offset:this.binary?index:this.offsets[index],frameLimit:1,version:this.version,...(this.headerOffsets?{headerOffset:this.headerOffsets[index]}:{})});return batch.text;}
    async advance(limit=4096){this.accept(await this.call({offset:this.offset,frameLimit:limit,indexOnly:true,version:this.version,...(this.headerOffsets?{headerOffset:this.headerOffsets.at(-1)||0}:{})}));}
  }
  // The scanner retains one chunk (64 KiB by default). Offsets refer to UTF-8 bytes,
  // not JS characters, including CRLF and multibyte comments.
  class ByteLines {
    constructor(file,chunkSize=65536){this.file=file;this.chunkSize=chunkSize;this.offset=0;this.buffer=new Uint8Array();this.cursor=0;this.decoder=new TextDecoder();}
    async skipRows(count, checkBlank=true) {
      // Index coordinates as bytes. Decode only requested frames.
      let nonblank=false;
      rows: while(count>0) {
        if(this.cursor===this.buffer.length) {
          if(this.offset>=this.file.size)return false;
          this.buffer=new Uint8Array(await this.file.slice(this.offset,Math.min(this.file.size,this.offset+this.chunkSize)).arrayBuffer());this.cursor=0;
        }
        const end=this.buffer.indexOf(10,this.cursor);
        const stop=end<0?this.buffer.length:end;
        if(checkBlank && !nonblank) {
          for(let i=this.cursor;i<stop;i++){
            const byte=this.buffer[i];
            if(byte>=128){
              // Preserve Unicode whitespace handling without decoding ordinary coordinates.
              if(!(await this.next()).text.trim())return this.incompleteRow('轨迹原子行不完整');
              count--;continue rows;
            }
            if(byte!==32 && (byte<9 || byte>13)){nonblank=true;break;}
          }
        }
        const next=stop+(end>=0?1:0);
        this.offset+=next-this.cursor;this.cursor=next;
        if(end>=0 || this.offset===this.file.size) {
          if(checkBlank && !nonblank)return this.incompleteRow('轨迹原子行不完整');
          nonblank=false;count--;
        }
      }
      return true;
    }
    // A dropped browser File has no host index. Keep seeking by byte offsets,
    // but check the final atom against the declared columns before publishing it.
    async atomRows(count,header,dump=false){
      if(!await this.skipRows(count-1,!dump))return false;
      const last=await this.next();
      if(!last)return false;
      const names=dump?header.trim().split(/\s+/).slice(2):null;
      const layout=dump?null:StructureParser.columns(header);
      const width=dump?names.length:layout.width;
      const numeric=dump?!['element','typelabel'].includes(names.at(-1)):
        !['S','L'].includes(layout.fields?.find(f=>f.offset+f.width===width)?.type);
      const tokens=dump?last.text.trim().split(/\s+/):StructureParser.tokens(last.text);
      const error=dump?'LAMMPS dump 原子列数不一致':'XYZ 原子属性或坐标列不完整';
      if(dump&&(tokens.length>width||tokens[0]==='ITEM:'))throw Error(error);
      return this.checkLastRow(tokens,width,numeric,error);
    }
    async vaspRows(count){
      // Keep the byte scanner for the bulk of the frame. A fourth field
      // means extra data (e.g. selective dynamics), not a fourth coordinate.
      if(!await this.skipRows(count-1))return false;
      const last=await this.next();
      if(!last)return false;
      return this.checkLastRow(last.text.trim().split(/\s+/,4),3,true,'VASP 结构帧坐标不完整。');
    }
    checkLastRow(tokens,width,numeric,error){
      const partial=numeric&&tokens.length===width&&/^(?:[+-]|[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eEdD][+-]?)$/.test(tokens.at(-1));
      if(tokens.length>=width&&!partial)return true;
      return this.incompleteRow(error);
    }
    async incompleteRow(error){
      while(this.offset<this.file.size)if((await this.next()).text.trim())throw Error(error);
      return false;
    }
    async next() {
      const start=this.offset,parts=[];
      while(true) {
        if(this.cursor===this.buffer.length) {
          if(this.offset>=this.file.size)break;
          this.buffer=new Uint8Array(await this.file.slice(this.offset,Math.min(this.file.size,this.offset+this.chunkSize)).arrayBuffer());this.cursor=0;
        }
        const end=this.buffer.indexOf(10,this.cursor),stop=end<0?this.buffer.length:end+1;
        parts.push(this.decoder.decode(this.buffer.subarray(this.cursor,stop),{stream:true}));
        this.offset+=stop-this.cursor;this.cursor=stop;
        if(end>=0)break;
      }
      parts.push(this.decoder.decode());
      if(start===this.offset)return null;
      return {start,end:this.offset,text:parts.join('').replace(/\r?\n$/,'')};
    }
  }
  class LocalSource {
    constructor(file,name) {
      this.file=file;this.name=name;this.lines=new ByteLines(file);this.offsets=[];this.ends=[];this.count=0;this.complete=false;
      this.vasp=/^(POSCAR|CONTCAR|XDATCAR)$/i.test(name)||/\.vasp$/i.test(name);this.header='';this.frameHeaders=[];
    }
    async required(){const row=await this.lines.next();if(!row)throw Error('轨迹末尾存在不完整帧');return row;}
    async initialize() {
      if(/\.traj$/i.test(this.name)) {this.binary=await ASETrajectory.open(this.file);this.count=this.binary.count;this.complete=true;return;}
      if(this.vasp) await this.readHeader(await this.required());
      await this.advance(1);
    }
    async readHeader(first) {
        const rows=[first.text];for(let i=1;i<7;i++)rows.push((await this.required()).text);
        const counts=rows[6].trim().split(/\s+/).map(Number);this.atomCount=counts.reduce((a,b)=>a+b,0);
        if(counts.some(n=>!Number.isSafeInteger(n)||n<0)||this.atomCount<1)throw Error('VASP 元素计数无效');
        this.mode=await this.required();if(/^s/i.test(this.mode.text.trim())){rows.push(this.mode.text);this.mode=await this.required();}
        this.trajectory=/^XDATCAR$/i.test(this.name)||/configuration/i.test(this.mode.text);
        this.header=rows.join('\n')+'\n';
    }
    async advance(limit=4096) {
      const initial=this.lines.offset,started=performance.now();
      for(let i=0;i<limit&&!this.complete;i++) {
        let row=this.mode||await this.lines.next();this.mode=null;
        while(row&&!row.text.trim())row=await this.lines.next();
        if(!row){this.complete=true;break;}
        if(this.vasp && this.trajectory && this.count && !/^(direct|cartesian)(?:\s+configuration\s*=.*)?$/i.test(row.text.trim())) {
          await this.readHeader(row);
          row=this.mode;this.mode=null;
        }
        const start=row.start;
        let ready;
        if(this.vasp) {
          if(!/^[dck]/i.test(row.text.trim()))throw Error('无法识别 VASP 坐标模式');
          ready=await this.lines.vaspRows(this.atomCount);
        }
        else {
          if(!/^\s*\d+\s*$/.test(row.text))throw Error('轨迹原子数无效');
          const count=Number(row.text);if(!Number.isSafeInteger(count)||count<1||count>1000000)throw Error('原子数必须在 1–1000000 范围内');
          const header=await this.lines.next();
          ready=header&&await this.lines.atomRows(count,header.text);
        }
        if(!ready){
          if(!this.count)throw Error('轨迹末尾存在不完整帧');
          this.complete=true;this.incompleteTail=true;break;
        }
        if(this.vasp)this.frameHeaders.push(this.header);
        this.offsets.push(start);this.ends.push(this.lines.offset);this.count++;
        this.complete=this.lines.offset>=this.file.size||(this.vasp&&!this.trajectory);
        if(this.lines.offset-initial>=1048576||performance.now()-started>=8)break;
      }
    }
    async read(index) {
      if(this.binary)return this.binary.frameText(index);
      return (this.frameHeaders[index] || '')+await this.file.slice(this.offsets[index],this.ends[index]).text();
    }
  }
  // One bounded file slice, split by UTF-8 byte offsets. The final frame
  // of a remote MD file can be followed by a partial tail. Let the regular
  // reader validate it when we do not have an exact ending offset.
  function textBatch(file,source){
    return async(index,limit)=>{
      const {offsets,ends,frameHeaders}=source;
      const start=offsets[index];
      const stop=i=>ends?.[i]??offsets[i+1];
      let end=index;
      while(end<index+limit&&end<source.count&&stop(end)-start<=524288)end++;
      if(end===index)return [];
      const bytes=new Uint8Array(await file.slice(start,stop(end-1)).arrayBuffer());
      const decoder=new TextDecoder(),texts=[];
      for(let i=index;i<end;i++)texts.push((frameHeaders?.[i]||'')+
        decoder.decode(bytes.subarray(offsets[i]-start,stop(i)-start)));
      return texts;
    };
  }
  async function local(file,name=file.name,options) {
    const source=new LocalSource(file,name);
    await source.initialize();
    if(!source.binary)source.seriesMany=textBatch(file,source);
    const store=new FrameStore(name,source,options);
    await store.get(0);
    return store;
  }
  function host(name,call,batch,options) {
    const source=new HostSource(call,batch),store=new FrameStore(name,source,options);
    // Only the direct XYZ/VASP/ASE route batches raw frames. Paired-file sources
    // override read() to attach cell/topology data and keep that transformation.
    source.readMany=async(index,limit)=>{
      const result=await call({offset:source.binary?index:source.offsets[index],frameLimit:limit,version:source.version,...(source.headerOffsets?{headerOffset:source.headerOffsets[index]}:{})});
      let parsed;
      if(store.vaspPreview){parsed=new StructureParser.ProgressiveVASPDocument(name);parsed.append(result.text);}
      else parsed=new StructureParser.StructureDocument('preview.extxyz',result.text);
      return Array.from({length:Math.min(limit,parsed.count)},(_,i)=>parsed.frameText(i)+(store.vaspPreview?'':parsed.newline));
    };
    store.put(0,batch.text);return store;
  }
  const api={FrameStore,HostSource,LocalSource,ByteLines,local,host,textBatch};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.StructureTrajectory=api;
})(typeof window!=='undefined'?window:globalThis);
