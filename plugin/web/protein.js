/* Macromolecular coordinates stay in the viewer. Keep residue labels, bonds
 * and secondary structure all the way from the file to the export pane. */
(function(root) {
  'use strict';
  const waters=new Set(['HOH','H2O','WAT','DOD','SOL','TIP3','TIP3P']);
  const backbone=new Set(['N','CA','C','O','OXT']);
  const sequenceColors=[0x3866c8,0x16a1b4,0x4aa56e,0xeeb441,0xd84251];
  const cartoons=new Set(['cartoon','ribbon','trace']);
  const chainColors=[0x209a9c,0xe89543,0x7165bd,0xcd5879,0x4a86cb,0x85aa42,0x955a41,0xbd77b7];
  const secondary={h:0xd85970,s:0xe1a029,c:0x7798b2};

  function unitCell(cryst) {
    if(!cryst)return null;
    const {a,b,c,alpha,beta,gamma}=cryst;
    if(![a,b,c,alpha,beta,gamma].every(n=>Number.isFinite(n)&&n>0))return null;
    if(a===1&&b===1&&c===1&&alpha===90&&beta===90&&gamma===90)return null; // PDB placeholder
    const rad=Math.PI/180,cos=x=>Math.cos(x*rad),sinG=Math.sin(gamma*rad);
    const cx=c*cos(beta),cy=c*(cos(alpha)-cos(beta)*cos(gamma))/sinG;
    const cz2=c*c-cx*cx-cy*cy;
    if(!(cz2>0&&sinG>0))return null;
    return [[a,0,0],[b*cos(gamma),b*sinG,0],[cx,cy,Math.sqrt(cz2)]];
  }

  function pdbModels(text) {
    const models=Array.from(text.matchAll(/^MODEL[ \t]+.*$/gm));
    if(models.length<2)return [text];
    const header=text.slice(0,models[0].index);
    const end=text.lastIndexOf('ENDMDL');
    const tail=end<0?'':text.slice(end+6);
    const links=tail.match(/^CONECT.*$/gm)?.join('\n')||'';
    return models.map((model,i)=>{
      const part=text.slice(model.index,models[i+1]?.index).split(/^ENDMDL/m,1)[0];
      return header+part+links+'\nENDMDL\n';
    });
  }

  // Keep a single position for each alternate site. Prefer A, otherwise
  // retain the first available conformer instead of dropping B-only sites.
  function alternateSite(sites,rows,key,alt,line) {
    if(!alt||alt==='.'||alt==='?'){rows.push(line);return;}
    if(!sites.has(key)){
      sites.set(key,rows.length);
      rows.push(line);
    }else if(alt==='A')rows[sites.get(key)]=line;
  }

  function pdbSites(text) {
    if(!/^(?:ATOM  |HETATM).{10}[^ \r\n]/m.test(text))return text;
    const rows=[],sites=new Map();
    for(const line of text.split(/\r?\n/)){
      if(!/^(?:ATOM  |HETATM)/.test(line)){rows.push(line);continue;}
      alternateSite(sites,rows,line.slice(12,16)+line.slice(21,27),line[16]?.trim(),line);
    }
    return rows.join('\n');
  }

  // 3Dmol reads all rows in one CIF block as one model. Split the Cartesian
  // atom loop first, so NMR models and alternate sites never overlap.
  function cifModels(text) {
    const match=/^loop_\s+((?:_atom_site\.\S+\s+)+)/im.exec(text);
    if(!match)throw Error('mmCIF 缺少原子坐标表');
    const fields=match[1].trim().toLowerCase().split(/\s+/).map(f=>f.slice(11));
    if(!['cartn_x','cartn_y','cartn_z','label_atom_id'].every(key=>fields.includes(key)))
      throw Error('mmCIF 原子坐标表不完整');
    const column=(auth,label)=>fields.includes(auth)?fields.indexOf(auth):fields.indexOf(label);
    const site=[column('auth_asym_id','label_asym_id'),column('auth_seq_id','label_seq_id'),
      fields.indexOf('pdbx_pdb_ins_code'),column('auth_atom_id','label_atom_id')];
    const seq=fields.indexOf('label_seq_id'),missingId=!fields.includes('id'),missingGroup=!fields.includes('group_pdb');
    const model=fields.indexOf('pdbx_pdb_model_num'),alt=fields.indexOf('label_alt_id');
    const start=match.index+match[0].length;
    const body=text.slice(start).split(/^\s*(?:#|loop_|stop_|data_|_)/im,1)[0];
    const rows=new Map(), row=[];
    // Atom-site fields can be quoted and a row can span several lines.
    for(const token of body.matchAll(/"(?:[^"]|"(?=\S))*"|'(?:[^']|'(?=\S))*'|\S+/g)){
      row.push(token[0]);
      if(row.length!==fields.length)continue;
      if(row[0]==='TER'){row.length=0;continue;}
      const key=row[model]||'1';
      if(!rows.has(key))rows.set(key,{lines:[],sites:new Map()});
      const {lines,sites}=rows.get(key);
      if(missingId)row.push(String(lines.length+1));
      if(missingGroup)row.push(['.','?'].includes(row[seq])?'HETATM':'ATOM');
      const alternate=row[alt];
      const siteKey=alternate&&alternate!=='.'&&alternate!=='?'?site.map(i=>row[i]).join(':'):null;
      alternateSite(sites,lines,siteKey,alternate,row.join(' '));
      row.length=0;
    }
    if(row.length||!rows.size)throw Error('mmCIF 原子坐标表不完整');
    const cell=text.match(/^_cell\.(?:length_[abc]|angle_alpha|angle_beta|angle_gamma)\s+\S+/gim)||[];
    if(missingId)fields.push('id');
    if(missingGroup)fields.push('group_pdb');
    const header=['data_model',...cell,'loop_',...fields.map(f=>'_atom_site.'+f)].join('\n')+'\n';
    return Array.from(rows.values(),({lines})=>header+lines.join('\n')+'\n#\n');
  }

  function decode(text,format) {
    const cif=format==='cif';
    const parsed=$3Dmol.GLModel.parseMolData(cif?text:pdbSites(text),format,{keepH:true,altLoc:'*',doAssembly:false});
    const atoms=parsed[0];
    if(!atoms?.length||atoms.some(a=>![a.x,a.y,a.z].every(Number.isFinite)))throw Error('没有可用的原子坐标');
    const chains=new Map(),residues=new Map();
    let hasWater=false,hasLigand=false,hasHydrogen=false;
    const columns=cif?Array.from(text.matchAll(/^_atom_site\.(\S+)/gm),m=>m[1]):[];
    const codeIndex=columns.indexOf('pdbx_pdb_ins_code'),idIndex=columns.indexOf('id');
    const lines=cif?text.slice(text.lastIndexOf('_atom_site.')).split('\n'):null;
    for(const [index,a] of atoms.entries()) {
      const fields=cif?lines[index+1].split(' '):null;
      a.chain=(a.chain||'').trim();
      a.resi=Number(a.resi);
      a.icode=(cif?fields[codeIndex]:a.icode)?.trim().replace(/^[.?]$/,'')||'';
      a.name=a.atom||a.elem;
      a.residue=a.resn||'';
      a.resid=Number.isFinite(a.resi)?String(a.resi)+a.icode:'';
      a.sourceId=cif?fields[idIndex]??index+1:a.serial;
      a.id=[a.chain,a.residue,a.resid,a.name].join(':');
      a.index=index;
      a.kind=waters.has(a.resn)?'water':a.hetflag?'ligand':'other';
      if(a.kind==='water')hasWater=true;
      if(a.kind==='ligand')hasLigand=true;
      if(a.elem==='H')hasHydrogen=true;
      if(a.kind!=='other'||!a.resid)continue;
      const key=[a.chain,a.resid,a.resn].join(':');
      if(!residues.has(key))residues.set(key,{atoms:[],ca:false,oxygen:false});
      const residue=residues.get(key);
      residue.atoms.push(a);
      if(a.atom==='CA'&&a.elem==='C')residue.ca=true;
      if(a.atom==='O'&&a.elem==='O')residue.oxygen=true;
    }
    for(const residue of residues.values()){
      if(!residue.ca)continue;
      const chain=residue.atoms[0].chain;
      if(!chains.has(chain))chains.set(chain,{name:chain,index:chains.size,count:0,oxygen:0});
      const group=chains.get(chain);
      for(const atom of residue.atoms){
        atom.kind='protein';
        atom.ordinal=group.count;
      }
      group.count++;
      if(residue.oxygen)group.oxygen++;
    }
    const cell=unitCell(parsed.modelData?.[0]?.cryst);
    const protein=[...chains.values()].some(c=>c.count>=2)?{chains,hasWater,hasLigand,hasHydrogen}:null;
    return {atoms,cell,pbc:[!!cell,!!cell,!!cell],protein};
  }

  async function open(file,format) {
    const cif=format==='cif';
    if(cif&&file.convert&&/_atom_site_fract_[xyz]\b/i.test(await file.slice(0,8192).text()))return null;
    const text=await file.text();
    if(cif&&!/_atom_site\.label_atom_id\b/i.test(text))return null; // conventional crystal CIF uses ASE
    const models=cif?cifModels(text):pdbModels(text);
    const source={count:models.length,complete:true,original:text,read:async index=>models[index],
      decode:part=>decode(part,cif?'cif':'pdb')};
    const store=new StructureTrajectory.FrameStore(file.name,source,{maxFrames:4});
    store.put(0,models[0]);
    return {name:file.name,store,note:cif?'mmCIF · Å':'PDB · Å'};
  }

  function colorFor(atom,chain,scheme,elementColor) {
    if(scheme==='element')return elementColor;
    if(scheme==='structure')return secondary[atom.ss]??secondary.c;
    if(scheme==='sequence'){
      const fraction=atom.ordinal/Math.max(1,chain.count-1);
      const stops=sequenceColors;
      const i=Math.min(3,Math.floor(fraction*4)),t=fraction*4-i;
      return [16,8,0].reduce((color,shift)=>{
        const a=(stops[i]>>shift)&255,b=(stops[i+1]>>shift)&255;
        return color|(Math.round(a+(b-a)*t)<<shift);
      },0);
    }
    return chainColors[chain.index%chainColors.length];
  }

  function prepare(frame,options,rules) {
    const settings=options.protein, {chains}=frame.protein, atoms=[],indices=[],palettes=new Map();
    for(const [index,atom] of frame.atoms.entries()){
      const rule=rules[index], kind=atom.kind, chain=chains.get(atom.chain);
      const filtered=settings.chain!==null&&atom.chain!==settings.chain;
      const cartoon=kind==='protein'&&cartoons.has(rule.style)&&chain.count>1;
      const trace=cartoon&&(rule.style==='trace'||chain.oxygen<2);
      const isBackbone=backbone.has(atom.name);
      if(filtered || (kind==='water'&&!settings.water) || (kind==='ligand'&&!settings.ligands) ||
        (atom.elem==='H'&&!settings.hydrogens) || (cartoon&&!settings.sidechains&&
        (trace?atom.name!=='CA':!isBackbone)))rule.visible=false;
      if(!rule.visible)continue;
      if(!palettes.has(rule.palette))palettes.set(rule.palette,StructureAppearance.palette(rule.palette,$3Dmol.elementColors));
      const elementColor=palettes.get(rule.palette)[atom.elem]??0xff1493;
      const color=kind==='protein'?colorFor(atom,chain,options.display?.overrides.get(index)?.palette?'element':settings.color,elementColor):
        kind==='ligand'&&atom.elem==='C'?0xc58939:elementColor;
      const style={},radius=StructureAppearance.radius(atom.elem)*(rule.scale??options.scale);
      if(cartoon) {
        if(trace?atom.name==='CA':isBackbone){
          style.cartoon={color,style:trace?'trace':'default',arrows:!trace,
            ribbon:rule.style==='ribbon',thickness:trace?.34:.4};
        }
        if(settings.sidechains)style.stick={radius:.12,color:isBackbone?color:elementColor};
        rule.markerRadius=trace?.38:.55;
      }else{
        const mode=cartoons.has(rule.style)?'ballstick':rule.style;
        if(mode!=='stick'||!atom.bonds.length)style.sphere={radius:radius*(mode==='sphere'?1:.45),color};
        if(mode!=='sphere')style.stick={radius:mode==='stick'?.16:.11,color};
        rule.markerRadius=style.sphere?.radius??.19;
      }
      // addAtoms remaps the source bond indices for this subset. Cartoon
      // tessellation mutates its working copy, never the frame-store atoms.
      atoms.push({...atom,style});indices.push(index);
    }
    return {atoms,indices};
  }

  const api={open,prepare,cartoons,secondary};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.StructureProtein=api;
})(typeof window!=='undefined'?window:globalThis);
