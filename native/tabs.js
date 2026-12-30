/* Inlined in the desktop shell. Keep ordering and grouping separate from
 * viewer lifetimes: moving an iframe in WebKit reloads its model and camera. */
const defaultRailWidth=182;
const tabPrefs={tabPosition:'top',tabWidth:defaultRailWidth,tabMode:'pinned',tabGroupByHost:true};
const tabColors=['#858b95','#4285ed','#e06478','#de9b27','#299565','#9461d8','#199ba8','#db71af','#e68135'];
const tabColorLabels=['灰色','蓝色','红色','黄色','绿色','紫色','青色','粉色','橙色'];
const closedTabs=[],selectedTabs=new Set();
let groupSerial=0,tabMenuTarget=null,tabDrag=null,selectionAnchor=null;
let tabEdit=null,filterIndex=0,railExpanded=false;
const collapsedHosts=new Set();
let expandTimer,collapseTimer;
let compactMode='collapsed';
const smallWindow=window.matchMedia?.('(max-width:650px)');
const verticalTabs=()=>tabPrefs.tabPosition==='left';
const floatingTabs=()=>verticalTabs()&&(smallWindow?.matches||tabPrefs.tabMode!=='pinned');
const compactTabs=()=>floatingTabs()&&!railExpanded;
const tabLabel=context=>context.label||translated('起始页');
const modalQuery=window.CSS?.supports?.('selector(:modal)')?'dialog:modal':'dialog[open]';

