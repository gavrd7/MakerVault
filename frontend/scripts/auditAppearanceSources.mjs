// Run from a repository checkout after installing the frontend dev dependencies.
// No production dependency: this uses the CSS parser already installed by Vite.
import { readdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { extname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const viteRequire = createRequire(require.resolve("vite"));
const postcss = viteRequire("postcss");
const repo = fileURLToPath(new URL("../../", import.meta.url));
const roots = ["frontend/src", "backend/core/static/core"].map(path => join(repo, path));
const colourProperty = /^(?:color|background(?:-.+)?|border(?:-.+)?|outline(?:-.+)?|box-shadow|text-shadow|fill|stroke|accent-color|caret-color|scrollbar-color|--.*)$/i;
const colourSyntax = /#[\da-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lch|oklch|lab|oklab|color|color-mix|var)\(|\b(?:currentColor|transparent|white|black|Canvas|CanvasText|Highlight|ButtonText|LinkText)\b/i;
const canonical = /var\(--(?:mv-(?:ui|accent|workspace)-|(?:panel|surface(?:-2|-muted|-hover)?|border(?:-color)?|text(?:-muted)?|muted|accent|card-bg)(?:[,\s)]))/;
const directLiteral = /#[\da-f]{3,8}\b|\b(?:rgba?|hsla?|hwb|lch|oklch|lab|oklab)\(/gi;
const rows = [];
function* files(dir) {
  for (const item of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, item.name);
    if (item.isDirectory()) yield* files(path);
    else if (item.isFile()) yield path;
  }
}
for (const root of roots) for (const path of files(root)) {
  const type = extname(path);
  const file = relative(repo, path);
  if (type === ".css") {
    postcss.parse(readFileSync(path, "utf8"), { from: path }).walkDecls(d => {
      if (!colourProperty.test(d.prop) || !colourSyntax.test(d.value)) return;
      const selector = d.parent.selector || d.parent.name || "";
      const context = [];
      for (let parent = d.parent; parent; parent = parent.parent) {
        if (parent.type === "atrule") context.unshift(`@${parent.name} ${parent.params}`);
      }
      const disposition = canonical.test(d.value) ? "palette role" :
        /^(?:--mv-|--ag-)/.test(d.prop) ? "palette or grid definition" :
        /var\(/.test(d.value) ? "follow variable definition" :
        /currentColor/i.test(d.value) ? "inherits foreground" : "review literal or fixed role";
      rows.push({ file, line: d.source.start.line, context, selector, property: d.prop, value: d.value, disposition });
    });
  } else if ([".js", ".jsx", ".mjs", ".svg"].includes(type)) {
    for (const [line, source] of readFileSync(path, "utf8").split("\n").entries()) {
      const literals = [...new Set(source.match(directLiteral) || [])];
      if (literals.length) rows.push({ file, line: line + 1, literals, disposition: "review source literal (may be content or data)" });
    }
  }
}
console.log(JSON.stringify(rows, null, 2));
