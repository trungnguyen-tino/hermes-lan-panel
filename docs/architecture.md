# Kiến trúc và những bẫy đã trả giá

Tài liệu này ghi **vì sao** panel làm như đang làm, và những hành vi của hệ thống bên ngoài mà đọc code
của repo này không thể biết được. Cái gì code tự nói được thì ở đây chỉ trỏ đường, không chép lại.

Phần lớn bằng chứng nằm ở **repo khác**, trên máy đã cài:

| Nguồn | Đường dẫn trên VPS |
|---|---|
| Hermes Agent (core) | `/opt/hermes/hermes-agent/` |
| Plugin Zalo | `/root/.hermes/plugins/zalo-personal/` |
| Cấu hình Hermes | `/root/.hermes/config.yaml`, `/root/.hermes/.env` |
| Cấu hình dịch vụ | `/opt/hermes/.env` (systemd nạp cho mọi service) |

## Vì sao có hai chế độ

Panel ban đầu chỉ phục vụ LAN sau Nginx Proxy Manager: NPM lo TLS, panel chỉ cần nghe HTTP. Khi đưa lên
VPS riêng thì không còn NPM, mà panel lại chạy `root` và có quyền `systemctl` — phơi HTTP trần ra
Internet là mất máy.

Chế độ `vps` vì thế không phải là "thêm Caddy" mà là **đổi mô hình phơi cổng**: panel và chat UI lùi về
`127.0.0.1`, Caddy là thứ duy nhất nghe ngoài, UFW chỉ mở cổng của Caddy. Chế độ `lan` giữ nguyên không
đổi một dòng — bản đang chạy trong mạng nội bộ nâng cấp lên vẫn hoạt động như cũ.

## Vì sao panel và chat UI không chung một cổng

**Cả hai đều sở hữu `/api/*`.** Panel có `/api/status`, `/api/zalo/...`; chat UI của Hermes cũng có
`/api/sessions`, `/api/status`, và hàng trăm đường dẫn khác. Đặt chung một origin thì phải viết lại
đường dẫn cho một bên — mong manh và sẽ vỡ mỗi lần Hermes nâng cấp.

Giải pháp: **một domain, hai cổng TLS**. Panel ở `443`, chat UI ở `9443`, dùng chung chứng chỉ. Không
tách subdomain vì như vậy phải xin thêm cert và thêm bản ghi DNS.

⚠️ Caddy **không gác gì** cho chat UI. Nó chỉ được publish khi chat UI có mật khẩu riêng của Hermes
(`dashboard.basic_auth` trong `config.yaml`); nếu không, installer bỏ hẳn cổng đó thay vì mở một chat
UI trần ra Internet. UFW đi theo đúng điều kiện này.

## Ba loại khoá, cố ý tách rời

| Khoá | Dùng cho | Nếu lộ |
|---|---|---|
| `HERMES_PANEL_API_KEY` | gọi API quản trị thay cookie | mất quyền quản trị máy |
| `HERMES_WIDGET_ADMIN_KEY` | chat tầng admin | mất quyền chat đầy đủ |
| `HERMES_WIDGET_PUBLIC_KEY` | chat tầng khách | chỉ mất quyền chat hạn chế |

Khoá widget công khai **nằm lộ thiên trong JavaScript** của trang web nhúng — coi như ai cũng biết.
Đó là lý do nó không được dùng chung với khoá quản trị.

## Bất biến khi sửa code

1. `auth.json` → `active_provider` **được Hermes ưu tiên hơn** `config.yaml` → `model.provider`. Đổi
   provider mà không đồng bộ trường này thì bot vẫn chạy provider cũ.
2. Plugin Zalo chỉ tự chạy sidecar khi đã có `ZALO_PERSONAL_OWNER_UID`, nhưng UID chỉ biết được **sau**
   khi quét QR. Panel tự spawn sidecar cho bước QR rồi bàn giao lại cho gateway; session lưu trên đĩa
   nên không phải quét lại.
3. Với Codex, `model.default` **không được rỗng** và phải nằm trong catalog ChatGPT — rỗng hoặc slug lạ
   làm hỏng cron job.
4. Cấu hình phải ghi vào **cả hai** kho `.env` (`/opt/hermes/.env` cho systemd, `HERMES_HOME/.env` cho
   Hermes). Chỉ ghi một nơi là panel và gateway hiểu khác nhau.