function structureTabs(){
 return [...viewers.values()].filter(item=>item.label||item.homeTab)
  .sort((a,b)=>Number(!!b.pinned)-Number(!!a.pinned)||(a.order??nextTab)-(b.order??nextTab));
}
function orderTabs(tabs){
 tabs.forEach((item,index)=>item.order=index);
}
function targetTabs(context){
 return selectedTabs.has(context.id)?structureTabs().filter(tab=>selectedTabs.has(tab.id)):[context];
}
function moveTab(id,to,group){
 const tabs=structureTabs(),from=tabs.findIndex(item=>item.id===id);
 if(from<0||to<0||to>=tabs.length||(from===to&&group===undefined))return;
 const [moving]=tabs.splice(from,1);
 if(group!==undefined&&!moving.pinned)moving.group=group;
 else if(moving.group&&![tabs[to-1],tabs[to]].some(tab=>tab?.group===moving.group))moving.group=null;
 if(!moving.pinned&&tabs[to]?.group&&tabs[to-1]?.group===tabs[to].group)moving.group=tabs[to].group;
 tabs.splice(to,0,moving);
 tabs.forEach((tab,index)=>tab.order=index);
 renderTabs();
}
function focusTabButton(){
 $('tabs').querySelector('[aria-selected=true]')?.focus({preventScroll:true});
}
function displayedTabs(){
 // Keyboard selection follows visible rows in host and project order. A folded tab must never enter a Shift-click by accident.
 return [...$('tabs').querySelectorAll('.structure-tab')].map(node=>viewers.get(node.dataset.id));
}
function tabKeyDown(event,context){
 if(event.key==='ContextMenu'||(event.shiftKey&&event.key==='F10')){
  event.preventDefault();openTabMenu(context,event.currentTarget);return;
 }
 const backwards=verticalTabs()?'ArrowUp':'ArrowLeft',forwards=verticalTabs()?'ArrowDown':'ArrowRight';
 if(![backwards,forwards,'Home','End','Delete'].includes(event.key))return;
 event.preventDefault();
 if(event.key==='Delete'){closeTabs(targetTabs(context));return;}
 const reorder=event.shiftKey&&(event.ctrlKey||event.metaKey);
 const tabs=displayedTabs().filter(tab=>!reorder||(
  !!tab.pinned===!!context.pinned&&(!verticalTabs()||!tabPrefs.tabGroupByHost||tab.pinned||tab.session===context.session)));
 const index=tabs.indexOf(context),last=tabs.length-1;
 const next={Home:0,End:last,[backwards]:index-1,[forwards]:index+1}[event.key];
 if(reorder)moveTab(context.id,structureTabs().indexOf(tabs[next]));
 else focusViewer(tabs[(next+tabs.length)%tabs.length]);
 focusTabButton();
}
function tabIcon(context){
 const label=context.label||'';
 const name=!label?'quad':/\.(?:pdb|mmcif|gro)$/i.test(label)?'sequence':
  /^(CHG|PARCHG|LOCPOT|ELFCAR)|\.cube$/i.test(label)?'volume':
  /^(POSCAR|CONTCAR)|\.(?:cif|vasp)$/i.test(label)?'appearance':
  /^XDATCAR|\.(?:dump|lammpstrj|traj|xtc|trr)(?:\.gz)?$/i.test(label)?'path':
  /\.extxyz(?:\.gz)?$/i.test(label)?'model':'structures';
 const icon=fileIcon(name);icon.setAttribute('class','icon tab-mark tab-'+name);
 return icon;
}
function tabCaption(context){
 // De-emphasize the format without reserving most of the row for it.
 const name=tabLabel(context),label=document.createElement('span');
 label.className='tab-caption';
 const ext=verticalTabs()&&name.match(/\.(?:extxyz|xyz|lammpstrj|dump|traj|pdb|mmcif|cif|gro|xtc|trr|vasp|cube)(?:\.gz)?$/i);
 if(!ext||name.length<ext[0].length+2)label.textContent=name;
 else{
  const suffix=document.createElement('span');
  suffix.textContent=ext[0];suffix.className='tab-extension';
  label.append(name.slice(0,-ext[0].length),suffix);
 }
 return label;
}
function markSelection(context,event){
 if(event?.shiftKey){
  const tabs=displayedTabs(),a=tabs.findIndex(t=>t.id===(selectionAnchor||activeTab)),b=tabs.indexOf(context);
  if(a===-1||b===-1)return false;
  selectedTabs.clear();
  for(const item of tabs.slice(Math.min(a,b),Math.max(a,b)+1))selectedTabs.add(item.id);
 }else if(event?.ctrlKey||event?.metaKey){
  if(!selectedTabs.size)selectedTabs.add(activeTab);
  if(selectedTabs.has(context.id))selectedTabs.delete(context.id);else selectedTabs.add(context.id);
  selectionAnchor=context.id;
 }else return false;
 renderTabs();focusTabButton();
 return true;
}
function clearTabSelection(){
 selectedTabs.clear();selectionAnchor=null;
}
function activateTab(context,event){
 if(markSelection(context,event))return;
 const repaint=!!selectedTabs.size;clearTabSelection();
 collapsedHosts.delete(context.session);
 if(smallWindow?.matches&&railExpanded){railExpanded=false;applyTabPosition();}
 if(event?.detail===2&&context.visible&&shown.length===2&&context.label)setTabLayout([context.id],context.id);
 else if(context.id===activeTab&&repaint)renderTabs();
 else focusViewer(context);
 focusTabButton();
}
function groupHeader(group,tabs){
 const button=document.createElement('button'),label=document.createElement('span'),count=document.createElement('small');
 button.className='tab-group';button.dataset.group=String(group.id);button.style.setProperty('--group',group.color);
 if(verticalTabs()){
  const folder=fileIcon(group.collapsed?'folder':'folder-open');folder.setAttribute('class','icon project-icon');
  button.append(folder);
 }
 label.textContent=group.name;label.setAttribute('data-no-i18n','');button.append(label);
 const members=tabs.filter(tab=>tab.group===group);
 if(group.collapsed){count.textContent=members.length;button.append(count);}
 if(verticalTabs()){
  const disclosure=fileIcon('chevron');disclosure.setAttribute('class','icon disclosure');button.append(disclosure);
 }
 button.title=group.name+' · '+members.length;
 button.setAttribute('aria-label',group.name);button.setAttribute('aria-expanded',String(!group.collapsed));
 button.setAttribute('data-no-i18n','');
 button.oncontextmenu=event=>{event.preventDefault();editGroup(group);};
 button.onkeydown=event=>{
  if(event.key==='ContextMenu'||(event.shiftKey&&event.key==='F10'))button.oncontextmenu(event);
 };
 button.onclick=()=>{
  group.collapsed=!group.collapsed;
  const sequence=tabSequence();
  if(group.collapsed&&sequence.some(item=>item.group===group&&item.visible)){
   const replacement=sequence.find(item=>item.visible&&item.group!==group)||tabs.find(item=>!item.group?.collapsed)
    ||sequence.find(item=>!item.group?.collapsed);
   if(replacement){
    collapsedHosts.delete(replacement.session);
    shown=[replacement.id];activeTab=replacement.id;lastViewed.set(replacement.session,replacement.id);showViewers();
   }else openHomeTab();
  }else renderTabs();
  $('tabs').querySelector('.tab-group[data-group="'+group.id+'"]')?.focus();
 };
 return button;
}
function tabBuckets(tabs){
 if(!tabs.length)return [];
 if(!verticalTabs()||!tabPrefs.tabGroupByHost)return [{items:tabs}];
 const clusters=new Map();
 for(const tab of tabs){
  const key=tab.pinned?'pinned':tab.session;
  if(!clusters.has(key))clusters.set(key,[]);
  clusters.get(key).push(tab);
 }
 // Preserve the local and connection order regardless of file opening order.
 return ['pinned',...state.connections.map(item=>item.session)].filter(session=>clusters.has(session))
  .map(session=>({session,items:clusters.get(session)}));
}
function tabSequence(){
 return tabBuckets(structureTabs()).flatMap(group=>group.items);
}
function hostHeading(session,items,collapsed){
 const pinned=session==='pinned',host=pinned?null:connectionFor(session);
 const label=pinned?translated('已固定'):locationName(host);
 const row=document.createElement('div'),button=document.createElement('button'),text=document.createElement('span');
 row.className='host-row';row.dataset.session=session;row.append(button);
 button.className='host-heading';button.dataset.session=session;
 button.title=label+' · '+items.length;button.setAttribute('aria-label',button.title);
 button.setAttribute('aria-expanded',String(!collapsed));button.setAttribute('data-no-i18n','');
 const disclosure=fileIcon('chevron');disclosure.setAttribute('class','icon disclosure');
 text.textContent=label;button.append(disclosure,text);
 const glyph=fileIcon(pinned?'pin':host.remote?'servers':'system');
 glyph.setAttribute('class','icon host-symbol');button.append(glyph);
 if(host?.remote){
  const dot=document.createElement('i');dot.className='connected-dot';
  dot.title=translated('已连接');dot.setAttribute('aria-label',dot.title);button.append(dot);
 }
 const count=document.createElement('small');count.textContent=items.length;button.append(count);
 if(collapsed&&items.some(item=>item.id===activeTab))button.dataset.current='';
 if(!pinned){
  const add=document.createElement('button');
  add.className='host-new tab-icon';add.append(fileIcon('plus'));
  add.title=translated('新建标签页')+' · '+label;add.setAttribute('aria-label',add.title);
  add.setAttribute('data-no-i18n','');
  add.onclick=()=>{openHomeTab(session);hideFloatingRail(true);};
  row.append(add);
 }
 button.onclick=()=>{
  if(collapsed)collapsedHosts.delete(session);else collapsedHosts.add(session);
  renderTabs();
  [...$('tabs').querySelectorAll('.host-heading')].find(el=>el.dataset.session===session)?.focus({preventScroll:true});
 };
 return row;
}
function renderTabs(){
 cancelTabDrag();dismissTabMenu();
 const tabs=structureTabs(),active=activeViewer();
 const firstSession=new Map(),crossHost=new Set();
 for(const item of tabs){
  if(!firstSession.has(item.label))firstSession.set(item.label,item.session);
  else if(firstSession.get(item.label)!==item.session)crossHost.add(item.label);
  if(item.visible&&item.group)item.group.collapsed=false;
 }
 $('workspace-title').hidden=!!tabs.length&&!verticalTabs();
 $('workspace-title').textContent=verticalTabs()&&active?.label?active.label:'Atom Lens';
 $('workspace-title').title=verticalTabs()&&active?.label?tabTitle(active):'';
 $('new-tab').hidden=!tabs.length&&!verticalTabs();
 $('tabs').setAttribute('aria-orientation',verticalTabs()?'vertical':'horizontal');
 for(const context of viewers.values()){
  if(context===active)context.frame.dataset.focused='';
  else delete context.frame.dataset.focused;
  const root=context.frame.contentDocument?.documentElement;
  if(!root)continue;
  if(context.comparison&&context.label){
   const label=context.label+(crossHost.has(context.label)?' · '+tabHost(context):'');
   root.dataset.splitPane=context===active?'focused':'secondary';
   // Pass a quoted string, never a raw CSS expression from a file name.
   root.style.setProperty('--split-caption',JSON.stringify(label));
  }else if(root.hasAttribute('data-split-pane')){
   delete root.dataset.splitPane;root.style.removeProperty('--split-caption');
  }
 }
 syncWorkspace();
 const nodes=[],buckets=tabBuckets(tabs);
 for(const {session,items} of buckets){
  if(session){
   const collapsed=collapsedHosts.has(session);
   const row=hostHeading(session,items,collapsed);
   // Keep the drag boundary even when a lone Local heading would be redundant.
   if(!collapsed&&buckets.length===1&&session!=='pinned'&&!connectionFor(session).remote)row.hidden=true;
   nodes.push(row);
   if(collapsed)continue;
  }
  const headers=new Map();
  for(const context of items){
   const group=context.group;
   if(group&&!headers.has(group)){
    const header=groupHeader(group,items);
    let cluster=null;
    if(verticalTabs()){
     cluster=document.createElement('div');cluster.className='project-tabs';
     cluster.setAttribute('role','presentation');cluster.style.setProperty('--group',group.color);
     cluster.append(header);
    }
    headers.set(group,cluster);nodes.push(cluster||header);
   }
   if(group?.collapsed)continue;
   const tab=document.createElement('div'),name=document.createElement('button'),close=document.createElement('button');
   tab.className='structure-tab';tab.setAttribute('role','presentation');tab.dataset.id=context.id;
   if(context.visible)tab.dataset.visible='';
   if(context===active)tab.dataset.active='';
   if(selectedTabs.has(context.id))tab.dataset.selected='';
   if(context.pinned)tab.dataset.pinned='';
   if(group){tab.dataset.group=String(group.id);tab.style.setProperty('--group',group.color);}
   name.className='tab-name';name.setAttribute('data-no-i18n','');
   name.append(tabIcon(context),tabCaption(context));
   if(crossHost.has(context.label)&&(!session||session==='pinned')){
    const host=document.createElement('span');host.className='tab-host';host.textContent=locationName(connectionFor(context.session));name.append(host);
   }
   name.title=tabTitle(context);
   name.setAttribute('aria-label',tabLabel(context)+' · '+tabHost(context)+(context.pinned?' · '+translated('已固定'):''));
   name.setAttribute('role','tab');name.setAttribute('aria-controls',context.frame.id);
   name.setAttribute('aria-selected',String(context===active));name.tabIndex=context===active?0:-1;
   name.title+='\n'+translated('拖动排序，右键管理标签页');
   name.setAttribute('aria-haspopup','dialog');
   name.setAttribute('aria-expanded','false');
   name.setAttribute('aria-keyshortcuts',verticalTabs()?'Shift+F10 Control+Shift+ArrowUp Control+Shift+ArrowDown':
    'Shift+F10 Control+Shift+ArrowLeft Control+Shift+ArrowRight');
   if(tabs.length>1)name.onpointerdown=event=>startTabDrag(event,context);
   tab.oncontextmenu=event=>{event.preventDefault();openTabMenu(context,name,{x:event.clientX,y:event.clientY});};
   tab.onauxclick=event=>{if(event.button===1){event.preventDefault();closeViewer(context);}};
   name.onclick=event=>activateTab(context,event);
   name.onkeydown=event=>tabKeyDown(event,context);
   close.className='tab-icon';close.title='关闭标签页';close.setAttribute('aria-label','关闭标签页');close.append(fileIcon('close'));
   close.onclick=()=>closeTabs(targetTabs(context));
   tab.append(name,close);
   if(context.pinned&&verticalTabs()){
    const pin=fileIcon('pin');pin.setAttribute('class','tab-pin');tab.append(pin);
   }
   const cluster=headers.get(group);
   if(cluster)cluster.append(tab);else nodes.push(tab);
  }
 }
 $('tabs').replaceChildren(...nodes);
 revealActiveTab();
}
function revealActiveTab(){
 $('tabs').querySelector('[data-active]')?.scrollIntoView({block:'nearest',inline:'nearest'});
}
if(typeof ResizeObserver!=='undefined')new ResizeObserver(revealActiveTab).observe($('tabs'));
function tabHost(context){return connectionLabel(connectionFor(context.session));}
function tabTitle(context){return (context.path||tabLabel(context))+' · '+tabHost(context);}


