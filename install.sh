#!/bin/bash
# =============================================================================
# hermes-lan-panel — cài Hermes Agent + GUI quản lý, cho LAN hoặc VPS riêng
#
# Hai chế độ:
#   --mode lan  (mặc định)  VPS/VM nội bộ sau Nginx Proxy Manager.
#                           KHÔNG Caddy, KHÔNG Let's Encrypt, KHÔNG cần domain.
#   --mode vps              VPS riêng có domain. Tự cài Caddy + xin Let's Encrypt,
#                           panel ở https://<domain>, chat UI ở https://<domain>:9443.
#                           Panel và chat UI đều chỉ nghe 127.0.0.1, ra ngoài qua Caddy.
#
# Cách chạy:
#   curl -fsSL https://raw.githubusercontent.com/trungnguyen-tino/hermes-lan-panel/main/install.sh | bash
#   bash install.sh --admin-pass 'MatKhau123' --panel-port 8088
#   bash install.sh --mode vps --domain agent.cty.vn --admin-pass 'MatKhau123'
#
# Cờ:
#   --mode <lan|vps>       Chế độ cài (mặc định lan)
#   --domain <tên miền>    Bắt buộc khi --mode vps; A record phải trỏ về VPS này
#   --chat-tls-port <9443> Cổng HTTPS của chat UI ở chế độ vps
#   --widget-origin <url>  Site được phép gọi API chat (phẩy ngăn cách)
#   --panel-port <8088>    Cổng GUI panel (Nginx Proxy Manager trỏ vào đây)
#   --admin-user <admin>   Tài khoản đăng nhập panel
#   --admin-pass <...>     Mật khẩu panel (tự sinh nếu bỏ trống)
#   --chat-url <url>       URL chat UI hiển thị trên panel (vd https://chat.cty.vn)
#   --chat-local           Chỉ mở chat UI ở 127.0.0.1 (mặc định: mở ra LAN)
#   --ref <git-ref>        Nhánh/tag của hermes-agent (mặc định main)
#   --panel-repo <url>     Repo panel (mặc định repo trungnguyen-tino)
#   --skip-hermes          Chỉ cài/nâng cấp panel, không đụng Hermes
#   --skip-zalo            Không cài plugin Zalo
#   --allow-lan <CIDR>     Mở UFW cho dải LAN này (chỉ khi UFW đang bật)
# =============================================================================

set -euo pipefail

readonly APP_VERSION="0.1.0"
readonly HERMES_REPO_URL="https://github.com/NousResearch/hermes-agent.git"
readonly ZALO_PLUGIN_REPO="https://github.com/tinovn/hermes-zalo-plugin"
readonly INSTALL_DIR="/opt/hermes"
readonly HERMES_SRC_DIR="${INSTALL_DIR}/hermes-agent"
readonly PANEL_DIR="/opt/hermes-panel"
readonly HERMES_HOME="/root/.hermes"
readonly ZALO_PLUGIN_DIR="${HERMES_HOME}/plugins/zalo-personal"
readonly LOG_FILE="/var/log/hermes-lan-install.log"
readonly DASHBOARD_PORT=9119
# Giữ đúng bộ extras đã chạy ổn định trên bản deploy hiện tại của Tino.
readonly HERMES_EXTRAS="web,messaging,cron,voice,mcp,honcho"
readonly PYTHON_PIN="3.11"

# ---- Cờ dòng lệnh ---------------------------------------------------------
PANEL_PORT=8088
ADMIN_USER="admin"
ADMIN_PASS=""
CHAT_URL_ARG=""
CHAT_LOCAL=false
HERMES_REF="main"
PANEL_REPO="https://github.com/trungnguyen-tino/hermes-lan-panel.git"
SKIP_HERMES=false
WITH_ZALO=true
ALLOW_LAN=""
MODE="lan"            # lan = sau Nginx Proxy Manager | vps = VPS riêng, Caddy tự lo TLS
DOMAIN=""             # bắt buộc khi --mode vps
CHAT_TLS_PORT=9443    # cổng HTTPS cho chat UI ở chế độ vps (panel giữ 443)
WIDGET_ORIGINS=""     # site được phép nhúng widget chat, vd https://vina.nz

while [[ $# -gt 0 ]]; do
  case $1 in
    --panel-port) PANEL_PORT="$2"; shift 2 ;;
    --admin-user) ADMIN_USER="$2"; shift 2 ;;
    --admin-pass) ADMIN_PASS="$2"; shift 2 ;;
    --chat-url)   CHAT_URL_ARG="$2"; shift 2 ;;
    --chat-local) CHAT_LOCAL=true; shift ;;
    --ref)        HERMES_REF="$2"; shift 2 ;;
    --panel-repo) PANEL_REPO="$2"; shift 2 ;;
    --skip-hermes) SKIP_HERMES=true; shift ;;
    --skip-zalo)  WITH_ZALO=false; shift ;;
    --allow-lan)  ALLOW_LAN="$2"; shift 2 ;;
    --mode)       MODE="$2"; shift 2 ;;
    --domain)     DOMAIN="$2"; shift 2 ;;
    --chat-tls-port) CHAT_TLS_PORT="$2"; shift 2 ;;
    --widget-origin) WIDGET_ORIGINS="$2"; shift 2 ;;
    -h|--help)    sed -n '3,22p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Bỏ qua tham số lạ: $1" >&2; shift ;;
  esac
done

# ---- Log ------------------------------------------------------------------
mkdir -p "$(dirname "$LOG_FILE")"
log()  { echo "[$(date '+%F %T')] $*" | tee -a "$LOG_FILE" >&2; }
die()  { log "LỖI: $*"; exit 1; }
step() { log ""; log "==== $* ===="; }

log "=== hermes-lan-panel ${APP_VERSION} bắt đầu cài ==="

# ---- 0. Kiểm tra chế độ cài -----------------------------------------------
case "$MODE" in
  lan) ;;
  vps)
    [[ -n "$DOMAIN" ]] || die "Chế độ vps cần --domain <tên miền đã trỏ A record về VPS này>."
    # Caddy xin cert bằng HTTP-01: domain phải trỏ đúng máy này, nếu không sẽ
    # thất bại và rơi về self-signed. Cảnh báo sớm còn hơn để người dùng tự mò.
    ;;
  *) die "--mode chỉ nhận 'lan' hoặc 'vps' (đang nhận: '$MODE')." ;;
