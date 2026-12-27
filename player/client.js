"use strict";
// OrbitChart owns the canvas. The bridge translates the live Python judge stream.
const $ = id => document.getElementById(id);
const ring = $("ring"), panel = $("previewCard");
const ws = new WebSocket(new URL("events", location.href.replace("http:", "ws:")));
const gradeNames = ["CRITICAL PERFECT", "PERFECT", "GREAT", "GOOD", "MISS"];
const categories = ["TAP", "HOLD", "TOUCH", "SLIDE", "BREAK"];
const levels = ["", "EASY", "BASIC", "ADVANCED", "EXPERT", "MASTER", "Re:MASTER", "宴"];
const playModes = {auto:"自动",manual:"手动",ai:"AI"};
// Keep filter groups compact, but show whole chart constants to one decimal.
const levelText=value=>/^\d+$/.test(value)?value+".0":value;
const bucket = n => n.br ? "BREAK" : n.kind.endsWith("hold") ? "HOLD" : n.kind==="star" ? "TAP" : n.kind.toUpperCase();
const grade = g => g===0 ? 0 : g<=2 ? 1 : g<=5 ? 2 : g-3;
let chart, plan, mode="auto", preferred="auto", state="loading", time=0, origin=0, sound, source;
let musicBus,percussion,lastPos=0,sampleNames=[];
let master, countIn, seeking=null, backgroundTimer=null, lastPaint=0;
let playing=false, muted=false, audioData=null, image=null, lastFrame=0;
const artwork=["art","ambient","wingArt","resultArt"].map($);
const reducedMotion=matchMedia("(prefers-reduced-motion: reduce)");
let coverFade=null;
let combo=0, totals, hits, grades, breakCritical=0, breakPerfect=0, refresh=true, tipTimer, current=0, epoch=0, pending=false;
let rate=0, remain=101;
let playRate=1,reverseData=null,arrow=null;
const practiceRate=()=>+$("speed").value;
const held = new Map();
const hitTest = document.createElement("canvas").getContext("2d");
let sensors=[];
const requests=[];
const clock = () => performance.now()/1000;
const stamp = x => new Date(1000*Math.max(0,x)).toISOString().slice(14,19);
function offset(id){
  return Math.max(-300,Math.min(300,Math.round(+$(id).value||0)))/1000;
}
function audioNow(){
  // Estimate the sample currently leaving the device, not the one being mixed ahead.
  const stamp=sound.getOutputTimestamp?.();
  const age=stamp?clock()-stamp.performanceTime/1000:Infinity;
  if(stamp?.contextTime>0&&age>=-.01&&age<.25)
    return Math.min(sound.currentTime,stamp.contextTime+age);
  return sound.currentTime-(sound.outputLatency||0)-(sound.baseLatency||0);
}
function pos(){
  if(!playing)return time;
  const now=(audioNow()-origin)*playRate;
  lastPos=playRate<0?Math.min(lastPos,now):Math.max(lastPos,now);
  return clampTime(lastPos);
}
const clampTime=t=>Math.max(chart.start,Math.min(chart.duration,t));
const judgeDelay=()=>mode==="manual"?offset("judgeOffset")*playRate:0;
function tip(text,ms=3000) {
  clearTimeout(tipTimer);
  $("notice").textContent=text;
  $("notice").hidden=false;
  tipTimer=setTimeout(()=>$("notice").hidden=true,ms);
}
function send(data) {
  return new Promise((resolve,reject)=>{
    if(ws.readyState!==1){reject(Error("本地连接已关闭"));return;}
    ws.send(data instanceof Uint8Array?data:JSON.stringify(data));
    requests.push([resolve,reject]);
  });
}
ws.onmessage=evt=>{
  const r=JSON.parse(evt.data);
  if(!requests.length){init(r).catch(fail);return;}
  const [ok,bad]=requests.shift();
  if(r.error) bad(Error(r.error)); else ok(r);
};
ws.onclose=()=>{
  playing=false;syncBackground();
  stopSound();
  for(const [,reject] of requests.splice(0)) reject(Error("本地连接已关闭"));
  tip("已断开连接，请重新启动 MAIVERSE",60000);
};
function fail(e) {
  console.error(e); playing=false; stopSound(); state=chart?"paused":"loading";
  update(); tip(String(e.message||e),7000);
}
function clearPlan(){
  const count=chart.notes.length;
  plan={times:[],timing:[],combos:[],grades:new Uint8Array(count),
    judged:new Float64Array(count).fill(Infinity),scoreTimes:new Float64Array(count).fill(Infinity),
    directions:new Int8Array(count),progress:Array(count),tracks:[]};
  for(let i=0;i<count;i++){
    const n=chart.notes[i];
    if(n.kind==="slide")plan.progress[i]=chart.paths[n.shapes[0]].map(()=>[]);
  }
  combo=0;rate=0;remain=chart.ceiling;hits=categories.map(()=>0);grades=gradeNames.map(()=>0);
  breakCritical=breakPerfect=0;
  $("delta").textContent=""; stats(0);
}
const noteRows=Array.from($("noteCounts").children, row=>{
  const value=document.createElement("b"), total=document.createElement("span");
  row.querySelector("dd").append(value," / ",total);
  return {value,total,row};
});
const gradeRows=gradeNames.map(name=>{
  const row=document.createElement("div"), dt=document.createElement("dt"), dd=document.createElement("dd");
  dt.textContent=name;row.append(dt,dd);$("handGrades").append(row);return dd;
});
function stats(value) {
  $("rateNumber").textContent=value.toFixed(4);
  noteRows.forEach(({value,row},i)=>{
    value.textContent=hits[i];
    row.style.setProperty("--judged",100*hits[i]/(totals[i]||1)+"%");
  });
  OrbitUI.timing(plan.timing);
  gradeRows.forEach((dd,i)=>dd.textContent=grades[i]);
  $("breakCritical").textContent=breakCritical;
  $("breakPerfect").textContent=breakPerfect;
}
// Results are a snapshot of the final judge feed, including any seek/replay.
const Results=(()=>{
  const ranks=[[100.5,"SSS+"],[100,"SSS"],[99.5,"SS+"],[99,"SS"],[98,"S+"],[97,"S"],
    [94,"AAA"],[90,"AA"],[80,"A"],[75,"BBB"],[70,"BB"],[60,"B"],[50,"C"],[0,"D"]];
  function badge(){
    if(grades[4])return "";
    if(grades[3])return "FULL COMBO";
    if(grades[2])return "FULL COMBO+";
    return breakPerfect?"ALL PERFECT":"ALL PERFECT+";
  }
  function show(){
    const total=chart.notes.length;
    const first=!plan.presented&&state==="end";
    plan.presented=true;
    $("resultOpen").hidden=true;
    $("resultMode").textContent=playModes[mode]||"回放";
    $("resultLevel").textContent=$("wingLevel").textContent;
    $("resultTitle").textContent=chart.title;
    $("resultArtist").textContent=chart.artist||"";
    $("resultRate").textContent=rate.toFixed(4);
    const rank=ranks.find(([min])=>rate>=min)[1], award=badge();
    $("resultRank").textContent=rank;
    $("resultBadge").textContent=award;
    $("resultCombo").textContent=plan.combos.reduce((a,b)=>Math.max(a,b),0);
    $("comboMax").textContent="/ "+total;
    $("resultDX").textContent=3*grades[0]+2*grades[1]+grades[2];
    $("dxMax").textContent="/ "+total*3;
    const counts=categories.map(()=>gradeNames.map(()=>0));
    chart.notes.forEach((note,i)=>counts[categories.indexOf(bucket(note))][grade(plan.grades[i])]++);
    $("resultRows").replaceChildren(...[...counts,grades].map((values,i)=>{
      const row=document.createElement("tr"),label=document.createElement("th");
      label.scope="row";label.textContent=categories[i]||"合计";
      row.append(label);
      for(const n of values){
        const cell=row.insertCell();
        cell.textContent=n;
        if(!n)cell.className="zero";
      }
      return row;
    }));
    const el=$("trackResults");
    // A perfect clear takes precedence over the rank. A 101% clear is a
    // second movement of AP+, independent of DX score and display rounding.
    const honour=award==="ALL PERFECT+"?"ap-plus":award==="ALL PERFECT"?"ap":rank==="SSS+"?"sss":"";
    if(honour)el.dataset.award=honour;
    else delete el.dataset.award;
    el.classList.toggle("maximum",honour==="ap-plus"&&chart.ceiling===101&&rate===101);
    const perfect=honour.startsWith("ap");
    $("awardLead").textContent=perfect?"ALL ":"";
    $("awardWord").textContent=perfect?"PERFECT":honour==="sss"?"SSS":rank;
    $("awardPlus").textContent=honour==="ap-plus"||honour==="sss"?"+":"";
    $("proofLevel").textContent=$("resultLevel").textContent;
    $("proofSong").textContent=chart.title;
    el.classList.toggle("finale",first&&entryMotion.enabled());
    el.hidden=false;
    el.scrollTop=0;
    OrbitUI.finish();
    if(el.classList.contains("finale"))OrbitUI.revealResults(el);
    if(!$("picker").open&&!$("prefs").open
        &&!document.activeElement?.matches("input,select,button"))el.focus({preventScroll:true});
  }
  function hide(){
    $("trackResults").hidden=true;
    $("trackResults").classList.remove("finale","measured");
    $("resultOpen").hidden=true;
    refresh=true;
  }
  function dismiss(){
    hide();
    $("resultOpen").hidden=false;
  }
  return {show,hide,dismiss};
})();

