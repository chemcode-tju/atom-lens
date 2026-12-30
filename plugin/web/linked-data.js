/* Data-only interchange. No paths, scripts, HTML or expression evaluation. */
(function(root){
  'use strict';
  const format='atom-lens.analysis/1';
  const hits=entry=>entry==null?[]:Array.isArray(entry)?entry:[entry];
  const label=value=>typeof value==='string'&&value.length<=160&&value.trim();
  const numbers=a=>Array.isArray(a)&&a.length>0&&a.every(Number.isFinite);
  const edges=a=>a.length>1&&a.every((v,i)=>!i||v>a[i-1]);
  function validate(report,currentCount){
    const current=currentCount!=null,source=report?.source,count=source?.count;
    if(report?.format!==format||!label(report.title)||!Number.isSafeInteger(count)||count<1||
       source.kind!==(current?'current':'embedded')||
       (current?currentCount!==count||report.frames!==undefined:!Array.isArray(report.frames)||report.frames.length!==count))
      throw Error('分析结果与结构来源不匹配');
    if(!Array.isArray(report.plots)||!report.plots.length)throw Error('分析结果缺少图表');
    if(report.frameLabels!=null&&(!Array.isArray(report.frameLabels)||report.frameLabels.length!==count||
       !report.frameLabels.every(label)))throw Error('分析结果与结构来源不匹配');
    if(report.warnings!=null&&(!Array.isArray(report.warnings)||!report.warnings.every(w=>typeof w==='string')))
      throw Error('无效的分析提示');
    for(const p of report.plots){
      const invalid=()=>{throw Error('请检查图表的坐标、网格与帧号');};
      if(!p||![p.title,p.xLabel,p.yLabel].every(label)||!numbers(p.x)||!numbers(p.y)||!Array.isArray(p.links))invalid();
      if(p.kind==='heatmap'){
        if(!label(p.colorLabel)||!edges(p.x)||!edges(p.y)||!numbers(p.values)||
           (p.x.length-1)*(p.y.length-1)!==p.values.length||p.links.length!==p.values.length)invalid();
      }else if(!['line','scatter'].includes(p.kind)||p.x.length!==p.y.length||p.links.length!==p.x.length)invalid();
      for(const entry of p.links){
        const refs=hits(entry);
        if(refs.some(n=>!Number.isSafeInteger(n)||n<1||n>count)||(refs.length>1&&new Set(refs).size!==refs.length))invalid();
      }
    }
    return report;
  }

  async function open(file){
    if(file.size>64*1024*1024)throw Error('分析结果文件超过 64 MiB');
    const report=validate(JSON.parse(await file.slice(0,file.size).text()));
    const frames=report.frames;
    for(const text of frames){
      if(typeof text!=='string'||new StructureParser.StructureDocument('frame.extxyz',text).count!==1)
        throw Error('每个结构记录必须恰好包含一帧');
    }
    const store=new StructureTrajectory.FrameStore('analysis.extxyz',{
      count:frames.length,complete:true,read:async index=>frames[index]
    });
    store.linked=report;
    return {name:file.name,store,note:(report.warnings||[]).join(' · ')};
  }
  // Shared by the in-viewer capture and the SSH trajectory reader.
  function record(frame,index,selected){
    const fields=Object.create(null);
    for(const [key,f] of frame.fields||[])fields[key]={width:f.width,type:f.type,data:Array.from(f.data)};
    return {number:index+1,selection:selected.map(i=>i+1),elements:frame.atoms.map(a=>a.elem),
      ids:frame.atoms.map(a=>a.id??null),positions:frame.atoms.map(a=>[a.x,a.y,a.z]),
      cell:frame.cell??null,pbc:frame.pbc||[false,false,false],info:frame.info||{},fields};
  }
  function remote(name,report,read,dispose){
    const count=report?.source?.count;
    if(!Number.isSafeInteger(count))throw Error('分析结果与结构来源不匹配');
    validate(report,count);
    const store=new StructureTrajectory.FrameStore('analysis.extxyz',{
      count,complete:true,dispose,onDemand:true,
      async read(index){
        const {text}=await read(index+1);
        if(typeof text!=='string'||new StructureParser.StructureDocument('frame.extxyz',text).count!==1)
          throw Error('每个结构记录必须恰好包含一帧');
        return text;
      }
    });
    store.linked=report;
    return {name,store,note:(report.warnings||[]).join(' · ')};
  }
  function reverse(plot){
    const lookup=new Map();
    plot.links.forEach((entry,index)=>{
      for(const number of hits(entry)){
        if(!lookup.has(number))lookup.set(number,[]);
        lookup.get(number).push(index);
      }
    });
    return lookup;
  }
  function bin(edges,value){
    if(value<edges[0]||value>edges[edges.length-1])return -1;
    let left=0,right=edges.length-1;
    while(right-left>1){
      const mid=Math.floor((left+right)/2);
      if(value<edges[mid])right=mid;else left=mid;
    }
    return left;
  }
  function gridIndex(plot,x,y){
    const col=bin(plot.x,x),row=bin(plot.y,y);
    return col<0||row<0?-1:row*(plot.x.length-1)+col;
  }
  function summary(report,number){
    return {title:report.title,totalPlots:report.plots.length,plots:report.plots.slice(0,16).map(p=>{
      const indices=[];
      let total=0;
      for(let i=0;i<p.links.length;i++)if(hits(p.links[i]).includes(number)){
        total++;
        if(indices.length<32)indices.push(i);
      }
      const cols=p.x.length-1;
      const points=indices.map(i=>p.kind==='heatmap'?{
        x:p.x.slice(i%cols,i%cols+2),y:p.y.slice(Math.floor(i/cols),Math.floor(i/cols)+2),value:p.values[i]
      }:{x:p.x[i],y:p.y[i]});
      return {title:p.title,kind:p.kind,xLabel:p.xLabel,yLabel:p.yLabel,colorLabel:p.kind==='heatmap'?p.colorLabel:undefined,
        frame:number,matched:total,points};
    }),warnings:(report.warnings||[]).slice(0,8).map(item=>item.slice(0,256))};
  }
  const api={validate,hits,open,record,remote,reverse,gridIndex,summary};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.StructureLinkedData=api;
})(typeof window!=='undefined'?window:globalThis);