esac

# ---- 1. Kiểm tra môi trường ----------------------------------------------
step "1. Kiểm tra hệ điều hành"
[[ "$(id -u)" == "0" ]] || die "Phải chạy bằng root (dùng sudo -i)."
[[ -f /etc/os-release ]] || die "Không tìm thấy /etc/os-release."
# shellcheck source=/dev/null
. /etc/os-release
case "${ID:-}" in
  ubuntu|debian) log "OS: ${PRETTY_NAME}" ;;
  *) log "CẢNH BÁO: chưa kiểm thử trên ${PRETTY_NAME:-OS lạ} — script tiếp tục nhưng có thể lỗi." ;;
esac

DISK_GB=$(df -BG --output=avail / | tail -1 | tr -dc '0-9')
RAM_MB=$(awk '/^MemTotal:/ {print int($2/1024)}' /proc/meminfo)
log "Đĩa trống ${DISK_GB}GB · RAM ${RAM_MB}MB"
[[ "${DISK_GB:-0}" -ge 6 ]]   || die "Cần ít nhất 6GB trống trên /, đang có ${DISK_GB}GB."
[[ "${RAM_MB:-0}" -ge 900 ]]  || die "Cần ít nhất 1GB RAM, đang có ${RAM_MB}MB."

LAN_IP=$(hostname -I | awk '{print $1}')
[[ -n "$LAN_IP" ]] || LAN_IP="127.0.0.1"
log "IP LAN: ${LAN_IP}"

# ---- 2. Gói hệ thống ------------------------------------------------------
step "2. Cài gói hệ thống"
export DEBIAN_FRONTEND=noninteractive

wait_for_apt() {
  local waited=0
  while fuser /var/lib/dpkg/lock-frontend /var/lib/apt/lists/lock >/dev/null 2>&1; do
    [[ $waited -ge 180 ]] && { log "CẢNH BÁO: apt vẫn bị khoá sau 180s, vẫn thử tiếp"; return 0; }
    log "apt đang bị khoá, chờ 5s (${waited}s)…"
    sleep 5; waited=$((waited + 5))
  done
}

apt_retry() {
  local i=0
  while [[ $i -lt 3 ]]; do
    wait_for_apt
    if "$@"; then return 0; fi
    i=$((i + 1)); log "apt thử lại lần ${i}/3…"; sleep 5
  done
  die "Lệnh apt thất bại: $*"
}

apt_retry apt-get -qqy update
apt_retry apt-get -qqy install curl ca-certificates git jq build-essential \
  libssl-dev libffi-dev python3-venv python3-pip ffmpeg openssl psmisc

# ---- 3. uv + Python 3.11 --------------------------------------------------
step "3. Cài uv + Python ${PYTHON_PIN}"
if ! command -v uv &>/dev/null; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ln -sf /root/.local/bin/uv /usr/local/bin/uv
fi
uv python install "$PYTHON_PIN"
log "uv: $(uv --version)"

# ---- 4. Node.js 22 (sidecar Zalo + build web dashboard) -------------------
step "4. Cài Node.js 22"
if ! command -v node &>/dev/null || [[ "$(node -v 2>/dev/null)" != v22* ]]; then
  # Ubuntu 26.04 đã có sẵn nodejs 22 trong repo gốc, còn NodeSource chưa có bản
  # cho codename "resolute" (404). Ưu tiên gói của bản phân phối khi đã là v22.
  if apt-cache policy nodejs 2>/dev/null | grep -q "Candidate: 22\."; then
    apt_retry apt-get -qqy install nodejs
    # Gói nodejs của Debian không kèm npm, còn gói npm kéo theo ~370 gói node-*
    # (+1.2GB). corepack đi sẵn với node 22 và tải npm khi cần.
    corepack enable npm || die "corepack enable npm thất bại."
  else
    curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
    apt_retry apt-get -qqy install nodejs
  fi
fi
log "Node: $(node -v) · npm: $(npm -v)"

mkdir -p "${INSTALL_DIR}" "${HERMES_HOME}" /opt/data/zalo

# ---- 5. Hermes Agent ------------------------------------------------------
if [[ "$SKIP_HERMES" != "true" ]]; then
  step "5. Cài Hermes Agent (ref=${HERMES_REF})"
  # Shallow clone: repo Hermes ~670MB nếu lấy cả lịch sử, trên đường truyền yếu
  # (vài trăm KB/s) sẽ mất cả tiếng. VPS không cần lịch sử git — chỉ cần mã nguồn
  # của đúng một ref. Nâng cấp sau này cũng fetch --depth 1 rồi reset.
  if [[ ! -d "${HERMES_SRC_DIR}/.git" ]]; then
    rm -rf "${HERMES_SRC_DIR}"
    git clone --depth 1 --branch "${HERMES_REF}" "${HERMES_REPO_URL}" "${HERMES_SRC_DIR}" \
      || git clone --depth 1 "${HERMES_REPO_URL}" "${HERMES_SRC_DIR}" \
      || die "Không clone được Hermes Agent"
  else
    git -C "${HERMES_SRC_DIR}" fetch --depth 1 origin "${HERMES_REF}" \
      && git -C "${HERMES_SRC_DIR}" reset --hard FETCH_HEAD \
      || log "CẢNH BÁO: không cập nhật được Hermes, dùng bản đang có"
  fi
  log "Hermes ref: $(git -C "${HERMES_SRC_DIR}" log -1 --format='%h %s' 2>/dev/null || echo '?')"

  [[ -d "${HERMES_SRC_DIR}/.venv" ]] || uv venv --python "$PYTHON_PIN" "${HERMES_SRC_DIR}/.venv"
  # cd vào thư mục nguồn rồi cài ".[extras]" — dạng "<path>[extras]" không phải
  # pip/uv nào cũng hiểu.
  (cd "${HERMES_SRC_DIR}" && VIRTUAL_ENV="${HERMES_SRC_DIR}/.venv" uv pip install \
    --python "${HERMES_SRC_DIR}/.venv/bin/python" -e ".[${HERMES_EXTRAS}]")
  ln -sf "${HERMES_SRC_DIR}/.venv/bin/hermes" /usr/local/bin/hermes
  log "Hermes: $(/usr/local/bin/hermes version 2>/dev/null | head -1 || echo 'đã cài')"

  # Build sẵn web dashboard: Hermes tự build lúc systemd khởi động sẽ hỏng
  # (không có TTY, tiến trình npm con bị giết sau ~7s).
  if [[ -d "${HERMES_SRC_DIR}/web" && ! -d "${HERMES_SRC_DIR}/hermes_cli/web_dist" ]]; then
    log "Build web dashboard (npm install + build)…"
    (cd "${HERMES_SRC_DIR}/web" && npm install --no-audit --no-fund --loglevel=error && npm run build) \
      || log "CẢNH BÁO: build web dashboard thất bại — chat UI có thể không mở được"
  fi

  # Cron gửi tin sạch: bỏ phần bọc "Cronjob Response: … (job_id: …)".
  # Dùng `env` chứ không gán tiền tố: HERMES_HOME là readonly nên
  # `HERMES_HOME=... lệnh` sẽ bị bash chặn ("readonly variable") và bỏ qua lệnh.
  env HERMES_HOME="${HERMES_HOME}" "${HERMES_SRC_DIR}/.venv/bin/python" - <<'PYEOF' >>"${LOG_FILE}" 2>&1 \
    || log "CẢNH BÁO: không đặt được cron.wrap_response=false"