5. Không dùng `hermes config set` cho khoá kênh chat: CLI chỉ lưu những khoá nó *biết* vào `.env`, khoá
   lạ bị đẩy sang `config.yaml` — nơi gateway không đọc bằng `os.getenv`. Cấu hình trông như đã lưu mà
   không có tác dụng.

## Phân quyền Zalo — bốn biến, đừng nhầm

| Biến | Ai gác | Format |
|---|---|---|
| `ZALO_PERSONAL_OWNER_UID` | plugin | uid **thô** |
| `ZALO_PERSONAL_ALLOWED_USERS` | plugin (được nhắn bot) | uid **thô** |
| `ZALO_PERSONAL_ALLOWED_USER_IDS` | Hermes core (**được gọi tool**) | **có tiền tố `zalo:`** |
| `ZALO_PERSONAL_ALLOW_ALL_USERS` | Hermes core | tắt toàn bộ gác quyền |

Hai biến giữa gần trùng tên nhưng **khác format**. Core so khớp với `user_id`, mà adapter đặt
`user_id = f"zalo:{from_uid}"` cho người không phải chủ, còn core chỉ tách theo `@` chứ không xử lý `:`
(xem `gateway/authz_mixin.py`, hàm dựng `check_ids`). Ghi uid trần vào `ALLOWED_USER_IDS` thì phép giao
tập trả rỗng → **bot im lặng, không lỗi, không log**. Panel tự thêm tiền tố hộ trong `zalo_settings.py`.

Ngoài `.env` còn **đường cấp quyền thứ hai**: pairing store ở
`HERMES_HOME/platforms/pairing/`. `hermes pairing approve` ghi vào đó, **không** ghi vào `.env`. Hai
đường hợp nhất với nhau. Với nhiều nhân viên thì pairing tiện hơn — họ nhắn bot, bot gửi mã, chủ duyệt.

## Bẫy của `hermes -z` (dùng cho API chat)

Đọc từ `hermes_cli/oneshot.py`. Cả ba đều ảnh hưởng trực tiếp tới an toàn:

1. **Chạy ở chế độ YOLO** — `HERMES_YOLO_MODE=1`, mọi lệnh gọi tool tự động được duyệt, không hỏi lại.
2. **`--toolsets` rỗng là fail-open** — hàm chuẩn hoá trả `None` khi rỗng, và Hermes hiểu `None` là
   "dùng toàn bộ tool người dùng đã cấu hình". Truyền chuỗi rỗng để *cấm* tool hoá ra lại *mở hết*.
   Tầng khách vì thế luôn truyền toolset tường minh.
3. **Mặc định vẫn tiêm memory / AGENTS.md của chủ** như một lượt chat thường → phải `--ignore-rules`
   cho phiên của khách lạ.

Một điều hữu ích: **tên MCP server cũng là một toolset hợp lệ**. Nên `-t rag` cho khách đúng quyền đọc
tài liệu và không hơn. Các toolset dựng sẵn đều quá rộng — `safe` (dù tên vậy) vẫn gồm `web` +
`vision` + `image_gen`.

**Chi phí:** mỗi lượt là một tiến trình Python mới, đo thực tế **~192 MB và ~12,5 giây**, kể cả khi
lỗi. Trên VPS 4 GB, khoảng 10 lượt đồng thời là hết RAM và kéo sập cả bot Zalo — đó là lý do có trần
`MAX_CONCURRENT` trong `chat_service.py`. Muốn phục vụ đông hơn phải bỏ `-z` mà nối vào gateway
WebSocket thường trú, không phải nâng con số đó lên.

## Những chỗ "im lặng" đã mất thời gian để tìm ra

