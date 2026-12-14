import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { apiFetch } from "../api";

export const PALETTES = [
  ["original", "Original"],
  ["ocean", "Ocean"],
  ["plum", "Plum"],
  ["forest", "Forest"],
  ["ember", "Ember"],
  ["graphite", "Graphite"],
  ["midnight", "Midnight"],
];

export const MODES = [["dark", "Dark"], ["light", "Light"], ["system", "Follow device"]];
export const DEFAULT_APPEARANCE = Object.freeze({ palette: "original", mode: "dark" });
const sameAppearance = (left, right) => left.palette === right.palette && left.mode === right.mode;
const knownMode = value => MODES.some(([id]) => id === value);

const knownPalette = value => PALETTES.some(([id]) => id === value);

export default function useAppearance(isSettings) {
  const [saved, setSaved] = useState(() => {
    const { mvPalette, mvMode } = document.documentElement.dataset;
    return {
      palette: knownPalette(mvPalette) ? mvPalette : DEFAULT_APPEARANCE.palette,
      mode: knownMode(mvMode) ? mvMode : DEFAULT_APPEARANCE.mode,
    };
  });
  const [preview, setPreview] = useState(null);
  const [feedback, setFeedback] = useState({});
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);

  const draft = preview ?? saved;
  const visible = isSettings ? draft : saved;
  useLayoutEffect(() => {
    const root = document.documentElement;
    root.dataset.mvPalette = visible.palette;
    root.dataset.mvMode = visible.mode;
  }, [visible.palette, visible.mode]);

  const discardPreview = useCallback(() => {
    setPreview(null);
    setFeedback({});
  }, []);

  function choose(change) {
    if (pending.current ||
        ("palette" in change && !knownPalette(change.palette)) ||
        ("mode" in change && !knownMode(change.mode))) return;
    setFeedback({});
    setPreview(current => {
      const next = { ...(current ?? saved), ...change };
      return sameAppearance(next, saved) ? null : next;
    });
  }

  async function save(next) {
    if (!knownPalette(next.palette) || !knownMode(next.mode) || pending.current) return;
    if (sameAppearance(next, saved)) {
      discardPreview();
      return;
    }
    pending.current = true;
    setBusy(true);
    setFeedback({});
    try {
      const result = await apiFetch("/api/account/appearance/", { method: "PATCH", body: next });
      if (!sameAppearance(result, next)) throw new Error("MakerVault could not confirm your appearance was saved.");
      setSaved(next);
      setPreview(null);
      setFeedback({ notice: sameAppearance(next, DEFAULT_APPEARANCE) ? "Default appearance restored." : "Appearance saved." });
    } catch (err) {
      setFeedback({ error: err.message || "Could not save your appearance." });
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  return { saved, draft, previewing: !sameAppearance(draft, saved), canReset: !sameAppearance(saved, DEFAULT_APPEARANCE) || !sameAppearance(draft, DEFAULT_APPEARANCE), busy, ...feedback, choose, save, discardPreview };
}
