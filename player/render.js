// Adapted from OrbitChart ui/render.js @ be39fdcce3e72888ae7a94fcf34ece2ca09b30b2.
// Optional image skin draws in the same coordinates as the original vector mode.
"use strict";
const View = (() => {
  const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
  function canvasContext(canvas, fixedSize) {
    const w = fixedSize ? fixedSize.width : canvas.clientWidth,
      h = fixedSize ? fixedSize.height : canvas.clientHeight,
      d = fixedSize ? fixedSize.pixelRatio || 1 : window.devicePixelRatio || 1;
    if (
      canvas.width !== Math.round(w * d) ||
      canvas.height !== Math.round(h * d)
    ) {
      canvas.width = Math.round(w * d);
      canvas.height = Math.round(h * d);
    }
    const c = canvas.getContext("2d");
    c.setTransform(d, 0, 0, d, 0, 0);
    c.clearRect(0, 0, w, h);
    return { c, w, h };
  }
  function circle(c, x, y, r, color, width, fill = false) {
    c.beginPath();
    c.arc(x, y, r, 0, Math.PI * 2);
    if (fill) {
      c.fillStyle = color;
      c.fill();
    } else {
      c.strokeStyle = color;
      c.lineWidth = width;
      c.stroke();
    }
  }
  function point(key, r) {
    const a = ((key * 45 - 112.5) * Math.PI) / 180;
    return [Math.cos(a) * r, Math.sin(a) * r];
  }
  const palettes = {
    tap: ["#ed3888", "#b42167", "#e98db5"],
    each: ["#ecae09", "#c37a0d", "#e9cf77"],
    slide: ["#08edf9", "#12869e", "#acf3fc"],
    br: ["#f47718", "#c43c14", "#eeca56"],
  };
  const slideRails = {
    each: ["#ffdd22", "#ad6c0c", "#f5e099"],
    br: ["#ffa745", "#c56623", "#f4bd78", "#e47a25"],
  };
  const faceColors = {
    tap: ["#ff3798", "#df207b", "#ffb9e0"],
    each: ["#ffcf12", "#ee920a", "#fff29c"],
    br: ["#ff9417", "#ed4812", "#ffe47a"],
  };
  const fanColors = { normal: "#00e6f580", each: "#f7da0880", br: "#ed892b88" };
  const fanBars = [0.10, 0.17, 0.24, 0.31, 0.39, 0.48, 0.57, 0.66, 0.75, 0.85, 0.95];
  const ink = "#231d32";
  function palette(n) {
    return palettes[
      n.br
        ? "br"
        : n.each
          ? "each"
          : n.kind === "slide" || n.kind.startsWith("touch")
            ? "slide"
            : "tap"
    ];
  }
  function stroke(c, color, width) {
    c.strokeStyle = color;
    c.lineWidth = width;
    c.stroke();
  }
  const starVertices = Array.from({length: 10}, (_, k) => {
    const angle = (k / 5 - 0.5) * Math.PI, radius = k % 2 ? 0.455 : 1;
    return [radius * Math.cos(angle), radius * Math.sin(angle)];
  });
  function starContour(c, r) {
    for (let k = 0; k < starVertices.length; k++) {
      const [x, y] = starVertices[k];
      if (k === 0) c.moveTo(r * x, r * y);
      else c.lineTo(r * x, r * y);
    }
    c.closePath();
  }
  function band(c, contour, outer, inner, fill) {
    c.beginPath();
    contour(c, outer);
    contour(c, inner);
    c.fillStyle = fill;
    c.fill("evenodd");
  }
  // Match the inset edge of the classic sprites when drawing without a skin.
  function exInnerShadow(c, contour, hole) {
    for (const [scale, opacity] of [[.79,.10],[.85,.18],[.90,.28],[.95,.37]]) {
      band(c, contour, hole, hole * scale, `rgba(0,0,0,${opacity})`);
    }
  }
  // A translucent sleeve follows the silhouette, including both ends of a Hold.
  // Geometry here scales in playfield units even on a high-DPI export canvas.
  function exShell(c, contour, radius, colors) {
    for (const [outer, inner, tint] of [
      [1.29, 1.20, colors[0] + "1e"],
      [1.20, 1.12, colors[0] + "54"],
      [1.12, 1.048, colors[0] + "ae"],
      [1.048, 0.995, colors[2]],
    ]) band(c, contour, radius * outer, radius * inner, tint);
  }
  function gloss(c, r, colors, alongHold = false) {
    // Across the short axis, a long Hold keeps both rails lit at any length.
    const g = alongHold ? c.createLinearGradient(0, -r, 0, r)
                        : c.createLinearGradient(-r, -r, r * 0.65, r);
    for (const [p, v] of [
      [0, colors[2]],
      [0.19, colors[0]],
      [0.45, colors[1]],
      [0.52, colors[2]],
      [0.7, colors[0]],
      [1, colors[1]],
    ])
      g.addColorStop(p, v);
    return g;
  }
  function reflection(c, x, y, centerX = 0) {
    const g = c.createLinearGradient(centerX - x, -y, centerX + x, y);
    g.addColorStop(0, "#fff5ef63");
    g.addColorStop(0.16, "#fff8f5bb");
    g.addColorStop(0.29, "#fff3f456");
    g.addColorStop(0.39, "#fff4ee0a");
    g.addColorStop(0.57, "#fff4ee00");
    g.addColorStop(0.79, "#fff4ee00");
    g.addColorStop(0.90, "#fff5ef55");
    g.addColorStop(1, "#fff5ef12");
    return g;
  }
  function star(c, x, y, r, colors, rotation, isBreak) {
    c.save();
    c.translate(x, y);
    c.rotate(rotation);
    const scale = r * 1.14 / 26.25;
    c.scale(scale, scale);
    starFace(c, colors, isBreak, 26.25 * 0.4 / 1.14, 26.25 / 1.14, 26.25 * 0.55 / 1.14, colors[2]);
    c.restore();
  }

  function sample(pts, p) {
    const a = clamp(p) * (pts.length - 1),
      i = Math.min(pts.length - 2, Math.floor(a)),
      f = a - i;
    const x = pts[i],
      y = pts[i + 1];
    return [
      x[0] + (y[0] - x[0]) * f,
      x[1] + (y[1] - x[1]) * f,
      Math.atan2(y[1] - x[1], y[0] - x[0]),
    ];
  }
  function chevron(c, x, y, a, size, colors) {
    c.save();
    c.translate(x, y);
    c.rotate(a);
    c.scale(size, size);
    // Defined by filled vertices, the nose and the inset V meet at sharp corners.
    for (const [s, paint] of [
      [1, "#191324"],
      [0.976, colors[1]],
      [0.936, colors[0]],
    ]) {
      c.save();
      c.scale(s, s);
      c.beginPath();
      c.moveTo(-12, -18.5);
      c.lineTo(-1, -18.5);
      c.lineTo(10, 0);
      c.lineTo(-1, 18.5);
      c.lineTo(-12, 18.5);
      c.lineTo(-1, 0);
      c.closePath();
      c.fillStyle = paint;
      c.fill();
      c.restore();
    }
    if (colors[3]) {
      // A saturated rear bevel reads orange even where the bright face of a
      // BREAK arrow is only a few screen pixels wide.
      c.beginPath();
      c.moveTo(-10.8, -16.8);
      c.lineTo(-7.9, -16.8);
      c.lineTo(2.3, 0);
      c.lineTo(-7.9, 16.8);
      c.lineTo(-10.8, 16.8);
      c.lineTo(-0.6, 0);
      c.closePath();
      c.fillStyle = colors[3];
      c.fill();
    }
    c.restore();
  }

  // The native arc sections span eight arrow intervals per key. Use a common
  // angular origin so a second lap lands on the same pixels as the first.
  const arcStep = Math.PI * 2 / 64;
  function arcMarker(index, direction, at) {
    const slot = (index % 64 + 64) % 64, angle = slot * arcStep;
    return {slot, direction, at, point: [
      240 * Math.cos(angle), 240 * Math.sin(angle), angle + direction * Math.PI / 2
    ]};
  }
  function arcMarkers(points, count) {
    const [[x, y], [u, v]] = points;
    const origin = Math.round(Math.atan2(y, x) / arcStep);
    const direction = Math.sign(x * v - y * u);
    return Array.from({length: count}, (_, i) =>
      arcMarker(origin + (i + 1) * direction, direction, (i + 1) / (count + 1)));
  }

  // Sample each shape once. A marker's time within the path is independent of
  // the note's start time, speed, skin and current judgment progress.
  function railMarkers(branches, distance) {
    if (branches.length === 3) {
      return fanBars.map((at, rib) => ({
        at, rib, points: branches.map(branch => sample(branch, at)),
      }));
    }
    const count = Math.max(3, Math.round(distance / 24));
    return Array.from({length: count - 1}, (_, i) => {
      const at = (i + 1) / count;
      return {at, point: sample(branches[0], at)};
    });
  }

  // Fallback paths are sampled once per checkpoint, not once per arrow.
  function approximateSections(branch) {
    const steps = Math.max(1, branch.length - 1);
    return Array.from({length:steps + 1}, (_,i) => {
      const exit = Math.min(1, (i + .5) / steps);
      return [exit, exit];
    });
  }

  function prepareRail(n, sections, markers) {
    n.sectionMidpoints = [];
    n.sectionOffsets = [];
    n.railJoins = [];
    let start = n.shoot, entered = n.shoot;
    // Use the actual section interval, including a shared pad spanning two legs.
    function addSection(exit) {
      n.sectionMidpoints.push((entered + exit) / 2);
      entered = exit;
    }
    for (let j = 0; j < n.shapes.length; j++) {
      n.sectionOffsets.push(n.sectionMidpoints.length);
      const leg = sections[n.shapes[j]];
      // Both legs omit their endpoints. Fill the shared key only on a
      // continuous arc, and clear it with the shared checkpoint.
      const first = markers[n.shapes[j]][0];
      if (j && first?.direction && first.direction === markers[n.shapes[j-1]].at(-1)?.direction)
        n.railJoins[j] = arcMarker(first.slot - first.direction, first.direction, 0);
      // A chain's shared pad exits just once, on the following leg.
      for (let k = 0; k < leg.length - 1; k++)
        addSection(start + n.lengths[j] * leg[k][0]);
      start += n.lengths[j];
    }
    addSection(n.end);
    // JudgeFeed expresses a cursor in units of legs, including when the
    // fallback renderer combined several legs into one approximate path.
    n.sectionsPerLeg = (n.sectionMidpoints.length - 1) / (n.originalLegs ?? n.shapes.length);
  }

  function clearedSections(n, t, progress) {
    if (progress) {
      // Shared Wi-Fi ribs clear only after every lane has passed.
      let cleared = Infinity;
      for (const events of progress) {
        let lo = 0, hi = events.length;
        while (lo < hi) {
          const mid = (lo + hi) >>> 1;
          if (events[mid][0] <= t) lo = mid + 1; else hi = mid;
        }
        cleared = Math.min(cleared, lo ? events[lo - 1][1] : 0);
      }
      return Math.round(cleared * n.sectionsPerLeg);
    }
    let lo = 0, hi = n.sectionMidpoints.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (n.sectionMidpoints[mid] <= t) lo = mid + 1; else hi = mid;
    }
    return lo;
  }

  function railStart(n, lead, timing) {
    // Keep the original fade length and finish before the guide star launches.
    return Math.min(n.t - lead * 0.7 + timing * n.railBeat, n.shoot - lead * 0.32);
  }

  function collectSlide(n, chart, t, lead, timing, progress, rails, travelers) {
    const fadeStart = railStart(n, lead, timing);
    if (t < Math.min(fadeStart, n.t) || (!progress && t >= n.end)) return;
    const cleared = clearedSections(n, t, progress);
    const grade = n.br ? "br" : n.each ? "each" : null;
    const layer = {
      n, grade, colors: grade ? slideRails[grade] : palettes.slide,
      alpha: clamp((t - fadeStart) / (0.32 * lead)),
    };
    // Only collapse identical laps of this one chain. Separate slides
    // always keep their own colours, fade and section progress.
    function addMarker(mark, when) {
      if (mark.slot !== undefined && n.shapes.length > 1) {
        const key = 2 * mark.slot + (mark.direction > 0 ? 1 : 0);
        const seen = layer.seen ??= new Set();
        if (seen.has(key)) return;
        seen.add(key);
      }
      rails.push({layer, mark, when});
    }
    let start = n.shoot;
    for (let j = 0; j < n.shapes.length; j++) {
      const shape = n.shapes[j], duration = n.lengths[j], end = start + duration;
      const branches = chart.paths[shape];
      if (branches?.length) {
        const p = clamp((t - start) / duration);
        const fan = branches.length === 3;
        const cutoff = cleared - n.sectionOffsets[j];
        const markers = chart.railMarkers[shape];
        if (layer.alpha > 0 && cutoff <= 0 && n.railJoins[j])
          addMarker(n.railJoins[j], start);
        if (layer.alpha > 0 && markers.length && cutoff <= markers.at(-1).section) {
          for (const mark of markers) {
            if (mark.section < cutoff) continue;
            addMarker(mark, start + duration * mark.at);
          }
        }
        if (t < end && (t >= start || (j === 0 && t >= n.t && !n.hide))) {
          for (const branch of branches) {
            // All three fan paths share one star until they start moving.
            if (fan && p === 0 && branch !== branches[1]) continue;
            travelers.push({layer, point: sample(branch, p)});
          }
        }
      }
      start = end;
    }
  }

  function drawSlides(c, rails, travelers, t, size, skin) {
    if (!rails.length && !travelers.length) return;
    // Stack the original sprites at their chart positions. Paint each
    // marker due later first, so the next pass over that spot is on top.
    rails.sort((a,b) => b.when - a.when || b.layer.n.shoot - a.layer.n.shoot
      || b.layer.n.end - a.layer.n.end || b.layer.n.t - a.layer.n.t);
    c.save();
    c.lineJoin = "miter";
    c.lineCap = "butt";
    for (const item of rails) {
      const {layer, mark} = item;
      const {n, grade, colors, alpha} = layer;
      c.globalAlpha = alpha;
      if (mark.points) {
        const [a, b, d] = mark.points;
        if (skin) skin.fan(c, n, mark.rib, a, b, d, size);
        else {
          c.beginPath();
          c.moveTo(a[0],a[1]);
          c.lineTo(b[0],b[1]);
          c.lineTo(d[0],d[1]);
          stroke(c, fanColors[grade || "normal"], (9 + 5 * mark.at) * size);
        }
      } else {
        const [x, y, angle] = mark.point;
        if (skin) skin.arrow(c, n, x, y, angle, size);
        else chevron(c, x, y, angle, size, colors);
      }
    }
    c.restore();

    travelers.sort((a,b) => b.layer.n.shoot - a.layer.n.shoot || b.layer.n.end - a.layer.n.end);
    for (const {layer, point} of travelers) {
      const {n, grade} = layer;
      const [x, y, angle] = point;
      const armed = clamp((t - n.t) / Math.max(0.001, n.shoot - n.t));
      const radius = (24 + 10 * armed) * size;
      if (skin) skin.traveler(c, n, x, y, angle, radius);
      else star(c, x, y, radius, faceColors[grade || "tap"], angle + Math.PI / 2, n.br);
    }
  }
  function approach(n, t, flow) {
    return ClassicMotion.outer(flow, n.hs, n.t - t);
  }
  function guide(c, key, r, scale, color) {
    if (scale <= 0.3) return;
    c.save();
    c.rotate(((key * 45 - 112.5) * Math.PI) / 180);
    // The near side follows the head. Fade around the playfield at the same radius.
    const g = c.createLinearGradient(r, 0, -r, 0);
    g.addColorStop(0, color + "ee");
    g.addColorStop(0.017, color + "d8"); // 15° away from the head
    g.addColorStop(0.067, color + "86"); // 30°
    g.addColorStop(0.146, color + "48"); // 45°
    g.addColorStop(0.25, color + "22"); // 60°
    g.addColorStop(0.5, color + "0c"); // 90°
    g.addColorStop(0.75, color + "03");
    g.addColorStop(1, color + "00");
    c.globalAlpha = clamp((scale - 0.3) / 0.3);
    circle(c, 0, 0, r, g, (3.2 * r) / 240);
    c.restore();
  }
  const headLights = {
    tap: ["#ffe3f4", "#ff288a"],
    star: ["#e0fdff", "#009eff"],
    each: ["#ffffcc", "#fff715"],
    br: ["#fff365", "#ff3708"],
  };
  function headLight(c, n, x, y, scale, skin) {
    if (scale < .015) return;
    const normal = skin && n.kind === "star" ? "star" : "tap";
    const [core, glow] = headLights[n.br ? "br" : n.each ? "each" : normal];
    const radius = 9.5 * scale;
    const light = c.createRadialGradient(x, y, 0, x, y, radius);
    light.addColorStop(0, core);
    light.addColorStop(.08, core + "e8");
    light.addColorStop(.22, glow + "cc");
    light.addColorStop(.4, glow + "72");
    light.addColorStop(.68, glow + "22");
    light.addColorStop(1, glow + "00");
    circle(c, x, y, radius, light, 0, true);
  }
  function headFace(c, contour, colors, innerScale = 1) {
    band(c, contour, 26.25, 14.8 * innerScale, "#352537");
    c.shadowBlur = 0;
    band(c, contour, 25.8, 15.3 * innerScale, "#fff2fc");
    band(c, contour, 24.1, 16.8 * innerScale, gloss(c, 24, colors));
    band(c, contour, 24.1, 16.8 * innerScale, "#fff3f20d");
  }
  // The ten edges share a fine bevel. Alternating facets catch the light
  // all the way around the face without brightening the EX outline.
  const starFacets = new Path2D();
  for (let k = 0; k < starVertices.length; k += 2) {
    const [tx, ty] = starVertices[k], [vx, vy] = starVertices[k + 1];
    starFacets.moveTo(23.4 * tx, 23.4 * ty);
    starFacets.lineTo(23.4 * vx, 23.4 * vy);
    starFacets.lineTo(17 * vx, 17 * vy);
    starFacets.lineTo(19 * tx, 19 * ty);
    starFacets.closePath();
  }
  function starHead(c, n, colors, t, rotateStars) {
    if (rotateStars) c.rotate((t - n.t) * (n.spin ?? 4));
    const scale = 29 / 26.25;
    c.scale(scale, scale);
    if (n.ex) {
      // A constant-width outline stays visible in the notches between tips.
      c.save();
      c.lineJoin = "round";
      for (let i = 0; i < (n.doubleStar ? 2 : 1); i++) {
        c.beginPath();
        starContour(c, 27.75);
        stroke(c, colors[0] + "77", 6);
        stroke(c, colors === faceColors.each ? colors[1] : colors[0], 3.1);
        stroke(c, colors[2], 1.35);
        c.rotate(Math.PI / 5);
      }
      c.restore();
    }
    for (let i = n.doubleStar ? 1 : 0; i >= 0; i--) {
      c.save();
      c.rotate(i * Math.PI / 5);
      if (n.ex) exInnerShadow(c, starContour, 14.8 * 0.78);
      starFace(c, colors, n.br, 14.8 * 0.78, 24.1, 16.8 * 0.78);
      c.restore();
    }
  }
  function starFace(c, colors, isBreak, hole, faceOuter, faceInner, rim = "#fff2fc") {
    c.shadowBlur = 0;
    band(c, starContour, 26.25, hole, rim);
    band(c, starContour, faceOuter, faceInner, gloss(c, 24, colors));
    if (isBreak) {
      c.save();
      c.beginPath();
      c.rect(0, -26.25, 26.25, 52.5);
      c.clip();
      band(c, starContour, faceOuter, faceInner, "#ff7929");
      c.restore();
    }
    if (colors === faceColors.tap) band(c, starContour, faceOuter, faceInner, "#fff0f212");
    band(c, starContour, faceOuter, faceOuter - 1.4, "#fff6ec78");
    c.fillStyle = "#fff5ec61";
    c.fill(starFacets);
  }
  function head(c, n, x, y, s, colors, t, rotateStars = true) {
    if (s < 0.015) return;
    c.save();
    c.translate(x, y);
    c.scale(s, s);
    if (n.kind === "star") {
      starHead(c, n, colors, t, rotateStars);
    } else {
      const contour = (g, r) => {
        g.moveTo(r, 0);
        g.arc(0, 0, r, 0, 2 * Math.PI);
        g.closePath();
      };
      // A 100% Tap's light rim spans 51.6 units on the 480-unit judge circle.
      if (n.ex) {
        exShell(c, contour, 26.25, colors);
        exInnerShadow(c, contour, 14.8);
      }
      headFace(c, contour, colors);
      for (let i = 0; i < 4; i++) {
        const a = ((n.key * 45 + i * 90 - 22.5) * Math.PI) / 180;
        c.beginPath();
        c.arc(0, 0, 21.2, a - 0.025, a + 0.025);
        stroke(c, "#e5c2d0", 5.4);
      }
      if (n.br) {
        c.beginPath();
        c.arc(0, 0, 21.2, -Math.PI * 0.5, Math.PI * 0.5);
        stroke(c, "#ff5e21", 5.8);
      }
      band(c, contour, 23.4, 19.4, reflection(c, 15, 16));
    }
    c.restore();
  }
  function hold(c, n, t, flow, r, s, colors) {
    if (s < 0.01) return;
    const tail = ClassicMotion.outer(flow, n.hs, n.end - t);
    const length = r - tail.r;
    // The outer three vertices at either end are half of a regular hexagon.
    // Head and tail translate independently. Only the two connecting edges grow.
    function contour(g, r) {
      const side = r * 0.5,
        apothem = (r * Math.sqrt(3)) / 2;
      g.moveTo(-r, 0);
      g.lineTo(-side, -apothem);
      g.lineTo(length + side, -apothem);
      g.lineTo(length + r, 0);
      g.lineTo(length + side, apothem);
      g.lineTo(-side, apothem);
      g.closePath();
    }
    c.save();
    const angle = ((n.key * 45 - 112.5) * Math.PI) / 180;
    c.rotate(angle);
    c.translate(tail.r, 0);
    const radius = 29.7 * s;
    if (n.ex) {
      exShell(c, contour, radius, colors);
      exInnerShadow(c, contour, radius * 0.58);
    }
    band(c, contour, radius, radius * 0.58, "#241624");
    c.shadowBlur = 0;
    band(c, contour, radius * 0.988, radius * 0.62, "#fff2fc");
    band(c, contour, radius * 0.88, radius * 0.685, gloss(c, radius, colors, true));
    band(c, contour, radius * 0.88, radius * 0.685, "#fff3f20d");
    // Map the screen light across the whole Hold, including both moving caps.
    const half = length / 2;
    const lightAngle = Math.PI / 4 - angle;
    const dx = Math.cos(lightAngle) / (radius + half);
    const dy = Math.sin(lightAngle) / radius;
    const slope = dx * dx + dy * dy;
    band(
      c,
      contour,
      radius * 0.856,
      radius * 0.743,
      reflection(c, dx / slope, dy / slope, half),
    );
    c.restore();
  }

  function centerReadout(c, combo, t, index, count, options) {
    if (options.center === "off") return;
    const percent = options.center === "up" || options.center === "down";
    const value = options.center === "down" ? options.remain : options.rate;
    const age = index ? t - combo[index - 1] : 1;
    const pop = 1 + 0.075 * clamp(1 - age / 0.13) ** 2;
    c.save();
    c.scale(pop, pop);
    c.textAlign = "center";
    c.textBaseline = "middle";
    if (!percent) {
      c.fillStyle = "#76818d";
      c.font = "750 10px Outfit,sans-serif";
      c.fillText("COMBO", 0, -17);
    }
    const text = percent ? value.toFixed(4) + "%" : String(count);
    const y = percent ? 0 : 5;
    c.font = percent ? "italic 810 26px Outfit,sans-serif" : "italic 810 35px Outfit,sans-serif";
    c.lineJoin = "round";
    c.strokeStyle = "#0a0c1a";
    c.lineWidth = percent ? 3 : 4;
    c.strokeText(text, 0, y);
    c.fillStyle = percent ? "#c9d0dd" : age < 0.085 ? "#aba392" : "#939aa6";
    c.fillText(text, 0, y);
    c.restore();
  }

  const labelLife = .43;
  function drawVerdict(c, n, xy, age, result, direction) {
    const tone = VisualEffects.toneFor(result);
    const inner = n.kind.startsWith("touch"), slide = n.kind === "slide";
    const angle = Math.atan2(xy[1], xy[0]);
    let rot = inner ? 0 : angle + Math.PI / 2;
    if (Math.cos(rot) < 0) rot += Math.PI;
    const p = clamp(age / labelLife);
    const enter = 1 - Math.max(0, 1 - p * 5) ** 3;
    const fly = 6 * enter + 4 * p * p;
    const pop = .82 + .18 * enter + .17 * Math.sin(Math.PI * Math.min(1, p * 4));
    c.save();
    // Separate the rail result from an outer note struck at its destination.
    if (inner) c.translate(xy[0], xy[1] + (xy[1] < -130 ? 29 : -19) - fly);
    else {
      const radius = Math.hypot(...xy) - (slide ? 73 : 38) - fly;
      c.translate(Math.cos(angle) * radius, Math.sin(angle) * radius);
    }
    c.rotate(rot);
    const scale = pop * (inner ? .84 : 1);
    c.scale(scale, scale);
    c.globalAlpha *= clamp((1 - p) / .31);
    c.textAlign = "center";
    c.textBaseline = "middle";
    c.lineJoin = "round";
    c.font = "italic 850 14px Outfit,sans-serif";
    const half = c.measureText(tone.label).width / 2;
    if (slide) {
      const side = Math.cos((n.exitAngle ?? 0) - rot) < 0 ? -1 : 1;
      c.save();c.scale(side, 1);
      c.translate(half + 6 + 4 * enter, 1);
      c.beginPath();c.moveTo(0,-6);c.lineTo(6,0);c.lineTo(0,6);
      stroke(c,tone.ink,6);stroke(c,tone.main,3);
      c.restore();
    }
    const fill = c.createLinearGradient(0, -5, 0, 7);
    fill.addColorStop(0, "#ffffff");
    fill.addColorStop(.48, tone.core);
    fill.addColorStop(.52, tone.main);
    fill.addColorStop(1, result === 0 ? "#ffcb28" : tone.main);
    c.strokeStyle = "#100d23c9";c.lineWidth = 5;
    c.strokeText(tone.label, 0, 2.4);
    c.strokeStyle = tone.ink;c.lineWidth = 3.6;
    c.strokeText(tone.label, 0, 1);
    c.fillStyle = fill;c.fillText(tone.label, 0, 1);

    if (result === 0) {
      c.font = "italic 850 9px Outfit,sans-serif";
      c.lineWidth = 2.8;
      c.strokeText("CRITICAL", 0, -10);
      c.fillStyle = "#fff8a2";c.fillText("CRITICAL", 0, -10);
      for (const s of [-1,1]) {
        const x = s * (26 + enter * 2);
        c.beginPath();c.moveTo(x, -11.5);c.lineTo(s * 39, -10);c.lineTo(x, -8.5);c.fill();
      }
    } else if (direction && result !== 7) {
      const early = direction < 0;
      c.translate(direction * 6 * (1 - enter), -12);
      c.beginPath();c.moveTo(-16,-5);c.lineTo(18,-5);c.lineTo(15,5);c.lineTo(-19,5);c.closePath();
      stroke(c, "#101428", 2.2);
      c.fillStyle = early ? "#116de6" : "#e52d48";c.fill();
      c.font = "italic 850 9px Outfit,sans-serif";c.fillStyle = "#fff";
      c.fillText(early ? "FAST" : "LATE", 0, .5);
    }
    c.restore();
  }
  function eachArc(c, notes, t, flow) {
    if (t >= notes[0].t || notes.length < 2) return;
    const { r, scale } = approach(notes[0], t, flow);
    if (scale <= 0) return;
    const keys = notes.map((n) => n.key),
      gap = keys.map((key, i) => (keys[(i + 1) % keys.length] - key + 8) % 8);
    const omit = gap.indexOf(Math.max(...gap)),
      a = keys[(omit + 1) % keys.length] * 45 - 112.5,
      b = keys[omit] * 45 - 112.5;
    c.save();
    c.globalAlpha = 0.84 * scale;
    c.beginPath();
    c.arc(0, 0, r, (a * Math.PI) / 180, (b * Math.PI) / 180);
    stroke(c, "#ffc319", 2.6);
    c.restore();
  }
  // Short etched marks live in the unused margins, outside the outer notes.
  function sideDecor(c, x, y, height, direction) {
    const unit = Math.min(height / 510, 1.7);
    c.save();
    c.translate(x, y);
    c.scale(direction * unit, unit);
    const fade = c.createLinearGradient(0, -105, 0, 105);
    fade.addColorStop(0, "#8bb4bd00");
    fade.addColorStop(0.5, "#8bb4bd39");
    fade.addColorStop(1, "#8bb4bd00");
    c.beginPath();
    c.moveTo(0, -105);
    c.lineTo(0, -23);
    c.moveTo(0, 23);
    c.lineTo(0, 105);
    for (let i = -1; i <= 1; i++) {
      c.moveTo(-3, i * 7 + 2);
      c.lineTo(3, i * 7 - 2);
    }
    stroke(c, fade, 1.1);
    c.restore();
  }
  // Paint after the notes, anchored to the held head. Use chart time so
  // pausing and seeking preserve the phase of the expanding rings.
  function holdPulse(c, xy, age, size, touch, result) {
    const tone = result ? VisualEffects.toneFor(result) : null;
    c.save();
    c.translate(...xy);
    const scale = size * (touch ? 1 : .76);
    c.scale(scale, scale);
    const cycles = age / .16 + (touch ? 0 : .55);
    for (let k = Math.floor(cycles); k >= 0; k--) {
      const r = 3 + 20 * (cycles - k);
      if (r >= 53) break;
      if (r <= 5) continue;
      const strength = clamp((r - 5) / 16) * clamp((53 - r) / 11);
      const width = 0.18 * r;
      const wave = c.createRadialGradient(0, 0, r - width, 0, 0, r + width);
      const edge = tone ? tone.edge + "00" : "rgba(255,194,28,0)";
      const halo = tone ? tone.main + "3d" : "rgba(255,206,47,.24)";
      const rim = tone ? tone.main + "d9" : "rgba(255,232,106,.85)";
      wave.addColorStop(0, edge);
      wave.addColorStop(.25, halo);
      wave.addColorStop(.35, rim);
      wave.addColorStop(.5, tone ? tone.core : "rgba(255,248,160,.99)");
      wave.addColorStop(.65, rim);
      wave.addColorStop(.75, halo);
      wave.addColorStop(1, edge);
      c.globalAlpha = strength;
      circle(c, 0, 0, r + width, wave, 0, true);
    }
    if (touch) {
      c.globalAlpha = 1;
      circle(c, 0, 0, 6.1, "#251c0b", 0, true);
      circle(c, 0, 0, 4.9, tone?.main ?? "#ffed16", 0, true);
    }
    c.restore();
  }

  // The index fingertip is the contact point. Mirror the left hand about it
  // for the right hand, keeping the palm letters upright in screen space.
  const closedPose =
    "M-16 45 C-17 39 -23 36 -24 26 L-26 11 C-26.5 6 -20.5 5 -20 10 " +
    "L-18 20 L-19 3 C-19.3 -1.5 -12.8 -2 -12.5 2 L-11 17 L-11.4 -1 " +
    "C-11.6 -6 -4.5 -6.5 -4.4 -1 L-4 16 L-3.4 1 C-3 -4 4 -4 3.8 1 " +
    "L3.4 22 L10 15 C14 11 19 16 15 20 L7 33 Q2 39 2 45 Z";
  const handColors = [
    {label:"L", main:"#1684ff", edge:"#85ceff", shade:"#063591"},
    {label:"R", main:"#ff354e", edge:"#ffa29f", shade:"#a1092c"},
  ];
  const SLIDE = 4;
  const FAN = 5;
  const ROLL = 7; // K to A, one wrist action and two distinct sensor edges
  const PALM = 8;
  const FINGERS = 10;
  function handOpening(kind) {
    return kind === FINGERS ? .5 : kind === PALM || kind === FAN ? 1 : 0;
  }
  // Matching control points let the fingers open on approach and fold
  // again on release. Cache the outlines outside the drawing loop.
  const openPose =
    "M-15 38 C-18 25 -22 20 -26 14 L-47 -12 C-52 -19 -45 -26 -39 -20 " +
    "L-23 -6 L-35 -39 C-38 -48 -28 -52 -24 -43 L-11 -12 " +
    "L-14 -52 C-14 -61 -2 -62 -2 -52 L1 -15 L11 -48 " +
    "C14 -57 25 -53 22 -44 L15 2 L37 -12 C48 -20 53 -9 45 -2 L24 18 Q14 25 14 38 Z";
  const coordinate = /-?\d+(?:\.\d+)?/g;
  const extended = openPose.match(coordinate).map(Number);
  const handOutlines = Array.from({length:17}, (_,k) => {
    let i = 0;
    return new Path2D(closedPose.replace(coordinate, n => String(+n + (extended[i++]-n)*k/16)));
  });

  function aiPose(track, i, t, fanGrip, fingerOffsets) {
    if (!track?.length) return null;
    let lo = 0, hi = track.length;
    while (lo < hi) {
      const m = (lo + hi) >> 1;
      if (track[m][0] <= t) lo = m + 1;
      else hi = m;
    }
    const a = track[Math.max(0, lo - 1)], b = track[lo] || a;
    const u = a === b ? 0 : (t - a[0]) / (b[0] - a[0]);
    const x = 240 * (a[1] + u * (b[1] - a[1]));
    const y = 240 * (a[2] + u * (b[2] - a[2]));
    const kind = lo ? a[3] : 0;
    // Find the most recent landing even when the tap was shorter than a
    // rendered frame. Sample from song time so pauses and seeks are exact.
    let hit = null, spread = 0, open = handOpening(kind);
    let tips = kind === FINGERS ? fingerOffsets : null;
    if (kind === FAN && fanGrip) {
      // The tangent belongs to the launch, even after a seek past C.
      let j = lo - 1;
      while (j > 0 && track[j-1][3] === FAN) --j;
      const [,ax,ay] = track[j];
      const [narrow,wide,outer,inner] = fanGrip;
      const f = clamp((outer - Math.hypot(x,y)/240)/(outer-inner));
      const scale = (narrow + (wide-narrow)*f*f*(3-2*f))/Math.hypot(ax,ay);
      tips = [[-ay*scale,ax*scale],[ay*scale,-ax*scale]];
    }
    // Ease the silhouette while a finger stays on the rail. Extra contact
    // dots still switch on and off at the exact sampled landing times.
    if (kind === SLIDE) {
      for (let k = lo; k < track.length && track[k][0] - t < .06; ++k) {
        if (track[k][3] === SLIDE) continue;
        open = handOpening(track[k][3]) * (1 - (track[k][0] - t) / .06);
        break;
      }
    }
    // Start opening the hand on approach and keep it open between rolls.
    for (let k = lo; k < track.length && track[k][0] - t < .09; ++k) {
      if (!track[k][3]) continue;
      if (track[k][3] === ROLL) spread = 1 - (track[k][0] - t) / .09;
      if (!kind) open = handOpening(track[k][3]) * (1 - (track[k][0] - t) / .09);
      break;
    }
    for (let k = lo - 1; k >= 0 && t - track[k][0] < .14; k--) {
      const p = track[k], prev = track[k-1];
      if (kind === SLIDE && p[3] === SLIDE && t - p[0] < .06)
        open = Math.max(open, handOpening(prev?.[3]) * (1 - (t-p[0]) / .06));
      if (!kind && !p[3])
        open = Math.max(open, handOpening(prev?.[3]) * (1 - (t-p[0]) / .09));
      if (p[3] === ROLL) {
        spread = Math.max(spread, 1 - (t-p[0]) / .09);
        if (prev?.[3] === ROLL && Math.hypot(p[1],p[2]) <= 1 && Math.hypot(prev[1],prev[2]) > 1) {
          hit = p;
          break;
        }
      }
      if (p[3] && !prev?.[3]) {
        hit = track[k];
        break;
      }
    }
    const pulse = hit ? 1 - (t - hit[0]) / .14 : 0;
    const side = i ? 1 : -1, low = clamp((y - 180) / 66);
    // Turn wrists outward at the lower rim to keep both hands in view.
    const angle = Math.atan2(x - side * 170, 325 - y) * (1 - low) - side * 1.45 * low;
    const sy = (kind ? 1 : 1.07) - (.16 - .08*spread) * pulse ** 3;
    const sx = -side * sy * (1 + .19*spread);
    const bx = x - (1-open)*7 * sx * Math.cos(angle) - 30 * sy * Math.sin(angle);
    const by = y - (1-open)*7 * sx * Math.sin(angle) + 30 * sy * Math.cos(angle);
    return {x,y,bx,by,angle,sx,sy,kind,hit,pulse,open,tips,color:handColors[i],track,lo};
  }

  // Button sectors and pointer hits use the same centre and radius as the touch panel.
  const keyRadius = 1.145;
  const fieldScale = (w,h) => Math.min((h - 8) / 550, (w - 12) / 550);
  function outerKey(x, y) {
    const d = Math.hypot(x,y);
    if (d > 1 && d <= keyRadius)
      return "K" + (Math.floor((Math.atan2(x,-y)*4/Math.PI + 8) % 8) + 1);
  }

  function buttonRing(c, held, poses, labels) {
    const lit = new Map();
    if (held) for (const zone of held) if (zone.startsWith("K"))
      lit.set(zone, {main:"#00a9ab", edge:"#87fff0"});
    for (const {x,y,kind,color,hit,pulse} of poses) {
      // Keep a very short tap visible across a missed frame. Air travel over
      // the ring must never light a key. Sweeps light the current sector.
      const key = kind ? outerKey(x/240,y/240)
        : hit && hit[3] === 1 && pulse > .62 && outerKey(hit[1],hit[2]);
      if (key) lit.set(key,color);
    }
    c.save();
    c.textAlign = "center"; c.textBaseline = "middle";
    c.font = "620 12px Outfit,sans-serif";
    const r = keyRadius * 240 - 1.5;
    const face = c.createRadialGradient(0,0,242,0,0,r);
    face.addColorStop(0, "#101625f0"); face.addColorStop(.28, "#222d41ee");
    face.addColorStop(.88, "#182234ee"); face.addColorStop(1, "#0b1221f5");
    for (let i=1; i<=8; ++i) {
      const a = (i - 3) * Math.PI / 4 + .009, b = a + Math.PI / 4 - .018;
      const color = lit.get("K" + i);
      c.beginPath();
      c.arc(0,0,r,a,b);
      c.arc(0,0,243,b,a,true);
      c.closePath();
      c.fillStyle = color ? color.main + "cf" : face;
      c.fill();
      c.lineWidth = color ? 1.8 : .9;
      c.strokeStyle = color ? color.edge : "#50627b";
      c.stroke();
      c.beginPath();
      c.arc(0,0,r-3,a+.025,b-.025);
      c.lineWidth = color ? 2.4 : 1.2;
      c.strokeStyle = color ? "#ffffff" : "#829ab477";
      c.stroke();
      const [x,y] = point(i,258);
      c.fillStyle = color ? "#fff" : "#c1d1e5";
      c.fillText((labels ? "K" : "") + i, x, y+.4);
    }
    c.restore();
  }

  // Clip to song time, including when a seek lands between two motion samples.
  // Batch adjacent samples so short steps don't restart the dashes in mid-air.
  function drawHandTrail(c, {track, lo, color}, t) {
    const life = .5, start = t - life, bands = 16;
    let first = lo - 1;
    if (first < 0) return;
    while (first > 0 && track[first][0] > start) --first;

    c.save();
    c.lineJoin = "round";
    let down, band = -1, distance = 0, phase = 0;
    function stroke() {
      if (!distance) return;
      const strength = (band + .5) / bands;
      c.globalAlpha = strength;
      const width = (down ? 2.4 : 1.4) + strength;
      c.lineWidth = width + 1.6;
      c.strokeStyle = "#08112599";
      c.stroke();
      c.lineWidth = width;
      c.strokeStyle = color.main;
      c.stroke();
      phase += distance;
      distance = 0;
    }
    for (let i = first; i < lo && i + 1 < track.length; ++i) {
      const a = track[i], b = track[i+1];
      const dx = b[1]-a[1], dy = b[2]-a[2], dt = b[0]-a[0];
      if (dt <= 0 || (!dx && !dy)) continue;
      const length = 240 * Math.hypot(dx,dy);
      const end = Math.min(b[0],t);
      let at = Math.max(a[0],start);
      for (let k = Math.floor((at-start)*bands/life); at < end; ++k) {
        const next = Math.min(end, start + (k+1)*life/bands);
        const u = (at-a[0])/dt, v = (next-a[0])/dt;
        if (k !== band || down !== !!a[3]) {
          stroke();
          band = k;
          if (down !== !!a[3]) {
            down = !!a[3];
            c.setLineDash(down ? [] : [5,4]);
            phase = 0;
          }
          c.lineDashOffset = phase;
          c.beginPath();
          c.moveTo(240*(a[1]+u*dx), 240*(a[2]+u*dy));
        }
        c.lineTo(240*(a[1]+v*dx), 240*(a[2]+v*dy));
        distance += (v-u)*length;
        at = next;
      }
    }
    stroke();

    // A stationary tap has no solid segment. Keep its landing visible between dashes.
    c.setLineDash([]);
    for (let i = first; i < lo; ++i) {
      const p = track[i];
      if (!p[3] || track[i-1]?.[3] || p[0] <= start) continue;
      c.globalAlpha = (p[0]-start)/life;
      circle(c, 240*p[1], 240*p[2], 3.6, color.main, 0, true);
      circle(c, 240*p[1], 240*p[2], 3.6, "#fff", 1);
    }
    c.restore();
  }

  function drawAIHands(c, poses, offsets) {
    c.save();
    c.lineJoin = "round";
    for (const {x,y,angle,sx,sy,kind,hit,pulse,open,color} of poses) {
      if (hit) {
        c.globalAlpha = pulse;
        circle(c, 240*hit[1], 240*hit[2], 27 - 19*pulse, color.main, 1 + 3*pulse);
      }
      c.globalAlpha = kind ? 1 : .8;
      c.save();
      c.translate(x, y);
      c.rotate(angle);
      c.scale(sx, sy);
      const outline = handOutlines[Math.round(16*clamp(open))];
      const fill = c.createLinearGradient(0, -46*open, 0, 45);
      fill.addColorStop(0, color.main + (kind === PALM ? "bc" : kind ? "ef" : "b0"));
      fill.addColorStop(1, color.main + (kind ? "69" : "3d"));
      c.lineWidth = 3; c.strokeStyle = "#050a22b0"; c.stroke(outline);
      c.fillStyle = fill; c.fill(outline);
      c.lineWidth = 1.3; c.strokeStyle = color.edge; c.stroke(outline);
      c.restore();
    }
    c.globalAlpha = 1;
    for (const {x,y,kind,color,tips} of poses) {
      // The sensor samples are in panel coordinates. Rotating the wrist
      // graphic must not rotate the inputs or depress an outer button.
      if (kind === PALM || tips) for (const [dx,dy] of tips || offsets) {
        const px = x + 240*dx, py = y + 240*dy;
        if ((!dx && !dy) || Math.hypot(px,py) > 240) continue;
        circle(c, px, py, 4, color.shade, 3);
        circle(c, px, py, 4, color.main, 0, true);
        circle(c, px, py, 4, "#fff", 1.35);
      }
      const r = kind === FAN ? 10 : kind ? 8 : 5;
      circle(c, x, y, r, "#081125cc", 4);
      circle(c, x, y, r, kind ? color.main : "#121a30", 0, true);
      circle(c, x, y, r, kind ? "#fff" : color.edge, 1.6);
      if (kind) circle(c, x, y, 3.4, "#fff", 0, true);
    }
    // Separate the labels, never the actual contacts, during a handoff.
    const [l,r] = poses;
    if (r && Math.hypot(l.bx-r.bx, l.by-r.by) < 21) {
      const mid = (l.bx + r.bx) / 2;
      l.bx = mid - 11; r.bx = mid + 11;
    }
    c.textAlign = "center"; c.textBaseline = "middle";
    c.font = "750 12px Outfit,sans-serif";
    for (const {bx,by,color} of poses) {
      circle(c, bx, by, 9.3, color.shade, 0, true);
      circle(c, bx, by, 9.3, color.edge, 1.3);
      c.fillStyle = "#fff"; c.fillText(color.label, bx, by + .45);
    }
    c.restore();
  }

  function render(
    canvas,
    chart,
    t,
    flow,
    size = 1,
    touchFlow = 0,
    options = {},
  ) {
    const { c, w, h } = canvasContext(canvas, options.viewport);
    if (!w || !h) return;
    const visual = options.skin !== "maiverse" && options.effects !== "vector" && VisualEffects.loaded;
    const skin = options.skin === "maiverse" ? MaiverseSkin :
      options.skin !== "vector" && NoteSkin.loaded ? NoteSkin : null;
    const z = fieldScale(w, h);
    if (options.jacket && options.brightness > 0) {
      const side = Math.min(w, h);
      const image = options.jacket;
      // Reveal only the artwork. Keep the judgment ring and notes stationary.
      const reveal = options.jacketReveal ?? 1;
      const crop = Math.min(image.width, image.height) * (1 - .035 * (1 - reveal));
      if (crop > 0) {
        c.save();
        c.globalAlpha = clamp(options.brightness / 100) * reveal;
        c.drawImage(image, (image.width - crop) / 2, (image.height - crop) / 2,
          crop, crop, (w - side) / 2, (h - side) / 2, side, side);
        c.restore();
      }
    }
    const margin = (w - 546 * z) / 2;
    if (options.decor !== false && margin > 16) {
      sideDecor(c, Math.min(0.55 * margin, 70), h / 2, h, 1);
      sideDecor(c, w - Math.min(0.55 * margin, 70), h / 2, h, -1);
    }
    c.translate(w / 2, h / 2);
    c.scale(z, z);
    const poses = options.aiHands?.map((track,i) => aiPose(track,i,t,chart.fanGrip,chart.fingerOffsets)).filter(Boolean) || [];
    if (options.buttons || poses.length) buttonRing(c, options.buttons, poses, options.labels);
    circle(c, 0, 0, 240, "#c0c3c9", 3.5);
    if (options.sensors) SensorOverlay.draw(c, options.labels);
    for (let key = 1; key <= 8; key++) {
      const [x, y] = point(key, 240);
      circle(c, x, y, 6.4, "#f3f4f5", 0, true);
    }
    const hands = options.hands;
    const combo = hands?.times ?? chart.combos ?? [];
    let lo = 0,
      hi = combo.length;
    while (lo < hi) {
      const m = (lo + hi) >> 1;
      if (combo[m] <= t) lo = m + 1;
      else hi = m;
    }
    centerReadout(c, combo, t, lo, hands ? hands.combos[lo-1] || 0 : lo, options);
    const outerNotes = [], touches = [], rails = [], travelers = [],
      effects = [], holdPulses = [], touchPulses = [],
      each = new Set();
    const outerLead = ClassicMotion.outerLead(flow);
    const touchLead = ClassicMotion.touchLead(touchFlow || flow);
    const timing = options.slideTiming ?? 0;
    const latest = t + lookAhead(chart, outerLead, touchLead, timing);
    // A slide can time out 600 ms after its end; allow the entire miss to fade.
    const cutoff = t - (hands ? 1.1 : .92);
    // Prefix maxima keep a long Hold or Slide visible after later notes finish.
    let first = 0,
      last = chart.notes.length;
    while (first < last) {
      const mid = (first + last) >>> 1;
      if (chart.endPrefix[mid] < cutoff) first = mid + 1;
      else last = mid;
    }
    for (let i = first; i < chart.notes.length; i++) {
      const n = chart.notes[i];
      const grade = hands?.grades[i] ?? 0;
      const hit = hands ? (grade < 7 ? hands.judged[i] : null) : n.t;
      if (n.t > latest) break;
      if (n.end < cutoff) continue;
      const inner = n.kind.startsWith("touch");
      const lead = (inner ? touchLead : outerLead) / n.hs;
      if (n.kind !== "slide" && n.t > t + lead) continue;
      const held = (n.kind === "hold" || n.kind === "touchhold") && n.end > n.t;
      const xy = n.kind === "slide" ? n.lastPoint : inner ? n.xy : point(n.key, 240);
      if (n.kind === "slide") {
        if (!hands || t < hands.judged[i])
          collectSlide(n, chart, t, lead, timing, hands?.progress[i], rails, travelers);
      } else {
        const until = hands && hit != null && n.end === n.t ? hit : n.end;
        if (t < until) {
          if (inner) touches.push([n, lead]);
          else outerNotes.push([n, lead, approach(n, t, flow)]);
        }
        if (n.eachGroup && !each.has(n.eachGroup)) {
          each.add(n.eachGroup);
          eachArc(c, n.eachGroup, t, flow);
        }
        if (held && hit != null && t >= hit && t < n.end) {
          // The head grade colours the held rings. Only the final score emits a verdict.
          const down = hands?.down;
          if (!down || down.includes(n.pad) || (!inner && down.includes("K" + n.key))) {
            const center = !inner && t < n.t ? point(n.key, approach(n,t,flow).r) : xy;
            (inner ? touchPulses : holdPulses).push([center, t - hit, grade]);
          }
        }
      }
      const verdict = hands ? hands.scoreTimes[i] : n.end;
      const age = t - verdict;
      const life = grade === 7 ? .42 : VisualEffects.duration(n,visual);
      if (xy && age >= 0 && (age < life || (options.judgeText && age < labelLife)))
        effects.push({n, xy, age, held, grade, direction:hands?.directions?.[i]});
    }
    drawSlides(c, rails, travelers, t, size, skin);
    // Touch Hold finishes and manual hits can arrive out of chart order.
    // Resolve by age each frame so seeking backwards also restores the right burst.
    let newestFirework = null;
    for (const fx of effects) {
      if (fx.n.firework && fx.grade !== 7 && (!newestFirework || fx.age <= newestFirework.age))
        newestFirework = fx;
    }
    for (const fx of effects) {
      const {n, xy, age, held, grade} = fx;
      const angle = xy[0] || xy[1] ? Math.atan2(xy[0], -xy[1]) : 0;
      if (grade === 7) VisualEffects.miss(c,xy,age,size,angle);
      else if (n.kind === "slide") {
        if (grade > 2) VisualEffects.slideCue(c,n,xy,age,size,VisualEffects.toneFor(grade));
      } else {
        const note = n.firework && fx !== newestFirework ? {...n, firework:false} : n;
        VisualEffects.impact(c,note,xy,age,size,held,angle,visual,grade);
      }
    }
    for (const [n, , motion] of outerNotes)
      if (t <= n.t) guide(c, n.key, motion.r, motion.scale, palette(n)[0]);
    for (const [n, lead, motion] of outerNotes.reverse()) {
      // Anchor the light to the moving head, never the Hold midpoint or slide traveler.
      const [x, y] = point(n.key, motion.r);
      const s = motion.scale * size;
      headLight(c, n, x, y, s, skin);
      if (skin) skin.note(c,n,t,lead,flow,size,options.rotateStars,motion);
      else {
        const colors = faceColors[n.br ? "br" : n.each ? "each" : "tap"];
        if (n.kind === "hold") hold(c, n, t, flow, motion.r, s, colors);
        else head(c, n, x, y, s, colors, t, options.rotateStars);
      }
    }
    if (hands) HandPlay.draw(c,hands,t);
    for (const [xy, age, g] of holdPulses) holdPulse(c, xy, age, size, false, g);

    // Keep touch faces and progress bands above all outer notes and their feedback.
    // Within the touch layer the next note due still takes precedence.
    for (const [n, lead] of touches.reverse()) {
      if (skin) skin.note(c,n,t,lead,flow,size);
      else ClassicTouch.draw(c, n, t, lead, size);
    }
    for (const [xy, age, g] of touchPulses) holdPulse(c, xy, age, size, true, g);
    if (options.handTrails) for (const pose of poses) drawHandTrail(c, pose, t);
    if (options.judgeText) {
      // Keep the most recent label at each position legible on fast repeats.
      const labels = new Map();
      for (const fx of effects) {
        if (fx.age >= labelLife) continue;
        const key = (fx.n.kind === "slide" ? "s" : "n") + fx.xy;
        if (fx.age <= (labels.get(key)?.age ?? Infinity)) labels.set(key,fx);
      }
      for (const {n,xy,age,grade,direction} of labels.values())
        drawVerdict(c,n,xy,age,grade,direction);
    }
    if (poses.length) drawAIHands(c, poses, chart.palmOffsets);
  }

  function timeline(canvas, chart, time) {
    const { c, w, h } = canvasContext(canvas);
    if (!w) return;
    const start = chart.start || 0,
      d = Math.max(0.001, chart.duration - start),
      p = clamp((time - start) / d);
    const bins = chart.bins || [],
      max = Math.max(1, ...bins),
      step =
        (w * ((chart.scoreDuration ?? chart.duration) - start)) /
        d /
        Math.max(1, bins.length);
    for (let k = 0; k < bins.length; k++) {
      const hh = 2 + Math.sqrt(bins[k] / max) * (h - 6);
      c.fillStyle = k * step <= w * p ? "#8665e0" : "#cfc3ef";
      c.fillRect(k * step, h - hh, Math.max(1, step - 2), hh);
    }
    c.fillStyle = "#6546c7";
    c.fillRect(Math.min(w - 2, w * p), 0, 2, h);
    c.beginPath();
    c.moveTo(w * p - 4, 0);
    c.lineTo(w * p + 4, 0);
    c.lineTo(w * p, 5);
    c.fill();
  }
  function pathDistance(points) {
    let distance = 0;
    for (let i = 1; i < points.length; i++)
      distance += Math.hypot(points[i][0] - points[i-1][0], points[i][1] - points[i-1][1]);
    return distance;
  }
  function prepare(chart) {
    let maxEnd = -Infinity;
    chart.endPrefix = Float64Array.from(
      chart.notes,
      (n) => (maxEnd = Math.max(maxEnd, n.end)),
    );
    chart.minHs = chart.notes.reduce((min, n) => Math.min(min, n.hs), 1);
    chart.railMarkers = {};
    chart.maxRailBeat = 0;
    let tempoIndex = -1;
    const sections = chart.railSections ??= {};
    const pathDistances = new Map();
    for (const [key, branches] of Object.entries(chart.paths || {})) {
      const pts = branches[0] || [];
      const distance = pathDistance(pts);
      const arc = /^[1-8][<>^][1-8]$/.test(key) && sections[key];
      const markers = arc ? arcMarkers(pts, arc.at(-1)[1])
        : pts.length > 1 ? railMarkers(branches, distance) : [];
      const groups = sections[key] ??= approximateSections(pts);
      // Map native arrow boundaries to this renderer's existing marker spacing.
      const total = groups.at(-1)[1];
      let first = 0;
      for (const [section, [, count]] of groups.entries()) {
        const end = Math.round(count / total * markers.length);
        while (first < end) markers[first++].section = section;
      }
      chart.railMarkers[key] = markers;
      // The center star of a Wi-Fi is the reference for its launch speed.
      const center = branches[Math.floor(branches.length / 2)];
      pathDistances.set(key, center && center !== pts ? pathDistance(center) : distance);
    }
    const groups = new Map(),
      launches = new Map();
    for (const [i, n] of chart.notes.entries()) {
      if (n.kind === "touch" && !n.br) {
        // Pick once per note. Include the index so simultaneous touches can differ.
        const seed = Math.round(n.t * 1e6) ^ i;
        n.touchTurn = Math.imul(seed, 0x9e3779b1) < 0 ? Math.PI / 8 : 0;
      } else if (n.kind === "slide") {
        // Tempos are in ms, note times in seconds. Account for parser rounding.
        while (chart.bpm?.[tempoIndex + 1]?.[0] <= n.t * 1000 + 1e-6) tempoIndex++;
        n.railBeat = 60 / (chart.bpm?.[tempoIndex]?.[1] ?? 120);
        chart.maxRailBeat = Math.max(chart.maxRailBeat, n.railBeat);
        prepareRail(n, sections, chart.railMarkers);
        const id = n.t + "|" + n.key;
        const paths = chart.paths[n.shapes.at(-1)];
        if (paths?.length) {
          const path = paths[Math.floor(paths.length / 2)],
            last = path.at(-1),
            prev = path.at(-2);
          n.lastPoint = last;
          n.exitAngle = Math.atan2(last[1] - prev[1], last[0] - prev[0]);
        }
        const list = launches.get(id) || [];
        list.push(n);
        launches.set(id, list);
      } else if (n.each && n.key && !n.kind.startsWith("touch")) {
        const id = n.t + "|" + n.hs,
          list = groups.get(id) || [];
        list.push(n);
        groups.set(id, list);
      }
    }
    for (const list of groups.values()) {
      const keys = [...new Map(list.map((n) => [n.key, n])).values()].sort(
        (a, b) => a.key - b.key,
      );
      if (keys.length > 1) for (const n of list) n.eachGroup = keys;
    }
    for (const n of chart.notes)
      if (n.kind === "star") {
        const slides = launches.get(n.t + "|" + n.key) || [];
        n.doubleStar = slides.length > 1;
        // Cue the fastest opening segment at this key. One playfield diameter
        // of travel corresponds to one turn, independent of the launch wait.
        let fastest = 0;
        for (const slide of slides) {
          const distance = pathDistances.get(slide.shapes[0]);
          if (distance && slide.lengths[0] > 0)
            fastest = Math.max(fastest, distance / slide.lengths[0]);
        }
        n.spin = fastest ? Math.min(8 * Math.PI, fastest * 2 * Math.PI / 480) : 4;
      }
    // Use release times for Touch Holds. The gap only shapes the opening
    // animation; a subsequent successful hit still determines the actual cut.
    const fireworks = chart.notes.filter(n => n.firework).sort((a, b) => a.end - b.end);
    fireworks.forEach((n, i) => {
      n.fireworkGap = Math.min(
        n.end - (fireworks[i - 1]?.end ?? -Infinity),
        (fireworks[i + 1]?.end ?? Infinity) - n.end,
      );
    });
    chart.combos = chart.notes.map((n) => n.end).sort((a, b) => a - b);
    setStart(chart, chart.start);
    return chart;
  }

  function setStart(chart, start) {
    chart.start = start;
    chart.bins = Array(160).fill(0);
    for (const n of chart.notes) {
      const i = clamp(
        Math.floor(
          ((n.t - chart.start) /
            Math.max(0.001, chart.duration - chart.start)) *
            160,
        ),
        0,
        159,
      );
      chart.bins[i]++;
    }
  }

  // Early rails can enter the view before their heads, even at SONIC.
  function lookAhead(chart, outer, touch, timing) {
    return Math.max(outer / chart.minHs, touch / chart.minHs,
      0.7 * outer / chart.minHs - timing * chart.maxRailBeat);
  }
  function firstAppearance(chart, flow, touchFlow, timing = 0) {
    const outer = ClassicMotion.outerLead(flow);
    const touch = ClassicMotion.touchLead(touchFlow || flow);
    const horizon = lookAhead(chart, outer, touch, timing);
    let first = Infinity;
    for (const n of chart.notes) {
      if (n.t - horizon >= first) break;
      first = Math.min(first, n.t - (n.kind.startsWith("touch") ? touch : outer) / n.hs);
      if (n.kind === "slide") first = Math.min(first, railStart(n, outer / n.hs, timing));
    }
    return first;
  }
  // Time to impact is in chart seconds. Convert to real seconds for both
  // skins, including hold tails, simultaneous arcs and Touch approach.
  function setPlaybackRate(chart, speed) {
    if (chart.motionRate === speed) return;
    chart.motionRate = speed;
    chart.minHs = Infinity;
    for (const n of chart.notes) {
      n.baseHs ??= n.hs;
      n.hs = n.baseHs / speed;
      chart.minHs = Math.min(chart.minHs, n.hs);
    }
  }
  return { render, timeline, prepare, sideDecor, setStart, firstAppearance, setPlaybackRate,
    fieldScale, outerKey };
})();