function cacheHands(r){
  if(!r.aiHands)return;
  chart.aiHands=r.aiHands;chart.jackStyle=r.jackStyle;chart.limitMotion=r.limitMotion;
  chart.aiHitScore=r.aiHits?OrbitHits.score(chart.notes,r.aiHits):null;
}
function scheduledScore(){
  return mode==="auto"?chart.hitScore:mode==="ai"?chart.aiHitScore:null;
}
function accept(r,silent=false){
  if(r.reset){mode=r.mode;clearPlan();}
  cacheHands(r);
  const delay=judgeDelay();
  plan.down=r.down;
  for(const [i,g,at] of r.heads){
    plan.grades[i]=g;plan.judged[i]=at+delay;
  }
  for(const [i,lanes] of r.tracks){
    lanes.forEach((x,k)=>{if(plan.progress[i]?.[k])plan.progress[i][k].push([r.t+delay,x]);});
  }
  for(const [i,g,at,end,diff] of r.events){
    plan.grades[i]=g;
    plan.judged[i]=at+delay;
    plan.scoreTimes[i]=end+delay;
    plan.directions[i]=Math.sign(diff||0);
    plan.times.push(end+delay);
    if(Number.isFinite(diff)&&g<7)plan.timing.push([end,diff,grade(g)]);
    combo=g===7?0:combo+1;
    plan.combos.push(combo);
    hits[categories.indexOf(bucket(chart.notes[i]))]++;
    const rank=grade(g);
    grades[rank]++;
    // Use final judgments only. P2 and P3 both count as PERFECT.
    if(chart.notes[i].br){
      if(rank===0)breakCritical++;
      else if(rank===1)breakPerfect++;
    }
  }
  if(r.events.length){
    const diff=r.events.at(-1)[4];
    $("delta").textContent=diff===null?"":(diff>=0?"+":"")+diff.toFixed(1)+" ms";
  }
  if(!silent && playing && !scheduledScore())percussion?.judge(r,chart.notes);
  rate=r.percent;remain=r.remaining;
  if(r.events.length || r.reset)stats(r.percent);
  if(!playing)refresh=true;
}
function setCoverOpacity(opacity){
  // A jacket already visible in the selector stays solid during the handoff.
  $("art").style.opacity=$("wingArt").style.opacity=String(coverFade?.shared?1:opacity);
  $("ambient").style.opacity=String(opacity*Math.min(.54,+$("brightness").value/55));
}
function coverProgress(){
  if(!coverFade)return 1;
  // Stay independent of the song clock. A slow first paint should not skip the fade.
  const now=clock();
  coverFade.elapsed+=Math.min(.05,now-coverFade.last);
  coverFade.last=now;
  const p=reducedMotion.matches?1:Math.min(1,coverFade.elapsed/.56);
  if(p>=1)coverFade=null;
  const opacity=p*p*(3-2*p);
  setCoverOpacity(opacity);
  return opacity;
}
function redraw(spectrum, bare=false, viewport){
  if(!chart||!plan||Landing.visible())return;
  const t=pos();
  // With no override OrbitChart animates the entire canonical autoplay, including slide tails.
  if($("trackResults").hidden||coverFade)View.render(ring,chart,t,+$("flow").value,+$("size").value,+$("touch").value,{
    center:$("center").value,rate,remain,
    skin:$("noteSkin").value,judgeText:$("judgeText").checked,
    jacket:image,jacketReveal:coverProgress(),brightness:+$("brightness").value,
    ...(bare?{decor:false}:{}),viewport,
    rotateStars:$("rotate").checked,slideTiming:+$("slideTiming").value,
    sensors:$("zones").checked,labels:$("labels").checked,
    hands:mode==="auto"?undefined:plan,
    buttons:mode==="manual"?held.values():mode==="replay"?(plan.down||[]):undefined,
    aiHands:mode==="ai"?chart.aiHands:undefined,
    handTrails:$("handTrails").checked
  });
  if(viewport?.chartOnly)return;
  const position=chart.beatAt(t);
  $("bpm").textContent=Number(position.bpm.toFixed(2));
  if(panel.classList.contains("spacious")){
    $("wing").hidden=$("keys").checked;
    $("wingProgress").value=state==="ready"?0:Math.max(0,t/chart.duration);
    $("wingTime").textContent=stamp(state==="ready"?0:t)+" / "+stamp(chart.duration);
    $("wingBpm").textContent=$("bpm").textContent+" BPM";
    if(!$("wing").hidden&&$("trackResults").hidden)OrbitUI.frame(position,spectrum);
  }
  if(!document.fullscreenElement&&!panel.classList.contains("wide")&&(refresh||clock()-lastFrame>.04)){
    timeline(seeking??(state==="ready"?chart.start:t),viewport?.timeline);lastFrame=clock();
  }
  refresh=false;
}
function timeline(t,size){
  const canvas=$("density"), w=size?.width??canvas.clientWidth,h=size?.height??canvas.clientHeight;
  if(!w||!h)return;
  const ratio=devicePixelRatio||1;
  if(canvas.width!==Math.round(w*ratio)||canvas.height!==Math.round(h*ratio)){
    canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio);
  }
  const ctx=canvas.getContext("2d"),p=(t-chart.start)/(chart.duration-chart.start);
  ctx.setTransform(ratio,0,0,ratio,0,0);ctx.clearRect(0,0,w,h);
  const step=w/chart.bins.length, peak=Math.max(...chart.bins,1);
  const industrial=panel.dataset.theme==="industry";
  const elapsed=industrial?"#ffe12c":"#bca4ff", upcoming=industrial?"#5a5d61":"#495266";
  for(const [i,n] of chart.bins.entries()){
    const bar=3+Math.sqrt(n/peak)*(h-10);
    ctx.fillStyle=(i+.5)*step<=p*w?elapsed:upcoming;
    ctx.fillRect(i*step,(h-bar)/2,Math.max(1,step*.66),bar);
  }
  ctx.fillStyle=industrial?"#ffffff":"#ece5ff";ctx.fillRect(Math.max(0,Math.min(w-2,p*w-1)),1,2,h-2);
  const tenths=state==="paused"||seeking!==null;
  const displayTime=tenths?Math.round(Math.max(0,t)*10):0;
  $("clock").textContent=tenths?stamp(displayTime/10)+"."+displayTime%10:stamp(t);
  $("total").textContent=stamp(chart.duration);
  canvas.setAttribute("aria-valuenow",Math.round(p*100));
  canvas.setAttribute("aria-valuetext",stamp(t)+" / "+stamp(chart.duration));
}
function update(){
  const label=playing?"暂停":state==="paused"?"继续播放":state==="end"?"重新播放":"播放";
  $("play").title=label+(mode==="auto"||mode==="ai"?" (Space / Enter)":" (Enter)");$("play").ariaLabel=label;
  $("playIcon").toggleAttribute("hidden",playing);$("pauseIcon").toggleAttribute("hidden",!playing);
  panel.dataset.transport=playing?"playing":state;
  $("stageInfo").dataset.playing=String(playing);
  $("stageState").textContent=playing?"播放中":({paused:"已暂停",end:"已结束",ready:"待播放",loading:"加载中"})[state];
  $("mode").textContent=playModes[mode]||"回放";
  $("handLegend").hidden=mode!=="ai";
  for(const id of Object.keys(playModes))$(id).setAttribute("aria-pressed",String(mode===id));
  $("replayMode").hidden=mode!=="replay";
  for(const id of [...Object.keys(playModes),"play","prev","next","home","backHalf","aheadHalf","open","library","difficulty"])
    $(id).disabled=state==="loading";
  if(chart?.song<0)$("difficulty").disabled=true;
  $("stop").disabled=state==="ready"||state==="loading";
  $("toStart").disabled=state==="loading";
  $("landing").inert=state==="loading";
  $("landing").classList.toggle("loadingSong",state==="loading");
  $("speed").disabled=$("normalSpeed").disabled=state==="loading"||!!arrow?.active;
  $("density").setAttribute("aria-disabled",String(mode==="manual"));
  $("density").title=mode==="manual"?"手动模式可用 ±0.5s 微调":"点击或拖动跳转 · 左右键 ±5 秒"+(mode==="auto"?"，长按 3× 快退或快进":"");
  adjustVolume();syncBackground();refresh=true;
}
function volume(node,value){
  if(node)node.gain.setTargetAtTime(value,sound.currentTime,.006);
}
function adjustVolume(){
  const musicLevel=+$("volume").value/100;
  volume(master,muted?0:1);
  volume(musicBus,musicLevel);
  volume(countIn?.bus,$("countIn").checked?+$("noteVolume").value/100:0);
  percussion?.configure(!muted&&$("sfx").checked,+$("noteVolume").value,channels,$("hitLayer").value);
  $("audition").classList.toggle("masterOff",muted||!$("sfx").checked||+$("noteVolume").value===0);
  $("loud").toggleAttribute("hidden",muted);$("silent").toggleAttribute("hidden",!muted);
  $("mute").ariaLabel=muted?"取消静音":"全部静音";
  $("mute").title=$("mute").ariaLabel+" (M)";
  $("volume").title="音乐音量 "+$("volume").value+"%";
}
function stopSound(){
  if(source){source.stop();source.disconnect();source=null;}
  percussion?.stop();
  countIn?.stop();
}
function musicBuffer(){
  if(playRate>0)return audioData;
  // AudioBufferSourceNode cannot play backwards. Reverse a copy only on demand.
  if(!reverseData){
    reverseData=sound.createBuffer(audioData.numberOfChannels,audioData.length,audioData.sampleRate);
    for(let c=0;c<audioData.numberOfChannels;c++){
      const out=reverseData.getChannelData(c);
      out.set(audioData.getChannelData(c));out.reverse();
    }
  }
  return reverseData;
}
function syncMusic(){
  if(source){source.stop();source.disconnect();source=null;}
  if(!playing||!audioData||!sound||sound.state!=="running")return;
  const speed=Math.abs(playRate);
  const buffer=musicBuffer();
  const start=origin+((playRate<0?buffer.duration:0)-offset("audioOffset")*speed)/playRate;
  const when=Math.max(sound.currentTime+.004,start);
  const skip=(when-start)*speed;
  if(skip>=buffer.duration)return;
  source=sound.createBufferSource();source.buffer=buffer;
  source.playbackRate.value=speed;
  source.onended=({target})=>{
    target.disconnect();
    if(source===target)source=null;
  };
  source.connect(musicBus);source.start(when,skip);
}
function syncSound(){
  stopSound();
  if(!playing||!sound)return;
  // Chart second t is heard at origin + t / playRate. One-shot samples
  // retain their recorded pitch and are scheduled on the same clock.
  if(playRate<0&&audioData)musicBuffer();
  origin=sound.currentTime+.025-time/playRate;
  lastPos=time;
  syncMusic();
  if(playRate<0)return;
  startCues(time);
}
function startHits(from){
  // All modes schedule chart cues with the music. Only AUTO and prepared
  // AI runs know the judgment times in advance.
  const score=scheduledScore();
  percussion.start(score||chart.hitScore,from,origin,!!score,playRate);
}
function startCues(from){
  countIn.start(chart.beats,from,origin,playRate);
  startHits(from);
}
function changePracticeRate(speed){
  if(!playing){
    setRate(speed);
    if(chart)prepareBeats();
    return;
  }
  // Retiming a running source avoids restarting the song for every slider
  // movement. Anchor the new slope at the next sample on the audio clock.
  const now=sound.currentTime,at=(now-origin)*playRate;
  setRate(speed);
  origin=now-at/speed;
  prepareBeats();
  if(source&&at>0&&offset("audioOffset")===0)source.playbackRate.value=speed;
  else syncMusic();
  percussion.stop();
  startCues(at);
}
function connectOutput(sound,master){
  // Transparent at ordinary levels, round off peaks during dense chords.
  const limiter=sound.createWaveShaper();
  limiter.curve=Float32Array.from({length:4097},(_,k)=>{
    const x=(k/2048-1)*4;
    return Math.abs(x)<.69?x:Math.sign(x)*(.69+.30*Math.tanh((Math.abs(x)-.69)/.30));
  });
  const trim=sound.createGain();trim.gain.value=.25;
  master.connect(trim).connect(limiter).connect(sound.destination);
}
async function enableAudio(){
  if(!sound){
    sound=new AudioContext({latencyHint:"interactive"});
    master=sound.createGain();
    countIn=new OrbitHits.CountIn(sound,master);
    countIn.ready=countIn.ready.catch(()=>tip("开场鼓边采样加载失败，请重新启动播放器"));
    musicBus=sound.createGain();musicBus.connect(master);
    OrbitUI.analyse(sound,musicBus);
    connectOutput(sound,master);
    percussion=new OrbitHits.Mixer(sound,sampleNames);
    adjustVolume();
  }
  if(sound.state!=="running")await sound.resume();
  await Promise.all([percussion.ready,countIn.ready]);
  selectSoundPack();
}
function selectSoundPack(){
  const pack="classic";
  const available=percussion?.custom??new Set(sampleNames);
  const extras=Object.values(OrbitHits.alternate);
  const missing=extras.filter(name=>!available.has(name)).length;
  if(percussion?.sources){
    const switched=percussion.select(pack);
    if(switched&&playing&&playRate>0)
      startHits((sound.currentTime-origin)*playRate);
    const sources=Object.values(percussion.sources);
    const count=sources.filter(name=>available.has(name)).length;
    $("soundSource").textContent="当前方案 · "+count+" 个 WAV"+(count<sources.length?"，"+(sources.length-count)+" 个合成音色":"");
  }else{
    $("soundSource").textContent=sampleNames.length?"已检测到 "+sampleNames.length+" 个本地 WAV":"内置合成音色";
  }
  if(pack==="majdata"&&missing)$("soundSource").textContent+=" · 缺少 "+missing+" 个采样，使用经典方案补齐";

}
function prepareChart(data){
  const prepared=View.prepare(data);
  prepared.beatAt=OrbitUI.beatGuide(data);
  prepared.judgeStart=data.start;
  prepared.judgeEnd=data.duration;
  prepared.hitScore=OrbitHits.score(prepared.notes);
  // Override the default first-leg estimate after OrbitChart sets n.spin (rad/s).
  for(const n of prepared.notes)if(n.headSpin!=null)n.spin=n.headSpin;
  return prepared;
}
function updateDuration(){
  if(!chart)return;
  // A chart second is not a wall-clock second at practice speeds. Music
  // starts at origin - audioOffset, matching syncMusic's buffer schedule.
  const speed=Math.abs(playRate);
  const musicEnd=audioData?audioData.duration-offset("audioOffset")*speed:0;
  // Keep the last judgment visible even if the chart has no backing track.
  const duration=Math.max(chart.judgeEnd,chart.combos.at(-1)+.95*speed,musicEnd);
  if(chart.duration===duration)return;
  chart.duration=duration;
  View.setStart(chart,chart.start);
  refresh=true;
}
function prepareBeats(){
  const first=View.firstAppearance(chart,+$("flow").value,+$("touch").value);
  chart.beats=$("countIn").checked?OrbitHits.countBeats(chart.notes[0].t,first,chart.bpm,chart.clockCount,Math.abs(playRate)):[];
  return first;
}
function prepareOpening(){
  const first=prepareBeats();
  // Earlier rails may need more preroll, but never shift the count-in or music.
  const timing=+$("slideTiming").value;
  const visible=timing<0?View.firstAppearance(chart,+$("flow").value,+$("touch").value,timing):first;
  const start=Math.min(chart.judgeStart,Math.min(chart.beats[0]??first,visible)-.12*Math.abs(playRate));
  if(start!==chart.start)View.setStart(chart,start);
  return start;
}
async function init(r){
  Results.hide();
  epoch++; stopSound();playing=false;state="loading";held.clear();
  audioData=reverseData=image=null;seeking=null;coverFade=null;
  for(const el of artwork)el.hidden=true;
  chart=prepareChart(r.chart);
  $("beatCount").textContent=(chart.clockCount??4)+" 拍";
  if(!current){
    sampleNames=r.samples||[];
    if(r.exportAvailable)VideoPanel.bind();
    loadSettings(r.settings||{});
    $("ai").hidden=$("aiKey").hidden=$("jackOptions").hidden=!r.aiAvailable;
    if(chart.initial==="manual"||chart.initial==="ai")preferred=chart.initial;
  }
  playModes.ai=r.videoHands?"手元学习":"AI";
  $("ai").title=r.videoHands?"真人手元训练的分手模型 · 实验版 (F6)":"AI · 左手蓝，右手红 (F6)";
  mode=chart.initial||preferred;
  cacheHands(r);
  setRate(practiceRate());
  time=prepareOpening();
  $("count").textContent=chart.library.length;
  sensors=chart.boundaries.map(([zone,points])=>{
    const path=new Path2D();
    for(const [x,y] of points)path.lineTo(x,y);
    path.closePath();
    return [zone,path];
  });
  totals=categories.map(c=>chart.notes.filter(n=>bucket(n)===c).length);
  $("noteCounts").style.setProperty("--total-width",String(Math.max(...totals)).length+"ch");
  noteRows.forEach((row,i)=>row.total.textContent=totals[i]);
  clearPlan();
  document.title=chart.title+" · MAIVERSE";
  $("title").textContent=chart.title;
  $("artist").textContent=chart.artist||"";
  $("wingTitle").textContent=chart.title;
  $("wingArtist").textContent=$("artist").textContent;
  $("wingLevel").textContent=(levels[chart.level]||chart.level)+"  "+levelText(chart.levels[chart.level]);
  $("designer").textContent=chart.des?"谱师　"+chart.des:"";
  for(const id of ["designer","artist","title"])$(id).title=$(id).textContent;
  songPicker.sync();
  $("difficulty").replaceChildren(...Object.entries(chart.levels).map(([k,v])=>new Option((levels[k]||k)+"  "+levelText(v),k,false,k===chart.level)));
  const id=++current;
  update();redraw();
  const [cover]=await Promise.all([
    (async()=>{
      if(!chart.cover)return null;
      const pic=new Image();pic.src="cover?"+id;
      for(const el of artwork)el.src=pic.src;
      await pic.decode();
      return pic;
    })().catch(()=>{if(id===current)tip("曲绘加载失败");return null;}),
    NoteSkin.ready,VisualEffects.ready,
    (async()=>{
      // Opening a new chart resets the judge to manual. Prepare both hands
      // during media loading so the ready frame already shows the new poses.
      const jackStyle=$("jackStyle").value,limitMotion=$("limitMotion").checked;
      if(mode!=="ai"||(chart.aiHands&&chart.jackStyle===jackStyle&&chart.limitMotion===limitMotion))return;
      const packet=await send({op:"restart",mode,t:chart.judgeStart,jackStyle,limitMotion});
      if(id===current)accept(packet,true);
    })(),
    (async()=>{if(!chart.audio)return;
      const response=await fetch("audio?"+id);
      if(!response.ok)throw Error("音频读取失败");
      const data=await response.arrayBuffer();
      const decoded=await new OfflineAudioContext(2,1,48000).decodeAudioData(data);
      if(id===current)audioData=decoded;
    })().catch(()=>{if(id===current)tip(chart.audioFormat+" 音频读取或解码失败，仍可练习",6000);})
  ]);
  if(id!==current)return;
  updateDuration();
  if(cover){
    image=cover;
    for(const el of artwork)el.hidden=false;
    coverFade={last:clock(),elapsed:0};
  }
  panel.style.setProperty("--sleeve-art",cover?"url("+cover.src+")":"none");
  state="ready";update();
  if(r.landing)Landing.show(r.landing);
  else Landing.hide();
  redraw();
  if(chart.approx.length)tip(chart.approx.length+" 条轨迹使用分区插值");
  if(chart.wide)panel.classList.add("wide");
  if(chart.wide)tip("按 Enter 开始播放");
}
async function tick(at,withInput=false) {
  if(!chart || state==="loading" || plan.times.length===chart.notes.length)return;
  const serial=epoch;
  const packet={op:"tick",t:at>=chart.judgeEnd?chart.judgeEnd:Math.max(chart.judgeStart,at-judgeDelay())};
  if(withInput)packet.held=[...new Set(held.values())];
  const r=await send(packet);
  if(serial===epoch)accept(r);
}
function advancePlayback(){
  if(playing && playRate>0){
    // A pending judge reply must not block the audio lookahead.
    percussion.schedule();
    if(pending)return;
    const at=pos();
    if(plan.times.length<chart.notes.length){
      // Keep playing through the final reply so the last live hit can sound.
      pending=true;
      tick(at).catch(fail).finally(()=>{pending=false;});
      return;
    }
    // The song and one-shots (especially BREAK cheers) end independently.
    // onended means the audio graph finished rendering. Wait for the output
    // device to reach that point too, even when chart time is already clamped.
    if(source||percussion.api.active()){
      plan.drainedAt=null;
      return;
    }
    plan.drainedAt??=sound.currentTime;
    if(at<chart.duration||audioNow()<plan.drainedAt)return;
    playing=false;clearArrow();time=chart.duration;state="end";update();
    if(!plan.presented)Results.show();
  }
}
function releaseInputs(){
  if(arrow)finishArrow(undefined,true).catch(fail);
  if(held.size===0)return;
  held.clear();
  if(mode==="manual")tick(pos(),true).catch(fail);
}
function syncBackground(){
  // A minimized window may stop receiving animation frames. Keep the judge
  // on the same absolute clock as the audio without drawing hidden frames.
  if(playing && (document.hidden||!document.hasFocus())){
    if(backgroundTimer===null)backgroundTimer=setInterval(()=>{
      if(document.hidden||clock()-lastPaint>.04)advancePlayback();
    },20);
  }else if(backgroundTimer!==null){
    clearInterval(backgroundTimer);backgroundTimer=null;
  }
}
function animate(){
  if(window.orbitRendering)return;
  requestAnimationFrame(animate);
  if(document.hidden)return;
  lastPaint=clock();
  advancePlayback();
  if((playing||refresh||coverFade)&&!Landing.visible())redraw();
}
function setRate(value){
  playRate=value;
  if(chart)View.setPlaybackRate(chart,Math.abs(value));
  updateDuration();
}
function skip(seconds){
  const target=clampTime((state==="ready"&&seconds>0?0:pos())+seconds);
  return restart(mode,target,playing&&target<chart.duration,false,mode==="manual");
}
function clearArrow(){
  if(!arrow)return;
  clearTimeout(arrow.timer);
  if(arrow.active){
    setRate(practiceRate());
    prepareBeats();
    $("scanHint").hidden=true;
  }
  arrow=null;
}
function beginArrow(key){
  if(arrow)return;
  const press=arrow={key,direction:key==="ArrowLeft"?-1:1,active:false,run:playing};
  press.timer=setTimeout(async()=>{
    try{
      if(!playing)await enableAudio();
      if(arrow!==press)return;
      if(mode!=="auto"||state==="loading"||prefs.open||$("picker").open)return clearArrow();
      press.active=true;
      if(playing&&press.direction>0)changePracticeRate(3);
      else{
        time=pos();
        setRate(3*press.direction);
        prepareBeats();
        playing=true;state="playing";
        syncSound();
      }
      $("scanHint").textContent=press.direction<0?"◀◀ 3×":"3× ▶▶";
      $("scanHint").hidden=false;
      update();
    }catch(error){clearArrow();fail(error);}
  },280);
}
async function finishArrow(run,cancelTap=false){
  const press=arrow;
  if(!press)return;
  const at=pos();
  if(press.active&&press.direction>0&&(run??press.run)&&at<chart.duration){
    changePracticeRate(practiceRate());
    clearArrow();update();return;
  }
  clearArrow();
  if(!press.active){
    if(!cancelTap&&mode==="auto"&&!prefs.open&&!$("picker").open)
      await skip(press.direction*5);
    return;
  }
  // Rebuild the forward-only judge once, at the final scrub position.
  await restart(mode,at,(run??press.run)&&at<chart.duration);
}
for(const id of ["volume","speed"]){
  $(id).addEventListener("pointerup",()=>$(id).blur());
}
function showHandPreparation(cue){
  $("planTitle").textContent=chart.title;
  $("planMode").textContent=playModes.ai;
  cue.classList.toggle("longMode",playModes.ai!=="AI");
  $("planNotes").textContent=chart.notes.length;
  // Group the timeline into 40 columns. The light scans the score, independent of elapsed time.
  const bins=Array(40).fill(0);
  chart.bins.forEach((n,i)=>bins[Math.floor(i*bins.length/chart.bins.length)]+=n);
  const peak=Math.max(1,...bins);
  $("planBars").setAttribute("d",bins.map((n,i)=>{
    const h=1+Math.round(9*Math.sqrt(n/peak));
    return "M"+(5*i+2.5)+" "+(10-h)+"v"+(2*h);
  }).join(""));
  cue.hidden=false;
}
async function restart(next=mode,start=null,run=true,ready=false,manualSeek=false){
  if(state==="loading")return;
  entryMotion.stop();
  Results.hide();
  clearArrow();
  const changing=mode!==next, fresh=start===null||ready||changing;
  if(start===null||ready)start=prepareOpening();
  const id=++epoch;
  playing=false;stopSound();held.clear();seeking=null;state="loading";update();
  const target=start>=chart.judgeEnd?chart.judgeEnd:manualSeek?start-judgeDelay():start;
  const request={op:manualSeek?"seek":"restart",mode:next,t:target};
  if(next==="ai"){
    request.jackStyle=fresh?$("jackStyle").value:(chart.jackStyle||$("jackStyle").value);
    request.limitMotion=fresh?$("limitMotion").checked:(chart.limitMotion??$("limitMotion").checked);
    if(chart.aiHands&&chart.aiHitScore&&chart.jackStyle===request.jackStyle&&chart.limitMotion===request.limitMotion)request.reuseHands=true;
  }
  const planning=next==="ai"&&!request.reuseHands;
  let r,audioError;
  if(planning){
    // The first hand plan is calculated on the local server. Keep the cue
    // on the document clock while the song clock is stopped.
    const cue=$("handPreparation");
    showHandPreparation(cue);
    $("ai").setAttribute("aria-busy","true");
    try{
      // Start both immediately. Keep the judge reply even if audio activation
      // fails so the next retry uses the same plan on both sides.
      [r,audioError]=await Promise.all([send(request),run?enableAudio().catch(e=>e):null]);
    }finally{
      cue.hidden=true;
      $("ai").removeAttribute("aria-busy");
    }
  }else{
    if(run)await enableAudio();
    r=await send(request);
  }
  if(id!==epoch)return;
  // The judge clamps at both ends. Keep the selected pre-roll or outro time.
  accept(r,true);time=manualSeek||start<chart.judgeStart||start>chart.judgeEnd?start:r.t;
  if(audioError)throw audioError;
  playing=run;
  state=ready?"ready":playing?"playing":"paused";syncSound();update();redraw();
  if(changing||planning)entryMotion.modeReady();
}
async function pause(){
  if(arrow?.active)return finishArrow(false);
  clearArrow();
  if(!playing)return;
  time=pos();playing=false;state="paused";stopSound();held.clear();update();
  await tick(time,true);
}
async function toggle(){
  if(playing)return pause();
  if(state==="loading")return;
  if(state!=="paused")return restart();
  await enableAudio();
  playing=true;state="playing";syncSound();update();
}
async function switchFile(op,extra={}){
  if(state==="loading")return;
  entryMotion.stop();
  await pause();
  const lastState=state;
  state="loading";update();
  let r;
  try {r=await send({op,...extra});}
  finally {state=lastState;update();}
  if(r.cancel)return false;
  await init(r);
  return true;
}

