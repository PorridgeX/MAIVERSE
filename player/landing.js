"use strict";
const Landing=(()=>{
  const visible=()=>!document.getElementById("landing").hidden;
  let home, page=0, inHistory=false;
  function displayCards(history, number=0){
    OrbitUI.label(null);
    inHistory=history;
    const recent=home.recent||[],pages=Math.ceil(recent.length/3);
    page=Math.min(Math.max(0,pages-1),Math.max(0,number));
    $("recentTab").setAttribute("aria-pressed",String(history));
    $("discoverTab").setAttribute("aria-pressed",String(!history));
    $("recentCount").textContent=recent.length;
    $("recentNav").hidden=!history||pages<2;
    $("recentPage").textContent=(page+1)+" / "+pages;
    $("olderBack").disabled=page===0;
    $("olderNext").disabled=page>=pages-1;
    $("shuffle").hidden=history||home.count<=3;
    $("quickSongs").replaceChildren();
    if(history&&!recent.length){
      const empty=document.createElement("p");
      empty.className="recentEmpty";
      empty.textContent="还没有打开过谱面。进入曲库选一首，下次就能从这里打开。";
      $("quickSongs").append(empty);
    }
    const items=history?recent.slice(page*3,page*3+3):home.cards;
    for(const item of items){
      const card=document.createElement("button");
      card.song=item;
      card.className="quickSong";
      const cover=document.createElement("span");
      cover.className="quickArt";
      cover.textContent="♫";
      if(item.cover){
        const img=new Image();img.alt="";img.src="home-cover/"+item.id;
        img.onerror=()=>img.remove();cover.append(img);
        card.style.setProperty("--art","url("+img.src+")");
      }
      const meta=document.createElement("span");
      meta.className="quickMeta";
      const title=document.createElement("strong"),artist=document.createElement("span");
      title.textContent=item.title;artist.textContent=item.artist||"—";
      const level=document.createElement("small");
      level.textContent=(levels[item.level]||item.level)+"  "+levelText(item.rating);
      level.dataset.tier=item.level;
      if(history&&item===recent[0]){
        const recentLabel=document.createElement("span");
        recentLabel.textContent="上次打开";recentLabel.className="recentTag";
        level.append(recentLabel);
      }
      meta.append(title,artist,level);
      const code=document.createElement("span");
      code.className="quickIndex industrial";
      code.setAttribute("aria-hidden","true");
      code.textContent=String(page*3+1+$("quickSongs").childElementCount).padStart(2,"0");
      card.append(cover,meta,code);
      card.title=[item.title,item.artist,level.firstChild.textContent].filter(Boolean).join(" · ");
      card.onclick=async()=>{
        try{
          if(item.external!==undefined)await selectSong(card,"recent",{key:item.external});
          else await selectSong(card,"song",{id:item.id,level:item.level});
        }catch(err){tip("谱面打开失败，请检查文件或刷新曲库。");}
      };
      $("quickSongs").append(card);
    }
  }
  function updateCards(data){
    home=data;
    $("localCount").textContent=data.count?data.count.toLocaleString()+" 首":"内置练习谱";
    displayCards(inHistory,page);
  }
  function show(data,history=!!data.recent?.length){
    const entering=!visible();
    document.title="MAIVERSE";
    page=0;inHistory=history;
    updateCards(data);
    if(!$("solarArt").firstChild)drawOrbit();
    if(!$("instrument").firstChild)drawDial();
    $("landing").hidden=false;
    panel.classList.add("atStart");
    panel.removeAttribute("data-starting");
    $("beatCount").hidden=true;
    if(entering)$("landing").scrollTop=0;
    OrbitUI.home(true);
  }
  function hide(){
    panel.classList.remove("atStart");
    panel.removeAttribute("data-starting");
    $("landing").hidden=true;
    OrbitUI.home(false);
    $("beatCount").hidden=false;
    refresh=true;
  }
  function bind(){
    for(const [id,originId] of [["startSettings","settings"],["startExpand","expand"],["startImport","open"]]){
      $(id).prepend($(originId).querySelector("svg").cloneNode(true));
      $(id).title=$(originId).title;
      action(id,()=>$(originId).click());
    }
    action("startLibrary",songPicker.open);
    action("recentTab",()=>displayCards(true));
    action("discoverTab",()=>displayCards(false));
    action("olderBack",()=>displayCards(true,page-1));
    action("olderNext",()=>displayCards(true,page+1));
    action("shuffle",async()=>{
      $("shuffle").disabled=true;
      try{show(await send({op:"landing"}),false);}
      finally{$("shuffle").disabled=false;}
    });
    action("toStart",async()=>{
      entryMotion.stop();
      await pause();
      Results.hide();
      show(await send({op:"landing"}));
    });
  }

  const repeat=(n,f)=>Array.from({length:n},(_,i)=>f(i)).join("");
  // One decorative phrase on the face of the record. The button centres,
  // judgement dots and note heads share the same origin and 45 degree pitch.
  function dialChart(){
    const arrows=repeat(15,i=>
      `<path transform="rotate(${(i+1)*135/16}) translate(0 -182)" d="M-12-18.5H-1L10 0-1 18.5H-12L-1 0Z"/>`);
    const pins=repeat(8,i=>`<g class="dialPin" transform="rotate(${i*45+22.5})">
      <path d="M0-203v63" stroke="#fff" opacity=".15" stroke-dasharray="1 5"/>
      <circle cy="-182" r="5.5" fill="#f8f8f4"/>
    </g>`);
    const strike=(lane,beat)=>`<g transform="rotate(${lane*45-22.5})" data-beat="${beat}">
      <g transform="translate(0 -182)"><g class="dialHit">
        <circle r="24" stroke="#fff9c4" stroke-width="2.4"/>
        <circle r="32" stroke="#ffe12c" pathLength="120" stroke-width="4" stroke-dasharray="1 9"/>
      </g></g>
      <g class="dialLight">
        <path d="M-76-238A250 250 0 0 1 76-238L69-213A224 224 0 0 0-69-213Z" fill="#ffef84" opacity=".45"/>
        <path d="M-57-212A220 220 0 0 1 57-212" stroke="#fffbd8" stroke-width="5"/>
      </g>
    </g>`;
    return `<g class="dialFX dialChart" stroke-linejoin="miter">
      <defs>
        <g id="dialArrows">${arrows}</g>
        <clipPath id="dialTrail"><path class="dialGate" d="M0-210H210V210H0Z"/></clipPath>
        <path id="dialStar" d="M0-26 7-9 25-8 11 4 15 21 0 12-15 21-11 4-25-8-7-9Z"/>
        <path id="dialHold" d="M0-195 15-186V-153L0-144-15-153V-186Z"/>
        <g id="dialTap">
          <circle r="17" fill="#181a1b" stroke="#101212" stroke-width="16"/>
          <circle r="17" stroke="#fff" stroke-width="10"/>
          <circle r="17" stroke="#ffe12c" stroke-width="6"/>
          <circle r="17" stroke="#ffba17" stroke-width="6" stroke-dasharray="13.35" transform="rotate(22.5)"/>
          <circle r="3" fill="#ffe12c"/>
        </g>
      </defs>
      <use href="#dialArrows" transform="rotate(-22.5)" stroke="#fff" opacity=".1"/>
      <circle r="182" stroke="#d8dad5" stroke-width="2.3"/>
      ${pins}
      <g transform="rotate(-22.5)">
        <use href="#dialArrows" class="dialRail" clip-path="url(#dialTrail)" stroke="#111414" stroke-width="3" paint-order="stroke"/>
        <g class="dialGuide">
          <g transform="translate(0 -182)">
            <g class="dialStarFace">
              <use href="#dialStar" fill="#151819" stroke="#111313" stroke-width="14"/>
              <use href="#dialStar" stroke="#fffcf1" stroke-width="9"/>
              <use href="#dialStar" class="dialStarEdge" stroke-width="5"/>
            </g>
          </g>
        </g>
      </g>
      <g transform="rotate(-67.5)"><g class="dialHoldBody">
        <use href="#dialHold" fill="#161819" stroke="#101212" stroke-width="14"/>
        <use href="#dialHold" stroke="#fff" stroke-width="9"/>
        <use href="#dialHold" class="dialHoldEdge" stroke-width="5"/>
        <circle cy="-182" r="3" fill="#fff"/>
      </g></g>
      <g class="dialEach">
        <g transform="rotate(157.5)">
          <path d="M0-168A168 168 0 0 1 168 0" stroke="#ffe12c" stroke-width="2.4"/>
          <use href="#dialTap" y="-168"/>
          <use href="#dialTap" x="168"/>
        </g>
      </g>
      ${strike(8,4)}${strike(1,6)}${strike(2,8)}${strike(3,10)}
      <g class="dialHalf">${strike(4,5)}${strike(6,5)}${strike(7,2)}</g>
    </g>`;
  }

  // Eight keys share a single 45-degree module. The drawing stays local,
  // with fixed labels and paths only, independent of the selected songs.
  function drawDial(){
    const tickRing=(r,n,step)=>repeat(n,i=>
      `<path transform="rotate(${i*360/n})" d="M0 -${r}v${i%step?4:10}" stroke-width="${i%step?1:2}"/>`);
    const key=repeat(8,i=>{
      const yellow=i===1||i===5;
      return `<g transform="rotate(${i*45+22.5})">
        <path d="M-96-239A258 258 0 0 1 96-239L80-203 72-200A213 213 0 0 0-72-200L-80-203Z" fill="${yellow?'#ffe12c':'#232526'}" stroke="#151719" stroke-width="2"/>
        <path d="M-87-235Q0-268 87-235" stroke="${yellow?'#111':'#f2f3ec'}" opacity=".55"/>
        <path d="M-16-231h32m-26 4h20" stroke="${yellow?'#292b2d':'#d8d9d3'}" stroke-width="2"/>
        <circle cx="-70" cy="-224" r="3.6" fill="#0e1011" stroke="#656867"/>
        <circle cx="70" cy="-224" r="3.6" fill="#0e1011" stroke="#656867"/>
        <text y="-268" font-size="10" font-weight="700" fill="#232525" letter-spacing="2">0${i+1}</text>
      </g>`;
    });
    const peaks=repeat(144,i=>{
      const h=4+Math.pow(Math.sin(i*.53)+Math.cos(i*.14),2)*5.2+Math.abs(Math.sin(i*13))*8;
      return `<path transform="rotate(${i*2.5})" d="M0-142v-${h.toFixed(1)}"/>`;
    });
    const marks=repeat(4,i=>`<g transform="rotate(${i*90})"><path d="M0-314v27M-5-303H5" stroke="#181a1b"/><path d="M-6-293H6L0-282Z" fill="#181a1b"/></g>`);
    $("instrument").innerHTML=`<svg viewBox="-420 -333 840 666" xmlns="http://www.w3.org/2000/svg" fill="none" text-anchor="middle">
      <defs>
       <pattern id="dialHatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(35)"><path d="M1 0v5" stroke="#242622"/></pattern>
       <clipPath id="labelMask"><circle r="86"/></clipPath>
       <path id="dialArc" d="M-107 0a107 107 0 1 1 214 0a107 107 0 1 1-214 0"/>
      </defs>
      <g stroke="#242627" opacity=".54">
       <circle r="309" stroke-dasharray="1 7" stroke-width="2"/>
       <circle r="286"/><path d="M-420 0H420M0-330V330" stroke-dasharray="2 6"/>
       <path d="M-297-297 297 297M-297 297 297-297" opacity=".35"/>
       <ellipse rx="451" ry="127" transform="rotate(-32)"/>
       <path d="M-248-129h-52l-34-34h-76M227 171h48l35 35h98"/>
      </g>
      <g fill="#1b1d1c"><circle cx="-251" cy="-129" r="4"/><circle cx="227" cy="171" r="4"/>
       <path d="M-410-163v-7h42v7M370 206v-7h38v7"/>
       <circle cx="-370" cy="237" r="6"/><circle cx="371" cy="-234" r="6"/>
      </g>
      <g transform="rotate(-32)" class="orbitRail">
       <ellipse rx="451" ry="127" pathLength="1000" stroke="#161818" stroke-width="3" stroke-dasharray="50 450"/>
       <ellipse rx="451" ry="127" pathLength="1000" stroke="#161818" stroke-linecap="round" stroke-width="10" stroke-dasharray=".1 499.9" stroke-dashoffset="-50"/>
      </g>
      <g class="dialFX">
       <circle r="296" stroke="#242628" stroke-width="7" pathLength="360" stroke-dasharray=".23 1.77"/>
       <circle r="296" stroke="#242628" stroke-width="12" pathLength="360" stroke-dasharray=".6 29.4"/>
       <g class="dialSweep">
        <circle r="304" stroke="#171b1a" pathLength="360" stroke-width="3" stroke-dasharray="18 2 2 2 1 155"/>
        <path fill="#171b1b" d="M-6-302H6L0-291ZM-6 302H6L0 291Z"/>
       </g>
       <circle r="268" stroke="#252829" stroke-width="2" pathLength="360" stroke-dasharray="3 42"/>
      </g>
      <circle r="259" transform="translate(13 14)" fill="url(#dialHatch)" opacity=".46"/>
      <circle r="260" fill="#c1c4bf" stroke="#181a1a" stroke-width="3"/>
      <circle r="210" fill="#141516" stroke="#080a0a" stroke-width="2"/>
      <circle r="209" stroke="#ffe12c" opacity=".75" stroke-width="1.8" stroke-dasharray="1 7.2"/>
      <circle r="175" stroke="#ffffff" opacity=".14" stroke-width="10" stroke-dasharray=".7 2.4"/>
      <circle r="203" fill="none" stroke="#868984"/>
      <g stroke="#f1f1e8" opacity=".8">${tickRing(199,160,5)}</g>
      <circle r="182" stroke="#686b68"/><circle r="137" stroke="#666865"/>
      <g class="dialFX">
       <g stroke="#979c99" opacity=".27" stroke-width=".67">${repeat(13,i=>`<circle r="${141+3*i}"/>`)}</g>
       <g class="vinylLight">
        <path fill="#ffffff17" d="M-188-71A201 201 0 0 1-105-171L-50-82A96 96 0 0 0-90-34Z"/>
        <path fill="#ffffff12" d="M188 71A201 201 0 0 1 105 171L50 82A96 96 0 0 0 90 34Z"/>
        <path fill="#ffffff14" d="M-175-98A201 201 0 0 1-155-128L-74-61A96 96 0 0 0-84-47Z"/>
       </g>
       <circle r="133" stroke="#ffe12c" pathLength="360" stroke-width="1.8" stroke-dasharray=".5 2.5"/>
      </g>
      <g class="dialWave" stroke="#eee" stroke-width="3.1">${peaks}</g>
      <g class="dialKeys">${key}${dialChart()}</g>
      <g stroke="#181a1a">${marks}</g>
      <g class="dialAccent"><circle r="125" fill="none" stroke="#ffe12c" stroke-width="5" stroke-dasharray="201 4 91 4 13 78" transform="rotate(-22)"/></g>
      <g font-size="11" fill="#e8e9e5" font-weight="bold" letter-spacing="2.4">
       <text><textPath href="#dialArc" startOffset="25%">MAIVERSE</textPath></text>
       <text><textPath href="#dialArc" startOffset="75%">RHYTHM PLAYER</textPath></text>
      </g>
      <circle r="93" stroke="#727471"/><circle r="86" fill="#ffe12c"/>
      <g transform="rotate(-32)" stroke="#191b1b">
       <ellipse rx="70" ry="21" stroke-width="5"/><circle r="46" stroke-width="6"/><circle r="11" fill="#191b1b"/>
       <circle cx="65" cy="-8" r="6" fill="#191b1b"/>
      </g>
      <g clip-path="url(#labelMask)" class="dialLabel">
       <image id="labelImage" x="-86" y="-86" width="172" height="172" preserveAspectRatio="xMidYMid slice"/>
       <circle r="84" stroke="#ffe12c" stroke-width="4"/>
       <circle r="9" stroke="#141516" stroke-width="3" fill="#ffe12c"/>
      </g>
      <path d="M-178-219A282 282 0 0 0-281-20M281 20A282 282 0 0 1 178 219" stroke="#191b1c" stroke-width="4"/>
      <g stroke="#1b1d1e" stroke-width="2"><path d="M-343-250h18m-9-9v18M316 250h18m-9-9v18M-344 0h16m-8-8v16M328 0h16m-8-8v16"/></g>
    </svg>`;
    $("instrument").querySelectorAll("[data-beat]").forEach(el=>el.style.setProperty("--strike",el.dataset.beat));
    $("instrument").querySelectorAll(".dialWave path").forEach((el,i)=>el.style.setProperty("--index",i));
  }

  // Decorative record and eight timing markers. Only fixed numeric geometry
  // enters this SVG. Chart and artist strings are always rendered as text.
  function drawOrbit(){
    const ticks=repeat(160,i=>`<path transform="rotate(${i*2.25})" d="M0 -264v${i%5?4:10}" opacity="${i%5?.23:.72}"/>`);
    const grooves=repeat(54,i=>`<circle r="${99+2.62*i}" opacity="${i%9===0?.27:.095}"/>`);
    const markers=repeat(8,i=>`<g transform="rotate(${i*45+22.5})">
      <path d="M-81 -262Q0 -287 81 -262" stroke="url(#edge)" stroke-width="3" opacity=".8"/>
      <circle cy="-247" r="6" fill="#fbfbff" filter="url(#shine)"/></g>`);
    const bars=repeat(112,i=>{
      const h=3+Math.pow(Math.sin(i*.31)+Math.cos(i*.137),2)*5+Math.abs(Math.sin(i*15))*6;
      return `<path d="M0 -190v-${h}" transform="rotate(${i*360/112})"/>`;
    });
    const stars=repeat(134,i=>`<circle cx="${Math.sin(i*473)*472}" cy="${Math.cos(i*273)*376}" r="${.35+i%4*.29}" fill="white" opacity="${.12+i%9*.065}"/>`);
    $("solarArt").innerHTML=`<svg viewBox="-475 -380 950 760" xmlns="http://www.w3.org/2000/svg">
     <defs>
      <linearGradient id="edge" x1="0" y1=".15" x2=".9" y2=".9">
       <stop stop-color="#fffaff"/><stop offset=".32" stop-color="#b896ff"/><stop offset=".65" stop-color="#8762ff"/><stop offset="1" stop-color="#79efec"/>
      </linearGradient>
      <linearGradient id="flare" x1="0" y1="0" x2=".92" y2=".7">
       <stop stop-color="#4a3685" stop-opacity=".1"/><stop offset=".4" stop-color="#b598fc"/><stop offset=".7" stop-color="#fcfcff"/><stop offset="1" stop-color="#71f5ff"/>
      </linearGradient>
      <radialGradient id="disc" cx=".43" cy=".38" r=".66">
       <stop stop-color="#272154"/><stop offset=".56" stop-color="#151432"/><stop offset=".8" stop-color="#282051"/><stop offset="1" stop-color="#0c0d21"/>
      </radialGradient>
      <linearGradient id="light" x1="0" y1=".18" x2="1" y2=".82">
       <stop stop-color="#a3ccff" stop-opacity=".04"/><stop offset=".14" stop-color="#c6a8ff" stop-opacity=".36"/>
       <stop offset=".28" stop-color="#a782ff" stop-opacity="0"/><stop offset=".69" stop-color="#845ecd" stop-opacity="0"/>
       <stop offset=".87" stop-color="#5ba1ed" stop-opacity=".25"/><stop offset="1" stop-color="#a0eeff" stop-opacity=".04"/>
      </linearGradient>
      <filter id="shine" x="-200%" y="-200%" width="500%" height="500%"><feGaussianBlur stdDeviation="6" result="g"/><feMerge><feMergeNode in="g"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
      <path id="spark" d="M0 -17Q1 -1 14 0Q1 1 0 17Q-1 1 -14 0Q-1 -1 0 -17"/>
     </defs>
     ${stars}
     <g fill="none" stroke="#aca2ff">
      <circle r="341" opacity=".11"/><circle r="311" opacity=".27" stroke-dasharray="1 8" stroke-width="2"/>
      <ellipse rx="449" ry="122" transform="rotate(-24)" stroke="url(#edge)" opacity=".6"/>
      <ellipse rx="464" ry="141" transform="rotate(-24)" opacity=".24"/>
      <circle r="279" fill="url(#disc)" stroke="url(#edge)" stroke-width="2"/>
      <circle r="276" fill="url(#light)" stroke="none"/>
      ${grooves}
      <circle r="247" stroke="url(#edge)" stroke-width="1.6"/>
      <g class="recordTicks">${ticks}${markers}</g>
      <g class="recordWave" stroke-width="2.6" opacity=".65">${bars}</g>
      <circle r="161" opacity=".36" stroke-dasharray="2 5"/>
      <circle r="112" opacity=".38"/><circle r="91" fill="url(#edge)" stroke="#c8c2ff"/>
      <circle r="79" fill="url(#disc)" stroke="#f2ebff" stroke-width="2"/>
      <ellipse rx="449" ry="122" transform="rotate(-24)" stroke="url(#flare)" stroke-width="3" stroke-dasharray="974 1000" filter="url(#shine)"/>
      
      <circle cx="-393" cy="206" r="7" fill="#d2bdff" stroke="none" filter="url(#shine)"/>
     </g>
     <g fill="url(#edge)" filter="url(#shine)">
      <use href="#spark" transform="rotate(13) scale(3.4)"/>
      <use href="#spark" transform="translate(-250 -190) scale(.9)"/>
      <use href="#spark" transform="translate(290 -154) scale(1.36)"/>
      <use href="#spark" transform="translate(-126 289) scale(.65)"/>
     </g>
    </svg>`;
  }
  return {show,hide,bind,visible,updateCards};
})();
