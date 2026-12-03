// Run with: node --test trigger/worker.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { SETTLE_CRON, dispatch, stepFor } from "./worker.js";

const toml = readFileSync(new URL("./wrangler.toml", import.meta.url), "utf8");
const crons = JSON.parse(toml.match(/^crons = (\[.*\])$/m)[1]);

test("the evening cron settles and the morning ones deal", () => {
  assert.ok(crons.includes(SETTLE_CRON));
  assert.deepEqual(crons.map(stepFor), ["deal", "deal", "settle"]);
});

test("dispatch starts arena.yml on main with the step", async () => {
  let seen;
  const fake = async (url, init) => {
    seen = { url, init };
    return { ok: true, status: 204, text: async () => "" };
  };
  assert.equal(await dispatch("deal", "tok", fake), 204);
  assert.equal(seen.url, "https://api.github.com/repos/marlowecanelli/arena/actions/workflows/arena.yml/dispatches");
  assert.equal(seen.init.method, "POST");
  assert.equal(seen.init.headers.Authorization, "Bearer tok");
  assert.deepEqual(JSON.parse(seen.init.body), { ref: "main", inputs: { step: "deal" } });
});

test("a refused token is an error, and so is a missing one", async () => {
  const refused = async () => ({ ok: false, status: 401, text: async () => "Bad credentials" });
  await assert.rejects(dispatch("deal", "tok", refused), /401: Bad credentials/);
  await assert.rejects(dispatch("deal", undefined, refused), /GITHUB_TOKEN is not set/);
});