// UI motion uses the document clock. Never wait for an animation before
// starting a load, accepting a key, or advancing the playfield.
const entryMotion=(()=>{
  const live=new Set();
  const enabled=()=>panel.dataset.theme==="industry"&&!reducedMotion.matches;
  function stop(){
    for(const animation of live)animation.cancel();
    live.clear();
  }
  function play(el,id,frames,duration,delay=0){
    const a=el.animate(frames,{id,duration,delay,fill:"backwards",easing:"cubic-bezier(.2,.78,.24,1)"});
    live.add(a);
    a.onfinish=a.oncancel=()=>live.delete(a);
  }
  function rows(list){
    if(!enabled()||!list.clientHeight)return;
    // The library may reopen halfway through thousands of lazy rows.
    // Locate the first visible one, then animate just one screenful.
    const items=list.children,view=list.getBoundingClientRect();
    let lo=0,hi=items.length;
    while(lo<hi){
      const mid=(lo+hi)>>1;
      if(items[mid].getBoundingClientRect().bottom<=view.top)lo=mid+1;
      else hi=mid;
    }
    for(let j=lo;j<items.length&&items[j].getBoundingClientRect().top<view.bottom;j++){
      play(items[j],"library-row",[{opacity:.12,translate:"-12px 0"},{opacity:1,translate:"0 0"}],
           225,Math.min(9,j-lo)*17);
    }
  }
  function stage(from){
    if(!enabled()||state!=="ready"||Landing.visible())return;
    // A hidden stage has no measurements until its first resize callback.
    // Resolve the destination now to avoid a one-frame jump on home entry.
    layoutStage($("stage").getBoundingClientRect());
    const wing=!$("wing").hidden;
    const jacket=wing?document.querySelector(".wingCover"):$("cover");
    const to=jacket.getBoundingClientRect();
    if(image&&from?.width&&to.width){
      if(coverFade)coverFade.shared=true;
      setCoverOpacity(coverFade?0:1);
      const dx=from.left-to.left,dy=from.top-to.top,ratio=from.width/to.width;
      play(jacket,"song-jacket",[
        {transformOrigin:"0 0",transform:`translate(${dx}px,${dy}px) scale(${ratio})`},
        {transformOrigin:"0 0",transform:"translate(0,0) scale(1)"}
      ],360);
    }
    const labels=wing?[$("wingTitle"),$("wingArtist"),$("wingLevel")]:[document.querySelector(".metadata")];
    labels.forEach((el,i)=>play(el,"song-label",[{opacity:0,translate:"0 7px"},{opacity:1,translate:"0 0"}],230,55+30*i));
    play(document.querySelector(".stageScore"),"score-entry",
         [{opacity:.1,translate:"14px 0"},{opacity:1,translate:"0 0"}],260,45);
  }
  function modeReady(){
    if(!enabled())return;
    play($("stageState"),"mode-state",[{opacity:.2,translate:"-9px 0"},{opacity:1,translate:"0 0"}],210);
    if(mode==="ai"){
      [...$("handLegend").children].forEach((hand,i)=>play(hand,"mode-hand",
        [{opacity:0,translate:"0 8px"},{opacity:1,translate:"0 0"}],245,35+45*i));
    }
  }
  reducedMotion.addEventListener("change",stop);
  window.addEventListener("resize",stop);
  return {enabled,stop,rows,stage,modeReady};
})();

