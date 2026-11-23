// Realistic modern office backdrop for Three.js (r16x) behind a TalkingHead avatar.
// Units are metres; avatar stands near (0, 0, 0) facing +z, back wall at z = -2.2.
// Key chest-up / head-only framing zone behind avatar: x in [-1.5, 1.5], y in [1.0, 2.3].

import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { mergeGeometries } from "three/addons/utils/BufferGeometryUtils.js";
import { ROOM_BRIGHTNESS } from "./room.js";

export { ROOM_BRIGHTNESS };

export const OFFICE_COLORS = {
  wall: 0xd8dce0,          // warm light plaster
  wallShadow: 0xb7bec6,    // subtle vertical gradient / cove tint
  accentWood: 0x9c7652,    // warm light oak slats
  accentBacking: 0x2f363d, // dark acoustic felt backing behind slats
  trim: 0xe6e9ec,
  floor: 0x6d7278,         // woven commercial carpet
  desk: 0xb48c64,          // light oak desk top
  metalDark: 0x282b30,     // dark grey powder-coated metal
  metalSilver: 0x8d939b,
  shelf: 0x544233,
  books: [0x8b3a3a, 0x355c75, 0xc89b4b, 0x3f6b52, 0x5a4e73, 0xb8bec4],
  chair: 0x363b42,         // slate-charcoal fabric upholstery
  screenBezel: 0x181a1e,
  screenGlow: 0x6b9ac4,
  windowSky: 0xe4f1ff,
  windowGlow: 0xfff4de,
  blinds: 0xefefe9,
  plant: 0x3c6e47,
  plantLight: 0x588c5e,
  pot: 0xd8d3ca,
  whiteboard: 0xf4f5f6,
  clockFace: 0xf5f5f2,
  clockAccent: 0xb83a2d,
};

// Deterministic PRNG so procedural textures and book layouts stay crisp and consistent
function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Every visible material goes through mat() so avatar_th.js can rescale .color cleanly
// while respecting ROOM_BRIGHTNESS and keeping studio env reflections subtle.
const mat = (color, opts = {}) =>
  new THREE.MeshStandardMaterial({
    roughness: 0.85,
    metalness: 0,
    envMapIntensity: 0.22,
    ...opts,
    color: new THREE.Color(color).multiplyScalar(ROOM_BRIGHTNESS),
  });

function box(w, h, d, color, x, y, z, opts) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat(color, opts));
  m.position.set(x, y, z);
  return m;
}

function rounded(w, h, d, r, color, x, y, z, opts, segs = 3) {
  const m = new THREE.Mesh(new RoundedBoxGeometry(w, h, d, segs, r), mat(color, opts));
  m.position.set(x, y, z);
  return m;
}

// Normalize geometries before merging; keep uv so textured merged meshes retain UVs
function prepForMerge(geom) {
  const g = geom.index ? geom.toNonIndexed() : geom.clone();
  if (!g.getAttribute("normal")) g.computeVertexNormals();
  for (const name of Object.keys(g.attributes)) {
    if (name !== "position" && name !== "normal" && name !== "uv") g.deleteAttribute(name);
  }
  return g;
}

function mergeList(geometries) {
  const prepped = geometries.map(prepForMerge);
  const merged = mergeGeometries(prepped, false);
  prepped.forEach((g) => g.dispose());
  return merged;
}

// Plaster texture with fine multi-scale noise and subtle vertical shading near floor & ceiling
function plasterTexture(baseHex, shadeHex, seed = 101) {
  const size = 512;
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d");
  const rnd = mulberry32(seed);

  const vGrad = g.createLinearGradient(0, 0, 0, size);
  const baseCol = new THREE.Color(baseHex);
  const shadeCol = new THREE.Color(shadeHex);
  const midCol = baseCol.clone().lerp(shadeCol, 0.12);
  vGrad.addColorStop(0.0, `#${shadeCol.clone().lerp(baseCol, 0.35).getHexString()}`);
  vGrad.addColorStop(0.14, `#${midCol.getHexString()}`);
  vGrad.addColorStop(0.5, `#${baseCol.getHexString()}`);
  vGrad.addColorStop(0.86, `#${midCol.getHexString()}`);
  vGrad.addColorStop(1.0, `#${shadeCol.clone().lerp(baseCol, 0.25).getHexString()}`);
  g.fillStyle = vGrad;
  g.fillRect(0, 0, size, size);

  // Subtle plaster trowel mottling
  for (let i = 0; i < 420; i++) {
    const x = rnd() * size;
    const y = rnd() * size;
    const r = 10 + rnd() * 34;
    const light = rnd() > 0.5;
    const gr = g.createRadialGradient(x, y, 1, x, y, r);
    gr.addColorStop(0, light ? "rgba(255,255,255,0.032)" : "rgba(25,30,38,0.035)");
    gr.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = gr;
    g.beginPath();
    g.arc(x, y, r, 0, Math.PI * 2);
    g.fill();
  }

  // Fine mineral grain
  const img = g.getImageData(0, 0, size, size);
  const d = img.data;
  for (let i = 0; i < d.length; i += 4) {
    const n = (rnd() - 0.5) * 11;
    d[i] = Math.min(255, Math.max(0, d[i] + n));
    d[i + 1] = Math.min(255, Math.max(0, d[i + 1] + n));
    d[i + 2] = Math.min(255, Math.max(0, d[i + 2] + n));
  }
  g.putImageData(img, 0, 0);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.ClampToEdgeWrapping;
  return tex;
}

