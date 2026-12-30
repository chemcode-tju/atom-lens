/* Inspector for reusable script results. Coordinates and frame IDs are independent. */
(function(root){
  'use strict';
  const $=id=>document.getElementById('linked-'+id);
  const {hits,reverse,gridIndex}=StructureLinkedData;
  const tr=text=>StructureI18n.translate(text,StructureI18n.language);
  function labels([low,high]){
    // Preserve the varying digits when a small signal rides on a large offset.
    // Calculate precision once per domain, never by scanning points on hover.
    const span=high-low,scale=Math.max(Math.abs(low),Math.abs(high));
    const common=span>0&&scale>span?Math.ceil(Math.log10(scale)-Math.log10(span)):0;
    const format=digits=>value=>String(Number(value.toPrecision(Math.min(16,digits))));
    return {tick:format(Math.max(4,common+2)),value:format(span===0?12:Math.max(6,common+4))};
  }
  function range(values,pad=0){
    let low=Infinity,high=-Infinity;
    for(const value of values){low=Math.min(low,value);high=Math.max(high,value);}
    if(pad===null)return [low,high];
    const gap=low===high?Math.max(.5,Math.abs(low)*.01):(high-low)*pad;
    return [low-gap,high+gap];
  }
  function axis([low,high],start,end){
    const scale=value=>start+(end-start)*(value-low)/(high-low);
    scale.at=pixel=>low+(pixel-start)/(end-start)*(high-low);
    scale.ticks=steps=>Array.from({length:steps+1},(_,i)=>{
      const value=low+(high-low)*i/steps;
      return Math.abs(value)<(high-low)*1e-12?0:value;
    });
    return scale;
  }
  function palette(t){
    const stops=[[36,47,85],[43,90,137],[38,147,158],[116,198,152],[244,226,129]];
    const i=Math.min(3,Math.floor(t*4)),f=t*4-i;
    return 'rgb('+stops[i].map((v,j)=>Math.round(v*(1-f)+stops[i+1][j]*f)).join(',')+')';
  }

  class LinkedPlots{
    constructor(app){
      this.app=app;
      this.canvas=$('canvas');
      this.back=document.createElement('canvas');
      this.clear();
      this.resize=new ResizeObserver(()=>this.draw(true));
      this.resize.observe(this.canvas);
      this.theme=new MutationObserver(()=>this.draw(true));
      this.theme.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme','data-ui-palette','data-color','style','class','lang']});
      $('plot').onchange=()=>this.choose(Number($('plot').value));
      $('energy').onchange=()=>{
        this.energy?.set($('energy').value,this.index);
        this.hover=-1;
        this.draw(true);
      };
      $('save').onclick=async()=>{
        const store=this.store;
        $('save').disabled=true;
        try{
          this.app.stop();
          const blob=await this.portable();
          if(this.store===store)await StructureDownloads.saveStructure('analysis.lens.json',blob);
        }catch(error){this.app.status(error.message,true);}
        finally{$('save').disabled=false;}
      };
      $('prev').onclick=()=>this.move(-1);
      $('next').onclick=()=>this.move(1);
      $('frame').onchange=()=>this.goto(Number($('frame').value));
      $('warning').onclick=()=>{$('warnings').hidden=!$('warnings').hidden;};
      this.canvas.onpointermove=e=>{this.hover=this.hit(e);this.overlay();};
      this.canvas.onpointerleave=()=>{this.hover=-1;this.overlay();};
      this.canvas.onclick=e=>this.activate(this.hit(e));
      this.canvas.onkeydown=e=>{
        if(e.key==='Enter' || e.key===' '){e.preventDefault();this.activate(this.hover<0?this.index:this.hover);return;}
        const width=this.grid?this.plot.x.length-1:1;
        const delta={ArrowRight:1,ArrowLeft:-1,ArrowUp:width,ArrowDown:-width}[e.key];
        if(!delta)return;
        e.stopPropagation();e.preventDefault();
        this.hover=Math.max(0,Math.min(this.plot.links.length-1,(this.hover<0?this.index:this.hover)+delta));
        this.overlay();
      };
    }
    clear(){
      this.lastPlot=this.store=null;
      this.energy=null;$('energy').hidden=true;
      this.plots=[];this.plot=null;this.reports=[];this.map=null;this.coords=null;
      this.index=this.hover=-1;this.refs=[];this.matches=[];
      $('plot').replaceChildren();$('frame').replaceChildren();
      $('warnings').textContent='';$('warnings').hidden=true;
      $('tab').hidden=true;
      document.querySelector('[data-analysis="linked"]').hidden=true;
    }
    async portable(){
      const report=this.reports[Number($('plot').value)],store=this.store;
      const limit=64*1024*1024;
      let data=report;
      if(report.source.kind==='current'){
        if(!store.complete||store.count!==report.source.count)throw Error('轨迹已切换，请重新分析');
        const frames=[],read=store.seriesReader?.(store.count-1,1)??(index=>store.get(index));
        let bytes=0;
        for(let i=0;i<store.count;i++){
          if(this.store!==store)throw Error('轨迹已切换，请重新分析');
          const record=await read(i);
          const text=store.xyz&&!store.source.decode?record.text:StructureExportFrame(record.frame,i+1);
          bytes+=text.length;
          if(bytes>limit)throw Error('分析结果文件超过 64 MiB');
          frames.push(text);
        }
        data={...report,frames,source:{kind:'embedded',count:frames.length}};
      }
      const blob=new Blob([JSON.stringify(data)],{type:'application/json'});
      if(blob.size>limit)throw Error('分析结果文件超过 64 MiB');
      return blob;
    }
    install(report,store){
      this.store=store;
      $('save').hidden=!StructureDownloads.canSave();
      const start=this.plots.length;
      const group=document.createElement('optgroup');
      group.label=report.title;
      for(const plot of report.plots){
        group.append(new Option(plot.title,String(this.plots.length)));
        this.plots.push(plot);this.reports.push(report);
      }
      $('plot').append(group);
      $('tab').hidden=false;
      document.querySelector('[data-analysis="linked"]').hidden=false;
      this.choose(start);
    }
    choose(index){
      $('plot').value=String(index);
      this.plot=this.plots[index];this.map=reverse(this.plot);
      this.energy=StructureEnergy.get(this.plot);
      this.grid=this.plot.kind==='heatmap';
      this.hover=this.index=-1;this.coords=null;
      this.store.linked=this.reports[index];
      const report=this.reports[index],warning=(report.warnings||[]).join(' · ');
      $('warning').hidden=!warning;$('warnings').textContent=warning;$('warnings').hidden=true;
      const info=report.provenance;
      $('plot').title=report.title+(typeof info?.analysis_id==='string'?' · '+info.analysis_id+' '+String(info.version??''):'');
      this.draw(true);
    }
    draw(repaint=false){
      if(!this.plot||$('panel').hidden||!this.canvas.clientWidth)return;
      const number=this.app.index+1;
      this.matches=this.map.get(number)||[];
      if(!this.matches.includes(this.index))this.index=this.matches[0]??-1;
      this.updateRefs();
      if(repaint||!this.coords)this.prepare();
      this.overlay();
    }
    updateRefs(){
      StructureEnergy.sync($('energy'),this.energy,this.index,tr);
      const refs=this.index<0?[]:hits(this.plot.links[this.index]);
      const number=this.app.index+1,pos=refs.indexOf(number),page=Math.floor(Math.max(pos,0)/250);
      const list=$('frame');
      if(this.lastIndex!==this.index||this.lastPlot!==this.plot||this.page!==page||this.empty!==!refs.length||
          this.lastLanguage!==StructureI18n.language){
        this.lastLanguage=StructureI18n.language;
        this.lastIndex=this.index;this.lastPlot=this.plot;this.page=page;this.empty=!refs.length;
        list.replaceChildren();
        if(!refs.length)list.add(new Option(tr('无命中帧'),'-1'));
        refs.slice(page*250,page*250+250).forEach((frame,i)=>{
          const label=this.store.linked?.frameLabels?.[frame-1];
          list.add(new Option((label?label+' · ':'')+tr('帧')+' '+frame+
            (refs.length>1?'  ·  '+(page*250+i+1)+' / '+refs.length:''),String(frame)));
        });
      }
      this.refs=refs;list.disabled=refs.length<2;
      list.value=String(pos<0?refs[0]??-1:number);
      $('prev').disabled=pos<=0;
      $('next').disabled=pos<0||pos===refs.length-1;
    }
    move(delta){this.goto(this.refs[this.refs.indexOf(this.app.index+1)+delta]);}
    async goto(number){
      if(!(number>0))return;
      const source=this.store,plot=this.plot;
      this.app.stop();
      try{
        await this.app.go(number-1);
        if(this.store!==source||this.plot!==plot||this.app.index+1!==number)return;
        this.draw();
      }
      catch(error){this.app.status(error.message,true);}
    }
    activate(index){
      if(index<0)return;
      this.index=index;this.hover=-1;
      this.updateRefs();this.overlay();
      if(this.refs.length)return this.goto(this.refs[0]);
    }
    hit(event){
      if(!this.coords)return -1;
      const {x,y,left,right,top,bottom}=this.coords,p=this.plot;
      const bounds=this.canvas.getBoundingClientRect(),a=event.clientX-bounds.left,b=event.clientY-bounds.top;
      if(this.grid)return gridIndex(p,x.at(a),y.at(b));
      if(a<left-6||a>right+6||b<top-6||b>bottom+6)return -1;
      let best=Infinity,index=-1;
      for(let i=0;i<p.x.length;i++){
        const dr=(a-x(p.x[i]))**2+(b-y(p.y[i]))**2;
        if(dr<best){best=dr;index=i;}
      }
      return index;
    }
    prepare(){
      const p=this.plot,w=this.canvas.clientWidth,h=this.canvas.clientHeight;
      if(!w||!h)return;
      const dpr=Math.min(devicePixelRatio||1,3);
      for(const surface of [this.canvas,this.back]){
        surface.width=Math.round(w*dpr);surface.height=Math.round(h*dpr);
        surface.getContext('2d').setTransform(dpr,0,0,dpr,0,0);
      }
      const c=this.back.getContext('2d'),style=getComputedStyle(this.canvas),ink=style.color,
        accent=style.getPropertyValue('--linked-ink').trim()||'#2a90cf';
      c.font='11px -apple-system,system-ui,sans-serif';c.fillStyle=ink;c.strokeStyle=ink;
      c.textBaseline='middle';c.textAlign='center';
      const xDomain=range(p.x),yDomain=range(p.y,this.grid?0:.07);
      const xText=labels(xDomain),yText=labels(yDomain);
      const energy=this.energy;
      if(energy)yText.tick=value=>energy.tick(value);
      const rows=h>180?4:2;
      const levels=energy?.ticks(...yDomain,rows);
      const top=10,bottom=h-35,left=Math.min(108,Math.max(52,...(levels||yDomain).map(v=>28+c.measureText(yText.tick(v)).width))),
        right=w-(this.grid?82:28),x=axis(xDomain,left,right),y=axis(yDomain,bottom,top);
      this.coords={x,y,top,bottom,left,right,w,h,dpr,ink,accent,xText,yText};
      c.globalAlpha=.75;
      c.fillText(p.xLabel,(left+right)/2,h-7,right-left);
      c.save();c.translate(8,(top+bottom)/2);c.rotate(-Math.PI/2);
      c.fillText(energy?.axisZero!=null?energy.axisLabel:p.yLabel,0,0,bottom-top+14);c.restore();
      const steps=Math.max(2,Math.min(8,Math.floor((right-left)/95)));
      const discrete=!this.grid&&p.x.length>1&&
        p.x.every((v,i)=>Number.isSafeInteger(v)&&v===p.x[0]+i);
      const columns=discrete&&p.x.length<=steps+1?p.x:x.ticks(steps);
      for(const value of columns){
        const v=discrete?Math.round(value):value;
        c.fillText(xText.tick(v),x(v),bottom+11,70);
        c.save();c.globalAlpha=.10;c.fillRect(x(v),top,1,bottom-top);c.restore();
      }
      c.textAlign='right';
      for(const v of levels||y.ticks(rows)){
        c.fillText(yText.tick(v),left-7,y(v),left-24);
        c.save();c.globalAlpha=.12;c.fillRect(left,y(v),right-left,1);c.restore();
      }
      c.globalAlpha=1;
      if(this.grid){
        const [low,high]=range(p.values,null),cols=p.x.length-1;
        for(let i=0;i<p.values.length;i++){
          const col=i%cols,row=Math.floor(i/cols),a=x(p.x[col]),b=y(p.y[row+1]);
          c.fillStyle=palette(high===low ? .5 : (p.values[i]-low)/(high-low));
          c.fillRect(a,b,x(p.x[col+1])-a+.5,y(p.y[row])-b+.5);
        }
        const gradient=c.createLinearGradient(0,bottom,0,top);
        for(let i=0;i<=4;i++)gradient.addColorStop(i/4,palette(high===low ? .5 : i/4));
        c.fillStyle=gradient;c.fillRect(right+12,top,7,bottom-top);
        const colorText=this.coords.colorText=labels([low,high]);
        c.fillStyle=ink;c.textAlign='left';c.fillText(colorText.tick(high),right+24,top+4,55);
        if(high!==low)c.fillText(colorText.tick(low),right+24,bottom-4,55);c.fillText(p.colorLabel,right+16,bottom+23,64);
      }else{
        if(energy?.axisZero!=null){
          c.save();c.fillStyle=accent;c.globalAlpha=.32;c.fillRect(left,y(energy.axisZero),right-left,1);c.restore();
        }
        c.strokeStyle=c.fillStyle=accent;c.lineWidth=1.8;c.lineJoin='round';
        if(p.kind==='line'){
          c.beginPath();
          for(let i=0;i<p.x.length;i++)c.lineTo(x(p.x[i]),y(p.y[i]));
          c.stroke();
        }
        if(p.kind==='scatter'||p.x.length<120){
          c.globalAlpha=.78;
          for(let i=0;i<p.x.length;i++){c.beginPath();c.arc(x(p.x[i]),y(p.y[i]),2.6,0,Math.PI*2);c.fill();}
        }
      }
    }
    overlay(){
      if(!this.coords)return;
      const {x,y,top,bottom,w,h,ink,accent}=this.coords,c=this.canvas.getContext('2d'),p=this.plot;
      c.clearRect(0,0,w,h);c.drawImage(this.back,0,0,w,h);
      const cols=p.x.length-1;
      const highlight=(index,main)=>{
        if(index<0)return;
        c.save();
        c.globalAlpha=main?1:.55;
        if(this.grid){
          const col=index%cols,row=Math.floor(index/cols),a=x(p.x[col]),b=y(p.y[row+1]);
          for(const outline of [true,false]){
            c.lineWidth=outline?3:1.5;c.strokeStyle=outline?'#121f38':'#fff';
            c.strokeRect(a,b,x(p.x[col+1])-a,y(p.y[row])-b);
          }
        }else{
          const a=x(p.x[index]),b=y(p.y[index]);
          if(main){
            c.strokeStyle=ink;c.globalAlpha=.38;c.setLineDash([3,3]);c.beginPath();c.moveTo(a,top);c.lineTo(a,bottom);c.stroke();
            c.setLineDash([]);c.globalAlpha=1;
          }
          c.fillStyle=accent;c.strokeStyle='#fff';c.lineWidth=1.7;
          c.beginPath();c.arc(a,b,main?5:3,0,Math.PI*2);c.fill();c.stroke();
        }
        c.restore();
      };
      for(const index of this.matches)if(index!==this.index)highlight(index,false);
      highlight(this.index,true);
      if(this.hover!==this.index)highlight(this.hover,true);
      const i=this.hover<0?this.index:this.hover;
      let readout=tr('点击图表查看对应结构');
      if(i>=0){
        const {xText,yText,colorText}=this.coords;
        if(this.energy){
          const prefix=p.xLabel+' '+xText.value(p.x[i])+'   ·   ';
          this.energy.readout($('readout'),prefix,i,tr);
          return;
        }
        if(this.grid){
          const col=i%cols,row=Math.floor(i/cols);
          readout='X '+xText.value(p.x[col])+'–'+xText.value(p.x[col+1])+'   Y '+yText.value(p.y[row])+'–'+yText.value(p.y[row+1])+
            '   ·   '+p.colorLabel+' '+colorText.value(p.values[i]);
        }else readout=p.xLabel+' '+xText.value(p.x[i])+'   ·   '+p.yLabel+' '+yText.value(p.y[i]);
        readout+='   ·   '+hits(p.links[i]).length+' '+tr('帧');
      }
      $('readout').textContent=readout;$('readout').title=readout;
    }
  }
  root.StructureLinkedPlots=LinkedPlots;
})(window);
