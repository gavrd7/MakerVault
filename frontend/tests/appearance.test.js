import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";

const css = readFileSync(new URL("../../backend/core/static/core/appearance-tokens.css", import.meta.url), "utf8");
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

for (const name of ["ocean", "plum", "forest", "ember", "graphite", "midnight"]) {
  test(`${name} has legible button text and a visible focus indicator`, () => {
    const rule = css.split(`[data-mv-palette="${name}"] {`)[1].split("}")[0];
    const colour = token => rule.match(new RegExp(`--mv-accent-${token}: #(\\w{6})`))[1];
    for (const variant of ["action", "hover"]) {
      assert.ok(contrast(colour("ink"), colour(variant)) >= 4.5);
    }
    assert.ok(contrast("aeb8c7", colour("surface")) >= 4.5, "sidebar navigation text");
    assert.ok(contrast("8490a2", colour("surface")) >= 4.5, "sidebar version text");
    const workspace = token => rule.match(new RegExp(`--mv-workspace-${token}: #(\\w{6})`))[1];
    for (const surface of ["background", "panel"]) {
      for (const foreground of ["title", "muted"]) {
        assert.ok(contrast(workspace(foreground), workspace(surface)) >= 4.5, `${foreground} on ${surface}`);
      }
      assert.ok(contrast(colour("focus"), workspace(surface)) >= 4.5, `accent text on ${surface}`);
    }
    assert.ok(contrast(colour("focus"), colour("surface")) >= 3, "preview focus");
    for (const surface of ["0b0f14", "10161e", "111820", "1b2430", colour("action"), colour("hover")]) {
      assert.ok(contrast(colour("focus"), surface) >= 3, surface);
    }
  });
}

test("Light mode keeps normal text, primary buttons and focus legible with every palette", () => {
  const light = css.split('html[data-mv-resolved="light"] {')[1].split("}")[0];
  const base = css.split("[data-mv-palette=")[0];
  const asRGB = hex => hex.match(/../g).map(n => parseInt(n, 16));
  const mix = (first, weight, second) => asRGB(first).map((n, i) =>
    Math.round(n * weight / 100 + asRGB(second)[i] * (1 - weight / 100)).toString(16).padStart(2, "0")).join("");
  for (const palette of ["original", "ocean", "plum", "forest", "ember", "graphite", "midnight"]) {
    const colours = palette === "original" ? css.slice(0, css.indexOf('}', base.length) + 1)
      : css.split(`[data-mv-palette="${palette}"] {`)[1].split("}")[0];
    const toMap = source => Object.fromEntries([...source.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map(([, key, value]) => [key, value]));
    const tokens = { ...toMap(colours), ...toMap(light) };
    const resolve = value => {
      if (value === "white") return "ffffff";
      if (/^#[a-f\d]{6}$/.test(value)) return value.slice(1);
      if (value.startsWith("var(")) return resolve(tokens[value.slice(4, -1)]);
      const match = value.match(/^color-mix\(in srgb, (.+) (\d+)%, (.+)\)$/);
      assert.ok(match, value);
      return mix(resolve(match[1]), Number(match[2]), resolve(match[3]));
    };
    const c = key => resolve(tokens[key]);
    for (const surface of ["--mv-workspace-background", "--mv-workspace-panel", "--mv-ui-inset", "--mv-ui-hover"]) {
      for (const ink of ["--mv-workspace-title", "--mv-workspace-muted", "--mv-ui-accent"]) {
        assert.ok(contrast(c(ink), c(surface)) >= 4.5, `${palette}: ${ink} on ${surface}`);
      }
    }
    assert.ok(contrast("ffffff", c("--mv-ui-action")) >= 4.5, palette);
    assert.ok(contrast("ffffff", c("--mv-ui-action-hover")) >= 4.5, palette);
    assert.ok(contrast(c("--mv-ui-control-border"), c("--mv-ui-inset")) >= 3, palette);
    for (const state of ["--mv-button-surface", "--mv-button-hover"]) {
      assert.ok(contrast(c("--mv-workspace-title"), c(state)) >= 4.5, `${palette}: ${state} text`);
      assert.ok(contrast(c("--mv-button-border"), c(state)) >= 3, `${palette}: ${state} outline`);
      for (const surface of ["--mv-workspace-background", "--mv-workspace-panel", "--mv-ui-inset"]) {
        assert.ok(contrast(c("--mv-button-border"), c(surface)) >= 3, `${palette}: outline on ${surface}`);
        assert.ok(luminance(c(state)) < luminance(c(surface)), `${palette}: ${state} separates from ${surface}`);
      }
    }
  }
});
