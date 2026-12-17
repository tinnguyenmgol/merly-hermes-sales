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

The bot follows the website's own promotion list: every 5 minutes it asks
`https://merlyshoes.com/promotions.json` (the same list the Haravan "Display
Promotion" app shows), which contains only programs and codes whose admin toggle
"Hiển thị trên website" is on. Details (discount, dates, products) come from the
Haravan Admin API; a program/code is used only if it is also enabled, running now,
sold on the web channel, not time-window-only and not limited to a customer group.
Turning "Hiển thị" on/off in Haravan is the only control; there is no manual list.

- Stock cards show automatic programs ("🎁 Giảm 30% · … · đến 31/12"). Codes
  (e.g. MER20NEW) are not put on cards; the AI names them and says to enter the
  code at checkout.
- If the website list cannot be read, the last good list is kept; before the first
  successful read the bot says it cannot check promotions right now.
- `MERLY_PROMOTIONS_ENABLED=0` turns this off (default on when the Haravan token exists).
- `cd /app/merly-adapter && python vendor/promotions.py --inspect` (read-only) prints
  the website list, then for every Haravan program and every website code whether
  the bot reads it and why not (not shown on website, off, expired, gift/combo
  type, time-window only, customer group only, not on web).

## Chi phí AI trên /admin (sales-gateway)

Mỗi lượt chat ghi số token AI đã dùng (Hermes cộng mọi lần gọi model trong
lượt, kể cả lượt sửa lại và lượt lỗi) và chi phí USD tính theo giá lúc ghi.
/admin → "Chi phí AI": tổng, ước tính 30 ngày, mỗi khách, mỗi khách có thêm
vào giỏ, mỗi lượt AI, thời gian AI trả lời, theo ngày, lượt tốn nhất, và chi
phí nếu cùng lượng chat chạy model khác.

- `MERLY_AI_MODEL_LABEL` (mặc định `gpt-6-luna`), `MERLY_AI_PRICE_INPUT_PER_M`
  (0.10) và `MERLY_AI_PRICE_OUTPUT_PER_M` (0.50): USD / 1 triệu token. Khi đổi
  model, sửa cả 3 biến này ở sales-gateway; lượt cũ giữ giá cũ.
- `MERLY_AI_COMPARE` (mặc định `GPT-6 Sol:2:10`): tối đa 3 model để so sánh,
  dạng `Tên:giá_vào:giá_ra`, cách nhau bằng dấu phẩy.
- Ước tính chưa trừ giảm giá cache, nên thường cao hơn hoá đơn OpenAI một chút.
- Lượt tra tồn nhanh theo mã không gọi AI nên không tốn phí.

## Đơn hàng sau khi chat

- Khi khách chat, khung chat trên merlyshoes.com ghi mã phiên chat ẩn danh vào giỏ hàng Haravan của khách (`merly_chat`, thêm `merly_chat_cart=1` nếu khách thêm vào giỏ ngay trong chat). Thông tin có sẵn trên giỏ (ví dụ `merly_partner_code` của hệ thống partner) được đọc lại và giữ nguyên.
- Haravan chép thông tin đó sang đơn hàng (`note_attributes`). Service `hermes-sales` đọc đơn qua Haravan API (`HARAVAN_ACCESS_TOKEN`, cần quyền đọc đơn hàng) và chỉ trả về số đơn, giá trị, trạng thái huỷ, mã phiên chat. Không trả về tên, số điện thoại hay địa chỉ khách.
- /admin → Tổng quan → "Đơn hàng sau khi chat". Kết quả được giữ trong bộ nhớ đệm 10 phút; tối đa 30 ngày.
- Tắt: `MERLY_CHAT_ORDERS_ENABLED=0` trên `hermes-sales`.
- Deploy cả `hermes-sales` lẫn `sales-gateway`. Chỉ đơn đặt sau khi bản này chạy mới được nhận ra.

## Sổ tay phối đồ (style_guide)

- /admin → "Sổ tay phối đồ": chủ shop ghi ý → AI soạn mục (tiêu đề, "Dùng khi", nội dung) → sửa → Bật. Mục đang bật được `sales-gateway` gửi sang `hermes-sales` (`POST /handbook` trên cổng nội bộ 8644), lưu ở `handbook.json` cạnh `CATALOG_CACHE_PATH` (đổi bằng `MERLY_HANDBOOK_PATH`).
- Mỗi lượt chat bot chỉ nhận mục lục; nội dung từng mục được mở khi cần bằng công cụ chỉ-đọc `style_guide` (công cụ MCP thứ 6). Bot và khách không ghi được vào sổ tay.
- Khi deploy, `hermes-sales` tự thêm `style_guide` vào danh sách công cụ được phép của volume cũ (chỉ khi danh sách đang đúng 5 công cụ cũ; có bản sao lưu `config.before-style-guide-tool-*.yaml`).
- Deploy cả `hermes-sales` và `sales-gateway`. Nếu /admin báo "Bot chưa nhận bản mới nhất", bấm "Tải lại" để gửi lại.

## Hàng chờ khi nhiều khách hỏi cùng lúc

Khi bot đang bận trả lời đủ số câu cùng lúc (`MERLY_AI_CONCURRENT`, mặc định 2),
khách tiếp theo không bị từ chối nữa mà được xếp hàng. Trang chat tự hỏi lại
sau vài giây và báo khách đang ở lượt thứ mấy; khách không cần gửi lại.
Chờ trong hàng không tốn lượt AI và không bị tính vào giới hạn tin nhắn/phút.

Có thể chỉnh trong Coolify (service **sales-gateway**), không bắt buộc:

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `MERLY_AI_QUEUE_MAX` | 6 | Số khách tối đa trong hàng (0 = tắt hàng chờ, 0–20) |
| `MERLY_AI_QUEUE_WAIT` | 40 | Số giây tối đa một khách phải chờ (5–60) |

Quá số người hoặc quá thời gian chờ, khách nhận câu cũ "đợi khoảng một phút rồi gửi lại".
Câu hỏi tồn kho có mã + size không xếp hàng: bot tra kho trực tiếp như trước.

## Danh mục sản phẩm: chỉ một tiến trình tải từ Haravan

Trong container **hermes-sales**, phần tra kho tải danh mục từ Haravan mỗi 4 phút
và ghi ra file `CATALOG_CACHE_PATH`; phần công cụ của AI chỉ đọc file đó
(trước đây cả hai cùng tải và cùng ghi, gấp đôi dữ liệu mạng và ổ đĩa).
Nếu file không được cập nhật quá 7 phút, phần công cụ AI tự tải để không bị cũ.

## Tốc độ trả lời của AI

- **Mức suy nghĩ**: mỗi câu khách gửi được yêu cầu `reasoning_effort: low`. Trước đây khoảng 79% chữ AI viết ra là phần suy nghĩ ẩn. Muốn quay về mức mặc định của Hermes thì đặt `MERLY_REASONING_EFFORT=default` trên **sales-gateway**. Các giá trị cho phép: `none`, `minimal`, `low`, `medium`, `high`.
- **Kết quả tra kho gọn cho AI**: AI chỉ đọc bản gọn, không có link ảnh, link trang của mẫu không khớp, hay danh sách cửa hàng hết hàng lặp lại. Bản đầy đủ được giữ 15 phút trong `stock-reports/`, cạnh `CATALOG_CACHE_PATH`. Gateway lấy lại bản đầy đủ để vẽ thẻ sản phẩm và kiểm tra, nên thẻ không thay đổi. Phải deploy **cả hermes-sales và sales-gateway**.
