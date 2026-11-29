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
  },
});