| Triệu chứng | Nguyên nhân thật |
|---|---|
| Bot không trả lời tin nhóm dù đã @tag | Xem mục *"Sidecar phải là service riêng"* bên dưới — gốc rễ nằm ở thứ tự khởi động, không phải ở khâu nhận diện tag |
| Cài lại installer nhưng code panel không đổi | Nâng cấp dựa vào `git pull --ff-only` (`install.sh`); pull hỏng — ví dụ checkout đang ở nhánh fetch tay — thì nó chỉ **ghi CẢNH BÁO rồi dùng bản cũ**, cài vẫn báo thành công. Kiểm bằng `git -C /opt/hermes-panel log --oneline -1` sau khi cài |
| Caddyfile ghi ra nhưng không có tác dụng | systemd override trỏ Caddy sang file khác. Installer chế độ `vps` tự phát hiện và dời override ra `.bak` |
| Rate limit chặn nhầm mọi người | Sau reverse proxy, `request.client.host` luôn là `127.0.0.1` nên hạn mức "mỗi IP" thành hạn mức chung. Chỉ tin `X-Forwarded-For` khi peer là loopback (`deps.rate_limit_ip`) |
| Lệnh `pgrep -f` / `pkill -f` báo sai hoặc tự giết phiên SSH | Chuỗi tìm kiếm nằm trong chính cmdline của lệnh đang chạy. Luôn viết dạng `serv[e]r.js` |
| Test rate-limit "không chặn" | Mỗi request mất ~12,5 giây nên 8 lần tuần tự trải 100 giây, vượt cửa sổ 60 giây. Phải bắn song song |

## Sidecar phải là service riêng, chạy trước gateway

Đây là lỗi tốn nhiều thời gian nhất, vì mọi thứ đều trông như đang hoạt động.

Ban đầu sidecar Zalo là **tiến trình con của gateway**, nên nằm trong cgroup
`system.slice/hermes-gateway.service`. Hệ quả dây chuyền:

1. `systemctl restart hermes-gateway` → systemd giết cả cgroup → sidecar chết theo
2. Gateway khởi động lại, adapter gọi `/health` của sidecar gần như ngay lập tức → *Connection refused*
3. Adapter đọc **uid của chính bot** từ đúng lời gọi health đó và nhớ luôn, không đọc lại
4. Adapter tự spawn sidecar; tin nhắn chảy về bình thường, sidecar báo `connected`
5. Nhưng `_is_self_mentioned()` mở đầu bằng `if not self._self_uid: return False` → **mọi @tag trong
   mọi nhóm bị bỏ qua vĩnh viễn**, và chỉ ghi log ở mức `DEBUG` nên gateway không in ra gì

Nghĩa là một lần health thất bại lúc khởi động đủ để làm hỏng tính năng tag cho tới lần restart kế
tiếp — mà lần restart kế tiếp lại tái lập đúng điều kiện đó. Sidecar `connected`, gateway `active`,
log sạch, người dùng thấy "Đã nhận" — không có dấu hiệu nào để lần ra.

Cách sửa: `hermes-zalo-sidecar.service` riêng, `Before=hermes-gateway.service`, kèm `ExecStartPost`
chờ cổng thật sự nghe (vì `Before=` chỉ xếp thứ tự khởi động, không chờ sẵn sàng). Panel cũng gọi
`systemctl start` unit đó thay vì tự spawn, để sidecar chỉ có **một chủ sở hữu**.

Kiểm nhanh xem có tái diễn không:

```bash
systemd-cgls /system.slice/hermes-gateway.service   # không được thấy "node server.js" trong đây
journalctl -u hermes-gateway | grep "health failed" # có dòng này lúc khởi động = tag sẽ hỏng
```

## Chế độ `tino-mgmt`: đứng cạnh bộ quản lý của Tino

Trên máy Tino cài, `hermes-mgmt` (`/opt/hermes-mgmt/hermes_mgmt/`) đã làm phần lớn việc cho profile
`default` và trang tino.vn gọi nó. Panel **gọi lại nó** thay vì tự ghi `.env`/systemd: hai chủ cùng
ghi một cấu hình là hai bên hiểu khác nhau. Mã ở `mgmt.py` và `routes/tino_*.py`; chế độ này mount bộ
router riêng (cùng đường dẫn với bản local) nên giao diện không cần biết đang chạy chế độ nào.