function openHomeTab(session=currentConnection().session,reuse=false){
 allowStartupFocus=false;
 collapsedHosts.delete(session);
 const blank=[...viewers.values()].find(tab=>tab.session===session&&!tab.label&&(reuse||!tab.homeTab));
 const home=blank||createViewer(session);
 if(structureTabs().length||!reuse)home.homeTab=true;
 clearTabSelection();
 if(activeTab===home.id)renderTabs();else focusViewer(home);
 recentBoard?.render(home);
 home.frame.contentDocument?.getElementById('open-empty')?.focus({preventScroll:true});
 return home;
}
function focusFromHome(target){
 const home=activeViewer();
 focusViewer(target);
 if(home?.homeTab&&home!==target)closeViewer(home);
}
function forgetClosed(recentId){
 if(!recentId)closedTabs.length=0;
 else for(let i=closedTabs.length-1;i>=0;i--){
  if(closedTabs[i].recentId===recentId)closedTabs.splice(i,1);
 }
 if($('tab-finder').open)renderFinder();
}
function closeTabs(items){
 if(!items.length)return;
 const tabs=structureTabs(),index=tabs.findIndex(item=>item.id===activeTab);
 const removed=new Set(items.map(item=>item.id)),session=currentConnection().session;
 const survivors=tabs.filter(item=>!removed.has(item.id));
 const next=survivors.find(item=>item.visible)||survivors.find(item=>tabs.indexOf(item)>index)||survivors.at(-1);
 for(const item of items){
  if(!viewers.has(item.id))continue;
  if(item.sourceFiles&&recentBoard?.enabled()){
   closedTabs.unshift({label:item.label,path:item.path,session:item.session,host:tabHost(item),
    sourceFiles:item.sourceFiles,recentId:item.recentId,group:item.group,pinned:item.pinned,index:tabs.indexOf(item)});
   if(closedTabs.length>20)closedTabs.pop();
  }
  removeViewer(item);
 }
 clearTabSelection();
 shown=shown.filter(id=>!removed.has(id));
 if(removed.has(activeTab)){
  const replacement=next||viewerFor(session);
  activeTab=replacement.id;lastViewed.set(replacement.session,activeTab);
  if(!shown.length)shown=[activeTab];
 }
 showViewers();focusTabButton();
}
async function openSavedTab(item,duplicate=false){
 if(!item?.sourceFiles||item.opening)return;
 item.opening=true;
 try{
  const source=connectionFor(item.session)?{session:item.session,...item.sourceFiles}:
   item.recentId?await recentBoard.target(item):null;
  if(!source)throw Error('连接已关闭，请重新连接服务器');
  const position=duplicate?structureTabs().indexOf(item)+1:item.index;
  const placement={position,group:item.group,pinned:!duplicate&&item.pinned};
  const result=await openFile(source.path,source.companions,source.session,()=>true,{placement,autoPaired:source.autoPaired});
  if(result.structuredContent?.file&&!duplicate&&closedTabs.includes(item))closedTabs.splice(closedTabs.indexOf(item),1);
 }catch(error){showError(error);}finally{item.opening=false;}
}
function placeTab(context,placement){
 context.pinned=placement.pinned;context.group=placement.group;
 const tabs=structureTabs().filter(tab=>tab!==context);
 const last=placement.group?tabs.findLastIndex(tab=>tab.group===placement.group):-1;
 let at=last>=0?last+1:Math.min(placement.position,tabs.length);
 while(tabs[at]?.group&&tabs[at].group===tabs[at-1]?.group)at++;
 tabs.splice(at,0,context);orderTabs(tabs);
}
function pinTabs(items,pin){
 for(const item of items){item.pinned=pin;if(pin)item.group=null;}
 const tabs=structureTabs().filter(tab=>!items.includes(tab));
 const at=tabs.filter(tab=>tab.pinned).length;
 tabs.splice(at,0,...items);orderTabs(tabs);
 clearTabSelection();renderTabs();focusTabButton();
}
function groups(){
 return [...new Set(structureTabs().map(item=>item.group).filter(Boolean))];
}
function assignGroup(items,group){
 const tabs=structureTabs(),first=tabs.indexOf(items[0]);
 const old=items[0].group;
 for(const item of items){item.group=group;item.pinned=false;}
 const rest=tabs.filter(item=>!items.includes(item));
 const previous=group||old;
 const edge=previous?rest.findLastIndex(item=>item.group===previous):-1;
 const before=rest.findIndex(item=>tabs.indexOf(item)>first);
 let at=edge>=0?edge+1:before<0?rest.length:before;
 while(rest[at]?.group&&rest[at-1]?.group===rest[at].group)at++;
 rest.splice(at,0,...items);
 orderTabs(rest);clearTabSelection();
 if(group)group.collapsed=false;
 renderTabs();focusTabButton();
}
function editGroup(group,items=[]){
 dismissTabMenu();
 const dialog=$('group-editor');
 tabEdit={group,items,color:group?.color||tabColors[(groupSerial+1)%tabColors.length]};
 $('group-heading').textContent=group?'编辑标签组':'新建标签组';
 $('group-name').value=group?.name||'';
 $('group-ungroup').hidden=$('group-close').hidden=!group;
 const colors=tabColors.map((color,index)=>{
  const button=document.createElement('button');
  button.title=tabColorLabels[index];button.setAttribute('aria-label',button.title);
  button.style.setProperty('--group',color);button.setAttribute('aria-pressed',String(color===tabEdit.color));
  button.onclick=()=>{
   tabEdit.color=color;
   for(const item of colors)item.setAttribute('aria-pressed',String(item===button));
  };
  return button;
 });
 $('group-colors').replaceChildren(...colors);
 dialog.showModal();$('group-name').select();
}
$('group-save').onclick=()=>{
 const {group,items,color}=tabEdit;
 const target=group||{id:++groupSerial};
 target.name=$('group-name').value.trim()||translated('标签组 {0}').replace('{0}',String(target.id));
 target.color=color;$('group-editor').close();
 if(group)renderTabs();else assignGroup(items,target);
};
$('group-name').onkeydown=event=>{if(event.key==='Enter'&&!event.isComposing){event.preventDefault();$('group-save').click();}};
$('group-close').onclick=()=>{
 const members=structureTabs().filter(item=>item.group===tabEdit.group);
 $('group-editor').close();closeTabs(members);
};
$('group-ungroup').onclick=()=>{
 const entries=structureTabs().filter(item=>item.group===tabEdit.group);
 $('group-editor').close();assignGroup(entries,null);
};
$('group-cancel').onclick=()=>$('group-editor').close();
$('group-editor').onclose=()=>{tabEdit=null;$('group-name').value='';};

