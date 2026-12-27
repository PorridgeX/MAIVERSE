"use strict";
// Visual layers only. The song clock, hand plan and judge stay in the player.
const OrbitUI=(()=>{
  const enabled=()=>panel.dataset.theme==="industry";
  const mobile=matchMedia("(max-width:710px)");
  let timer, labelID=0;

  // A family of offset Béziers makes a contour print. Keep the title area clear.
  function relief(){
    const contours=[], round=Math.round;
    for(let i=0;i<44;i++){
      const v=i/43, z=Math.sin(Math.PI*v);
      const d = "M-40 "+round(394+424*v)+
        " C130 "+round(418+300*v)+" 202 "+round(583+120*v-112*z)+" 409 "+round(566+158*v-48*z)+
        " S647 "+round(535+45*v+135*z)+" 762 "+round(388+227*v)+
        " S943 "+round(312+271*v)+" 1102 "+round(185+373*v)+
        " S1400 "+round(163+340*v+85*z)+" 1640 "+round(66+353*v-103*z);
      contours.push('<path d="'+d+'" stroke-width="'+(i%8===0?1.35:.82)+'"/>');
    }
    return '<svg preserveAspectRatio="none" viewBox="0 0 1600 640" fill="none" aria-hidden="true">'+
      '<g stroke="currentColor">'+contours.join("")+'</g></svg>';
  }
  function clockText(){
    const now=new Date(), time=$("localTime");
    time.textContent=now.toTimeString().slice(0,8);
    time.previousElementSibling.style.setProperty("--seconds",now.getSeconds()+1);
    timer=setTimeout(clockText,1010-now.getMilliseconds());
  }
  function home(on){
    clearTimeout(timer);
    Kinetic.home(on);
    if(on){
      if(!$("mapField").firstChild)$("mapField").innerHTML=relief();
      clockText();
    }else label(null);
  }
  // Never replace the current label with a slow image from an earlier hover.
  function label(tile){
    const token=++labelID;
    const disk=$("instrument"), img=tile?.querySelector(".quickArt img");
    const clear=()=>disk.classList.remove("hasLabel");
    if(!img||!enabled()||(mobile.matches&&!panel.hasAttribute("data-phone")))return clear();
    const sleeve=$("homeSleeve");
    const next=sleeve.querySelector("img:not(.printed)");
    const active=sleeve.querySelector(".printed");
    const update=panel.hasAttribute("data-fx")&&active?.src!==img.src;
    // Keep the previous print in place until its successor has decoded.
    if(update)next.src=img.src;
    Promise.all(update?[img.decode(),next.decode()]:[img.decode()]).then(()=>{
      if(token!==labelID)return;
      if(update){
        active?.classList.remove("printed");
        next.classList.add("printed");
      }
      const {title,level,rating}=tile.song;
      $("homeTitle").textContent=title;
      $("homeRating").textContent=(levels[level]||level)+"  "+levelText(rating);
      $("labelImage").setAttribute("href",img.src);
      disk.classList.add("hasLabel");
    }).catch(()=>{if(token===labelID)clear();});
  }
  function arrive(tile,options){
    const entry=tile.entry||tile.song;
    if(!entry||!enabled())return ()=>null;
    const curtain=$("arrival"), img=$("arrivalArt");
    const key=options.level||entry.level;
    const rating=entry.ratings?.[key]??entry.rating;
    $("arrivalLevel").textContent=rating?(levels[key]||key)+"  "+levelText(rating):"MAIVERSE";
    $("arrivalTitle").textContent=entry.title;
    $("arrivalArtist").textContent=entry.artist||"";
    const cover=tile.querySelector("img")?.src||(entry.cover?"jacket/"+entry.id:"");
    img.hidden=!cover;
    img.onerror=()=>{img.hidden=true;};
    if(cover)img.src=cover;
    // Use the dialog's own layer when it is modal. No timer blocks navigation.
    const dialog=tile.closest("dialog");
    (dialog||panel).append(curtain);
    curtain.hidden=false;
    const shown=performance.now();
    return ()=>{
      const rect=!img.hidden&&performance.now()-shown>320?img.getBoundingClientRect():null;
      curtain.hidden=true;
      panel.append(curtain);
      return rect;
    };
  }
  // A side branch on the music bus. Never route playback through the display.
  const spectrumSize=matchMedia("(min-height:690px)");
  let analyser, bins, lastFrame=-Infinity;
  function analyse(context,bus){
    if(!context.createAnalyser)return;
    analyser=context.createAnalyser();
    analyser.fftSize=1024;
    analyser.smoothingTimeConstant=.74;
    bins=new Uint8Array(analyser.frequencyBinCount);
    bus.connect(analyser);
  }
  // The converter wraps lines at four quarters even in odd meters. Compare
  // recurring attacks instead. A count-in is only a hint, never a time signature.
  function pulseGroup(notes,tempos,hint){
    const attacks=new Map();
    let ti=0;
    for(const n of notes){
      while(tempos[ti+1]?.t<=n.t+1e-7)ti++;
      const {t,bpm,beat}=tempos[ti];
      const slot=(beat+(n.t-t)*bpm/60)*4, tick=Math.round(slot);
      if(Math.abs(slot-tick)>.21)continue;
      // Separate the attack pattern from the distribution of non-tap notes.
      const key=tick*2;
      attacks.set(key,(attacks.get(key)||0)+1);
      if(n.kind!=="tap")attacks.set(key+1,(attacks.get(key+1)||0)+1);
    }
    if(attacks.size<24)return 0;
    const energy=Array.from(attacks.values()).reduce((s,x)=>s+x*x,0);
    const scores=new Map();
    function similarity(lag){
      if(!scores.has(lag)){
        let dot=0;
        for(const [key,count] of attacks)dot+=count*(attacks.get(key+8*lag)||0);
        scores.set(lag,dot/energy);
      }
      return scores.get(lag);
    }
    // A regular stream matches every lag equally. Require peaks above adjacent
    // lags at one and two cycles before showing a group of lights.
    function contrast(d){
      return similarity(d)-(similarity(d-1)+similarity(d+1))/2;
    }
    const strength=n=>.6*contrast(n)+.4*contrast(2*n);
    const candidates=[3,4,5,7].map(n=>({n,score:strength(n)})).sort((a,b)=>b.score-a.score);
    const [best,next]=candidates;
    if(Number.isInteger(hint)&&hint>=2&&hint<=12&&strength(hint)>=Math.max(.03,best.score*.5))return hint;
    return best.score>=.055&&best.score-next.score>=.02?best.n:0;
  }
  function beatGuide(data){
    // Integrate elapsed quarters across BPM changes. Seeking to the same time
    // must produce the same light, regardless of playback speed or frame rate.
    const tempos=[];
    for(const [ms,bpm] of data.bpm??[]){
      const t=ms/1000, prev=tempos.at(-1);
      tempos.push({t,bpm,beat:prev?prev.beat+(t-prev.t)*prev.bpm/60:0});
    }
    if(!tempos.length)tempos.push({t:data.beatOrigin||0,bpm:120,beat:0});
    const groups=data.meters?.length?data.meters:[[0,pulseGroup(data.notes,tempos,data.clockCount),4]];
    return t=>{
      const tempo=tempos.findLast(p=>p.t<=t)??tempos[0];
      const beat=tempo.beat+(t-tempo.t)*tempo.bpm/60;
      const [origin,count,unit]=groups.findLast(g=>g[0]<=beat+1e-7)??groups[0];
      return {bpm:tempo.bpm,count,pulse:(beat-origin)*unit/4+1e-7};
    };
  }
  function beatLights({count,pulse}){
    const indicator=$("beatIndex");
    if(+indicator.dataset.count!==count){
      indicator.dataset.count=count;
      indicator.replaceChildren(...Array.from({length:count||1},()=>document.createElement("i")));
      indicator.classList.toggle("triples",count>=6&&count%3===0);
      indicator.dataset.beat=0;
    }
    const active=pulse>=0&&state!=="ready"&&state!=="end"&&state!=="loading";
    const step=active?(count?1+Math.floor(pulse)%count:Number(pulse%1<.32)):0;
    const old=+indicator.dataset.beat;
    if(old===step)return;
    if(old)indicator.children[old-1].classList.remove("on");
    if(step)indicator.children[step-1].classList.add("on");
    indicator.dataset.beat=step;
  }
  function frame(position,spectrum){
    if(!entryMotion.enabled()||document.hidden)return;
    const now=performance.now();
    if(playing&&now-lastFrame<33)return;
    lastFrame=now;
    beatLights(position);
    if(!spectrumSize.matches&&!panel.hasAttribute("data-phone"))return;
    const canvas=$("deckMeter"), ctx=canvas.getContext("2d");
    if(!spectrum&&(!playing||!analyser)){
      ctx.clearRect(0,0,540,68);
      return;
    }
    if(!spectrum)analyser.getByteFrequencyData(bins);
    const levels=spectrum||bins;
    ctx.clearRect(0,0,540,68);
    // Dense in the low end, progressively wider bands at high frequencies.
    let first=1;
    for(let j=0;j<45;j++){
      const end=1+Math.round(9*(Math.pow(41,(j+1)/45)-1));
      let peak=0;
      for(let i=first;i<end;i++)peak=Math.max(peak,levels[i]);
      first=end;
      const h=2+Math.round((peak/255)**1.5*64);
      ctx.fillStyle="#ffe12c";
      ctx.fillRect(j*12,68-h,8,h);
    }
  }
  const ink=["#fff68d","#ffb52c","#ff6db0","#55db9e"];
  function timing(events){
    if(!enabled()||!panel.classList.contains("spacious"))return;
    if(!spectrumSize.matches&&!panel.hasAttribute("data-phone"))return;
    const ctx=$("hitStrip").getContext("2d");
    ctx.clearRect(0,0,600,48);
    ctx.fillStyle="#ffffff45";
    for(let i=0;i<=40;i++)ctx.fillRect(Math.min(598,15*i),12,2,i%5===0?23:12);
    ctx.fillRect(0,11,600,2);
    ctx.fillStyle="#ffffff";
    ctx.fillRect(299,2,2,44);
    for(let j=Math.max(0,events.length-24);j<events.length;j++){
      const [,ms,g]=events[j], newest=j===events.length-1;
      const x=Math.max(5,Math.min(595,300+ms*3));
      ctx.globalAlpha=newest?1:.12+.47*(1-(events.length-1-j)/24);
      ctx.fillStyle=ink[g];
      ctx.fillRect(x-(newest?5:2),newest?2:11,newest?10:4,newest?44:24);
    }
    ctx.globalAlpha=1;
  }
  function bindScrub(){
    const bar=$("density"), hint=$("seekLabel");
    bar.addEventListener("pointermove",e=>{
      if(!enabled()||!chart||mode==="manual"||state==="loading")return;
      const rect=bar.getBoundingClientRect(), x=Math.max(0,Math.min(rect.width,e.clientX-rect.left));
      const t=chart.start+x/rect.width*(chart.duration-chart.start);
      const tick=Math.round(Math.abs(t)*10);
      hint.textContent=(t<0?"−":"")+stamp(tick/10)+"."+tick%10;
      hint.style.left=(bar.offsetLeft+x)+"px";
      hint.hidden=false;
    });
    for(const kind of ["pointerleave","pointercancel","pointerdown"])
      bar.addEventListener(kind,()=>{hint.hidden=true;});
  }
  // The mean and trace are derived only from scored events with a real offset.
  function finish(){
    const events=plan.timing;
    const review=$("timingReview");
    review.hidden=!events.length;
    if(!events.length||!enabled())return;
    const mean=events.reduce((sum,item)=>sum+item[1],0)/events.length;
    const label=(Math.abs(mean)<.05?"0.0":(mean>0?"+":"")+mean.toFixed(1))+" ms";
    $("meanDelta").textContent="平均 "+label;
    review.title="有时间偏差记录的 "+events.length+" 个判定，平均 "+label+"。中线为准点，上方为晚，下方为早，范围 ±100 ms。";
    const {width:w,height:h}=$("runPlot"),ctx=$("runPlot").getContext("2d");
    ctx.clearRect(0,0,w,h);
    ctx.fillStyle="#171a1a26";
    for(let j=1;j<16;j++)ctx.fillRect(j*w/16,0,2,h);
    ctx.fillRect(0,h/2-1,w,2);
    for(const [end,diff,rank] of events){
      const x=Math.min(1,Math.max(0,end/chart.duration));
      const y=Math.max(-1,Math.min(1,diff/100));
      ctx.fillStyle=["#12161599","#bf6700","#d83270","#247957"][rank];
      ctx.fillRect(x*(w-7),h/2-y*(h/2-4)-3,7,7);
    }
  }
  function bindSettings(){
    const drawer=$("prefs"), body=drawer.querySelector(".prefBody");
    const buttons=[...drawer.querySelectorAll(".prefJump button")];
    const headings=[...body.querySelectorAll("h3")];
    let target=null;
    function mark(current){
      buttons.forEach((button,i)=>{
        if(i===current)button.setAttribute("aria-current","location");
        else button.removeAttribute("aria-current");
      });
    }
    const offset=heading=>heading.getBoundingClientRect().top-body.getBoundingClientRect().top;
    function section(){
      if(!drawer.open||!enabled()||target!==null)return;
      const last=$("jackOptions").hidden?headings.length-2:headings.length-1;
      let current=0;
      for(let i=1;i<=last;i++)if(offset(headings[i])<=28)current=i;
      if(body.scrollTop>1&&body.scrollTop+body.clientHeight>=body.scrollHeight-2)current=last;
      mark(current);
    }
    buttons.forEach((button,i)=>button.addEventListener("click",()=>{
      target=i;
      mark(i);
      const top=i===0?0:offset(headings[i])+body.scrollTop;
      body.scrollTo({top,behavior:entryMotion.enabled()?"smooth":"instant"});
    }));
    body.addEventListener("scroll",section,{passive:true});
    for(const event of ["wheel","pointerdown","keydown","touchstart"])
      body.addEventListener(event,()=>{target=null;},{passive:true});
    drawer.addEventListener("close",()=>{target=null;});
    drawer.addEventListener("toggle",section);
    $("defaults").addEventListener("click",()=>{target=null;mark(0);});
    new ResizeObserver(section).observe(body);
  }
  // Resolve the jacket's final square before starting the cut. Layout offsets
  // stay stable while the cover and its parents animate into place.
  function revealResults(panel){
    const sheet=panel.querySelector(".resultSheet");
    const track=sheet.querySelector(".resultTrack");
    const jacket=track.querySelector(".resultJacket");
    const print=panel.querySelector(".jacketPrint");
    if(!print.offsetWidth)return;
    const x=sheet.offsetLeft+track.offsetLeft+jacket.offsetLeft;
    const y=sheet.offsetTop+track.offsetTop+jacket.offsetTop;
    print.style.setProperty("--dx",(x-print.offsetLeft)+"px");
    print.style.setProperty("--dy",(y-print.offsetTop)+"px");
    print.style.setProperty("--target",jacket.offsetWidth/print.offsetWidth);
    panel.classList.add("measured");
    // Move the existing row, badge and timeline animations together. No timer
    // holds the app open, and removing the results cancels the entire sequence.
    const access=sheet.getAnimations().find(a=>a.animationName==="sheetAccess");
    const start=access?.effect.getComputedTiming().endTime??0;
    for(const a of sheet.getAnimations({subtree:true})){
      const t=a.effect.getTiming();
      if(a.effect.target!==sheet&&t.iterations!==Infinity)a.effect.updateTiming({delay:t.delay+start});
    }
  }
  function skipReveal(){
    const results=$("trackResults");
    if(!results.classList.contains("finale"))return;
    for(const a of results.getAnimations({subtree:true}))
      if(a.playState!=="finished"&&a.effect.getTiming().iterations!==Infinity)a.finish();
  }
  function bind(){
    $("stagePrint").innerHTML=relief();
    $("resultContours").innerHTML=$("stagePrint").innerHTML;
    document.querySelector(".proofLines").innerHTML=$("stagePrint").innerHTML;
    bindScrub();
    bindSettings();
    $("trackResults").addEventListener("click",event=>{
      if(!event.target.closest("button"))skipReveal();
    });
    $("trackResults").addEventListener("focusin",event=>{
      if(event.target!==$("trackResults"))skipReveal();
    });
    window.addEventListener("resize",skipReveal);
    // The phone uses a persistent sleeve and swipe gestures instead of hover.
    if(panel.hasAttribute("data-phone"))return;
    for(const kind of ["pointerover","focusin"]){
      $("quickSongs").addEventListener(kind,e=>{
        const tile=e.target.closest(".quickSong");
        if(tile&&!tile.contains(e.relatedTarget))label(tile);
      });
    }
    for(const kind of ["pointerleave","focusout"]){
      $("quickSongs").addEventListener(kind,e=>{
        if(!$("quickSongs").contains(e.relatedTarget))label(null);
      });
    }
  }
  return {bind,home,label,arrive,revealResults,finish,analyse,beatGuide,frame,timing};
})();
