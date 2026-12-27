"use strict";
// A modal edits an export snapshot. It never seeks the live judge or rewrites practice settings.
const VideoPanel=(()=>{
  const choices={vMode:"auto",vLayout:"clean",vSize:"1080",vFps:"60",vRange:"whole"};
  const widths={1080:1920,1440:2560,2160:3840};
  let dialog, lastSong, lastMode, max, here, low, high, busy=false, timer, previewFrame, marks;
  let job=null, showJob=false, sideChoice=[true,true];
  const pad=n=>String(n).padStart(2,"0");
  function format(ms){
    return pad(Math.floor(ms/60000))+":"+pad(Math.floor(ms/1000)%60)+"."+String(ms%1000).padStart(3,"0");
  }
  function readTime(value){
    const m=/^(?:(\d+):)?(\d+)(?:[.,](\d{1,3}))?$/.exec(value.trim().replace("：",":"));
    if(!m||(m[1]&&+m[2]>=60))return NaN;
    return ((+m[1]||0)*60+ +m[2])*1000+Number((m[3]||"").padEnd(3,"0"));
  }
  function mark(start){
    if(!chart||state==="loading")return;
    const point=Math.round(Math.max(0,pos())*1000);
    if(marks?.song!==current)marks={song:current};
    if(start){
      marks.low=point;
      if(point>=marks.high)delete marks.high;
    }else{
      if(point<=(marks.low??0)){tip("终点须晚于起点");return;}
      marks.high=point;
    }
    tip("已标记"+(start?"起点":"终点")+"　"+format(point)+"　·　Ctrl+E 导出",1800);
  }
  function press(id,value){
    choices[id]=value;
    for(const b of $(id).children)b.setAttribute("aria-pressed",String(value===b.dataset.value));
  }
  function select(id,value){
    press(id,value);
    if(id==="vLayout"){
      if(value==="clean"){$("vCover").checked=$("vScore").checked=false;}
      else{
        if(!sideChoice.some(Boolean))sideChoice=[true,true];
        [$("vCover").checked,$("vScore").checked]=sideChoice;
      }
    }
    draw();
  }
  function sides(){
    sideChoice=[$("vCover").checked,$("vScore").checked];
    if(choices.vLayout!=="ui")press("vLayout",sideChoice.some(Boolean)?"stage":"clean");
    draw();
  }
  function preview(at){
    const v=$("videoPreview");
    v.classList.toggle("fullUI",choices.vLayout==="ui");
    $("vSleeve").hidden=!$("vCover").checked;
    $("vResults").hidden=!$("vScore").checked;
    $("vResults").querySelector("strong").textContent=at===here&&choices.vMode===mode?rate.toFixed(4)+"%":"— %";
    const t=at/1000;
    const opt={viewport:{width:450,height:450},skin:$("noteSkin").value,decor:false,
      jacket:image,brightness:+$("brightness").value,center:"off",rotateStars:$("rotate").checked,
      sensors:$("zones").checked,labels:$("labels").checked,slideTiming:+$("slideTiming").value};
    if(choices.vMode==="ai"&&chart.aiHands){
      opt.aiHands=chart.aiHands;
      opt.handTrails=$("handTrails").checked;
    }
    View.render($("vRing"),chart,t,+$("flow").value,+$("size").value,+$("touch").value,opt);
  }
  function drawBins(){
    const c=$("vBins"),ctx=c.getContext("2d"),w=c.width,h=c.height;
    const start=w*low/max, end=w*high/max;
    const bars=Array(160).fill(0);
    for(const n of chart.notes)bars[Math.max(0,Math.min(159,Math.floor(n.t*1000/max*160)))]++;
    const peak=Math.max(1,...bars),step=w/bars.length;
    const accent=getComputedStyle(panel).getPropertyValue("--accent");
    ctx.clearRect(0,0,w,h);
    ctx.fillStyle=accent;ctx.globalAlpha=.105;ctx.fillRect(start,0,end-start,h);ctx.globalAlpha=1;
    for(let i=0;i<bars.length;i++){
      const height=5+Math.sqrt(bars[i]/peak)*(h-12),x=i*step;
      ctx.fillStyle=x>=start&&x<end?accent:"#6b7074";
      ctx.fillRect(x,(h-height)/2,step*.64,height);
    }
    $("vPlayhead").style.left=(100*here/max)+"%";
    for(const [id,ms] of [["vIn",low],["vOut",high]]){
      const el=$(id);
      el.max=max;el.value=ms;el.setAttribute("aria-valuetext",format(ms));
    }
    $("vStart").value=format(low);$("vEnd").value=format(high);
    $("vHereIn").disabled=here>=high;
    $("vHereOut").disabled=here<=low;
  }
  function options(){
    const whole=choices.vRange==="whole",tail=whole||high===max;
    return {mode:choices.vMode,height:+choices.vSize,fps:+choices.vFps,
      ui:choices.vLayout==="ui",cover:$("vCover").checked,score:$("vScore").checked,
      results:tail&&$("vOutro").checked,music:$("vMusic").checked,sfx:$("vSfx").checked,
      start:whole?null:low/1000,end:tail?null:high/1000};
  }
  function message(text,error=false){
    $("vHint").textContent=text;
    $("vHint").toggleAttribute("data-error",error);
  }
  function draw(at){
    const p=options(), whole=p.start===null, tail=p.end===null;
    if(!tail)$("vOutro").checked=false;
    $("vCut").hidden=whole;
    if(!whole)drawBins();
    $("vOutro").disabled=!tail;
    $("vOutroOption").title=tail?"音乐和音效结束后，保留 4.5 秒结算画面":"截到曲尾才能包含结算";
    const width=widths[p.height], duration=whole?"全曲 "+stamp(max/1000):format(high-low);
    $("vSummary").textContent="MP4　"+width+" × "+p.height+"　"+p.fps+" FPS　"+duration+(p.results?" + 结算":"");
    const silent=!(p.sfx&&+$("noteVolume").value||p.music&&+$("volume").value);
    $("vAudioHint").textContent=silent?"静音":p.music&&!+$("volume").value?"音乐音量为 0":
      p.sfx&&!+$("noteVolume").value?"音效音量为 0":p.sfx?$("hitLayer").selectedOptions[0].text:"";
    const tips=["原速导出"];
    if(whole)tips.push("含片头和尾音");
    else tips.push("播放时按 [ 和 ] 标记起止点");
    if(!tail)tips.push("截到曲尾可选结算");
    if(p.height===2160||p.fps>60)tips.push("高规格视频需要更长时间");
    message(tips.join(" · "));
    const point=here>0&&here<max?here:Math.max(0,chart.notes[0].t*1000-160);
    cancelAnimationFrame(previewFrame);
    previewFrame=requestAnimationFrame(()=>preview(at??(whole?point:Math.max(low,Math.min(high,point)))));
  }
  function trim(isStart,ms,drag=false){
    if(drag)ms=isStart?Math.max(0,Math.min(high-1,ms)):Math.min(max,Math.max(low+1,ms));
    if(!Number.isFinite(ms)||ms<0||ms>max||(isStart?ms>=high:ms<=low)){
      message("请输入有效时间，如 01:23.450 或 83.45，终点须晚于起点",true);
      return false;
    }
    if(isStart)low=ms;else high=ms;
    draw(ms);
    return true;
  }
  function showSettings(){
    showJob=false;
    $("videoOpen").removeAttribute("data-ready");
    $("videoOpen").querySelector("span").textContent="导出视频";
    $("videoTrack").textContent=chart.title+"　"+$("wingLevel").textContent;
    $("videoSetup").hidden=false;$("vJob").hidden=true;
    $("vStartJob").disabled=false;
    if(lastSong!==current){
      lastSong=current;
      low=0;high=max;
      press("vRange","whole");
      $("vMusic").checked=!!audioData;
      $("vSfx").checked=$("sfx").checked;
      $("vOutro").checked=false;
    }
    if(marks?.song===current){
      low=Math.min(max-1,marks.low??0);high=Math.min(max,marks.high??max);
      press("vRange","clip");marks=null;
    }
    if(lastMode!==mode){
      lastMode=mode;
      press("vMode",mode==="ai"?"ai":"auto");
    }
    $("vMusic").disabled=!audioData;
    if(image)$("vJacket").src=image.src;else $("vJacket").removeAttribute("src");
    $("vJacket").hidden=!image;
    low=Math.min(max-1,low);high=Math.min(max,high);
    draw();
  }
  async function open(){
    if(!chart||state==="loading"||dialog.open)return;
    if(!busy&&(playing||arrow?.active))await pause();
    // Export runs at native tempo even while practising with a different speed.
    max=Math.round(Math.max(chart.judgeEnd,chart.combos.at(-1)+.95,
      audioData?audioData.duration-offset("audioOffset"):0)*1000);
    here=Math.min(max,Math.max(0,Math.round(pos()*1000)));
    if(showJob&&job&&(busy||marks?.song!==current))display(job);else showSettings();
    dialog.showModal();
  }
  const api=(action,payload={})=>send({op:"video",action,...payload});
  function display(status){
    const {stage,state,progress,options:p}=status;
    busy=state==="running";
    const done=state==="done", pct=Math.floor(progress*100);
    $("videoOpen").toggleAttribute("data-busy",busy);
    $("videoOpen").toggleAttribute("data-ready",done);
    $("videoOpen").querySelector("span").textContent=busy?"导出 "+pct+"%":done?"导出完成":"导出视频";
    $("videoTrack").textContent=status.title;
    $("videoSetup").hidden=true;$("vJob").hidden=false;
    const fast=busy&&stage==="生成视频"&&status.hardware;
    $("vPhase").textContent=fast?stage+" · 显卡加速":stage;
    $("vPhase").toggleAttribute("data-error",state==="error");
    $("vPercent").textContent=busy||done?pct+"%":"";
    $("vProgress").value=progress;
    $("vProgress").hidden=!busy&&!done;
    $("vCancel").hidden=$("vMinimise").hidden=!busy;
    $("vNew").hidden=busy;$("vReveal").hidden=!done;
    $("vNew").textContent=done?"继续导出":"返回设置";
    const meta=[p.mode==="ai"?"AI":"自动",widths[p.height]+" × "+p.height,p.fps+" FPS"];
    if(status.duration)meta.push(format(Math.round(status.duration*1000)));
    $("vDetail").textContent=status.error||meta.join("　·　");
    const eta=status.eta>0?"预计还需 "+stamp(status.eta)+"　·　":"";
    const speed=status.factor>0&&status.frame<status.frames?"生成速度 "+status.factor.toFixed(2)+"×　·　":"";
    $("vFile").textContent=busy?speed+eta+"可收起窗口继续使用播放器":status.path||"";
  }
  function receive(status){
    clearTimeout(timer);
    if(status.state==="idle")return;
    const finished=busy&&status.state!=="running";
    job=status;showJob=true;display(job);
    if(busy)timer=setTimeout(poll,450);
    else if(finished&&!dialog.open)tip(status.stage+" · 点击导出视频查看",5000);
  }
  async function poll(){
    try{receive(await api("status"));}catch(err){tip(err.message);}
  }
  async function start(){
    if(busy)return;
    if(choices.vRange==="clip"){
      const a=readTime($("vStart").value),b=readTime($("vEnd").value);
      if(!(a>=0&&a<b&&b<=max)){message("请检查起点和终点，支持分:秒.毫秒或秒数",true);return;}
      low=a;high=b;
    }
    $("vStartJob").disabled=true;
    try{
      receive(await api("start",{options:options(),settings:snapshotSettings()}));
    }catch(err){
      $("vStartJob").disabled=false;
      message(err.message,true);
    }
  }
  function bind(){
    dialog=$("videoDialog");
    $("videoOpen").hidden=$("resultVideo").hidden=false;
    $("videoOpen").onclick=$("resultVideo").onclick=()=>open().catch(e=>tip(e.message));
    $("videoClose").onclick=$("vMinimise").onclick=()=>dialog.close();
    $("vNew").onclick=async()=>{
      if(playing||arrow?.active)await pause();
      here=Math.min(max,Math.max(0,Math.round(pos()*1000)));
      showSettings();
    };
    $("vCancel").onclick=async()=>{
      $("vCancel").disabled=true;
      try{receive(await api("cancel"));}
      catch(err){$("vDetail").textContent=err.message;}
      finally{$("vCancel").disabled=false;}
    };
    $("vReveal").onclick=()=>api("reveal").catch(err=>$("vDetail").textContent=err.message);
    $("vStartJob").onclick=start;
    for(const [id,value] of Object.entries(choices)){
      press(id,value);
      for(const b of $(id).children)b.onclick=()=>select(id,b.dataset.value);
    }
    $("vCover").onchange=$("vScore").onchange=sides;
    for(const id of ["vMusic","vSfx","vOutro"])$(id).onchange=()=>draw();
    for(const [id,isStart] of [["vStart",true],["vEnd",false]]){
      const el=$(id);
      el.onfocus=()=>el.select();
      el.onchange=()=>trim(isStart,readTime(el.value));
      el.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();el.blur();}};
    }
    $("vHereIn").onclick=()=>trim(true,here);
    $("vHereOut").onclick=()=>trim(false,here);
    $("vToEnd").onclick=()=>trim(false,max);
    $("vIn").oninput=e=>trim(true,+e.target.value,true);
    $("vOut").oninput=e=>trim(false,+e.target.value,true);
    $("vTrimBar").onpointerdown=e=>{
      if(e.target.tagName==="INPUT")return;
      const bounds=$("vTrimBar").getBoundingClientRect();
      const ms=Math.round(max*(e.clientX-bounds.left)/bounds.width);
      trim(ms<(low+high)/2,ms,true);
    };
    poll();
  }
  return {bind,mark};
})();