import os, yaml
p = os.path.join(os.environ["HERMES_HOME"], "config.yaml")
d = yaml.safe_load(open(p).read()) if os.path.exists(p) else {}
d = d if isinstance(d, dict) else {}
cron = d.get("cron") if isinstance(d.get("cron"), dict) else {}
cron["wrap_response"] = False
d["cron"] = cron
yaml.safe_dump(d, open(p, "w"), allow_unicode=True, sort_keys=False)
print("cron.wrap_response=false")
PYEOF
else
  log "Bỏ qua Hermes (--skip-hermes)"
fi

# ---- 6. Plugin Zalo -------------------------------------------------------
if [[ "$WITH_ZALO" == "true" && "$SKIP_HERMES" != "true" ]]; then
  step "6. Cài plugin Zalo (zalo-personal)"
  mkdir -p "$(dirname "${ZALO_PLUGIN_DIR}")"
  if [[ ! -d "${ZALO_PLUGIN_DIR}/.git" ]]; then
    rm -rf "${ZALO_PLUGIN_DIR}"
    git clone --depth 1 "${ZALO_PLUGIN_REPO}" "${ZALO_PLUGIN_DIR}" \
      || log "CẢNH BÁO: clone plugin Zalo thất bại — bỏ qua"
  else
    git -C "${ZALO_PLUGIN_DIR}" pull --ff-only 2>/dev/null || true
  fi

  if [[ -f "${ZALO_PLUGIN_DIR}/sidecar/package.json" ]]; then
    log "Cài Node deps cho sidecar (zca-js)…"
    (cd "${ZALO_PLUGIN_DIR}/sidecar" && npm install --no-audit --no-fund --loglevel=error) \
      || log "CẢNH BÁO: npm install sidecar thất bại — chạy tay trước khi dùng Zalo"

    # Hermes ship plugin ở trạng thái TẮT. Khoá đăng ký là trường `name:` trong
    # plugin.yaml (không phải tên thư mục) — xem hermes_cli/plugins.py.
    ZALO_KEY="$(grep -E '^name:' "${ZALO_PLUGIN_DIR}/plugin.yaml" 2>/dev/null | head -1 | cut -d: -f2 | xargs)"
    ZALO_KEY="${ZALO_KEY:-zalo-personal-platform}"
    env HERMES_HOME="${HERMES_HOME}" /usr/local/bin/hermes plugins enable "${ZALO_KEY}" \
      >>"${LOG_FILE}" 2>&1 || log "CẢNH BÁO: bật plugin ${ZALO_KEY} thất bại — bật lại từ panel"
    log "Đã cài plugin Zalo tại ${ZALO_PLUGIN_DIR}"
    # platforms.zalo-personal.enabled sẽ được panel bật khi đặt chủ bot
    # (gateway chỉ chạy platform khi đã có ZALO_PERSONAL_OWNER_UID).
  else
    log "CẢNH BÁO: nguồn plugin Zalo không đầy đủ — bỏ qua sidecar"
  fi
else
  log "Bỏ qua plugin Zalo"
fi

# ---- 7. Nguồn panel -------------------------------------------------------
step "7. Cài panel"
if [[ -d "${PANEL_DIR}/.git" ]]; then
  git -C "${PANEL_DIR}" pull --ff-only 2>/dev/null || log "CẢNH BÁO: không pull được panel, dùng bản hiện có"
elif [[ -f "$(dirname "$(readlink -f "$0")")/panel/pyproject.toml" ]]; then
  # Chạy install.sh từ bản checkout sẵn có (scp lên máy) — copy vào /opt.
  SRC_DIR="$(dirname "$(readlink -f "$0")")"
  log "Dùng nguồn panel tại ${SRC_DIR}"
  mkdir -p "${PANEL_DIR}"
  cp -a "${SRC_DIR}/panel" "${SRC_DIR}/install.sh" "${PANEL_DIR}/" 2>/dev/null || true
else
  rm -rf "${PANEL_DIR}"
  git clone --depth 1 "${PANEL_REPO}" "${PANEL_DIR}" || die "Không clone được panel từ ${PANEL_REPO}"
fi

[[ -d "${PANEL_DIR}/.venv" ]] || uv venv --python "$PYTHON_PIN" "${PANEL_DIR}/.venv"
VIRTUAL_ENV="${PANEL_DIR}/.venv" uv pip install \
  --python "${PANEL_DIR}/.venv/bin/python" -e "${PANEL_DIR}/panel"

# ---- 8. Sinh .env ---------------------------------------------------------
step "8. Tạo cấu hình ${INSTALL_DIR}/.env"

read_env_value() {
  local key="$1" file="${INSTALL_DIR}/.env"
  [[ -f "$file" ]] || { echo ""; return; }
  awk -F= -v k="$key" '$1 == k { sub("^[^=]*=", ""); print; exit }' "$file"
}

hash_password() {  # đọc mật khẩu qua stdin để không lộ trong `ps`
  printf '%s' "$1" | "${PANEL_DIR}/.venv/bin/python" -c \
    'import bcrypt,sys; print(bcrypt.hashpw(sys.stdin.buffer.read(), bcrypt.gensalt(12)).decode())'
}

