import { decodePlateMesh } from "./slicerPlateMeshData.js";

self.onmessage = ({data: {id, buffer}}) => {
  try {
    const mesh = decodePlateMesh(buffer);
    self.postMessage({id, mesh}, [mesh.position.buffer, mesh.normal.buffer, ...(mesh.color ? [mesh.color.buffer] : [])]);
  } catch (error) {
    self.postMessage({id, error: error.message || "STL preview failed."});
  }
};

self.postMessage({ready: true});
