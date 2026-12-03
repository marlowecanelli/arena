// Starts the Arena's GitHub job on Cloudflare's clock.
//
// GitHub's own schedule started every run 12 to 22 hours late from November 30
// to December 2, 2026, so a 7:07 am deal could land at 8:44 pm. Cloudflare's
// cron triggers fire within a minute, and starting a GitHub workflow by hand
// (workflow_dispatch) skips GitHub's schedule queue. The job decides everything
// else: a second deal on the same day, or a deal on a day the market is
// closed, does nothing.
//
// Setup and deploy steps are in SETUP.md. The one secret is GITHUB_TOKEN, a
// fine-grained token that can only start this repo's workflows.

const REPO = "marlowecanelli/arena";
export const SETTLE_CRON = "40 23 * * *";

export function stepFor(cron) {
  return cron === SETTLE_CRON ? "settle" : "deal";
}

export async function dispatch(step, token, fetchFn = fetch) {
  if (!token) throw new Error("GITHUB_TOKEN is not set");
  const res = await fetchFn(
    `https://api.github.com/repos/${REPO}/actions/workflows/arena.yml/dispatches`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "arena-trigger",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "main", inputs: { step } }),
    },
  );
  if (!res.ok) {
    throw new Error(`GitHub answered ${res.status}: ${(await res.text()).slice(0, 200)}`);
  }
  return res.status;
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(dispatch(stepFor(event.cron), env.GITHUB_TOKEN));
  },
};
