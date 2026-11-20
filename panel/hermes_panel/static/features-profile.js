/* Cấu hình bot Zalo của hồ sơ phụ — chỉ có ở chế độ tino-mgmt.

   Form dựng từ api/profile-env: danh sách khoá do backend khai báo một chỗ
   (profiles.OWNED_KEYS). Chủ bot đặt bằng nút "Lưu chủ bot" sau khi quét QR,
   Telegram nằm ở trang Kênh chat — nên hai nhóm đó không lặp lại ở đây. */
(function () {
  "use strict";

  const Panel = window.Panel;
  const { $, api, toast } = Panel;
  if (!Panel.tino) return;

  const SKIP = ["ZALO_PERSONAL_OWNER_UID"];

  function field(item) {
    const wrap = document.createElement("div");
    wrap.className = "field";
    const id = "pf-" + item.key;
    wrap.innerHTML = '<label for="' + id + '"></label><input id="' + id + '"><span class="hint"></span>';
    wrap.querySelector("label").textContent = item.label;
    wrap.querySelector(".hint").textContent = item.help;
    const input = wrap.querySelector("input");
    input.value = item.value || "";
    input.dataset.key = item.key;
    if (item.kind === "port") input.inputMode = "numeric";
    return wrap;
  }

  function message(box, text) {
    box.innerHTML = "";
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = text;
    box.appendChild(p);
  }

  async function load() {
    const secondary = Panel.profile() !== "default";
    $("zalo-profile-box").classList.toggle("hidden", !secondary);
    if (!secondary) return;
    $("zalo-profile-name").textContent = Panel.profile();
    const body = $("zalo-profile-body");
    try {
      const data = await api("api/profile-env");
      body.innerHTML = "";
      data.items
        .filter((item) => item.group === "zalo" && SKIP.indexOf(item.key) === -1)
        .forEach((item) => body.appendChild(field(item)));
    } catch (e) {
      message(body, "Không tải được: " + e.message);
    }
  }

  $("zalo-profile-save").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const values = {};
    document.querySelectorAll("#zalo-profile-body input[data-key]").forEach((el) => {
      values[el.dataset.key] = el.value.trim();
    });
    button.disabled = true;
    try {
      const data = await api("api/profile-env", { method: "PUT", body: { values: values } });
      toast(data.saved.length ? "Đã lưu. Gateway đang khởi động lại…" : "Không có gì thay đổi.", "ok");
      await load();
    } catch (e) {
      toast(e.message, "err");
    } finally {
      button.disabled = false;
    }
  });

  Panel.onProfileChange(load);
})();