EXISTING_HASH=$(read_env_value HERMES_PANEL_PASSWORD_HASH)
EXISTING_SECRET=$(read_env_value HERMES_PANEL_SESSION_SECRET)
EXISTING_GATEWAY_TOKEN=$(read_env_value HERMES_GATEWAY_TOKEN)
EXISTING_API_KEY=$(read_env_value HERMES_PANEL_API_KEY)
EXISTING_WIDGET_ADMIN=$(read_env_value HERMES_WIDGET_ADMIN_KEY)
EXISTING_WIDGET_PUBLIC=$(read_env_value HERMES_WIDGET_PUBLIC_KEY)

PASSWORD_PLAIN=""
if [[ -n "$ADMIN_PASS" ]]; then
  PASSWORD_PLAIN="$ADMIN_PASS"
elif [[ -z "$EXISTING_HASH" ]]; then
  PASSWORD_PLAIN="$(openssl rand -base64 12 | tr -d '/+=' | cut -c1-14)"
fi

if [[ -n "$PASSWORD_PLAIN" ]]; then
  PASSWORD_HASH="$(hash_password "$PASSWORD_PLAIN")"
else
  PASSWORD_HASH="$EXISTING_HASH"
fi
SESSION_SECRET="${EXISTING_SECRET:-$(openssl rand -hex 32)}"
GATEWAY_TOKEN="${EXISTING_GATEWAY_TOKEN:-$(openssl rand -hex 32)}"
# Khoá gọi API không cần đăng nhập (script, widget, n8n). Giữ nguyên qua các lần
# cài lại để client cũ không gãy.
PANEL_API_KEY="${EXISTING_API_KEY:-$(openssl rand -hex 32)}"
# Hai khoá RIÊNG cho widget chat. Khoá khách nằm lộ trong JS của trang web nên
# phải tách khỏi khoá quản trị: lộ nó chỉ mất quyền chat, không mất quyền máy.
WIDGET_ADMIN_KEY="${EXISTING_WIDGET_ADMIN:-$(openssl rand -hex 32)}"
WIDGET_PUBLIC_KEY="${EXISTING_WIDGET_PUBLIC:-$(openssl rand -hex 32)}"
CHAT_URL="${CHAT_URL_ARG:-$(read_env_value HERMES_CHAT_URL)}"
if [[ -z "$CHAT_URL" ]]; then
  if [[ "$MODE" == "vps" ]]; then
    CHAT_URL="https://${DOMAIN}:${CHAT_TLS_PORT}"
  else
    CHAT_URL="http://${LAN_IP}:${DASHBOARD_PORT}"
  fi
fi

if [[ ! -f "${INSTALL_DIR}/.env" ]]; then
  cat > "${INSTALL_DIR}/.env" <<EOF
# hermes-lan-panel — sinh bởi install.sh $(date -u +%FT%TZ)
# Sửa xong nhớ: systemctl restart hermes-gateway hermes-panel

# --- Lõi ---
HERMES_HOME=${HERMES_HOME}
HERMES_LAN_VERSION=${APP_VERSION}
HERMES_LAN_IP=${LAN_IP}

# --- Cổng ---
HERMES_PANEL_PORT=${PANEL_PORT}
HERMES_DASHBOARD_PORT=${DASHBOARD_PORT}
HERMES_CHAT_URL=${CHAT_URL}

# --- Đăng nhập panel ---
HERMES_PANEL_USER=${ADMIN_USER}
HERMES_PANEL_PASSWORD_HASH=${PASSWORD_HASH}
HERMES_PANEL_SESSION_SECRET=${SESSION_SECRET}
HERMES_GATEWAY_TOKEN=${GATEWAY_TOKEN}
HERMES_PANEL_API_KEY=${PANEL_API_KEY}
# --- Widget chat (nhúng ở site ngoài) ---
# Để trống HERMES_WIDGET_ORIGINS là KHÔNG site nào gọi được — điền tường minh,
# vd: https://vina.nz,https://www.vina.nz
HERMES_WIDGET_ORIGINS=${WIDGET_ORIGINS}
HERMES_WIDGET_ADMIN_KEY=${WIDGET_ADMIN_KEY}
HERMES_WIDGET_PUBLIC_KEY=${WIDGET_PUBLIC_KEY}
# Tầng khách BẮT BUỘC có toolset tường minh. Để trống KHÔNG phải là "cấm tool"
# mà là "dùng toàn bộ tool đã cấu hình" — xem chat_service.py.
HERMES_WIDGET_GUEST_TOOLSETS=rag
# Trống = tầng admin dùng đúng bộ tool đã cấu hình sẵn.
HERMES_WIDGET_ADMIN_TOOLSETS=

# --- API key nhà cung cấp (panel tự ghi khi bạn lưu từ GUI) ---
# OPENAI_API_KEY=
# ANTHROPIC_API_KEY=
# DEEPSEEK_API_KEY=

# --- Plugin Zalo ---
# DÙNG SỐ ZALO PHỤ cho bot (API không chính thức, có rủi ro khoá tài khoản).
# OWNER_UID = tài khoản Zalo của sếp, panel tự điền khi bạn nhập số điện thoại.
ZALO_PERSONAL_OWNER_UID=
ZALO_PERSONAL_SIDECAR_PORT=3838
ZALO_PERSONAL_SESSION_DIR=/opt/data/zalo
# false = chỉ chủ và người trong ALLOWED_USER_IDS được gọi tool. Đặt true là
# BẤT KỲ AI nhắn bot cũng dùng được mọi tool — đừng bật trên máy công khai.
ZALO_PERSONAL_ALLOW_ALL_USERS=false
# Nhân viên được dùng tool. Lưu ý format: PHẢI có tiền tố "zalo:" vì Hermes so
# với user_id, mà adapter đặt user_id = "zalo:<uid>" cho người không phải chủ.
# Ví dụ: ZALO_PERSONAL_ALLOWED_USER_IDS=zalo:5678,zalo:9012
ZALO_PERSONAL_ALLOWED_USER_IDS=
# Ai được nhắn bot (plugin gác) — uid THÔ, không tiền tố.
ZALO_PERSONAL_ALLOWED_USERS=
# ZALO_OWNER_NICKNAME=sếp
EOF
  chmod 600 "${INSTALL_DIR}/.env"
  log "Đã ghi ${INSTALL_DIR}/.env mới"
