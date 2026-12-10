import { unzipSync, zipSync } from "three/examples/jsm/libs/fflate.module.js";

const MiB = 1024 * 1024;
const MAX_ENTRIES = 480;
const MAX_MODEL_XML_BYTES = 32 * MiB;
const MAX_GEOMETRY_BYTES = 40 * MiB;

// The geometry loader doesn't need vendor profiles, thumbnails or print
// metadata. Filter before inflation, then give Three only the bounded parts
// it actually consumes. ZIP/DOM expansion is bounded separately from upload.
export function geometryOnly3mfArchive(bytes) {
  const sizes = new Map();
  const seen = new Set();
  let total = 0;
  let modelTotal = 0;
  const parts = unzipSync(bytes, { filter({ name, size, originalSize, compression }) {
    if (seen.size >= MAX_ENTRIES || seen.has(name))
      throw new Error("3MF archive contains too many or duplicate entries.");
    seen.add(name);
    const model = /^3D\/[^\n]+\.model$/.test(name);
    const rels = name === "_rels/.rels" || /^3D\/_rels\/[^/]+\.model\.rels$/.test(name);
    const texture = /^3D\/Textures?\/.+/.test(name);
    if (!model && !rels && !texture) return false;
    if (compression !== 0 && compression !== 8 || compression === 0 && size !== originalSize)
      throw new Error("3MF geometry archive has an unsupported ZIP entry.");
    if (!originalSize || (rels && originalSize > MiB))
      throw new Error("3MF archive has an invalid geometry or relationship entry.");
    total += originalSize;
    if (model) modelTotal += originalSize;
    if (total > MAX_GEOMETRY_BYTES || modelTotal > MAX_MODEL_XML_BYTES)
      throw new Error("3MF expanded geometry exceeds the browser's safe import limit.");
    sizes.set(name, originalSize);
    return true;
  } });
  if (!modelTotal || !sizes.has("_rels/.rels"))
    throw new Error("3MF archive has no supported printable geometry.");
  for (const [name, size] of sizes) {
    if (parts[name]?.byteLength !== size)
      throw new Error("3MF geometry entry did not match its declared size.");
  }
  return zipSync(parts, { level: 0 }).buffer;
}
