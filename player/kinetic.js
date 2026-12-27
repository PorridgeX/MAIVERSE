"use strict";
// Artwork is drawn independently of the note canvas and never receives input.
const Kinetic=(()=>{
  const ink="#191d1d", gold="#ffe12c", white="#f7f8f2", tau=2*Math.PI;
  const clamp=x=>Math.max(0,Math.min(1,x));
  const motion=matchMedia("(prefers-reduced-motion: reduce)");
  const compact=matchMedia("(max-width:710px), (max-aspect-ratio:4/5)");
  const animateRim=()=>!compact.matches||panel.hasAttribute("data-phone");
  const noise=n=>{const a=Math.sin(n*37.493+1.571)*41373.241;return a-Math.floor(a);};
  let enabled=false, onHome=false, request=0, stamp=0, elapsed=0;
  let width=0, height=0, scale=1, cursorX=0, cursorY=0, mx=0, my=0;
  function surface(el,w,h,ratio){
    const pw=Math.round(w*ratio), ph=Math.round(h*ratio);
    if(el.width!==pw||el.height!==ph){el.width=pw;el.height=ph;}
    const ctx=el.getContext("2d");
    ctx.setTransform(ratio,0,0,ratio,0,0);
    ctx.clearRect(0,0,w,h);
    return ctx;
  }
  function polygon(c,points,fill,stroke){
    c.beginPath();
    points.forEach(([x,y],i)=>i?c.lineTo(x,y):c.moveTo(x,y));
    c.closePath();
    if(fill){c.fillStyle=fill;c.fill();}
    if(stroke){c.strokeStyle=stroke;c.stroke();}
  }

  // Two banks of four uninterrupted curves leave a channel for the slide.
  const staffY=(u,lane=4.5)=>height*(.92-1.27*(u-.42)**2+
    (lane-4.5)*.024+Math.sign(lane-4.5)*.037);
  function staff(c,run){
    const curve=lane=>{
      const y=staffY(0,lane),end=staffY(1,lane);
      c.beginPath();c.moveTo(0,y);
      c.quadraticCurveTo(run/2,2*staffY(.5,lane)-(y+end)/2,run,end);
    };
    c.save();
    curve(4.5);
    c.lineWidth=height*.314;c.globalCompositeOperation="destination-out";
    c.strokeStyle="#000d";c.stroke();c.globalCompositeOperation="source-over";
    const wash=c.createLinearGradient(0,0,run,0);
    for(const [x,v] of [[0,.39],[.14,.055],[.36,.10],[.58,.4],[.75,.59],[.91,.3],[1,0]])
      wash.addColorStop(x,"rgba(27,31,29,"+v+")");
    c.strokeStyle=wash;
    c.lineWidth=.8;
    for(let k=1;k<=8;k++){curve(k);c.stroke();}
    c.restore();
  }

  // An enlarged section of the eight-button rim. Each bar uses the same
  // time bin as the player's timeline, with eight evenly spaced index marks.
  function grooves(c,cx,cy,unit,paint=ink){
    const bins=chart.bins, peak=Math.max(1,...bins);
    c.save();c.translate(cx,cy);c.scale(unit,unit);
    for(const [r,weight,alpha] of [[321,1,.4],[333,1,.3],[418,1,.35],[431,1,.45],[482,.8,.23],[490,1,.16]]){
      c.beginPath();c.arc(0,0,r,0,tau);c.lineWidth=weight;c.strokeStyle=paint;c.globalAlpha=alpha;c.stroke();
    }
    for(let i=0;i<bins.length;i++){
      const a=tau*(i+.5)/bins.length;
      const length=7+73*Math.sqrt(bins[i]/peak);
      c.save();c.rotate(a);
      c.globalAlpha=.8;c.fillStyle=paint;c.fillRect(-1,-337,2,6);
      c.globalAlpha=.2+.12*(i%4===0);c.fillRect(-4,-343-length,8,length);
      c.globalAlpha=.75;c.fillRect(-4,-343-length,8,2);
      if(i%(bins.length/8)===0){c.fillStyle=gold;c.globalAlpha=1;c.fillRect(-4,-343-length,8,length);}
      c.restore();
    }
    for(let i=0;i<8;i++){
      c.rotate(tau/8);
      c.globalAlpha=.7;c.lineWidth=1;c.beginPath();c.moveTo(0,-326);c.lineTo(0,-456);c.stroke();
      c.lineWidth=7;c.beginPath();c.arc(0,0,431,.02,.18);c.stroke();
      c.lineWidth=2;c.beginPath();c.arc(0,0,431,.2,.53);c.stroke();
      c.fillStyle=paint;c.fillRect(-4,-435,8,8);
      c.globalAlpha=.6;
      for(let k=0;k<18;k++){
        c.save();c.rotate(.56+.011*k);c.beginPath();c.moveTo(0,-427);c.lineTo(5,-440);c.stroke();c.restore();
      }
    }
    c.restore();
  }

  let run=0, lead=0, lastChart;
  function scorePrint(cx,cy,unit){
    const c=surface($("ranges"),width,height,scale);
    const w=width,h=height;
    grooves(c,cx,cy,unit);
    if(compact.matches)return;
    // Keep the dark diagonal outside the button rim and its timing scale.
    c.save();c.beginPath();c.rect(0,0,w,h);
    c.moveTo(cx+unit*321,cy);c.arc(cx,cy,unit*321,0,tau);
    c.clip("evenodd");
    c.beginPath();c.moveTo(.743*w,h);c.lineTo(w,0);c.strokeStyle=ink;c.lineWidth=2;c.stroke();
    polygon(c,[[.755*w,h],[1.012*w,0],[w,0],[w,h]],"#1d2021");c.clip();
    grooves(c,cx,cy,unit,white);c.restore();
    // Leave the wordmark clear even at the tallest desktop aspect ratios.
    const title=document.querySelector(".startHero h1");
    const x=title.offsetLeft+title.offsetWidth-$("terrain").offsetLeft;
    const fade=c.createLinearGradient(x,0,x+Math.min(126,w*.092),0);
    fade.addColorStop(0,"transparent");fade.addColorStop(.23,"#0000");fade.addColorStop(1,"black");
    c.globalCompositeOperation="destination-in";c.fillStyle=fade;c.fillRect(0,0,w,h);
    c.globalCompositeOperation="source-over";
    run=cx-205*unit;
    const cue=document.querySelector(".homeCue");
    lead=Math.max(.47,(cue.offsetLeft+cue.offsetWidth-$("terrain").offsetLeft)/run+.077);
    staff(c,run);
  }

  // Rotate a pointed, asymmetric crystal in three axes, then depth-sort
  // the facets. Keep the colours printed rather than lighting the scene.
  const vertices=[[0,-1.25,0],[-.5,-.08,0],[0,.07,.47],[.53,0,0],[0,-.08,-.47],[.08,.94,0]];
  const faces=[[0,1,2],[0,2,3],[0,3,4],[0,4,1],[5,2,1],[5,3,2],[5,4,3],[5,1,4]];
  const palettes=[
    ["#171a1b","#393f40","#252829","#616663","#494e4e","#0e1010","#232728","#8e9391"],
    [gold,"#f4c91c","#ffed77","#ffdf19","#efb900","#ffec74","#fff5aa","#eabb04"],
    ["#dfe2de","#fdfef9","#afb7b5","#f6f8f4","#939e9b","#c6cbc8","#f7f8f8","#e4e7e5"]
  ];
  function crystal(c,x,y,r,angle,phase,tone){
    const a=Math.sin(phase), b=Math.cos(phase), tilt=.24*Math.sin(phase*.77);
    const points=vertices.map(([u,v,z])=>{
      const depth=z*b+u*a;
      return [r*(u*b-z*a),r*(v+depth*tilt),depth-v*tilt];
    });
    const order=faces.map(([i,j,k],n)=>[points[i][2]+points[j][2]+points[k][2],n]);
    c.save();c.translate(x,y);c.rotate(angle);c.lineWidth=.55;
    for(const [,n] of order.sort((a,b)=>a[0]-b[0])){
      const color=palettes[tone][n];
      polygon(c,faces[n].map(i=>points[i]),color,color);
    }
    c.restore();
  }
  // Coordinates follow the faceplate, not individual rotating SVG rings.
  const chips=[
    [-362,-232,24,.72,0],[-329,-248,9,1,1],[-380,-202,7,.25,2],
    [-391,36,12,.44,1],[-356,55,6,.86,0],
    [-282,253,36,.63,0],[-328,275,13,1,2],[-245,278,9,.31,1],
    [260,-269,22,.55,0],[291,-251,11,.95,2],[230,-289,8,1.2,0],
    [364,112,34,.47,1],[314,155,15,.64,0],[380,159,8,.8,2],[341,87,6,.7,0]
  ];
  function drawHome(t,cx,cy,unit){
    const c=$("drift").getContext("2d"), w=width,h=height;
    c.clearRect(0,0,w,h);
    c.save();c.translate(cx,cy);c.scale(unit,unit);
    if(animateRim()){
      for(let i=0;i<chips.length;i++){
        const [x,y,r,angle,tone]=chips[i],a=i*13.1+t*(.32+noise(i)*.29);
        const k=(.3+r/22);
        crystal(c,x+Math.sin(a)*6+mx*12*k,y+Math.cos(a)*8+my*13*k,r,
          angle+Math.cos(a*.8)*.28+mx*.14,t*.55+4.2*i,tone);
      }
      for(let j=0;j<74;j++){
        const a=t*.09+noise(j+131)*tau;
        const r=310+noise(j+231)*130, x=r*Math.cos(a),y=r*Math.sin(a);
        if(Math.abs(y)>317)continue;
        const size=1.2+noise(j+431)*3.1;
        c.globalAlpha=.25+.65*Math.abs(Math.sin(a*4+j));
        c.fillStyle=j%5?ink:gold;
        c.fillRect(x+mx*8,y+my*8,size,size);
      }
    }
    c.restore();
    if(compact.matches)return;
    const size=Math.min(run/850,h/555);
    const phase=(t%9.6)/9.6;
    const u=lead+(.99-lead)*clamp((phase-.12)/.70);
    // Equal spacing along the curve keeps the chevrons tight on the bend.
    for(let v=lead+.027;v<1;){
      const slope=-2.54*(v-.42)*h/run;
      c.save();c.translate(run*v,staffY(v));c.rotate(Math.atan(slope));c.scale(size,size);
      const fade=clamp((phase-.76-(v-lead)*.24)*10);
      c.globalAlpha=.10+.9*Math.max(fade,clamp((v-u)*42));
      polygon(c,[[-10,-15],[0,-15],[10,0],[0,15],[-10,15],[0,0]],ink);
      c.restore();
      v+=24*size/(run*Math.hypot(1,slope));
    }
    c.save();
    const v=phase<.86?u:lead;
    c.translate(run*v,staffY(v));c.rotate(t*.66);c.scale(size,size);
    c.globalAlpha=phase<.86?clamp((.98-u)*14):clamp((phase-.86)*8);
    c.lineWidth=4;
    const star=Array.from({length:10},(_,i)=>{
      const a=i*tau/10,r=i%2?15:31;return [r*Math.sin(a),-r*Math.cos(a)];
    });
    polygon(c,star,gold,ink);c.scale(.52,.52);polygon(c,star,ink);
    c.restore();
  }
  function animate(now){
    request=0;
    if(!enabled||!onHome||document.hidden||$("picker").open||$("prefs").open)return;
    const w=$("terrain").clientWidth,h=$("terrain").clientHeight, d=Math.min(devicePixelRatio||1,2);
    if(!w||!h)return;
    const dial=$("instrument");
    const unit=Math.min(dial.clientWidth/840,dial.clientHeight/666);
    const cx=dial.offsetLeft+dial.clientWidth/2-$("terrain").offsetLeft;
    const cy=dial.offsetTop+dial.clientHeight/2-$("terrain").offsetTop;
    if(w!==width||h!==height||scale!==d||chart!==lastChart){
      width=w;height=h;scale=d;lastChart=chart;
      scorePrint(cx,cy,unit);surface($("drift"),w,h,scale);
    }
    const dt=stamp?Math.min(50,now-stamp)*.001:0;
    stamp=now;elapsed+=dt;
    const f=1-Math.exp(-dt*5.5);
    mx+=(cursorX-mx)*f;my+=(cursorY-my)*f;
    drawHome(elapsed,cx,cy,unit);
    if(!motion.matches&&animateRim())request=requestAnimationFrame(animate);
  }
  function wake(){
    if(request)cancelAnimationFrame(request);
    request=0;stamp=0;
    if(onHome&&enabled)request=requestAnimationFrame(animate);
  }
  function home(on){
    onHome=on;
    if(!on){elapsed=cursorX=cursorY=mx=my=0;lastChart=null;}
    wake();
  }

  function sleeve(img){
    const print=$("deckBackdrop");
    print.hidden=!img||!enabled;
    if(print.hidden)return;
    print.src=img.src;
    if(!motion.matches){
      const cut=document.querySelector(".sleeveCut");
      cut.getAnimations().forEach(a=>a.cancel());
      cut.animate([{translate:"-105% 0"},{translate:"105% 0"}],
        {duration:485,easing:"cubic-bezier(.21,.78,.22,1)"});
    }
  }
  function configure(){
    const next=$("visualFX").checked&&panel.dataset.theme==="industry";
    if(enabled===next)return;
    enabled=next;
    panel.toggleAttribute("data-fx",enabled);
    if(enabled&&!$("deckImage").hidden)sleeve($("deckImage"));
    if(!enabled){
      for(const id of ["ranges","drift"]){
        const c=$(id);c.width=c.height=1;
      }
      width=height=0;
    }
    wake();
  }
  function bind(){
    $("landing").addEventListener("pointermove",event=>{
      if(!enabled||motion.matches||event.pointerType==="touch")return;
      cursorX=event.clientX/innerWidth*2-1;
      cursorY=event.clientY/innerHeight*2-1;
    });
    $("landing").addEventListener("pointerleave",()=>{cursorX=cursorY=0;});
    for(const id of ["picker","prefs"])$(id).addEventListener("toggle",wake);
    document.addEventListener("visibilitychange",wake);
    for(const media of [motion,compact])media.addEventListener("change",()=>{
      cursorX=cursorY=mx=my=0;wake();
    });
    new ResizeObserver(wake).observe($("terrain"));
  }
  return {bind,configure,home,sleeve};
})();