else
  log "Giữ nguyên ${INSTALL_DIR}/.env, chỉ cập nhật khoá còn thiếu"
  set_env_line() {  # key value — ghi đè nếu có, thêm mới nếu chưa
    local key="$1" value="$2" file="${INSTALL_DIR}/.env"
    if grep -q "^${key}=" "$file"; then
      sed -i "s|^${key}=.*|${key}=${value}|" "$file"
    else
      echo "${key}=${value}" >> "$file"
    fi
  }
  set_env_line HERMES_HOME "${HERMES_HOME}"
  set_env_line HERMES_PANEL_PORT "${PANEL_PORT}"
  set_env_line HERMES_DASHBOARD_PORT "${DASHBOARD_PORT}"
  set_env_line HERMES_CHAT_URL "${CHAT_URL}"
  set_env_line HERMES_PANEL_USER "${ADMIN_USER}"
  set_env_line HERMES_PANEL_PASSWORD_HASH "${PASSWORD_HASH}"
  set_env_line HERMES_PANEL_SESSION_SECRET "${SESSION_SECRET}"
  set_env_line HERMES_GATEWAY_TOKEN "${GATEWAY_TOKEN}"
  set_env_line HERMES_PANEL_API_KEY "${PANEL_API_KEY}"
  set_env_line HERMES_WIDGET_ADMIN_KEY "${WIDGET_ADMIN_KEY}"
  set_env_line HERMES_WIDGET_PUBLIC_KEY "${WIDGET_PUBLIC_KEY}"
  grep -q '^HERMES_WIDGET_ORIGINS=' "${INSTALL_DIR}/.env" \
    || echo "HERMES_WIDGET_ORIGINS=${WIDGET_ORIGINS}" >> "${INSTALL_DIR}/.env"
  grep -q '^HERMES_WIDGET_GUEST_TOOLSETS=' "${INSTALL_DIR}/.env" \
    || echo "HERMES_WIDGET_GUEST_TOOLSETS=rag" >> "${INSTALL_DIR}/.env"
  grep -q '^ZALO_PERSONAL_OWNER_UID=' "${INSTALL_DIR}/.env" || cat >> "${INSTALL_DIR}/.env" <<'ZEOF'

# --- Plugin Zalo (bổ sung bởi installer) ---
ZALO_PERSONAL_OWNER_UID=
ZALO_PERSONAL_SIDECAR_PORT=3838
ZALO_PERSONAL_SESSION_DIR=/opt/data/zalo
ZALO_PERSONAL_ALLOW_ALL_USERS=true
ZEOF
fi

# ---- 8b. Mật khẩu cho chat UI --------------------------------------------
# Hermes >= 0.20 TỪ CHỐI bind chat UI ra ngoài loopback khi chưa cấu hình auth
# ("Refusing to bind dashboard to 0.0.0.0"); cờ --insecure nay chỉ là no-op.
# Nên muốn mở chat UI ra LAN thì phải đặt dashboard.basic_auth trong config.yaml.
# Dùng chung tài khoản/mật khẩu với panel để người dùng chỉ phải nhớ một bộ.
CHAT_AUTH_OK=false
if [[ "$CHAT_LOCAL" != "true" ]] && \
   { [[ "$SKIP_HERMES" != "true" ]] || \
     [[ "$MODE" == "vps" && -x "${HERMES_SRC_DIR}/.venv/bin/python" ]]; }; then
  step "8b. Đặt mật khẩu cho chat UI"
  if grep -q "basic_auth" "${HERMES_HOME}/config.yaml" 2>/dev/null && [[ -z "$PASSWORD_PLAIN" ]]; then
    CHAT_AUTH_OK=true
    log "Chat UI đã có mật khẩu từ trước — giữ nguyên"
  elif [[ -n "$PASSWORD_PLAIN" ]]; then
    if (cd "${HERMES_SRC_DIR}" && env HERMES_HOME="${HERMES_HOME}" \
        CHAT_USER="${ADMIN_USER}" CHAT_PASS="${PASSWORD_PLAIN}" \
        "${HERMES_SRC_DIR}/.venv/bin/python" - <<'PYEOF' >>"${LOG_FILE}" 2>&1
import os, yaml
from plugins.dashboard_auth.basic import hash_password
path = os.path.join(os.environ["HERMES_HOME"], "config.yaml")
data = yaml.safe_load(open(path).read()) if os.path.exists(path) else {}
data = data if isinstance(data, dict) else {}
dash = data.get("dashboard") if isinstance(data.get("dashboard"), dict) else {}
dash["basic_auth"] = {
    "username": os.environ["CHAT_USER"],
    "password_hash": hash_password(os.environ["CHAT_PASS"]),
}
data["dashboard"] = dash
yaml.safe_dump(data, open(path, "w"), allow_unicode=True, sort_keys=False)
print("dashboard.basic_auth đã đặt")
PYEOF
    ); then
      CHAT_AUTH_OK=true
      log "Chat UI: đã đặt mật khẩu (tài khoản ${ADMIN_USER})"
    else
      log "CẢNH BÁO: không đặt được mật khẩu chat UI — sẽ chỉ mở ở 127.0.0.1"
    fi
  else
    log "CẢNH BÁO: chưa có mật khẩu chat UI. Chạy lại kèm --admin-pass để bật, tạm mở ở 127.0.0.1"
  fi
fi

# ---- 9. systemd -----------------------------------------------------------
step "9. Viết unit systemd"

# Chế độ vps: cả panel lẫn chat UI đều nấp sau Caddy, không tự phơi ra ngoài.
if [[ "$MODE" == "vps" ]]; then
  PANEL_BIND="127.0.0.1"
else
  PANEL_BIND="0.0.0.0"
fi

# Chỉ bind ra LAN khi chat UI thực sự có mật khẩu — nếu không Hermes sẽ khởi
# động lại vô hạn và service không bao giờ lên.
if [[ "$MODE" == "vps" || "$CHAT_LOCAL" == "true" || "$CHAT_AUTH_OK" != "true" ]]; then
  DASHBOARD_BIND="127.0.0.1"
else
  DASHBOARD_BIND="0.0.0.0"
fi
DASHBOARD_ARGS="--no-open --host ${DASHBOARD_BIND} --port ${DASHBOARD_PORT}"

cat > /etc/systemd/system/hermes.target <<'EOF'
[Unit]
Description=Hermes Agent (gateway + chat UI + panel)
Wants=hermes-zalo-sidecar.service hermes-gateway.service hermes-dashboard.service hermes-panel.service
After=network-online.target

