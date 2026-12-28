// Playwright configuration (Phase C): critical journey + screenshot regression tests.
//
// WHY A SEPARATE, REAL-BROWSER SUITE
// ----------------------------------
// Vitest + jsdom proves behaviour but never lays a page out: CSS is not applied, the
// viewport has no size, nothing is painted. These tests launch a real Chromium build
// against the production bundle (`vite build` + `vite preview`), so a broken layout, a
// missing stylesheet or a route that only fails in a browser is caught here.
//
// NO BROWSER DOWNLOAD
// -------------------
// The default browser is the Microsoft Edge that ships with Windows (and is present on
// GitHub's ubuntu runners): `channel: "msedge"`. Setting PLAYWRIGHT_CHANNEL=chromium
// switches to Playwright's own bundled Chromium instead (CI does this after
// `npx playwright install chromium`), so the suite is not tied to one browser.
//
// THE BACKEND IS MOCKED AT THE NETWORK LAYER
// ------------------------------------------
// Every /api/v1 request is answered by `page.route` in e2e/support.ts. No server, no
// database, no PostgreSQL, and the tests are deterministic.
//
// KANNADA: ಇದು ನಿಜವಾದ ಬ್ರೌಸರ್ ನಲ್ಲಿ ಓಡುವ ಪರೀಕ್ಷೆ. jsdom ನಲ್ಲಿ CSS, viewport, ಬಣ್ಣ ಇಲ್ಲ -
// ಹಾಗಾಗಿ layout ತಪ್ಪುಗಳು ಕಾಣುವುದಿಲ್ಲ. ಇಲ್ಲಿ build ಆದ app ಅನ್ನು Edge/Chromium ನಲ್ಲಿ ತೆರೆದು
// ಪಯಣಗಳನ್ನು (login → dashboard → project) ನಡೆಸಿ, ತೆರೆಚಿತ್ರಗಳನ್ನು ಹೋಲಿಸುತ್ತೇವೆ.
import { defineConfig, devices } from "@playwright/test";

const channel = process.env.PLAYWRIGHT_CHANNEL ?? "msedge";
const PORT = 4173;

export default defineConfig({
  testDir: "./e2e",
  // The suite shares one preview server and the screenshots are compared one by one;
  // serial execution keeps the output readable and the server load trivial.
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,
  timeout: 30_000,
  expect: { timeout: 7_000 },
  // The list reporter for the log; the HTML report is always written to playwright-report/
  // (gitignored) so the CI artifact upload has a report to attach on green runs too - with
  // only "list", a passing run produced no files and upload-artifact warned that the path
  // was empty. open: "never" keeps a headless run from trying to launch a browser UI.
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  // One baseline per test name. Snapshots live next to the tests so a visual change is
  // visible in the diff of the pull request that caused it.
  snapshotPathTemplate: "{testDir}/__screenshots__/{arg}{ext}",
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    channel,
    // A fixed viewport: screenshots must not depend on the size of the window that
    // happened to run them.
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 1,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "desktop",
      use: { ...devices["Desktop Chrome"], channel, viewport: { width: 1280, height: 800 } },
    },
  ],
  webServer: {
    // Build first: `playwright test` must never test a stale dist/.
    command: `npm run build && npm run preview -- --host 127.0.0.1 --port ${PORT} --strictPort`,
    url: `http://127.0.0.1:${PORT}`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    stdout: "ignore",
    stderr: "pipe",
  },
});
