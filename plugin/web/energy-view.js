/* View state only. Plot coordinates, frame links and exported values stay in source units. */
(function(root){
  'use strict';
  const units={eV:1,meV:1e3,'μeV':1e6};
  const views=new WeakMap();
  function scale(magnitude){
    // Avoid a unit switch caused by subtracting two nearly equal floating point values.
    const size=Number(magnitude.toPrecision(5));
    return !size||size>=1?'eV':size>=.001?'meV':'μeV';
  }
  function short(value){
    return value&&Math.abs(value)<.00001?value.toExponential(2):String(Number(value.toFixed(5)));
  }
  function unitOf(label,unit){
    // Match a complete energy unit, never the numerator of a force or a density.
    const name=String(label).trim();
    const suffix=name.match(/(?:^|[\s[(])(m?eV|[µμ]eV)[)\]]?$/);
    const u=String(unit||suffix?.[1]||'').trim().replace('µ','μ');
    if(Object.prototype.hasOwnProperty.call(units,u))return u;
    // Do not assume that an unlabelled extxyz energy is in eV.
    return !u&&/^(?:(?:total|free|potential|kinetic|delta|model|bias)[ _-]?)?energy$|^TOTEN$|^能量$/i.test(name)?'':null;
  }
  class EnergyView{
    constructor(values,unit,ordered){
      this.values=values;this.unit=unit;this.ordered=ordered;
      this.min=Infinity;this.max=-Infinity;
      for(const n of values)if(Number.isFinite(n)){
        this.min=Math.min(this.min,n);this.max=Math.max(this.max,n);
      }
      // Keep a readable vertical scale even if the whole run lies inside one rounded tick.
      const span=this.max-this.min;
      this.fine=span>0&&span<.00005&&Number.isFinite(values[0]);
      this.set(this.fine?'first':'raw');
    }
    set(mode,index){
      if(mode==='pick')mode='pin';
      const value=mode==='first'?this.values[0]:mode==='min'?this.min:mode==='pin'?this.values[index]:null;
      this.mode=Number.isFinite(value)?mode:'raw';
      this.relative=this.mode!=='raw';
      this.zero=this.relative?value:0;
      this.pin=this.mode==='pin'?index:null;
      // A user can switch the readout back to original values on a very narrow trace.
      // Keep its ticks short with an explicitly labelled offset from the first sample.
      this.axisZero=this.relative?this.zero:this.fine?this.values[0]:null;
      const span=Math.max(this.max-this.axisZero,this.axisZero-this.min);
      this.axisUnit=this.axisZero!==null&&this.unit?scale(span/units[this.unit]):this.unit;
      this.factor=this.unit?units[this.axisUnit]/units[this.unit]:1;
    }
    tick(value){
      if(this.axisZero===null)return short(value);
      const delta=value-this.axisZero;
      return Math.abs(delta)<(this.max-this.min)*1e-10?'0':short(Number((delta*this.factor).toPrecision(4)));
    }
    ticks(low,high,steps){
      // Draw round intervals anchored at zero, without modifying any sample or hit coordinate.
      if(this.axisZero===null)return null;
      const interval=(high-low)*this.factor/steps;
      const power=10**Math.floor(Math.log10(interval));
      const step=power*[1,2,2.5,5,10].find(size=>size*power>=interval*.7)/this.factor;
      if(!(step>0)||!Number.isFinite(step))return null;
      const first=Math.ceil((low-this.axisZero)/step),last=Math.floor((high-this.axisZero)/step);
      return Array.from({length:last-first+1},(_,i)=>this.axisZero+(first+i)*step);
    }
    get axisLabel(){return (this.relative?'ΔE':'E − E₁')+(this.axisUnit?' ('+this.axisUnit+')':'');}
    difference(index){
      const value=this.values[index],base=this.relative?this.zero:this.ordered?this.values[index-1]:null;
      if(!Number.isFinite(base)||!Number.isFinite(value))return '';
      const delta=(value-base)/(units[this.unit]||1);
      const unit=this.unit?scale(Math.abs(delta)):'';
      const shown=Number((Math.abs(delta)*(units[unit]||1)).toPrecision(4));
      return (delta>0?'+':delta<0?'−':'')+short(shown)+(unit?' '+unit:'');
    }
    readout(node,prefix,index,tr){
      const value=this.values[index],suffix=this.unit?' '+this.unit:'';
      const raw=(Number.isFinite(value)?short(value):'—')+suffix;
      const diff=this.difference(index);
      const original=document.createElement('span');
      original.textContent=prefix+raw;
      node.replaceChildren(original);
      if(diff){
        const delta=document.createElement('strong');
        delta.className='energy-delta';
        delta.textContent='  '+(this.relative?'ΔE':tr('较前一点'))+' '+diff;
        node.append(delta);
      }
      node.title=prefix+(Number.isFinite(value)?value:'—')+suffix+
        (this.relative?' · '+tr('参考能量')+' '+this.zero+suffix:'');
    }
  }
  function get(series){
    if(!series||series.kind==='heatmap')return null;
    if(!views.has(series)){
      const unit=unitOf(series.yLabel??series.label,series.unit);
      const values=series.y??series.values;
      views.set(series,unit!==null&&values?.length>1?new EnergyView(values,unit,series.kind!=='scatter'):null);
    }
    return views.get(series);
  }
  function sync(control,view,index,tr){
    if(control.hidden!==!view)control.hidden=!view;
    if(!view)return;
    const point=control.querySelector('[value=pin]');
    const text=view.pin==null?'':tr('相对第 '+(view.pin+1)+' 点');
    if(point.textContent!==text)point.textContent=text;
    if(point.hidden!==(view.pin==null))point.hidden=view.pin==null;
    control.querySelector('[value=first]').disabled=!Number.isFinite(view.values[0]);
    control.querySelector('[value=pick]').disabled=!Number.isFinite(view.values[index])||view.pin===index;
    control.value=view.mode;
    control.title=view.relative?tr('参考能量')+' '+view.zero+(view.unit?' '+view.unit:''):tr('能量参考点');
  }
  const api={get,sync};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.StructureEnergy=api;
})(typeof window!=='undefined'?window:globalThis);