// Woven carpet texture (512px) with subtle warp/weft micro-variation
function carpetTexture() {
  const size = 512;
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d");
  const rnd = mulberry32(202);

  g.fillStyle = "#cfd3d8";
  g.fillRect(0, 0, size, size);

  for (let y = 0; y < size; y += 4) {
    for (let x = 0; x < size; x += 4) {
      const checker = ((x + y) >> 2) & 1;
      const delta = (rnd() - 0.5) * 26 + (checker ? 5 : -5);
      const v = Math.min(255, Math.max(150, 206 + delta)) | 0;
      g.fillStyle = `rgb(${v - 2},${v},${v + 3})`;
      g.fillRect(x, y, 4, 4);
    }
  }

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(8, 8);
  return tex;
}

// Organic wood grain texture (varied grain lines + subtle knots, avoiding uniform stripes)
function woodGrainTexture(baseHex, seed = 303) {
  const size = 512;
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d");
  const rnd = mulberry32(seed);

  const col = new THREE.Color(baseHex);
  const dark = col.clone().multiplyScalar(0.72).getHexString();
  const light = col.clone().lerp(new THREE.Color(0xffffff), 0.16).getHexString();
  g.fillStyle = `#${col.getHexString()}`;
  g.fillRect(0, 0, size, size);

  const knotX = size * (0.25 + rnd() * 0.5);
  const knotY = size * (0.2 + rnd() * 0.6);

  for (let i = 0; i < 110; i++) {
    const y0 = (i / 110) * size + (rnd() - 0.5) * 6;
    const isDark = rnd() > 0.35;
    g.strokeStyle = isDark ? `#${dark}` : `#${light}`;
    g.globalAlpha = 0.06 + rnd() * 0.11;
    g.lineWidth = 0.8 + rnd() * 2.2;
    g.beginPath();
    for (let x = 0; x <= size; x += 16) {
      const wave = Math.sin(x * 0.012 + i * 0.45) * 3.5 + Math.cos(x * 0.029 - i * 0.2) * 1.6;
      const dx = x - knotX;
      const dy = y0 - knotY;
      const dist = Math.hypot(dx, dy);
      const knotPull = dist < 75 ? (1 - dist / 75) * 11 * Math.sign(dy || 1) : 0;
      const py = y0 + wave + knotPull;
      if (x === 0) g.moveTo(x, py);
      else g.lineTo(x, py);
    }
    g.stroke();
  }

  g.globalAlpha = 0.12;
  g.strokeStyle = `#${dark}`;
  g.lineWidth = 1.5;
  g.beginPath();
  g.ellipse(knotX, knotY, 16, 5.5, (rnd() - 0.5) * 0.25, 0, Math.PI * 2);
  g.stroke();
  g.globalAlpha = 1;

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  return tex;
}

// Dim, calm abstract desktop wallpaper drawn on canvas for the monitor screen
function monitorWallpaperTexture() {
  const w = 512;
  const h = 288;
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const g = c.getContext("2d");

  const bg = g.createLinearGradient(0, 0, w, h);
  bg.addColorStop(0, "#1d2b3a");
  bg.addColorStop(0.55, "#273c4e");
  bg.addColorStop(1, "#1a242f");
  g.fillStyle = bg;
  g.fillRect(0, 0, w, h);

  g.fillStyle = "rgba(122, 168, 204, 0.14)";
  g.beginPath();
  g.moveTo(0, h * 0.68);
  g.quadraticCurveTo(w * 0.35, h * 0.46, w * 0.7, h * 0.64);
  g.quadraticCurveTo(w * 0.88, h * 0.73, w, h * 0.56);
  g.lineTo(w, h);
  g.lineTo(0, h);
  g.closePath();
  g.fill();

  g.fillStyle = "rgba(235, 244, 250, 0.08)";
  g.fillRect(36, 36, 150, 96);
  g.fillRect(204, 52, 118, 72);
  g.fillStyle = "rgba(155, 198, 226, 0.16)";
  g.fillRect(48, 52, 90, 8);
  g.fillRect(48, 68, 122, 5);
  g.fillRect(48, 80, 100, 5);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

// Transparent fake-AO plane: linear falloff along +Y so wall/ceiling/corner seams ground naturally
function linearAoPlane(width, height, opacity = 0.34) {
  const c = document.createElement("canvas");
  c.width = 64;
  c.height = 128;
  const g = c.getContext("2d");
  const grad = g.createLinearGradient(0, 128, 0, 0);
  grad.addColorStop(0, `rgba(12, 15, 20, ${opacity})`);
  grad.addColorStop(0.45, `rgba(12, 15, 20, ${(opacity * 0.32).toFixed(3)})`);
  grad.addColorStop(1, "rgba(12, 15, 20, 0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, 64, 128);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return new THREE.Mesh(
    new THREE.PlaneGeometry(width, height),
    new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, color: 0xffffff })
  );
}

// Soft radial shadow / contact AO patch on the floor under furniture or the avatar
function radialAoPlane(width, depth, opacity = 0.42) {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  const grad = g.createRadialGradient(64, 64, 6, 64, 64, 62);
  grad.addColorStop(0, `rgba(10, 13, 18, ${opacity})`);
  grad.addColorStop(0.55, `rgba(10, 13, 18, ${(opacity * 0.35).toFixed(3)})`);
  grad.addColorStop(1, "rgba(10, 13, 18, 0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 128);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const m = new THREE.Mesh(
    new THREE.PlaneGeometry(width, depth),
    new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, color: 0xffffff })
  );
  m.rotation.x = -Math.PI / 2;
  return m;
}