| Điều | Vì sao |
|---|---|
| Xác thực: `Authorization: Bearer <HERMES_MGMT_API_KEY>`, khoá nằm trong `/opt/hermes/.env` | Đọc từ `hermes_mgmt/deps.py` + `config.py`. Panel đọc khoá ở server mỗi lần gọi, không bao giờ trả xuống trình duyệt |
| `/api/info` của panel bỏ `auth_token` và `dashboard_url` | Hai trường đó chứa token cổng của dashboard Hermes (Caddy nhận `?token=`) |
| Không có nâng cấp / đặt lại / dựng lại | `POST /api/upgrade-mgmt` chạy `git stash` + `pull` trên plugin Zalo → mất bản vá local |
| Không mount lịch tự động, lệnh Hermes, Zalo nâng cao, API chat | Bản local của chúng ghi thẳng `.env`/gọi CLI trên máy, đụng phần `hermes-mgmt` đang giữ |
| Danh mục provider lấy từ `/api/providers` của Tino (`/etc/hermes/config/*.json`) | Bản Hermes Tino cài không có venv `python` cạnh lệnh `hermes`, nên `hermes_catalog` không chạy được |

Bẫy trong `hermes-mgmt` mà panel phải né:

- `PUT /api/channels/telegram` **xoá** `TELEGRAM_ALLOWED_USERS` khi không gửi `allowed_users` → panel
  luôn gửi (giá trị mới, hoặc giá trị đang có).
- `PUT /api/config/api-key` tự đặt tên biến `<PROVIDER>_API_KEY` (google → `GOOGLE_API_KEY`) trong khi
  file mẫu ghi `GEMINI_API_KEY` → panel ghi qua `PUT /api/env/<env_var của file mẫu>`.
- `GET /api/codex/auth/status` có thể tự ghim model + khởi động lại gateway khi `config.yaml` chưa có
  provider (giống khi trang tino.vn hỏi). Thường không xảy ra vì máy đã có provider.
- `GET /api/zalo/status` chỉ hỏi `/health`, không tự bật lại sidecar → xem trạng thái bot 1 không làm
  thay đổi gì (khác bản local của panel).

**Tiền tố `/panel`.** Caddy `handle_path /panel/*` cắt tiền tố trước khi chuyển vào; mở thẳng cổng thì
còn nguyên — `BasePathMiddleware` cắt giúp để cả hai cùng chạy. Giao diện chỉ dùng đường dẫn tương đối
(`api/…`, `static/…`), server chèn `<base href>` theo `PANEL_BASE_PATH`. Một `"/api/…"` tuyệt đối sẽ
gọi nhầm API của dashboard Hermes cùng domain — có test chặn. Cookie phiên gắn `Path=/panel/` để không
lọt sang dashboard hay `/crm/`.

**Profile phụ.** `profiles/<tên>/.env` là **bản sao đầy đủ** của `.env` gốc (cả khoá provider), nên
panel chỉ ghi các khoá trong `profiles.OWNED_KEYS`, kiểm hết rồi mới ghi một lần (atomic, `chmod 600`),
sao lưu `.env.bak-panel-<thời điểm>` trước. Ghi xong nhờ `hermes-mgmt` khởi động lại gateway.

Zalo của profile phụ đi thẳng tới sidecar ở cổng `ZALO_PERSONAL_SIDECAR_PORT` của profile đó. Cổng
**phải** được đặt và khác cổng của default: bản sao `.env` có thể mang theo `3838`, và khi đó "Ngắt kết
nối" của profile phụ sẽ đăng xuất nhầm bot 1 — panel từ chối (409) thay vì đoán. Bước QR gặp đúng vòng
gà-trứng của bot 1 (plugin chỉ chạy sidecar khi đã có chủ bot), nên panel tự bật sidecar trong scope
systemd `hermes-zalo-sidecar-<tên>` bằng mã sidecar của plugin gốc, với cổng + thư mục phiên của
profile. Đặt chủ bot cho profile phụ chỉ ghi `ZALO_PERSONAL_OWNER_UID` — bật nền tảng Zalo cho profile
đó là việc của bước sau, khi bản vá plugin đa profile đã lên máy.

## Ubuntu 26.04

NodeSource chưa có bản cho codename `resolute` (404), nhưng repo gốc Ubuntu 26.04 đã có sẵn nodejs 22 —
installer ưu tiên gói của bản phân phối khi nó đã là v22. `npm` thì lấy qua `corepack` thay vì gói apt,
vì gói đó kéo theo khoảng 370 gói `node-*` (+1.2 GB).

Python 3.11 không phụ thuộc hệ điều hành: `uv python install` tải bản riêng.
