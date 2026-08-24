# API chat cho widget

Endpoint để trang web bên ngoài (vd `vina.nz`) gọi tới agent. Widget do phía site
tự viết; panel chỉ cung cấp API.

## Hai tầng, hai khoá

| | Tầng khách | Tầng admin |
|---|---|---|
| Khoá | `HERMES_WIDGET_PUBLIC_KEY` | `HERMES_WIDGET_ADMIN_KEY` |
| Đặt ở đâu | nằm lộ trong JS của trang | chỉ ở phía máy chủ của bạn |
| Tool | chỉ `HERMES_WIDGET_GUEST_TOOLSETS` (mặc định `rag`) | theo cấu hình sẵn có |
| Ngữ cảnh nội bộ | **không** (chạy `--ignore-rules`) | có |
| Độ dài câu hỏi | 2 000 ký tự | 20 000 ký tự |
| Tần suất | 6 lần/phút/IP | 30 lần/phút/IP |

Hai khoá này **tách rời** `HERMES_PANEL_API_KEY`. Khoá quản trị không chat được,
khoá widget không quản trị được. Lộ khoá widget chỉ mất quyền chat.

## Gọi thử

```bash
curl -X POST https://agentcrm.vina.nz/api/chat \
  -H "Authorization: Bearer $HERMES_WIDGET_PUBLIC_KEY" \
  -H "Content-Type: application/json" \
  -d '{"message":"Bên mình có dịch vụ gì?"}'
```

```json
{"ok": true, "data": {"answer": "...", "tier": "guest"}, "error": null}
```

## Nhúng vào trang

```js
const res = await fetch("https://agentcrm.vina.nz/api/chat", {
  method: "POST",
  headers: {
    "Authorization": "Bearer " + WIDGET_PUBLIC_KEY,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({ message: text }),
});
const { ok, data, error } = await res.json();
```

Đừng gửi kèm `credentials: "include"` — API không nhận cookie, và server cũng
không trả `Access-Control-Allow-Credentials`.

## Mã lỗi

| Mã | Nghĩa | Xử lý ở widget |
|---|---|---|
| 400 | câu hỏi trống | không gửi khi ô nhập rỗng |
| 401 | thiếu/sai khoá | kiểm tra lại khoá công khai |
| 413 | câu hỏi quá dài | cắt bớt trước khi gửi |
| 429 | hỏi quá nhanh | đọc header `Retry-After` rồi thử lại |
| 502 | agent chưa trả lời được | thường do chưa cấu hình model trong panel |
| 503 | đang kín chỗ | đọc `Retry-After` rồi thử lại |

## Bật cho một site

```bash
bash install.sh --mode vps --domain agentcrm.vina.nz \
  --widget-origin 'https://vina.nz,https://www.vina.nz'
```

`HERMES_WIDGET_ORIGINS` để trống thì **không site nào** gọi được từ trình duyệt.

## Điều cần hiểu đúng

CORS **không phải** là lớp phân quyền. Nó chỉ ngăn trang web khác gọi bằng trình
duyệt; `curl` thì bỏ qua nó hoàn toàn. Thứ thực sự chặn lạm dụng là: khoá theo
tầng, giới hạn tần suất, và tầng khách bị khoá cứng bộ tool.

Về bộ tool của tầng khách: để trống `HERMES_WIDGET_GUEST_TOOLSETS` **không** có
nghĩa là cấm tool — Hermes hiểu "không chỉ định" là "dùng toàn bộ tool đã cấu
hình". Panel vì thế luôn ép về `rag` khi giá trị rỗng. Tên một MCP server cũng là
một toolset hợp lệ, nên `rag` cho khách đúng quyền đọc tài liệu và không hơn.

## Chi phí mỗi lượt hỏi

Đo trên VPS thật: mỗi lượt sinh một tiến trình `hermes -z` riêng, tốn **~192 MB
RAM** và **~12,5 giây** kể cả khi lỗi. Vì vậy panel chặn trần **3 lượt chạy đồng
thời** (`MAX_CONCURRENT` trong `chat_service.py`) và trả 503 khi kín, thay vì
xếp hàng — khách đã đợi 12 giây, bắt đợi thêm hàng đợi thì họ bấm lại và mọi thứ
tệ hơn.

Nếu widget cần phục vụ đông hơn, đừng nâng con số này lên trước khi nâng RAM:
trên máy 4GB, khoảng 10 lượt đồng thời là hết bộ nhớ và kéo sập cả bot Zalo.

⚠️ Nếu bật RAG cho khách, kho tài liệu phải là kho **riêng cho khách**. Dùng
chung kho nội bộ là khách hỏi khéo sẽ moi được dữ liệu nội bộ.