// Additive soft daylight patch cast onto wall or floor from the window
function lightPatchPlane(width, height, hex = 0xfff3dc, opacity = 0.16) {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  const col = new THREE.Color(hex);
  const r = (col.r * 255) | 0;
  const grn = (col.g * 255) | 0;
  const b = (col.b * 255) | 0;
  const grad = g.createRadialGradient(64, 64, 8, 64, 64, 62);
  grad.addColorStop(0, `rgba(${r},${grn},${b},${opacity})`);
  grad.addColorStop(0.6, `rgba(${r},${grn},${b},${(opacity * 0.4).toFixed(3)})`);
  grad.addColorStop(1, `rgba(${r},${grn},${b},0)`);
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 128);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return new THREE.Mesh(
    new THREE.PlaneGeometry(width, height),
    new THREE.MeshBasicMaterial({
      map: tex,
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.DoubleSide,
      color: 0xffffff,
    })
  );
}

// Textured slatted wood + dark acoustic backing accent panel behind the avatar
function accentSlatPanel(x, y, z, woodTex) {
  const C = OFFICE_COLORS;
  const group = new THREE.Group();
  const panelW = 2.5;
  const panelH = 2.75;

  group.add(rounded(panelW, panelH, 0.025, 0.008, C.accentBacking, 0, 0, 0, { roughness: 0.94 }, 2));

  // Merge vertical bevelled slats into a single geometry while preserving UVs for wood grain
  const slatCount = 26;
  const pitch = panelW / slatCount;
  const slatW = pitch * 0.62;
  const slatD = 0.022;
  const slatGeoms = [];
  for (let i = 0; i < slatCount; i++) {
    const sx = -panelW / 2 + pitch * (i + 0.5);
    const sg = new RoundedBoxGeometry(slatW, panelH - 0.04, slatD, 2, 0.004);
    sg.translate(sx, 0, 0.021);
    slatGeoms.push(sg);
  }
  const mergedSlats = mergeList(slatGeoms);
  slatGeoms.forEach((g) => g.dispose());
  group.add(new THREE.Mesh(mergedSlats, mat(C.accentWood, { map: woodTex, roughness: 0.65 })));

  group.add(box(panelW + 0.02, 0.02, 0.036, C.metalDark, 0, panelH / 2, 0.012, { roughness: 0.5, metalness: 0.4 }));
  group.add(box(panelW + 0.02, 0.02, 0.036, C.metalDark, 0, -panelH / 2, 0.012, { roughness: 0.5, metalness: 0.4 }));

  group.position.set(x, y, z);
  return group;
}

function desk(x, z, woodTex, deskLight) {
  const C = OFFICE_COLORS;
  const g = new THREE.Group();

  g.add(rounded(1.62, 0.045, 0.78, 0.012, C.desk, 0, 0.74, 0, { map: woodTex, roughness: 0.55 }, 3));

  for (const sx of [-1, 1]) {
    g.add(rounded(0.05, 0.72, 0.68, 0.008, C.metalDark, sx * 0.74, 0.36, 0, { metalness: 0.55, roughness: 0.38 }, 2));
    g.add(rounded(0.04, 0.03, 0.68, 0.006, C.metalDark, sx * 0.74, 0.02, 0, { metalness: 0.55, roughness: 0.4 }, 2));
  }
  g.add(box(1.42, 0.24, 0.018, C.metalDark, 0, 0.58, -0.28, { metalness: 0.45, roughness: 0.45 }));

  // Matte black monitor with canvas wallpaper & subtle glow
  g.add(rounded(0.26, 0.014, 0.19, 0.004, C.screenBezel, 0.14, 0.768, -0.2, { roughness: 0.4, metalness: 0.3 }, 2));
  g.add(box(0.055, 0.24, 0.045, C.screenBezel, 0.14, 0.89, -0.22, { roughness: 0.4, metalness: 0.3 }));
  g.add(rounded(0.72, 0.43, 0.028, 0.01, C.screenBezel, 0.14, 1.18, -0.18, { roughness: 0.35, metalness: 0.2 }, 3));

  const wallpaper = monitorWallpaperTexture();
  const screenMat = mat(0xffffff, {
    map: wallpaper,
    emissive: C.screenGlow,
    emissiveMap: wallpaper,
    emissiveIntensity: 0.32,
    roughness: 0.28,
  });
  const screenMesh = new THREE.Mesh(new THREE.PlaneGeometry(0.67, 0.38), screenMat);
  screenMesh.position.set(0.14, 1.18, -0.165);
  g.add(screenMesh);

  g.add(rounded(0.35, 0.018, 0.24, 0.006, C.metalSilver, -0.44, 0.772, 0.05, { metalness: 0.65, roughness: 0.32 }, 2));
  const mug = new THREE.Mesh(new THREE.CylinderGeometry(0.038, 0.034, 0.09, 20), mat(0xf2ede4, { roughness: 0.38 }));
  mug.position.set(-0.6, 0.808, -0.14);
  g.add(mug);

  const lampBase = new THREE.Mesh(new THREE.CylinderGeometry(0.075, 0.085, 0.02, 24), mat(C.metalDark, { roughness: 0.4, metalness: 0.5 }));
  lampBase.position.set(0.65, 0.772, -0.2);
  g.add(lampBase);
  const arm = rounded(0.02, 0.38, 0.02, 0.005, C.metalDark, 0.62, 0.95, -0.2, { roughness: 0.4, metalness: 0.5 }, 2);
  arm.rotation.z = 0.24;
  g.add(arm);
  const shade = new THREE.Mesh(
    new THREE.CylinderGeometry(0.045, 0.095, 0.11, 24, 1, true),
    mat(C.metalDark, { emissive: 0xffdfad, emissiveIntensity: 0.45, roughness: 0.4, metalness: 0.35, side: THREE.DoubleSide })
  );
  shade.position.set(0.53, 1.12, -0.2);
  shade.rotation.z = 0.85;
  g.add(shade);

  if (deskLight) {
    deskLight.position.set(0.48, 1.04, -0.14);
    g.add(deskLight);
  }

  const ao = radialAoPlane(1.85, 1.0, 0.34);
  ao.position.set(0, 0.002, 0);
  g.add(ao);

  g.position.set(x, 0, z);
  return g;
}