[Install]
WantedBy=multi-user.target
EOF

# Sidecar Zalo chạy service RIÊNG, không để nó là tiến trình con của gateway.
# Lý do: nằm trong cgroup của gateway thì mỗi lần `systemctl restart hermes-gateway`
# systemd giết luôn sidecar, gateway khởi động lại gọi /health khi sidecar chưa kịp
# lên → adapter không lấy được uid của bot. Mà uid đó chỉ đọc MỘT LẦN lúc khởi động
# (adapter.py), nên hỏng ở đây là hỏng vĩnh viễn: hàm nhận diện @tag mở đầu bằng
# `if not self._self_uid: return False`, khiến bot bỏ qua mọi tin có tag trong nhóm
# mà không báo lỗi gì (nó ghi log ở mức DEBUG).
# Máy có thể cài NHIỀU plugin Zalo cùng lúc (vd một bản gốc + một bản tuỳ biến
# cho CRM). Chúng dùng chung cổng 3838, nên phải chạy sidecar của đúng plugin
# ĐANG BẬT — chạy nhầm bản khác thì mọi thứ vẫn "hoạt động" cho tới khi hai bản
# lệch nhau, và lúc đó không có dấu hiệu gì để lần ra.
ZALO_SIDECAR_JS="$(python3 - <<'PYEOF' 2>/dev/null
import pathlib, sys
import yaml

home = pathlib.Path("/root/.hermes")
try:
    cfg = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8")) or {}
except Exception:
    cfg = {}
enabled = set((cfg.get("plugins") or {}).get("enabled") or [])

for d in sorted((home / "plugins").glob("*")):
    manifest = d / "plugin.yaml"
    sidecar = d / "sidecar" / "server.js"
    if not manifest.exists() or not sidecar.exists():
        continue
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if line.startswith("name:") and line.split(":", 1)[1].strip() in enabled:
            print(sidecar)
            sys.exit(0)
PYEOF
)"
[[ -n "$ZALO_SIDECAR_JS" ]] || ZALO_SIDECAR_JS="${ZALO_PLUGIN_DIR}/sidecar/server.js"

if [[ "$WITH_ZALO" == "true" && -f "$ZALO_SIDECAR_JS" ]]; then
  log "Sidecar Zalo dùng plugin đang bật: $(dirname "$(dirname "$ZALO_SIDECAR_JS")" | xargs basename)"
  cat > /etc/systemd/system/hermes-zalo-sidecar.service <<EOF
[Unit]
Description=Hermes Agent — sidecar Zalo (Node)
After=network-online.target
Wants=network-online.target
PartOf=hermes.target
Before=hermes-gateway.service

[Service]
Type=simple
User=root
WorkingDirectory=$(dirname "$ZALO_SIDECAR_JS")
EnvironmentFile=${INSTALL_DIR}/.env
Environment=HOME=/root
ExecStart=/usr/bin/env node ${ZALO_SIDECAR_JS}
# Before= chỉ xếp thứ tự khởi động chứ không chờ sẵn sàng. Gateway gọi /health
# gần như ngay lập tức, nên phải chặn ở đây tới khi sidecar thật sự nghe cổng.
ExecStartPost=/bin/bash -c 'for i in \$(seq 1 30); do curl -sf "http://127.0.0.1:\${ZALO_PERSONAL_SIDECAR_PORT:-3838}/health" >/dev/null 2>&1 && exit 0; sleep 1; done; exit 0'
Restart=always
RestartSec=5
MemoryMax=512M

[Install]
WantedBy=multi-user.target
EOF
  log "Đã viết unit hermes-zalo-sidecar (chạy trước gateway, sống độc lập)"
fi

cat > /etc/systemd/system/hermes-gateway.service <<EOF
[Unit]
Description=Hermes Agent — Messaging Gateway
After=network-online.target hermes-zalo-sidecar.service
Wants=network-online.target
PartOf=hermes.target

[Service]
Type=simple
User=root
WorkingDirectory=${INSTALL_DIR}
EnvironmentFile=${INSTALL_DIR}/.env
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/local/bin/hermes gateway run
Restart=always
RestartSec=5
MemoryMax=1536M

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/hermes-dashboard.service <<EOF
[Unit]
Description=Hermes Agent — Chat UI
After=network-online.target
Wants=network-online.target
PartOf=hermes.target

[Service]
Type=simple
User=root
WorkingDirectory=${INSTALL_DIR}
EnvironmentFile=${INSTALL_DIR}/.env
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/local/bin/hermes dashboard ${DASHBOARD_ARGS}
Restart=always
RestartSec=5
MemoryMax=1024M

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/hermes-panel.service <<EOF
[Unit]
Description=Hermes LAN Panel (GUI quản lý)
After=network-online.target
Wants=network-online.target
PartOf=hermes.target

[Service]
Type=simple
User=root
WorkingDirectory=${PANEL_DIR}
EnvironmentFile=${INSTALL_DIR}/.env
Environment=PYTHONUNBUFFERED=1
ExecStart=${PANEL_DIR}/.venv/bin/uvicorn hermes_panel.main:app --host ${PANEL_BIND} --port ${PANEL_PORT} --workers 1 --proxy-headers
Restart=always
RestartSec=10
MemoryMax=512M

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload

