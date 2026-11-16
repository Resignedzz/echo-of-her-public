const fs = require('fs');
const p = 'F:/echo-of-her/models/custom-girl.vrm';
const buf = fs.readFileSync(p);
if (buf.readUInt32LE(0) !== 0x46546C67) { console.log('not glb'); process.exit(0); }
const total = buf.readUInt32LE(8);
let off = 12;
let json = null;
while (off < buf.length) {
  const len = buf.readUInt32LE(off);
  const type = buf.readUInt32LE(off + 4);
  const data = buf.slice(off + 8, off + 8 + len);
  if (type === 0x4E4F534A) { json = JSON.parse(data.toString('utf8')); break; }
  off += 8 + len;
}
console.log('glTF version', json.asset && json.asset.version, '| generator:', json.asset && json.asset.generator);
console.log('extensionsUsed:', JSON.stringify(json.extensionsUsed));
const ext = json.extensions || {};
console.log('extension keys:', Object.keys(ext).join(', '));
if (ext.VRMC_springBone) {
  const sb = ext.VRMC_springBone;
  console.log('VRMC_springBone: colliders=' + (sb.colliders ? sb.colliders.length : 0) + ' springs=' + (sb.springs ? sb.springs.length : 0));
  console.log('specVersion', sb.specVersion);
  if (sb.springs) sb.springs.forEach((s, i) => {
    if (i < 12) console.log('  spring[' + i + '] name=' + (s.name || '-') + ' joints=' + (s.joints ? s.joints.length : 0) + ' stiffness=' + s.stiffness + ' drag=' + s.dragForce + ' gravityPower=' + s.gravityPower + ' hitRadius=' + s.hitRadius);
  });
  if (sb.springs && sb.springs.length) console.log('  ... total springs', sb.springs.length);
}
if (ext.VRM) {
  const v = ext.VRM;
  console.log('VRM 0.x keys:', Object.keys(v).join(', '));
  if (v.secondaryAnimation) {
    console.log('secondaryAnimation: boneGroups=' + (v.secondaryAnimation.boneGroups ? v.secondaryAnimation.boneGroups.length : 0));
    (v.secondaryAnimation.boneGroups || []).forEach((g, i) => {
      if (i < 15) console.log('  boneGroup[' + i + '] comment=' + (g.comment || '-') + ' bones=' + (g.bones ? g.bones.length : 0) + ' stiffness=' + g.stiffiness + ' drag=' + g.dragForce + ' gravity=' + g.gravityPower + ' hitRadius=' + g.hitRadius);
    });
  }
  console.log('humanoid bones:', v.humanoid && v.humanoid.humanBones ? Object.keys(v.humanoid.humanBones).length : 0);
}
// count nodes
console.log('nodes:', json.nodes ? json.nodes.length : 0, 'meshes:', json.meshes ? json.meshes.length : 0, 'skins:', json.skins ? json.skins.length : 0);
if (json.skins) console.log('skin joints:', json.skins.map(s => s.joints.length).join(','));