// Fabric office chair with bevelled cushion, curved backrest, armrests and 5-star base
function chair(x, z) {
  const C = OFFICE_COLORS;
  const g = new THREE.Group();
  const fabric = { roughness: 0.92, metalness: 0 };

  g.add(rounded(0.5, 0.085, 0.48, 0.032, C.chair, 0, 0.47, 0, fabric, 4));
  const back = rounded(0.46, 0.54, 0.065, 0.032, C.chair, 0, 0.81, -0.22, fabric, 4);
  back.rotation.x = -0.12;
  g.add(back);

  for (const sx of [-1, 1]) {
    g.add(box(0.03, 0.19, 0.03, C.metalDark, sx * 0.26, 0.58, -0.02, { metalness: 0.5, roughness: 0.4 }));
    g.add(rounded(0.055, 0.025, 0.26, 0.008, C.metalDark, sx * 0.26, 0.68, -0.02, { roughness: 0.5 }, 2));
  }

  const post = new THREE.Mesh(
    new THREE.CylinderGeometry(0.024, 0.028, 0.36, 16),
    mat(C.metalSilver, { metalness: 0.72, roughness: 0.28 })
  );
  post.position.y = 0.25;
  g.add(post);

  const legGeoms = [];
  for (let i = 0; i < 5; i++) {
    const a = (i / 5) * Math.PI * 2;
    const lg = new RoundedBoxGeometry(0.28, 0.026, 0.038, 2, 0.006);
    lg.rotateY(a + Math.PI / 2);
    lg.translate(Math.sin(a) * 0.14, 0.065, Math.cos(a) * 0.14);
    legGeoms.push(lg);
  }
  const legsMerged = mergeList(legGeoms);
  legGeoms.forEach((lg) => lg.dispose());
  g.add(new THREE.Mesh(legsMerged, mat(C.metalDark, { metalness: 0.55, roughness: 0.42 })));

  const ao = radialAoPlane(0.75, 0.75, 0.32);
  ao.position.set(0, 0.002, 0);
  g.add(ao);

  g.rotation.y = 0.48;
  g.position.set(x, 0, z);
  return g;
}

// Curved double-sided leaf blade geometry (tapered & arched)
function makeLeafGeometry(length = 0.22, width = 0.075, arch = 0.035) {
  const segW = 4;
  const segL = 8;
  const geom = new THREE.PlaneGeometry(width, length, segW, segL);
  geom.translate(0, length / 2, 0);
  const pos = geom.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const px = pos.getX(i);
    const py = pos.getY(i);
    const t = Math.max(0, Math.min(1, py / length));
    const widthProfile = Math.sin(Math.pow(t, 0.72) * Math.PI);
    const vCup = (1 - Math.abs(px / (width * 0.5 || 1))) * 0.008 * widthProfile;
    const pz = Math.sin(t * Math.PI) * arch + t * t * arch * 0.45 + vCup;
    pos.setXYZ(i, px * (0.18 + 0.82 * widthProfile), py, pz);
  }
  geom.computeVertexNormals();
  return geom;
}

