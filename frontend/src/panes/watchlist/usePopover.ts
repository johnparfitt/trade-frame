import { useEffect, useRef, useState, type CSSProperties } from "react";

// Shared click-to-open popover plumbing for the Analysts and SEC cells: open
// state, outside-click + Escape dismissal, and fixed positioning anchored to a
// right-aligned trigger button. `flipThreshold` is the px of space below the
// button under which the panel opens upward instead.
export interface PopoverPos {
  x: number;
  y: number;
  above: boolean;
}

export function usePopover(flipThreshold: number) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<PopoverPos | null>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function onPointer(event: MouseEvent) {
      const target = event.target as Node;
      if (buttonRef.current?.contains(target) || panelRef.current?.contains(target)) return;
      setOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  function toggle() {
    const el = buttonRef.current;
    if (el) {
      const rect = el.getBoundingClientRect();
      const spaceBelow = window.innerHeight - rect.bottom;
      const above = spaceBelow < flipThreshold && rect.top > spaceBelow;
      setPos({
        x: Math.min(rect.right, window.innerWidth - 8),
        y: above ? rect.top - 4 : rect.bottom + 4,
        above,
      });
    }
    setOpen((value) => !value);
  }

  return { open, setOpen, pos, buttonRef, panelRef, toggle };
}

// Fixed-position style for a panel anchored by `usePopover` (right-aligned via
// the caller's `-translate-x-full`).
export function popoverStyle(pos: PopoverPos): CSSProperties {
  return pos.above
    ? { left: pos.x, bottom: window.innerHeight - pos.y }
    : { left: pos.x, top: pos.y };
}
