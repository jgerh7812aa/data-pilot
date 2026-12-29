const $ = id => document.getElementById(id);
const tabs = [...document.querySelectorAll("nav button")];
const labels = {model:"模型文本",tool:"工具调用",result:"执行结果",error:"异常反馈"};
let selected, stream;
let currentPane = "activity", outcome = "running";
function pane(id) {
  currentPane = id;
  const empty = id !== "activity" && outcome !== "done";
  for (const tab of tabs) {
    const active = tab.dataset.pane === id;
    tab.classList.toggle("selected",active);
    tab.setAttribute("aria-pressed", String(active));
    $(tab.dataset.pane).hidden = !active || empty;
  }
  $("pending").hidden = !empty;
  if (empty) {
    const report = id === "report";
    const failed = outcome === "failed";
    $("pendingTitle").textContent = failed
      ? (report ? "暂无可查看的报告" : "暂无可下载的文件")
      : (report ? "等待分析报告" : "等待交付文件");
    $("pendingMessage").textContent = failed
      ? "本次任务未能交付结果。请查看执行记录，排查异常后重新提交。"
      : (report ? "复验通过后，这里会显示分析结论、图表和结果表。" : "复验通过后，这里可以预览源码、下载文件和复现包。");
  }
}
$("showActivity").onclick = () => pane("activity");
tabs.forEach(tab => tab.onclick = () => pane(tab.dataset.pane));
$("new").onclick = () => {
  stream?.close();
  history.replaceState(null,"","/");
  location.reload();
};
$("question").oninput = () => $("count").textContent = $("question").value.length+" / 3000";
function choose(file) {
  if (!file) return;
  selected = file;
  $("filename").textContent = file.name;
  $("size").textContent = (file.size/1024).toFixed(1)+" KiB · 点击更换";
  $("warning").textContent = "";
}
$("file").onchange = e => choose(e.target.files[0]);
$("drop").ondragover = e => {e.preventDefault(); $("drop").classList.add("drag");};
$("drop").ondragleave = () => $("drop").classList.remove("drag");
$("drop").ondrop = e => {
  e.preventDefault();
  $("drop").classList.remove("drag");
  choose(e.dataTransfer.files[0]);
};
$("sample").onclick = $("try").onclick = async () => {
  try {
    const r = await fetch("/static/example.csv");
    if (!r.ok) throw Error();
    choose(new File([await r.blob()],"example.csv",{type:"text/csv"}));
    $("question").value = "按 region 汇总 revenue，按销售额降序展示，比较各地区的贡献并绘制柱状图。";
    $("question").oninput();
    $("question").focus();
  } catch { $("warning").textContent = "示例加载失败，请检查静态资源。"; }
};
$("filter").onchange = () => {
  for (const row of $("log").children)
    row.hidden = !!$("filter").value && row.className !== $("filter").value;
};
$("bottom").onclick = () => $("log").scrollTop = $("log").scrollHeight;
function log(kind,value) {
  const box = $("log");
  const follow = box.scrollHeight - box.clientHeight - box.scrollTop < 65;
  let row = box.lastElementChild;
  if (kind !== "model" || row?.className !== "model") {
    row = document.createElement("div");
    row.className = kind;
    row.hidden = !!$("filter").value && $("filter").value !== kind;
    const label = document.createElement("span");
    label.textContent = labels[kind] + (value?.name ? " · "+value.name : "") +
      (value?.exit_code != null ? " · exit "+value.exit_code : "");
    row.append(label,document.createElement("pre"));
    box.append(row);
  }
  const pre = row.lastChild;
  pre.append(typeof value === "string" ? value : value.output ?? JSON.stringify(value.args ?? value,null,2));
  if (follow) { pre.scrollTop = pre.scrollHeight; $("bottom").onclick(); }
}
function progress(tasks) {
  $("plan").hidden = false;
  $("todos").replaceChildren();
  const done = tasks.filter(t=>t.status==="completed").length;
  $("meter").max = tasks.length;
  $("meter").value = done;
  $("ratio").textContent = done+" / "+tasks.length;
  for (const task of tasks) {
    const item = document.createElement("li");
    item.className = task.status;
    item.textContent = task.content;
    $("todos").append(item);
  }
}
async function render(key,data) {
  const base = "/api/jobs/"+key+"/files/";
  $("summary").textContent = data.summary;
  $("chart").src = base+"chart.png";
  $("audit").textContent = JSON.stringify(data.audit,null,2);
  $("caption").textContent = "结果表 · "+data.rows+" 行，预览前 "+data.preview.length+" 行";
  $("table").replaceChildren();
  [data.columns,...data.preview].forEach((r,i)=>{
    const row = $("table").insertRow();
    for (const v of r) {
      const cell = document.createElement(i ? "td":"th");
      cell.textContent = v;
      row.append(cell);
    }
  });
  $("links").replaceChildren();
  for (const name of [...data.files].reverse()) {
    const a = document.createElement("a");
    a.href = base+name;
    a.textContent = name==="reproduce.zip" ? "下载完整复现包 · ZIP" : name;
    $("links").append(a);
  }
  outcome = "done";
  pane(currentPane === "files" ? "files" : "report");
  $("code").textContent = "正在读取源码…";
  try {
    const response = await fetch(base+"analysis.py");
    if (!response.ok) throw Error();
    const source = await response.text();
    if (location.hash === "#"+key) $("code").textContent = source;
  } catch { $("code").textContent = "请下载源码查看"; }
}
function watch(key) {
  stream?.close();
  $("run").disabled = true;
  $("welcome").hidden = $("plan").hidden = true;
  $("workspace").hidden = false;
  $("state").className = "";
  $("state").textContent = "正在连接任务…";
  $("badge").textContent = "执行中";
  $("title").textContent = "分析任务 · "+key.slice(0,8);
  $("log").replaceChildren();
  $("filter").value = "";
  outcome = "running";
  pane("activity");
  const es = stream = new EventSource("/api/jobs/"+key+"/events");
  function end(ok,text) {
    es.close();
    $("run").disabled=false;
    $("badge").textContent = ok ? "✓ 复验通过":"未交付";
    $("state").className = ok ? "":"failed";
    $("state").textContent = text;
    if (!ok) {
      outcome = "failed";
      log("error",text);
      pane(currentPane);
    }
  }
  es.onmessage = e => {
    const {kind,value} = JSON.parse(e.data);
    if (kind==="progress") progress(value);
    else if (kind==="status") $("state").textContent = value;
    else if (kind==="done") {end(true,value.question); render(key,value);}
    else if (kind==="failed") end(false,value);
    else if (labels[kind]) {
      if (kind==="tool") $("state").textContent = "正在调用 "+value.name;
      if (kind==="result") $("state").textContent = "正在分析工具结果…";
      log(kind,value);
    }
  };
  es.onerror = () => {
    if (es.readyState===EventSource.CLOSED) end(false,"任务不存在或连接已关闭");
    else $("state").textContent = "连接中断，正在恢复…";
  };
}
$("job").onsubmit = async e => {
  e.preventDefault();
  if (!selected || !/\.csv$/i.test(selected.name) || selected.size>4*1024*1024) {
    $("warning").textContent = "请选择不超过 4 MiB 的 CSV 文件";
    return;
  }
  $("run").disabled=true;
  $("warning").textContent="";
  try {
    const form = new FormData();
    form.set("file",selected);
    form.set("question",$("question").value);
    const response = await fetch("/api/jobs",{method:"POST",body:form});
    const result = await response.json();
    if (!response.ok) throw Error(result.detail || "提交失败");
    history.replaceState(null,"","#"+result.id);
    watch(result.id);
    $("workspace").scrollIntoView({behavior:"smooth",block:"nearest"});
  } catch (err) { $("warning").textContent=err.message; $("run").disabled=false; }
};
if (/^#[a-f0-9]{32}$/.test(location.hash)) watch(location.hash.slice(1));