// Bookshelf with bevelled shelves, varied book heights/tilts, and small objects (plant, box, frame)
function bookshelf(x, z, woodTex) {
  const C = OFFICE_COLORS;
  const g = new THREE.Group();
  const W = 1.02;
  const H = 1.88;
  const D = 0.32;
  const shelfMatOpts = { map: woodTex, roughness: 0.65 };

  g.add(box(W, H, 0.018, C.shelf, 0, H / 2, -D / 2 + 0.009, shelfMatOpts));
  g.add(rounded(0.03, H, D, 0.006, C.shelf, -W / 2 + 0.015, H / 2, 0, shelfMatOpts, 2));
  g.add(rounded(0.03, H, D, 0.006, C.shelf, W / 2 - 0.015, H / 2, 0, shelfMatOpts, 2));

  const rnd = mulberry32(404);
  const leafGeom = makeLeafGeometry(0.11, 0.042, 0.02);

  for (let s = 0; s < 5; s++) {
    const sy = 0.04 + s * 0.445;
    g.add(rounded(W - 0.02, 0.026, D, 0.005, C.shelf, 0, sy, 0, shelfMatOpts, 2));

    if (s === 1) {
      g.add(rounded(0.28, 0.18, 0.24, 0.01, C.pot, -0.26, sy + 0.103, 0.01, { roughness: 0.75 }, 2));
      const frame = new THREE.Group();
      frame.add(box(0.18, 0.22, 0.018, C.metalDark, 0, 0.11, 0, { roughness: 0.45, metalness: 0.4 }));
      frame.add(box(0.145, 0.185, 0.004, 0xe9e4dc, 0, 0.11, 0.01, { roughness: 0.7 }));
      frame.add(box(0.1, 0.07, 0.003, C.screenGlow, 0, 0.13, 0.013, { roughness: 0.6 }));
      frame.position.set(0.24, sy + 0.013, 0.02);
      frame.rotation.x = -0.14;
      frame.rotation.y = -0.22;
      g.add(frame);
      continue;
    }

    if (s === 4) {
      const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.085, 0.068, 0.14, 18), mat(C.pot, { roughness: 0.6 }));
      pot.position.set(0.26, sy + 0.083, 0.01);
      g.add(pot);
      for (let i = 0; i < 10; i++) {
        const a = (i / 10) * Math.PI * 2;
        const leaf = new THREE.Mesh(leafGeom, mat(i % 2 === 0 ? C.plant : C.plantLight, { roughness: 0.65, side: THREE.DoubleSide }));
        leaf.position.set(0.26 + Math.sin(a) * 0.025, sy + 0.15 + (i % 3) * 0.02, 0.01 + Math.cos(a) * 0.025);
        leaf.rotation.order = "YXZ";
        leaf.rotation.y = a;
        leaf.rotation.x = 0.45 + (i % 3) * 0.22;
        g.add(leaf);
      }
      continue;
    }

    let bx = -W / 2 + 0.045;
    while (bx < W / 2 - 0.1) {
      if (rnd() < 0.14) {
        bx += 0.11;
        continue;
      }
      const bw = 0.028 + rnd() * 0.036;
      const bh = 0.21 + rnd() * 0.13;
      const bd = 0.2 + rnd() * 0.04;
      const col = C.books[Math.floor(rnd() * C.books.length)];
      const book = rounded(bw, bh, bd, 0.004, col, bx + bw / 2, sy + 0.013 + bh / 2, 0.008, { roughness: 0.78 }, 2);
      if (rnd() < 0.14) {
        book.rotation.z = (rnd() > 0.5 ? 1 : -1) * (0.09 + rnd() * 0.09);
        book.position.y += 0.008;
      }
      g.add(book);
      bx += bw + 0.004;
    }
  }

  const ao = radialAoPlane(W + 0.14, D + 0.25, 0.35);
  ao.position.set(0, 0.002, 0.04);
  g.add(ao);

  g.position.set(x, 0, z);
  return g;
}

// Window with merged blind slats and soft daylight glow plane
function windowWithBlinds(x, y, z) {
  const C = OFFICE_COLORS;
  const g = new THREE.Group();
  const W = 1.25;
  const H = 1.35;

  g.add(box(W, H, 0.016, C.windowSky, 0, 0, -0.01, { emissive: C.windowSky, emissiveIntensity: 0.65, roughness: 0.2 }));
  const glowPlane = new THREE.Mesh(
    new THREE.PlaneGeometry(W * 1.06, H * 1.06),
    new THREE.MeshBasicMaterial({
      color: C.windowGlow,
      transparent: true,
      opacity: 0.22,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.DoubleSide,
    })
  );
  glowPlane.position.set(0, 0, 0.015);
  g.add(glowPlane);

  const slatCount = 20;
  const slatGeoms = [];
  for (let i = 0; i < slatCount; i++) {
    const sy = H / 2 - 0.05 - i * ((H - 0.1) / (slatCount - 1));
    const sg = new RoundedBoxGeometry(W - 0.04, 0.042, 0.004, 1, 0.0015);
    sg.rotateX(0.58);
    sg.translate(0, sy, 0.036);
    slatGeoms.push(sg);
  }
  const mergedSlats = mergeList(slatGeoms);
  slatGeoms.forEach((sg) => sg.dispose());
  g.add(new THREE.Mesh(mergedSlats, mat(C.blinds, { roughness: 0.55, side: THREE.DoubleSide })));

  g.add(box(W + 0.12, 0.055, 0.06, C.trim, 0, H / 2 + 0.01, 0.02, { roughness: 0.65 }));
  g.add(box(W + 0.12, 0.055, 0.11, C.trim, 0, -H / 2 - 0.01, 0.04, { roughness: 0.65 }));
  g.add(box(0.055, H, 0.06, C.trim, -W / 2 - 0.01, 0, 0.02, { roughness: 0.65 }));
  g.add(box(0.055, H, 0.06, C.trim, W / 2 + 0.01, 0, 0.02, { roughness: 0.65 }));

  g.position.set(x, y, z);
  return g;
}

