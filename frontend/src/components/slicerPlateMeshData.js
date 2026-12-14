import * as THREE from "three";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";

/** Keep original triangle order for per-facet paint and downstream editing. */
export function decodePlateMesh(buffer) {
  const geometry = new STLLoader().parse(buffer);
  const position = geometry.getAttribute("position");
  if (!position?.count) throw new Error("The STL contains no visible geometry.");
  geometry.computeVertexNormals();
  geometry.computeBoundingBox();
  const box = geometry.boundingBox;
  if (box.isEmpty() || ![...box.min, ...box.max].every(Number.isFinite))
    throw new Error("The STL contains no visible geometry.");
  geometry.translate(-(box.min.x + box.max.x) / 2, -(box.min.y + box.max.y) / 2, -box.min.z);
  return {
    position: position.array, normal: geometry.getAttribute("normal").array,
    color: geometry.getAttribute("color")?.array,
    min: box.min.toArray(), max: box.max.toArray(),
    dimensions: {width: box.max.x - box.min.x, depth: box.max.y - box.min.y, height: box.max.z - box.min.z},
  };
}

export function geometryForPlateInstance(mesh) {
  const geometry = new THREE.BufferGeometry();
  // Separate Three.js attribute/GPU lifecycles; only the read-only position
  // and normal data are shared. Face-colour painting must have its own array.
  geometry.setAttribute("position", new THREE.BufferAttribute(mesh.position, 3));
  geometry.setAttribute("normal", new THREE.BufferAttribute(mesh.normal, 3));
  if (mesh.color) geometry.setAttribute("color", new THREE.BufferAttribute(mesh.color.slice(), 3));
  geometry.boundingBox = new THREE.Box3(new THREE.Vector3(...mesh.min), new THREE.Vector3(...mesh.max));
  return geometry;
}
