// A simple 3D living room behind the avatar: wall, wooden floor, rug, couch, floor lamp, plant, window
// and a framed picture. Built from basic shapes (no downloads), and lit by the same lights as the avatar,
// so the two always match.
//
//   import { buildRoom } from "./room.js";
//   head.scene.add(buildRoom());
//
// The avatar stands at the origin facing +z (towards the camera). Units are metres.
// Colours are the easiest thing to change: see COLORS.

import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";

export const COLORS = {
  wall: 0xd9cbb8,      // warm beige
  skirting: 0xf2ece4,
  floor: 0x8a5a3b,     // oak
  rug: 0x6f7f8f,       // slate blue
  couch: 0x4b6b5d,     // sage green
  cushion: 0xc9a46a,   // mustard
  wood: 0x5a3a26,      // dark wood (legs, frame, table)
  lampShade: 0xfff2d6,
  metal: 0x2b2b2b,
  plant: 0x3f7a45,
  pot: 0xe9e4dc,
  window: 0xcfe6ff,    // daylight
  art: [0xc96f4a, 0x2f5d73, 0xe8c27a],
};

// envMapIntensity: how much of TalkingHead's built-in studio reflection the room picks up. It's very bright,
// so the room only takes a little of it.
// ROOM_BRIGHTNESS darkens every surface by the same amount: the avatar needs fairly strong lights, which
// would wash the room out to white. Raise it for a brighter room, lower it for a dimmer one.
export let ROOM_BRIGHTNESS = 0.3;
const mat = (color, opts = {}) => new THREE.MeshStandardMaterial({
  roughness: 0.85, metalness: 0, envMapIntensity: 0.25, ...opts,
  color: new THREE.Color(color).multiplyScalar(ROOM_BRIGHTNESS),
});

function box(w, h, d, color, x, y, z, opts) {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat(color, opts));
  m.position.set(x, y, z);
  return m;
}

function soft(w, h, d, r, color, x, y, z) {   // rounded box, for upholstery
  const m = new THREE.Mesh(new RoundedBoxGeometry(w, h, d, 4, r), mat(color, { roughness: 0.95 }));
  m.position.set(x, y, z);
  return m;
}

// Wood floor: planks drawn on a canvas so it isn't one flat colour.
function floorTexture() {
  const c = document.createElement("canvas"); c.width = 512; c.height = 512;
  const g = c.getContext("2d");
  const base = new THREE.Color(COLORS.floor);
  for (let row = 0; row < 8; row++) {
    const offset = (row % 2) * 128;
    for (let x = -offset; x < 512; x += 256) {
      const tint = base.clone().offsetHSL(0, 0, (Math.random() - 0.5) * 0.06);
      g.fillStyle = `#${tint.getHexString()}`;
      g.fillRect(x, row * 64, 256, 64);
      g.fillStyle = "rgba(0,0,0,0.25)";
      g.fillRect(x, row * 64, 2, 64);
    }
    g.fillStyle = "rgba(0,0,0,0.3)";
    g.fillRect(0, row * 64, 512, 2);
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(4, 4);
  return t;
}

// Soft dark patch under the avatar's feet, so it looks like it stands on the floor.
function contactShadow() {
  const c = document.createElement("canvas"); c.width = c.height = 128;
  const g = c.getContext("2d");
  const grad = g.createRadialGradient(64, 64, 4, 64, 64, 64);
  grad.addColorStop(0, "rgba(0,0,0,0.45)"); grad.addColorStop(1, "rgba(0,0,0,0)");
  g.fillStyle = grad; g.fillRect(0, 0, 128, 128);
  const m = new THREE.Mesh(new THREE.PlaneGeometry(0.9, 0.6),
    new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(c), transparent: true, depthWrite: false }));
  m.rotation.x = -Math.PI / 2; m.position.y = 0.003;
  return m;
}