// Floor plant with curved, double-sided leaves of varying angles and lengths
function floorPlant(x, z) {
  const C = OFFICE_COLORS;
  const g = new THREE.Group();

  const pot = new THREE.Mesh(
    new THREE.CylinderGeometry(0.18, 0.14, 0.42, 24),
    mat(C.pot, { roughness: 0.58 })
  );
  pot.position.y = 0.21;
  g.add(pot);

  const soil = new THREE.Mesh(new THREE.CylinderGeometry(0.165, 0.165, 0.02, 20), mat(0x2d241c, { roughness: 0.95 }));
  soil.position.y = 0.41;
  g.add(soil);

  const rnd = mulberry32(505);
  const leafSizes = [
    makeLeafGeometry(0.32, 0.11, 0.06),
    makeLeafGeometry(0.26, 0.09, 0.048),
    makeLeafGeometry(0.21, 0.075, 0.036),
  ];

  const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.018, 0.024, 0.58, 12), mat(0x4a3b2c, { roughness: 0.85 }));
  stem.position.y = 0.68;
  g.add(stem);

  for (let i = 0; i < 22; i++) {
    const tier = i / 22;
    const angle = i * 2.39996 + (rnd() - 0.5) * 0.25;
    const radius = 0.02 + tier * 0.07;
    const baseY = 0.48 + tier * 0.62;
    const tilt = 0.35 + (1 - tier) * 0.55 + (rnd() - 0.5) * 0.15;
    const geom = leafSizes[i % leafSizes.length];
    const leafMat = mat(i % 3 === 0 ? C.plantLight : C.plant, {
      roughness: 0.62,
      side: THREE.DoubleSide,
    });
    const leaf = new THREE.Mesh(geom, leafMat);
    leaf.position.set(Math.sin(angle) * radius, baseY, Math.cos(angle) * radius);
    leaf.rotation.order = "YXZ";
    leaf.rotation.y = angle;
    leaf.rotation.x = tilt;
    g.add(leaf);
  }

  const ao = radialAoPlane(0.68, 0.68, 0.36);
  ao.position.set(0, 0.002, 0);
  g.add(ao);

  g.position.set(x, 0, z);
  return g;
}

// Working wall clock with thin metal bezel and live hour, minute, second hands
function clock(x, y, z) {
  const C = OFFICE_COLORS;
  const g = new THREE.Group();
  const R = 0.165;

  const face = new THREE.Mesh(new THREE.CylinderGeometry(R, R, 0.024, 48), mat(C.clockFace, { roughness: 0.42 }));
  face.rotation.x = Math.PI / 2;
  g.add(face);

  const bezel = new THREE.Mesh(new THREE.TorusGeometry(R, 0.008, 12, 48), mat(C.metalDark, { roughness: 0.35, metalness: 0.6 }));
  bezel.position.z = 0.006;
  g.add(bezel);

  for (let i = 0; i < 12; i++) {
    const major = i % 3 === 0;
    const a = (i / 12) * Math.PI * 2;
    const r = R - (major ? 0.028 : 0.02);
    const tick = box(major ? 0.01 : 0.006, major ? 0.032 : 0.018, 0.003, C.metalDark, Math.sin(a) * r, Math.cos(a) * r, 0.014);
    tick.rotation.z = -a;
    g.add(tick);
  }

  const hand = (w, len, color, zOff) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, len, 0.003), mat(color, { roughness: 0.5 }));
    m.geometry.translate(0, len / 2 - 0.018, 0);
    m.position.z = zOff;
    g.add(m);
    return m;
  };

  const hours = hand(0.014, 0.09, C.metalDark, 0.017);
  const minutes = hand(0.01, 0.132, C.metalDark, 0.02);
  const seconds = hand(0.0035, 0.142, C.clockAccent, 0.023);

  const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.01, 0.01, 0.008, 16), mat(C.clockAccent, { roughness: 0.4 }));
  cap.rotation.x = Math.PI / 2;
  cap.position.z = 0.025;
  g.add(cap);

  face.onBeforeRender = () => {
    const now = new Date();
    const s = now.getSeconds() + now.getMilliseconds() / 1000;
    const m = now.getMinutes() + s / 60;
    const h = (now.getHours() % 12) + m / 60;
    seconds.rotation.z = -(s / 60) * Math.PI * 2;
    minutes.rotation.z = -(m / 60) * Math.PI * 2;
    hours.rotation.z = -(h / 12) * Math.PI * 2;
  };

  g.position.set(x, y, z);
  return g;
}

