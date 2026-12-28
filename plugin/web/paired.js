/* Pair explicit metadata with the current trajectory. FrameStore owns the decoded-frame cache. */
const StructurePaired = (() => {
  async function storeFor(source, note) {
    const store = new StructureTrajectory.FrameStore('preview.extxyz',source);
    await store.get(0);
    return {store,note};
  }

  async function cellTable(file) {
    const lines=new StructureTrajectory.ByteLines(file), table=new Map();
    let scale=1;
    for(let row;(row=await lines.next());) {
      const text=row.text.trim();
      if(!text)continue;
      if(text.startsWith('#')){
        const units=text.match(/\bAx\s*\[([^\]]+)\]/i)?.[1]?.toLowerCase();
        if(units && !['angstrom','bohr','a.u.'].includes(units))throw Error('Unsupported CELL length unit: '+units);
        if(units)scale=units==='angstrom'?1:0.529177210903;
        continue;
      }
      const values=text.split(/\s+/).map(s=>Number(s.replace(/[dD]/,'e')));
      const step=values[0], lattice=values.slice(2,11).map(v=>v*scale);
      if(values.length<11 || !values.every(Number.isFinite) || !Number.isSafeInteger(step))throw Error('Invalid CP2K CELL row');
      if(table.has(step))throw Error('Duplicate CP2K CELL step: '+step);
      table.set(step,lattice);
    }
    return table;
  }

  async function cp2k(file, cell) {
    if(file.xyzSource && cell.cellBinding)return storeFor(await file.xyzSource(cell.cellBinding),'CP2K XYZ + CELL');
    const table=await cellTable(cell);
    const source=file.xyzSource ? await file.xyzSource() : new StructureTrajectory.LocalSource(file,file.name);
    if(!file.xyzSource)await source.initialize();
    const raw=source.read.bind(source);
    const attach=(text,index)=>{
      const first=text.indexOf('\n'), end=text.indexOf('\n',first+1);
      const header=text.slice(first+1,end).trim();
      const info=StructureParser.attributes(header);
      const marker=(info.i??info.I??'').split(',',1)[0].trim();
      if(!/^-?\d+$/.test(marker))throw Error('Missing CP2K XYZ step (i = ...) at frame '+(index+1));
      const step=Number(marker), lattice=table.get(step);
      if(!lattice)throw Error('No CELL row for CP2K XYZ step '+step);
      const additions=[];
      if(info.Lattice!=null){
        // Match cp2k_cell.py in Å, allowing for rounded output after Bohr conversion.
        const embedded=info.Lattice.trim().split(/\s+/,10).map(v=>Number(v.replace(/[dD]/g,'e')));
        const agrees=(x,y)=>Number.isFinite(x)&&Math.abs(x-y)<=Math.max(1e-6,1e-8*Math.max(Math.abs(x),Math.abs(y)));
        if(embedded.length!==9||!embedded.every((x,k)=>agrees(x,lattice[k])))
          throw Error('XYZ Lattice conflicts with CP2K CELL at step '+step+'. Check the CELL file or open XYZ alone.');
      }else additions.push('Lattice="'+lattice.join(' ')+'"');
      if(info.pbc==null)additions.push('pbc="T T T"');
      if(info.step==null)additions.push('step='+step);
      return additions.length?text.slice(0,first+1)+additions.join(' ')+' '+text.slice(first+1):text;
    };
    source.read=async index=>attach(await raw(index),index);
    source.seriesMany=StructureTrajectory.textBatch(file,source);
    source.seriesText=attach;
    return storeFor(source,'CP2K XYZ + CELL');
  }

  async function topology(file, includes) {
    if(file.topology && !includes.length)return file.topology();
    const files=[];
    for(const item of [file,...includes]){
      const data=new Uint8Array(await item.slice(0,item.size).arrayBuffer());
      let binary='';
      for(let i=0;i<data.length;i+=32768)binary+=String.fromCharCode(...data.subarray(i,i+32768));
      files.push({name:item.name,data:btoa(binary)});
    }
    return StructureHostFiles.call({action:'topology',files});
  }

  function element(atom) {
    if(StructureParser.virtualWater(atom.name,atom.residue))return 'X';
    const symbol=(atom.number>0 && StructureParser.elements[atom.number]) || StructureLammps.massElement(atom.mass);
    if(!symbol || symbol==='X')throw Error('Cannot resolve topology element for '+(atom.name||atom.mass));
    return symbol;
  }

  async function gro(file, atoms) {
    const fmt='gromacs';
    const source=file.openMD ? await file.openMD(fmt) : new StructureMD.MDSource(file,fmt);
    if(!file.openMD)await source.advance(1);
    source.read=async index=>StructureMD.parseGro(await source.raw(index),atoms);
    source.seriesMany=StructureTrajectory.textBatch(file,source);
    source.seriesText=text=>StructureMD.parseGro(text,atoms);
    return storeFor(source,'GRO + TOP');
  }

  // Standard big-endian XDR TRR (GMX_trn_file). Headers index coordinate
  // frames without transferring velocity/force arrays or later coordinates.
  class TrrSource {
    constructor(file, topology, sourceFormat = 'GROMACS TRR + TPR'){
      this.pbc=topology.pbc ?? null;this.file=file;this.atoms=topology.atoms;
      this.symbols=topology.symbols || topology.atoms.map(element);
      this.sourceFormat=sourceFormat;this.frames=[];this.offset=0;this.complete=false;
      this.block=null;
    }
    get count(){return this.frames.length;}
    async header(){
      const pos=this.offset;
      if(!this.block || pos+92>this.block.start+this.block.bytes.byteLength){
        const bytes=await this.file.slice(pos,Math.min(this.file.size,pos+65536)).arrayBuffer();
        this.block={start:pos,bytes};
      }
      const view=new DataView(this.block.bytes,pos-this.block.start);
      if(this.file.frozen && view.byteLength<84){this.complete=true;this.offset=this.file.size;return;}
      if(view.byteLength<84 || view.getInt32(0)!==1993 || view.getInt32(4)!==13 || view.getInt32(8)!==12 ||
         String.fromCharCode(...new Uint8Array(view.buffer,view.byteOffset+12,12))!=='GMX_trn_file')throw Error('Invalid TRR header at byte '+pos);
      const sizes=Array.from({length:10},(_,i)=>view.getInt32(24+i*4));
      const n=view.getInt32(64), step=view.getInt32(68);
      if(n!==this.symbols.length || !n)throw Error('TRR/TPR atom count mismatch: '+n+' / '+this.symbols.length);
      const [ir,e,box,vir,pres,top,sym,x,v,f]=sizes;
      const width=box?box/9:(x||v||f)/(n*3);
      if(![4,8].includes(width) || sizes.some(s=>s<0) || ir||e||top||sym ||
         [box,vir,pres].some(s=>s && s!==9*width) || [x,v,f].some(s=>s && s!==n*3*width))throw Error('Unsupported TRR block layout');
      const start=pos+76+2*width;
      this.offset=start+sizes.reduce((a,b)=>a+b,0);
      if(this.offset>this.file.size){if(this.file.frozen){this.complete=true;this.offset=this.file.size;return;}throw Error('Truncated TRR frame at step '+step);}
      this.complete=this.offset===this.file.size;
      if(x)this.frames.push({step,width,start,box,coords:start+box+vir+pres,n,velocity:v,force:f});
    }
    async advance(limit=256){
      if(this.file.trrIndex){
        const result=await this.file.trrIndex(this.offset,limit);
        if(result.nextOffset<=this.offset&&!result.eof)throw Error('Invalid TRR index progress');
        for(const frame of result.frames){
          if(frame.n!==this.symbols.length)throw Error('TRR/TPR atom count mismatch: '+frame.n+' / '+this.symbols.length);
          this.frames.push(frame);
        }
        this.offset=result.nextOffset;this.complete=result.eof;
        return;
      }
      for(let i=0;i<limit&&!this.complete;i++)await this.header();
    }
    async read(index){
      const {step,width,start,box,coords,n,velocity=0,force=0}=this.frames[index];
      // TRR stores time (ps) and lambda directly before the data blocks.
      // Read these scalars with the requested frame, including remote
      // indexes which carry only the file offsets and step numbers.
      const vectors=coords+n*3*width;
      const bytes=await this.file.slice(start-2*width,vectors+velocity+force).arrayBuffer();
      const time=width===4?new DataView(bytes).getFloat32(0):new DataView(bytes).getFloat64(0);
      const data=new DataView(bytes,2*width);
      const number=offset=>{
        const value=(width===4?data.getFloat32(offset):data.getFloat64(offset))*10;
        if(!Number.isFinite(value))throw Error('Non-finite TRR coordinate or cell');
        return value;
      };
      const lattice=Array.from({length:box/width},(_,i)=>number(i*width));
      const hasCell=lattice.some(x=>x!==0);
      if(this.pbc?.some(Boolean) && !hasCell)throw Error('Periodic TRR frame is missing its cell');
      const pbc=this.pbc || (hasCell?[true,true,true]:[false,false,false]);
      const atoms=this.atoms.map((atom,i)=>({...atom,id:i+1,elem:this.symbols[i],position:[0,1,2].map(j=>number(coords-start+(3*i+j)*width))}));
      const info={source_format:this.sourceFormat,step};
      if(Number.isFinite(time))info.time=time;
      const extra=[];
      for(const [name,size,offset,unit] of [['velocity',velocity,vectors,'nm/ps'],['forces',force,vectors+velocity,'kJ/(mol nm)']]){
        if(!size)continue;
        info[name+'_unit']=unit;
        extra.push({name,width:3,read:(a,i,k)=>{
          const p=offset-start+(3*i+k)*width;
          return width===4?data.getFloat32(p):data.getFloat64(p);
        }});
      }
      return StructureParser.serializeFrame(atoms,hasCell?[lattice.slice(0,3),lattice.slice(3,6),lattice.slice(6,9)]:null,pbc,info,extra);
    }
  }

  async function open(primary, companions) {
    const file=primary.file, bySuffix=suffix=>companions.filter(f=>f.name.toLowerCase().endsWith(suffix));
    if(/\.(?:ext)?xyz(?:\.gz)?$/i.test(file.name) && bySuffix('.cell').length){
      if(companions.length!==1)throw Error('Select one XYZ and one CP2K CELL');
      return cp2k(file,companions[0]);
    }
    if(primary.format==='gromacs' && companions.length){
      const tops=bySuffix('.top'),includes=bySuffix('.itp');
      if(tops.length!==1 || companions.length!==1+includes.length)throw Error('Select one GRO, one TOP, and its local ITP includes');
      const {atoms}=await topology(tops[0],includes);
      return gro(file,atoms.map(a=>({...a,symbol:element(a)})));
    }
    async function readBinaryTopology(label) {
      let symbols,particleMetadata,pdbTemplate,pbc=null,note=`${label} + TPR`,sourceFormat=`GROMACS ${label} + TPR`;
      if(companions.length===1&&bySuffix('.tpr').length){
        const meta=await topology(companions[0],[]);symbols=meta.atoms.map(element);pbc=meta.pbc;particleMetadata=meta.atoms;
      }else if(companions.length===1&&bySuffix('.pdb').length){
        const pdb=await StructureProtein.open(companions[0],'proteindatabank');
        try{
          if(pdb.store.count!==1)throw Error('请选择只包含一个模型的 PDB 拓扑');
          pdbTemplate=(await pdb.store.get(0)).frame;
          particleMetadata=pdbTemplate.atoms;
          symbols=particleMetadata.map(a=>a.elem);
          note=`${label} + PDB`;sourceFormat=`GROMACS ${label} + PDB`;
        }finally{pdb.store.dispose();}
      }else if(bySuffix('.gro').length===1&&companions.every(f=>/\.(gro|top|itp)$/i.test(f.name))&&bySuffix('.top').length<=1&&(!bySuffix('.itp').length||bySuffix('.top').length)){
        const companion=bySuffix('.gro')[0];
        const groSource=companion.openMD?await companion.openMD('gromacs'):new StructureMD.MDSource(companion,'gromacs');
        if(!companion.openMD)await groSource.advance(1);
        const atoms=bySuffix('.top').length?(await topology(bySuffix('.top')[0],bySuffix('.itp'))).atoms:null;
        const text=StructureMD.parseGro(await groSource.raw(0),atoms?.map(atom=>({...atom,symbol:element(atom)})));
        particleMetadata=new StructureParser.StructureDocument('preview.extxyz',text).frame(0).atoms;
        symbols=particleMetadata.map(atom=>atom.elem);
        note=atoms?`${label} + GRO + TOP`:`${label} + GRO · 元素按 GRO 原子名识别`;
        sourceFormat=atoms?`GROMACS ${label} + GRO + TOP`:`GROMACS ${label} + GRO`;
      }else throw Error(`请选择 ${label} 和对应的 TPR、GRO 或 PDB。`);
      return {symbols,particleMetadata,pdbTemplate,pbc,note,sourceFormat};
    }
    if(primary.format==='trr'){
      const topo=await readBinaryTopology('TRR');
      const source=new TrrSource(file,{atoms:topo.particleMetadata,symbols:topo.symbols,pbc:topo.pbc},topo.sourceFormat);
      while(!source.complete&&!source.count)await source.advance(1);
      if(!source.count)throw Error('No coordinate frames in TRR');
      return storeFor(source,topo.note+' · 二进制轨迹需与拓扑原子顺序一致');
    }
    if(primary.format==='xtc'){
      const topo=await readBinaryTopology('XTC');
      const source=new StructureXtc.Source(file,topo.symbols,topo.pbc,topo.particleMetadata);
      source.pdbTemplate=topo.pdbTemplate;
      await source.advance(1);
      if(!source.count)throw Error('No complete coordinate frames in XTC');
      return storeFor(source,topo.note+' · 二进制轨迹需与拓扑原子顺序一致');
    }
    return null;
  }
  return {open};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=StructurePaired;
