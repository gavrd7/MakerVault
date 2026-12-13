import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";

const css = readFileSync(new URL("../src/appearance.css", import.meta.url), "utf8");
function luminance(hex) {
  const linear = hex.match(/\w{2}/g).map(value => {
    const s = parseInt(value, 16) / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722;
}
function contrast(first, second) {
  const [dark, light] = [luminance(first), luminance(second)].sort((a, b) => a - b);
  return (light + 0.05) / (dark + 0.05);
}

for (const name of ["ocean", "plum"]) {
  test(`${name} has legible button text and a visible focus indicator`, () => {
    const rule = css.split(`[data-mv-palette="${name}"] {`)[1].split("}")[0];
    const colour = token => rule.match(new RegExp(`--mv-accent-${token}: #(\\w{6})`))[1];
    for (const variant of ["action", "hover"]) {
      assert.ok(contrast(colour("ink"), colour(variant)) >= 4.5);
    }
    for (const surface of ["0b0f14", "10161e", "111820", "1b2430", colour("action"), colour("hover")]) {
      assert.ok(contrast(colour("focus"), surface) >= 3, surface);
    }
  });
}
