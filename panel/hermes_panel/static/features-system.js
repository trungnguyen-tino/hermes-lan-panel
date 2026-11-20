/* Ba trang quản trị hệ thống: Kênh chat, Lịch tự động, Lệnh Hermes.
   Tách khỏi features.js (đã 470 dòng) vì đây là nhóm chức năng riêng và không
   dùng chung state nào với các thẻ ChatGPT/Zalo/Model bên đó.

   Cả ba đều nạp lười — chỉ gọi API khi người dùng thực sự mở trang, để vòng
   lặp làm mới 8 giây không bắn thêm request cho trang đang đóng. */
(function () {
  const { $, api, toast } = window.Panel;

  function onOpen(view, fn) {
    const nav = document.querySelector('[data-view="' + view + '"]');
    if (nav) nav.addEventListener("click", fn);
  }

  /* ── Kênh chat ───────────────────────────────────────────────────────── */
  function channelCard(ch) {
    const card = document.createElement("div");
    card.className = "card";
    const state = ch.enabled
      ? '<span class="badge ok">đang bật</span>'
      : '<span class="badge">chưa bật</span>';
    card.innerHTML =
      '<div class="card-head"><div><h3>' + ch.label + " " + state + "</h3>" +
      '<p class="muted small">' + ch.hint + "</p></div></div>" +
      '<div class="card-body">' +
      '<div class="field"><label>' + ch.env_var + "</label>" +
      '<input data-token placeholder="' + (ch.enabled ? ch.value : "dán token vào đây") + '"></div>' +
      (Object.keys(ch.extras).length
        ? Object.keys(ch.extras)
            .map(
              (k) =>
                '<div class="field"><label>' + k + "</label>" +
                '<input data-extra="' + k + '" value="' + (ch.extras[k] || "") + '">' +
                '<span class="hint">Để trống là xoá hẳn khoá này.</span></div>'
            )
            .join("")
        : "") +
      '<div class="row"><button class="primary" data-save>Lưu</button>' +
      (ch.enabled ? '<button class="danger" data-del>Tắt kênh</button>' : "") +
      "</div></div>";

    card.querySelector("[data-save]").addEventListener("click", async () => {
      const extras = {};
      card.querySelectorAll("[data-extra]").forEach((el) => {
        extras[el.dataset.extra] = el.value.trim();
      });
      const token = card.querySelector("[data-token]").value.trim();
      if (!token) return toast("Cần nhập token để bật kênh này.", true);
      try {
        await api("api/channels/" + ch.channel, {
          method: "PUT",
          body: { token: token, extras: extras },
        });
        toast("Đã lưu " + ch.label + ". Gateway đang khởi động lại…");
        loadChannels();
      } catch (e) {
        toast(e.message, true);
      }
    });

    const del = card.querySelector("[data-del]");
    if (del) {
      del.addEventListener("click", async () => {
        try {
          await api("api/channels/" + ch.channel, { method: "DELETE" });
          toast("Đã tắt " + ch.label + ".");
          loadChannels();
        } catch (e) {
          toast(e.message, true);
        }
      });
    }
    return card;
  }

  async function loadChannels() {
    const box = $("ch-body");
    try {
      const data = await api("api/channels");
      box.innerHTML = "";
      data.channels.forEach((ch) => box.appendChild(channelCard(ch)));
    } catch (e) {
      box.innerHTML = '<p class="muted">Không tải được: ' + e.message + "</p>";
    }
  }

  /* ── Lịch tự động ────────────────────────────────────────────────────── */
  async function loadCron() {
    const out = $("cron-list");
    try {
      const data = await api("api/cron");
      out.textContent = data.jobs.length ? data.jobs.join("\n") : "Chưa có việc nào.";
    } catch (e) {
      out.textContent = "Không tải được: " + e.message;
    }
  }

  async function addCron() {
    const spec = $("cron-spec").value.trim();
    const command = $("cron-command").value.trim();
    if (!spec || !command) return toast("Cần điền cả lịch chạy và việc cần làm.", true);
    const btn = $("cron-add");
    btn.disabled = true;
    try {
      await api("api/cron", {
        method: "POST",
        body: { spec: spec, command: command, name: $("cron-name").value.trim() },
      });
      toast("Đã thêm việc.");
      $("cron-command").value = "";
      $("cron-name").value = "";
      loadCron();
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  /* ── Lệnh Hermes ─────────────────────────────────────────────────────── */
  /* Giữ khớp với ALLOWED_SUBCOMMANDS trong hermes_cli.py. Backend vẫn là nơi
     quyết định — danh sách này chỉ để người dùng khỏi phải gõ và đoán. */
  const SUBCOMMANDS = [
    ["status", "Tình trạng các thành phần"],
    ["version", "Phiên bản Hermes"],
    ["doctor", "Tự kiểm tra cấu hình"],
    ["config", "Xem/sửa cấu hình"],
    ["model", "Model đang dùng"],
    ["cron", "Lịch tự động"],
    ["logs", "Nhật ký"],
    ["skills", "Kỹ năng"],
    ["sessions", "Phiên hội thoại"],
    ["memory", "Trí nhớ"],
    ["tools", "Công cụ"],
    ["insights", "Thống kê sử dụng"],
    ["auth", "Tài khoản provider"],
  ];

  function fillSubcommands() {
    const sel = $("cli-sub");
    if (sel.options.length) return;
    SUBCOMMANDS.forEach(([name, desc]) => {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name + " — " + desc;
      sel.appendChild(opt);
    });
  }

  async function runCli() {
    const btn = $("cli-run");
    const out = $("cli-out");
    btn.disabled = true;
    out.textContent = "Đang chạy…";
    try {
      const data = await api("api/cli", {
        method: "POST",
        body: {
          subcommand: $("cli-sub").value,
          args: $("cli-args").value.trim().split(/\s+/).filter(Boolean),
        },
      });
      out.textContent = (data.stdout || "") + (data.stderr ? "\n[lỗi]\n" + data.stderr : "");
      if (!out.textContent.trim()) out.textContent = "(lệnh chạy xong, không có kết quả in ra)";
    } catch (e) {
      out.textContent = "Không chạy được: " + e.message;
    } finally {
      btn.disabled = false;
    }
  }

  onOpen("channels", loadChannels);
  window.Panel.onProfileChange(loadChannels);
  onOpen("cron", loadCron);
  onOpen("cli", fillSubcommands);
  $("cron-refresh").addEventListener("click", loadCron);
  $("cron-add").addEventListener("click", addCron);
  $("cli-run").addEventListener("click", runCli);
})();
