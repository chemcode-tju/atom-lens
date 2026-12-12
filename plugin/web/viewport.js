"use strict";
const viewQuaternions = {
  xy:[0,0,0,1], bottom:[0,1,0,0],
  xz:[-Math.SQRT1_2,0,0,Math.SQRT1_2], back:[0,Math.SQRT1_2,Math.SQRT1_2,0],
  yz:[-0.5,0.5,0.5,0.5], right:[-0.5,-0.5,-0.5,0.5],
  perspective:[-Math.SQRT1_2,0,0,Math.SQRT1_2],
};
const axisViews={KeyX:["right","yz"],KeyY:["back","xz"],KeyZ:["xy","bottom"]};
function axisShortcut(event) {
  // Option can produce a different character on macOS; code identifies the key.
  if(event.defaultPrevented||event.isComposing||event.repeat||event.metaKey||event.ctrlKey||event.shiftKey)return;
  if(event.target?.isContentEditable||event.target?.closest?.("input,textarea,select,dialog,[role=textbox],[role=listbox]"))return;
  return axisViews[event.code]?.[event.altKey?1:0];
}
function projectToView([a,b,c], [x,y,z,w]) {
  // Match the renderer's model matrix (3Dmol Vector3.applyQuaternion uses its inverse).
  return [(1-2*(y*y+z*z))*a + 2*(x*y-z*w)*b + 2*(x*z+y*w)*c,
    2*(x*y+z*w)*a + (1-2*(x*x+z*z))*b + 2*(y*z-x*w)*c,
    2*(x*z-y*w)*a + 2*(y*z+x*w)*b + (1-2*(x*x+y*y))*c];
}
function labelScreenScale(diameter, fontSize, textWidth) {
  // No minimum: distant tiny atoms must not be buried under oversized IDs.
  if(!Number.isFinite(diameter)||diameter<=0)return 0;
  return Math.min(1,0.85*diameter/Math.max(fontSize,textWidth));
}
function cameraView(viewer) {
  const view=viewer.getView(), offset=viewer.rotationGroup?.position;
  // The renderer's getView returns eight values. setView also accepts the
  // screen-plane translation as the ninth and tenth values.
  if(offset)view.push(offset.x,offset.y);
  return view;
}
class StructureViews {
  constructor(container, onAtom, onBox, comparison = false) {
    this.container = container;
    this.dark = container.ownerDocument?.documentElement.dataset.theme === "dark";
    this.onAtom = onAtom; this.onBox = onBox;
    this.panes = [];
    this.active = 1;
    this.layout = "single";
    this.previousLayout = "quad";
    this.mode = "rotate";
    this.comparison = comparison;
    ["xy", "xz", "yz", "perspective"].forEach((preset, index) => this.createPane(preset, index));
    this.setLayout("single");
  }
  createPane(preset, index) {
    const element = document.createElement("section");
    element.className = "viewport";
    element.tabIndex = -1;
    element.innerHTML = '<button class="view-title" type="button"></button><div class="view-canvas"></div><div class="pointer-layer"></div><div class="selection-rectangle shortcut-rectangle" hidden></div><svg class="axis-gizmo" viewBox="0 0 78 78" aria-label="坐标轴"></svg>';
    this.container.append(element);
    const canvas = element.querySelector(".view-canvas");
    let renderer;
    const createRenderer = () => {
      // Only the on-screen backdrop follows CSS. Switching themes should neither
      // rebuild a large atom model nor change the background of exported images.
      const viewer = $3Dmol.createViewer(canvas, {canvas: document.createElement("canvas"), row:0, col:0, rows:1, cols:1, backgroundColor: "#000000", backgroundAlpha:0, antialias: true, orthographic: true, disableFog: true, manualResize: true});
      viewer.setViewChangeCallback(() => { this.drawAxes(pane); this.drawSelection(pane); });
      return viewer;
    };
    const pane = {element, canvas, preset, ready: false, get viewer() {
      return renderer ??= createRenderer();
    }};
    this.panes.push(pane);
    element.querySelector(".view-title").textContent = this.title(preset);
    element.querySelector(".view-title").onclick = () => this.activate(index);
    element.querySelector(".view-title").ondblclick = () => { this.activate(index); this.toggleExpand(); };
    element.addEventListener("pointerdown", event => {
      if(!event.target.closest("button"))element.focus({preventScroll:true});
      this.commitResize(pane); this.activate(index);
    }, true);
    element.addEventListener("mousedown", () => this.activate(index), true);
    // Own resize scheduling; the pinned renderer's automatic listeners are
    // disabled with manualResize. resize() already paints the existing scene.
    new ResizeObserver(() => this.scheduleResize(pane)).observe(canvas);
    this.bindSelection(pane);
    let rightPointer=null;
    element.addEventListener('contextmenu',event=>event.preventDefault());
    element.addEventListener('mousedown',event=>{if(event.button===2){event.preventDefault();event.stopImmediatePropagation();}},true);
    element.addEventListener('pointerdown',event=>{
      if(event.button!==2||event.target.closest('button'))return;
      rightPointer={id:event.pointerId,x:event.clientX,y:event.clientY,dragged:false};
      element.setPointerCapture(event.pointerId);event.preventDefault();event.stopImmediatePropagation();
    },true);
    element.addEventListener('pointermove',event=>{
      if(!rightPointer||event.pointerId!==rightPointer.id)return;
      const dx=event.clientX-rightPointer.x,dy=event.clientY-rightPointer.y;
      if(!rightPointer.dragged&&Math.hypot(dx,dy)<=4)return;
      rightPointer.dragged=true;
      this.pan(pane,dx,dy);
      rightPointer.x=event.clientX;rightPointer.y=event.clientY;event.stopImmediatePropagation();
    },true);
    for(const name of ['pointerup','pointercancel','lostpointercapture'])element.addEventListener(name,event=>{
      if(rightPointer?.id===event.pointerId){rightPointer=null;event.stopImmediatePropagation();}
    },true);
    const layer = element.querySelector(".pointer-layer");
    let pointer = null;
    layer.onpointerdown = event => {
      if (event.button !== 0) return;
      pointer = {id: event.pointerId, x: event.clientX, y: event.clientY, startX:event.clientX, startY:event.clientY,mode:this.mode,dragged:false};
      layer.setPointerCapture(event.pointerId); event.preventDefault();
    };
    layer.onpointermove = event => {
      if (!pointer || pointer.id !== event.pointerId) return;
      const dx = event.clientX - pointer.x, dy = event.clientY - pointer.y;
      if(Math.hypot(event.clientX-pointer.startX,event.clientY-pointer.startY)>4)pointer.dragged=true;
      if(!pointer.dragged)return;
      if (pointer.mode === "pan") this.pan(pane,dx,dy);
      else pane.viewer.zoom(Math.exp(-dy * 0.012));
      pointer.x = event.clientX; pointer.y = event.clientY;
    };
    layer.onpointerup=layer.onpointercancel=layer.onlostpointercapture=()=>{pointer=null;};
    layer.addEventListener("wheel", event => { event.preventDefault(); pane.viewer.zoom(Math.exp(-event.deltaY * 0.001)); }, {passive: false});
  }
  scheduleResize(pane) {
    const width=pane.canvas.clientWidth,height=pane.canvas.clientHeight;
    const size=`${width}:${height}:${globalThis.devicePixelRatio||1}`;
    if(pane.element.hidden||width<=0||height<=0)return;
    if(!pane.resizeTimer&&pane.lastSize===size)return;
    // Keep an opaque copy over the WebGL surface while the host changes its
    // compositor backing layer. Only resize the GPU buffer after dragging stops.
    if(!pane.resizeCover&&pane.ready){
      const source=pane.canvas.querySelector('canvas');
      if(source?.width&&source?.height){
        const cover=document.createElement('canvas');cover.className='resize-cover';
        cover.width=source.width;cover.height=source.height;
        cover.style.width=pane.viewer.WIDTH+'px';cover.style.height=pane.viewer.HEIGHT+'px';
        try{cover.getContext('2d').drawImage(source,0,0);pane.element.append(cover);pane.resizeCover=cover;}catch{}
      }
    }
    clearTimeout(pane.resizeTimer);
    cancelAnimationFrame(pane.resizeReveal);
    pane.resizeTimer=setTimeout(()=>this.commitResize(pane),140);
  }
  commitResize(pane) {
    if(!pane.resizeTimer)return;
    clearTimeout(pane.resizeTimer);pane.resizeTimer=null;
    cancelAnimationFrame(pane.resizeReveal);
    const width=pane.canvas.clientWidth,height=pane.canvas.clientHeight;
    if(!pane.element.hidden&&width>0&&height>0){
      const size=`${width}:${height}:${globalThis.devicePixelRatio||1}`;
      this.resizePane(pane,width,height,size);
    }
    // Let the new WebGL frame reach the compositor before uncovering it.
    pane.resizeReveal=requestAnimationFrame(()=>{
      pane.resizeReveal=requestAnimationFrame(()=>{
        if(!pane.resizeTimer){pane.resizeCover?.remove();pane.resizeCover=null;}
      });
    });
  }
  resizeToLayout() {
    for(const pane of this.panes){
      clearTimeout(pane.resizeTimer);pane.resizeTimer=null;
      cancelAnimationFrame(pane.resizeReveal);
      const width=pane.canvas.clientWidth,height=pane.canvas.clientHeight;
      if(!pane.element.hidden&&width>0&&height>0){
        this.resizePane(pane,width,height,`${width}:${height}:${globalThis.devicePixelRatio||1}`);
      }
      // A footer toggle can also interrupt an unfinished width resize. Do not
      // leave its stale, white-backed snapshot over the freshly painted scene.
      pane.resizeCover?.remove();pane.resizeCover=null;
    }
  }
  setComparison(comparison) {
    if(this.comparison===comparison)return;
    this.comparison=comparison;
    for(const pane of this.panes)pane.lastSize=null;
    this.resizeToLayout();
  }
  resizePane(pane,width,height,size) {
    if(pane.lastSize===size)return;
    if(pane.projectionSize){
      // Keep the same camera, scaling its framing to fit a smaller comparison pane.
      const perspective=pane.preset==='perspective';
      const widthRatio=width/pane.projectionSize.width,heightRatio=height/pane.projectionSize.height;
      const scale=this.comparison?Math.min(1,widthRatio,heightRatio):1;
      const ratio=(perspective?heightRatio:widthRatio)/scale;
      const halfAngle=perspective?10:20;
      const angle=Math.atan(Math.tan(halfAngle*Math.PI/180)*ratio)*180/Math.PI;
      pane.viewer.setCameraParameters({fov:perspective?2*angle:angle});
    }
    pane.viewer.resize();
    pane.lastSize=size;
    if(pane.pendingFit)this.fit(pane);
  }
  bindSelection(pane) {
    const {element,canvas}=pane;
    const rectangle=element.querySelector('.shortcut-rectangle');
    let gesture=null;
    const stop=event=>{event.preventDefault();event.stopImmediatePropagation();};
    const finish=()=>{rectangle.hidden=true;gesture=null;};
    // Capture before either 3Dmol or the active navigation overlay handles input.
    element.addEventListener('pointerdown',event=>{
      if(event.button!==0||(!event.shiftKey&&this.mode!=='select')||event.target.closest('button'))return;
      gesture={id:event.pointerId,x:event.clientX,y:event.clientY,dragged:false};
      element.setPointerCapture(event.pointerId);stop(event);
    },true);
    element.addEventListener('pointermove',event=>{
      if(!gesture||gesture.id!==event.pointerId)return;
      if(Math.hypot(event.clientX-gesture.x,event.clientY-gesture.y)>4)gesture.dragged=true;
      if(gesture.dragged){
        const rect=canvas.getBoundingClientRect();rectangle.hidden=false;
        rectangle.style.cssText=`left:${Math.min(gesture.x,event.clientX)-rect.left}px;top:${Math.min(gesture.y,event.clientY)-rect.top}px;width:${Math.abs(event.clientX-gesture.x)}px;height:${Math.abs(event.clientY-gesture.y)}px`;
      }
      stop(event);
    },true);
    element.addEventListener('pointerup',event=>{
      if(!gesture||gesture.id!==event.pointerId)return;
      stop(event);
      const current=gesture;finish();
      const viewer=pane.viewer;
      if(current.dragged){
        const atoms=this.latest?.[0].atoms||[];
        const points=this.visibleIndices.map(index=>({...viewer.modelToScreen(atoms[index]),index}));
        this.onBox(StructureSelection.inRectangle(points,{x:current.x+scrollX,y:current.y+scrollY},{x:event.clientX+scrollX,y:event.clientY+scrollY}));
      }else{
        const rect=canvas.getBoundingClientRect();
        if(!rect.width||!rect.height)return;
        const hits=viewer.targetedObjects(2*(event.clientX-rect.left)/rect.width-1,1-2*(event.clientY-rect.top)/rect.height,{});
        if(hits.length){const index=this.visibleIndices[hits[0].clickable.index];if(index!==undefined)this.onAtom(index,true);}
      }
    },true);
    for(const name of ['pointercancel','lostpointercapture'])element.addEventListener(name,event=>{
      if(gesture?.id===event.pointerId)finish();
    },true);
    for(const name of ['mousedown','mouseup','click'])element.addEventListener(name,event=>{
      if((gesture||event.shiftKey||this.mode==='select')&&!event.target.closest('button'))stop(event);
    },true);
  }
  title(preset) { return document.querySelector(`#orientation option[value="${preset}"]`).label; }
  activate(index) {
    this.active = index;
    this.panes.forEach((pane, i) => pane.element.classList.toggle("active", i === index));
    const orientation = document.getElementById("orientation");
    orientation.value = this.panes[index].preset;
    const shortcut = orientation.selectedOptions[0]?.dataset.shortcut;
    const badge = document.getElementById("orientation-key");
    badge.textContent = shortcut || "";
    badge.hidden = !shortcut;
  }
  setLayout(layout) {
    this.layout = layout;
    this.container.dataset.layout = layout;
    const visible = layout === "single" ? [this.active] : layout === "dual" ? [0, 1] : [0, 1, 2, 3];
    if (!visible.includes(this.active)) this.activate(1);
    this.panes.forEach((pane, index) => { pane.element.hidden = !visible.includes(index); });
    this.activate(this.active);
    this.panes.forEach(pane=>{
      if(pane.element.hidden)return;
      const width=pane.canvas.clientWidth,height=pane.canvas.clientHeight;
      if(width&&height)this.resizePane(pane,width,height,`${width}:${height}:${globalThis.devicePixelRatio||1}`);
    });
    if (this.scene) this.renderScene(this.scene,this.latest[2],false);
    document.getElementById("layout").value = layout;
    const single = layout === "single";
    document.getElementById("expand").querySelector("use").setAttribute("href", "#i-" + (single ? (this.previousLayout==="dual"?"split":"quad") : "expand"));
  }
  toggleExpand() {
    if (this.layout === "single") this.setLayout(this.previousLayout);
    else { this.previousLayout = this.layout; this.setLayout("single"); }
  }
  setMode(mode) {
    this.mode = mode;
    const icon=document.getElementById(mode).querySelector('use');
    document.getElementById('active-mode').setAttribute('href',icon.getAttribute('href'));
    this.container.dataset.mode = mode;
    document.querySelectorAll("[data-mode-button]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.modeButton === mode)));
  }
  orient(pane, preset) {
    pane.preset = preset;
    const q = viewQuaternions[preset];
    const view = pane.viewer.getView();
    view.splice(4, 4, ...q);
    pane.viewer.setView(view);
    pane.viewer.setProjection(preset === "perspective" ? "perspective" : "orthographic");
    if (preset === "perspective") { pane.viewer.rotate(18, "x"); pane.viewer.rotate(-25, "y"); }
    pane.element.querySelector(".view-title").textContent = this.title(preset);
    this.fit(pane);
  }
  setOrientation(preset) { this.orient(this.panes[this.active], preset); this.activate(this.active); }
  pan(pane,dx,dy) {
    const viewer=pane.viewer, view=cameraView(viewer);
    const center={x:-view[0],y:-view[1],z:-view[2]}, screen=viewer.modelToScreen(center);
    const unitsPerPixel=viewer.screenToModelDistance({x:screen.x+1,y:screen.y},center);
    // Move the projected structure while keeping its world-space rotation center.
    view[8]+=dx*unitsPerPixel;view[9]-=dy*unitsPerPixel;
    viewer.setView(view);
  }
  fit(pane = this.panes[this.active]) {
    if (!pane.ready || pane.element.hidden || !this.bounds) return;
    const width=pane.canvas.clientWidth,height=pane.canvas.clientHeight;
    if(!width||!height){pane.pendingFit=true;return;}
    pane.pendingFit=false;
    pane.projectionSize={width,height};
    pane.viewer.setCameraParameters({fov:20});
    this.resizePane(pane,width,height,`${width}:${height}:${globalThis.devicePixelRatio||1}`);
    const {min, max} = this.bounds;
    const center = this.follow ? [this.follow.x,this.follow.y,this.follow.z] : min.map((n, i) => (n + max[i]) / 2);
    const view = pane.viewer.getView();
    const projected = Array.from({length:8}, (_,mask) => projectToView(min.map((n,i) => ((mask>>i)&1 ? max[i] : n) - center[i]), view.slice(4,8)));
    const halfX = Math.max(...projected.map(v => Math.abs(v[0]))), halfY = Math.max(...projected.map(v => Math.abs(v[1]))), halfZ = Math.max(...projected.map(v => Math.abs(v[2])));
    const aspect = pane.canvas.clientWidth / Math.max(1, pane.canvas.clientHeight);
    const distance = pane.preset === "perspective" ? Math.max(halfY, halfX/aspect)/Math.tan(Math.PI/18) + halfZ : Math.max(halfX, halfY*aspect)/Math.tan(Math.PI/9);
    view.splice(0, 4, ...center.map(n => -n), 150 - Math.max(5, distance)*1.15);
    view[8]=0;view[9]=0;
    pane.viewer.setSlab(-Math.hypot(...max.map((n,i) => n-min[i]))*2, Math.hypot(...max.map((n,i) => n-min[i]))*2);
    pane.viewer.setView(view); pane.viewer.render();
  }
  drawAxes(pane) {
    const q = pane.viewer.getView().slice(4, 8), [x, y, z, w] = q;
    const axes = [[1-2*(y*y+z*z), 2*(x*y+z*w)], [2*(x*y-z*w), 1-2*(x*x+z*z)], [2*(x*z+y*w), 2*(y*z-x*w)]];
    pane.element.querySelector(".axis-gizmo").innerHTML = axes.map(([dx, dy], index) => {
      const endX = 31 + 26*dx, endY = 46 - 26*dy, color = ["#db3434", "#259942", "#4964e9"][index];
      return `<line x1="31" y1="46" x2="${endX}" y2="${endY}" stroke="${color}" stroke-width="1.5"/><text x="${endX+3}" y="${endY-3}" fill="${color}">${["x", "y", "z"][index]}</text>`;
    }).join("");
  }
  drawSelection(pane) {
    if(pane.drawingSelection)return;
    const viewer=pane.viewer,view=cameraView(viewer),key=JSON.stringify([view,pane.preset,pane.canvas.clientWidth,pane.canvas.clientHeight]);
    // Context recovery recreates label materials and resets sprite scales even
    // when the camera is unchanged. Reapply position/scale in that case.
    const labelMaterial=pane.atomLabels?.[0]?.label.sprite.material;
    if(pane.markerView===key&&pane.labelMaterial===labelMaterial)return;
    pane.labelMaterial=labelMaterial;
    if(!pane.markers?.length&&!pane.atomLabels?.length){pane.markerView=key;return;}
    pane.drawingSelection=true;
    try {
      for(const shape of [...(pane.markerShapes||[])].reverse())viewer.removeShape(shape);
      pane.markerShapes=[];
      const inverse=new $3Dmol.Matrix4().getInverse(viewer.modelGroup.matrixWorld);
      const camera=viewer.camera.position.clone().applyMatrix4(inverse);
      const q=view.slice(4,8),[x,y,z,w]=q;
      const forward=[inverse.elements[8],inverse.elements[9],inverse.elements[10]];
      for(const {label,atom,radius,sampling,fontSize,textWidth} of pane.atomLabels||[]) {
        const delta=pane.preset==='perspective'?[camera.x-atom.x,camera.y-atom.y,camera.z-atom.z]:forward;
        const norm=Math.hypot(...delta),offset=radius*1.01;
        label.sprite.position.set(atom.x+delta[0]/norm*offset,atom.y+delta[1]/norm*offset,atom.z+delta[2]/norm*offset);
        const origin=viewer.modelToScreen(atom);
        const unitsPerPixel=viewer.screenToModelDistance({x:origin.x+1,y:origin.y},atom);
        const factor=labelScreenScale(2*radius/unitsPerPixel,fontSize,textWidth)/sampling;
        label.sprite.scale.set(factor,factor,1);
      }
      // Two depth-tested bands keep the selected edge visible on dark atoms and white space.
      // Batch each material separately and use a single, simpler band for large box selections.
      const bands=[{color:StructureSelection.selectionColor,inner:0,outer:1}];
      if(pane.markers?.length<=32)bands.push({color:0x103e43,inner:1,outer:1.4});
      const flush=band=>{
        if(band.mesh?.vertexArr.length)pane.markerShapes.push(viewer.addCustom(band.mesh));
        band.mesh={vertexArr:[],normalArr:[],faceArr:[],color:band.color,opacity:1};
      };
      for(const {atom,radius} of pane.markers||[]) {
        const delta=[camera.x-atom.x,camera.y-atom.y,camera.z-atom.z];
        const distance=pane.preset==='perspective'?Math.hypot(...delta):Infinity;
        const normal=Number.isFinite(distance)?delta:forward;
        const origin=viewer.modelToScreen(atom);
        const pixel=viewer.screenToModelDistance({x:origin.x+1,y:origin.y},atom);
        const width=Math.min(radius*.23,pixel*2.2);
        const segments=radius<16*pixel?24:48;
        for(const band of bands){
          if(!band.mesh||band.mesh.vertexArr.length>32000)flush(band);
          const mesh=StructureSelection.outlineRing(atom,radius,normal,width*band.outer,distance,segments,width*band.inner);
          const offset=band.mesh.vertexArr.length;
          band.mesh.vertexArr.push(...mesh.vertexArr);band.mesh.normalArr.push(...mesh.normalArr);
          for(const index of mesh.faceArr)band.mesh.faceArr.push(index+offset);
        }
      }
      bands.forEach(flush);
      pane.markerView=key;viewer.render();
    } finally {pane.drawingSelection=false;}
  }
  updateSelection(selected) {
    if(!this.latest)return;
    this.latest[2]=selected;
    const [frame,options]=this.latest;
    for(const pane of this.panes) {
      if(pane.element.hidden)continue;
      for(const shape of [...(pane.markerShapes||[]),...(pane.measureShapes||[])].sort((a,b)=>b.shapePosition-a.shapePosition))pane.viewer.removeShape(shape);
      pane.markerShapes=[];pane.measureShapes=[];pane.markers=[];pane.markerView=null;
      this.prepareSelection(pane,frame,options,selected);
      pane.viewer.render();
    }
  }
  prepareSelection(pane,frame,options,selected) {
    const visible=i=>this.rules[i]&&this.rules[i].visible!==false;
    pane.markers=selected.filter(visible).map(i=>{
      const atom=frame.atoms[i],rule=this.rules[i];
      return {atom,radius:rule.markerRadius??(rule.style==='stick'?.19:StructureAppearance.radius(atom.elem)*(rule.scale??options.scale)*(rule.style==='ballstick'?.45:1))};
    });
    pane.measureShapes=[];
    if(selected.length>=2&&selected.length<=4)for(let j=1;j<selected.length;j++) {
      if(visible(selected[j-1])&&visible(selected[j]))pane.measureShapes.push(pane.viewer.addLine({start:frame.atoms[selected[j-1]],end:frame.atoms[selected[j]],color:'#087d79',linewidth:2}));
    }
  }
  get cellColor() { return this.dark ? "#c6cbd2" : "#333333"; }
  setDark(dark) {
    if (this.dark === dark) return;
    this.dark = dark;
    for (const pane of this.panes) {
      if (pane.element.hidden || !pane.cellLines?.length) continue;
      for (const line of pane.cellLines) line.updateStyle({color:this.cellColor});
      pane.viewer.render();
    }
  }
  setLighting(viewer, profile = StructureScene.lights.studio) {
    const renderer = viewer.getRenderer();
    renderer.atomLight = profile.material;
    viewer.scene?.__lights?.[0]?.position.set(...profile.direction).normalize();
    const ao = profile.occlusion && !renderer.isWebGL1();
    viewer.setViewStyle(ao ? {style:"ambientOcclusion", strength:profile.occlusion} : {style:""});
  }
  changeLighting(light) {
    if (!this.scene) return;
    const lighting=StructureScene.lightingFor(light);
    const options=Object.freeze({...this.scene.options,light,lighting});
    this.scene=Object.freeze({...this.scene,options});
    this.latest[1]=options;
    // Only the light uniforms and the optional AO pass change. Reuse atom buffers and camera.
    for (const pane of this.panes) {
      if (pane.element.hidden || !pane.ready) continue;
      this.setLighting(pane.viewer,lighting);
      pane.viewer.render();
    }
  }
  captureScene() {
    const pane=this.panes[this.active];
    this.commitResize(pane);
    return Object.freeze({scene:this.scene,preset:pane.preset,fov:pane.viewer.fov,view:cameraView(pane.viewer),
      width:pane.canvas.clientWidth,height:pane.canvas.clientHeight,
      pixelRatio:pane.canvas.querySelector('canvas').width/pane.canvas.clientWidth});
  }
  renderScene(scene,selected=[],reset=false) {
    this.scene=scene;
    this.render(scene.frame,scene.options,selected,reset);
  }
  exportPane(width, height, capture=this.captureScene()) {
    if (!this.exportView) {
      const element=document.createElement('div');
      element.setAttribute('aria-hidden','true');
      element.style.cssText='position:fixed;left:-20000px;top:0;pointer-events:none';
      element.innerHTML='<div class="view-title"></div><svg class="axis-gizmo"></svg><div class="export-canvas"></div>';
      document.body.append(element);
      const canvas=element.querySelector('.export-canvas');
      canvas.style.width=width+'px';canvas.style.height=height+'px';
      const viewer=$3Dmol.createViewer(canvas,{canvas:document.createElement('canvas'),row:0,col:0,rows:1,cols:1,backgroundColor:'#ffffff',backgroundAlpha:0,antialias:true,orthographic:true,disableFog:true,nomouse:true,manualResize:true});
      const pane={element,canvas,viewer,preset:'xz',ready:false};
      const exporter=Object.create(StructureViews.prototype);
      Object.assign(exporter,{panes:[pane],onAtom:()=>{},active:0});
      this.exportView={pane,exporter};
    }
    const {pane,exporter}=this.exportView;
    pane.canvas.style.width=width+'px';pane.canvas.style.height=height+'px';pane.element.style.width=width+'px';pane.element.style.height=height+'px';
    pane.viewer.resize();pane.preset=capture.preset;
    exporter.renderScene({...capture.scene,options:{...capture.scene.options,labelScale:width/capture.width}},[],false);
    pane.viewer.setProjection(pane.preset==='perspective'?'perspective':'orthographic');
    pane.viewer.setCameraParameters({fov:capture.fov});
    pane.viewer.setView(capture.view.slice());
    pane.viewer.setBackgroundColor('#ffffff',0);pane.viewer.render();
    exporter.drawSelection(pane);
    return pane;
  }
  // All visible panes use the same model data. Keep camera and renderer state per pane.
  prepareModel(frame,options,rules) {
    const groups=new Map(),palettes=new Map(),lines=[];
    let assignBonds=false;
    this.visibleIndices=[];
    for(let index=0;index<rules.length;index++){
      const rule=rules[index];
      if(!rule.visible)continue;
      const {elem,x,y,z}=frame.atoms[index];
      const highlight=options.ions?.marks.get(index);
      const key=rule.style+'|'+rule.palette+'|'+rule.scale+'|'+elem+'|'+(highlight??'');
      let group=groups.get(key);
      if(!group){
        if(!palettes.has(rule.palette))palettes.set(rule.palette,StructureAppearance.palette(rule.palette,$3Dmol.elementColors));
        const color=highlight??palettes.get(rule.palette)[elem]??0xff1493;
        const radius=StructureAppearance.radius(elem)*(rule.scale??options.scale);
        const style=rule.style==='sphere'?{sphere:{radius,color}}:rule.style==='stick'?{stick:{radius:.16,color}}:{sphere:{radius:radius*.45,color},stick:{radius:.10,color}};
        group={style,members:new Set()};
        if(highlight && elem==='O')style.sphere={radius:rule.markerRadius,color};
        groups.set(key,group);
        if(rule.style!=='sphere')assignBonds=true;
      }
      group.members.add(lines.length);
      this.visibleIndices.push(index);
      lines.push(`${elem} ${x} ${y} ${z}`);
    }
    return {xyz:`${lines.length}\n\n${lines.join("\n")}\n`,groups,assignBonds};
  }
  render(frame, options, selected, reset) {
    this.latest = [frame, options, selected];
    this.follow = options.follow || null;
    const rules=frame.atoms.map((atom,index)=>options.display?.resolve(atom,index,options)||{...options,visible:true});
    if(options.ions)rules.forEach((rule,i)=>{
      if(!options.ions.marks.has(i)){
        if(options.water.only)rules[i]={...rule,visible:false};
      }else if(frame.atoms[i].elem==='O'){
        const markerRadius=StructureAppearance.radius('O')*(rule.scale??options.scale)*(rule.style==='sphere'?1.12:.65);
        rules[i]={...rule,markerRadius};
      }
    });
    this.rules=rules;
    const protein=frame.protein&&options.protein?StructureProtein.prepare(frame,options,rules):null;
    const modelData=protein||this.prepareModel(frame,options,rules);
    if(protein)this.visibleIndices=protein.indices;
    const hydrogenBonds = options.hbonds ? StructureGeometry.hydrogenBonds(frame).filter(b=>
      rules[b.donor]?.visible&&rules[b.hydrogen]?.visible&&rules[b.acceptor]?.visible) : [];

    const vertices = options.cell && frame.cell ? Array.from({length:8}, (_,mask) => Object.fromEntries(["x","y","z"].map((axis,j) => [axis, frame.cell.reduce((sum,v,k) => sum + ((mask>>k)&1)*v[j], 0)]))) : [];
    this.bounds = {min:[Infinity,Infinity,Infinity], max:[-Infinity,-Infinity,-Infinity]};
    const includePoint=(atom,scale)=>{
      const radius=atom.elem?StructureAppearance.radius(atom.elem)*scale:0;
      ["x","y","z"].forEach((axis,i) => { this.bounds.min[i] = Math.min(this.bounds.min[i], atom[axis]-radius); this.bounds.max[i] = Math.max(this.bounds.max[i], atom[axis]+radius); });
    };
    for(const index of this.visibleIndices)includePoint(frame.atoms[index],rules[index].scale??options.scale);
    vertices.forEach(includePoint);
    if(!Number.isFinite(this.bounds.min[0]))this.bounds={min:[-1,-1,-1],max:[1,1,1]};
    for (const pane of this.panes) {
      if (pane.element.hidden) { pane.stale = true; continue; }
      const viewer = pane.viewer, previous = viewer.getView();
      const initialize = !pane.ready;
      const wrapped = Boolean(options.wrap);
      const wrapChanged = !initialize && pane.wrapped !== wrapped;
      this.setLighting(viewer, options.lighting);
      pane.drawingSelection=true;
      pane.markers=[];pane.markerShapes=[];pane.markerView=null;
      viewer.removeAllModels(); viewer.removeAllShapes(); viewer.removeAllLabels();
      if(this.visibleIndices.length) {
        if(protein) {
          const model=viewer.addModel();
          model.addAtoms(protein.atoms);
          model.setClickable({},true,atom=>this.onAtom(this.visibleIndices[atom.index]));
        } else {
          const {xyz,groups,assignBonds}=modelData;
          const model = viewer.addModel(xyz, "xyz", {assignBonds});
          model.selectedAtoms({}).forEach((atom,index)=>{atom.index=index;});
          viewer.setStyle({},{});
          // 3Dmol checks index arrays linearly for every atom. Set membership
          // keeps each style pass linear, including for large water boxes.
          for(const {style,members} of groups.values()){
            viewer.setStyle({predicate:atom=>members.has(atom.index)},style);
          }
          model.setClickable({},true,atom=>this.onAtom(this.visibleIndices[atom.index]));
        }
      }
      pane.cellLines = [];
      if (options.cell && frame.cell) {
        for (let mask=0; mask<8; mask++) for (let k=0; k<3; k++) if (!(mask & (1<<k))) {
          pane.cellLines.push(viewer.addLine({start:vertices[mask], end:vertices[mask | (1<<k)], color:this.cellColor, linewidth:1}));
        }
      }
      for (const bond of hydrogenBonds) {
        const length = Math.hypot(...bond.end.map((x,i)=>x-bond.start[i]));
        const steps = Math.max(2, Math.ceil(length / 0.16));
        for(let i=0;i<steps;i+=2) {
          const p=t=>Object.fromEntries(["x","y","z"].map((axis,j)=>[axis,bond.start[j]+(bond.end[j]-bond.start[j])*t/steps]));
          viewer.addCylinder({start:p(i),end:p(Math.min(i+1,steps)),radius:0.035,color:0x3699ae,fromCap:1,toCap:1});
        }
      }
      pane.atomLabels=[];
      this.visibleIndices.forEach(i=>{
        if(!rules[i].labels)return;
        const atom=frame.atoms[i],rule=rules[i];
        const radius=rule.markerRadius??(rule.style==='stick'?.19:StructureAppearance.radius(atom.elem)*(rule.scale??options.scale)*(rule.style==='ballstick'?.45:1));
        // Rasterize above device resolution, then shrink the sprite to keep
        // the same screen size. A 13px texture was enlarged on Retina screens.
        const sampling=Math.max(3,Math.ceil(globalThis.devicePixelRatio||1));
        const fontSize=14*(options.labelScale||1);
        const label=viewer.addLabel(String(i+1),{position:atom,font:'Arial',fontSize:Math.round(fontSize*sampling),bold:true,fontColor:'#000000',fontOpacity:1,borderThickness:0,padding:4*sampling,showBackground:false,inFront:false,alignment:'center'},undefined,true);
        label.sprite.scale.set(1/sampling,1/sampling,1);
        pane.atomLabels.push({atom,radius,label,sampling,fontSize,textWidth:label.context.measureText(String(i+1)).width/sampling});
      });
      this.prepareSelection(pane,frame,options,selected);
      pane.ready = true;
      pane.wrapped = wrapped;
      if (reset || initialize) this.orient(pane, pane.preset);
      // Folding periodic images moves the displayed bounds, so the old
      // rotation center can lie far outside the cell. Refit once per toggle.
      else if (wrapChanged) this.fit(pane);
      else {
        if (this.follow) previous.splice(0,3,-this.follow.x,-this.follow.y,-this.follow.z);
        viewer.setView(previous);
      }
      pane.drawingSelection=false;pane.markerView=null;
      if (!pane.element.hidden) { viewer.render(); this.drawSelection(pane); }
    }
  }
}
if (typeof module !== "undefined" && module.exports) module.exports = {projectToView, viewQuaternions, StructureViews, labelScreenScale, axisShortcut};
