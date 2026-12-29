const $ = id => document.getElementById(id);
const labels = {model:"模型输出",tool:"工具调用",result:"执行结果",error:"异常反馈"};
let stream;
function state(message, failed=false) {
  $("state").textContent = message;
  $("state").className = failed ? "failed" : "";
}
function log(kind,value) {
  const box = $("log");
  const follow = box.scrollHeight - box.clientHeight - box.scrollTop < 60;
  let row = box.lastElementChild;
  if (kind !== "model" || row?.className !== "model") {
    row = document.createElement("div");
    row.className = kind;
    const label = document.createElement("span");
    label.textContent = labels[kind];
    row.append(label,document.createElement("pre"));
    box.append(row);
  }
  row.lastChild.append(typeof value === "string" ? value : JSON.stringify(value,null,2));
  if (follow) box.scrollTop = box.scrollHeight;
}
function progress({steps,active,attempt}) {
  $("steps").replaceChildren();
  steps.forEach((s,i)=>{
    const item = document.createElement("li");
    item.textContent = (!active.length || i < active[0] ? "✓ " : "") + s;
    if (active.includes(i)) item.className="active";
    $("steps").append(item);
  });
  state(attempt ? "第 " + attempt + " 次尝试" : "正在处理…");
}
async function render(key,data) {
  const base = "/api/jobs/" + key + "/files/";
  $("summary").textContent = data.summary;
  $("chart").src = base+"chart.png";
  $("audit").textContent = JSON.stringify(data.audit,null,2);
  $("caption").textContent = "结果表 · 共 "+data.rows+" 行，预览前 "+data.preview.length+" 行";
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
    a.textContent = name==="reproduce.zip" ? "下载复现包 ↓" : name;
    $("links").append(a);
  }
  $("output").hidden = false;
  $("code").textContent = "读取中…";
  try {
    const response = await fetch(base+"analysis.py");
    if (!response.ok) throw Error();
    const source = await response.text();
    if (location.hash === "#"+key) $("code").textContent = source;
  } catch { $("code").textContent = "源码预览失败，请下载文件"; }
}
function watch(key) {
  stream?.close();
  $("run").disabled=true;
  $("output").hidden=true;
  $("steps").replaceChildren();
  $("log").replaceChildren();
  state("连接任务…");
  const es = stream = new EventSource("/api/jobs/"+key+"/events");
  es.onmessage = e => {
    const {kind,value} = JSON.parse(e.data);
    if (kind === "progress") progress(value);
    else if (kind === "status") state(value);
    else if (kind === "done" || kind === "failed") {
      es.close();
      $("run").disabled=false;
      if (kind==="done") {state("复验通过，已交付"); render(key,value);}
      else {state(value,true); log("error",value);}
    } else if (labels[kind]) log(kind,value);
  };
  es.onerror = () => {
    if (es.readyState === EventSource.CLOSED) {
      state("任务不存在或连接已关闭",true);
      $("run").disabled=false;
    } else state("连接中断，正在恢复…");
  };
}
$("job").onsubmit = async e => {
  e.preventDefault();
  $("run").disabled=true;
  state("正在上传…");
  try {
    const response = await fetch("/api/jobs",{method:"POST",body:new FormData(e.target)});
    const result = await response.json();
    if (!response.ok) throw Error(result.detail || "提交失败");
    history.replaceState(null,"","#"+result.id);
    watch(result.id);
  } catch (err) {state(err.message,true); $("run").disabled=false;}
};
if (/^#[a-f0-9]{32}$/.test(location.hash)) watch(location.hash.slice(1));
