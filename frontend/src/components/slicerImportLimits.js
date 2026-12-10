const MiB = 1024 * 1024;

// Browser buffers and server/worker admission are independent. These limits
// bound the browser's local work; a server with less RAM may admit less.
export const MAX_PLATE_STL_BYTES = 64 * MiB;
export const MAX_3MF_IMPORT_BYTES = 64 * MiB;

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
