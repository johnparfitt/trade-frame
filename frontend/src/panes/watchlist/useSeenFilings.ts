import { useCallback, useSyncExternalStore } from "react";

// One shared set per key for the whole table. Each cell used to keep its own
// copy and write that copy back, so a later click erased earlier marks.
const SEEN_KEY = "tf.seenFilings";
const UPGRADES_KEY = "tf.seenUpgrades";
const DISMISSED_KEY = "tf.dismissedFilings";

function loadStored(key: string): Set<string> {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? new Set(parsed.map(String)) : new Set();
  } catch {
    return new Set();
  }
}

function saveStored(key: string, ids: Set<string>): void {
  try {
    localStorage.setItem(key, JSON.stringify([...ids]));
  } catch {
    // Ignore quota/availability errors — this state is a nicety, not critical.
  }
}

function sameIds(a: Set<string>, b: Set<string>): boolean {
  if (a.size !== b.size) return false;
  for (const id of a) if (!b.has(id)) return false;
  return true;
}

function createIdStore(key: string) {
  let ids = loadStored(key);
  const listeners = new Set<() => void>();

  function emit() {
    for (const listener of listeners) listener();
  }

  function subscribe(listener: () => void) {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }

  function getSnapshot() {
    return ids;
  }

  function addMany(incoming: string[]) {
    const next = new Set(ids);
    for (const id of loadStored(key)) next.add(id);
    let changed = false;
    for (const id of incoming) {
      if (!id || next.has(id)) continue;
      next.add(id);
      changed = true;
    }
    if (!changed && sameIds(next, ids)) return;
    ids = next;
    saveStored(key, ids);
    emit();
  }

  if (typeof window !== "undefined") {
    window.addEventListener("storage", (event) => {
      if (event.key !== key) return;
      const next = loadStored(key);
      if (sameIds(next, ids)) return;
      ids = next;
      emit();
    });
  }

  return { subscribe, getSnapshot, addMany };
}

const seenFilings = createIdStore(SEEN_KEY);
const seenUpgrades = createIdStore(UPGRADES_KEY);
const dismissedFilings = createIdStore(DISMISSED_KEY);

export function useSeenFilings() {
  const seen = useSyncExternalStore(seenFilings.subscribe, seenFilings.getSnapshot);
  const isSeen = useCallback((id: string) => seen.has(id), [seen]);
  const markSeen = useCallback((id: string) => seenFilings.addMany([id]), []);
  const markSeenMany = useCallback((ids: string[]) => seenFilings.addMany(ids), []);
  return { isSeen, markSeen, markSeenMany };
}

export function useSeenUpgrades() {
  const seen = useSyncExternalStore(seenUpgrades.subscribe, seenUpgrades.getSnapshot);
  const isSeen = useCallback((id: string) => seen.has(id), [seen]);
  const markSeenMany = useCallback((ids: string[]) => seenUpgrades.addMany(ids), []);
  return { isSeen, markSeenMany };
}

export function useDismissedFilings() {
  const dismissed = useSyncExternalStore(dismissedFilings.subscribe, dismissedFilings.getSnapshot);
  const isDismissed = useCallback((id: string) => dismissed.has(id), [dismissed]);
  const dismissMany = useCallback((ids: string[]) => dismissedFilings.addMany(ids), []);
  return { isDismissed, dismissMany };
}
