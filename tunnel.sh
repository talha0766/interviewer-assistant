#!/bin/bash
# Public HTTPS address for the app (for the meeting bot), via a free Cloudflare quick tunnel.
#
# Same as `cloudflared tunnel --url http://localhost:5050`, except it waits as long as Cloudflare needs to hand out
# an address. cloudflared itself gives up after 15 seconds, and Cloudflare sometimes takes 20+.
#
#   bash tunnel.sh          # tunnel to port 5050
#   bash tunnel.sh 8080     # another port
# Leave it running during the interview; Control+C closes the tunnel.


#bash ~/Desktop/update_app.sh ~/Desktop/integrity_update2.zip
#cd ~/Desktop/interviewer_assistant_mock_v2 && bash tunnel.sh
PORT="${1:-5050}"
command -v cloudflared >/dev/null || { echo "cloudflared isn't installed: brew install cloudflared"; exit 1; }

echo "Asking Cloudflare for a tunnel address (this can take up to a minute)…"
JSON=""
for try in 1 2 3 4 5; do
  JSON=$(curl -sS --max-time 120 -X POST -H "Content-Type: application/json" https://api.trycloudflare.com/tunnel) && [ -n "$JSON" ] && break
  echo "  no answer (try $try of 5), asking again…"; JSON=""; sleep 3
done
[ -n "$JSON" ] || { echo "Cloudflare didn't answer. Try again in a few minutes."; exit 1; }

# The answer has the address and the tunnel's credentials; cloudflared takes the credentials as a "token".
OUT=$(python3 -c '
import base64, json, sys
d = json.loads(sys.stdin.read())
r = d.get("result") or {}
if not d.get("success") or not r.get("hostname"):
    sys.exit("Cloudflare refused: " + json.dumps(d.get("errors") or d)[:300])
tok = {"a": r["account_tag"], "s": r["secret"], "t": r["id"]}
print(r["hostname"], base64.b64encode(json.dumps(tok).encode()).decode())
' <<<"$JSON") || exit 1
HOST="${OUT%% *}"; TOKEN="${OUT#* }"

echo
echo "  Public address of this app:  https://$HOST"
printf "https://%s" "$HOST" | pbcopy 2>/dev/null && echo "  (copied: paste it into the mock page)"
echo "  It starts working a few seconds after the lines below say 'Registered tunnel connection'."
echo

exec cloudflared tunnel --no-autoupdate run --token "$TOKEN" --url "http://localhost:$PORT"