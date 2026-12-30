/* Coordination changes between consecutive saved frames. Use the same cutoff
 * sphere and periodic image multiplicities as @cn. Keep only current contacts,
 * pending changes and confirmed events, never a frame-by-atom contact matrix. */
(function(root){
  'use strict';
  const node=typeof module!=='undefined'&&module.exports;
  const spatial=node?require('./spatial.js'):root.StructureSpatial;
  class Tracker {
    constructor(source,selected,idMap,{first,last,count,step},spec){
      if(!selected.length||selected.length>64)throw Error('请选中 1–64 个中心原子');
      if(count<2)throw Error('配位事件至少需要两帧');
      if(step!==1)throw Error('配位事件需要逐帧检查，请将步长设为 1');
      const {cutoff=2.5,neighbor='*',minFrames=Math.min(2,count-1),periodic}=spec;
      if(!Number.isFinite(cutoff)||cutoff<=0||cutoff>100)throw Error('截断半径无效');
      if(!Number.isSafeInteger(minFrames)||minFrames<1||minFrames>=count)
        throw Error('连续帧数必须为正整数，并小于分析区间的帧数');
      this.include=a=>!a.virtual&&(neighbor==='*'||a.elem===neighbor);
      if(!source.atoms.some(this.include))throw Error('没有匹配的邻居元素');
      this.source=source;this.idMap=idMap;
      this.centers=selected.map(i=>({i,stable:new Map(),pending:new Map(),cn:0}));
      this.resultData={kind:'coordinationEvents',first:first+1,last:last+1,samples:count,
        cutoff,neighbor,minFrames,periodic,events:[],source,selected};
      this.timed=spec.timeAxis!=='frame';
    }
    add(frame,indices,index,{time,unit}){
      const {periodic,first,cutoff}=this.resultData;
      const baseline=index===first-1;
      if(baseline)this.unit=unit;
      if(!Number.isFinite(time)||!unit||unit!==this.unit||(!baseline&&time<=this.previousTime))this.timed=false;
      this.previousTime=time;
      if(periodic&&(!frame.cell||!frame.pbc?.some(Boolean)))throw Error('缺少周期晶胞');
      if(periodic&&frame.pbc.some((on,k)=>!!on!==!!this.source.pbc?.[k]))throw Error('周期边界发生变化');
      // correspondence() already checked ID uniqueness and the selected centers.
      // Validate the neighbor pool too. An absent atom is not a dissociation.
      const source=this.source.atoms,atoms=frame.atoms;
      if(atoms.length!==source.length)throw Error('原子数量或 ID 不匹配');
      const original=j=>this.idMap?this.idMap.get(atoms[j].id):j;
      for(let j=0;j<atoms.length;j++){
        const a=source[original(j)],b=atoms[j];
        if(!a||a.elem!==b.elem||!!a.virtual!==!!b.virtual)
          throw Error('比较所需的原子在当前帧缺失或身份不匹配');
      }
      const grid=spatial.grid(frame,cutoff,this.include,periodic?frame.pbc:[]);
      for(let k=0;k<indices.length;k++){
        const center=this.centers[k],contacts=new Map();
        grid.visit(indices[k],j=>{
          const key=original(j);
          contacts.set(key,(contacts.get(key)||0)+1);
        });
        if(baseline){
          center.stable=contacts;
          for(const count of contacts.values())center.cn+=count;
        }else this.update(center,contacts,index,time);
      }
    }
    update(center,contacts,index,time){
      const {stable,pending}=center,{events,minFrames}=this.resultData;
      const gained=[],lost=[],before=center.cn;
      // Confirm each neighbor independently. An unrelated atom flickering at
      // the cutoff cannot postpone a real change. Report its onset, not the
      // later frame at which the persistence test finally succeeded.
      for(const key of pending.keys())if((contacts.get(key)||0)===(stable.get(key)||0))pending.delete(key);
      let onset;
      const observe=(key,count)=>{
        const previous=stable.get(key)||0;
        if(count===previous)return;
        let candidate=pending.get(key);
        if(!candidate||candidate.count!==count){
          candidate={index,time,count};pending.set(key,candidate);
        }
        if(index-candidate.index+1<minFrames)return;
        onset=candidate;
        pending.delete(key);
        if(count)stable.set(key,count);else stable.delete(key);
        center.cn+=count-previous;
        (count>previous?gained:lost).push({index:key,count:Math.abs(count-previous)});
      };
      for(const [key,count] of contacts)observe(key,count);
      for(const key of stable.keys())if(!contacts.has(key))observe(key,0);
      if(onset)events.push({index:onset.index,time:onset.time,center:center.i,before,after:center.cn,gained,lost});
    }
    result(){
      const result=this.resultData;
      result.timed=this.timed;
      result.timeUnit=this.timed?this.unit:'';
      result.pending=this.centers.reduce((n,c)=>n+c.pending.size,0);
      if(!this.timed)for(const event of result.events)delete event.time;
      return result;
    }
  }
  function csv(result){
    const {events,source,timed,timeUnit,minFrames,cutoff,periodic}=result;
    const quote=value=>{
      const text=String(value??'').replace(/[\r\n]/g,' ');
      return '"'+(/^\s*[=+@-]/.test(text)?"'":'')+text.replace(/"/g,'""')+'"';
    };
    const atom=i=>[i+1,quote(source.atoms[i].id),quote(source.atoms[i].elem)];
    const header=['frame',...(timed?['time_'+timeUnit]:[]),'confirmed_frame','center_index','center_id','center_element',
      'cn_before','cn_after','change','neighbor_index','neighbor_id','neighbor_element','multiplicity','cutoff_A','min_frames','pbc'];
    const lines=[header.map(quote).join(',')];
    for(const row of events){
      const prefix=[row.index+1,...(timed?[row.time]:[]),row.index+minFrames,...atom(row.center),row.before,row.after];
      for(const change of ['lost','gained'])for(const entry of row[change])
        lines.push([...prefix,change,...atom(entry.index),entry.count,cutoff,minFrames,Number(periodic)].join(','));
    }
    return lines.join('\n')+'\n';
  }
  const api={Tracker,csv};
  if(node)module.exports=api;else root.StructureCoordinationEvents=api;
})(typeof window!=='undefined'?window:globalThis);
