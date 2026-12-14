import React, { useEffect, useLayoutEffect, useRef, useState } from "react";

const sidebarIcons = new Map([
  ["Dashboard", "M3 3h7v11H3z M14 3h7v6h-7z M14 13h7v8h-7z M3 18h7v3H3z"],
  ["Search", "M16 16l5 5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0z"],
  ["Board Catalogue", "M4 6.5h16a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V14q4-2 0-4V7.5a1 1 0 0 1 1-1z M7.5 6.5v-3 M12 6.5v-3 M16.5 6.5v-3 M7.5 17.5v3 M12 17.5v3 M16.5 17.5v3 M10 10.5h6 M10 13.5h6"],
  ["Components", "M7 7h10v10H7z M10 3v4m4-4v4m-4 10v4m4-4v4 M3 10h4m-4 4h4m10-4h4m-4 4h4"],
  ["Projects", "M9 5H5v16h14V5h-4 M9 3h6v4H9z M8 12l1.5 1.5L12 11 M8 17l1.5 1.5L12 16 M14 12h2m-2 5h2"],
  ["Inventory", "M3 4h18v5H3z M5 9v11h14V9 M10 13h4"],
  ["3D Printing", "M10 3h4v4h-4z M7 7h10v5l-3.5 4h-3L7 12z M7 11h10 M12 16v3 M5 21h14"],
  ["MakerVault Slicer", "m12 3 9 5-9 5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5"],
  ["Model Library", "m12 3 8 4.5v9L12 21l-8-4.5v-9z M4 7.5l8 4.5 8-4.5 M12 12v9"],
  ["Files", "M6 3h8l4 4v14H6z M14 3v5h4 M9 13h6m-6 4h6"],
  ["Interactive Wiring", "M9 6h3a4 4 0 0 1 4 4v5 M8 18h5 M9 6a3 3 0 1 1-6 0 3 3 0 0 1 6 0z M19 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0z"],
  ["MakerTags", "M3 4h9l9 9-8 8-10-10z M7.5 8h.01"],
  ["Settings", "m5 4v16m7-16v16m7-16v16 M3 9h4m3 6h4m3-7h4"],
  ["About", "M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18z M12 11v6 M12 7.4h.01"],
]);

function SidebarIcon({ name }) {
  const path = sidebarIcons.get(name);
  if (!path) return null;
  return <svg className="sidebarNavIcon" viewBox="0 0 24 24" width="18" height="18"
    aria-hidden="true" focusable="false" fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path d={path} />
  </svg>;
}

/**
 * Native swipe navigation with controls that reflect actual scroll overflow,
 * not a guessed viewport width. Desktop retains the existing vertical nav.
 */
export default function ResponsiveNav({ items, selected, onSelect, isDisabled, getTitle }) {
  const scrollRef = useRef(null);
  const [edges, setEdges] = useState({ left: false, right: false });

  useEffect(() => {
    const nav = scrollRef.current;
    if (!nav) return undefined;
    const update = () => {
      const max = Math.max(0, nav.scrollWidth - nav.clientWidth);
      setEdges(previous => {
        const left = nav.scrollLeft > 2;
        const right = nav.scrollLeft < max - 2;
        return previous.left === left && previous.right === right
          ? previous : { left, right };
      });
    };
    update();
    nav.addEventListener("scroll", update, { passive: true });
    const observer = typeof ResizeObserver !== "undefined"
      ? new ResizeObserver(update) : null;
    observer?.observe(nav);
    for (const child of nav.children) observer?.observe(child);
    window.addEventListener("resize", update);
    return () => {
      nav.removeEventListener("scroll", update);
      observer?.disconnect();
      window.removeEventListener("resize", update);
    };
  }, [items]);

  useLayoutEffect(() => {
    const nav = scrollRef.current;
    const active = [...(nav?.children || [])].find(item => item.getAttribute("aria-current") === "page");
    if (!nav || !active || window.matchMedia("(min-width: 901px)").matches) return;
    const view = nav.getBoundingClientRect();
    const target = active.getBoundingClientRect();
    if (target.left < view.left) nav.scrollLeft -= view.left - target.left + 6;
    else if (target.right > view.right) nav.scrollLeft += target.right - view.right + 6;
  }, [selected]);

  const move = direction => {
    const nav = scrollRef.current;
    if (!nav) return;
    nav.scrollBy({
      left: direction * Math.max(100, nav.clientWidth * 0.72),
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
    });
  };

  return <div className="mobileNavOverflow">
    <button type="button" className={"mobileNavArrow mobileNavArrowLeft" + (edges.left ? " isVisible" : "")}
      disabled={!edges.left} aria-hidden={!edges.left} tabIndex={edges.left ? 0 : -1}
      aria-label="Show previous navigation options" onClick={() => move(-1)}>
      <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m14 5-7 7 7 7"/></svg>
    </button>
    <nav ref={scrollRef} aria-label="Main navigation">
      {items.map(name => <button key={name} className={selected === name ? "sidebarNavItem active" : "sidebarNavItem"}
        aria-current={selected === name ? "page" : undefined}
        disabled={isDisabled?.(name)}
        title={getTitle?.(name)}
        onClick={() => onSelect(name)}><SidebarIcon name={name} />{name}</button>)}
    </nav>
    <button type="button" className={"mobileNavArrow mobileNavArrowRight" + (edges.right ? " isVisible" : "")}
      disabled={!edges.right} aria-hidden={!edges.right} tabIndex={edges.right ? 0 : -1}
      aria-label="Show more navigation options" onClick={() => move(1)}>
      <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m10 5 7 7-7 7"/></svg>
    </button>
  </div>;
}