function togglePosition(){
 tabPrefs.tabPosition=verticalTabs()?'top':'left';
 railExpanded=false;
 applyTabPosition(true);renderTabs();
}
function applyTabPosition(save=false){
 const {tabWidth,tabPosition,tabMode,tabGroupByHost}=tabPrefs;
 const body=document.body;
 if(verticalTabs())body.dataset.vertical='';else delete body.dataset.vertical;
 if(compactTabs())body.dataset.railCompact='';else delete body.dataset.railCompact;
 if(floatingTabs())body.dataset.railFloating='';else delete body.dataset.railFloating;
 if(verticalTabs()&&tabMode==='hover')body.dataset.railAuto='';else delete body.dataset.railAuto;
 body.style.setProperty('--rail-width',tabWidth+'px');
 if(tabMode!=='pinned')compactMode=tabMode;
 const toggle=$('rail-toggle'),expanded=verticalTabs()&&!compactTabs();
 toggle.hidden=!verticalTabs();
 toggle.setAttribute('aria-expanded',String(expanded));
 toggle.title=translated(expanded?'收起侧栏':'展开侧栏');
 toggle.setAttribute('aria-label',toggle.title);
 toggle.querySelector('use')?.setAttribute('href',expanded?'#i-rail-fold':'#i-rail-unfold');
 $('tab-search').querySelector('use')?.setAttribute('href',verticalTabs()?'#i-rail-search':'#i-find');
 $('tab-sizer').setAttribute('aria-valuenow',String(tabWidth));
 $('position-label').textContent=$('finder-position').textContent=verticalTabs()?'水平显示标签页':'垂直显示标签页';
 for(const button of $('rail-options').querySelectorAll('[data-rail-mode]'))
  button.setAttribute('aria-pressed',String(tabMode===button.dataset.railMode));
 $('rail-group').setAttribute('aria-pressed',String(tabGroupByHost));
 for(const tab of viewers.values())syncTabSettings(tab.frame.contentDocument);
 if(save)savePreference('tab-layout',{...tabPrefs});
 if(verticalTabs())updateRail();
}
function syncTabSettings(doc){
 const position=doc?.getElementById('tab-position');
 if(!position)return;
 position.value=tabPrefs.tabPosition;
 doc.getElementById('side-mode').value=tabPrefs.tabMode;
 doc.getElementById('side-group').checked=tabPrefs.tabGroupByHost;
 doc.getElementById('side-mode-row').hidden=doc.getElementById('side-group-row').hidden=!verticalTabs();
}
function updateRail(){
 if(verticalTabs())document.body.style.setProperty('--rail-top',$('panes').getBoundingClientRect().top+'px');
}
function initTabPosition(values={}){
 for(const key of Object.keys(tabPrefs))if(values[key]!==undefined)tabPrefs[key]=values[key];
 applyTabPosition();
}
function setRailMode(mode){
 tabPrefs.tabMode=mode;railExpanded=false;
 applyTabPosition(true);renderTabs();
}
function setGrouping(grouped){
 tabPrefs.tabGroupByHost=grouped;collapsedHosts.clear();applyTabPosition(true);renderTabs();
}
function installTabKeys(doc){
 const row=doc.getElementById('tab-position-row'),control=doc.getElementById('tab-position');
 if(row&&control){
  row.hidden=false;syncTabSettings(doc);
  control.onchange=()=>{if(control.value!==tabPrefs.tabPosition)togglePosition();};
  doc.getElementById('side-mode').onchange=event=>setRailMode(event.target.value);
  doc.getElementById('side-group').onchange=event=>setGrouping(event.target.checked);
 }
 doc.addEventListener('keydown',tabShortcut,true);
 doc.addEventListener('pointerdown',()=>hideFloatingRail(true),true);
}
if(typeof ResizeObserver!=='undefined')new ResizeObserver(updateRail).observe($('panes'));
smallWindow?.addEventListener('change',()=>{railExpanded=false;applyTabPosition();});
const tabDeck=$('tab-deck');
$('rail-toggle').onclick=()=>{
 if(!verticalTabs())return;
 closeTools();dismissTabMenu();
 if(smallWindow?.matches||tabPrefs.tabMode==='hover'){
  if(railExpanded)hideFloatingRail(true);else showFloatingRail();
 }else if(tabPrefs.tabMode==='pinned')setRailMode(compactMode);
 else setRailMode('pinned');
};
function hideFloatingRail(force=false){
 clearTimeout(expandTimer);clearTimeout(collapseTimer);
 if(!railExpanded||!floatingTabs())return;
 if(!force&&(tabMenuTarget||tabDrag||$('rail-options').open||$('tab-finder').open||tabDeck.matches(':hover')))return;
 railExpanded=false;applyTabPosition();
}
function showFloatingRail(){
 clearTimeout(collapseTimer);
 if(!floatingTabs()||railExpanded)return;
 railExpanded=true;applyTabPosition();
}
tabDeck.addEventListener('pointerenter',event=>{
 clearTimeout(collapseTimer);
 if(tabPrefs.tabMode==='hover'&&event.pointerType!=='touch'&&verticalTabs()){
  clearTimeout(expandTimer);expandTimer=setTimeout(showFloatingRail,100);
 }
});
tabDeck.addEventListener('pointerleave',()=>{
 clearTimeout(expandTimer);clearTimeout(collapseTimer);
 collapseTimer=setTimeout(()=>hideFloatingRail(),160);
});
tabDeck.addEventListener('focusout',()=>{if(railExpanded)setTimeout(()=>hideFloatingRail(),80);});
window.addEventListener('blur',()=>{if(!document.hasFocus?.())hideFloatingRail();});
function openRailOptions(anchor){
 const menu=$('rail-options'),rect=anchor.getBoundingClientRect();
 const current=activeViewer();
 $('rail-group-new').hidden=!current?.label;
 $('rail-group-list').replaceChildren(...groups().map(group=>{
  const button=document.createElement('button'),label=document.createElement('span');
  const icon=fileIcon('folder');icon.style.setProperty('--icon-orange',group.color);
  label.textContent=group.name;button.title=group.name;button.append(icon,label);
  button.onclick=()=>{
   const members=structureTabs().filter(t=>t.group===group);
   const target=members.find(t=>t.id===activeTab)||members[0];
   menu.close();
   if(target){group.collapsed=false;collapsedHosts.delete(target.session);activateTab(target);renderTabs();revealActiveTab();}
  };
  return button;
 }));
 closeTools();dismissTabMenu();menu.showModal();
 $('tab-collapse').setAttribute('aria-expanded','true');
 menu.style.top=Math.max(6,Math.min(rect.bottom+5,innerHeight-menu.offsetHeight-6))+'px';
 menu.style.left=Math.max(6,Math.min(rect.right-menu.offsetWidth,innerWidth-menu.offsetWidth-6))+'px';
 menu.querySelector('[data-rail-mode][aria-pressed=true]')?.focus({preventScroll:true});
}
$('tab-collapse').onclick=event=>openRailOptions(event.currentTarget);
$('rail-toggle').oncontextmenu=event=>{event.preventDefault();openRailOptions(event.currentTarget);};
$('rail-options').onclick=event=>{
 const menu=$('rail-options'),button=event.target.closest('button');
 if(!menu.open||(!button&&event.target!==menu))return;
 menu.close();
 if(button?.dataset.railMode)setRailMode(button.dataset.railMode);
 else if(button?.id==='rail-group')setGrouping(!tabPrefs.tabGroupByHost);
 else if(button?.id==='rail-group-new')editGroup(null,targetTabs(activeViewer()));
 else if(button?.id==='rail-horizontal')togglePosition();
};
$('rail-options').onclose=()=>{$('tab-collapse').setAttribute('aria-expanded','false');hideFloatingRail();};
function resizeRail(width,save){
 tabPrefs.tabWidth=Math.max(168,Math.min(384,Math.round(width)));applyTabPosition(save);
}
const tabSizer=$('tab-sizer');
tabSizer.onpointerdown=event=>{if(event.button===0)tabSizer.setPointerCapture(event.pointerId);};
tabSizer.onpointermove=event=>{if(tabSizer.hasPointerCapture(event.pointerId))resizeRail(event.clientX,false);};
tabSizer.onlostpointercapture=()=>applyTabPosition(true);
tabSizer.ondblclick=()=>resizeRail(defaultRailWidth,true);
tabSizer.onkeydown=event=>{
 if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
 event.preventDefault();
 resizeRail(({ArrowLeft:tabPrefs.tabWidth-12,ArrowRight:tabPrefs.tabWidth+12,Home:168,End:384})[event.key],true);
};

