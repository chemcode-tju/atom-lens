/* Export the active WebGL view, without interface overlays. */
const StructureSnapshot = (() => {
  const encoder=new TextEncoder();
  const concat=parts=>{const out=new Uint8Array(parts.reduce((n,p)=>n+p.length,0));let offset=0;for(const p of parts){out.set(p,offset);offset+=p.length;}return out;};
  const bytesFromURL=url=>Uint8Array.from(atob(url.split(',')[1]),c=>c.charCodeAt(0));
  function crc32(bytes){let crc=0xffffffff;for(const b of bytes){crc^=b;for(let i=0;i<8;i++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);}return (crc^0xffffffff)>>>0;}
  function pngDpi(bytes,dpi){
    const chunk=new Uint8Array(21),view=new DataView(chunk.buffer);view.setUint32(0,9);chunk.set(encoder.encode('pHYs'),4);
    view.setUint32(8,Math.round(dpi/0.0254));view.setUint32(12,Math.round(dpi/0.0254));chunk[16]=1;view.setUint32(17,crc32(chunk.slice(4,17)));
    // Canvas encoders may already include a density chunk. Keep only the new one.
    const parts=[bytes.slice(0,33),chunk];let p=33;
    while(p<bytes.length){const n=new DataView(bytes.buffer,bytes.byteOffset+p,4).getUint32(0)+12;const type=new TextDecoder().decode(bytes.slice(p+4,p+8));if(type!=='pHYs')parts.push(bytes.slice(p,p+n));p+=n;}
    return concat(parts);
  }
  function jpegDpi(bytes,dpi){
    const marker=new Uint8Array([255,224,0,16,74,70,73,70,0,1,1,1,dpi>>8,dpi&255,dpi>>8,dpi&255,0,0]);
    // Replace the existing JFIF segment rather than introducing conflicting metadata.
    if(bytes[2]===255&&bytes[3]===224&&new TextDecoder().decode(bytes.slice(6,11))==='JFIF\0')return concat([bytes.slice(0,2),marker,bytes.slice(4+(bytes[4]<<8|bytes[5]))]);
    return concat([bytes.slice(0,2),marker,bytes.slice(2)]);
  }
  function pdf(jpeg,width,height,dpi){
    const w=width*72/dpi,h=height*72/dpi;
    const commands=`q ${w} 0 0 ${h} 0 0 cm /Im0 Do Q\n`;
    const objects=[encoder.encode('<< /Type /Catalog /Pages 2 0 R >>'),encoder.encode('<< /Type /Pages /Kids [3 0 R] /Count 1 >>'),encoder.encode(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${w} ${h}] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>`),concat([encoder.encode(`<< /Type /XObject /Subtype /Image /Width ${width} /Height ${height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${jpeg.length} >>\nstream\n`),jpeg,encoder.encode('\nendstream')]),encoder.encode(`<< /Length ${encoder.encode(commands).length} >>\nstream\n${commands}endstream`)];
    const parts=[encoder.encode('%PDF-1.4\n')],offsets=[0];let size=parts[0].length;
    objects.forEach((obj,i)=>{offsets.push(size);const data=concat([encoder.encode(`${i+1} 0 obj\n`),obj,encoder.encode('\nendobj\n')]);parts.push(data);size+=data.length;});
    parts.push(encoder.encode(`xref\n0 6\n0000000000 65535 f \n${offsets.slice(1).map(n=>`${String(n).padStart(10,'0')} 00000 n \n`).join('')}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${size}\n%%EOF\n`));return concat(parts);
  }
  function cropBounds(data,width,height){
    let minX=width,minY=height,maxX=-1,maxY=-1;
    for(let y=0;y<height;y++)for(let x=0;x<width;x++)if(data[(y*width+x)*4+3]>2){minX=Math.min(minX,x);minY=Math.min(minY,y);maxX=Math.max(maxX,x);maxY=Math.max(maxY,y);}
    if(maxX<0)throw Error('当前视图没有可导出的原子或晶胞');
    return {x:minX,y:minY,width:maxX-minX+1,height:maxY-minY+1};
  }
  const hasScale=scene=>Number.isFinite(scene?.options.labData?.legend?.min);
  function scaleBar(ctx,scene,width,y,height){
    const {min,max,palette,field}=scene.options.labData.legend;
    const desc=StructureFields.describeKey(scene.frame,field);
    const label=StructureI18n.translate(desc,StructureI18n.language);
    const format=n=>String(Number(n.toPrecision(5)));
    const colors=StructureFields.ramps[palette];
    const length=Math.min(width*.78,height*7.8),left=(width-length)/2;
    const fontSize=Math.max(1,Math.floor(Math.min(height*.22,width/23)));
    ctx.font='500 '+fontSize+'px -apple-system,system-ui,sans-serif';
    ctx.textBaseline='middle';ctx.fillStyle='#192029';ctx.textAlign='center';
    ctx.fillText(label,width/2,y+height*.23,width*.94);
    const gradient=ctx.createLinearGradient(left,0,left+length,0);
    colors.forEach((c,i)=>gradient.addColorStop(i/(colors.length-1),'#'+c.toString(16).padStart(6,'0')));
    const middle=StructureFields.ramp(palette,.5);
    ctx.fillStyle=min===max?'#'+middle.toString(16).padStart(6,'0'):gradient;
    ctx.fillRect(left,y+height*.43,length,height*.12);
    ctx.fillStyle='#192029';
    for(const t of min===max?[.5]:[0,.5,1]){
      ctx.textAlign=t===0?'left':t===1?'right':'center';
      ctx.fillText(format(min+(max-min)*t),left+length*t,y+height*.76,length*.32);
    }
  }
  // ImageData expects straight alpha. The live viewer blends into a
  // premultiplied framebuffer, including semitransparent molecular surfaces.
  function straightAlpha(pixels){
    for(let i=0;i<pixels.length;i+=4){
      const alpha=pixels[i+3];
      if(!alpha||alpha===255)continue;
      for(let k=0;k<3;k++)pixels[i+k]=Math.min(255,Math.round(pixels[i+k]*255/alpha));
    }
    return pixels;
  }
  async function capture(views,{dpi,crop,transparent,format,legend=false,encodeOnly=false},scene=views.captureScene()) {
    if(legend&&!hasScale(scene.scene))throw Error('当前视图没有数值色标');
    const pixelRatio=scene.pixelRatio,scale=dpi/96;
    const width=Math.round(scene.width*scale),height=Math.round(scene.height*scale);
    const exported=views.exportPane(width/pixelRatio,height/pixelRatio,scene);
    const gl=exported.viewer.getRenderer().getContext();
    const w=gl.drawingBufferWidth,h=gl.drawingBufferHeight;
    if(!w||!h||Math.abs(w-width)>Math.ceil(pixelRatio)||Math.abs(h-height)>Math.ceil(pixelRatio))throw Error(`显卡未能创建 ${width}×${height} 的画布（实际 ${w}×${h}）`);
    const pixels=new Uint8Array(w*h*4);gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
    if(gl.getContextAttributes()?.premultipliedAlpha)straightAlpha(pixels);
    const raw=document.createElement('canvas');raw.width=w;raw.height=h;
    const ctx=raw.getContext('2d',{willReadFrequently:true}),image=ctx.createImageData(w,h);
    // WebGL readPixels is bottom-up; write explicitly top-down without browser canvas readback ambiguity.
    for(let y=0;y<h;y++)image.data.set(pixels.subarray((h-y-1)*w*4,(h-y)*w*4),y*w*4);
    ctx.putImageData(image,0,0);
    const rect=crop ? cropBounds(image.data,w,h) : {x:0,y:0,width:w,height:h};
    const band=legend?Math.ceil(Math.min(rect.width/5,rect.height*.22,60*scale)):0;
    const output=document.createElement('canvas');
    output.width=rect.width;output.height=rect.height+(crop?band:0);
    const painter=output.getContext('2d');
    if(!transparent||format!=='png'){painter.fillStyle='#fff';painter.fillRect(0,0,output.width,output.height);}
    // Preserve the aspect ratio and output dimensions of every movie frame.
    const available=output.height-band,drawWidth=rect.width*available/rect.height;
    painter.drawImage(raw,rect.x,rect.y,rect.width,rect.height,(output.width-drawWidth)/2,0,drawWidth,available);
    if(band)scaleBar(painter,scene.scene,output.width,available,band);
    let bytes,mime;
    const preview=encodeOnly?null:output.toDataURL('image/png');
    if(format==='png'){
      // A movie does not need a second base64 copy of each full-size frame.
      const encoded=encodeOnly?new Uint8Array(await (await new Promise((resolve,reject)=>
        output.toBlob(blob=>blob?resolve(blob):reject(Error('编码失败')),'image/png'))).arrayBuffer()):bytesFromURL(preview);
      bytes=pngDpi(encoded,dpi);mime='image/png';
    }
    else {const jpeg=bytesFromURL(output.toDataURL('image/jpeg',0.97));bytes=format==='pdf'?pdf(jpeg,output.width,output.height,dpi):jpegDpi(jpeg,dpi);mime=format==='pdf'?'application/pdf':'image/jpeg';}
    return {bytes,mime,width:output.width,height:output.height,preview};
  }
  return {capture,straightAlpha,cropBounds,pngDpi,jpegDpi,pdf,hasScale};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=StructureSnapshot;

/* A persistent public receiver id identifies this browser's Mac. Never store a
 * pairing code or remember an explicit one-off destination as the default. */
const SaveTargets = (() => {
  const preference='atomLens.saveMac.v2';
  const models=new Set(['Mac','Mac mini','Mac Studio','Mac Pro','MacBook','MacBook Air','MacBook Pro','iMac','iMac Pro']);
  const hex=(value,size)=>typeof value==='string'&&value.length===size&&/^[0-9a-f]+$/.test(value);
  const label=device=>device.model+' · '+device.receiver.slice(0,6).toUpperCase();
  const localPicker=host=>host.nativePicker||host.desktopPicker;
  const compatible=host=>Array.isArray(host?.receivers);
  const destinations=new Map();
  let here='',download=false;
  try{
    const saved=globalThis.window?.localStorage?.getItem(preference);
    if(hex(saved,64))here=saved;
  }catch{}

  function capabilities(host) {
    download=!!host?.downloadFile;
  }

  function devices(host){
    const list=Array.isArray(host?.receivers)?host.receivers:[];
    return list.filter(d=>d&&models.has(d.model)&&hex(d.receiver,64)&&hex(d.session,32)&&hex(d.pairHash,64));
  }

  async function pair(host,code){
    const text=code.trim().toLowerCase();
    if(!hex(text,32))throw Error('请粘贴保存助手的本机配对码');
    if(!globalThis.crypto?.subtle)throw Error('当前窗口不支持安全配对，请使用桌面版');
    const bytes=new TextEncoder().encode('atom-lens-v2:'+text);
    const digest=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes));
    const verifier=Array.from(digest,value=>value.toString(16).padStart(2,'0')).join('');
    const matches=devices(host).filter(d=>d.pairHash===verifier);
    if(matches.length!==1)throw Error('配对码不匹配，请确认本机助手已连接此服务器');
    return matches[0].receiver;
  }

  function remember(id){
    here=id;
    try{
      const storage=window.localStorage;
      if(id)storage.setItem(preference,id);else storage.removeItem(preference);
      return true;
    }catch{return false;}
  }

  function resolve(host,value){
    if(!host)return null;
    if(value==='server')return {destination:'server'};
    if(value==='local'&&localPicker(host))return {destination:'native'};
    if(!compatible(host))return null;
    const id=value==='local'?here:value;
    const matches=devices(host).filter(d=>d.receiver===id);
    if(matches.length===1){
      const device=matches[0];
      return {destination:'helper',receiver:id,session:device.session,label:label(device)};
    }
    if(value==='local'&&download&&!here)return {destination:'download'};
    return null;
  }

  function selected(prefix){
    const state=destinations.get(prefix);
    if(!state||state.busy||state.pairing)return null;
    return resolve(state.host,$(prefix+'-destination').value);
  }

  function sync(prefix){
    const state=destinations.get(prefix);
    const {host,box}=state;
    const value=$(prefix+'-destination').value,local=value==='local';
    const target=selected(prefix);
    $(prefix+'-directory-row').hidden=value!=='server';
    const outdated=!compatible(host);
    box.hidden=(local&&!!localPicker(host))||value==='server';
    const pairing=local&&!outdated&&((!here&&!download)||state.pairing);
    box.querySelector('.mac-back').hidden=!here&&!download;
    box.querySelector('.mac-pair').hidden=!pairing;
    box.querySelector('.mac-change').hidden=!local||pairing||outdated;
    box.querySelector('.mac-change').textContent=here?'更换本机':'配对保存助手';
    const hint=box.querySelector('.mac-hint');
    hint.textContent=host.receiverError||(outdated?'当前插件仍在使用旧版，请在更新后的新会话中保存到 Mac。':
      !local?(!target&&!state.busy?'目标 Mac 已离线或重新连接，请刷新并重新选择':'仅本次发送，下次仍保存到本机。'):
      pairing?'菜单栏 Atom Lens 图标 → 复制本机配对码':!target&&!state.busy?'本机助手离线，请确认连接后刷新。':'');
    hint.hidden=!hint.textContent;
    if(!pairing)box.querySelector('input').value='';
    if(prefix==='snapshot')syncSnapshotButton();
    else{
      $('animation-save').disabled=!target;
      $('animation-save').textContent=!local&&value!=='server'?'导出并发送…':'导出并保存';
    }
  }

  function options(prefix,value='local'){
    const {host}=destinations.get(prefix);
    const select=$(prefix+'-destination');
    const localDevice=devices(host).find(d=>d.receiver===here);
    const list=[new Option(localPicker(host)?'本机':localDevice?'此 Mac · '+label(localDevice):'此 Mac','local')];
    for(const device of devices(host)){
      if(device.receiver!==here||localPicker(host))list.push(new Option(label(device),device.receiver));
    }
    if(!host.nativePicker&&!host.desktopLocal&&!host.pickedFile)list.push(new Option('服务器 · '+host.host,'server'));
    if(!list.some(item=>item.value===value)){
      const missing=new Option('目标 Mac 已离线',value);
      missing.disabled=true;list.push(missing);
    }
    select.replaceChildren(...list);
    select.value=value;
    sync(prefix);
  }

  function setup(prefix,host,refresh){
    const select=$(prefix+'-destination'),dialog=$(prefix+'-dialog'),result=$(prefix+'-result');
    let box=$(prefix+'-mac-tools');
    if(!box){
      box=$('mac-target-template').content.firstElementChild.cloneNode(true);
      box.id=prefix+'-mac-tools';
      select.closest('label').after(box);
    }
    const state={host,box,pairing:false,busy:false};
    destinations.set(prefix,state);
    const input=box.querySelector('input');
    input.value='';
    const change=box.querySelector('.mac-change'),reload=box.querySelector('.mac-refresh'),link=box.querySelector('.mac-link');
    select.onchange=()=>{
      state.pairing=false;
      result.textContent='';
      sync(prefix);
    };
    change.onclick=()=>{state.pairing=true;sync(prefix);input.focus();};
    box.querySelector('.mac-back').onclick=()=>{state.pairing=false;input.value='';sync(prefix);};
    async function update(bind){
      if(state.busy)return;
      const code=bind?input.value:'';
      input.value='';
      state.busy=true;
      select.disabled=reload.disabled=change.disabled=link.disabled=true;
      sync(prefix);
      result.textContent='';
      try{
        const next=await refresh();
        const device=bind?await pair(next,code):'';
        if(destinations.get(prefix)!==state||!dialog.open)return;
        host.receivers=next.receivers;host.receiverError=next.receiverError;
        if(bind){
          const persisted=remember(device);
          result.textContent=persisted?'已配对此 Mac':'仅在当前窗口记住此 Mac';
          state.pairing=false;
        }
        options(prefix,bind?'local':select.value);
      }catch(error){if(destinations.get(prefix)===state)result.textContent=error.message;}
      finally{
        if(destinations.get(prefix)===state){
          state.busy=false;
          select.disabled=reload.disabled=change.disabled=link.disabled=false;
          sync(prefix);
        }
      }
    }
    link.onclick=()=>update(true);
    input.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();update(true);}};
    reload.onclick=()=>update(false);
    select.disabled=reload.disabled=change.disabled=link.disabled=false;
    options(prefix);
  }

  function reset(prefix){
    destinations.delete(prefix);
    const box=$(prefix+'-mac-tools');
    if(box){box.querySelector('input').value='';box.hidden=true;}
  }

  return {capabilities,setup,reset,selected,resolve,pair,remember};
})();
if(typeof module!=='undefined'&&module.exports)module.exports.SaveTargets=SaveTargets;
