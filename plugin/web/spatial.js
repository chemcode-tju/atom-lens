/* Linked cells in fractional coordinates. Each visited image carries its
 * Cartesian displacement, including distinct copies of the same atom. */
(function(root) {
  'use strict';
  const geometry=typeof module!=='undefined' && module.exports?require('./geometry.js'):root.StructureGeometry;
  const identity=[[1,0,0],[0,1,0],[0,0,1]];
  const dot=(v,x,y,z)=>x*v[0]+y*v[1]+z*v[2];
  const mod=(x,n)=>x-Math.floor(x/n)*n;

  function grid(frame,cutoff,include=null,periodic=frame.pbc) {
    if(!(cutoff>0&&Number.isFinite(cutoff)))throw Error('截断半径必须为正数');
    const {atoms}=frame;
    const cell=frame.cell&&periodic?.some(Boolean)?frame.cell:identity;
    const dual=geometry.basis(cell,periodic).reciprocal;
    const step=[],bins=[],reach=[];
    // |df_i| <= cutoff * |reciprocal_i| also holds in a tilted cell.
    for(let k=0;k<3;k++){
      const width=cutoff*Math.hypot(...dual[k]);
      const n=cell!==identity&&periodic[k]?Math.max(1,Math.floor(1/width)):0;
      bins.push(n);
      step.push(n||1/width);
      reach.push(n?Math.max(1,Math.ceil(width*n-1e-12)):1);
    }
    if(reach.reduce((p,n)=>p*(2*n+1),1)>32768)throw Error('晶胞过小或过度倾斜，请减小截断半径');
    const [na,nb,nc]=bins,[ra,rb,rc]=reach,[a,b,c]=cell;
    const coord=new Float64Array(3*atoms.length),bucket=new Float64Array(coord.length);
    const heads=new Map(),next=new Int32Array(atoms.length);
    const key=(i,j,k)=>i+','+j+','+k;
    for(let i=0;i<atoms.length;i++){
      const {x,y,z}=atoms[i],p=i*3;
      coord[p]=x;coord[p+1]=y;coord[p+2]=z;
      for(let k=0;k<3;k++){
        let f=dot(dual[k],x,y,z);
        if(bins[k]){
          const shift=Math.floor(f);
          f-=shift;
          for(let j=0;j<3;j++)coord[p+j]-=shift*cell[k][j];
        }
        bucket[p+k]=Math.floor(f*step[k]);
        if(bins[k]&&bucket[p+k]===bins[k])bucket[p+k]--;
      }
      if(include&&!include(atoms[i],i))continue;
      const id=key(bucket[p],bucket[p+1],bucket[p+2]);
      next[i]=heads.get(id)??-1;
      heads.set(id,i);
    }
    const dmax=cutoff*cutoff;
    function visit(i,callback) {
      const p=3*i,ci=bucket[p],cj=bucket[p+1],ck=bucket[p+2];
      for(let u=ci-ra;u<=ci+ra;u++){
        const ii=na?mod(u,na):u,ia=na?(u-ii)/na:0;
        for(let v=cj-rb;v<=cj+rb;v++){
          const jj=nb?mod(v,nb):v,ib=nb?(v-jj)/nb:0;
          for(let w=ck-rc;w<=ck+rc;w++){
            const kk=nc?mod(w,nc):w;
            let j=heads.get(key(ii,jj,kk));
            if(j===undefined)continue;
            const ic=nc?(w-kk)/nc:0;
            const ox=ia*a[0]+ib*b[0]+ic*c[0]-coord[p];
            const oy=ia*a[1]+ib*b[1]+ic*c[1]-coord[p+1];
            const oz=ia*a[2]+ib*b[2]+ic*c[2]-coord[p+2];
            for(;j>=0;j=next[j]){
              if(j===i&&!ia&&!ib&&!ic)continue;
              const q=3*j,dx=coord[q]+ox,dy=coord[q+1]+oy,dz=coord[q+2]+oz;
              const d2=dx*dx+dy*dy+dz*dz;
              if(d2<=dmax+1e-10)callback(j,d2,dx,dy,dz);
            }
          }
        }
      }
    }
    return {visit};
  }

  // Split a slab at its mid-plane after cutting through the largest vacuum
  // gap. This works across the fractional origin and with a sheared c vector.
  function slabProjection(frame,indices,axis=2) {
    // Empty GRO boxes are non-periodic, and some XYZ files contain only
    // two lattice vectors. A nonzero slab normal is sufficient in that case.
    let dual=identity[axis];
    if(frame.cell){
      const a=frame.cell[(axis+1)%3],b=frame.cell[(axis+2)%3];
      const normal=[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
      const norm=Math.hypot(...normal);
      if(frame.pbc?.[axis])dual=geometry.basis(frame.cell,frame.pbc).reciprocal[axis];
      else if(norm>1e-10)dual=normal.map(x=>x/norm);
    }
    const periodic=frame.cell&&frame.pbc?.[axis];
    const values=Float64Array.from(indices,i=>{
      const {x,y,z}=frame.atoms[i],f=dot(dual,x,y,z);
      return periodic?mod(f,1):f;
    });
    if(periodic&&values.length){
      const sorted=values.slice().sort();
      let gap=sorted[0]+1-sorted[sorted.length-1],cut=0;
      for(let k=1;k<sorted.length;k++){
        const width=sorted[k]-sorted[k-1];
        if(width>gap){gap=width;cut=(sorted[k]+sorted[k-1])/2;}
      }
      if(cut)for(let i=0;i<values.length;i++)if(values[i]<cut)values[i]++;
    }
    let min=Infinity,max=-Infinity;
    for(const v of values){min=Math.min(min,v);max=Math.max(max,v);}
    const mid=(min+max)/2,norm=Math.hypot(...dual);
    const offsets=new Float64Array(frame.atoms.length);
    for(let k=0;k<indices.length;k++)offsets[indices[k]]=(values[k]-mid)/norm;
    return {normal:dual.map(x=>x/norm),offsets,tolerance:1e-8/norm};
  }
  function slabSides(frame,indices,axis=2) {
    const {offsets,tolerance}=slabProjection(frame,indices,axis);
    return Int8Array.from(offsets,d=>Math.abs(d)<tolerance?0:d>0?1:-1);
  }

  // Stable absolute scale. A given coordination always has the same color
  // while stepping through a trajectory, even if some bins become empty.
  const copper=[0x7f244f,0x9d2654,0xbc3154,0xd13d47,0xe25430,0xf47d2d,0xf9ac39,
    0xf1d46c,0xa3d875,0x20aba9,0x278bc4,0x5762b0,0x8793a5,0x6d7688,0x525a6a];
  const color=cn=>copper[Math.min(copper.length-1,Math.max(0,cn))];
  const cached=new WeakMap();
  function coordination(frame,{element='Cu',neighbor=element,cutoff=3.05,bulk=12,side='both',axis=2}={}) {
    if(!['top','bottom','both','all'].includes(side)||![0,1,2].includes(axis)||
       !Number.isInteger(bulk)||bulk<1)throw Error('配位参数无效');
    const key=[element,neighbor,cutoff,axis].join('|');
    let data=cached.get(frame);
    if(data?.key!==key){
      const indices=[],counts=new Int32Array(frame.atoms.length).fill(-1);
      const cells=grid(frame,cutoff,a=>!a.virtual&&(neighbor==='*'||a.elem===neighbor));
      let count=0;
      const increment=()=>count++;
      for(let i=0;i<frame.atoms.length;i++){
        if(frame.atoms[i].virtual||element!=='*'&&frame.atoms[i].elem!==element)continue;
        indices.push(i);count=0;cells.visit(i,increment);counts[i]=count;
      }
      data={key,indices,counts,sides:slabSides(frame,indices,axis)};
      cached.set(frame,data);
    }
    const {indices,counts,sides}=data,bins=new Map(),active=new Uint8Array(frame.atoms.length);
    let size=0;
    for(const i of indices){
      const n=counts[i];
      if(side!=='all'&&n>=bulk)continue;
      if((side==='top'&&sides[i]<0)||(side==='bottom'&&sides[i]>0))continue;
      if(!bins.has(n))bins.set(n,[]);
      bins.get(n).push(i);active[i]=1;size++;
    }
    return {counts,active,size,bins:new Map([...bins].sort((a,b)=>a[0]-b[0])),total:indices.length};
  }
  const api={grid,slabSides,slabProjection,coordination,color};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.StructureSpatial=api;
})(typeof window!=='undefined'?window:globalThis);