function renderFinder(){
 const query=$('tab-query').value.trim().toLowerCase(),container=$('tab-results');
 const options=[];
 container.replaceChildren();
 for(const [heading,items,closed] of [['打开的标签页',structureTabs(),false],['最近关闭',closedTabs,true]]){
  const rows=[];
  for(const item of items){
   const place=closed?item.host:tabHost(item);
   const detail=[item.group?.name,place,item.path].filter(Boolean).join(' · ');
   if(!(tabLabel(item)+' '+detail).toLowerCase().includes(query))continue;
   const row=document.createElement('button'),info=document.createElement('span');
   row.className='finder-tab';info.setAttribute('data-no-i18n','');
   const label=document.createElement('span'),path=document.createElement('small');
   label.textContent=tabLabel(item);path.textContent=detail;path.title=detail;info.append(label,path);
   row.append(tabIcon(item),info);
   if(closed)row.append(fileIcon('reset'));
   else if(item.id===activeTab)row.append(fileIcon('check'));
   row.onclick=()=>{$('tab-finder').close();if(closed)void openSavedTab(item);else activateTab(item);};
   rows.push(row);options.push(row);
  }
  if(rows.length){
   const title=document.createElement('h3');title.textContent=heading;
   container.append(title,...rows);
  }
 }
 if(!options.length){
  const title=document.createElement('h3');title.textContent='未找到匹配的标签页';container.append(title);
 }
 filterIndex=0;options[0]?.setAttribute('aria-current','true');
}
function showFinder(){
 const finder=$('tab-finder');
 if(finder.open){finder.close();return;}
 closeTools();dismissTabMenu();
 $('tab-query').value='';renderFinder();finder.showModal();
 $('tab-search').setAttribute('aria-expanded','true');
 const rect=$('tab-search').getBoundingClientRect();
 finder.style.left=Math.max(8,Math.min(rect.left,innerWidth-finder.offsetWidth-8))+'px';
 finder.style.top=Math.max(8,Math.min(rect.bottom+5,innerHeight-finder.offsetHeight-8))+'px';
 $('tab-query').focus();
}
$('tab-search').onclick=showFinder;
$('tab-finder-close').onclick=()=>$('tab-finder').close();
$('tab-finder').onclick=event=>{if(event.target===$('tab-finder'))$('tab-finder').close();};
$('tab-finder').onclose=()=>{
 $('tab-query').value='';$('tab-results').replaceChildren();
 $('tab-search').setAttribute('aria-expanded','false');hideFloatingRail();
};
$('finder-side').onclick=()=>{$('tab-finder').close();togglePosition();};
$('finder-home').onclick=()=>{$('tab-finder').close();openHomeTab(currentConnection().session,true);};
$('tab-query').oninput=renderFinder;
$('tab-query').onkeydown=event=>{
 const options=$('tab-results').querySelectorAll('button');
 if(event.isComposing)return;
 if(event.key==='Escape'){
  event.preventDefault();event.stopPropagation();$('tab-finder').close();return;
 }
 if(!options.length)return;
 if(event.key==='Enter'){event.preventDefault();options[filterIndex]?.click();return;}
 if(!['ArrowUp','ArrowDown'].includes(event.key))return;
 event.preventDefault();options[filterIndex].removeAttribute('aria-current');
 filterIndex=(filterIndex+options.length+(event.key==='ArrowDown'?1:-1))%options.length;
 options[filterIndex].setAttribute('aria-current','true');options[filterIndex].scrollIntoView({block:'nearest'});
};