// Hand-drawn marker writing on a glossy board, with faint ghosting from old erased notes
function whiteboardTexture(seed = 606) {
  const w = 1024;
  const h = 680;
  // Drawn in a 1024x680 space onto a square power-of-two canvas, so mipmaps stay clean
  const c = document.createElement("canvas");
  c.width = c.height = 1024;
  const g = c.getContext("2d");
  g.scale(1024 / w, 1024 / h);
  const rnd = mulberry32(seed);

  g.fillStyle = "#f4f5f6";
  g.fillRect(0, 0, w, h);

  // Ghosting: soft grey smears left behind by erasing
  for (let i = 0; i < 14; i++) {
    const x = rnd() * w;
    const y = rnd() * h;
    const r = 60 + rnd() * 140;
    const gr = g.createRadialGradient(x, y, 4, x, y, r);
    gr.addColorStop(0, "rgba(120,130,140,0.05)");
    gr.addColorStop(1, "rgba(120,130,140,0)");
    g.fillStyle = gr;
    g.fillRect(x - r, y - r, r * 2, r * 2);
  }

  g.lineCap = "round";
  g.lineJoin = "round";
  const jitter = (v, a) => v + (rnd() - 0.5) * a;

  // A wobbly marker stroke through the given points
  const stroke = (pts, color, width, alpha = 0.9) => {
    g.strokeStyle = color;
    g.globalAlpha = alpha;
    g.lineWidth = width;
    g.beginPath();
    pts.forEach(([x, y], i) => (i ? g.lineTo(jitter(x, 2), jitter(y, 2)) : g.moveTo(x, y)));
    g.stroke();
    g.globalAlpha = 1;
  };

  // Scribbled "handwriting": a run of small loops and humps that reads as words from a distance
  const scribble = (x0, y0, len, color, size = 18, width = 4) => {
    let x = x0;
    while (x < x0 + len) {
      const word = 30 + rnd() * 70;
      const pts = [];
      for (let t = 0; t <= word; t += 5) {
        const up = Math.sin((t / word) * Math.PI * (3 + Math.floor(rnd() * 3)));
        pts.push([x + t, y0 - Math.abs(up) * size * (0.5 + rnd() * 0.5)]);
      }
      stroke(pts, color, width);
      x += word + 14 + rnd() * 10;
    }
  };

  const blue = "#22508a";
  const red = "#b0302a";
  const black = "#23262b";
  const green = "#2e6e45";

  // Heading, underlined
  scribble(70, 95, 330, black, 30, 6);
  stroke([[66, 118], [260, 114], [420, 120]], black, 4);

  // Bullet list
  for (let i = 0; i < 4; i++) {
    const y = 185 + i * 62;
    g.fillStyle = blue;
    g.beginPath();
    g.arc(84, y - 8, 6, 0, Math.PI * 2);
    g.fill();
    scribble(108, y, 160 + rnd() * 150, blue, 20, 4);
  }
  // One item circled in red, with an arrow pointing at it
  g.strokeStyle = red;
  g.lineWidth = 4;
  g.globalAlpha = 0.85;
  g.beginPath();
  g.ellipse(225, 300, 150, 34, -0.03, 0.15, Math.PI * 2.05);
  g.stroke();
  g.globalAlpha = 1;
  stroke([[470, 420], [420, 360], [385, 325]], red, 4);
  stroke([[385, 325], [408, 330]], red, 4);
  stroke([[385, 325], [388, 348]], red, 4);
  scribble(430, 460, 120, red, 18, 4);

  // Hand-drawn bar chart with axes
  const ox = 620;
  const oy = 560;
  stroke([[ox, 230], [ox - 2, oy], [ox + 330, oy + 3]], black, 5);
  const bars = [90, 150, 205, 285];
  bars.forEach((bh, i) => {
    const bx = ox + 30 + i * 75;
    stroke([[bx, oy], [bx + 1, oy - bh], [bx + 46, oy - bh - 1], [bx + 47, oy]], green, 5);
    for (let k = 10; k < bh; k += 14) stroke([[bx + 4, oy - k + 9], [bx + 42, oy - k - 3]], green, 2.5, 0.55);
  });
  stroke([[ox + 40, oy - 120], [ox + 120, oy - 175], [ox + 200, oy - 230], [ox + 290, oy - 320]], red, 4);
  stroke([[ox + 290, oy - 320], [ox + 268, oy - 314]], red, 4);
  stroke([[ox + 290, oy - 320], [ox + 284, oy - 298]], red, 4);
  scribble(ox + 10, 200, 200, black, 20, 4);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

// Whiteboard: aluminium frame, glossy board, attached marker tray, soft shadow on the wall
function whiteboard(x, y, z) {
  const C = OFFICE_COLORS;
  const g = new THREE.Group();
  const W = 0.98;
  const H = 0.66;
  const F = 0.022; // frame profile width
  const frameOpts = { metalness: 0.6, roughness: 0.34, envMapIntensity: 0.35 };

  // Contact shadow on the wall so the board doesn't float
  const shadow = radialAoPlane(W + 0.2, H + 0.22, 0.3);
  shadow.rotation.x = 0;
  shadow.position.set(0.01, -0.025, -0.013);
  g.add(shadow);

  // Backing sits 4 mm behind the writing surface so the two never z-fight at a distance
  g.add(box(W, H, 0.01, C.trim, 0, 0, -0.006, { roughness: 0.8 }));
  const board = new THREE.Mesh(
    new THREE.PlaneGeometry(W - F * 2, H - F * 2),
    mat(0xffffff, { map: whiteboardTexture(), roughness: 0.24, envMapIntensity: 0.3 })
  );
  board.position.z = 0.003;
  g.add(board);

  g.add(rounded(W, F, 0.02, 0.004, C.metalSilver, 0, H / 2 - F / 2, 0.004, frameOpts, 2));
  g.add(rounded(W, F, 0.02, 0.004, C.metalSilver, 0, -H / 2 + F / 2, 0.004, frameOpts, 2));
  g.add(rounded(F, H - F * 2, 0.02, 0.004, C.metalSilver, -W / 2 + F / 2, 0, 0.004, frameOpts, 2));
  g.add(rounded(F, H - F * 2, 0.02, 0.004, C.metalSilver, W / 2 - F / 2, 0, 0.004, frameOpts, 2));

  // Tray fixed to the bottom of the frame, sticking out from the board
  const trayY = -H / 2 - 0.006;
  g.add(rounded(0.46, 0.014, 0.06, 0.004, C.metalSilver, 0.12, trayY, 0.03, frameOpts, 2));
  g.add(box(0.46, 0.016, 0.004, C.metalSilver, 0.12, trayY + 0.012, 0.058, frameOpts));

  // Markers lying in the tray, end to end, with a little eraser
  const markers = [[-0.03, C.metalDark], [0.1, 0x8b3a3a], [0.23, 0x355c75]];
  for (const [mx, mCol] of markers) {
    const body = new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.008, 0.1, 12), mat(0xe8e8e6, { roughness: 0.45 }));
    body.rotation.z = Math.PI / 2;
    body.position.set(mx, trayY + 0.015, 0.035);
    g.add(body);
    const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.0085, 0.0085, 0.028, 12), mat(mCol, { roughness: 0.4 }));
    cap.rotation.z = Math.PI / 2;
    cap.position.set(mx + 0.045, trayY + 0.015, 0.035);
    g.add(cap);
  }
  g.add(rounded(0.09, 0.028, 0.04, 0.006, C.metalDark, -0.1, trayY + 0.021, 0.034, { roughness: 0.9 }, 2));

  g.position.set(x, y, z);
  return g;
}