# ---- 9b. Caddy + TLS (chỉ chế độ vps) -------------------------------------
if [[ "$MODE" == "vps" ]]; then
  step "9b. Caddy + chứng chỉ TLS cho ${DOMAIN}"

  if ! command -v caddy &>/dev/null; then
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
      | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
      > /etc/apt/sources.list.d/caddy-stable.list
    apt-get -qqy update >>"${LOG_FILE}" 2>&1
    apt-get -qqy install caddy >>"${LOG_FILE}" 2>&1 || die "Không cài được Caddy."
  fi
  log "Caddy: $(caddy version | head -1)"

  # Cảnh báo sớm nếu DNS chưa trỏ đúng — Caddy sẽ không xin được cert HTTP-01.
  RESOLVED=$(getent hosts "${DOMAIN}" | awk '{print $1}' | head -1)
  if [[ -n "$RESOLVED" && -n "$LAN_IP" && "$RESOLVED" != "$LAN_IP" ]]; then
    log "CẢNH BÁO: ${DOMAIN} đang trỏ ${RESOLVED}, không phải máy này (${LAN_IP})."
    log "          Caddy sẽ không xin được chứng chỉ cho tới khi sửa A record."
  fi

  # Caddy có thể đang bị systemd override trỏ sang Caddyfile khác (vd do bộ cài
  # khác để lại). Nếu vậy thì file ta ghi ở /etc/caddy/Caddyfile sẽ bị bỏ qua
  # trong im lặng — dời override ra để chỉ còn một nguồn cấu hình duy nhất.
  CADDY_OVERRIDE="/etc/systemd/system/caddy.service.d/override.conf"
  if [[ -f "$CADDY_OVERRIDE" ]] && ! grep -q "/etc/caddy/Caddyfile" "$CADDY_OVERRIDE"; then
    mv "$CADDY_OVERRIDE" "${CADDY_OVERRIDE}.bak-$(date +%s)"
    systemctl daemon-reload
    log "Đã dời override Caddy cũ (nó trỏ sang Caddyfile khác) — giữ bản sao .bak"
  fi

  mkdir -p /var/log/caddy

  # ── Điểm mở rộng cho từng máy ────────────────────────────────────────────
  # Bộ cài GHI ĐÈ /etc/caddy/Caddyfile mỗi lần chạy, nên mọi route riêng của
  # một máy cụ thể mà viết thẳng vào đó đều biến mất ở lần update kế tiếp — im
  # lặng, và chỉ lộ ra khi cái gì đó bắt đầu trả 404.
  #
  # Route riêng vì vậy sống ở /etc/caddy/site.d/*.caddy: bộ cài tạo thư mục,
  # `import` nó vào trong site block, và KHÔNG BAO GIỜ đụng vào nội dung bên
  # trong. Panel không cần biết máy này chạy thêm cái gì.
  #
  # Placeholder là bắt buộc: `import` với glob không khớp file nào là lỗi cứng
  # của Caddy, nên một máy chưa có route riêng vẫn phải có ít nhất một file.
  mkdir -p /etc/caddy/site.d
  if [[ -z "$(ls -A /etc/caddy/site.d 2>/dev/null)" ]]; then
    cat > /etc/caddy/site.d/00-readme.caddy <<'SITEDEOF'
# Route riêng của MÁY NÀY. Bộ cài panel không bao giờ ghi đè thư mục này.
#
# Đặt thêm file .caddy vào đây, ví dụ 10-webhooks.caddy:
#
#   handle /webhooks/* {
#       reverse_proxy 127.0.0.1:8644
#   }
#
# Nội dung được `import` vào bên trong site block của domain chính, nên viết
# thẳng directive (handle/redir/respond...), KHÔNG bọc thêm site block nữa.
SITEDEOF
  fi

  cat > /etc/caddy/Caddyfile <<CADDYEOF
{
    email admin@${DOMAIN}
    admin off
}