function setTabLayout(ids,focus,layout=splitLayout){
 if(!ids.includes(focus)||new Set(ids).size!==ids.length||!ids.every(id=>viewers.get(id)?.label))return;
 closeTools();
 shown=ids;activeTab=focus;splitLayout=layout;
 collapsedHosts.delete(activeViewer().session);
 lastViewed.set(activeViewer().session,activeTab);
 showViewers();focusTabButton();
}
let subTimer;
function hideSubmenu(restore=false){
 clearTimeout(subTimer);
 const menu=$('tab-layout'),previous=tabMenuTarget?.sub;
 if(!previous)return;
 $(previous.dataset.tabSub).hidden=true;
 previous.setAttribute('aria-expanded','false');
 delete menu.dataset.nested;tabMenuTarget.sub=null;
 if(restore)previous.focus({preventScroll:true});
}
function showSubmenu(button,focus=false){
 if(!tabMenuTarget||!button?.dataset.tabSub)return;
 hideSubmenu();tabMenuTarget.sub=button;
 const section=$(button.dataset.tabSub),menu=$('tab-layout');
 const rect=button.getBoundingClientRect(),parent=$('tab-root').getBoundingClientRect();
 button.setAttribute('aria-expanded','true');section.hidden=false;
 const width=section.offsetWidth,room=innerWidth-parent.right;
 const nested=room<width+6&&parent.left<width+6;
 // On narrow screens the second level replaces the root. Only an explicit
 // click or keyboard action should take the whole menu away from the user.
 if(nested&&!focus){hideSubmenu();return;}
 if(nested)menu.dataset.nested='';
 const left=nested?parent.left:room>=width+6?parent.right-2:parent.left-width+2;
 const top=nested?parent.top:rect.top-6;
 section.style.left=Math.max(6,Math.min(left,innerWidth-width-6))+'px';
 section.style.top=Math.max(6,Math.min(top,innerHeight-section.offsetHeight-6))+'px';
 if(focus)section.querySelector('select,button:not(.tab-back,[hidden])')?.focus({preventScroll:true});
}
for(const button of $('tab-root').querySelectorAll('button')){
 button.onpointerenter=event=>{
  if(event.pointerType==='touch')return;
  clearTimeout(subTimer);
  subTimer=setTimeout(()=>button.dataset.tabSub?showSubmenu(button):hideSubmenu(),110);
 };
 if(button.dataset.tabSub)button.onclick=()=>showSubmenu(button,true);
}
for(const section of $('tab-layout').querySelectorAll('.tab-submenu')){
 section.onpointerenter=()=>clearTimeout(subTimer);
 section.querySelector('.tab-back').onclick=()=>hideSubmenu(true);
}
$('tab-layout').onkeydown=event=>{
 if(event.key==='ArrowLeft'||event.key==='Escape'){
  if(!tabMenuTarget?.sub)return;
  event.stopPropagation();event.preventDefault();hideSubmenu(true);return;
 }
 if(event.key==='ArrowRight'&&event.target.dataset.tabSub){
  event.preventDefault();showSubmenu(event.target,true);return;
 }
 if(event.target.tagName==='SELECT'||!['ArrowUp','ArrowDown','Home','End'].includes(event.key))return;
 const entries=[...event.target.closest('section').querySelectorAll('button:enabled,select:enabled')].filter(item=>item.offsetHeight);
 const index=entries.indexOf(event.target);
 if(!entries.length)return;
 event.preventDefault();
 const next=event.key==='Home'?0:event.key==='End'?entries.length-1:index+(event.key==='ArrowDown'?1:-1);
 entries[(next+entries.length)%entries.length].focus();
};
function dismissTabMenu(restoreFocus=false){
 hideSubmenu();
 const previous=tabMenuTarget;
 tabMenuTarget=null;$('tab-layout').hidden=true;
 previous?.button.setAttribute('aria-expanded','false');
 if(restoreFocus)previous?.button.focus();
}
function openTabMenu(context,button,point){
 const tabs=tabSequence();
 closeTools();dismissTabMenu();
 const menu=$('tab-layout'),comparison=$('compare-tab'),rect=button.getBoundingClientRect();
 const choices=tabs.filter(item=>item.label&&item!==context);
 const targets=targetTabs(context),multiple=targets.length>1;
 comparison.replaceChildren(...choices.map(item=>{
  const option=dataOption(item.label+' · '+tabHost(item),item.id);option.title=tabTitle(item);return option;
 }));
 comparison.value=[activeTab,...shown].find(id=>choices.some(item=>item.id===id))||choices[0]?.id||'';
 $('tab-arrange').hidden=multiple||!context.label||!choices.length;
 $('split-tools').hidden=shown.length!==2||!context.visible;
 $('pin-label').textContent=context.pinned?'取消固定':'固定标签页';
 $('tab-pin').hidden=!context.label;
 $('tab-duplicate').hidden=!context.sourceFiles||multiple;
 $('tab-reopen').hidden=!closedTabs.length;
 $('tab-close-others').disabled=tabs.every(tab=>tab.pinned||targets.includes(tab));
 $('tab-close-after').textContent=verticalTabs()?'关闭下方标签页':'关闭右侧标签页';
 $('tab-close-after').disabled=tabs.slice(tabs.indexOf(context)+1).every(tab=>tab.pinned||targets.includes(tab));
 $('tab-close-more').hidden=$('tab-close-others').disabled&&$('tab-close-after').disabled;
 $('tab-group-row').hidden=!context.label;
 $('tab-group-leave').hidden=!targets.some(item=>item.group);
 $('tab-group-choices').replaceChildren(...groups().map(group=>{
  const choice=document.createElement('button');choice.setAttribute('data-no-i18n','');
  choice.textContent=group.name;choice.style.setProperty('--group',group.color);
  choice.onclick=()=>tabCommand((_,items)=>assignGroup(items,group));return choice;
 }));
 tabMenuTarget={id:context.id,button,targets};button.setAttribute('aria-expanded','true');menu.hidden=false;
 const left=point?.x??(verticalTabs()?rect.right+4:rect.left),top=point?.y??(verticalTabs()?rect.top:rect.bottom+5);
 menu.style.left=Math.max(8,Math.min(left,innerWidth-menu.offsetWidth-8))+'px';
 menu.style.top=Math.max(8,Math.min(top,innerHeight-menu.offsetHeight-8))+'px';
 $('tab-add').focus({preventScroll:true});
}
function tabCommand(action){
 const menu=tabMenuTarget;if(!menu)return;
 const item=viewers.get(menu.id),items=menu.targets;
 dismissTabMenu();
 if(item)action(item,items);
}
$('tab-group-new').onclick=()=>tabCommand((_,items)=>editGroup(null,items));
$('tab-group-leave').onclick=()=>tabCommand((_,items)=>assignGroup(items,null));
$('tab-add').onclick=()=>tabCommand(tab=>openHomeTab(tab.session));
$('tab-pin').onclick=()=>tabCommand((tab,items)=>pinTabs(items,!tab.pinned));
$('tab-duplicate').onclick=()=>tabCommand(tab=>openSavedTab(tab,true));
$('tab-toggle-side').onclick=()=>tabCommand(togglePosition);
$('tab-reopen').onclick=()=>tabCommand(()=>openSavedTab(closedTabs[0]));
$('tab-close').onclick=()=>tabCommand((_,items)=>closeTabs(items));
$('tab-close-others').onclick=()=>tabCommand((_,keep)=>closeTabs(structureTabs().filter(tab=>!tab.pinned&&!keep.includes(tab))));
$('tab-close-after').onclick=()=>tabCommand((tab,keep)=>{
 const tabs=tabSequence();
 closeTabs(tabs.slice(tabs.indexOf(tab)+1).filter(item=>!item.pinned&&!keep.includes(item)));
});
$('tab-strip').addEventListener('contextmenu',event=>{
 if(event.defaultPrevented||!activeViewer()||event.target.closest('button,select,.tab-group,#workspace-tools'))return;
 event.preventDefault();
 openTabMenu(activeViewer(),$('tab-search'),{x:event.clientX,y:event.clientY});
});
window.atomLensTabAction=action=>{
 if(!state||!activeViewer())return true;
 if(document.querySelector(modalQuery)||shown.some(id=>viewers.get(id)?.frame.contentDocument?.querySelector(modalQuery)))return true;
 const tabs=tabSequence(),index=tabs.indexOf(activeViewer());
 if(action==='new')openHomeTab();
 else if(action==='close'){
  if(index===-1)return false;
  closeTabs(targetTabs(activeViewer()));
 }else if(action==='search')showFinder();
 else if(action==='reopen')void openSavedTab(closedTabs[0]);
 else if(action==='vertical')togglePosition();
 else if(action==='fold'&&verticalTabs())$('rail-toggle').click();
 else if(action==='next'||action==='previous'||/^[1-9]$/.test(action)){
  const to=action==='9'?tabs.length-1:action==='next'?(index+1)%tabs.length:
   action==='previous'?(index-1+tabs.length)%tabs.length:Number(action)-1;
  if(tabs[to])activateTab(tabs[to]);
 }else return false;
 return true;
};
function tabShortcut(event){
 if(event.defaultPrevented||event.isComposing||event.altKey||!(event.ctrlKey||event.metaKey))return;
 const key=event.key.toLowerCase();
 const action=key==='tab'&&event.ctrlKey?(event.shiftKey?'previous':'next'):
  event.shiftKey?({a:'search',t:'reopen',l:'fold'})[key]:({w:'close',t:'new'})[key]||(/^[1-9]$/.test(key)?key:'');
 if(action&&(event.repeat||window.atomLensTabAction(action))){event.preventDefault();event.stopPropagation();}
}
document.addEventListener('keydown',tabShortcut,true);
function compare(layout){
 const id=tabMenuTarget?.id||activeTab,other=$('compare-tab').value;
 const pair=shown.includes(id)&&shown.includes(other)?shown:[id,other];
 setTabLayout(pair,id,layout);
}
$('split-side').onclick=()=>compare('side');
$('split-stack').onclick=()=>compare('stack');
$('split-swap').onclick=()=>setTabLayout([...shown].reverse(),activeTab);
$('split-close').onclick=()=>{
 const id=tabMenuTarget?.id||activeTab;
 setTabLayout([id],id);
};
document.addEventListener('pointerdown',event=>{if(!$('tab-layout').contains(event.target))dismissTabMenu();});
$('tab-layout').onfocusout=event=>{
 if(event.relatedTarget&&!$('tab-layout').contains(event.relatedTarget))dismissTabMenu();
};
document.addEventListener('keydown',event=>{
 if(event.key!=='Escape')return;
 if(tabDrag){event.preventDefault();cancelTabDrag();}
 if(tabMenuTarget){event.preventDefault();dismissTabMenu(true);}
});
$('tabs').addEventListener('wheel',event=>{
 const strip=event.currentTarget;
 if(event.deltaX||!event.deltaY||event.ctrlKey||strip.scrollWidth<=strip.clientWidth)return;
 event.preventDefault();strip.scrollLeft+=event.deltaY*(event.deltaMode===1?16:1);
},{passive:false});
// A pointer gesture, not an HTML drag. This also works across embedded viewer
// documents without taking over the operating system's file-drop handlers.
function startTabDrag(event,context){
 if(event.button!==0||!event.isPrimary||event.ctrlKey||tabDrag)return;
 const button=event.currentTarget;
 button.setPointerCapture(event.pointerId);
 // WebKit can report a zero buttons mask throughout a captured gesture
 // (including at pointerdown). Only use it to infer release if it was set.
 tabDrag={id:context.id,pointer:event.pointerId,button,x:event.clientX,y:event.clientY,
  mouse:event.pointerType==='mouse',tracksButtons:!!(event.buttons&1)};
}
function cancelTabDrag(){
 if(!tabDrag)return;
 const {button,pointer,scroll,paired}=tabDrag;tabDrag=null;
 if(scroll)cancelAnimationFrame(scroll);
 if(button.hasPointerCapture(pointer))button.releasePointerCapture(pointer);
 if($('tab-drag').hasPointerCapture(pointer))$('tab-drag').releasePointerCapture(pointer);
 if(button.parentElement)delete button.parentElement.dataset.dragging;
 if(paired)delete paired.dataset.pair;
 $('tab-drag').hidden=true;
}

