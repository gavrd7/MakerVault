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

const knownPalette = value => PALETTES.some(([id]) => id === value);

export default function useAppearance(isSettings) {
  const [saved, setSaved] = useState(() => {
    const initial = document.documentElement.dataset.mvPalette;
    return knownPalette(initial) ? initial : "original";
  });
  const [preview, setPreview] = useState(null);
  const [feedback, setFeedback] = useState({});
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);

  const draft = preview ?? saved;
  const visiblePalette = isSettings ? draft : saved;
  useLayoutEffect(() => {
    document.documentElement.dataset.mvPalette = visiblePalette;
  }, [visiblePalette]);

  const discardPreview = useCallback(() => {
    setPreview(null);
    setFeedback({});
  }, []);

  function choose(palette) {
    if (!knownPalette(palette) || pending.current) return;
    setFeedback({});
    setPreview(palette === saved ? null : palette);
  }

  async function save(palette) {
    if (!knownPalette(palette) || pending.current) return;
    if (palette === saved) {
      discardPreview();
      return;
    }
    pending.current = true;
    setBusy(true);
    setFeedback({});
    try {
      const result = await apiFetch("/api/account/appearance/", { method: "PATCH", body: { palette } });
      if (result.palette !== palette) throw new Error("MakerVault could not confirm your appearance was saved.");
      setSaved(result.palette);
      setPreview(null);
      setFeedback({ notice: palette === "original" ? "Original palette restored." : "Appearance saved." });
    } catch (err) {
      setFeedback({ error: err.message || "Could not save your appearance." });
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  return { saved, draft, busy, ...feedback, choose, save, discardPreview };
}
