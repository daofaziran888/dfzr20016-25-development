import { $, api, list, action, notify } from "./client.js";

let selected;
let lastItems = [];

function referralText(referral) {
  if (!referral) return "尚未转介到咨询登记";
  const pending = referral.待办更正数 ? ` · ${referral.待办更正数} 条更正待办理` : "";
  return `已转介 · 咨询号 ${referral.咨询编号}（${referral.回执编号 || "回执"}）${pending}`;
}

function renderReferralPanel(item) {
  const state = $("referral-state");
  const link = $("referral-link");
  if (!state || !link) return;
  const referral = item?.referral || null;
  state.textContent = referralText(referral);
  state.classList.toggle("is-done", Boolean(referral));
  if (referral && referral.咨询编号) {
    link.href = `/inquiry?focus=${encodeURIComponent(referral.咨询编号)}`;
    link.textContent = `去工作台核对 ${referral.咨询编号}`;
    link.hidden = false;
  } else {
    link.hidden = true;
    link.removeAttribute("href");
  }
}

function select(item) {
  selected = item.id;
  $("result").hidden = false;
  $("prediction").textContent =
    `${item.suggested || "证据不足，待人工复核"} · 样本相似度 ${Math.round(item.score * 100)}%`;
  $("example").textContent = item.example
    ? `相近样本：${item.example}`
    : "没有相同的文本特征";
  $("label").value = item.reviewed || item.suggested || "";
  renderReferralPanel(item);
}

async function refresh() {
  const data = await api("/api/triage/recent");
  lastItems = data.items;
  if (!$("label").options.length)
    $("label").replaceChildren(
      new Option("请选择主题", ""),
      ...data.labels.map((t) => new Option(t, t)),
    );
  list(
    data.items,
    (el, row) => {
      const text = document.createElement("p");
      text.textContent = row.text;
      const open = document.createElement("button");
      open.className = "secondary";
      open.type = "button";
      open.textContent = row.reviewed
        ? `查看复核 · ${row.reviewed}`
        : `复核 · ${row.suggested || "待判断"}`;
      open.onclick = () => select(row);
      el.append(text, open);

      const box = document.createElement("div");
      box.className = "referral-box";
      box.dataset.testid = `referral-box-${row.id}`;

      if (row.referral) {
        const no = document.createElement("span");
        no.className = "referral-no";
        no.dataset.testid = `referral-number-${row.id}`;
        no.textContent = `接收号 ${row.referral.咨询编号}`;

        const link = document.createElement("a");
        link.className = "referral-row-link";
        link.dataset.testid = `referral-link-${row.id}`;
        link.href = `/inquiry?focus=${encodeURIComponent(row.referral.咨询编号)}`;
        link.textContent = `核对回执 ${row.referral.咨询编号}`;

        box.append(no, link);
      } else {
        const send = document.createElement("button");
        send.type = "button";
        send.className = "secondary referral-send";
        send.dataset.testid = `referral-${row.id}`;
        send.textContent = "转介到咨询登记";
        send.onclick = () =>
          sendReferral(row.id).catch((error) => notify(error.message, true));
        box.append(send);
      }
      el.append(box);
    },
    "尚无反馈。",
  );
  return data;
}

async function sendReferral(id) {
  const result = await api(`/api/triage/${id}/referral`, {});
  const receipt = result.receipt || {};
  await refresh();
  const current = lastItems.find((row) => row.id === id);
  if (selected === id && current) select(current);
  const qno = receipt.咨询编号 || result.咨询编号 || "";
  notify(
    result.created === false
      ? `该反馈已按原回执转介，沿用咨询号 ${qno}，未重复登记`
      : `分拣转介回执已送达咨询登记，独立咨询号 ${qno}`,
  );
}

action($("form"), "submit", async () => {
  const item = await api("/api/triage/predict", { text: $("message").value });
  await refresh();
  select(item);
  notify("预测已保存");
});

action($("review"), "submit", async () => {
  if (!$("label").value) throw new Error("请选择确认的主题");
  await api(`/api/triage/${selected}/review`, { label: $("label").value });
  await refresh();
  const updated = lastItems.find((row) => row.id === selected);
  if (updated) select(updated);
  notify("复核已保存，后续判断将使用该样本；若已转介，更正会同步到咨询回执");
});

action($("referral-btn"), "click", async () => {
  if (selected == null) throw new Error("请先在近期反馈中选择一条反馈");
  await sendReferral(selected);
});

refresh()
  .then((data) => {
    // 支持从工作台回执链接回首页并定位原反馈：/desk/index.html?feedback=19
    const focusId = new URLSearchParams(window.location.search).get("feedback");
    if (focusId) {
      const target = data.items.find((row) => String(row.id) === String(focusId));
      if (target) select(target);
    }
  })
  .catch((e) => notify(e.message, true));