function couch(x, z) {
  const g = new THREE.Group();
  const W = 2.3, D = 0.9, C = COLORS.couch;
  g.add(soft(W, 0.22, D, 0.06, C, 0, 0.3, 0));                      // base
  g.add(soft(W / 2 - 0.2, 0.16, D - 0.2, 0.06, C, -W / 4 + 0.03, 0.48, 0.08));   // seat cushions
  g.add(soft(W / 2 - 0.2, 0.16, D - 0.2, 0.06, C, W / 4 - 0.03, 0.48, 0.08));
  g.add(soft(W, 0.55, 0.22, 0.08, C, 0, 0.62, -D / 2 + 0.11));      // back
  g.add(soft(0.2, 0.42, D, 0.07, C, -W / 2 + 0.1, 0.5, 0));          // arms
  g.add(soft(0.2, 0.42, D, 0.07, C, W / 2 - 0.1, 0.5, 0));
  const pillow = soft(0.42, 0.38, 0.12, 0.06, COLORS.cushion, -W / 2 + 0.45, 0.7, -0.2);
  pillow.rotation.set(-0.25, 0.25, 0.12); g.add(pillow);
  const pillow2 = soft(0.42, 0.38, 0.12, 0.06, COLORS.cushion, W / 2 - 0.45, 0.7, -0.2);
  pillow2.rotation.set(-0.25, -0.25, -0.12); g.add(pillow2);
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
    g.add(box(0.05, 0.19, 0.05, COLORS.wood, sx * (W / 2 - 0.1), 0.095, sz * (D / 2 - 0.1)));
  }
  g.position.set(x, 0, z);
  return g;
}

function floorLamp(x, z) {
  const g = new THREE.Group();
  const metal = { color: COLORS.metal, metalness: 0.6, roughness: 0.4 };
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.18, 0.03, 32), mat(metal.color, metal));
  base.position.y = 0.015; g.add(base);
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.015, 0.015, 1.5, 12), mat(metal.color, metal));
  pole.position.y = 0.78; g.add(pole);
  const shade = new THREE.Mesh(new THREE.CylinderGeometry(0.17, 0.25, 0.32, 32, 1, true),
    mat(COLORS.lampShade, { emissive: 0xffd9a0, emissiveIntensity: 0.9, side: THREE.DoubleSide }));
  shade.position.y = 1.6; g.add(shade);
  const glow = new THREE.PointLight(0xffc98a, 1.2, 3, 2);   // warm light on the wall around the lamp
  glow.position.y = 1.55; g.add(glow);
  g.position.set(x, 0, z);
  return g;
}

function plant(x, z) {
  const g = new THREE.Group();
  const pot = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.15, 0.38, 24), mat(COLORS.pot, { roughness: 0.6 }));
  pot.position.y = 0.19; g.add(pot);
  const leaf = mat(COLORS.plant, { roughness: 0.7, side: THREE.DoubleSide });
  for (let i = 0; i < 14; i++) {   // long leaves fanning out from the pot
    const l = new THREE.Mesh(new THREE.SphereGeometry(0.09, 10, 8), leaf);
    l.scale.set(0.6, 3.2, 0.25);
    const a = (i / 14) * Math.PI * 2, tilt = 0.25 + (i % 3) * 0.15;
    l.position.set(Math.sin(a) * 0.08, 0.62 + (i % 4) * 0.06, Math.cos(a) * 0.08);
    l.rotation.set(Math.cos(a) * tilt, 0, -Math.sin(a) * tilt);
    g.add(l);
  }
  g.position.set(x, 0, z);
  return g;
}

function windowFrame(x, y, z) {
  const g = new THREE.Group();
  const W = 1.1, H = 1.3;
  g.add(box(W, H, 0.02, COLORS.window, 0, 0, 0, { emissive: COLORS.window, emissiveIntensity: 0.5, roughness: 0.2 }));
  for (const [w, h, px, py] of [[W + 0.1, 0.06, 0, H / 2], [W + 0.1, 0.06, 0, -H / 2], [0.06, H, -W / 2, 0],
                                [0.06, H, W / 2, 0], [0.04, H, 0, 0], [W, 0.04, 0, 0]]) {
    g.add(box(w, h, 0.05, COLORS.skirting, px, py, 0.02));
  }
  g.add(box(W + 0.2, 0.05, 0.12, COLORS.skirting, 0, -H / 2 - 0.03, 0.05));   // sill
  g.position.set(x, y, z);
  return g;
}