async function selectSong(tile,op,options){
  if(state==="loading")return;
  const dialog=tile.closest("dialog");
  if(panel.dataset.theme!=="industry"){
    dialog?.close();
    return switchFile(op,options);
  }
  let from=tile.querySelector(".quickArt,.songJacket")?.getBoundingClientRect();
  const finish=OrbitUI.arrive(tile,options);
  tile.classList.add("launching");
  if(dialog)dialog.inert=true;
  try{
    await switchFile(op,options);
  }finally{
    from=finish()||from;
    tile.classList.remove("launching");
    if(dialog){
      dialog.inert=false;
      dialog.close();
    }
  }
  entryMotion.stage(from);
}
function pressed(id,z){
  if(mode!=="manual"||!["playing","paused"].includes(state))return;
  if(z===held.get(id))return;
  if(z)held.set(id,z);else held.delete(id);
  refresh=true;
  tick(pos(),true).catch(fail);
}
function locate(evt){
  const b=ring.getBoundingClientRect(),r=240*View.fieldScale(b.width,b.height);
  const x=(evt.clientX-b.left-b.width/2)/r,y=(evt.clientY-b.top-b.height/2)/r;
  const d=Math.hypot(x,y),u=(Math.atan2(x,-y)*4/Math.PI+8)%8;
  if(d>1)return View.outerKey(x,y);
  for(const [zone,path] of sensors)if(hitTest.isPointInPath(path,x,y))return zone;
  if(d<=.215)return "C";
  if(d>.47&&Math.abs(u-Math.round(u))<Math.min(.24,(d-.47)*1.35))return (d>=.782?"D":"E")+(Math.round(u)%8+1);
  return (d>=.606?"A":"B")+(Math.floor(u)+1);
}
ring.onpointerdown=e=>{
  ring.setPointerCapture(e.pointerId);
  if(mode!=="manual" && (document.fullscreenElement||panel.classList.contains("wide")))toggle().catch(fail);
  else pressed(e.pointerId,locate(e));
};
ring.onpointermove=e=>{if(ring.hasPointerCapture(e.pointerId))pressed(e.pointerId,locate(e));};
ring.onpointerup=ring.onlostpointercapture=ring.onpointercancel=e=>pressed(e.pointerId);
function action(id,fn){
  $(id).onclick=()=>{ $(id).blur();Promise.resolve().then(fn).catch(fail); };
}
async function selectMode(next){
  if(mode===next||state==="loading"||$(next).hidden)return;
  await restart(next,null,playing,!playing);
  preferred=next;
}
async function changeTrack(step){
  if(state==="loading")return;
  const run=playing;
  await switchFile("song",songPicker.adjacent(step));
  if(run&&state==="ready")await restart();
}
action("backHalf",()=>skip(-.5));
action("aheadHalf",()=>skip(.5));
action("normalSpeed",()=>{$("speed").value=1;changed();});
action("play",toggle);
action("stop",()=>restart(mode,null,false,true));
action("home",()=>restart());
action("prev",()=>changeTrack(-1));
action("next",()=>changeTrack(1));
for(const id of Object.keys(playModes))action(id,()=>selectMode(id));
action("mute",()=>{
  muted=!muted;adjustVolume();saveSettings();
});
action("expand",async()=>{
  if(panel.classList.contains("wide"))panel.classList.remove("wide");
  else if(document.fullscreenElement)await document.exitFullscreen();
  else await panel.requestFullscreen();
});
const songPicker=createSongPicker();
action("library",songPicker.open);
action("resultLibrary",songPicker.open);
action("resultRetry",()=>restart());
action("resultClose",Results.dismiss);
action("resultOpen",Results.show);
$("difficulty").onchange=()=>{$("difficulty").blur();switchFile("song",{id:chart.song,level:$("difficulty").value}).catch(fail);};
const track=$("density");
function dragTime(e){
  const b=track.getBoundingClientRect();
  const fraction=Math.max(0,Math.min(1,(e.clientX-b.left)/b.width));
  return chart.start+fraction*(chart.duration-chart.start);
}
track.onpointerdown=e=>{
  if(state==="loading"||!e.isPrimary||e.button!==0)return;
  if(mode==="manual")return tip("手动模式请用 ±0.5s 微调");
  track.setPointerCapture(e.pointerId);
  seeking=dragTime(e);refresh=true;
};
track.onpointermove=e=>{
  if(seeking!==null&&track.hasPointerCapture(e.pointerId)){seeking=dragTime(e);refresh=true;}
};
track.onpointerup=e=>{
  if(seeking===null||!track.hasPointerCapture(e.pointerId))return;
  seeking=null;track.blur();restart(mode,dragTime(e),playing).catch(fail);
};
track.onlostpointercapture=()=>{seeking=null;refresh=true;};
track.onkeydown=e=>{
  if(!["ArrowLeft","ArrowRight"].includes(e.code)||mode!=="replay"&&mode!=="ai")return;
  e.stopPropagation();e.preventDefault();
  restart(mode,Math.max(chart.start,Math.min(chart.duration,pos()+(e.code==="ArrowLeft"?-5:5))),playing).catch(fail);
};
for(let i=1;i<=10.25;i+=.25)$("touch").add(new Option(i>10?"SONIC":i.toFixed(2),i));
for(let i=70;i<=140;i+=5)$("size").add(new Option(i+"%",i/100,false,i===100));
function configure(){
  const speed=practiceRate();
  $("normalSpeed").textContent=speed.toFixed(2)+"×";
  $("speed").setAttribute("aria-valuetext",speed.toFixed(2)+" 倍");
  if(!arrow?.active&&playRate!==speed)changePracticeRate(speed);
  if(chart&&state==="ready")time=prepareOpening();
  $("flowValue").textContent=+$("flow").value>10?"SONIC":(+$("flow").value).toFixed(2);
  const timing=+$("slideTiming").value;
  const timingText=(timing>0?"+":"")+timing.toFixed(1)+" 拍";
  $("slideTimingValue").textContent=timingText;
  $("slideTiming").setAttribute("aria-valuetext",timingText);
  $("brightnessValue").textContent=$("brightness").value+"%";
  const layer=$("hitLayer");
  $("noteVolumeValue").textContent=$("noteVolume").value+"%";
  $("mixLevel").textContent=(layer.value==="all"?"":layer.selectedOptions[0].text+" · ")+$("noteVolumeValue").textContent;
  const judge=channels.judge;
  $("layerHint").textContent=layer.value==="answer"
    ?"只按原谱节奏发声，漏打也会响。此时不播放滑行音和击打反馈。"
    :layer.value==="judge"
      ?"只播放实际命中的反馈。"+(!judge.enabled?"下方的 TAP / HOLD 判定音已关闭。":
        !judge.volume?"下方的 TAP / HOLD 判定音量为 0%。":"漏打时不响，不播放正解音和滑行音。")
      :"正解音按原谱响，判定音跟着实际击打响。下方分项开关和音量始终生效。";
  if(!coverFade)setCoverOpacity(1);
  $("labels").disabled=!$("zones").checked;
  $("keyGuide").hidden=!$("keys").checked;
  $("achievementLabel").hidden=$("achievementValue").hidden=!$("showRate").checked;
  if(panel.dataset.theme!==$("uiTheme").value){
    entryMotion.stop();
    panel.dataset.theme=$("uiTheme").value;
    if(plan){
      OrbitUI.timing(plan.timing);
      if(!$("trackResults").hidden)OrbitUI.finish();
    }
  }
  for(const id of ["flow","slideTiming","brightness","volume","noteVolume","speed"]){
    const slider=$(id);
    const p=(slider.value-slider.min)/(slider.max-slider.min);
    slider.style.setProperty("--pct",(p*100)+"%");
  }
  Kinetic.configure();
  selectSoundPack();adjustVolume();refresh=true;
}
const defaults={speed:1,flow:8,touch:7.5,slideTiming:0.1,size:1,brightness:15,volume:80,noteVolume:100,audioOffset:0,judgeOffset:0,center:"combo",showRate:true,judgeText:false,labels:false,zones:false,rotate:true,keys:false,sfx:true,countIn:true};
defaults.jackStyle="auto";
defaults.limitMotion=true;
defaults.handTrails=false;
defaults.uiTheme="industry";
defaults.noteSkin="maiverse";
NoteSkin.ready.then(()=>{
  const option=$("noteSkin").querySelector('[value="classic"]');
  if(NoteSkin.loaded){
    option.disabled=false;
    option.textContent="经典";
  }else if($("noteSkin").value==="classic"){
    $("noteSkin").value=defaults.noteSkin;
    refresh=true;
  }
});
defaults.visualFX=true;
defaults.hitLayer="all";
const textual=new Set(["center","jackStyle","uiTheme","noteSkin","hitLayer"]);
const channels={};
const channelNames={
  tap:"TAP 正解音",hold:"HOLD 正解音",judge:"TAP / HOLD 判定音",ex:"EX",
  touch:"TOUCH",touchhold:"触摸长按",slide:"SLIDE",breakslide:"绝赞滑轨",break:"BREAK",firework:"烟花"
};
let saveTimer, savedPrefs=null, saving=null, resetAll=false;
const draftKey="orbit-prefs:"+location.pathname;
function restore(values){
  muted=values.muted===true;
  for(const name of Object.keys(channelNames)){
    const saved=values.channels?.[name]??(name==="judge"?values.channels?.tap:null);
    channels[name]={enabled:saved?.enabled!==false,volume:Number.isInteger(saved?.volume)?Math.min(150,Math.max(0,saved.volume)):100};
    renderChannel(name);
  }
  for(const [id,value] of Object.entries(defaults)){
    const el=$(id);
    if(typeof value==="boolean")el.checked=values[id]??value;
    else{
      el.value=values[id]??value;
      if(el.value==="" || (id==="noteSkin" && !document.documentElement.hasAttribute("data-classic")))el.value=value;
    }
  }
  configure();
}
function snapshotSettings(){
  const values={muted,channels:structuredClone(channels)};
  for(const id of Object.keys(defaults)){
    const el=$(id);
    values[id]=el.type==="checkbox"?el.checked:textual.has(id)?el.value:el.type==="number"?Math.round(offset(id)*1000):+el.value;
  }
  return values;
}
function saveStatus(label,error=false){
  $("saveStatus").textContent=label;
  $("saveStatus").classList.toggle("failed",error);
}
function loadSettings(values){
  restore(values);
  savedPrefs=snapshotSettings();
  // sessionStorage is scoped to this tab. A refresh during a pending write
  // can replay the last edit even if the old WebSocket was already closed.
  let draft;
  try{draft=JSON.parse(sessionStorage.getItem(draftKey));}catch{}
  if(draft?.values&&draft.previous){
    savedPrefs=draft.previous;
    restore(draft.values);
    resetAll=!!draft.resetAll;
    saveSettings();
  }
}
function rememberDraft(){
  if(!savedPrefs)return;
  const values=snapshotSettings();
  try{sessionStorage.setItem(draftKey,JSON.stringify({previous:savedPrefs,values,resetAll}));}catch{}
  saveStatus("保存中…");
}
async function flushSettings(){
  try{
    while(true){
      const values=snapshotSettings(),force=resetAll;
      if(!force&&JSON.stringify(values)===JSON.stringify(savedPrefs))break;
      resetAll=false;
      try{await send({op:"settings",values,previous:force?null:savedPrefs});}
      catch(e){resetAll||=force;throw e;}
      savedPrefs=values;
    }
    try{sessionStorage.removeItem(draftKey);}catch{}
    saveStatus("已保存");
    return true;
  }catch(e){
    saveStatus("保存失败 · "+e.message,true);
    if(!prefs.open)tip("设置未保存 · "+e.message,6000);
    return false;
  }
}
function saveSettings(){
  clearTimeout(saveTimer);saveTimer=null;
  if(!savedPrefs)return Promise.resolve(false);
  rememberDraft();
  if(!saving)saving=flushSettings().finally(()=>{saving=null;});
  return saving;
}
function changed(){
  configure();rememberDraft();clearTimeout(saveTimer);
  saveTimer=setTimeout(saveSettings,100);
}
for(const id of Object.keys(defaults)){
  const el=$(id);
  el.oninput=()=>{
    if(id==="volume")muted=false;
    if(el.type==="number"){rememberDraft();return;}
    changed();
  };
  el.onchange=()=>{
    if(el.type==="number"){
      el.value=Math.round(offset(id)*1000);
      if(id==="audioOffset"){updateDuration();syncMusic();}
    }
    saveSettings();
  };
}
for(const btn of document.querySelectorAll("[data-delta]")){
  btn.onclick=()=>{
    const el=btn.parentElement.querySelector("input");
    el.value=+el.value+Number(btn.dataset.delta);
    el.onchange();
  };
}
function renderChannel(name){
  const {enabled,volume}=channels[name];
  const toggle=$("gate-"+name),slider=$("gain-"+name);
  toggle.setAttribute("aria-pressed",String(enabled));
  toggle.title=(enabled?"关闭 ":"开启 ")+channelNames[name];
  slider.value=volume;
  slider.style.setProperty("--pct",volume/1.5+"%");
  slider.setAttribute("aria-valuetext",volume+"%");
  $("level-"+name).textContent=volume+"%";
}
for(const [name,label] of Object.entries(channelNames)){
  const tile=document.createElement("div");
  tile.className="channel";
  tile.innerHTML=`<button type="button" class="gate" id="gate-${name}">${label}</button>
    <button type="button" class="listen" title="试听 ${label}" aria-label="试听 ${label}"><svg viewBox="0 0 16 16" class="solid" aria-hidden="true"><path d="M4 2.5Q4 1 5.4 2l8 5q1.5 1 0 2l-8 5Q4 15 4 13.5Z"/></svg></button>
    <div><input type="range" aria-label="${label} 音量" id="gain-${name}" min="0" max="150" step="1">
    <output id="level-${name}" for="gain-${name}"></output></div>`;
  $("audition").append(tile);
  $("gate-"+name).onclick=()=>{
    channels[name].enabled=!channels[name].enabled;
    renderChannel(name);changed();
  };
  const slider=$("gain-"+name);
  slider.oninput=()=>{
    channels[name].volume=+slider.value;
    renderChannel(name);changed();
  };
  slider.onchange=saveSettings;
  tile.querySelector(".listen").onclick=async()=>{
    await enableAudio();
    muted=false;$("sfx").checked=true;changed();
    percussion.audition(name,channels[name].volume);
  };
}
window.addEventListener("pagehide",()=>{if(saveTimer&&ws.readyState===1)saveSettings();});
const prefs=$("prefs");
function showRenderer(){
  const info=$("gpuName");
  if(!info.hidden)return;
  const canvas=document.createElement("canvas");
  const gl=canvas.getContext("webgl2");
  if(!gl)return;
  const ext=gl.getExtension("WEBGL_debug_renderer_info");
  if(ext){
    const value=gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
    const name=value.match(/^ANGLE \([^,]+, (.*?) (?:\(0x|Direct3D|,)/)?.[1]||value;
    info.textContent="渲染设备 · "+name;
    info.title=value;
    info.hidden=false;
  }
  gl.getExtension("WEBGL_lose_context")?.loseContext();
}
action("settings",async()=>{
  if(playing&&mode==="manual")await pause();
  prefs.showModal();
  showRenderer();
});
async function closeSettings(){
  if(await saveSettings())prefs.close();
}
prefs.onclick=e=>{
  if(e.target===prefs&&e.clientX<prefs.getBoundingClientRect().left)closeSettings();
};
prefs.oncancel=e=>{e.preventDefault();closeSettings();};
action("done",closeSettings);
action("closePrefs",async()=>{await saveSettings();prefs.close();});
action("defaults",()=>{resetAll=true;restore(defaults);updateDuration();syncMusic();saveSettings();prefs.querySelector(".prefBody").scrollTop=0;});
function keyzone(e){
  if(e.code==="Space")return "C";
  const rows=["JKL;ASDF","UIOPQWER","12345678"];
  const c=e.code==="Semicolon"?";":e.code.replace(/^(Key|Digit)/,"");
  for(let i=0;i<rows.length;i++){
    const j=rows[i].indexOf(c);
    if(c.length===1 && j>=0)return (e.shiftKey?"DEK":"ABK")[i]+(j+1);
  }
}
document.onkeydown=e=>{
  if(prefs.open||$("picker").open||$("videoDialog").open)return;
  if(Landing.visible()){
    if(e.ctrlKey&&e.code==="KeyF"||e.code==="Enter"&&e.target.tagName!=="BUTTON"){
      e.preventDefault();if(!e.repeat)$("startLibrary").click();
    }else if(e.code==="F2"||e.code==="F11"){
      e.preventDefault();if(!e.repeat)$(e.code==="F2"?"startImport":"startExpand").click();
    }
    return;
  }
  if(e.ctrlKey&&e.code==="KeyE"&&!$("videoOpen").hidden){
    e.preventDefault();if(!e.repeat)$("videoOpen").click();return;
  }
  if(e.ctrlKey&&e.code==="KeyF"){e.preventDefault();$("library").click();return;}
  if(e.ctrlKey||e.metaKey||e.altKey)return;
  const k=e.code;
  if((k==="BracketLeft"||k==="BracketRight")&&!$("videoOpen").hidden){
    e.preventDefault();if(!e.repeat)VideoPanel.mark(k==="BracketLeft");return;
  }
  if(!$("trackResults").hidden){
    if(k==="Escape"){e.preventDefault();Results.dismiss();return;}
    if(k==="Tab"||(["Enter","Space"].includes(k)&&e.target.tagName==="BUTTON"))return;
  }
  if((e.target===$("volume")||e.target===$("speed"))&&["ArrowLeft","ArrowRight","Home","End"].includes(k))return;
  if(e.target.tagName==="SELECT"&&["Enter","Space","ArrowUp","ArrowDown"].includes(k))return;
  const shortcuts={Enter:"play",Tab:mode==="auto"?"manual":"auto",KeyM:"mute",F1:"keys",F2:"open",Home:"home",F11:"expand"};
  if(!$("ai").hidden)shortcuts.F6="ai";
  if(k==="Escape"&&panel.classList.contains("wide")){panel.classList.remove("wide");return;}
  if(!chart||state==="loading")return;
  if((mode==="auto"||mode==="ai")&&["Space","ArrowLeft","ArrowRight"].includes(k)){
    e.preventDefault();
    if(e.repeat)return;
    if(k==="Space")$("play").click();
    else if(mode==="ai")skip(k==="ArrowLeft"?-5:5).catch(fail);
    else beginArrow(k);
    return;
  }
  const z=keyzone(e);
  if(!shortcuts[k]&&!z&&!["ArrowLeft","ArrowRight","Minus","Equal","Period"].includes(k))return;
  e.preventDefault();if(e.repeat)return;
  if(shortcuts[k])$(shortcuts[k]).click();
  else if(z)pressed(k,z);
  else if(k==="Minus"||k==="Equal"){$("flow").value=+$("flow").value+(k==="Minus"?-.25:.25);changed();}
  else if(k==="Period"){
    (async()=>{
      if(state==="ready")await restart(mode,chart.start,false);
      await pause();time=Math.min(chart.duration,time+1/60);await tick(time,true);
    })().catch(fail);
  }else{
    const d=$("difficulty");
    if(d.disabled)return;
    d.selectedIndex=(d.selectedIndex+(k==="ArrowRight"?1:-1)+d.length)%d.length;
    d.onchange();
  }
};
document.onkeyup=e=>{
  if(arrow?.key===e.code)finishArrow().catch(fail);
  if(held.has(e.code))pressed(e.code);
};
window.addEventListener("blur",()=>{releaseInputs();syncBackground();});
window.addEventListener("focus",syncBackground);
document.addEventListener("visibilitychange",()=>{
  if(document.hidden)releaseInputs();
  syncBackground();
  advancePlayback();
  refresh=true;
});
function layoutStage({width,height}){
  const wide=width>=1000 && height>=415 && width-height>=440;
  panel.classList.toggle("spacious",wide);
  panel.classList.toggle("tallStage",width>0&&width<=710&&height-width>=188);
  if(wide&&plan)OrbitUI.timing(plan.timing);
  panel.style.setProperty("--rail",Math.max(0,(width-height)/2)+"px");
  $("wing").hidden=!wide||$("keys").checked;
  refresh=true;
}
new ResizeObserver(([entry])=>layoutStage(entry.contentRect)).observe($("stage"));
new ResizeObserver(()=>refresh=true).observe(ring);
new ResizeObserver(()=>refresh=true).observe(track);
document.addEventListener("fullscreenchange",()=>{refresh=true;});
Landing.bind();OrbitUI.bind();Kinetic.bind();restore(defaults);update();animate();