function tabStripDrop(id,coordinate,bounds,vertical=false){
 const tabs=structureTabs(),from=tabs.findIndex(tab=>tab.id===id),source=tabs[from];
 if(!source)return null;
 const start=vertical?'top':'left',end=vertical?'bottom':'right';
 const bucket=vertical&&tabPrefs.tabGroupByHost?(source.pinned?'pinned':source.session):null;
 let index=0,line=bounds[start],section=null;
 // Nested project surfaces are visual only. Resolve drop targets against
 // actual headers and tabs, in their visible order, just like the top strip.
 const targets=Array.from($('tabs').children).flatMap(row=>row.classList?.contains('project-tabs')?[...row.children]:[row]);
 for(const node of targets){
  const rect=node.getBoundingClientRect(),first=rect[start],last=rect[end];
  if(node.dataset.session){
   if(coordinate<first){
    if(section===bucket)break;
    return null;
   }
   section=node.dataset.session;
   if(coordinate>=first&&coordinate<=last)return null;
   continue;
  }
  const fraction=(coordinate-first)/(last-first);
  // Host order belongs to the connection list. Dropping in a different
  // server's section may compare files, but cannot move a file to that host.
  if(bucket&&bucket!==section){
   const other=viewers.get(node.dataset.id);
   if(fraction>=.3&&fraction<=.7&&source.label&&other?.label){
    const ids=from<tabs.indexOf(other)?[id,other.id]:[other.id,id];
    return {ids,layout:'side',paired:node};
   }
   if(fraction>=0&&fraction<=1)return null;
   continue;
  }
  if(coordinate<first){
   if(bucket){
    if(node.dataset.id)index=tabs.indexOf(viewers.get(node.dataset.id));
    else index=tabs.findIndex(tab=>String(tab.group?.id)===node.dataset.group);
   }
   line=first;break;
  }
  if(!node.dataset.id){
   const head=tabs.findIndex(tab=>String(tab.group?.id)===node.dataset.group);
   if(head<0)continue;
   const group=tabs[head].group;
   const next=tabs.findLastIndex(tab=>tab.group===group)+1;
   if(coordinate<last&&!source.pinned&&source.group!==group){
    return {index:next-(next>from?1:0),line:last,group};
   }
   index=group.collapsed?next:head;line=last;continue;
  }
  const target=viewers.get(node.dataset.id);
  if(!target)continue;
  index=tabs.indexOf(target);
  if(fraction>=.3&&fraction<=.7&&target!==source&&source.label&&target.label){
   if(target.group&&target.group!==source.group&&!source.pinned){
    return {index,line:last,group:target.group};
   }
   const ids=from<index?[id,target.id]:[target.id,id];
   return {ids,layout:'side',paired:node};
  }
  if(fraction<.5){line=first;break;}
  line=last;index++;
 }
 if(bucket&&section!==bucket)return null;
 if(index>from)index--;
 return index===from?null:{index,line:Math.max(bounds[start],Math.min(line,bounds[end]))};
}
function moveDroppedTabs(id,drop){
 const source=viewers.get(id),items=targetTabs(source);
 if(items.length===1){moveTab(id,drop.index,drop.group);return;}
 const tabs=structureTabs(),rest=tabs.filter(item=>!items.includes(item));
 const target=tabs[drop.index];
 let at=rest.indexOf(target);
 if(at<0)return;
 if(drop.index>tabs.indexOf(source))at++;
 const group=drop.group||(rest[at-1]?.group===rest[at]?.group?rest[at]?.group:null);
 for(const item of items)if(!item.pinned)item.group=group;
 rest.splice(at,0,...items);orderTabs(rest);renderTabs();
}
function paneDrop(id,x,y){
 if(!(x>=0&&x<=1&&y>=0&&y<=1))return null;
 const horizontal=Math.min(x,1-x),vertical=Math.min(y,1-y);
 if(Math.min(horizontal,vertical)>.26)return shown.length===2&&shown.includes(id)?{ids:[id]}:null;
 let other=[activeTab,...shown].find(candidate=>candidate!==id&&viewers.get(candidate)?.label);
 if(!other){
  // Dragging the sole visible tab pairs it with its nearest neighbour.
  const tabs=structureTabs().filter(tab=>tab.label),index=tabs.findIndex(tab=>tab.id===id);
  other=(tabs[index-1]||tabs[index+1])?.id;
 }
 if(!other)return null;
 const side=horizontal<=vertical,before=side?x<.5:y<.5;
 return {ids:before?[id,other]:[other,id],layout:side?'side':'stack'};
}
function previewTabDrop(drag,drop,panes,strip){
 const target=$('tab-target'),ghost=$('tab-ghost');
 if(drag.paired!==drop?.paired){
  if(drag.paired)delete drag.paired.dataset.pair;
  drag.paired=drop?.paired;
  if(drag.paired)drag.paired.dataset.pair='';
 }
 drag.drop=drop;target.hidden=!drop;
 let action='';
 if(drop?.ids){
  delete target.dataset.insert;
  let {left,top,width,height}=panes;
  if(drop.layout){
   const ratio=Number($('divider').getAttribute('aria-valuenow'))/100,first=drop.ids[0]===drag.id;
   const halfGap=parseFloat(getComputedStyle($('panes')).getPropertyValue('--split-gap'))/2;
   if(drop.layout==='side'){
    if(!first)left+=width*ratio+halfGap;
    width=width*(first?ratio:1-ratio)-halfGap;
   }else{
    if(!first)top+=height*ratio+halfGap;
    height=height*(first?ratio:1-ratio)-halfGap;
   }
   action=drop.layout==='side'?'左右并排':'上下排列';
  }else action='单独查看';
  Object.assign(target.style,{left:left+5+'px',top:top+5+'px',width:width-10+'px',height:height-10+'px'});
 }else if(drop){
  target.dataset.insert='';action=drop.group?'添加到标签组':'移动标签页';
  if(verticalTabs())Object.assign(target.style,{left:strip.left+1+'px',top:drop.line-1+'px',width:strip.width-2+'px',height:'2px'});
  else Object.assign(target.style,{left:drop.line-1+'px',top:strip.top+1+'px',width:'2px',height:strip.height-2+'px'});
 }
 if(drag.action!==action){
  drag.action=action;$('drag-action').textContent=translated(action);$('drag-action').hidden=!action;
  drag.width=ghost.offsetWidth;drag.height=ghost.offsetHeight;
 }
 ghost.style.left=Math.max(4,Math.min(drag.x+12,innerWidth-drag.width-4))+'px';
 ghost.style.top=Math.max(4,Math.min(drag.y+14,innerHeight-drag.height-4))+'px';
}
function updateTabDrop(drag){
 const {x,y,id}=drag,tabs=$('tabs'),strip=tabs.getBoundingClientRect(),panes=$('panes').getBoundingClientRect();
 const vertical=verticalTabs(),tools=$('workspace-tools').getBoundingClientRect(),stacked=tools.top>=strip.bottom;
 const inDeck=vertical?(x>=0&&x<=strip.right+7&&y>=strip.top-7&&y<panes.bottom):
  (y>=0&&y<(stacked?tools.top:panes.top)&&x>=strip.left-6&&x<(stacked?panes.right:tools.left));
 drag.step=0;
 let drop;
 if(inDeck){
  const axis=vertical?'scrollTop':'scrollLeft',point=vertical?y:x;
  drag.step=point<(vertical?strip.top:strip.left)+18?-10:point>(vertical?strip.bottom:strip.right)-18?10:0;
  if(drag.step&&!drag.scroll&&(vertical?tabs.scrollHeight>tabs.clientHeight:tabs.scrollWidth>tabs.clientWidth)){
   drag.scroll=requestAnimationFrame(()=>{
    drag.scroll=null;
    const previous=tabs[axis];tabs[axis]+=drag.step;
    if(previous!==tabs[axis])updateTabDrop(drag);
   });
  }
  drop=tabStripDrop(id,point,strip,vertical);
 }else if(viewers.get(id)?.label)drop=paneDrop(id,(x-panes.left)/panes.width,(y-panes.top)/panes.height);
 previewTabDrop(drag,drop,panes,strip);
}
document.addEventListener('pointermove',event=>{
 const drag=tabDrag;
 if(!drag||drag.pointer!==event.pointerId)return;
 if(drag.tracksButtons&&!(event.buttons&1)){cancelTabDrag();return;}
 if(!drag.started){
  if(Math.hypot(event.clientX-drag.x,event.clientY-drag.y)<5)return;
  drag.started=true;
  drag.button.parentElement.dataset.dragging='';
  const context=viewers.get(drag.id);
  $('drag-name').textContent=tabLabel(context)+' · '+locationName(connectionFor(context.session));
  $('tab-drag').hidden=false;
  // Transfer capture to the overlay so release won't activate the dragged tab.
  $('tab-drag').setPointerCapture(event.pointerId);
 }
 drag.x=event.clientX;drag.y=event.clientY;
 updateTabDrop(drag);
});
function finishTabDrag(event){
 if(!tabDrag)return;
 if(tabDrag.started&&(tabDrag.x!==event.clientX||tabDrag.y!==event.clientY)){
  tabDrag.x=event.clientX;tabDrag.y=event.clientY;
  updateTabDrop(tabDrag);
 }
 const {id,drop}=tabDrag;cancelTabDrag();
 if(drop?.ids)setTabLayout(drop.ids,id,drop.layout);
 else if(drop)moveDroppedTabs(id,drop);
}
document.addEventListener('pointerup',event=>{
 if(tabDrag?.pointer===event.pointerId)finishTabDrag(event);
});
// If another button remains pressed WebKit emits mouseup for the left
// button but defers pointerup. Do not leave a drop overlay over both panes.
document.addEventListener('mouseup',event=>{
 if(event.button===0&&tabDrag?.mouse)finishTabDrag(event);
});
document.addEventListener('pointercancel',event=>{if(event.pointerId===tabDrag?.pointer)cancelTabDrag();});
$('tab-drag').onlostpointercapture=cancelTabDrag;