# Panel quản trị ở gốc domain — panel tự có trang đăng nhập riêng.
${DOMAIN} {
    header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains"
        X-Content-Type-Options "nosniff"
        Referrer-Policy "strict-origin-when-cross-origin"
        -Server
    }
    # Route riêng của máy này (nếu có) — xem /etc/caddy/site.d/.
    # Đặt TRƯỚC catch-all bên dưới để một handle cụ thể còn cơ hội khớp.
    import /etc/caddy/site.d/*.caddy

    # Catch-all về panel. Là `handle` chứ không phải directive trần: trộn
    # `handle` (trong site.d) với một directive trần ở cùng cấp thì thứ tự khớp
    # do Caddy tự quyết, và route riêng sẽ thua một cách khó hiểu.
    handle {
        reverse_proxy 127.0.0.1:${PANEL_PORT}
    }

    log {
        output file /var/log/caddy/access.log {
            roll_size 50mb
            roll_keep 5
        }
    }
}
CADDYEOF

  # Chat UI chỉ được phơi ra Internet KHI nó thực sự có mật khẩu của riêng nó.
  # Caddy không gác gì cho site này, nên thiếu bước đó là mở toang chat UI.
  if [[ "$CHAT_AUTH_OK" == "true" ]]; then
    cat >> /etc/caddy/Caddyfile <<CADDYCHATEOF

# Chat UI của Hermes ở cổng riêng, dùng chung chứng chỉ.
# Không dùng chung cổng 443 với panel vì cả hai đều sở hữu /api/*.
${DOMAIN}:${CHAT_TLS_PORT} {
    reverse_proxy 127.0.0.1:${DASHBOARD_PORT} {
        header_up Host "localhost:${DASHBOARD_PORT}"
        header_up Origin "http://127.0.0.1:${DASHBOARD_PORT}"
        flush_interval -1
        transport http {
            read_timeout 24h
        }
    }
}
CADDYCHATEOF
    log "Chat UI sẽ mở ở https://${DOMAIN}:${CHAT_TLS_PORT} (có mật khẩu riêng)"
  else
    log "CẢNH BÁO: chat UI CHƯA có mật khẩu → không phơi ra ${CHAT_TLS_PORT}."
    log "          Xem tạm bằng: ssh -L ${DASHBOARD_PORT}:127.0.0.1:${DASHBOARD_PORT} root@${LAN_IP}"
  fi

  caddy validate --config /etc/caddy/Caddyfile >>"${LOG_FILE}" 2>&1 \
    || die "Caddyfile sinh ra không hợp lệ — xem ${LOG_FILE}."
  systemctl enable caddy >/dev/null 2>&1 || true
  systemctl restart caddy || die "Không khởi động được Caddy."
  log "Caddy đã chạy: panel ở https://${DOMAIN}, chat UI ở https://${DOMAIN}:${CHAT_TLS_PORT}"
fi

# ---- 10. Tường lửa (chỉ khi UFW đang bật) ---------------------------------
if command -v ufw &>/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
  step "10. Mở cổng trên UFW"
  if [[ "$MODE" == "vps" ]]; then
    # Panel và chat UI đều nấp sau Caddy → chỉ mở cổng của Caddy.
    ufw allow 80/tcp  comment 'caddy-http'  >/dev/null 2>&1 || true
    ufw allow 443/tcp comment 'caddy-https' >/dev/null 2>&1 || true
    # Chỉ mở cổng chat UI khi nó có mật khẩu (khớp với Caddyfile ở bước 9b).
    if [[ "$CHAT_AUTH_OK" == "true" ]]; then
      ufw allow "${CHAT_TLS_PORT}/tcp" comment 'hermes-chat-tls' >/dev/null 2>&1 || true
    else
      ufw delete allow "${CHAT_TLS_PORT}/tcp" >/dev/null 2>&1 || true
    fi
    # Cổng panel/dashboard thô không được phơi ra: nếu lần cài trước đã mở thì đóng lại.
    ufw delete allow "${PANEL_PORT}/tcp" >/dev/null 2>&1 || true
    ufw delete allow "${DASHBOARD_PORT}/tcp" >/dev/null 2>&1 || true
    log "Đã mở 80/443$([[ "$CHAT_AUTH_OK" == "true" ]] && echo "/${CHAT_TLS_PORT}"); đóng ${PANEL_PORT} và ${DASHBOARD_PORT} khỏi Internet"
  elif [[ -n "$ALLOW_LAN" ]]; then
    ufw allow from "$ALLOW_LAN" to any port "${PANEL_PORT}" proto tcp comment 'hermes-panel' || true
    [[ "$CHAT_LOCAL" == "true" ]] || \
      ufw allow from "$ALLOW_LAN" to any port "${DASHBOARD_PORT}" proto tcp comment 'hermes-chat' || true
    log "Đã mở ${PANEL_PORT} (và chat UI) cho dải ${ALLOW_LAN}"
  else
    ufw allow "${PANEL_PORT}/tcp" comment 'hermes-panel' || true
    [[ "$CHAT_LOCAL" == "true" ]] || ufw allow "${DASHBOARD_PORT}/tcp" comment 'hermes-chat' || true
    log "Đã mở ${PANEL_PORT}/tcp — nên siết lại bằng --allow-lan <CIDR>"
  fi
else
  log "UFW không bật — bỏ qua bước tường lửa"
fi

# ---- 11. Khởi động --------------------------------------------------------
step "11. Bật và khởi động dịch vụ"
systemctl enable hermes.target hermes-panel.service >/dev/null 2>&1 || true
systemctl restart hermes-panel.service
if [[ -f /etc/systemd/system/hermes-zalo-sidecar.service ]]; then
  systemctl enable hermes-zalo-sidecar.service >/dev/null 2>&1 || true
  systemctl restart hermes-zalo-sidecar.service || log "CẢNH BÁO: sidecar Zalo chưa chạy được"
fi
if [[ "$SKIP_HERMES" != "true" ]]; then
  systemctl enable hermes-gateway.service hermes-dashboard.service >/dev/null 2>&1 || true
  systemctl restart hermes-dashboard.service || log "CẢNH BÁO: chat UI chưa chạy được"
  systemctl restart hermes-gateway.service   || log "CẢNH BÁO: gateway chưa chạy (chưa cấu hình model là bình thường)"
fi

# ---- 12. Kiểm tra sức khoẻ ------------------------------------------------
step "12. Kiểm tra"
PANEL_OK=false
for _ in $(seq 1 15); do
  if curl -sf "http://127.0.0.1:${PANEL_PORT}/health" >/dev/null 2>&1; then PANEL_OK=true; break; fi
  sleep 2
done
CHAT_OK=false
if [[ "$CHAT_LOCAL" != "true" ]]; then
  curl -sf -o /dev/null --max-time 5 "http://${LAN_IP}:${DASHBOARD_PORT}/" && CHAT_OK=true || true
else
  curl -sf -o /dev/null --max-time 5 "http://127.0.0.1:${DASHBOARD_PORT}/" && CHAT_OK=true || true
fi

svc() { systemctl is-active --quiet "$1" && echo "OK" || echo "CHƯA CHẠY"; }

log ""
log "============================================================"
log "  Cài đặt hoàn tất"
log "============================================================"
log "  Dịch vụ:"
log "    hermes-panel      : $(svc hermes-panel.service)"
log "    hermes-gateway    : $(svc hermes-gateway.service)"
log "    hermes-dashboard  : $(svc hermes-dashboard.service)"
log ""
if [[ "$MODE" == "vps" ]]; then
log "  PANEL:"
log "    https://${DOMAIN}     $([[ "$PANEL_OK" == true ]] && echo '(đã phản hồi)' || echo '(chưa phản hồi — xem journalctl -u hermes-panel)')"
else
log "  PANEL (trỏ Nginx Proxy Manager vào đây):"
log "    http://${LAN_IP}:${PANEL_PORT}     $([[ "$PANEL_OK" == true ]] && echo '(đã phản hồi)' || echo '(chưa phản hồi — xem journalctl -u hermes-panel)')"
fi
log "    Tài khoản : ${ADMIN_USER}"
if [[ -n "$PASSWORD_PLAIN" ]]; then
log "    Mật khẩu  : ${PASSWORD_PLAIN}     <-- LƯU LẠI NGAY, chỉ hiện một lần"
else
log "    Mật khẩu  : (giữ nguyên mật khẩu cũ)"
fi
log ""
log "  CHAT UI: ${CHAT_URL}  $([[ "$CHAT_OK" == true ]] && echo '(đã phản hồi)' || echo '(chưa phản hồi)')"
if [[ "$DASHBOARD_BIND" == "0.0.0.0" ]]; then
log "    Đăng nhập chat UI: dùng chung tài khoản/mật khẩu của panel ở trên."
else
log "    Chat UI chỉ nghe 127.0.0.1 (chưa đặt được mật khẩu hoặc bật --chat-local)."
log "    Xem tạm bằng SSH tunnel:  ssh -L ${DASHBOARD_PORT}:127.0.0.1:${DASHBOARD_PORT} root@${LAN_IP}"
fi
log ""
if [[ "$MODE" == "vps" ]]; then
log "  Caddy tự lo TLS — không cần Nginx Proxy Manager."
log "    Panel   : https://${DOMAIN}"
log "    Chat UI : https://${DOMAIN}:${CHAT_TLS_PORT}"
else
log "  Trên Nginx Proxy Manager:"
log "    Panel   -> Forward: ${LAN_IP}:${PANEL_PORT}   (bật Websockets)"
log "    Chat UI -> Forward: ${LAN_IP}:${DASHBOARD_PORT}  (bật Websockets)"
fi
log ""
log "  Bước tiếp theo: mở panel → đăng nhập → 'Đăng nhập ChatGPT' → 'Kết nối Zalo'."
log "  Log cài đặt: ${LOG_FILE}"
log "============================================================"
