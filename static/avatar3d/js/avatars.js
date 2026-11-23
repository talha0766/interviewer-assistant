// The avatars on the page. The ids match backend/config.py AVATARS (which sets each one's name and voice).
// Settings come from TalkingHead's own example config (siteconfig.js), so each model stands and looks right.
//
// Licences (see static/avatars/LICENSES.txt): mpfb is CC0 (free for anything, including commercial use);
// the other three are free for personal / non-commercial use only.

export const AVATARS = {
  avatarsdk: {
    label: "AvatarSDK man", licence: "non-commercial",
    url: "/static/avatar3d/avatars/avatarsdk.glb", body: "M", avatarMood: "neutral",
    retarget: {
      Neck: { z: -0.01, rx: -0.15 }, Neck1: { z: -0.01, rx: -0.15 }, Neck2: { z: -0.01, rx: -0.15 },
      LeftShoulder: { rz: -0.3 }, RightShoulder: { rz: 0.3 },
      scaleToEyesLevel: 1.0, origin: { y: -0.1 },
    },
    baseline: { headRotateX: -0.04, eyeBlinkLeft: 0.05, eyeBlinkRight: 0.05 },
  },
  avaturn: {
    label: "Avaturn woman", licence: "non-commercial",
    url: "/static/avatar3d/avatars/avaturn.glb", body: "F", avatarMood: "happy",
    retarget: {
      Hips: { y: 0.03 }, Spine: { y: 0.02 }, Spine1: { y: 0.02, z: 0.01 },
      Spine2: { y: 0.02, z: 0.01 }, Neck: { z: 0.02, y: 0.01 }, Head: { z: 0.02 },
      LeftShoulder: { rx: -0.5 }, RightShoulder: { rx: -0.5 },
      scaleToHipsLevel: 1.0,
    },
    baseline: { headRotateX: -0.05, eyeBlinkLeft: 0.15, eyeBlinkRight: 0.15 },
  },
  brunette: {
    label: "Ready Player Me woman", licence: "non-commercial",
    url: "/static/avatar3d/avatars/brunette.glb", body: "F", avatarMood: "neutral",
  },
  mpfb: {
    label: "MPFB woman", licence: "free for any use (CC0)",
    url: "/static/avatar3d/avatars/mpfb.glb", body: "F", avatarMood: "happy",
    baseline: { headRotateX: -0.01, eyeBlinkLeft: 0.05, eyeBlinkRight: 0.05 },
    modelDynamicBones: [   // lets the ponytail and chest move naturally
      { bone: "LeftBreast", type: "point", stiffness: 600, damping: 20, deltaLocal: [0, 0.01, 0], deltaWorld: [0, -0.02, 0],
        limits: [[-0.02, 0.02], [-0.02, 0.06], [-0.02, 0.02], [-0.5, 0.5]] },
      { bone: "RightBreast", type: "point", stiffness: 600, damping: 20, deltaLocal: [0, 0.01, 0], deltaWorld: [0, -0.02, 0],
        limits: [[-0.02, 0.02], [-0.02, 0.06], [-0.02, 0.02], [-0.5, 0.5]] },
      { bone: "Ponytail1", type: "mix2", stiffness: 100, damping: 4, limits: [null, null, [null, 0.02], null], pivot: true },
      { bone: "Ponytail2", type: "mix2", stiffness: 150, damping: 4, limits: [null, null, [null, 0.01], null] },
      { bone: "Ponytail3", type: "mix2", stiffness: 200, damping: 4, limits: [null, null, [null, 0.01], null] },
    ],
  },
};

export const DEFAULT_AVATAR = "avatarsdk";

// Camera framings TalkingHead offers
export const VIEWS = { full: "Full body", mid: "Waist up", upper: "Chest up", head: "Head" };
export const DEFAULT_VIEW = "upper";
