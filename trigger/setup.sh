#!/bin/bash
# Turns on the Cloudflare timer that starts the Arena job on time. Run it once:
#
#   bash /Users/marlowecanelli/Developer/arena/trigger/setup.sh
#
# It needs you for three things: approve the Cloudflare login in the browser,
# make a GitHub token on the page it opens, and paste that token when asked.
# The token is read without showing on screen, checked against GitHub, and sent
# to Cloudflare. It never goes into a file, the shell history or git.
set -uo pipefail
cd "$(dirname "$0")" || exit 1

# The Workers AI key in the repo's .env can't deploy Workers. If it's in the
# environment, wrangler uses it instead of the login and the deploy fails.
unset CLOUDFLARE_API_TOKEN CLOUDFLARE_ACCOUNT_ID

REPO="marlowecanelli/arena"
API="https://api.github.com/repos/$REPO"
WRANGLER=(npx --yes wrangler@latest)

stop() { echo; echo "Stopped: $1"; echo "Nothing is broken. Fix that and run this again; finished steps are skipped or harmless to repeat."; exit 1; }

command -v npx >/dev/null || stop "Node isn't installed (npx is missing)."

echo "Arena timer setup. Three steps, about five minutes."
read -r -p "Press Return to start. " _

echo
echo "1 of 3: log in to Cloudflare."
if "${WRANGLER[@]}" whoami 2>/dev/null | grep -qi "you are logged in"; then
  echo "Already logged in."
else
  echo "A browser tab opens. Log in with the Cloudflare account that runs the Arena's Workers AI models and click Allow."
  "${WRANGLER[@]}" login || stop "the Cloudflare login didn't finish."
fi

echo
echo "2 of 3: deploy the timer (worker.js with three daily cron times)."
"${WRANGLER[@]}" deploy || stop "the deploy failed. The error is above."

echo
echo "3 of 3: the GitHub token that lets the timer start the job and nothing else."
open "https://github.com/settings/personal-access-tokens/new?name=arena-trigger&description=Lets+the+Cloudflare+timer+start+the+Arena+job&target_name=marlowecanelli&expires_in=366&actions=write" 2>/dev/null
cat <<'MSG'
A GitHub page just opened. Some of this may already be filled in; check each one:
  Token name:          arena-trigger
  Resource owner:      marlowecanelli
  Expiration:          the longest it offers
  Repository access:   Only select repositories, then pick "arena"
  Permissions:         Repository permissions, Actions, "Read and write". Nothing else.
Click "Generate token" and copy it.
MSG
echo
read -r -s -p "Paste the token here (it won't show), then press Return: " TOKEN
echo
[ -n "$TOKEN" ] || stop "no token was pasted."

code=$(curl -s -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $TOKEN" \
  -H "Accept: application/vnd.github+json" "$API/actions/workflows/arena.yml")
[ "$code" = 200 ] || { unset TOKEN; stop "GitHub refused the token (HTTP $code). It needs access to the arena repo and the Actions permission."; }
echo "GitHub accepts the token."

printf '%s' "$TOKEN" | "${WRANGLER[@]}" secret put GITHUB_TOKEN >/dev/null || { unset TOKEN; stop "Cloudflare didn't take the token."; }
echo "The token is stored in Cloudflare as GITHUB_TOKEN."

# Prove the token can start the job, with the harmless verify step. Skip it
# if a run is already waiting: a new run in the same group would replace it.
busy=$(curl -s -H "Authorization: Bearer $TOKEN" "$API/actions/runs?per_page=20" \
  | grep -cE '"status": *"(queued|in_progress|waiting|pending)"')
if [ "$busy" = 0 ]; then
  code=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H "Authorization: Bearer $TOKEN" \
    -H "Accept: application/vnd.github+json" "$API/actions/workflows/arena.yml/dispatches" \
    -d '{"ref":"main","inputs":{"step":"verify"}}')
  if [ "$code" = 204 ]; then
    echo "The token started a verify run, so it can start the job: https://github.com/$REPO/actions"
  else
    echo "WARNING: the token can read the repo but couldn't start a run (HTTP $code)."
    echo "Give it Actions: Read and write on GitHub, then run this again."
  fi
else
  echo "A run is already going, so I didn't start a test run. The 6:07 am deal will be the test."
fi
unset TOKEN

echo
echo "Done. The timer fires at 6:07 am, 7:07 am and 6:40 pm Eastern (an hour later in summer)."
echo "The token runs out around $(date -v+366d '+%B %-d, %Y'). Put that on a calendar: when it expires the timer stops quietly."
