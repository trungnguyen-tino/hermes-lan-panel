# hermes-lan-panel

Cài **Hermes Agent** + **GUI quản lý** bằng một lệnh, cho hai kiểu triển khai:

| Chế độ | Dùng khi | Cách vào |
|---|---|---|
| `--mode lan` (mặc định) | VPS/VM trong mạng nội bộ, đã có Nginx Proxy Manager | NPM trỏ vào cổng panel |
| `--mode vps` | VPS riêng có domain công khai | Tự cài Caddy + Let's Encrypt |

Máy do Tino cài sẵn (có `hermes-mgmt`) dùng chế độ thứ ba, cài tay: xem
[Chế độ `tino-mgmt`](#chế-độ-tino-mgmt--máy-tino-cài-sẵn).

Hai chế độ dùng chung toàn bộ panel; khác nhau ở lớp mạng và TLS. Lý do tách như vậy — và vì sao
panel với chat UI không ngồi chung một cổng — xem [docs/architecture.md](docs/architecture.md).

Giao diện dựng theo đúng design system của [openclaw-control-panel](https://github.com/trungnguyen-tino/openclaw-control-panel)
(sidebar 260px chia nhóm, topbar breadcrumb + stat pill, thẻ bo tròn shadow mềm, meter card, màn hình
đăng nhập split-hero) nhưng viết bằng HTML/CSS/JS thuần — **không npm, không build, không CDN**, nên
cài nhanh và chạy được cả khi VPS không ra Internet.

GUI gom những việc vận hành hằng ngày mà nếu không có panel thì phải SSH: đăng nhập ChatGPT, đấu bot
Zalo bằng QR, phân quyền nhân viên, đổi model, bật kênh chat khác, đặt lịch tự động, chạy lệnh Hermes,
đọc log. Danh sách trang hiện có nằm ở sidebar trong
[`panel/hermes_panel/static/index.html`](panel/hermes_panel/static/index.html); danh sách endpoint
sinh ra từ `panel/hermes_panel/routes/`.

## Cài đặt

Trên VPS (Ubuntu 22.04/24.04, chạy bằng **root**):

```bash
curl -fsSL https://raw.githubusercontent.com/trungnguyen-tino/hermes-lan-panel/main/install.sh | bash
```

Đặt sẵn mật khẩu panel và giới hạn tường lửa theo dải LAN:

```bash
curl -fsSL https://raw.githubusercontent.com/trungnguyen-tino/hermes-lan-panel/main/install.sh \
  | bash -s -- --admin-pass 'MatKhauCuaSep' --allow-lan 192.168.232.0/24
```

Khoảng 5–10 phút (chủ yếu là build Hermes + npm). Kết thúc script in ra:

```
PANEL: http://192.168.232.79:8088
  Tài khoản : admin
  Mật khẩu  : <chỉ hiện một lần — lưu lại ngay>
CHAT UI: http://192.168.232.79:9119
```

### Cờ hay dùng

| Cờ | Ý nghĩa |
|---|---|
| `--panel-port 8088` | Cổng GUI (Nginx Proxy Manager trỏ vào đây) |
| `--admin-user admin` | Tài khoản đăng nhập panel |
| `--admin-pass '...'` | Mật khẩu panel (bỏ trống = tự sinh, in ra cuối script) |
| `--chat-url https://chat.cty.vn` | URL nút "Mở chat UI" (khi đã proxy qua NPM) |
| `--chat-local` | Chat UI chỉ nghe 127.0.0.1 (phải SSH tunnel mới xem được) |
| `--allow-lan 192.168.232.0/24` | Chỉ mở cổng cho dải LAN này (khi UFW đang bật) |
| `--skip-zalo` | Không cài plugin Zalo |
| `--skip-hermes` | Chỉ cài/nâng cấp panel |
| `--mode vps --domain agent.cty.vn` | Chế độ VPS riêng; A record phải trỏ sẵn về máy này |
| `--widget-origin 'https://vina.nz'` | Site được phép gọi API chat (xem [docs/chat-api.md](docs/chat-api.md)) |

Danh sách cờ đầy đủ: `bash install.sh --help`.

## Chế độ LAN — cấu hình Nginx Proxy Manager

**Panel** — Proxy Host:

- Domain: `hermes.cty.vn`
- Forward: `192.168.232.79` port `8088`, scheme `http`
- Bật **Websockets Support** và **Block Common Exploits**

**Chat UI** (tuỳ chọn) — Proxy Host:

- Domain: `chat.cty.vn`
- Forward: `192.168.232.79` port `9119`, scheme `http`
- Bật **Websockets Support**

Chat UI có trang đăng nhập riêng của Hermes, **dùng chung tài khoản/mật khẩu với panel**
(installer ghi `dashboard.basic_auth` vào `config.yaml`). Không cần chat UI thì cài lại
với `--chat-local` — khi đó nó chỉ nghe `127.0.0.1`.

## Chế độ VPS — Caddy tự lo TLS

```bash
bash install.sh --mode vps --domain agent.cty.vn --admin-pass 'MatKhauCuaSep'
```

Installer tự cài Caddy, xin Let's Encrypt và sinh `/etc/caddy/Caddyfile`. Panel ở gốc domain, chat UI
ở cổng TLS riêng (mặc định `9443`); cả hai chỉ nghe `127.0.0.1`, UFW chỉ mở cổng của Caddy.

Chat UI **chỉ được publish khi nó thực sự có mật khẩu riêng** — Caddy không gác gì cho nó. Chưa đặt
được mật khẩu thì installer bỏ luôn cổng đó và in hướng dẫn SSH tunnel.

## Chế độ `tino-mgmt` — máy Tino cài sẵn

Dùng cho VPS do Tino cài, đã có bộ quản lý `hermes-mgmt` (`127.0.0.1:9997`, khoá bearer). Panel
**gọi** `hermes-mgmt` cho profile `default` thay vì tự làm lại, và tự quản lý các profile phụ trong
`/root/.hermes/profiles/` (bộ của Tino chỉ biết một profile). Installer chưa có cờ cho chế độ này —
cài tay: venv + systemd `hermes-panel` nghe `127.0.0.1:8088`, file cấu hình riêng của panel:

```bash
# /opt/hermes-panel/panel.env  (systemd: Environment=HERMES_PANEL_ENV_FILE=/opt/hermes-panel/panel.env)
PANEL_BACKEND=tino-mgmt
PANEL_BASE_PATH=/panel
MGMT_URL=http://127.0.0.1:9997
MGMT_KEY_FILE=/opt/hermes/.env        # panel đọc biến HERMES_MGMT_API_KEY trong file này
HERMES_ROOT=/root/.hermes
HERMES_PANEL_PASSWORD_HASH=...        # bcrypt, như các chế độ khác
HERMES_PANEL_SESSION_SECRET=...
```

Không trỏ `HERMES_PANEL_ENV_FILE` vào `/opt/hermes/.env` của Tino: đó là file của `hermes-mgmt`.
Caddy — thêm vào site block có sẵn, **trước** các handler kiểm token của dashboard Hermes:

```caddy
redir /panel /panel/ 308
handle_path /panel/* {
    reverse_proxy 127.0.0.1:8088
}
```

| Hồ sơ | Ai làm | Ghi chú |
|---|---|---|
| `default` | `hermes-mgmt` | trạng thái, khởi động lại, nhật ký, ChatGPT, Zalo, kênh chat, model, API key |
| profile phụ (vd `khach2`) | panel | chỉ ghi các khoá panel quản lý trong `profiles/<tên>/.env` (Telegram, chủ bot/cổng/thư mục phiên/allowlist Zalo), sao lưu `.env.bak-panel-<thời điểm>` trước mỗi lần ghi; model ghi vào `profiles/<tên>/config.yaml` |

- Zalo của profile phụ cần `ZALO_PERSONAL_SIDECAR_PORT` và `ZALO_PERSONAL_SESSION_DIR` riêng
  (khác `3838` và `/opt/data/zalo` của bot 1) — đặt ở thẻ *Cấu hình bot Zalo* của trang Zalo.
- Ở chế độ này không có trang Lịch tự động, Lệnh Hermes, Zalo nâng cao, API chat, và **không có nút
  nâng cấp**. Đừng bấm *Nâng cấp* trên tino.vn: nó `git stash` plugin Zalo, mất các bản vá local.
- `PANEL_BASE_PATH` dùng được ở mọi chế độ; bỏ trống thì panel ở gốc domain như trước.

## Dùng hằng ngày

1. Mở panel → đăng nhập.
2. **ChatGPT**: bấm *Đăng nhập ChatGPT* → mở link hiện ra trên máy mình → nhập mã → panel tự nhận (bot chuyển sang provider `openai-codex`, model `gpt-5.5`).
   Không dùng ChatGPT thì sang thẻ *Model & API key* nhập key provider khác.
3. **Zalo**: bấm *Kết nối Zalo* → quét QR bằng **số Zalo phụ** (số này thành bot) → nhập **số Zalo của sếp** → panel lưu chủ bot, bật plugin và khởi động lại gateway.
4. Nhắn cho bot từ Zalo của sếp để kiểm tra.

> ⚠️ Zalo Web API là API **không chính thức**. Luôn dùng số phụ cho bot — gửi tin/kết bạn hàng loạt có rủi ro khoá tài khoản.

## Nâng cấp

```bash
cd /opt/hermes-panel && git pull && bash install.sh --skip-hermes   # chỉ panel
bash /opt/hermes-panel/install.sh                                    # cả Hermes + panel
```

Cài lại nhiều lần vô hại: `.env` được giữ nguyên, mật khẩu cũ không bị đổi (trừ khi truyền `--admin-pass`).

## Kiến trúc

```
chế độ lan                          chế độ vps
Nginx Proxy Manager                 Caddy (:80/:443/:9443, Let's Encrypt)
   │  http                             │  https
   ├── :8088  hermes-panel.service     GUI + API (FastAPI, có đăng nhập)
   └── :9119  hermes-dashboard.service Chat UI của Hermes

           hermes-gateway.service      Bot chạy nền
              └── sidecar Zalo (Node, 127.0.0.1:3838) — tiến trình con
```

| Đường dẫn | Nội dung |
|---|---|
| `/opt/hermes/.env` | Cấu hình + mật khẩu panel (bcrypt) + API key — systemd nạp cho cả 3 service |
| `/opt/hermes/hermes-agent/` | Mã nguồn Hermes (git + venv riêng) |
| `/opt/hermes-panel/` | Panel này (git + venv riêng) |
| `/root/.hermes/` | `HERMES_HOME`: `config.yaml`, `auth.json`, sessions, plugin Zalo |
| `/var/log/hermes-lan-install.log` | Nhật ký cài đặt |

Những bất biến phải giữ khi sửa code, và các bẫy đã trả giá để biết:
[docs/architecture.md](docs/architecture.md).

## Xử lý sự cố

```bash
systemctl status hermes-panel hermes-gateway hermes-dashboard
journalctl -u hermes-gateway -f          # log bot
journalctl -u hermes-panel -n 100        # log panel
curl http://127.0.0.1:8088/health        # panel còn sống?
```

| Triệu chứng | Cách xử lý |
|---|---|
| Quên mật khẩu panel | `bash /opt/hermes-panel/install.sh --skip-hermes --admin-pass 'MatKhauMoi'` |
| Bấm "Kết nối Zalo" báo sidecar chưa sẵn sàng | `cd /root/.hermes/plugins/zalo-personal/sidecar && npm install` rồi thử lại |
| Không đọc được link device-code của ChatGPT | Xem `journalctl -u hermes-panel`; hoặc dùng ô *dán sẵn auth.json* trong thẻ ChatGPT |
| Gateway `activating`/lỗi liên tục | Thường do chưa chọn model — vào thẻ *Model & API key* chọn provider rồi lưu |
| `hermes-dashboard` khởi động lại liên tục | Log báo *Refusing to bind dashboard to 0.0.0.0* → chưa có mật khẩu chat UI. Chạy lại installer kèm `--admin-pass '...'` |
| Quên mật khẩu chat UI | Nó luôn bằng mật khẩu panel; đặt lại cả hai bằng `--admin-pass` |

## Phát triển

```bash
cd panel
uv venv --python 3.11 .venv
VIRTUAL_ENV=.venv uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/python -m pytest -q
```

Chạy thử panel không cần VPS (thêm `PANEL_BASE_PATH=/panel` vào `panel.env` thì mở
`http://127.0.0.1:8099/panel/`):

```bash
HERMES_PANEL_ENV_FILE=/đường/dẫn/panel.env .venv/bin/uvicorn hermes_panel.main:app --port 8099
```

## Ghi chú bảo mật

- Panel có đăng nhập riêng (bcrypt cost 12, session cookie ký HMAC, khoá 10 lần sai/15 phút mỗi IP).
- API key hiển thị dạng che (`****1234`), không bao giờ trả về nguyên văn.
- Panel chạy `root` (cần `systemctl`). Chế độ `lan` phải nấp sau NPM/LAN; chế độ `vps` đã tự bind
  `127.0.0.1` và chỉ ra ngoài qua Caddy.
- Ba loại khoá **tách rời nhau**, lộ cái này không mất cái kia: `HERMES_PANEL_API_KEY` (quản trị),
  `HERMES_WIDGET_ADMIN_KEY` và `HERMES_WIDGET_PUBLIC_KEY` (chat widget — khoá công khai nằm lộ trong
  JS của trang web). Xem [docs/chat-api.md](docs/chat-api.md).
- Chat UI có đăng nhập riêng của Hermes (mật khẩu băm scrypt trong `config.yaml`), dùng chung tài khoản với panel.
- Hermes ≥ 0.20 **từ chối** mở chat UI ra ngoài `127.0.0.1` khi chưa cấu hình auth; cờ `--insecure` cũ nay vô hiệu.

## Đã kiểm chứng

Đã cài chạy thật ở cả hai chế độ:

- **`lan`** — Ubuntu 24.04.4, 4GB RAM, Hermes v0.20.2: 3 service ổn định, đăng nhập được từ LAN,
  device-code ChatGPT trả URL + mã thật, Zalo spawn sidecar và trả ảnh QR.
- **`vps`** — Ubuntu 26.04, 4GB RAM: HTTPS Let's Encrypt cho domain thật, chỉ mở 22/80/443/9443,
  bot Zalo nhận tin và cấp quyền qua pairing, API chat hai tầng chặn đúng ở 401/413/429/503.

MIT. Hermes Agent là sản phẩm của Nous Research (MIT), dự án này không liên kết với họ.
