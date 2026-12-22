// Reads and writes that cannot throw. A browser can refuse storage (privacy modes, blocked cookies) or run out of room, and
// the console must still open then, with the default for anything it could not read.
export type KeyValue = Pick<Storage, "getItem" | "setItem" | "removeItem">;
export type StoreGetter = () => KeyValue | null;

export function readFrom(get: StoreGetter, key: string): string | null {
  try {
    return get()?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

// True when the value was written. A refused or full store returns false and the setting lasts only for this page.
export function writeTo(get: StoreGetter, key: string, value: string): boolean {
  try {
    const store = get();
    if (!store) return false;
    store.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}

export function removeFrom(get: StoreGetter, key: string): void {
  try {
    get()?.removeItem(key);
  } catch {
    /* a refused store holds nothing to remove */
  }
}

// The accessors read the global only when called, and a refused global throws, so each one is guarded.
export const localStore: StoreGetter = () => {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
};

export const sessionStore: StoreGetter = () => {
  try {
    return globalThis.sessionStorage ?? null;
  } catch {
    return null;
  }
};
