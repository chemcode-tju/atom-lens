// The workspace opens a file, the browser changes directories, and scripts
// change the input source. Only the workspace can start a new connection.
const locationMenu=$('open-location'),locationField=$('location-search');
let locationPicker=null;
const hostSorter=new Intl.Collator(undefined,{numeric:true,sensitivity:'base'});
function hostKeywords(...values){
 return values.filter(Boolean).join(' ').normalize('NFKC').toLowerCase();
}
function hostFilter(query){
 const terms=hostKeywords(query).trim().split(/\s+/);
 return keywords=>terms.every(word=>keywords.includes(word));
}
function endpoint(profile){
 return profile.host+(profile.port?':'+profile.port:'');
}
function connectionLabel(connection=currentConnection()){
 const profile=connection.profile;
 if(!connection.remote)return translated(localLabel);
 const host=endpoint(profile||connection);
 const name=profile?.name;
 return (name&&name!==profile.host?name+' ('+host+')':host)+(profile?.sftp?' · SFTP':'');
}
function needsSwitcher(sources,script=false){
 if(sources.length>3||window.innerWidth<=540)return true;
 const labels=sources.map(locationName);
 // Reserve room for the heading, button padding and (in scripts) file icons.
 const width=labels.reduce((total,text)=>total+text.length*8+(script?44:24),6);
 return labels.some(text=>text.length>13)||width>Math.min(script?270:395,window.innerWidth*.52);
}
function renderLocations(container,session,sources=state.connections,select=openPicker){
 const script=container===$('script-locations');
 const compact=needsSwitcher(sources,script);
 const active=sources.find(item=>item.session===session);
 const focused=Array.from(container.children).find(item=>item===document.activeElement);
 container.onkeydown=navigateLocations;
 container.dataset.compact=String(compact);
 const buttons=(compact&&active?[active]:sources).map(connection=>{
  const button=document.createElement('button'),label=document.createElement('span');
  button.value=connection.session;button.title=connectionLabel(connection);
  button.setAttribute('data-no-i18n','');
  label.textContent=locationName(connection);
  if(script||compact)button.append(fileIcon(connection.remote?'servers':'folder'));
  button.append(label);
  if(compact){
   button.append(fileIcon('chevron-down'));
   button.setAttribute('aria-label',translated(script?'数据来源':'打开位置')+' · '+button.title);
   button.setAttribute('aria-haspopup','dialog');button.setAttribute('aria-controls','open-location');
   button.setAttribute('aria-expanded',String(locationMenu.open&&locationPicker?.anchor===container));
   button.onclick=()=>openLocationMenu(container,session,select);
   button.onkeydown=event=>{if(event.key==='ArrowDown'){event.preventDefault();button.click();}};
  }else{
   button.setAttribute('aria-pressed',String(connection.session===session));
   button.onclick=()=>select(connection.session);
  }
  return button;
 });
 container.replaceChildren(...buttons);
 if(focused)(buttons.find(item=>item.value===focused.value)||buttons[0])?.focus();
}
function navigateLocations(event){
  const strip=event.currentTarget;
  if(strip.dataset.compact==='true'||event.altKey||event.ctrlKey||event.metaKey||
     !['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
  const buttons=Array.from(strip.children);
  if(!buttons.length)return;
  event.preventDefault();
  const next=buttons.indexOf(event.target)+(event.key==='ArrowRight'?1:-1);
  const index=event.key==='Home'?0:event.key==='End'?buttons.length-1:(next+buttons.length)%buttons.length;
  buttons[index].focus();
}
function locationChoices(picker){
 const connected=state.connections.map(connection=>({
  key:connection.session,remote:connection.remote,profile:connection.profile||connection,
  name:connection.remote?(connection.profile?.name||connection.host):translated(localLabel),
  title:connectionLabel(connection),saved:false
 }));
 const saved=picker.profiles.filter(profile=>!state.connections.some(c=>c.remote&&(
  c.profile?.id===profile.id||matchesProfile(profile,c.profile)))).map(profile=>({
   key:'saved:'+profile.id,remote:true,profile,name:profile.name||profile.host,
   title:connectionLabel({remote:true,profile}),saved:true
  }));
 const compare=(a,b)=>hostSorter.compare(a.name,b.name)||hostSorter.compare(a.title,b.title);
 // Keep the current source visible even when its name sorts far down the list.
 const rank=item=>item.key===picker.session?0:item.remote?2:1;
 if(connected.length>3||saved.length)connected.sort((a,b)=>rank(a)-rank(b)||compare(a,b));
 return connected.concat(saved.sort(compare));
}
function locationRow(item,index,detailed,picker){
 const button=document.createElement('button'),label=document.createElement('span');
 button.setAttribute('data-no-i18n','');button.value=item.key;button.title=item.title;
 button.id='location-row-'+index;button.dataset.remote=String(item.remote);
 button.dataset.saved=String(item.saved);
 button.append(fileIcon(item.remote?'servers':'folder'));
 const address=item.remote?endpoint(item.profile):'';
 label.textContent=detailed?item.name:item.title;
 if(detailed&&item.remote){
  const detail=[address!==item.name?address:'',item.profile.sftp?'SFTP':''].filter(Boolean).join(' · ');
  if(detail){
   const subtitle=document.createElement('small');subtitle.textContent=detail;label.append(subtitle);
  }
 }
 button.append(label);
 if(item.saved){
  button.append(fileIcon('arrow-right'));
  button.setAttribute('aria-label',translated('连接服务器')+' · '+item.title);
 }else if(item.key===picker.session){
  button.setAttribute('aria-current','true');button.append(fileIcon('check'));
 }
 button.onclick=()=>{
  if(!locationMenu.open||locationPicker!==picker)return;
  locationMenu.close();
  if(item.saved)return openServerSettings(item.profile.id);
  if(connectionFor(item.key))return picker.select(item.key);
 };
 button.hostKeywords=hostKeywords(item.name,item.title,item.profile.host,item.profile.port,item.remote?'':localLabel);
 button.hostName=hostKeywords(item.name);
 return button;
}
function filterLocations(){
 const picker=locationPicker,query=hostKeywords(locationField.value).trim(),match=hostFilter(query);
 let connected=0,saved=0;
 const matches=[];
 for(const button of picker.buttons){
  button.hidden=!match(button.hostKeywords);
  if(!button.hidden){
   matches.push(button);
   if(button.dataset.saved==='true')saved++;
   else connected++;
  }
 }
 picker.matches=matches;
 const exact=matches.filter(button=>button.hostName===query);
 picker.suggestion=!query?matches.find(button=>button.value===picker.session):
    exact.length===1?exact[0]:matches.length===1?matches[0]:null;
 $('location-saved').hidden=!saved;
 $('location-online').hidden=!connected||!saved;
 $('location-empty').hidden=!!(connected+saved);
 $('location-count').textContent=String(connected+saved);
 $('location-options').scrollTop=0;
}
function renderLocationMenu(){
 const picker=locationPicker,choices=locationChoices(picker);
 const detailed=choices.length>3||needsSwitcher(state.connections)||choices.some(choice=>choice.saved);
 const hadSearch=!$('location-filter').hidden;
 $('location-filter').hidden=!detailed;
 $('location-title').hidden=detailed;
 $('location-manage').hidden=!picker.workspace;
 locationMenu.dataset.detailed=String(detailed);
 if(!detailed)locationField.value='';
 const focused=picker.buttons.find(item=>item===document.activeElement);
 picker.buttons=choices.map((item,index)=>locationRow(item,index,detailed,picker));
 const online=$('location-online'),saved=$('location-saved');
 const buttons=picker.buttons;
 $('location-options').replaceChildren(online,...buttons.filter(b=>b.dataset.saved==='false'),saved,...buttons.filter(b=>b.dataset.saved==='true'));
 filterLocations();
 if(!locationMenu.open)return;
 positionLocationMenu();
 if(!hadSearch&&detailed)locationField.focus();
 else if(focused||!detailed&&hadSearch)focusLocation(focused?.value||picker.session);
}
function focusLocation(value){
 const buttons=locationPicker.matches;
 const button=buttons.find(item=>item.value===value)||buttons[0];
 if(button){button.focus({preventScroll:true});button.scrollIntoView({block:'nearest'});}
 else locationField.focus();
}
function positionLocationMenu(){
 const {anchor}=locationPicker,rect=anchor.getBoundingClientRect();
 const left=anchor===$('new-tab')?rect.left:rect.right-locationMenu.offsetWidth;
 const height=locationMenu.offsetHeight;
 const above=rect.bottom+height+11>window.innerHeight&&rect.top>window.innerHeight-rect.bottom;
 const top=above?rect.top-height-5:rect.bottom+5;
 locationMenu.style.left=Math.max(6,Math.min(left,window.innerWidth-locationMenu.offsetWidth-6))+'px';
 locationMenu.style.top=Math.max(6,Math.min(top,window.innerHeight-height-6))+'px';
}
function locationTrigger(anchor){
 return anchor===$('desktop-host')||anchor===$('new-tab')?anchor:anchor.querySelector('[aria-haspopup]');
}
function openLocationMenu(anchor,session,select,workspace=false){
 if(locationMenu.open)return;
 const picker=locationPicker={anchor,session,select,workspace,profiles:workspace?savedProfiles:[],buttons:[]};
 locationField.value='';
 renderLocationMenu();
 locationTrigger(anchor)?.setAttribute('aria-expanded','true');
 locationMenu.showModal();positionLocationMenu();
 if(!$('location-filter').hidden)locationField.focus();
 else focusLocation(session);
 // Read saved addresses locally. Opening this menu must never start SSH.
 if(workspace)api('profiles').then(result=>{
  if(!locationMenu.open||locationPicker!==picker)return;
  readProfiles(result);
  if(JSON.stringify(savedProfiles)===JSON.stringify(picker.profiles))return;
  picker.profiles=savedProfiles;renderLocationMenu();
 }).catch(error=>{if(locationMenu.open&&locationPicker===picker)showError(error);});
}
function showLocations(event){
 event.preventDefault();
 if(locationMenu.open)return;
 dismissTabMenu();allowStartupFocus=false;++pickerGeneration;
 const trigger=event.currentTarget===$('desktop-host')?$('desktop-host'):$('new-tab');
 openLocationMenu(trigger,currentConnection().session,openPicker,true);
}
$('new-tab').onclick=event=>event?.altKey?showLocations(event):event?.shiftKey?openPicker(currentConnection().session):openHomeTab();
$('new-tab').oncontextmenu=showLocations;
$('new-tab').onkeydown=event=>{if(event.key==='ArrowDown')showLocations(event);};
locationMenu.addEventListener('close',()=>{
 if(locationMenu.open||!locationPicker)return;
 locationTrigger(locationPicker.anchor)?.setAttribute('aria-expanded','false');
 locationPicker=null;
});
$('location-manage').onclick=()=>{locationMenu.close();openServerSettings(null,locationField.value);};
locationField.oninput=filterLocations;
locationMenu.onclick=event=>{if(event.target===locationMenu)locationMenu.close();};
locationMenu.onkeydown=event=>{
 if(event.isComposing||event.metaKey||event.ctrlKey||event.altKey)return;
 const searching=event.target===locationField,key=event.key;
 if(key==='Escape'&&locationField.value){
  event.preventDefault();locationField.value='';filterLocations();locationField.focus();return;
 }
 const {matches:buttons,suggestion}=locationPicker;
 if(searching&&key==='Enter'){
  event.preventDefault();
  if(suggestion)suggestion.click();
  else if(buttons.length)focusLocation(buttons[0].value);
  return;
 }
 if(!['ArrowUp','ArrowDown'].includes(key)&&(searching||!['Home','End'].includes(key)))return;
 event.preventDefault();
 if(!buttons.length)return;
 const start=buttons.indexOf(event.target);
 const index=key==='Home'?0:key==='End'?buttons.length-1:start<0?(key==='ArrowUp'?buttons.length-1:0):
     (start+buttons.length+(key==='ArrowUp'?-1:1))%buttons.length;
 focusLocation(buttons[index].value);
};
window.addEventListener('resize',()=>{
 if(!state)return;
 if($('browser-dialog').open&&needsSwitcher(state.connections)!==($('browser-locations').dataset.compact==='true')){
  renderLocations($('browser-locations'),browserSession);
 }
 window.atomLensResizeSources?.();
 if(locationMenu.open){
  if(!locationTrigger(locationPicker.anchor))locationMenu.close();
  else positionLocationMenu();
 }
});
