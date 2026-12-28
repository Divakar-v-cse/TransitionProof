// Vitest configuration.
//
// WHY A SEPARATE FILE
// -------------------
// `vite.config.ts` is consumed by the production build, and Vitest's `test` key is not
// part of Vite's own config type. Keeping the two files separate means `npm run build`
// stays byte-for-byte the same simple config it was, and the test setup can change
// without risking the artifact that ships.
//
// KANNADA: build config ಬೇರೆ, test config ಬೇರೆ. Build ಗೆ test ಸಂಬಂಧಿ ಏನೂ ತಿಳಿಯಬೇಕಿಲ್ಲ -
// ಹಾಗಾದರೆ build ಮುರಿಯುವ ಭಯ ಇಲ್ಲ.
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    // jsdom gives us document, localStorage and window events - everything the app
    // touches besides fetch, which every test mocks explicitly.
    environment: "jsdom",
    globals: true,
    setupFiles: ["./tests/setup.ts"],
    include: ["tests/**/*.test.{ts,tsx}"],
    // A test that forgets to restore a mock would leak into the next one.
    restoreMocks: true,
    clearMocks: true,
    reporters: ["default"],

    // Coverage (Phase C). Measured with @vitest/coverage-v8: the same engine that runs
    // the tests, so the numbers describe the code that actually executed.
    //
    // The thresholds are a floor, not a target: they sit just under what the suite
    // reaches today so that deleting tests, or adding an untested page, fails the run
    // instead of quietly lowering the number. Raise them when coverage rises.
    coverage: {
      provider: "v8",
      reporter: ["text-summary", "text", "lcov"],
      reportsDirectory: "./coverage",
      include: ["src/**/*.{ts,tsx}"],
      // main.tsx only mounts <App />; a type declaration file has no executable lines.
      exclude: ["src/main.tsx", "src/vite-env.d.ts"],
      thresholds: {
        statements: 60,
        branches: 45,
        functions: 45,
        lines: 60,
      },
    },
  },
});
