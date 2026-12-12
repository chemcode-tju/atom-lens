/* Indexed marching tetrahedra. Use the same face diagonal on adjacent
 * cells, repeat plane zero on the far boundary, retain the true cell tilt. */
(function(root){
  'use strict';
  const tets=[[0,1,3,7],[0,3,2,7],[0,2,6,7],[0,6,4,7],[0,4,5,7],[0,5,1,7]];
  const cache=new WeakMap();
  const colors={positive:0xf1a230,negative:0x288cce};
  const point=()=>({x:0,y:0,z:0});
  function lattice(block,step){
    return block.size.map((n,i)=>{
      const positions=[];
      for(let j=0;j<n;j+=step)positions.push({index:j,f:j*block.steps[i]/block.shape[i]});
      positions.push({index:0,f:1});return positions;
    });
  }
  function build(block,cell,level,sign,step,limit){
    const values=block.values,[nx,ny]=block.size;
    const [xs,ys,zs]=lattice(block,step);
    const gridCount=xs.length*ys.length*zs.length;
    const parts=[],edges=new Map(),corners=Array.from({length:8},point);
    let triangles=0,vertexArr=[],faceArr=[],normalArr=[];
    function flush(){
      if(!faceArr.length)return;
      for(const v of normalArr){
        const l=Math.hypot(v.x,v.y,v.z)||1;v.x/=l;v.y/=l;v.z/=l;
      }
      parts.push({vertexArr,faceArr,normalArr});edges.clear();
      vertexArr=[];faceArr=[];normalArr=[];
    }
    function edge(p,q){
      // Share intersections on tetrahedral diagonals and across cubes.
      const a=corners[p],b=corners[q];
      const key=Math.min(a.id,b.id)*gridCount+Math.max(a.id,b.id);
      const known=edges.get(key);
      if(known!==undefined)return known;
      const t=(level-a.v)/(b.v-a.v);
      const id=vertexArr.length;
      vertexArr.push({x:a.x+(b.x-a.x)*t,y:a.y+(b.y-a.y)*t,z:a.z+(b.z-a.z)*t});
      normalArr.push(point());edges.set(key,id);
      return id;
    }
    function triangle(i,j,k,inside,outside){
      const a=vertexArr[i],b=vertexArr[j],c=vertexArr[k];
      const ux=b.x-a.x,uy=b.y-a.y,uz=b.z-a.z,vx=c.x-a.x,vy=c.y-a.y,vz=c.z-a.z;
      let x=uy*vz-uz*vy,y=uz*vx-ux*vz,z=ux*vy-uy*vx;
      if(x*x+y*y+z*z<1e-26)return;
      if(x*(outside.x-inside.x)+y*(outside.y-inside.y)+z*(outside.z-inside.z)<0){
        x=-x;y=-y;z=-z;faceArr.push(k,j,i);
      }else faceArr.push(i,j,k);
      for(const h of [i,j,k]){
        const n=normalArr[h];n.x+=x;n.y+=y;n.z+=z;
      }
      triangles++;
    }
    const high=[],low=[];
    for(let k=0;k<zs.length-1;k++)for(let j=0;j<ys.length-1;j++)for(let i=0;i<xs.length-1;i++){
      let mask=0;
      for(let p=0;p<8;p++){
        const x=xs[i+(p&1)].index,y=ys[j+((p>>1)&1)].index,z=zs[k+(p>>2)].index;
        const v=values[x+nx*(y+ny*z)];
        corners[p].v=v;
        if(sign*(v-level)>0)mask|=1<<p;
      }
      if(!mask||mask===255)continue;
      for(let p=0;p<8;p++){
        const x=i+(p&1),y=j+((p>>1)&1),z=k+(p>>2);
        const u=xs[x].f,v=ys[y].f,w=zs[z].f,a=corners[p];
        a.id=x+xs.length*(y+ys.length*z);
        a.x=cell[0][0]*u+cell[1][0]*v+cell[2][0]*w;
        a.y=cell[0][1]*u+cell[1][1]*v+cell[2][1]*w;
        a.z=cell[0][2]*u+cell[1][2]*v+cell[2][2]*w;
      }
      for(const tet of tets){
        high.length=0;low.length=0;
        for(const p of tet)((mask>>p)&1?high:low).push(p);
        if(!high.length||!low.length)continue;
        const inside=corners[high[0]],outside=corners[low[0]];
        if(high.length===2){
          const [p,q]=high,[r,s]=low;
          const a=edge(p,r),b=edge(q,r),c=edge(q,s),d=edge(p,s);
          triangle(a,b,c,inside,outside);triangle(a,c,d,inside,outside);
        }else{
          const p=high.length===1?high[0]:low[0],[q,r,s]=high.length===1?low:high;
          triangle(edge(p,q),edge(p,r),edge(p,s),inside,outside);
        }
      }
      if(vertexArr.length>30000)flush();
      if(triangles>limit)return null;
    }
    flush();return {parts,triangles,step,sign,level};
  }
  function meshes(block,cell,{level,both=false,quality='auto'}){
    if(!Number.isFinite(level))throw Error('等值面数值无效');
    const key=[level,both,quality,...cell.flat()].join('/');
    const previous=cache.get(block);
    if(previous?.key===key)return previous.result;
    const levels=both&&level!==0?[Math.abs(level),-Math.abs(level)]:[level];
    const limit=quality==='fine'?460000:185000;
    let step=1;
    const cells=()=>block.size.reduce((count,n)=>count*Math.ceil(n/step),1);
    while(cells()>(quality==='fine'?6000000:1200000))step++;
    let result;
    do{
      result=levels.map(v=>{
        const sign=v<0?-1:1;
        if(v<=block.min||v>=block.max)return {parts:[],triangles:0,step,sign,level:v};
        return build(block,cell,v,sign,step,limit);
      });
      if(result.every(Boolean))break;
      step++;
    }while(true);
    cache.set(block,{key,result});
    return result;
  }
  function draw(viewer,frame,options){
    if(!frame.volume||!options?.visible)return;
    const block=frame.volume.blocks[options.channel];
    for(const group of meshes(block,frame.cell,options)){
      const color=group.sign<0?options.negative??colors.negative:options.positive??colors.positive;
      for(const part of group.parts){
        viewer.addCustom({...part,color,opacity:options.opacity,clickable:false});
      }
    }
  }
  const api={meshes,draw,colors};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.StructureIsoSurface=api;
})(typeof window!=='undefined'?window:globalThis);
