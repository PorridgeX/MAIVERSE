"use strict";
// Visual Maimai: texture sprites and animation tracks from the supplied build.
// All times are chart seconds. No wall clock or mutable particle simulation.
const VisualEffects=(()=>{
  const images={},unit=49,quarter=Math.PI/2;
  let tracks,loaded=false;
  // CP / P2,P3 / G1,G2,G3 / GOOD / MISS use the engine's final score.
  const tones=[
    {label:"PERFECT", ink:"#74350b", edge:"#ffb400", main:"#fff56c", core:"#ffffc8", count:5},
    {label:"PERFECT", ink:"#85340a", edge:"#ff9300", main:"#ffcf20", core:"#fff9ae", count:5},
    {label:"GREAT", ink:"#78154c", edge:"#fa1c75", main:"#ff66b8", core:"#ffe2f8", count:4},
    {label:"GOOD", ink:"#065444", edge:"#00ba69", main:"#49f58d", core:"#d6ffdd", count:3},
    {label:"MISS", ink:"#232636", edge:"#71798f", main:"#acb5c9", core:"#edf0fa"}
  ];
  const toneFor=g=>tones[g===0?0:g<=2?1:g<=5?2:g-3];
  const paths=["hit_ball","hit_effect_star_1","hit_effect_star_2","firework"];
  const ready=!document.documentElement.hasAttribute("data-hit-effects") ? Promise.resolve() : Promise.all([
    fetch("effects/curves.json").then(response=>response.json()).then(data=>{tracks=data;}),
    ...paths.map(async name=>{
      const img=new Image();img.src="effects/"+name+".png";
      await img.decode();images[name]=img;
    })
  ]).then(()=>{
    // Material tint is constant per sprite. Cache once, outside the frame loop.
    function tint(img,color){
      const canvas=document.createElement("canvas");
      canvas.width=img.width;canvas.height=img.height;
      // Keep repeated offline captures consistent with the first sprite draw.
      const c=canvas.getContext("2d",{willReadFrequently:true});
      c.drawImage(img,0,0);c.globalCompositeOperation="source-in";
      c.fillStyle=color;c.fillRect(0,0,img.width,img.height);
      return canvas;
    }
    for(const color of tones.slice(0,4)){
      const cp=color===tones[0];
      color.big=tint(images.hit_effect_star_2,cp?"#fbc605":color.main);
      color.small=cp?images.hit_effect_star_1:tint(images.hit_effect_star_1,color.core);
      color.flash=cp?images.hit_ball:tint(images.hit_ball,color.main);
    }
    const [from,to]=tracks.particles[1].color;
    images.sparks=Array.from({length:12},(_,i)=>tint(images.hit_effect_star_2,
      "rgb("+from.map((v,k)=>Math.round(v+(to[k]-v)*i/11)).join(",")+")"));
    loaded=true;
  }).catch(err=>console.warn("Visual Maimai effects",err));

  // Unity keyframes store time, value, incoming tangent and outgoing tangent.
  function curve(rows,t){
    if(t<=rows[0][0])return rows[0][1];
    for(let i=1;i<rows.length;i++){
      const a=rows[i-1],b=rows[i];
      if(t>b[0])continue;
      const dt=b[0]-a[0],u=(t-a[0])/dt,v=1-u;
      return a[1]*(1+2*u)*v*v+b[1]*(1+2*v)*u*u+dt*u*v*(a[3]*v-b[2]*u);
    }
    return rows.at(-1)[1];
  }
  function draw(c,img,w,h=w){
    if(w>.01)c.drawImage(img,-w/2,-h/2,w,h);
  }
  function light(c,scale,alpha,color){
    c.save();c.globalAlpha*=alpha;draw(c,color.flash,542*unit/100*scale);c.restore();
  }
  // Cache the soft outline once. Only the placement and scale change per hit.
  function outline(star,tone){
    const tile=document.createElement("canvas");
    tile.width=tile.height=192;
    const c=tile.getContext("2d",{willReadFrequently:true}), count=star?10:6;
    c.translate(96,96);
    c.lineJoin="round";
    c.beginPath();
    for(let i=0;i<count;i++){
      const a=i*2*Math.PI/count-quarter, r=star && i%2 ? 39 : 72;
      c.lineTo(r*Math.cos(a),r*Math.sin(a));
    }
    c.closePath();
    const {edge,main,core}=tone;
    const [outer,mid,inner]=tone===tones[0]?["#ffd125","#ffdd28","#ffed4e"]:[edge,main,main];
    for(const [width,color] of [[32,edge+"0d"],[22,outer+"1a"],[15,mid+"3e"],
      [10,inner+"85"],[6,main+"ee"],[3,core+"ee"]]){
      c.lineWidth=width;c.strokeStyle=color;c.stroke();
    }
    // Preblur the small tiles once; dense chords should not blur a full frame.
    const frames=[tile];
    for(let i=1;i<=8;i++){
      const soft=document.createElement("canvas");
      soft.width=soft.height=tile.width;
      const g=soft.getContext("2d",{willReadFrequently:true});
      g.filter="blur("+i+"px)";
      g.drawImage(tile,0,0);
      frames.push(soft);
    }
    return frames;
  }
  for(const tone of tones.slice(0,4)){
    tone.hexagon=outline(false,tone);
    tone.star=outline(true,tone);
  }
  // In local key coordinates: outermost offset, bend on the way home,
  // starting and final radii, rotation and time of maximum separation.
  const outlines=[
    {x:  0,y:  0,bx: -2,by:  3,r:15,end:22,tilt:.21,spin: .36,peak:.16},
    {x: 19,y:-14,bx:  6,by:  5,r: 8,end:16,tilt:.56,spin:-.84,peak:.14},
    {x: 21,y: 16,bx: -1,by: -9,r:13,end:20,tilt:.13,spin: .64,peak:.22},
    {x:-21,y: 15,bx:  6,by:  7,r:10,end:19,tilt:-.2,spin:-.55,peak:.18},
    {x:-16,y:-17,bx: -8,by:  3,r:11,end:17,tilt:.32,spin: .92,peak:.25},
  ];
  const burstLife=br=>br ? .36 : .32;
  function smooth(t){
    const u=Math.min(1,Math.max(0,t));
    return u*u*(3-2*u);
  }
  function outlineBurst(c,age,br,visual,outer,size,tone){
    const p=age/burstLife(br);
    if(p>=1)return;
    // Local X follows the tangent of the judgment ring. Spread the centers
    // along it without stretching the hexagons or the stars themselves.
    const spread=outer ? 1.5 : 1;
    const scale=(outer ? 1.2 : 1)*(br ? 1.2 : 1);
    const tiles=br?tone.star:tone.hexagon;
    const blur=smooth((p-.56)/.4);
    const tile=tiles[Math.round(blur*(tiles.length-1))];
    if(visual && age<.12)light(c,.6*curve(tracks.tapLight,age*2),.3*curve(tracks.tapAlpha,age*2),tone);
    // At large note sizes, move the burst inward as it opens to keep the
    // outer tips inside the playfield. The initial flash stays on the key.
    if(outer && size>1)c.translate(0,34*(size-1)/size*smooth(p/.18));
    c.globalAlpha*=1-smooth((p-.60)/.40);
    for(const shape of outlines){
      // Retain the central outline and opposite satellites even on GOOD.
      if(tone.count<5 && shape===outlines[4])continue;
      if(tone.count<4 && shape===outlines[2])continue;
      const launch=1-Math.max(0,1-p/shape.peak)**3;
      const home=smooth((p-shape.peak)/(.96-shape.peak));
      const reach=launch*(1-home), bend=4*home*(1-home);
      const radius=shape.r*(.42+.58*launch)+(shape.end-shape.r)*smooth(p);
      c.save();
      c.translate((shape.x*reach+shape.bx*bend)*spread,shape.y*reach+shape.by*bend);
      c.rotate(shape.tilt+shape.spin*(.23*launch+.77*home));
      draw(c,tile,radius*(192/72)*scale);
      c.restore();
    }
  }
  function touchBurst(c,age,tone){
    const a=tracks.touch;
    const size=curve(a.scale,age)*unit/100;
    const big=tone.big,small=tone.small;
    // The outer layer follows the two position tracks. The inner layer has
    // fixed radii, a 45-degree offset, and half the parent scale.
    for(let ring=0;ring<2;ring++){
      const d1=unit*(ring ? .70:curve(a.big,age)),d2=unit*(ring ? .65:curve(a.small,age));
      c.save();
      if(ring){c.rotate(-quarter/2);c.scale(.5,.5);}
      for(let j=0;j<4;j++){
        c.save();c.rotate(-quarter/2);c.translate(0,-d1);
        draw(c,big,big.width*size*.5,big.height*size*.5);c.restore();
        c.save();c.translate(0,-d2);c.rotate(-Math.PI/9);
        draw(c,small,small.width*size*.4,small.height*size*.4);c.restore();
        c.rotate(quarter);
      }
      c.restore();
    }
  }
  // Reconstruct each burst deterministically. Integrate velocity limiting
  // at 60 Hz once per initial speed, then sample by age for arbitrary seeks.
  const pathsBySpeed=new Map();
  function distance(p,speed,t){
    speed=Math.round(speed*32)/32;
    let path=pathsBySpeed.get(speed);
    if(!path){
      path=[0];let v=speed;
      for(let f=1;f<=45;f++){
        path.push(path.at(-1)+v/60);
        v=(v-p.dampen*Math.max(0,v-p.limit))*Math.exp(-p.drag/60);
      }
      pathsBySpeed.set(speed,path);
    }
    const frame=Math.max(0,t*60),i=Math.floor(frame);
    return unit*(p.radius+path[i]+(path[i+1]-path[i])*(frame-i));
  }
  function particles(c,p,age,seed){
    if(age<0||age>=p.life)return;
    let x=(seed^0xa9b34f21)>>>0;
    const rand=()=>{x=(Math.imul(x,1664525)+1013904223)>>>0;return x/4294967296;};
    const range=([lo,hi])=>lo+(hi-lo)*rand();
    const count=p.count[0]+Math.floor(rand()*(p.count[1]-p.count[0]+1));
    const scale=curve(p.scale,age/p.life)*unit;
    for(let j=0;j<count;j++){
      const a=rand()*Math.PI*2,speed=range(p.speed),w=scale*range(p.size);
      const r=distance(p,speed,age),dx=Math.cos(a),dy=Math.sin(a);
      c.save();c.translate(r*dx,r*dy);
      draw(c,images.sparks[Math.floor(rand()*12)],w);
      c.restore();
    }
  }
  function firework(c,t,seed,gap){
    // The original sprite starts fully transparent. Give close hits a visible
    // first frame, then rejoin the unmodified animation at its brightness peak.
    const peak=tracks.fireAlpha[1][0];
    if(gap<peak && t<peak){
      const density=1-gap/peak;
      t+=(peak-t)*density*(1-.65*Math.exp(-t/.025));
    }
    if(t<.5){
      const rotations=tracks.fireRotation,index=t*60,i=Math.floor(index);
      const angle=rotations[i]+(rotations[i+1]-rotations[i])*(index-i);
      c.save();c.rotate(angle);c.globalAlpha*=curve(tracks.fireAlpha,t);
      draw(c,images.firework,10.8*unit*curve(tracks.fireScale,t));c.restore();
    }
    particles(c,tracks.particles[1],t,seed);
    particles(c,tracks.particles[2],t,seed^0x5f3759df);
  }
  function duration(n,visual){
    if(n.firework)return visual ? .7 : .92;
    if(n.br||!n.kind.startsWith("touch"))return burstLife(n.br);
    return visual ? .5 : ClassicTouch.duration(n,true);
  }
  // A pair of ivory glints at the leading edge of a critical hit.
  function critical(c,age,reach){
    if(age>=.18)return;
    const p=age/.18;
    c.save();
    c.globalAlpha*=1-smooth(p);
    for(const side of [-1,1]){
      const x=side*reach*(.55+.55*Math.sqrt(p)), y=side*5;
      const r=7-3*p;
      c.beginPath();c.moveTo(x,y-r);
      for(const [a,b] of [[1,0],[0,1],[-1,0],[0,-1]])c.quadraticCurveTo(x,y,x+a*r*.75,y+b*r);
      c.fillStyle="#fff";c.strokeStyle="#ffd431";c.lineWidth=1.8;c.stroke();c.fill();
    }
    c.restore();
  }
  // A miss leaves a broken, falling ring. It never launches firework particles.
  function miss(c,xy,age,size,angle){
    const p=age/.42;
    if(p<0||p>=1)return;
    const tone=tones[4],r=17+10*smooth(p*2);
    c.save();c.translate(...xy);c.scale(size,size);
    c.globalAlpha*=1-smooth((p-.44)/.56);
    c.lineCap="round";c.lineJoin="round";
    c.beginPath();
    for(let j=0;j<6;j++){
      const a=angle+j*Math.PI/3+p*(j%2 ? .32 : -.32);
      const dy=(j%2?9:19)*p*p;
      c.moveTo(r*Math.cos(a),dy+r*Math.sin(a));
      c.arc(0,dy,r,a,a+.76-.42*p);
    }
    const d=6+2*(1-smooth(p*4)),dy=9*p*p;
    c.moveTo(-d,dy-d);c.lineTo(d,dy+d);
    c.moveTo(-d,dy+d);c.lineTo(d,dy-d);
    for(const [width,color] of [[6,tone.ink],[3,tone.main],[1,tone.core]]){
      c.lineWidth=width;c.strokeStyle=color;c.stroke();
    }
    c.restore();
  }
  // Subtle directional feedback for a low slide grade, without a tap burst.
  function slideCue(c,n,xy,age,size,tone){
    if(age>=.32)return;
    c.save();c.translate(...xy);c.rotate(n.exitAngle??0);c.scale(size,size);
    c.globalAlpha*=1-smooth(age/.32);
    c.lineJoin="round";c.lineCap="round";
    c.beginPath();
    for(const off of [-22,-11]){
      const x=off+14*smooth(age/.19);
      c.moveTo(x-7,-10);c.lineTo(x,0);c.lineTo(x-7,10);
    }
    for(const [width,color] of [[8,tone.ink],[5,tone.main],[1.5,tone.core]]){
      c.lineWidth=width;c.strokeStyle=color;c.stroke();
    }
    c.restore();
  }
  function impact(c,n,xy,age,size,release,angle,visual=loaded,result=0){
    if(age<0 || age>=duration(n,visual))return;
    const touch=n.kind.startsWith("touch"),tone=toneFor(result);
    if(touch&&!visual){
      c.save();c.rotate(angle);
      ClassicTouch.impact(c,n,[0,-Math.hypot(...xy)],age,size,release,result?tone:null);
      c.restore();
      if(!n.br){
        if(result===0){
          c.save();c.translate(...xy);c.scale(size,size);c.rotate(angle);
          critical(c,age,36);
          c.restore();
        }
        return;
      }
    }
    c.save();
    if(visual&&n.firework){
      c.beginPath();c.arc(0,0,242,0,Math.PI*2);c.clip();
    }
    c.translate(...xy);
    if(visual&&n.firework){
      const seed=(Math.round(n.t*10000)^Math.imul(n.key+1,0x45d9f3b))>>>0;
      firework(c,age,seed,n.fireworkGap);
    }
    c.scale(size,size);c.rotate(angle);
    if(!touch||n.br)outlineBurst(c,age,n.br,visual,!touch,size,tone);
    else if(age<.5){
      if(n.kind==="touch")ClassicTouch.tapAccent(c,n,age,result?tone:null);
      touchBurst(c,age,tone);
    }
    if(result===0)critical(c,age,touch?36:49);
    c.restore();
  }
  return {ready,get loaded(){return loaded;},duration,impact,miss,slideCue,toneFor};
})();