export function buildOffice() {
  const C = OFFICE_COLORS;
  const room = new THREE.Group();
  const WALL_Z = -2.2;
  const CEILING_Y = 3.2;

  const wallTex = plasterTexture(C.wall, C.wallShadow, 101);
  const woodTex = woodGrainTexture(C.desk, 303);

  // Floor
  const floor = new THREE.Mesh(
    new THREE.PlaneGeometry(11, 11),
    mat(C.floor, { map: carpetTexture(), roughness: 0.94 })
  );
  floor.rotation.x = -Math.PI / 2;
  room.add(floor);

  // Back & side plaster walls
  const wallOpts = { map: wallTex, roughness: 0.92 };
  room.add(box(11, CEILING_Y + 0.4, 0.1, C.wall, 0, (CEILING_Y + 0.4) / 2, WALL_Z - 0.05, wallOpts));
  const sideWall = (x) => box(0.1, CEILING_Y + 0.4, 7.5, C.wall, x, (CEILING_Y + 0.4) / 2, WALL_Z + 3.75, wallOpts);
  room.add(sideWall(-4.2), sideWall(4.2));

  // Ceiling with subtle shadow-gap cove trim
  const ceiling = new THREE.Mesh(new THREE.PlaneGeometry(11, 8), mat(C.trim, { roughness: 0.9 }));
  ceiling.rotation.x = Math.PI / 2;
  ceiling.position.set(0, CEILING_Y, WALL_Z + 3.5);
  room.add(ceiling);

  room.add(box(8.5, 0.03, 0.03, C.metalDark, 0, CEILING_Y - 0.02, WALL_Z + 0.015, { roughness: 0.7 }));
  room.add(box(8.5, 0.04, 0.045, C.trim, 0, CEILING_Y - 0.065, WALL_Z + 0.022, { roughness: 0.75 }));

  // Skirting baseboard
  room.add(box(8.5, 0.09, 0.022, C.trim, 0, 0.045, WALL_Z + 0.011, { roughness: 0.75 }));

  // Textured slatted wood accent panel behind the avatar
  room.add(accentSlatPanel(0, 1.62, WALL_Z + 0.012, woodTex));

  // Fake ambient occlusion along wall/floor, wall/ceiling, and wall corner seams
  const floorWallAo = linearAoPlane(8.4, 0.32, 0.34);
  floorWallAo.position.set(0, 0.16, WALL_Z + 0.03);
  room.add(floorWallAo);

  const ceilingWallAo = linearAoPlane(8.4, 0.24, 0.24);
  ceilingWallAo.rotation.z = Math.PI;
  ceilingWallAo.position.set(0, CEILING_Y - 0.14, WALL_Z + 0.03);
  room.add(ceilingWallAo);

  for (const sx of [-4.15, 4.15]) {
    const cornerAo = linearAoPlane(0.28, CEILING_Y, 0.25);
    cornerAo.rotation.z = sx < 0 ? -Math.PI / 2 : Math.PI / 2;
    cornerAo.position.set(sx + (sx < 0 ? 0.03 : -0.03), CEILING_Y / 2, WALL_Z + 0.03);
    room.add(cornerAo);
  }

  const avatarAo = radialAoPlane(0.85, 0.55, 0.36);
  avatarAo.position.set(0, 0.002, 0);
  room.add(avatarAo);

  // Single small local PointLight on the desk lamp
  const deskLampLight = new THREE.PointLight(0xffd9a6, 0.65, 2.4, 2);

  // Office furniture & props
  const winX = -3.05;
  const winY = 1.55;
  room.add(desk(1.75, WALL_Z + 0.52, woodTex, deskLampLight));
  room.add(chair(1.58, WALL_Z + 1.25));
  room.add(bookshelf(-1.82, WALL_Z + 0.2, woodTex));
  room.add(windowWithBlinds(winX, winY, WALL_Z + 0.01));
  room.add(floorPlant(-0.95, WALL_Z + 0.34));

  // Clock & whiteboard hung on the slatted panel
  // Hung flat on the slat panel (slat faces are at WALL_Z + 0.044)
  room.add(whiteboard(-0.68, 1.84, WALL_Z + 0.058));
  room.add(clock(0.62, 1.98, WALL_Z + 0.07));

  // Additive daylight spill patches added directly to room in room coordinates
  const wallPatch = lightPatchPlane(1.7, 1.65, 0xfff3dc, 0.14);
  wallPatch.position.set(winX + 0.55, winY - 0.1, WALL_Z + 0.04);
  room.add(wallPatch);

  const floorPatch = lightPatchPlane(1.5, 1.4, 0xfff3dc, 0.12);
  floorPatch.rotation.x = -Math.PI / 2;
  floorPatch.position.set(winX + 0.35, 0.004, WALL_Z + 0.9);
  room.add(floorPatch);

  return room;
}