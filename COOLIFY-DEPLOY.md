# NEW Hermes sales resource: approved but NOT deployed on Coolify

Dify pilot source was deleted by owner approval. No Dify service was installed.
Existing webchat and management Hermes stay unchanged.

## Verified in workspace
Source848fc0ad8be766b9dc10fe42bd80b5fc2d45d95c, checksum in HERMES-SOURCE.json.
Python3.14.8, editable install (upstream wheel build blocked), mcp/web extras plus
aiohttp3.14.3. Actual bootstrap/startup5-tool audit passed; API health/capabilities200.
No live model/customer data call. Runtime in workspace/tmp is NOT a managed deployment.

## Blocker
workspace_shell is isolated uid10001 for development/tests. No permitted Coolify
API/deployment tool or host access. Do not bypass with root/sudo/Docker socket.
Docker build, deployed volume persistence and live model have NOT been verified.

## Operator resource spec
Create NEW repository/branch/resource, not the old auto-deploy webchat main.
Source is locally Git-committed only: publish to a reviewed location without
triggering old webhook, then connect new resource to that source.
Use compose.hermes.json (JSON is valid Compose YAML), Dockerfile.hermes.
Image/source/digest pinned. Two new services, no Postgres/Redis/vector database.
Starting runtime budgets1GiB/1CPU and256MiB/0.5CPU, NOT load guarantees.
Measure startup/chat peak memory before public use; don't reduce current budgets.

Generate NEW MERLY_SALES_API_KEY>=32 random chars, fresh PILOT_ACCESS_KEY and
PILOT_SESSION_SECRET. No owner default key. Enter secrets in runtime, not chat/Git.
Gateway gets NO Haravan token. Read-only Haravan token only in isolated adapter.
Only three NEW named volumes. Audit volume read-only in gateway. No production DB,
owner home/auth/skills/memories, Telegram keys or host/Docker mounts.
Raw Hermes API has no host port. Gateway loopback8789 requires pilot authorization.
This is not the public widget. Proxy/auth/TLS/rate controls need separate review.

## Model and acceptance
Configure model/provider with dedicated runtime's own config/setup and credential.
Do not copy management Hermes auth directory. Workspace instance has no real model
credential; health200 does NOT mean it can answer. Global memory/profile injection,
multiplexing and tools other than merly stay off. Re-audit after config changes.
Approve data terms and model cost before *_APPROVED flags1; set provider budgets,
transcript retention/access/deletion and customer privacy notice.

Test real size->heel/corrections/promos, tool-grounded facts, session isolation,
images/links, denied mutations/injection, latency and costs. Metadata/promotion
publication still require approved real data. No automatic cutover. Route website
only after real acceptance. Rollback only new resources, never delete old volumes.

## Model provider: OpenAI Platform

OpenRouter currently refuses inference from the production server (HTTP 400
"Request path cannot be relayed" on chat/completions and responses, while
/api/v1/key works). To use OpenAI Platform directly, on the hermes-sales service:

- `MERLY_SALES_PROVIDER=openai`
- `OPENAI_API_KEY=<key from platform.openai.com>` (hermes-sales only; the gateway refuses it)
- `MERLY_OPENAI_MODEL=<model id from the OpenAI dashboard>`

Startup replaces only our own managed OpenRouter/Gemini model settings with
`provider: openai-api`, `base_url: https://api.openai.com/v1` (a backup of the old
config is kept). Hermes uses the Responses API with `store: false`. Switch back by
setting `MERLY_SALES_PROVIDER=openrouter` (or `gemini`) and redeploying.

Trying a stronger model for sales advice: change only `MERLY_OPENAI_MODEL` on
hermes-sales (for example from `gpt-6-luna` to `gpt-6.1-terra`) and redeploy.
Compare a few size-chip conversations in /admin ("lời tư vấn chốt đơn sau khi
chọn size", add-to-cart funnel) and the OpenAI usage page before keeping it.

## Size chip: cards first, AI advice second

A size chip on the website sends `{"message":…, "fast":true}`. If the message is
a literal model+size stock question, the read-only Haravan shortcut answers in
seconds with cards. When at least one card is in stock, the page then sends
`{"advise":true}`: one AI turn (allowed once per card result, same AI budgets)
writes a short recommendation from the shown cards, one sourced benefit via
`get_policy`, and the "Thêm vào giỏ" call to action. Typed questions still go to
the AI first. Advice turns are counted separately in /admin.

## Khuyến mãi trên website (hermes-sales)

The bot reads every Haravan program (`promotions`) that is enabled, running now
and sold on the web channel, refreshed every 5 minutes, and matches it to
products (by product, variant or collection). Stock cards show the program
("🎁 Giảm 30% · … · đến 31/12") and the AI mentions it when closing.

- `MERLY_PROMOTIONS_ENABLED=0` turns this off (default on when the Haravan token exists).
- Discount codes are read only when Haravan marks them as shown on the website.
  Haravan's docs do not name that field, so run in the hermes-sales terminal:
  `cd /app/merly-adapter && python vendor/promotions.py --inspect` (read-only; lists programs, codes
  and their true/false fields), find the field that is `true` only for the codes
  shown on merlyshoes.com, and set `MERLY_DISCOUNT_WEB_FIELD=<that field>`.
  Unset = no codes are mentioned. (Checked 2026-12-04: Haravan codes carry no such
  field and most are personal codes, so leave it unset.)
- `--inspect` prints, for every program, whether the bot reads it and why not
  (off, expired, gift/combo type, time-window only, customer group only, not on
  web).
- `--find-display-flag` compares programs/codes shown vs not shown on the
  website (admin "Hiển thị" toggle) and prints the API field that separates them.
