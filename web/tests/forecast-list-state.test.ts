import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { emptyForecastList } from "../src/lib/forecastList.ts";

// The sidebar's empty line says what is happening: loading, failed, or really nothing yet. It never says "Nothing yet." while
// the list has not arrived or failed to arrive.
test("the empty forecast list says loading, failed or nothing yet, by what is known", () => {
  assert.equal(emptyForecastList("loading"), "Loading your forecasts…");
  assert.equal(emptyForecastList("failed"), "Couldn't load your forecasts. Refresh the page to try again.");
  assert.equal(emptyForecastList("ready"), "Nothing yet.");
});

test("the sidebar takes its empty line from that state, not a fixed Nothing yet", () => {
  const sidebar = readFileSync(new URL("../src/components/Sidebar.tsx", import.meta.url), "utf8");
  assert.match(sidebar, /emptyForecastList\(/);
  assert.doesNotMatch(sidebar, />Nothing yet\.</);
});

test("the app tracks whether the forecast list has loaded, and passes it to the sidebar", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  assert.match(app, /forecastsStatus=\{/);
});
