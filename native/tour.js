// This deck belongs to the desktop shell. Reading it never requires a viewer,
// an SSH connection or a running analysis. Examples open only on request.
let guideSeen=false;
(()=>{
 const dialog=$('guide'),deck=$('guide-steps'),topic=$('guide-topic');
 const next=$('guide-next'),back=$('guide-back'),action=$('guide-action'),prompt=$('guide-prompt');
 const shortcuts={
  library:['analysis','打开脚本库'],
  servers:['servers','配置服务器'],plugins:['software','插件管理…'],
  water:['droplet','打开水层示例'],paths:['path','打开路径示例'],events:['coordination','打开配位示例'],
  copy:['copy','复制指令'],co:['plot','打开 CO 示例']
 };
 const scriptTask='请写一个可导入 Atom Lens 的 co_distance.py，使用 trajectory 模式和 Python 标准库。当前选中两个碳原子。对每帧用 atomlens_analysis.distance(frame, *frame["selection"]) 计算最近镜像 C–C 距离（Å），晶胞正交且轴对齐，X、Y 周期，Z 非周期。第一张图用 ctx.line，以 frame["info"]["time_fs"] 作横轴，links 始终用 frame["number"]。时间不全时整条曲线改用原帧号。请测试跨边界、非连续帧号和缺失时间，返回单个 .py 文件，不自动安装或运行。';
 let index=0,revision=0;
 function setAction(icon,label){
  action.querySelector('use').setAttribute('href','#i-'+icon);
  action.querySelector('span').textContent=translated(label);
 }
 function showCard(position){
  const card=deck.children[position];
  if(!card)return;
  const direction=Math.sign(position-index);
  index=position;
  revision++;
  for(const item of deck.children)item.hidden=item!==card;
  topic.value=card.id;
  $('guide-count').textContent=(index+1)+' / '+deck.children.length;
  back.hidden=index===0;
  next.textContent=translated(index===deck.children.length-1?'完成':'下一步');
  const shortcut=shortcuts[card.dataset.action];
  action.hidden=!shortcut;
  if(shortcut)setAction(...shortcut);
  prompt.hidden=true;prompt.value='';
  deck.scrollTop=0;
  if(dialog.open&&direction&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
   card.animate([{opacity:.55,transform:'translateX('+direction*6+'px)'},{opacity:1,transform:'none'}],
    {duration:145,easing:'ease-out'});
  }
  if(document.activeElement===topic||document.activeElement?.hidden)next.focus({preventScroll:true});
 }
 async function copyTask(){
  const page=revision,task=window.atomLensScriptPrompt(translated(scriptTask));
  try{
   await navigator.clipboard.writeText(task);
   if(dialog.open&&page===revision)setAction('check','已复制');
  }catch{
   // With no Clipboard API the entire instruction stays selectable.
   if(!dialog.open||page!==revision)return;
   prompt.value=task;prompt.hidden=false;prompt.focus();prompt.select();
  }
 }
 action.onclick=()=>{
  const key=deck.children[index].dataset.action;
  if(key==='copy')return copyTask();
  dialog.close();
  if(key==='servers')return window.atomLensShowServers();
  if(key==='plugins')return window.atomLensShowPlugins();
  if(key==='library')return window.atomLensScripts(activeViewer());
  if(key)return openExample(key,action);
 };
 topic.onchange=()=>showCard(topic.selectedIndex);
 back.onclick=()=>showCard(index-1);
 next.onclick=()=>index===deck.children.length-1?dialog.close():showCard(index+1);
 $('guide-skip').onclick=()=>dialog.close();
 dialog.addEventListener('keydown',event=>{
  if(event.defaultPrevented||event.isComposing||event.metaKey||event.ctrlKey||event.altKey||
     event.target===topic||event.target===prompt)return;
  if(!['ArrowLeft','ArrowRight'].includes(event.key))return;
  event.preventDefault();event.stopPropagation();
  if(!event.repeat)showCard(index+(event.key==='ArrowLeft'?-1:1));
 });
 dialog.addEventListener('close',()=>{
  if(guideSeen)return;
  guideSeen=true;
  api('guide',{dismiss:true}).catch(error=>{guideSeen=false;showError(error);});
 });
 window.atomLensGuide=()=>{
  if(dialog.open)return;
  closeTools();
  const platform=windowsBridge?'windows':'mac';
  for(const note of deck.querySelectorAll('[data-os]'))note.hidden=note.dataset.os!==platform;
  for(const key of deck.querySelectorAll('.guide-cmd'))key.textContent=windowsBridge?'Ctrl':'⌘';
  $('guide-alt').textContent=windowsBridge?'Alt':'Option';
  topic.replaceChildren(...Array.from(deck.children,(card,i)=>
   new Option((i+1)+'  '+card.querySelector('h3').textContent,card.id)));
  showCard(0);
  dialog.showModal();
  next.focus({preventScroll:true});
 };
})();
