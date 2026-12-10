const MiB = 1024 * 1024;

// Browser buffers and server/worker admission are independent. These limits
// bound the browser's local work; a server with less RAM may admit less.
export const MAX_PLATE_STL_BYTES = 128 * MiB;
export const MAX_3MF_IMPORT_BYTES = 128 * MiB;

export function plateImportError(file) {
  const name = file?.name || "";
  if (!/\.(stl|3mf)$/i.test(name)) return "Choose an STL or 3MF file.";
  if (!file.size) return `${name} is empty.`;
  const is3mf = /\.3mf$/i.test(name);
  const limit = is3mf ? MAX_3MF_IMPORT_BYTES : MAX_PLATE_STL_BYTES;
  return file.size > limit
    ? `${name} exceeds the ${limit / MiB} MiB ${is3mf ? "3MF archive" : "STL plate import"} limit.`
    : "";
}

export async function readPlateStl(response, limit = MAX_PLATE_STL_BYTES) {
  const limitError = () => new Error(`STL exceeds the plate preview limit of ${limit / MiB} MiB.`);
  if (Number(response.headers.get("Content-Length") || 0) > limit) {
    await response.body?.cancel().catch(() => {});
    throw limitError();
  }
  const reader = response.body?.getReader?.();
  if (!reader) {
    const buffer = await response.arrayBuffer();
    if (buffer.byteLength > limit) throw limitError();
    return buffer;
  }

  const chunks = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > limit) {
        await reader.cancel().catch(() => {});
        throw limitError();
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const result = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    result.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return result.buffer;
}
