"use strict";
// MAIVERSE's built-in note set. All contours are drawn in playfield units.
// No external images, device-specific measurements, or wall-clock animation.
const MaiverseSkin = (() => {
  const turn = 2 * Math.PI;
  const ink = "#0b1124", paper = "#fffeff";
  const clamp = x => Math.max(0, Math.min(1, x));
  const pink = ["#ff428c","#ff9cc6"], blue = ["#359cff","#91eaff"];
  const gold = ["#ffce13","#fff779"], ember = ["#ff592b","#ffbc37"];
  const aqua = ["#09dbde","#8dfff5"], mint = ["#19e1ab","#a1ffdf"];
  function tone(n) {
    if (n.br) return ember;
    if (n.each) return gold;
    if (n.kind === "star") return blue;
    if (n.kind.startsWith("touch")) return aqua;
    return pink;
  }
  const pin = new Path2D("M0 -4 L4 0 0 4 -4 0 Z");
  const compass = new Path2D("M0 -28 L9 -10 28 0 9 10 0 28 -9 10 -28 0 -9 -10 Z");
  const blade = new Path2D("M0 -28 L9 -10 0 -13 Z M0 28 L-9 10 0 13 Z");
  const arrowFace = new Path2D("M-10 -15 H1 L10 -2 V2 L1 15 H-10 L-1 0 Z");
  const arrowTip = new Path2D("M-1 0 L-10 -15 H-7 L2 0 -7 15 H-10 Z");
  const bracket = new Path2D("M-17 -3 L-12 -8 H12 L17 -3 H5 L0 2 -5 -3 Z");
  const circle = new Path2D();
  circle.arc(0,0,20,0,turn);
  const cut = new Path2D();
  for (let i=0;i<2;i++) {
    const a = i*Math.PI;
    cut.moveTo(20*Math.cos(a),0);
    cut.arc(0,0,20,a,a+.85);
  }
  function stroke(c,path,style,width) {
    c.strokeStyle=style;
    c.lineWidth=width;
    c.stroke(path);
  }
  function fill(c,path,style) {
    c.fillStyle=style;
    c.fill(path);
  }
  function rim(c,path,colors,ex) {
    c.lineJoin="round";
    if (ex) {
      stroke(c,path,colors[0]+"58",18);
      stroke(c,path,colors[1],14);
    }
    stroke(c,path,ink,12);
    stroke(c,path,paper,9.5);
    stroke(c,path,colors[0],6.8);
  }
  function center(c,colors) {
    stroke(c,pin,ink,2.4);
    fill(c,pin,colors[1]);
  }
  function star(c,colors,ex,double) {
    if (double) {
      c.save();
      c.rotate(turn/8);
      rim(c,compass,colors,ex);
      c.restore();
    }
    rim(c,compass,colors,ex);
    fill(c,blade,colors[1]);
    center(c,colors);
  }
  function hold(c,n,colors,length) {
    // The two angled caps meet to form a short hexagon at release.
    const rail = new Path2D();
    rail.moveTo(25,0);
    rail.lineTo(13,19);
    rail.lineTo(-length-13,19);
    rail.lineTo(-length-25,0);
    rail.lineTo(-length-13,-19);
    rail.lineTo(13,-19);
    rail.closePath();
    fill(c,rail,colors[0]+"2e");
    rim(c,rail,colors,n.ex);
    c.fillStyle=colors[1];
    for (const y of [-19,19]) c.fillRect(-length-10,y-3.4,15,6.8);
    center(c,colors);
  }
  function touch(c,n,t,lead,size) {
    if (t>n.end || lead<=0) return;
    const p=clamp(1+(t-n.t)/lead), held=n.kind==="touchhold";
    const colors=tone(n), gap=12+23*(1-Math.pow(p,5));
    c.save();
    c.translate(...n.xy);
    c.scale(size,size);
    c.globalAlpha*=clamp(p*5);
    c.lineJoin="round";
    if (held && t>=n.t) {
      const progress=clamp((t-n.t)/Math.max(.001,n.end-n.t));
      const charge=new Path2D();
      charge.arc(0,0,36,-turn/4,turn*progress-turn/4);
      stroke(c,charge,ink,8);
      stroke(c,charge,mint[0],5);
    }
    for (let i=0;i<4;i++) {
      c.save();
      c.translate(0,-gap);
      stroke(c,bracket,ink,5);
      stroke(c,bracket,paper,2.5);
      fill(c,bracket,held?[pink,gold,mint,blue][i][0]:colors[0]);
      c.restore();
      c.rotate(turn/4);
    }
    center(c,colors);
    c.restore();
  }
  function note(c,n,t,lead,flow,size,rotate=true,head) {
    if (n.kind.startsWith("touch")) return touch(c,n,t,lead,size);
    head ??= ClassicMotion.outer(flow,n.hs,n.t-t);
    const s=head.scale*size, a=(n.key*45-112.5)*Math.PI/180;
    if (s<.01) return;
    const colors=tone(n);
    c.save();
    c.translate(head.r*Math.cos(a),head.r*Math.sin(a));
    c.scale(s,s);
    if (n.kind==="star") {
      if (rotate) c.rotate((t-n.t)*(n.spin??4));
      star(c,colors,n.ex,n.doubleStar);
    } else if (n.kind==="hold") {
      const tail=ClassicMotion.outer(flow,n.hs,n.end-t);
      c.rotate(a);
      hold(c,n,colors,Math.max(0,head.r-tail.r)/s);
    } else {
      c.rotate(a-.42);
      rim(c,circle,colors,n.ex);
      c.lineCap="butt";
      stroke(c,cut,colors[1],6.8);
      center(c,colors);
    }
    c.restore();
  }
  function traveler(c,n,x,y,angle,radius) {
    c.save();
    c.translate(x,y);
    c.rotate(angle);
    c.scale(radius/32,radius/32);
    star(c,n.br?ember:n.each?gold:blue,false,false);
    c.restore();
  }
  function arrow(c,n,x,y,angle,size) {
    const colors=n.br?ember:n.each?gold:aqua;
    c.save();
    c.translate(x,y);
    c.rotate(angle);
    c.scale(size,size);
    c.lineJoin="round";
    stroke(c,arrowFace,ink,2.4);
    fill(c,arrowFace,colors[0]);
    fill(c,arrowTip,colors[1]);
    c.restore();
  }
  function fan(c,n,i,a,b,d,size) {
    const colors=n.br?ember:n.each?gold:aqua;
    const v=new Path2D();
    v.moveTo(...a);
    v.lineTo(...b);
    v.lineTo(...d);
    c.save();
    c.lineJoin="round";
    const w=(8+i*.44)*size;
    stroke(c,v,ink,w+2);
    stroke(c,v,colors[0],w);
    stroke(c,v,colors[1],1.6*size);
    c.restore();
  }
  return {note,traveler,arrow,fan};
})();
