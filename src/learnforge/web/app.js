"use strict";
const $ = (selector) => document.querySelector(selector);
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const paths = {
  home: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  book: "M4 5q4-2 8 1 4-3 8-1v15q-4-2-8 0-4-2-8 0z M12 6v14",
  code: "m7 7-5 5 5 5m10-10 5 5-5 5m-3-13-4 16",
  time: "M3 12a9 9 0 1 0 2.6-6.4L3 8M3 3v5h5m4-1v5l3 2",
  check: "m5 12 4 4L19 6",
  more: "m7 10 5 5 5-5",
  right: "m9 6 6 6-6 6",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  close: "M6 6l12 12M18 6 6 18",
  git: "M6 3v12m0 0a3 3 0 1 0 0 6 3 3 0 1 0 0-6m0 0c0-6 12-1 12-8m0 0a3 3 0 1 0 0-6 3 3 0 1 0 0 6",
  plus: "M5 12h14M12 5v14",
  replay: "M3 10a9 9 0 1 1 1 7M3 4v6h6",
  play: "M6 4l13 8-13 8z",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
  info: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5m0-9v.3",
  doc: "M5 2h9l5 5v15H5zM14 2v6h5M9 12h6M9 16h5",
  chart: "M4 4v16h17M9 15v-3M14 15V6M19 15V9",
  down: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6",
  diff: "M5 2h10l4 4v16H5zM9 10h6m-3-3v6m-3 4h6",
  list: "M9 6h12M9 12h12m-12 6h12M3 6h1m-1 6h1m-1 6h1",
  lab: "M9 3h6m-5 0v7l-6 9q-1 2 1 2h14q2 0 1-2l-6-9V3M7 15h10",
  cross: "M3 12h5l3-9 4 18 2-9h5",
  toggle: "M3 4h18v16H3zM9 4v16",
  folder: "M3 5h7l2 3h9v12H3z",
  copy: "M8 8h12v13H8zM4 16V3h12",
  upload: "M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5",
  help: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9a3 3 0 1 1 4 3c-1 .4-1 1-1 2m0 3v.2",
  layers: "m3 7 9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5",
  repo: "M5 17V4q0-2 2-2h12v20H7a2.5 2.5 0 0 1 0-5h12M9 6h6",
  terminal: "M3 4h18v16H3zM7 9l3 3-3 3m6 0h4",
  expand: "M4 9V4h5m6 0h5v5m0 6v5h-5M9 20H4v-5",
  spark: "M10 3Q9 11 2 12q7 1 8 9 1-8 8-9-7-1-8-9M19 2v6m-3-3h6",
  shield: "M12 2 4 5v7q0 6 8 10 8-4 8-10V5zM8 12l3 3 5-6",
};
const icon = (name, size = 17) =>
  `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
const btn = (act, ico, title, cls = "", label = "") =>
  `<button type="button" class="${cls}" data-act="${esc(act)}" ${label ? `aria-label="${esc(label)}" title="${esc(label)}"` : ""}>${ico ? icon(ico) : ""}${title}</button>`;
const names = {
  improve: "代码改进",
  ingest: "资料入库",
  learn: "学习讲解",
  ask: "知识问答",
  maintain: "更新索引",
};
const pages = {
  home: "任务工作台",
  document: "资料库",
  code: "代码索引",
  history: "任务历史",
  feishu: "飞书任务",
};
const statusMap = {
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
  running: "执行中",
  queued: "排队中",
};
const sourceMap = { demo: "离线示例", web: "工作台", cli: "命令行", feishu: "飞书" };
const stages = {
  ingesting: "解析资料",
  indexing_repository: "构建代码索引",
  retrieving_evidence: "检索证据",
  planning: "生成修改计划",
  planning_retry: "修正计划",
  preparing_worktree: "创建独立工作区",
  baseline_checks: "运行基线测试",
  acceptance_baseline: "验证原始行为",
  implementing: "执行代码修改",
  verifying: "回归测试",
  acceptance_candidate: "验证候选改动",
  agent_iteration: "Agent 迭代",
  model_call: "模型调用",
  explaining: "生成讲解",
  embedding_fallback: "向量检索降级",
};
let state = { tasks: [], projects: [] },
  current = null,
  page = "home",
  tab = "overview",
  project = "",
  taskId = "",
  version = 0;
let query = "",
  offset = 0,
  library = null,
  historyFilter = "all",
  replaying = false,
  pollBusy = false,
  toastTimer;
const param = new URLSearchParams(location.hash.slice(1));
if (param.has("key")) {
  sessionStorage.setItem("lf-key", param.get("key"));
  history.replaceState(null, "", location.pathname);
}
const auth = sessionStorage.getItem("lf-key");
async function api(path, body) {
  const headers = { "X-LearnForge": "1" };
  if (auth) headers.Authorization = "Bearer " + auth;
  const response = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    body,
    headers,
    cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok)
    throw Error(typeof data.detail === "string" ? data.detail : "请求未完成，请检查本地服务与任务参数");
  return data;
}
function toast(text) {
  const box = $("#toast");
  box.textContent = text;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.hidden = true), 3500);
}
function stamp(t) {
  return new Date(t * 1000).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}
function clock(t) {
  return new Date(t * 1000).toLocaleTimeString("zh-CN", { hour12: false });
}
const duration = (n) =>
  n < 1
    ? Math.max(0, Math.round(n * 1000)) + " ms"
    : n < 60
      ? n.toFixed(1) + " s"
      : Math.floor(n / 60) + " 分 " + Math.round(n % 60) + " 秒";
const ongoing = (t) => t && ["running", "queued"].includes(t.status);
const badge = (t) =>
  `<span class="badge ${esc(t.status)}">${icon(t.status === "completed" ? "check" : t.status === "failed" ? "close" : "clock", 14)}${t.cancelling && ongoing(t) ? "正在取消" : statusMap[t.status] || esc(t.status)}</span>`;
const projectName = (id) => (state.demo ? "Retrieval Lab" : id);
const empty = (text, action = "") =>
  `<div class="empty">${icon("layers", 32)}<p>${esc(text)}</p>${action}</div>`;
function sidebar() {
  $("#side").innerHTML = `<div class="brand"><img src="/logo.svg" alt="">LearnForge</div>
    ${btn("new", "plus", "新建任务", "primary new")}
    <div class="caption">工作空间</div>
    <nav>${Object.entries(pages)
      .filter(([k]) => !state.demo || k !== "feishu")
      .map(([k, v]) =>
        btn(
          "nav:" + k,
          { home: "home", document: "book", code: "code", history: "time", feishu: "layers" }[k],
          v +
            (k === "feishu"
              ? "<em>" + state.tasks.filter((t) => t.source === "feishu").length + "</em>"
              : ""),
          page === k ? "active" : "",
        ),
      )
      .join("")}</nav>
    <div class="line"></div><div class="caption">最近任务</div>
    <nav class="recent">${
      state.tasks
        .filter(
          (t, i, all) =>
            t.source !== "demo" || t.id === taskId || all.findIndex((x) => x.source === "demo") === i,
        )
        .slice(0, 6)
        .map((t) =>
          btn(
            "task:" + t.id,
            "",
            `<i class="dot ${esc(t.status)}"></i><span>${esc(t.title)}</span>`,
            t.id === taskId && page === "home" ? "selected" : "",
            t.title,
          ),
        )
        .join("") || "<small>还没有任务</small>"
    }</nav>
    <div class="foot">${btn("guide", "help", "使用指南")}${btn("settings", "terminal", "运行环境")}
      <div class="line"></div><div class="identity"><b>LF</b><div>${state.demo ? "演示工作区" : "个人工作区"}<small><i class="dot completed"></i>本机服务已连接</small></div></div>
    </div>`;
  $("#bar").innerHTML = `<div class="row crumbs">${btn("menu", "toggle", "", "quiet", "切换侧栏")}<i></i>
    <span class="crumbLabel">工作空间</span>${icon("right", 14)}<strong>${pages[page]}</strong></div>
    <div class="row">${btn("settings", state.demo ? "lab" : "shield", state.demo ? "离线演示" : "个人模式", "mode")}
    ${btn("refresh", "replay", "", "quiet", "刷新数据")}${btn("focus", "expand", "", "quiet", "切换全屏")}</div>`;
}
function tabs(t) {
  const items = [
    ["overview", "运行概览"],
    ["evidence", "检索证据", t.evidence.length],
  ];
  if (t.kind === "improve")
    items.push(["patch", "代码变更", splitPatch(t.patch).length], ["tests", "测试报告"]);
  items.push(["events", "执行日志"]);
  return `<div class="tabs">${items.map(([id, label, n]) => btn("tab:" + id, "", label + (n ? `<em>${n}</em>` : ""), tab === id ? "chosen" : "")).join("")}</div>`;
}
function taskView(t) {
  if (!t)
    return empty(
      state.demo ? "还没有运行记录" : "暂无任务，选择一个项目开始使用",
      state.demo ? btn("run", "play", "运行示例", "primary") : btn("new", "plus", "新建任务", "primary"),
    );
  const running = ongoing(t),
    meta = [
      ["layers", t.source === "feishu" ? "飞书" : null],
      ["repo", projectName(t.project)],
      ["git", t.review.base?.slice(0, 8)],
      ["clock", stamp(t.created)],
      ["cross", duration((running ? Date.now() / 1000 : t.updated) - t.created)],
    ];
  const actions = running
    ? t.can_cancel && !t.cancelling
      ? btn("cancel", "close", "取消任务")
      : ""
    : t.source === "demo" && state.demo
      ? btn("run", "play", "重新运行", "primary")
      : btn("new", "plus", "新建任务", "primary");
  const head = `<div class="heading"><div><div class="title"><h1>${esc(t.title)}</h1>${badge(t)}</div>
    <div class="meta">${meta
      .filter((a) => a[1])
      .map(([ico, s]) => `<span>${icon(ico, 15)}${esc(s)}</span>`)
      .join("")}</div></div>
    <div class="row actions">${!running ? btn("export", "down", "导出报告") : ""}${actions}</div></div>`;
  const content =
    tab === "overview"
      ? overview(t)
      : tab === "events"
        ? events(t)
        : tab === "patch"
          ? patchView(t)
          : tab === "tests"
            ? testView(t)
            : evidence(t);
  return head + tabs(t) + (t.error ? `<div class="error">${esc(t.error)}</div>` : "") + content;
}
const title = (ico, text, extra = "") =>
  `<div class="sectionHead"><h2>${icon(ico, 19)}${text}</h2>${extra}</div>`;
function metrics(exp) {
  const row = (
    name,
    a,
    b,
    formatter,
    tip,
  ) => `<div class="metric"><div class="row between"><h3 title="${tip}">${name} ${icon("info", 14)}</h3>
    <b class="rise">↗ ${name === "Recall@1" ? Math.round((b - a) * 100) + " pp" : (b - a).toFixed(2)}</b></div>
    <div class="bars">${[a, b].map((v, i) => `<div><span>${i ? "优化后" : "基线"}</span><meter min="0" max="1" value="${Number(v)}"></meter><strong>${formatter(v)}</strong></div>`).join("")}</div></div>`;
  return `<section class="panel metrics">${title("chart", "检索效果对比", `<span class="sub">${exp.before.cases} 条合成查询 · 仅供演示</span>`)}
    <div class="metricGrid">${row("Recall@1", exp.before.recall_at_1, exp.after.recall_at_1, (n) => Math.round(n * 100) + "%", "首位命中率，pp 表示百分点")}
    ${row("MRR", exp.before.mrr, exp.after.mrr, (n) => n.toFixed(2), "正确结果排名倒数的平均值")}</div><div class="try">${btn("lab", "lab", "试一试不同的查询 " + icon("arrow", 14), "link")}</div></section>`;
}
function overview(t) {
  const sample = t.experiment.before,
    v = t.review.verification || {};
  const text =
    t.source === "demo"
      ? "将重复词频累加改为按不同查询词的覆盖率评分，避免单个词重复出现导致文档被错误排到首位。"
      : t.plan.summary || t.summary;
  const summary = `<section class="panel summary">${title("spark", ongoing(t) ? "当前进度" : t.kind === "improve" ? "变更摘要" : "任务结果")}
    <div class="prose">${ongoing(t) ? esc(stages[t.stage] || "正在准备工作区…") : answer(text, t)}</div>
    ${v.cases?.length ? `<div class="tokens">${v.cases.map((c) => `<span class="${c.candidate_passed ? "" : "bad"}">${icon(c.candidate_passed ? "check" : "close", 14)}${esc(caseName(c.id))}</span>`).join("")}</div>` : ""}</section>`;
  return `<div class="layout"><div class="stack">${summary}${sample ? metrics(t.experiment) : ""}
  ${t.patch ? patchView(t, true) : t.evidence.length ? evidence(t, true) : ""}</div>
  <div class="stack">${timeline(t)}${t.attachments.length ? `<section class="panel">${title("book", "参考资料")}${t.attachments.map((n) => btn(t.evidence.length ? "tab:evidence" : "nav:document", "doc", esc(n), "fileLink")).join("")}</section>` : ""}</div></div>`;
}
function timeline(t) {
  const groups = [
    ["资料入库", ["ingesting"]],
    ["源码索引", ["indexing_repository"]],
    ["证据检索", ["retrieving_evidence"]],
    ["方案规划", ["planning", "planning_retry", "preparing_worktree"]],
    ["基线测试", ["baseline_checks", "acceptance_baseline"]],
    ["代码修改", ["implementing", "agent_iteration"]],
    ["测试验收", ["verifying", "acceptance_candidate"]],
    ["生成讲解", ["explaining"]],
  ]
    .map(([name, keys]) => ({ name, list: t.events.filter((x) => keys.includes(x.stage)) }))
    .filter((g) => g.list.length);
  const last = ongoing(t) ? Date.now() / 1000 : t.updated;
  return `<section class="panel timeline">${title("cross", "执行轨迹", btn("tab:events", "", "全部日志", "link"))}
  <div class="rail">${groups
    .map((g, i) => {
      const end = groups[i + 1]?.list[0].at || last;
      const mode = i === groups.length - 1 ? t.status : "completed";
      return `<details data-step="${i}"><summary><i class="node ${esc(mode)}">${icon(mode === "completed" ? "check" : ongoing(t) ? "clock" : "close", 14)}</i>
    <strong>${g.name}</strong><small>${duration(end - g.list[0].at)}</small>${icon("more", 14)}</summary>
    ${g.list.map((e) => `<div class="step">${clock(e.at)} · ${esc(e.tools.join(", ") || stages[e.stage] || e.stage)}</div>`).join("")}</details>`;
    })
    .join(
      "",
    )}<div class="end"><i class="node ${esc(t.status)}">${icon(t.status === "completed" ? "check" : ongoing(t) ? "clock" : "close", 14)}</i>
    ${t.status === "completed" ? (t.review.commit ? "候选提交已生成" : "任务已完成") : statusMap[t.status]}<small>${esc(t.review.commit?.slice(0, 7))}</small></div></div></section>`;
}
function splitPatch(s) {
  return (s || "")
    .split(/^diff --git /m)
    .filter(Boolean)
    .map((part) => {
      const [path, ...lines] = part.trimEnd().split("\n");
      const start = lines.findIndex((l) => l.startsWith("@@"));
      return { name: path.split(" b/").pop(), lines: start < 0 ? [] : lines.slice(start) };
    });
}
function patchView(t, mini = false) {
  const files = splitPatch(t.patch);
  if (!files.length) return empty("尚未生成代码差异");
  const stat = (lines, sign) => lines.filter((l) => l[0] === sign).length;
  const all = files.flatMap((f) => f.lines);
  const counts = `<strong class="add">+${stat(all, "+")}</strong><strong class="remove">−${stat(all, "-")}</strong>`;
  const btns = mini
    ? btn("tab:patch", "", "查看全部 " + icon("right", 14), "link")
    : btn("download", "down", "下载补丁", "link");
  const render = ({ name, lines }) => {
    let old = 0,
      cur = 0;
    const code = lines.map((l) => {
      const h = l.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)/);
      if (h) {
        old = +h[1];
        cur = +h[2];
        return mini ? "" : `<div class="chunk">${esc(l)}</div>`;
      }
      const flag = l[0],
        n1 = flag === "+" ? "" : old++,
        n2 = flag === "-" ? "" : cur++;
      if (mini && !l.trim()) return "";
      return `<div class="loc ${flag === "+" ? "green" : flag === "-" ? "red" : ""}"><i>${n1}</i><i>${n2}</i><b>${esc(flag)}</b>${esc(l.slice(1))}</div>`;
    });
    return `<details open class="diff"><summary>${icon("more", 15)}${icon("code", 16)}<strong>${esc(name)}</strong></summary>
      <div class="scroll"><div class="source">${(mini ? code.filter(Boolean).slice(0, 9) : code).join("")}</div></div></details>`;
  };
  return `<section class="panel patch">${title("diff", "代码变更" + `<span class="stats">${counts}</span>`, btns)}
    ${(mini ? files.slice(0, 1) : files).map(render).join("")}</section>`;
}
function evidence(t, mini = false) {
  if (!t.evidence.length) return empty("尚未生成检索证据");
  return `<section class="panel">${title("layers", "检索证据", mini ? btn("tab:evidence", "", "查看全部", "link") : "")}
    ${
      t.plan.mappings?.length && !mini
        ? t.plan.mappings
            .map(
              (
                m,
              ) => `<div class="mapping"><strong>资料与代码的关联</strong><p>${esc(m.rationale)}</p>${m.method?.quote ? `<blockquote>${esc(m.method.quote)}</blockquote>` : ""}
    ${[m.document_id, m.code_id]
      .map((id) => {
        const c = t.evidence.find((c) => c.id === id);
        return c ? btn("jump:" + id, "", esc(c.symbol || c.source), "tag") : "";
      })
      .join(" → ")}</div>`,
            )
            .join("")
        : ""
    }
    ${(mini ? t.evidence.slice(0, 3) : t.evidence).map((c, i) => chunk(c, i === 0 && !mini)).join("")}</section>`;
}
function chunk(c, open) {
  return `<details class="evidence" id="chunk-${esc(c.id)}" ${open ? "open" : ""}><summary>${icon(c.kind === "code" ? "code" : "doc")}
    <div><b>${esc(c.symbol || c.source)}</b><small>${esc((c.symbol ? c.source + " · " : "") + c.location)} · ${esc(c.version)}</small></div>${icon("more", 16)}</summary>
    <div class="row between"><code>${esc(c.id)}</code>${btn("copy:" + c.id, "copy", "复制片段", "link")}</div>
    <pre class="${c.kind === "code" ? "snippet" : ""}">${esc(c.text)}</pre></details>`;
}
const caseName = (s) =>
  ({ coverage_discrimination: "重复词干扰", empty_and_tie_contracts: "空查询与并列排序" })[s] || s;
function testView(t) {
  const r = t.review,
    cases = r.verification?.cases || [];
  const flag = (b) =>
    b === true
      ? '<span class="badge completed">通过</span>'
      : b === false
        ? '<span class="badge failed">未通过</span>'
        : "—";
  const counts = (o) => (o ? esc(o.passed) + " / " + esc(o.total) : "—");
  return `<div class="stack"><section class="panel">${title("lab", "测试与行为验收")}
   <div class="scroll"><table><thead><tr><th>检查项目</th><th>基线</th><th>候选版本</th></tr></thead><tbody>
    <tr><td>检查命令通过数</td><td>${counts(r.baseline_checks)}</td><td>${counts(r.candidate_checks)}</td></tr>
    ${cases.map((c) => `<tr><td>${esc(caseName(c.id))}</td><td>${flag(c.baseline_passed)}</td><td>${flag(c.candidate_passed)}</td></tr>`).join("")}</tbody></table></div>
    <p class="sub">${cases.length ? "结果只覆盖项目预设的验收用例。" : "本次尚无独立行为验收记录。"}</p>
    ${t.checks
      .filter(Boolean)
      .map((c) => `<pre class="snippet">${esc(c)}</pre>`)
      .join("")}</section>
    ${t.experiment.before ? metrics(t.experiment) : ""}</div>`;
}
function events(t) {
  return `<section class="panel">${title("list", "任务事件", `<small>${t.events.length} 条记录</small>`)}
    <div class="scroll"><table><thead><tr><th>时间</th><th>阶段</th><th>事件或工具</th></tr></thead><tbody>
    ${t.events.map((e) => `<tr><td>${clock(e.at)}</td><td>${esc(stages[e.stage] || e.stage)}</td><td><code>${esc(e.tools.join(", ") || e.stage)}</code></td></tr>`).join("")}</tbody></table></div></section>`;
}
function historyView() {
  const rows = state.tasks.filter(
    (t) =>
      (historyFilter === "all" || historyFilter === t.source) &&
      [t.title, t.id, t.project].join(" ").toLowerCase().includes(query.toLowerCase()),
  );
  return `<section class="panel" id="list">${rows.map((t) => btn("task:" + t.id, "", `<div><b>${esc(t.title)}</b><small>${stamp(t.created)} · ${esc(projectName(t.project))} · ${esc(sourceMap[t.source] || "其他")} · ${esc(names[t.kind])}</small></div>${badge(t)}${icon("right", 16)}`, "taskRow")).join("") || empty("没有匹配的任务")}</section>`;
}
function projectPicker() {
  return `<select name="project" aria-label="项目" required>${state.projects.map((id) => `<option value="${esc(id)}" ${id === project ? "selected" : ""}>${esc(state.demo ? "演示仓库 · " + id.slice(-8) : id)}</option>`).join("")}</select>`;
}
function collection() {
  const h = ["history", "feishu"].includes(page),
    docs = page === "document";
  const filters =
    page === "feishu"
      ? ""
      : h
        ? `<select name="filter" aria-label="来源">${[["all", "全部来源"], ...Object.entries(sourceMap)].map(([k, v]) => `<option value="${k}" ${k === historyFilter ? "selected" : ""}>${v}</option>`).join("")}</select>`
        : projectPicker();
  const place = h ? "搜索任务标题、ID 或项目" : docs ? "输入关键词检索资料" : "搜索文件、函数或类名";
  return `<div class="heading"><h1>${pages[page]}</h1>${h ? btn("new", "plus", "新建任务", "primary") : docs ? btn("ingest", "upload", "上传资料", "primary") : btn("maintain", "replay", "刷新索引", "primary")}</div>
    <form id="search"><div class="searchBox">${icon("search")}<input name="q" aria-label="搜索" placeholder="${place}" value="${esc(query)}" maxlength="240"></div>${filters}<button>查询</button></form>
    ${
      h
        ? historyView()
        : library
          ? `<section class="panel">${title(docs ? "book" : "code", docs ? "文档片段" : "源码片段", `<small>${query ? "前 " + library.total : "共 " + library.total} 个结果</small>`)}
    ${library.items.map((c, i) => chunk(c, i === 0)).join("") || empty("暂无片段，请切换项目、调整查询或更新索引")}
    <div class="row">${offset ? btn("prev", "", "上一页") : ""}${!query && offset + 40 < library.total ? btn("next", "", "下一页") : ""}</div></section>`
          : empty("尚未注册项目，请查看使用指南")
    }</div>`;
}
function render() {
  sidebar();
  $("#main").innerHTML = page === "home" ? taskView(current) : collection();
}
async function refresh(quiet = false) {
  const seq = ++version;
  const data = await api("state");
  if (seq !== version) return;
  state = data;
  if (!state.projects.includes(project)) project = state.projects[0] || "";
  if (!taskId) taskId = state.tasks[0]?.id || "";
  if (page === "home") {
    const next = taskId ? await api("task/" + taskId) : null;
    if (seq !== version) return;
    current = next;
    if (current) project = current.project;
  } else if (!["history", "feishu"].includes(page)) {
    const items = project
      ? await api("library?" + new URLSearchParams({ project, kind: page, q: query, offset }))
      : null;
    if (seq !== version) return;
    library = items;
  }
  const opened = quiet ? [...document.querySelectorAll("[data-step][open]")].map((n) => n.dataset.step) : [];
  render();
  for (const i of opened) {
    const el = $('[data-step="' + i + '"]');
    if (el) el.open = true;
  }
}
function go(next, id) {
  page = next;
  query = "";
  offset = 0;
  tab = "overview";
  historyFilter = next === "feishu" ? "feishu" : "all";
  if (id) taskId = id;
  document.body.classList.remove("open");
  window.scrollTo(0, 0);
  return refresh();
}
function modal(label, body) {
  const d = $("#dialog");
  d.innerHTML = `<div class="sectionHead"><h2 id="dialog-title">${label}</h2>${btn("close", "close", "", "quiet", "关闭")}</div>${body}`;
  if (!d.open) d.showModal();
}
function createTask(kind) {
  if (!state.projects.length) return help();
  const demo = state.demo;
  const types = demo ? ["sample", "ingest", "maintain"] : ["learn", "ask", "improve", "ingest", "maintain"];
  const options = types.map((k) => `<option value="${k}">${names[k] || "离线改码示例"}</option>`).join("");
  modal(
    "新建任务",
    `<form id="create"><label>任务类型<select name="kind">${options}</select></label><div id="fields"></div>
  <div class="error" id="formerror" hidden></div><div class="row actions">${btn("close", "", "取消")}<button class="primary">${icon("play")}开始执行</button></div></form>`,
  );
  if (kind) $("#create select").value = kind;
  updateForm();
}
function updateForm() {
  const kind = $("#create select").value;
  const withGoal = ["ask", "learn", "improve"].includes(kind);
  const inactive = withGoal && !state.chat;
  $("#fields").innerHTML =
    kind === "sample"
      ? `<div class="note">用内置文档、合成查询和脚本模型运行检索优化案例。将创建新的 Git 示例仓库，实际修改代码并执行测试，无需模型密钥。</div>`
      : `<label>项目仓库${projectPicker()}</label>
    ${withGoal ? `<label>${kind === "improve" ? "修改目标" : "你的问题"}<textarea name="goal" rows="4" maxlength="4000" placeholder="描述需要解决的问题…" required></textarea></label>` : ""}
    ${
      kind === "maintain"
        ? '<p class="note">对当前仓库重新建立代码索引，并分析受影响的依赖关系。</p>'
        : `<label>资料${kind === "ingest" ? "" : "（选填）"}<input type="file" name="file" accept=".pdf,.md,.txt,.json${state.vision ? ",.png,.jpg,.jpeg,.webp" : ""}" ${kind === "ingest" ? "required" : ""}><small>PDF、Markdown、TXT、结构化 JSON ${state.vision ? "及图片" : ""} · 最大 25 MB</small></label>`
    }
    ${inactive ? '<p class="error">尚未配置对话模型。请配置 LF_CHAT_* 后重启个人工作台。</p>' : ""}
    ${!state.demo ? '<div class="note">资料与代码可能发送至本机配置的模型服务。请只处理已获授权的内容。</div>' : ""}
    ${kind === "improve" ? `<label class="consent"><input type="checkbox" name="confirm" value="yes" required>允许在隔离工作区中修改代码并执行该仓库的检查命令（${esc(state.execution)}）。</label>` : ""}`;
  $("#create button.primary").disabled = inactive;
}
function help() {
  modal(
    "使用指南",
    `<div class="guide"><h3>01　打开一次任务</h3><p>${state.demo ? "点击「重新运行」，观察从解析资料到验收候选代码的完整过程。演示使用脚本模型和 4 条合成查询，只在独立示例仓库中运行。" : "通过「新建任务」向已注册仓库上传资料、提问或提出修改目标。可在任务历史中筛选飞书消息。"}</p>
    <h3>02　从证据追溯到代码</h3><p>在「检索证据」中选择资料或函数，核对引句与源码。切换到「代码变更」查看逐行差异或下载补丁。</p>
    <h3>03　确认改动是否有效</h3><p>「测试报告」对比基线与候选结果。展开轨迹可查看工具调用，点击「导出报告」保留本次记录。</p>
    <div class="note">${state.demo ? "要打开真实飞书记录，请在项目目录运行 learnforge-web --personal --open。演示时请勿上传私密文件。" : "只显示本机工作区，飞书和 CLI 任务可查看，取消操作请回原渠道。注册仓库请使用 learnforge project-add。"}</div></div>`,
  );
}
function settings() {
  modal(
    "运行环境",
    `<div class="guide">${[
      ["当前模式", state.demo ? "离线演示 · 独立数据" : "个人工作区 · 本地数据"],
      ["模型", state.demo ? "脚本模型" : state.chat ? "已配置" : "未配置"],
      ["文档解析", state.parser],
      ["向量检索", state.dense ? "已配置" : "未启用"],
      ["检查环境", state.execution],
      ["项目数", state.projects.length],
    ]
      .map((a) => `<p class="row between"><span>${a[0]}</span><b>${esc(a[1])}</b></p>`)
      .join("")}
    <div class="note">${state.demo ? "使用合成资料与确定性脚本。代码变更、测试和评测均在本地真实执行。" : "个人工作区展示该数据库中的所有项目和任务。请勿分享会话链接。"}</div></div>`,
  );
}
async function run() {
  if (replaying || state.replaying) return toast("演示正在运行，请稍候");
  replaying = true;
  try {
    toast("正在创建独立演示仓库…");
    const data = await api("replay", "");
    await go("home", data.id);
  } finally {
    replaying = false;
  }
}
function download(name, value) {
  const url = URL.createObjectURL(new Blob([value], { type: "text/plain;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
function report(t) {
  const rows = [
    "# " + t.title,
    "",
    "任务 " + t.id + " · " + statusMap[t.status],
    stamp(t.created),
    t.plan.summary || t.summary,
    t.error,
  ];
  if (t.experiment.before) {
    const { before, after } = t.experiment;
    rows.push(
      "## 离线演示",
      "脚本模型，" + before.cases + " 条合成查询。结果仅适用于当前样例。",
      "Recall@1 " + before.recall_at_1 + " → " + after.recall_at_1,
      "MRR " + before.mrr + " → " + after.mrr,
    );
  }
  if (t.review.commit) rows.push("## 候选提交", t.review.base + " → " + t.review.commit, ...t.review.files);
  if (t.review.verification?.cases?.length)
    rows.push(
      "## 行为验收",
      ...t.review.verification.cases.map(
        (c) =>
          caseName(c.id) +
          " " +
          (c.baseline_passed ? "通过" : "失败") +
          " → " +
          (c.candidate_passed ? "通过" : "失败"),
      ),
    );
  if (t.evidence.length)
    rows.push("## 证据", ...t.evidence.map((e) => "- " + e.source + " · " + e.location + " · " + e.id));
  rows.push(
    "## 执行轨迹",
    ...t.events.map(
      (e) => "- " + clock(e.at) + " " + (stages[e.stage] || e.stage) + " " + e.tools.join(", "),
    ),
  );
  download("LearnForge-" + t.id + ".md", rows.filter(Boolean).join("\n\n"));
}
async function action(raw) {
  const [cmd, arg] = raw.split(":");
  if (cmd === "lab") return lab();
  if (cmd === "cite") {
    tab = "evidence";
    render();
    return action("jump:" + arg);
  }
  if (cmd === "nav") return go(arg);
  if (cmd === "task") return go("home", arg);
  if (cmd === "tab") {
    tab = arg;
    render();
    document.querySelector(".tabs .chosen")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    window.scrollTo(0, 0);
    return;
  }
  if (cmd === "new" || cmd === "ingest" || cmd === "maintain") return createTask(cmd === "new" ? null : cmd);
  if (cmd === "menu") {
    document.body.classList.toggle(matchMedia("(max-width: 820px)").matches ? "open" : "narrow");
    return;
  }
  if (cmd === "close") return $("#dialog").close();
  if (cmd === "settings") return settings();
  if (cmd === "guide") return help();
  if (cmd === "run") return run();
  if (cmd === "download") return download(current.id + ".diff", current.patch);
  if (cmd === "export") return report(current);
  if (cmd === "focus")
    return document.fullscreenElement
      ? document.exitFullscreen()
      : document.documentElement.requestFullscreen();
  if (cmd === "refresh") {
    await refresh(true);
    toast("已更新");
    return;
  }
  if (cmd === "jump") {
    const el = document.getElementById("chunk-" + arg);
    if (el) {
      el.open = true;
      el.scrollIntoView({ block: "center" });
    }
    return;
  }
  if (cmd === "copy") {
    await navigator.clipboard.writeText(
      document.getElementById("chunk-" + arg).querySelector("pre").textContent,
    );
    toast("已复制");
    return;
  }
  if (cmd === "prev" || cmd === "next") {
    offset += cmd === "next" ? 40 : -40;
    window.scrollTo(0, 0);
    return refresh();
  }
  if (cmd === "cancel" && confirm("确认取消当前任务？")) {
    await api("task/" + current.id + "/cancel", "");
    await refresh();
  }
}
document.addEventListener("click", (e) => {
  const target = e.target.closest("[data-act]");
  if (target) action(target.dataset.act).catch((e) => toast(e.message));
});
document.addEventListener("change", (e) => {
  if (e.target.matches("#create select[name=kind]")) updateForm();
  if (e.target.matches("#search select")) $("#search").requestSubmit();
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target,
    data = new FormData(form);
  if (form.id === "search") {
    offset = 0;
    query = data.get("q").trim();
    project = data.get("project") || project;
    historyFilter = page === "feishu" ? "feishu" : data.get("filter") || "all";
    try {
      await refresh();
    } catch (err) {
      toast(err.message);
    }
    return;
  }
  if (form.id !== "create") return;
  if (data.get("kind") === "sample") {
    $("#dialog").close();
    return run().catch((err) => toast(err.message));
  }
  if (!data.get("file")?.name) data.delete("file");
  if (data.get("file")?.size > 25 * 1024 * 1024) {
    $("#formerror").hidden = false;
    $("#formerror").textContent = "文件超过 25 MB";
    return;
  }
  form.querySelector(".primary").disabled = true;
  try {
    const res = await api("tasks", data);
    $("#dialog").close();
    await go("home", res.id);
  } catch (err) {
    if ($("#formerror")) {
      $("#formerror").hidden = false;
      $("#formerror").textContent = err.message;
    } else toast(err.message);
  } finally {
    form.querySelector(".primary").disabled = false;
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.body.classList.remove("open");
});
setInterval(async () => {
  if (document.hidden || $("#dialog").open || pollBusy) return;
  pollBusy = true;
  try {
    if (page === "home" && (ongoing(current) || state.replaying)) await refresh(true);
    else if (
      ["history", "feishu"].includes(page) &&
      !["INPUT", "SELECT"].includes(document.activeElement?.tagName) &&
      !getSelection().toString()
    ) {
      const seq = version;
      const res = await api("state");
      if (seq === version && JSON.stringify(res.tasks) !== JSON.stringify(state.tasks)) {
        state = res;
        render();
      }
    }
  } catch (err) {
    toast("连接已中断，请检查本机服务");
  } finally {
    pollBusy = false;
  }
}, 1600);
refresh().catch((e) => ($("#main").innerHTML = empty(e.message, btn("refresh", "replay", "重试"))));

function answer(text, t) {
  if (!text) return "本次任务没有生成结果。";
  return esc(text)
    .replace(/^#{1,4} (.+)$/gm, "<strong>$1</strong>")
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\x60([^\x60\n]+)\x60/g, "<code>$1</code>")
    .replace(/\[([0-9a-f]{24})\]/g, (match, id) => {
      const pos = t.evidence.findIndex((c) => c.id === id);
      return pos < 0 ? match : btn("cite:" + id, "", "[" + (pos + 1) + "]", "ref", t.evidence[pos].source);
    });
}
function lab() {
  modal(
    "检索评分实验",
    `<p class="sub">输入英文查询与两个候选片段，比较两种打分规则。此处仅在浏览器计算，不改变任务评测结果。</p>
    <div id="lab"><label>查询词<input maxlength="120" name="query" value="graph retrieval"></label>
    <label>片段 A<input maxlength="600" name="a" value="graph retrieval combines entities"></label>
    <label>片段 B<input maxlength="600" name="b" value="graph graph graph graph"></label></div>
    <div id="comparison" aria-live="polite"></div>`,
  );
  const draw = () => {
    const words = (name) =>
      $("#lab [name=" + name + "]")
        .value.toLowerCase()
        .trim()
        .split(/\s+/)
        .filter(Boolean);
    const q = words("query"),
      unique = [...new Set(q)];
    const scores = ["a", "b"].map((f) => {
      const d = words(f);
      return [
        q.reduce((n, w) => n + d.filter((x) => x === w).length, 0),
        unique.length ? unique.filter((x) => d.includes(x)).length / unique.length : 0,
      ];
    });
    $("#comparison").innerHTML =
      `<table><thead><tr><th>评分规则</th><th>片段 A</th><th>片段 B</th><th>结果</th></tr></thead><tbody>
    ${["词频累加", "查询词覆盖率"]
      .map((rule, i) => {
        const [a, b] = scores.map((s) => s[i]);
        const show = (n) => (i ? Math.round(n * 100) + "%" : n);
        return `<tr><td>${rule}</td><td>${show(a)}</td><td>${show(b)}</td><td><b>${a === b ? "并列" : a > b ? "A 优先" : "B 优先"}</b></td></tr>`;
      })
      .join(
        "",
      )}</tbody></table><p class="note">覆盖率 = 命中的不同查询词数 ÷ 不同查询词总数。重复出现的单词只计一次，空查询得 0 分。</p>`;
  };
  $("#lab").oninput = draw;
  draw();
}
