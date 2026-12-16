import {useEffect, useId, useRef, useState} from "react";

const fields = new Set([
  "top_surface_pattern", "bottom_surface_pattern",
  "sparse_infill_pattern", "internal_solid_infill_pattern",
]);
export const isSlicerPatternField = key => fields.has(key);

// Original MakerVault line diagrams: illustrative, not a toolpath preview.
// Geometry stays within the shared tile and inherits the account UI colour.
const art = {
  grid: "M9 5v22M16 5v22M23 5v22M5 9h22M5 16h22M5 23h22",
  gyroid: "M5 9q5-7 11 0t11 0M5 16q5 7 11 0t11 0M5 23q5-7 11 0t11 0",
  rectilinear: "M5 12l7-7M5 20L20 5M5 27L27 5M12 27l15-15M20 27l7-7",
  crosshatch: "M5 12l7-7M5 21L21 5M12 27l15-15M21 27l6-6M5 5l22 22M5 14l13 13M14 5l13 13",
  triangles: "M5 12h22M5 22h22M5 22l7-12 7 12 7-12M9 5l10 17 3 5M5 10l10 17M15 5l12 20",
  honeycomb: "M10 5h7l4 6-4 6h-7l-4-6zM21 11h6M10 17l-4 6 3 4M17 17l4 6-3 4M21 23h6",
  cubic: "M16 5l10 6v11l-10 5-10-5V11zM6 11l10 6 10-6M16 17v10",
  alignedrectilinear: "M5 8h22M5 13h22M5 19h22M5 24h22",
  zigzag: "M5 7h22v6H5v6h22v6H5",
  line: "M5 7h22M5 14h22M5 21h22M5 26h22",
  "tri-hexagon": "M5 11h22M5 21h22M5 11l6 10 5-10 5 10 6-10M11 21l-3 6M21 21l3 6M11 11l3-6M21 11l-3-6",
  adaptivecubic: "M16 5l10 6v11l-10 5-10-5V11zM6 11l10 6 10-6M16 17v10M10 14v5l6 3",
  quartercubic: "M5 16l11-11 11 11-11 11zM5 16h22M16 5v22",
  supportcubic: "M5 24l11-17 11 17zM16 7v17M9 18h14M12 13h8",
  lightning: "M16 27V16l-8-7V5m8 11 8-7V5M8 9l-3 4m19-4 3 4m-11 9-7-3m7 3 7-3",
  "3dhoneycomb": "M12 5h8l5 7-5 7h-8l-5-7zM7 12v7l5 7h8l5-7v-7M12 19v7m8-7v7",
  concentric: "M6 6h20v20H6zM10 10h12v12H10zM14 14h4v4h-4z",
  hilbertcurve: "M5 27v-7h6v7h6V15h-6v6H5V5h6v6h6V5h10v6h-5v6h5v10h-5",
  archimedeanchords: "M17 16l-2-3-5 2-1 5 6 4 8-3 3-9-5-6-8-1-8 5",
  octagramspiral: "M16 16l4-2-1 5-6 1-3-4 3-6 5-1 5 6-2 8-8 3-7-6V9l7-4h11l3 7v13",
  monotonic: "M5 7h22v4H5v5h22v5H5v4h22",
  monotonicline: "M5 8h20m-3-2 3 2-3 2M5 15h20m-3-2 3 2-3 2M5 23h20m-3-2 3 2-3 2",
  lines: "M5 7h22M5 14h22M5 21h22M5 26h22",
  monotonic_lines: "M5 8h20m-3-2 3 2-3 2M5 15h20m-3-2 3 2-3 2M5 23h20m-3-2 3 2-3 2",
  cubicsubdiv: "M16 5l10 6v11l-10 5-10-5V11zM6 11l10 6 10-6M16 17v10M10 14v5l6 3",
  default: "M8 8h13M8 13h16M8 18h16M8 23h11",
};

const patternAliases = {trihexagon:"tri-hexagon", quarter_cubic:"quartercubic"};

