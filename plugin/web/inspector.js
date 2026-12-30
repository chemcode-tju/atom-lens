/* Read-only source data, separate from the transformed rendering scene. */
(function(root){
  'use strict';
  const number=value=>Number.isFinite(value)?Number(value.toFixed(6)).toString():'—';
  const textColumns=new Set(['属性','类型','类型名称','元素','原子名','残基','候选']);
  const builtInFields=new Set(['id','atom_id','identifier','type','atom_type','atomtype','charge','q','initial_charges',
    'name','atom_name','residue','resname','residue_id','resid','mass','Mass','masses']);
  const sameValues=(a,b)=>a===b||Boolean(a&&b&&a.length===b.length&&a.every((v,i)=>v===b[i]));
  const mass=atom=>Number.isFinite(atom.mass)?number(atom.mass):Number.isFinite(StructureLammps.weights[atom.elem])?number(StructureLammps.weights[atom.elem])+' *':'—';
  function cellData(frame){
    const cell=frame.cell;
    if(!cell||cell.every(v=>v.every(x=>x===0)))return null;
    const lengths=cell.map(v=>Math.hypot(...v));
    const angle=(a,b)=>{
      const denominator=lengths[a]*lengths[b];
      return denominator?Math.acos(Math.max(-1,Math.min(1,cell[a].reduce((s,v,i)=>s+v*cell[b][i],0)/denominator)))*180/Math.PI:NaN;
    };
    const [a,b,c]=cell;
    return {vectors:cell,lengths,angles:[angle(1,2),angle(0,2),angle(0,1)],origin:frame.origin||[0,0,0],
      bounds:[0,1,2].map(i=>cell.reduce((sum,v)=>sum+Math.abs(v[i]),0)),
      volume:Math.abs(a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0])),pbc:frame.pbc||[false,false,false]};
  }
  function types(atoms){
    const groups=new Map();
    for(const atom of atoms){
      const supplied=atom.type!=null&&atom.type!=='';
      // An element fallback is explicitly distinguished from a source type.
      const key=supplied?'type:'+atom.type:'element:'+atom.elem;
      if(!groups.has(key))groups.set(key,{type:supplied?String(atom.type):'—',name:atom.typeName||'',elements:new Set(),masses:new Set(),count:0});
      const group=groups.get(key);group.count++;group.elements.add(atom.elem);group.masses.add(mass(atom));
    }
    return [...groups.values()].sort((a,b)=>a.type.localeCompare(b.type,undefined,{numeric:true}));
  }
  function particles(frame,query='',selected=null){
    const needle=query.trim().toLowerCase(),indices=[];
    // A sparse selection should not require a scan of every atom. Keep the
    // table in source order even when the user chose atoms in measurement order.
    if(selected&&!needle)return [...selected].filter(i=>Number.isInteger(i)&&i>=0&&i<frame.atoms.length).sort((a,b)=>a-b);
    for(let i=0;i<frame.atoms.length;i++){
      const atom=frame.atoms[i];
      if(selected&&!selected.has(i))continue;
      if(needle&&![i+1,atom.id,atom.sourceId,atom.type,atom.typeName,atom.elem,atom.name,atom.residue,atom.resid,atom.chain].some(v=>v!=null&&String(v).toLowerCase().includes(needle)))continue;
      indices.push(i);
    }
    return indices;
  }
  class Panel {
    constructor(onResize,onSelect){
      this.$=id=>document.getElementById(id);this.onResize=onResize;this.onSelect=onSelect;
      this.tab='particles';this.page=0;this.limit=50;this.lastPaint=0;this.timer=null;
      this.$('inspector-toggle').onclick=()=>this.open(this.$('structure-inspector').hidden);
      this.$('inspector-close').onclick=()=>this.open(false);
      const expand=this.$('inspector-expand'),columns=this.$('inspector-columns');
      expand.onclick=()=>{
        const expanded=this.$('structure-inspector').classList.toggle('is-expanded');
        expand.setAttribute('aria-pressed',String(expanded));
        expand.title=expanded?'还原面板':'展开面板';
        expand.setAttribute('aria-label',expand.title);
        expand.querySelector('use').setAttribute('href',expanded?'#i-shrink':'#i-expand');
        this.onResize();
      };
      columns.onclick=()=>{
        this.allColumns=!this.allColumns;
        columns.setAttribute('aria-pressed',String(this.allColumns));
        this.draw();
        this.$('inspector-content').scrollLeft=0;
      };
      this.tabs=[...document.querySelectorAll('[data-inspector-tab]')];
      // Resize and tab changes may hide the active label. Do not recenter
      // on every frame or interrupt intentional horizontal scrolling.
      const tablist=this.tabs[0].parentElement;
      const edges=()=>{
        tablist.toggleAttribute('data-left',tablist.scrollLeft>1);
        tablist.toggleAttribute('data-right',tablist.scrollLeft+tablist.clientWidth<tablist.scrollWidth-1);
      };
      tablist.addEventListener('scroll',edges,{passive:true});
      const layout=new ResizeObserver(()=>{this.revealTab();edges();});
      // Language and file type also change which labels fit, even if the
      // inspector's outer width is the same.
      for(const item of [tablist,...this.tabs])layout.observe(item);
      for(const button of this.tabs){
        button.onclick=()=>{this.tab=button.dataset.inspectorTab;this.page=0;this.draw();};
        button.onkeydown=event=>{
          if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
          event.preventDefault();const visible=this.tabs.filter(t=>!t.hidden);
          const target=event.key==='Home'?0:event.key==='End'?visible.length-1:(visible.indexOf(button)+(event.key==='ArrowRight'?1:visible.length-1))%visible.length;
          visible[target].click();visible[target].focus();
        };
      }
      for(const id of ['particle-filter','inspector-selected','cell-mode','type-filter','ion-filter'])this.$(id).addEventListener('input',()=>{this.page=0;this.draw();});
      this.$('inspector-previous').onclick=()=>{this.page--;this.draw();};
      this.$('inspector-next').onclick=()=>{this.page++;this.draw();};
    }
    revealTab(){
      const tab=this.$(this.tab+'-tab'),list=tab?.parentElement;
      if(!list||tab.hidden||list.scrollWidth<=list.clientWidth)return;
      const bounds=list.getBoundingClientRect(),item=tab.getBoundingClientRect();
      if(item.left<bounds.left+9)list.scrollLeft+=item.left-bounds.left-9;
      else if(item.right>bounds.right-9)list.scrollLeft+=item.right-bounds.right+9;
    }
    open(visible){
      this.$('structure-inspector').hidden=!visible;
      const trigger=this.$('inspector-toggle');
      for(const id of ['inspector-toggle','compact-inspector'])this.$(id).setAttribute('aria-expanded',String(visible));
      if(visible)this.draw();else {
        clearTimeout(this.timer);this.timer=null;
        (trigger.getClientRects().length?trigger:this.$('more-tools')).focus();
      }
      this.onResize();
    }
    clear(){
      this.analysis?.clear();this.$('ion-filter').value='all';this.$('type-filter').value='';
      this.$('particle-filter').value='';this.$('inspector-selected').checked=false;this.page=0;
      this.frame=null;this.ions=null;this.$('ions-tab').hidden=true;
      if(this.tab==='ions')this.tab='particles';
      clearTimeout(this.timer);this.timer=null;this.rendered=null;
      this.$('inspector-content').replaceChildren();
    }
    update(frame,index,selection,force=false,ions=this.ions){
      if(Boolean(this.ions)!==Boolean(ions))force=true;
      this.ions=ions;this.$('ions-tab').hidden=!ions;
      if(!ions&&this.tab==='ions'){this.tab='particles';this.page=0;}
      if(this.rendered&&(this.frame!==frame||this.index!==index))this.rendered.current=false;
      this.frame=frame;this.index=index;this.selection=selection;
      if(this.$('structure-inspector').hidden)return;
      // At most four table refreshes per second, with a trailing refresh when
      // playback stops. Never construct a DOM row for every particle.
      if(force||this.tab==='linked'||performance.now()-this.lastPaint>=250){clearTimeout(this.timer);this.timer=null;this.draw();}
      else if(!this.timer)this.timer=setTimeout(()=>{this.timer=null;this.draw();},250);
    }
    buildTable(headings,rows,indices){
      const table=document.createElement('table'),head=document.createElement('thead'),body=document.createElement('tbody'),header=document.createElement('tr');
      table.dataset.tab=this.tab;
      const view={tab:this.tab,headings,indices,rows:[],cells:[]};
      const groupStarts=new Set(this.tab==='particles'?['X（Å）','质量（u）']:this.tab==='ions'?['X（Å）']:[]);
      const customStart=this.tab==='particles'&&this.allColumns?headings.indexOf('电荷（e）')+1:Infinity;
      for(const [index,text] of headings.entries()){
        const th=document.createElement('th');th.textContent=text;th.scope='col';
        if(index>=customStart)th.dataset.noI18n='';
        if(textColumns.has(text))th.dataset.text='';
        if(groupStarts.has(text))th.dataset.groupStart='';
        if(text.length>15)th.title=text;
        header.append(th);
      }
      head.append(header);
      for(const [rowIndex,row] of rows.entries()){
        const tr=document.createElement('tr'),cells=[];
        for(const column of row.keys()){
          const td=document.createElement('td');td.dataset.noI18n='';
          if(textColumns.has(headings[column]))td.dataset.text='';
          if(headings[column]==='元素')td.dataset.element='';
          if(groupStarts.has(headings[column]))td.dataset.groupStart='';
          if(indices&&column===0){
            const index=indices[rowIndex],button=document.createElement('button');
            const locate=this.tab==='ions';
            delete td.dataset.noI18n;
            button.title=locate?'定位到当前原子':'选择原子';
            button.onclick=()=>{if(locate||view.current)this.onSelect(index,locate,view.index);else this.draw();};
            td.append(button);cells.push(button);
          }
          else {
            if(this.tab==='cell'&&column===0)delete td.dataset.noI18n;
            cells.push(td);
          }
          tr.append(td);
        }
        body.append(tr);view.cells.push(cells);
      }
      table.append(head,body);
      this.$('inspector-content').replaceChildren(table);
      this.rendered=view;
    }
    updateTable(headings,rows,indices){
      // Preserve keyboard focus and scroll offsets while the same atoms are
      // visible. A new selection/filter or a changed extxyz schema may reorder rows.
      const last=this.rendered;
      if(!last||last.tab!==this.tab||last.rows.length!==rows.length||
         !sameValues(last.headings,headings)||!sameValues(last.indices,indices)){
        this.buildTable(headings,rows,indices);
      }
      const view=this.rendered,selected=indices&&new Set(this.selection);
      view.current=true;view.index=this.index;
      rows.forEach((row,i)=>{
        row.forEach((value,j)=>{
          if(view.rows[i]&&view.rows[i][j]===value)return;
          const cell=view.cells[i][j],text=String(value??'—');
          cell.textContent=text;cell.toggleAttribute('data-missing',text==='—');
          if(text.length>18)cell.title=text;
          else if(view.rows[i]?.[j]?.length>18)cell.removeAttribute('title');
        });
        if(indices){
          const button=view.cells[i][0],pressed=String(selected.has(indices[i]));
          if(button.getAttribute('aria-pressed')!==pressed)button.setAttribute('aria-pressed',pressed);
        }
      });
      view.rows=rows;
    }
    draw(){
      if(!this.frame||this.$('structure-inspector').hidden)return;
      this.lastPaint=performance.now();
      const isCell=this.tab==='cell',isParticles=this.tab==='particles';
      if(this.lastTab!==this.tab){
        this.lastTab=this.tab;
        for(const id of ['inspector-content','analysis-content'])this.$(id).scrollTo(0,0);
      }
      for(const button of this.tabs){
        const active=button.dataset.inspectorTab===this.tab;
        if(button.getAttribute('aria-selected')!==String(active)){
          button.setAttribute('aria-selected',String(active));button.tabIndex=active?0:-1;
          if(active)this.revealTab();
        }
      }
      const content=this.$('inspector-content');content.setAttribute('aria-labelledby',this.tab+'-tab');
      this.$('particle-filter').hidden=!isParticles;this.$('inspector-selected').parentElement.hidden=!isParticles;
      this.$('inspector-columns').hidden=!isParticles;
      this.$('cell-mode').hidden=!isCell;
      this.$('cell-volume').hidden=!isCell;
      this.$('inspector-count').hidden=isCell;
      this.$('type-filter').hidden=this.tab!=='types';
      this.$('ion-filter').hidden=this.tab!=='ions';
      const frameLabel=this.frame.modelNumber==null?`第 ${this.index+1} 帧`:`模型 ${this.frame.modelNumber}`;
      if(this.frameLabel!==frameLabel)this.$('inspector-frame').textContent=this.frameLabel=frameLabel;
      if(this.analysis?.draw(this.tab))return;
      let headings,rows,indices=null;
      if(isCell){
        const cell=cellData(this.frame);headings=['属性','X / a','Y / b','Z / c'];rows=[];
        const volume=this.$('cell-volume');volume.hidden=!cell;
        if(cell){
          volume.lastElementChild.textContent=number(cell.volume)+' Å³';
          rows=this.$('cell-mode').value==='parameters'?
            [['长度（Å）',...cell.lengths.map(number)],['角度 α / β / γ（°）',...cell.angles.map(number)]]:
            cell.vectors.map((v,i)=>[['a（Å）','b（Å）','c（Å）'][i],...v.map(number)]);
          rows.push(['原点（Å）',...cell.origin.map(number)],['包围盒（Å）',...cell.bounds.map(number)],['周期边界',...cell.pbc.map(v=>v?'✓':'—')]);
        }
      }else if(this.tab==='ions'){
        headings=['定位','候选','氧序号','氢序号','δ (O)','X（Å）','Y（Å）','Z（Å）'];
        const {sites}=this.ions,origin=this.frame.origin||[0,0,0];
        const kind=this.$('ion-filter').value;
        const entries=kind==='all'?this.ions.entries:this.ions.entries.filter(row=>row.kind===kind);
        this.page=Math.max(0,Math.min(this.page,Math.ceil(entries.length/this.limit)-1));
        const visible=entries.slice(this.page*this.limit,(this.page+1)*this.limit);
        const ids=list=>list.map(i=>i+1).join(', ');
        rows=visible.map(({index,kind,oxygens,hydrogens})=>{
          const atom=this.frame.atoms[index];
          return [index+1,StructureWaterIons.symbols[kind],ids(oxygens),ids(hydrogens),
            oxygens.map(i=>sites.get(i).delta.toFixed(3)).join(', '),
            ...[atom.x,atom.y,atom.z].map((v,j)=>number(v+origin[j]))];
        });
        this.paint(headings,rows,visible.map(item=>item.index),entries.length);return;
      }else if(this.tab==='types'){
        headings=['类型','类型名称','元素','数量','质量（u）','显示半径（Å）'];
        const query=this.$('type-filter').value.trim().toLowerCase();
        const groups=types(this.frame.atoms);
        rows=groups
          .filter(group=>!query||[group.type,group.name,...group.elements].some(v=>v.toLowerCase().includes(query)))
          .map(group=>[group.type,group.name||'—',[...group.elements].join(' / '),group.count,[...group.masses].join(' / '),[...group.elements].map(elem=>number(StructureAppearance.radius(elem))).join(' / ')]);
        // A plain XYZ file has elements but no separate type IDs or names.
        for(const column of [1,0]){
          if(groups.some(group=>column?group.name:group.type!=='—'))continue;
          headings.splice(column,1);for(const row of rows)row.splice(column,1);
        }
      }else{
        const atomList=this.frame.atoms,origin=this.frame.origin||[0,0,0];
        const query=this.$('particle-filter').value.trim();
        const selected=this.$('inspector-selected').checked?new Set(this.selection):null;
        // During ordinary playback, only index the displayed page, even in
        // trajectories with hundreds of thousands of atoms per frame.
        if(query||selected)indices=particles(this.frame,query,selected);
        const total=indices?.length??atomList.length;
        headings=['序号','ID','类型','元素','X（Å）','Y（Å）','Z（Å）'];
        if(this.allColumns)headings.push('质量（u）');
        if(this.allColumns||this.frame.protein)headings.push('原子名','残基');
        if(this.allColumns)headings.push('电荷（e）');
        this.page=Math.max(0,Math.min(this.page,Math.ceil(total/this.limit)-1));
        const start=this.page*this.limit;
        const visible=indices?indices.slice(start,start+this.limit):
          Array.from({length:Math.min(this.limit,total-start)},(_,i)=>start+i);
        const values=visible.map(i=>{
          const a=atomList[i],row=[i+1,a.sourceId??a.id??'—',a.type??'—',a.elem,...[a.x,a.y,a.z].map((v,j)=>number(v+origin[j]))];
          if(this.allColumns)row.push(mass(a));
          if(this.allColumns||this.frame.protein)row.push(a.name||'—',a.residue?`${a.chain?a.chain+' · ':''}${a.residue} ${a.resid??''}`:'—');
          if(this.allColumns)row.push(number(a.charge));
          return row;
        });
        // Render only this page of auxiliary columns. Keep vector components
        // together so a tensor does not add dozens of separate table columns.
        const fields=this.allColumns?this.frame.fields?.values():null;
        for(const {name,width,type,data} of fields||[]){
          if(width===1&&builtInFields.has(name))continue;
          const unit=this.frame.info[name+'_unit']||this.frame.info[name+'_units'];
          headings.push(name+(unit?' ('+unit+')':''));
          for(const [row,i] of visible.entries()){
            const parts=[];
            for(let k=0;k<width;k++){
              const v=data[i*width+k];
              parts.push(type==='S'?v:Number.isFinite(v)&&v!==0&&Math.abs(v)<1e-6?v.toExponential(4):number(v));
            }
            values[row].push(parts.join('  '));
          }
        }
        const cn=this.analysis?.coordination.current();
        if(cn){
          headings.splice(4,0,'CN');
          values.forEach((row,i)=>{const n=cn.counts[visible[i]];row.splice(4,0,n>=0?n:'—');});
        }
        this.paint(headings,values,visible,total);return;
      }
      this.page=Math.max(0,Math.min(this.page,Math.ceil(rows.length/this.limit)-1));
      this.paint(headings,rows.slice(this.page*this.limit,(this.page+1)*this.limit),indices,rows.length);
    }
    paint(headings,rows,indices,total){
      const content=this.$('inspector-content');
      if(rows.length)this.updateTable(headings,rows,indices);
      else {
        this.rendered=null;
        const message={cell:'当前帧没有晶胞信息。',types:'没有匹配的类型',ions:'没有匹配的离子',
          particles:this.$('inspector-selected').checked&&!this.selection?.length?'未选中粒子':'没有匹配的粒子'}[this.tab];
        if(content.firstElementChild?.dataset.message!==message){
          const empty=document.createElement('div');empty.className='inspector-empty';
          empty.dataset.message=message;empty.textContent=message;empty.setAttribute('role','status');
          content.replaceChildren(empty);
        }
      }
      const count=total?`${this.page*this.limit+1}–${Math.min(total,(this.page+1)*this.limit)} / ${total}`:'0';
      const counter=this.$('inspector-count');
      if(counter.textContent!==count)counter.textContent=counter.title=count;
      for(const id of ['inspector-previous','inspector-next'])this.$(id).hidden=this.tab==='cell'||total<=this.limit;
      this.$('inspector-previous').disabled=this.page===0;this.$('inspector-next').disabled=(this.page+1)*this.limit>=total;
      content.setAttribute('aria-description',this.tab==='particles'?'原始坐标（Å），不包含 Wrap 或质心校正。质量 * 表示元素参考值。':'');
    }
  }
  const api={Panel,cellData,types,particles};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.StructureInspector=api;
})(typeof window!=='undefined'?window:globalThis);