function picture(x, y, z) {
  const g = new THREE.Group();
  g.add(box(0.9, 0.62, 0.03, COLORS.wood, 0, 0, 0));
  g.add(box(0.8, 0.52, 0.01, 0xf5f0e8, 0, 0, 0.02));
  const [a, b, c] = COLORS.art;   // simple abstract shapes
  g.add(box(0.3, 0.3, 0.005, a, -0.17, 0.04, 0.027));
  const disc = new THREE.Mesh(new THREE.CircleGeometry(0.13, 32), mat(b));
  disc.position.set(0.15, 0.06, 0.027); g.add(disc);
  g.add(box(0.6, 0.06, 0.005, c, 0, -0.17, 0.027));
  g.position.set(x, y, z);
  return g;
}

function sideTable(x, z) {
  const g = new THREE.Group();
  const top = new THREE.Mesh(new THREE.CylinderGeometry(0.25, 0.25, 0.04, 32), mat(COLORS.wood, { roughness: 0.5 }));
  top.position.y = 0.55; g.add(top);
  const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.05, 0.53, 12), mat(COLORS.wood));
  leg.position.y = 0.27; g.add(leg);
  const mug = new THREE.Mesh(new THREE.CylinderGeometry(0.04, 0.035, 0.09, 20), mat(0xf4efe6, { roughness: 0.4 }));
  mug.position.set(0.08, 0.615, 0.02); g.add(mug);
  const book = box(0.22, 0.04, 0.16, 0x7a2e2e, -0.06, 0.59, -0.03); book.rotation.y = 0.3; g.add(book);
  g.position.set(x, 0, z);
  return g;
}

export function buildRoom() {
  const room = new THREE.Group();
  room.name = "room";
  const WALL_Z = -2.2;

  const floor = new THREE.Mesh(new THREE.PlaneGeometry(10, 10), mat(0xffffff, { map: floorTexture(), roughness: 0.6 }));
  floor.rotation.x = -Math.PI / 2;
  room.add(floor);

  room.add(box(10, 5, 0.1, COLORS.wall, 0, 2.5, WALL_Z - 0.05, { roughness: 0.95 }));   // back wall
  const side = (x) => { const w = box(0.1, 5, 6, COLORS.wall, x, 2.5, WALL_Z + 3, { roughness: 0.95 }); return w; };
  room.add(side(-4.2), side(4.2));                                                      // side walls (seen when you drag the view)
  room.add(box(10, 0.12, 0.02, COLORS.skirting, 0, 0.06, WALL_Z + 0.01));              // skirting board

  const rug = new THREE.Mesh(new RoundedBoxGeometry(2.6, 0.012, 1.8, 2, 0.006), mat(COLORS.rug, { roughness: 1 }));
  rug.position.set(0, 0.006, -0.3);
  room.add(rug);

  room.add(couch(0, WALL_Z + 0.55));
  room.add(sideTable(1.55, WALL_Z + 0.5));
  room.add(floorLamp(-1.65, WALL_Z + 0.35));
  room.add(plant(2.3, WALL_Z + 0.4));
  room.add(windowFrame(-2.6, 1.55, WALL_Z + 0.01));
  room.add(picture(1.15, 1.55, WALL_Z + 0.02));
  room.add(contactShadow());
  return room;
}

// Lighting that suits the room: a warm main light from the front-left, softer fill everywhere.
// Tune it live in the browser console with app.avatar.head.setLighting({...}) - see README.
export const ROOM_LIGHTING = {
  lightAmbientColor: 0xfff4e6, lightAmbientIntensity: 0.6,
  lightDirectColor: 0xffe8cc, lightDirectIntensity: 9, lightDirectPhi: 0.95, lightDirectTheta: 0.55,
  lightSpotIntensity: 0,
};

// TalkingHead's own default lighting, used with the plain backdrop.
export const PLAIN_LIGHTING = {
  lightAmbientColor: 0xffffff, lightAmbientIntensity: 2,
  lightDirectColor: 0x8888aa, lightDirectIntensity: 30, lightDirectPhi: 1, lightDirectTheta: 2,
  lightSpotIntensity: 0,
};
