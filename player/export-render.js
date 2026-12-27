/* Installed only in the private render window. The desktop player never loads this file. */
() => {
  "use strict";
  const hz=48000, resultSeconds=4.5;
  let config, from, until, drainFrame, audio, cut, bare, backdrop;
  let sceneAnimations=[], resultAnimations=[];
  function animations(root){
    const list=root.getAnimations({subtree:true});
    for(const a of list)a.pause();
    return list;
  }
  function seek(list,ms){
    for(const a of list)a.currentTime=ms;
  }
  async function prepare(options){
    config=options;
    if(chart.audio&&!audioData&&config.music)throw Error("无法解码当前歌曲，请检查音频文件");
    from=config.start??chart.start;
    until=config.end??chart.duration;
    if(from>=until||until>chart.duration+.001)throw Error("所选片段超出了歌曲时长");
    bare=!config.ui&&!config.cover&&!config.score;
    panel.classList.add("renderVideo");
    panel.classList.toggle("wide",!config.ui);
    panel.classList.toggle("renderBare",bare);
    panel.classList.toggle("noSleeve",!config.cover);
    panel.classList.toggle("noScore",!config.score);
    coverFade=null;
    setCoverOpacity(1);
    await restart(config.mode,from,false);
    entryMotion.stop();
    await document.fonts.ready;
    await Promise.all(artwork.filter(el=>!el.hidden).map(el=>el.decode()));
    layoutStage($("stage").getBoundingClientRect());
    $("notice").hidden=true;
    // Paint the transport in play state, but advance only from the frame counter.
    playing=true;
    state="playing";
    update();
    playing=false;
    syncBackground();
    // Measure the running clock, without the extra digit used while paused.
    refresh=true;
    redraw(null,bare);
    sceneAnimations=animations(panel);
    seek(sceneAnimations,5000);
    if(bare)backdrop=makeBackdrop();
  }

  async function mix(){
    const musicLevel=+$("volume").value/100;
    const noteLevel=+$("noteVolume").value;
    const withHits=config.sfx&&noteLevel>0;
    const samples=withHits?await OrbitHits.Mixer.decode(new OfflineAudioContext(2,1,hz),sampleNames):{};
    // Start before the cut so already ringing one-shots, long risers and the
    // music offset are identical to a continuous run through this section.
    const pad=withHits?Math.max(3,...Object.values(samples).map(s=>s.duration)):.02;
    const begin=from-pad;
    const ctx=new OfflineAudioContext(2,Math.ceil((until-begin+pad)*hz),hz);
    const master=ctx.createGain();
    connectOutput(ctx,master);
    if(audioData&&musicLevel){
      const track=ctx.createBufferSource(), gain=ctx.createGain();
      track.buffer=audioData;
      gain.gain.value=musicLevel;
      track.connect(gain).connect(master);
      const when=-offset("audioOffset")-begin;
      if(-when<audioData.duration)track.start(Math.max(0,when),Math.max(0,-when));
    }
    let last=until,mixer;
    const cues=[];
    if(withHits){
      mixer=new OrbitHits.Mixer(ctx,[],samples);
      await mixer.ready;
      mixer.configure(true,noteLevel,channels,$("hitLayer").value);
      // Chart answers always use chart time. The AI timeline only replaces judgments.
      for(const ev of scheduledScore()){
        if(ev.t>=until&&config.end!==null)break;
        if(!mixer.api.audible(ev))continue;
        const end=mixer.endAt(ev);
        if(end<=begin)continue;
        if(config.end===null)last=Math.max(last,end);
        cues.push(ev);
      }
      if($("countIn").checked&&chart.beats.length){
        const count=new OrbitHits.CountIn(ctx,master);
        // As in live playback, the optional local count-in may be absent.
        await count.ready.catch(()=>{});
        count.bus.gain.value=noteLevel/100;
        count.start(chart.beats,begin,-begin);
      }
    }
    // Connecting the entire song up front makes Web Audio visit thousands of
    // silent future voices for every block. Schedule a small window at a time
    // on one continuous offline clock, including voices spanning a boundary.
    let next=0;
    function schedule(through){
      while(next<cues.length&&cues[next].t-begin<through){
        const ev=cues[next++];
        mixer.trigger(ev,ev.t-begin,Math.max(0,begin-ev.t));
      }
    }
    const step=2, duration=ctx.length/hz;
    schedule(step+.05);
    let at=step, pause=next<cues.length&&at<duration?ctx.suspend(at):null;
    const rendering=ctx.startRendering();
    while(pause){
      await pause;
      at+=step;
      schedule(at+.05);
      pause=next<cues.length&&at<duration?ctx.suspend(at):null;
      await ctx.resume();
    }
    const mixed=await rendering;
    cut=Math.round((from-begin)*hz);
    audio=[mixed.getChannelData(0),mixed.getChannelData(1)];
    const seconds=last-from;
    drainFrame=Math.max(1,Math.ceil(seconds*config.fps-1e-6));
    const frames=drainFrame+(config.results?Math.round(resultSeconds*config.fps):0);
    return {frames,drainFrame};
  }

  function pcm(offset,length){
    const raw=new Int16Array(length*2);
    const limit=config.end===null?Infinity:Math.round((until-from)*hz);
    for(let i=0;i<length&&offset+i<limit;i++){
      const j=i+offset;
      const gain=Math.min(1,j/240,(limit-j)/240)*32767;
      for(let ch=0;ch<2;ch++){
        const x=audio[ch][cut+j]||0;
        raw[2*i+ch]=Math.round(Math.max(-1,Math.min(1,x))*gain);
      }
    }
    return transfer(new Uint8Array(raw.buffer));
  }
  function transfer(bytes){
    // One block in flight on the export-only, loopback player connection.
    // Leave large outliers or standalone preview calls on the text bridge.
    if(config.binary&&bytes.length&&bytes.length<=16*1024*1024)return send(bytes);
    return base64(bytes);
  }
  function base64(bytes){
    if(bytes.toBase64)return bytes.toBase64();
    let text="";
    for(let i=0;i<bytes.length;i+=16384)text+=String.fromCharCode(...bytes.subarray(i,i+16384));
    return btoa(text);
  }

  // Sample the music at the exported frame, independently of the browser's clock.
  // Goertzel filters use the same logarithmic bands as the live sleeve meter.
  const bands=Array.from({length:45},(_,i)=>{
    const bin=1+Math.round(9*(Math.pow(41,(i+.5)/45)-1));
    return [bin,2*Math.cos(2*Math.PI*bin/1024)];
  });
  const levels=new Uint8Array(512);
  function spectrum(){
    if(!audioData||!config.cover||!+$("volume").value)return null;
    const wave=audioData.getChannelData(0);
    const end=Math.round((time+offset("audioOffset"))*audioData.sampleRate);
    for(const [bin,k] of bands){
      let a=0,b=0;
      for(let i=Math.max(0,end-1024);i<end&&i<wave.length;i++){
        const v=wave[i]+k*a-b;
        b=a;a=v;
      }
      const power=Math.max(0,a*a+b*b-k*a*b);
      levels[bin]=Math.min(255,Math.max(0,Math.round(80+42*Math.log10(power+1e-6))));
    }
    return levels;
  }
  function makeBackdrop(){
    const bg=document.createElement("canvas");
    bg.width=480;bg.height=270;
    const ctx=bg.getContext("2d");
    ctx.fillStyle="#0b0c0d";ctx.fillRect(0,0,480,270);
    if(image){
      ctx.filter="blur(26px) saturate(.6)";
      ctx.globalAlpha=Math.min(.36,+$("brightness").value/90);
      ctx.drawImage(image,-48,-153,576,576);
    }
    return bg;
  }
  function compose(){
    const ctx=ring.getContext("2d"), w=ring.width, h=ring.height;
    ctx.save();
    ctx.resetTransform();
    const mask=ctx.createRadialGradient(w/2,h/2,h*.48,w/2,h/2,h*.50);
    mask.addColorStop(0,"#000");mask.addColorStop(1,"transparent");
    ctx.globalCompositeOperation="destination-in";
    ctx.fillStyle=mask;ctx.fillRect(0,0,w,h);
    ctx.globalCompositeOperation="destination-over";
    ctx.fillStyle="#000";
    ctx.beginPath();ctx.arc(w/2,h/2,.487*h,0,2*Math.PI);ctx.fill();
    ctx.drawImage(backdrop,0,0,w,h);
    ctx.restore();
  }

  // Keep all static artwork, labels and controls from the real player. Only
  // the changing surfaces and numbers need to be composited for every frame.
  let output, viewport, overlay, draws, disc;
  const rect=node=>node.getBoundingClientRect();
  const bounds=id=>rect($(id));
  function painter(node,align="left"){
    const r=rect(node), style=getComputedStyle(node);
    const font=style.fontWeight+" "+style.fontSize+" "+style.fontFamily;
    const color=style.color, gap=style.letterSpacing==="normal"?"0px":style.letterSpacing;
    const x=align==="left"?r.left:r.right;
    // Align the capital height with the middle of the original line box.
    const y=(r.top+r.bottom)/2+parseFloat(style.fontSize)*.35;
    return (ctx,value=node.textContent,dx=0)=>{
      ctx.font=font;ctx.letterSpacing=gap;ctx.fillStyle=color;ctx.textAlign=align;
      ctx.fillText(value,x+dx,y);
    };
  }
  function layer(id){
    const canvas=$(id), r=rect(canvas), alpha=+getComputedStyle(canvas).opacity;
    if(!r.width||!r.height)return;
    draws.push(ctx=>{
      ctx.globalAlpha=alpha;
      ctx.drawImage(canvas,r.x,r.y,r.width,r.height);
      ctx.globalAlpha=1;
    });
  }
  function scoreLayers(industry){
    const number=painter($("rateNumber")), pct=painter($("achievementValue").querySelector("small"));
    const delta=painter($("delta"),"right");
    const initialWidth=bounds("rateNumber").width;
    draws.push(ctx=>{
      number(ctx);
      const shift=ctx.measureText($("rateNumber").textContent).width-initialWidth;
      pct(ctx,"%",shift);
      delta(ctx);
    });
    noteRows.forEach(({value,row},i)=>{
      const hit=painter(value,"right"), r=rect(row);
      const y=r.bottom-parseFloat(getComputedStyle(row,"::after").bottom)-1;
      draws.push(ctx=>{
        hit(ctx);
        if(industry&&totals[i]){
          ctx.fillStyle="#c8cfc54b";
          ctx.fillRect(r.left,y,r.width*hits[i]/totals[i],1);
        }
      });
    });
    for(const node of gradeRows)draws.push(painter(node,"right"));
    layer("hitStrip");
  }
  function sleeveLayers(industry){
    draws.push(painter($("wingTime")),painter($("wingBpm"),"right"));
    const bar=bounds("wingProgress");
    draws.push(ctx=>{
      ctx.fillStyle=industry?"#ffe12c":"#c5acff";
      ctx.fillRect(bar.left,bar.top,bar.width*$("wingProgress").value,bar.height);
    });
    if(!industry)return;
    layer("deckMeter");
    const indicator=$("beatIndex");
    let count, lights;
    draws.push(ctx=>{
      if(count!==indicator.childElementCount){
        count=indicator.childElementCount;
        lights=Array.from(indicator.children,rect);
      }
      for(let i=0;i<lights.length;i++){
        const {left,right,top,bottom}=lights[i], slant=(bottom-top)*.364;
        ctx.fillStyle=i+1===+indicator.dataset.beat?"#ffe12c":"#676b68";
        ctx.beginPath();ctx.moveTo(left+slant,top);ctx.lineTo(right,top);
        ctx.lineTo(right-slant,bottom);ctx.lineTo(left,bottom);ctx.fill();
      }
    });
    const vinyl=$("wing").querySelector(".pressing");
    const r=rect(vinyl), edge=rect($("wing").querySelector(".wingCover")).right;
    const cx=(r.left+r.right)/2,cy=(r.top+r.bottom)/2, radius=r.width/2-1;
    draws.push(ctx=>{
      ctx.save();
      ctx.beginPath();ctx.rect(edge,r.top,r.width,r.height);ctx.clip();
      ctx.translate(cx,cy);ctx.rotate((time-chart.start+5)*Math.PI/8);
      ctx.beginPath();ctx.arc(0,0,radius,0,Math.PI*2);ctx.clip();
      ctx.drawImage(disc,-r.width/2,-r.height/2,r.width,r.height);
      ctx.restore();
    });
    return {x:r.left,y:r.top,width:r.width,height:r.height,scale:1};
  }
  function setupLayers(){
    const industry=panel.dataset.theme==="industry";
    const stage=bounds("stage"), d=config.height/1080;
    draws=[];
    // fieldScale reserves 12px horizontally and 8px vertically. Keep the
    // same radius as the wide player without rendering the unused margins.
    viewport={top:stage.top,width:stage.height+4,height:stage.height,pixelRatio:d,chartOnly:bare,
      timeline:{width:$("density").clientWidth,height:$("density").clientHeight}};
    output=document.createElement("canvas");
    output.width=config.height*16/9;output.height=config.height;
    if(bare){makeOverlay(backdrop);return {};}
    if(config.ui){
      draws.push(painter($("clock")));
      layer("density");
    }
    if(config.score)scoreLayers(industry);
    panel.classList.add("renderPlate");
    const clip=config.cover?sleeveLayers(industry):null;
    if(clip)panel.classList.add("renderDisc");
    return {plate:true,clip};
  }
  function makeOverlay(bg){
    overlay=document.createElement("canvas");
    overlay.width=output.width;overlay.height=output.height;
    const ctx=overlay.getContext("2d"), stage=bounds("stage"), radius=stage.height/2;
    const x=960,y=stage.y+radius;
    const d=config.height/1080;
    ctx.scale(d,d);
    ctx.drawImage(bg,0,0,1920,1080);
    const mask=ctx.createRadialGradient(x,y,radius*.96,x,y,radius);
    mask.addColorStop(0,"#000");mask.addColorStop(1,"transparent");
    ctx.globalCompositeOperation="destination-out";
    ctx.fillStyle=mask;ctx.fillRect(x-radius,y-radius,2*radius,2*radius);
    panel.classList.remove("renderPlate");
    panel.classList.add("renderOffscreen");
  }
  function decodeImage(data,type){
    const bytes=Uint8Array.fromBase64?Uint8Array.fromBase64(data):Uint8Array.from(atob(data),c=>c.charCodeAt(0));
    return createImageBitmap(new Blob([bytes],{type}));
  }
  async function installImage(data,layer){
    const picture=await decodeImage(data,"image/png");
    if(layer==="end"){
      endPlate=picture;
    }else if(layer==="disc"){
      disc=picture;panel.classList.remove("renderDisc");
    }else{
      if(picture.width!==output.width||picture.height!==output.height)throw Error("视频底图尺寸不匹配");
      makeOverlay(picture);picture.close();
    }
  }
  function composite(){
    const ctx=output.getContext("2d",{alpha:false}), d=config.height/1080;
    ctx.resetTransform();
    const x=Math.round((output.width-ring.width)/2),y=Math.round(viewport.top*d);
    ctx.fillStyle="black";ctx.fillRect(x,y,ring.width,ring.height);
    ctx.drawImage(ring,x,y);
    ctx.drawImage(overlay,0,0);
    ctx.scale(d,d);
    for(const draw of draws)draw(ctx);
  }
  function restore(){
    detachSheet();
    panel.classList.remove("renderPlate","renderDisc","renderOffscreen");
    disc?.close();
    for(const {encoder} of encoders)if(encoder.state==="configured")encoder.close();
    encoders=[];
    disc=viewport=output=overlay=draws=null;
  }

  // The results use the actual paused CSS animations. Where supported, paint
  // their DOM subtree directly. The field behind it is now a still image.
  let sheetCanvas, endPlate, settled, resultFrame;
  function detachSheet(){
    if(sheetCanvas){
      const sheet=$("trackResults");
      sheetCanvas.replaceWith(sheet);
      sheet.removeAttribute("drawable");
      sheet.style.width=sheet.style.height="";
      sheetCanvas=null;
    }
    endPlate?.close();
    endPlate=null;
    resultFrame?.close();
    resultFrame=null;
  }
  async function prepareResults(){
    const canvas=document.createElement("canvas"), ctx=canvas.getContext("2d");
    const sheet=$("trackResults");
    // Mount before Results.show(). Moving a playing CSS animation between
    // containers can restart it at wall-clock speed in some Chromium builds.
    if(canvas.requestPaint&&ctx.drawElementImage&&canvas.moveBefore){
      const {width,height}=rect(sheet.parentElement), d=config.height/1080;
      canvas.width=Math.round(width*d);canvas.height=Math.round(height*d);
      canvas.style.cssText="width:100%;height:100%;position:absolute;inset:0";
      canvas.setAttribute("content","drawable");
      canvas.setAttribute("layoutsubtree","");
      sheet.style.width=width+"px";sheet.style.height=height+"px";
      sheet.setAttribute("drawable","");
      sheet.before(canvas);canvas.moveBefore(sheet,null);
      sheetCanvas=canvas;
    }
    await frame(drainFrame);
    if(sheetCanvas){
      try{
        // Check the API before capturing the final background. Older browsers
        // may expose the method without supporting this type of element.
        await paintSheet();
        ctx.clearRect(0,0,canvas.width,canvas.height);
      }catch{detachSheet();}
    }
    // The record can keep turning indefinitely on screen. Keep sampling it
    // through the last requested frame, with a finite bound for the host.
    const end=Math.max(0,...resultAnimations.map(a=>a.effect.getComputedTiming().endTime));
    settled=drainFrame+Math.ceil(Math.min(end/1000,resultSeconds)*config.fps);
    return {native:!!sheetCanvas,settled};
  }
  function paintSheet(){
    const sheet=$("trackResults"), c=sheetCanvas;
    const ctx=c.getContext("2d");
    return new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>{c.onpaint=null;reject(Error("结算绘制超时"));},3000);
      c.onpaint=()=>{
        clearTimeout(timer);c.onpaint=null;
        try{
          ctx.clearRect(0,0,c.width,c.height);
          ctx.drawElementImage(sheet,0,0);
          // GPU canvases nested in a drawable element are not always included
          // in its paint record. Overlay the exact timing plot at its reveal.
          const plot=$("runPlot");
          if(plot.offsetWidth){
            const r=rect(plot), parent=rect(sheet), d=config.height/1080;
            const shutter=resultAnimations.find(a=>a.effect.target===plot);
            const reveal=shutter?.effect.getComputedTiming().progress??1;
            ctx.save();ctx.scale(d,d);ctx.translate(r.x-parent.x,r.y-parent.y);
            ctx.beginPath();ctx.rect(0,0,r.width*reveal,r.height);ctx.clip();
            ctx.drawImage(plot,0,0,r.width,r.height);ctx.restore();
          }
          resolve();
        }catch(err){reject(err);}
      };
      c.requestPaint();
    });
  }
  async function resultSurface(i){
    if(i<=settled){
      seek(resultAnimations,(i-drainFrame)*1000/config.fps);
      await paintSheet();
      const ctx=output.getContext("2d");
      ctx.resetTransform();
      ctx.drawImage(endPlate,0,0);
      ctx.drawImage(sheetCanvas,0,Math.round(viewport.top*config.height/1080));
    }
    return output;
  }

  const frameTime=i=>i>=drainFrame?chart.duration:Math.min(until,from+i/config.fps);
  async function frame(i,direct=false,packet){
    const showing=i>=drainFrame;
    if(i<=drainFrame){
      if(showing)panel.classList.remove("renderOffscreen");
      time=frameTime(i);
      if(packet)accept(packet,true);
      else await tick(time);
      refresh=true;
      if(direct&&!showing){
        redraw(spectrum(),true,viewport);
        composite();
      }else{
        redraw(spectrum(),bare);
        if(bare)compose();
        seek(sceneAnimations,(time-chart.start+5)*1000);
      }
    }
    if(showing){
      if(i===drainFrame){
        state="end";update();Results.show();
        await document.fonts.ready;
        resultAnimations=animations($("trackResults"));
      }
      seek(resultAnimations,(i-drainFrame)*1000/config.fps);
    }else if(bare&&!direct){
      // A clean chart has no HTML overlays. Skip an expensive compositor readback.
      return ring.toDataURL("image/jpeg",.95).split(",")[1];
    }
    return null;
  }

  // Ship compressed H.264 batches instead of reading an entire canvas back over
  // the browser connection per frame. Never accept dropped or reordered frames.
  let encoders=[], pendingVideo, encoded, failure, count, group, videoColor;
  function createEncoder(settings){
    // Each encoder starts its groups with a keyframe. Emit only a contiguous prefix.
    // Frame timestamps identify the destination, never the callback order.
    const expected=[];
    const encoder=new VideoEncoder({
      output:(chunk,meta)=>{
        // Annex B doesn't always signal the actual YUV range (notably on D3D).
        // WebCodecs returns it separately, including any RGB-to-YUV conversion.
        const color=meta?.decoderConfig?.colorSpace;
        if(color){
          if(videoColor&&(videoColor.fullRange!==color.fullRange||videoColor.matrix!==color.matrix)){
            failure=Error("视频编码颜色范围不一致");return;
          }
          videoColor=color;
        }
        const i=expected.shift();
        if(chunk.timestamp!==stampFor(i)||i%group===0&&chunk.type!=="key"){
          failure=Error("编码顺序异常");return;
        }
        const bytes=new Uint8Array(chunk.byteLength);
        chunk.copyTo(bytes);
        pendingVideo.set(i,bytes);
        while(pendingVideo.has(count)){
          encoded.push(pendingVideo.get(count));
          pendingVideo.delete(count++);
        }
      },
      error:err=>{failure=err;}
    });
    encoder.configure(settings);
    return {encoder,expected};
  }
  const stampFor=i=>Math.round(i*1e6/config.fps);
  async function accelerate(parallel=true){
    if(!window.VideoEncoder||!window.VideoFrame)return false;
    const {height,fps}=config;
    const level=height===1080?(fps<=60?"2a":"33"):height===1440?(fps<=60?"33":"34"):(fps<=60?"34":"3d");
    const fast4K=parallel&&height===2160&&fps>=90&&drainFrame>=96;
    const settings={codec:"avc1.6400"+level,width:height*16/9,height,framerate:fps,
      bitrate:Math.round(14e6*(height/1080)**1.7*(fps/60)**.55),
      latencyMode:"quality",avc:{format:"annexb"}};
    // Some drivers expose 4K H.264 only at a nominal 30 Hz. Offline encoding
    // still supplies every source frame, with its original timestamp and budget
    // per picture. The muxer writes the actual rate into both SPS and MP4.
    for(const hz of fps>30?[fps,30]:[fps]){
      const hw={...settings,hardwareAcceleration:"prefer-hardware",framerate:hz,
        bitrate:Math.round(settings.bitrate*hz/fps)};
      // At 4K90/120, Main plus longer groups saves encoder work and
      // spends less of the same bit budget repeating the static side panels.
      if(fast4K){
        const main={...hw,codec:"avc1.4d00"+level};
        if((await VideoEncoder.isConfigSupported(main)).supported){
          Object.assign(settings,main);break;
        }
      }
      if((await VideoEncoder.isConfigSupported(hw)).supported){
        Object.assign(settings,hw);break;
      }
    }
    if(!(await VideoEncoder.isConfigSupported(settings)).supported)return false;
    encoded=[];count=0;failure=null;videoColor=null;pendingVideo=new Map();
    const hardware=settings.hardwareAcceleration==="prefer-hardware";
    // A single 4K hardware stream can be limited by submission latency even
    // while the encoder is idle. Feed independent keyframe groups in parallel.
    // Keep the memory window fixed regardless of track duration.
    const lanes=parallel&&hardware&&height>1080&&fps>=60&&drainFrame>=96?2:1;
    group=lanes>1?(fast4K?32:16):2*fps;
    for(let k=0;k<lanes;k++)encoders.push(createEncoder(settings));
    return {...setupLayers(),hardware,lanes};
  }
  async function encode(start,stop,final,image){
    let packets;
    if(start<drainFrame&&plan.times.length<chart.notes.length){
      const times=Array.from({length:stop-start},(_,j)=>
        Math.min(chart.judgeEnd,Math.max(chart.judgeStart,frameTime(start+j))));
      packets=await send({op:"renderTicks",times});
    }
    for(let i=start;i<stop;i++){
      if(failure)throw failure;
      const {encoder,expected}=encoders[Math.floor(i/group)%encoders.length];
      const limit=encoders.length===1?6:Math.min(22,group);
      // A queued dequeue event may belong to the previous batch.
      if(encoder.encodeQueueSize>limit){
        await new Promise((resolve,reject)=>{
          const timer=setTimeout(()=>reject(Error("编码响应超时")),5000);
          encoder.ondequeue=()=>{
            if(encoder.encodeQueueSize>limit)return;
            encoder.ondequeue=null;clearTimeout(timer);resolve();
          };
        });
        if(failure)throw failure;
      }
      let surface=output;
      if(image){
        resultFrame?.close();
        resultFrame=await decodeImage(image,"image/jpeg");
        surface=resultFrame;
      }else if(i>=drainFrame)surface=sheetCanvas?await resultSurface(i):resultFrame;
      else await frame(i,true,packets?.[i-start]);
      if(surface.height!==config.height||surface.width!==config.height*16/9)throw Error("视频尺寸不匹配");
      const picture=new VideoFrame(surface,{timestamp:stampFor(i),duration:stampFor(i+1)-stampFor(i)});
      expected.push(i);
      try{encoder.encode(picture,{keyFrame:i%group===0||i===drainFrame});}
      finally{picture.close();}
    }
    if(final){
      // A continuously moving sheet never reaches a still frame. Commit the
      // last GPU draw before flush, or a shared texture can stay one frame
      // behind on Windows. Only synchronize once per export.
      if(sheetCanvas)output.getContext("2d").getImageData(0,0,1,1);
      // Some drivers never resolve flush for a clip shorter than their
      // startup queue. Allow the desktop exporter to retry in that case.
      let timer;
      try{
        await Promise.race([
          Promise.all(encoders.map(({encoder})=>encoder.flush())),
          new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error("编码完成超时")),10000);})
        ]);
      }finally{clearTimeout(timer);}
      for(const {encoder} of encoders)encoder.close();
      if(count!==stop||pendingVideo.size)throw Error("帧数不完整");
    }
    if(failure)throw failure;
    const batch=new Uint8Array(encoded.reduce((n,buf)=>n+buf.length,0));
    let offset=0;
    for(const buf of encoded){batch.set(buf,offset);offset+=buf.length;}
    encoded.length=0;
    return transfer(batch);
  }
  window.OrbitRender={prepare,mix,pcm,releaseAudio:()=>{audio=null;},frame,accelerate,installImage,prepareResults,restore,encode,colorSpace:()=>videoColor};
}