function PatternTile({value}) {
  const key = Object.hasOwn(patternAliases, value) ? patternAliases[value] : value;
  return <svg className="slicerPatternTile" viewBox="0 0 32 32" aria-hidden="true" focusable="false"
    fill="none" stroke="currentColor" strokeWidth="1.45" strokeLinecap="round" strokeLinejoin="round">
    <rect x="1" y="1" width="30" height="30" rx="3" opacity=".45" />
    <path d={Object.hasOwn(art, key) ? art[key] : art.default} />
  </svg>;
}

export default function SlicerPatternChoice({label, value, options, disabled, onChange}) {
  const id = useId();
  const trigger = useRef(null);
  const list = useRef(null);
  const [active, setActive] = useState(-1);
  const selected = options.findIndex(option => String(option.value) === String(value));
  const enabled = options.flatMap((option, index) => option.disabled ? [] : [index]);
  const open = !disabled && active >= 0 && enabled.includes(active);
  const selectedLabel = options[selected]?.label || (value ? String(value) : "Profile default");
  useEffect(() => {
    if (open) list.current?.children[active]?.scrollIntoView({block:"nearest"});
  }, [open, active]);
  useEffect(() => {
    if (disabled) setActive(-1);
  }, [disabled]);

  function pick(index) {
    if (!enabled.includes(index)) return;
    onChange(String(options[index].value));
    setActive(-1);
    trigger.current?.focus();
  }
  function onKeyDown(event) {
    if (!enabled.length) return;
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp": {
        const step = event.key === "ArrowDown" ? 1 : -1;
        const index = enabled.indexOf(open ? active : selected);
        setActive(!open && index >= 0 ? selected : index < 0
          ? enabled[step > 0 ? 0 : enabled.length - 1]
          : enabled[Math.max(0, Math.min(index + step, enabled.length - 1))]);
        break;
      }
      case "Home":
      case "End":
        setActive(enabled[event.key === "Home" ? 0 : enabled.length - 1]);
        break;
      case "Enter":
      case " ":
        if (!open) return; // Let the native button generate its ordinary click.
        pick(active);
        break;
      case "Escape":
        if (!open) return;
        event.stopPropagation();
        setActive(-1);
        break;
      case "Tab":
        setActive(-1);
        return;
      default: {
        if (!open || event.key.length !== 1 || event.altKey || event.ctrlKey || event.metaKey) return;
        const char = event.key.toLocaleLowerCase();
        const ordered = [...enabled.filter(i => i > active), ...enabled.filter(i => i <= active)];
        const match = ordered.find(i => options[i].label.toLocaleLowerCase().startsWith(char));
        if (match === undefined) return;
        setActive(match);
      }
    }
    event.preventDefault();
  }

  return <div className="slicerPatternChoice" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setActive(-1);
  }}>
    <button ref={trigger} type="button" role="combobox" className="slicerPatternTrigger"
      aria-label={label} aria-describedby={id + "-value"} aria-controls={id + "-list"}
      aria-expanded={open} aria-haspopup="listbox" data-pattern-value={value ?? ""}
      aria-activedescendant={open ? id + "-" + active : undefined}
      disabled={disabled || enabled.length === 0}
      onClick={() => setActive(open ? -1 : enabled.includes(selected) ? selected : (enabled[0] ?? -1))}
      onKeyDown={onKeyDown}>
      <PatternTile value={value} />
      <span id={id + "-value"}>{selectedLabel}</span><span aria-hidden="true" className="slicerPatternChevron">▾</span>
    </button>
    <div ref={list} role="listbox" id={id + "-list"} aria-label={label} hidden={!open} className="slicerPatternOptions">
      {options.map((option, index) => <div key={option.value} role="option" id={id + "-" + index}
        aria-selected={index === selected} aria-disabled={option.disabled || undefined} data-pattern-value={option.value}
        className={index === active ? "slicerPatternOptionActive" : ""}
        onMouseDown={event => event.preventDefault()} onClick={() => pick(index)}>
        <PatternTile value={option.value} /><span>{option.label}</span>
      </div>)}
    </div>
  </div>;
}
