import * as THREE from "three";

// Conservative geometry advisory, never a support generator or printability
// verdict. Deliberately skip costly meshes instead of blocking their slice.
export const MAX_SUPPORT_RISK_TRIANGLES = 200000;
const MAX_HIGHLIGHT_FACES = 6000;
const BED_TOLERANCE = 0.20;
const MIN_RISK_AREA = 5;

export function supportRiskPose(item) {
  return JSON.stringify([item.rotation_xyz_deg || [0,0], item.rotation_deg || 0,
    item.scale_xyz_percent || Array(3).fill(item.scale_percent ?? 100), item.z_mm || 0]);
}

export function inspectSupportRisk(positions, item) {
  const raised = Number(item.z_mm || 0) > BED_TOLERANCE;
  const unavailable = {checked:false, raised, areaMm2:0, faces:[], highlightLimited:false};
  if (!positions || positions.length % 9 || positions.length / 9 > MAX_SUPPORT_RISK_TRIANGLES)
    return unavailable;
  const [rx, ry] = (item.rotation_xyz_deg || [0,0]).map(Number);
  const scale = (item.scale_xyz_percent || Array(3).fill(item.scale_percent ?? 100)).map(v=>Number(v)/100);
  const rz = Number(item.rotation_deg || 0);
  if (![rx,ry,rz,...scale].every(Number.isFinite) || scale.some(v=>v<=0)) return unavailable;
  const matrix = new THREE.Matrix4().makeRotationFromEuler(new THREE.Euler(
    ...[rx,ry,rz].map(v=>THREE.MathUtils.degToRad(v)), "XYZ"));
  matrix.scale(new THREE.Vector3(...scale));
  const a=new THREE.Vector3(), b=new THREE.Vector3(), c=new THREE.Vector3(),
    u=new THREE.Vector3(), v=new THREE.Vector3(), normal=new THREE.Vector3();
  const vertex=(target, offset)=>target.fromArray(positions,offset).applyMatrix4(matrix);
  let minZ=Infinity, volume6=0;
  for(let i=0;i<positions.length;i+=9){
    vertex(a,i);vertex(b,i+3);vertex(c,i+6);
    minZ=Math.min(minZ,a.z,b.z,c.z);
    volume6+=a.dot(normal.crossVectors(b,c));
  }
  if(!Number.isFinite(minZ)||!Number.isFinite(volume6)||Math.abs(volume6)<1e-7)return unavailable;
  const sign=volume6<0?-1:1;
  let area=0, faceCount=0;
  const faces=[];
  for(let i=0;i<positions.length;i+=9){
    vertex(a,i);vertex(b,i+3);vertex(c,i+6);
    normal.crossVectors(u.subVectors(b,a),v.subVectors(c,a));
    const length=normal.length();
    if(!length || (normal.z*sign/length)>=-Math.SQRT1_2)continue;
    // The actual bed contact is not an overhang. Use the placed, rotated
    // and non-uniformly scaled mesh rather than its original STL normals.
    if(Math.max(a.z,b.z,c.z)-minZ+Number(item.z_mm||0)<=BED_TOLERANCE)continue;
    area+=length/2;faceCount++;
    if(faces.length<MAX_HIGHLIGHT_FACES)faces.push(i/9);
  }
  return {checked:true, raised, areaMm2: area>=MIN_RISK_AREA?Math.round(area*10)/10:0,
    faces:area>=MIN_RISK_AREA?faces:[],highlightLimited:faceCount>MAX_HIGHLIGHT_FACES};
}

export function supportSetting(value){
  if(value===true||value===1||value==="1"||value==="true")return "enabled";
  if(value===false||value===0||value==="0"||value==="false")return "disabled";
  return "unknown";
}

export function printabilityAdvisories(rows, objects, baseSetting){
  return rows.flatMap(row=>{
    const item=objects.find(model=>model.instance_id===row.id);
    if(!item)return [];
    const perObject=item.process_overrides?.enable_support;
    const support=perObject==null?baseSetting:supportSetting(perObject);
    if(!row.raised&&!row.areaMm2)return [];
    return [{id:row.id,label:row.label,areaMm2:row.areaMm2,raised:row.raised,support,
      // Painted/manual supports and modifier volumes can make these regions
      // printable. Never infer their effectiveness from the source mesh.
      confirm: support!=="enabled"}];
  });
}

export function supportRiskConfirmation(validation, objects) {
  if (validation?.signature!==JSON.stringify(objects)) return "";
  const rows=(validation.advisories||[]).filter(row=>row.confirm);
  if(!rows.length)return "";
  const labels=rows.slice(0,4).map(row=>row.label).join(", ") +(rows.length>4?", and others":"");
  return "Potential unsupported areas: "+labels+". Check your support settings or model orientation. "+
    "Bridges, stacked parts and designed supports may still print successfully. Slice anyway with the current settings?";
}
