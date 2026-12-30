/* Regenerate after changing the scene lighting or material shader. Run with
 * node tests/generate_lighting_previews.cjs in the Playwright test environment.
 * One precomputed strip lets the select and its options render offline, with
 * no extra WebGL context or runtime readback in the app. */
'use strict';
const fs=require('node:fs');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium}=require('playwright');
const plugin=path.resolve(__dirname,'../plugin');
const output=path.join(plugin,'web/lighting-previews.png');

function renderPreviews(){
  const modes=Array.from(document.querySelectorAll('#lighting option'),option=>option.value);
  if(modes.join()!==Object.keys(StructureScene.lights).join())throw Error('Lighting menu and scene differ');
  const target=document.createElement('div');
  target.style.cssText='width:144px;height:144px;position:fixed;inset:0 auto auto 0';
  document.body.append(target);
  const canvas=document.createElement('canvas');
  const viewer=$3Dmol.createViewer(target,{canvas,row:0,col:0,rows:1,cols:1,orthographic:true,
    backgroundColor:'#000000',backgroundAlpha:0,antialias:true,disableFog:true,nomouse:true,manualResize:true});
  viewer.addModel('1\nneutral preview\nAg 0 0 0\n','xyz');
  viewer.setStyle({},{sphere:{radius:1,color:0xbcc5cf}});
  viewer.zoomTo();
  const side=36,strip=document.createElement('canvas'),sample=document.createElement('canvas');
  strip.height=side;strip.width=side*modes.length;
  sample.width=canvas.width;sample.height=canvas.height;
  const ctx=sample.getContext('2d',{willReadFrequently:true}),out=strip.getContext('2d');
  out.imageSmoothingQuality='high';
  for(const [i,mode] of modes.entries()){
    StructureViews.prototype.setLighting(viewer,StructureScene.lightingFor(mode));
    viewer.setBackgroundColor('#000000',0);viewer.render();
    ctx.clearRect(0,0,sample.width,sample.height);ctx.drawImage(canvas,0,0);
    const {width,height,data}=ctx.getImageData(0,0,canvas.width,canvas.height);
    let left=width,right=0,top=height,bottom=0;
    for(let y=0;y<height;y++)for(let x=0;x<width;x++){
      if(data[4*(y*width+x)+3]<32)continue;
      left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=Math.max(bottom,y);
    }
    if(left<1||top<1||right-left<12||bottom-top<12)throw Error('Empty or clipped material: '+mode);
    out.drawImage(sample,left,top,right-left+1,bottom-top+1,side*i,0,side,side);
  }
  return strip.toDataURL('image/png').split(',')[1];
}

async function generate(){
  const widget=execFileSync('python3',[],{cwd:plugin,input:'import server\nprint(server.widget_html())\n',
    env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'},encoding:'utf8',maxBuffer:8000000});
  const browser=await chromium.launch({channel:'chrome',args:['--enable-unsafe-swiftshader']});
  try{
    const page=await browser.newPage();
    await page.route('**/*',route=>route.abort());
    await page.setContent(widget);
    const png=Buffer.from(await page.evaluate(renderPreviews),'base64');
    fs.writeFileSync(output,png);
    console.log('Rendered the lighting presets in',png.length,'bytes');
  }finally{await browser.close();}
}
if(require.main===module)generate().catch(error=>{console.error(error);process.exitCode=1;});
