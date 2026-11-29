import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// jsdom does not implement these two browser APIs. Recharts measures its container with
// ResizeObserver and some layout code reads matchMedia, so without the stubs a chart page
// throws before it renders anything - a failure that says nothing about the code.
class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

if (!("ResizeObserver" in globalThis)) {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
}

if (!window.matchMedia) {
  vi.stubGlobal(
    "matchMedia",
    vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  );
}

// RTL unmounts between tests; the token store is real localStorage, so it must be reset
// too. A token left behind by one test would silently authenticate the next one.
afterEach(() => {
  cleanup();
  localStorage.clear();
});
