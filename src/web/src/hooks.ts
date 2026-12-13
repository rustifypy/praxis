import type { RefObject } from "react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import * as refsApi from "./refs";

/** Milliseconds since `since`, ticking while `active`. Drives the live timers. */
export function useElapsed(since: number | undefined, active: boolean): number {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!active || !since) return;
    // 10/s is enough to read as continuous without repainting the transcript flat out.
    const timer = window.setInterval(() => setNow(Date.now()), 100);
    return () => window.clearInterval(timer);
  }, [active, since]);

  return since ? Math.max(0, now - since) : 0;
}

export function duration(ms: number | undefined): string {
  if (ms === undefined) return "";
  return ms < 1000 ? `${Math.round(ms)}ms` : `${(ms / 1000).toFixed(1)}s`;
}

/** The URL hash as state — the only source of truth for which view is showing. */
export function useHash(): string {
  const [hash, setHash] = useState(() => window.location.hash);
  useEffect(() => {
    const onHash = () => setHash(window.location.hash);
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  return hash;
}

/** Sidebar timestamps. Server sends epoch seconds. */
export function ago(epochSeconds: number): string {
  const secs = Math.max(0, Date.now() / 1000 - epochSeconds);
  if (secs < 60) return "just now";
  if (secs < 3600) return `${Math.floor(secs / 60)}m ago`;
  if (secs < 86400) return `${Math.floor(secs / 3600)}h ago`;
  return `${Math.floor(secs / 86400)}d ago`;
}

/**
 * Close a popover on an outside click or Escape, and return the ref to wrap it in.
 * `mousedown`, not `click`: a drag from inside to outside fires a document click.
 */
export function useDismiss<T extends HTMLElement>(
  open: boolean,
  onClose: () => void,
  // A second "inside" region, for a trigger outside the ref'd element (else it re-opens).
  anchor?: RefObject<HTMLElement | null>,
) {
  const ref = useRef<T>(null);
  const close = useRef(onClose);
  close.current = onClose;
  // What had focus when this opened, read during the render that opens it: by the time an
  // effect runs, an `autoFocus` inside has already moved focus off it.
  const before = useRef<Element | null>(null);
  const wasOpen = useRef(false);
  if (open && !wasOpen.current) before.current = document.activeElement;
  wasOpen.current = open;

  useEffect(() => {
    if (!open) return;
    const outside = (event: MouseEvent) => {
      const target = event.target as Node;
      if (!ref.current || ref.current.contains(target)) return;
      if (anchor?.current?.contains(target)) return;
      close.current();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") close.current();
    };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("mousedown", outside);
      document.removeEventListener("keydown", escape);
      // Closing removes the focused element, which drops focus to <body> and sends a keyboard
      // user back to the top of the page. Hand it back to what opened this, once it has gone,
      // and only if nothing else has taken focus meanwhile.
      const back = before.current;
      setTimeout(() => {
        const lost = !document.activeElement || document.activeElement === document.body;
        if (lost && back instanceof HTMLElement && back.isConnected) {
          back.focus({ preventScroll: true });
        }
      });
    };
  }, [open, anchor]);

  return ref;
}

/** Day-bucket for grouping the chat list, by calendar day rather than elapsed hours. */
export function dayGroup(epochSeconds: number): string {
  const midnight = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((midnight(new Date()) - midnight(new Date(epochSeconds * 1000))) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  if (days < 30) return "Previous 30 days";
  return "Older";
}

/**
 * The rendered width of an element, so an SVG can be drawn at 1:1 rather than stretched: a chart
 * scaled to its tile scales its type and its bars with it. A callback ref, because a chart
 * mounts its frame only once it has something to draw.
 */
export function useWidth<T extends HTMLElement>(
  fallback: number,
): [(node: T | null) => void, number] {
  const [node, setNode] = useState<T | null>(null);
  const [width, setWidth] = useState(fallback);
  useLayoutEffect(() => {
    if (!node) return;
    // The content box: a frame's padding is not room to draw in.
    const observer = new ResizeObserver(([entry]) =>
      setWidth(Math.max(200, Math.round(entry.contentRect.width))),
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [node, fallback]);
  return [setNode, width];
}

/**
 * What one ref holds: its warehouses (from the refs list) and what Cube serves on it. Blank means
 * the default. An answer for a ref no longer asked about is dropped, so switching refs never
 * shows the last one's counts. Shared by the New chat dialog and the chat header, so the two
 * cannot disagree about one ref.
 */
export function useRefFacts(ref: string | null) {
  const [refs, setRefs] = useState<refsApi.Refs | null>(null);
  const [counts, setCounts] = useState<refsApi.ModelCounts | null>(null);
  const [unserved, setUnserved] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    refsApi
      .refs()
      .then(setRefs)
      .catch((e: Error) => setError(e.message));
  }, []);

  const name = ref === null ? "" : ref || refs?.default || "";
  useEffect(() => {
    if (!name) return;
    let current = true;
    setCounts(null);
    setUnserved("");
    refsApi
      .model(name)
      .then((found) => {
        if (!current) return;
        if (found.counts) setCounts(found.counts);
        else setUnserved(found.error || "Cube is not answering");
      })
      .catch((e: Error) => current && setUnserved(e.message));
    return () => {
      current = false;
    };
  }, [name]);

  return { refs, info: refs?.refs.find((r) => r.name === name), counts, unserved, error };
}
