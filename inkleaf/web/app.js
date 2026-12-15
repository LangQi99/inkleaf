const $=id=>document.getElementById(id);
const editor=$("editor"), text=$("text"), statusLine=$("status");
const notebook=document.body.hasAttribute("data-notebook");
if(notebook){
  $("em").value=43;
  $("formulas").hidden=false;
  $("formulas").onclick=async()=>{
    try{
      const res=await fetch("/formulas");
      if(!res.ok)throw new Error();
      text.value=(await res.json()).text;
      dirty();
    }catch{
      statusLine.textContent="公式示例加载失败，请检查本机服务。";
    }
  };
  $("pen").closest(".row").hidden=true;
  document.querySelector(".subtitle").textContent="原笔迹试写";
  document.title="墨页 · 原笔迹试写";
  $("json").download="字形来源.json";
  $("json").textContent="来源";
}
let result=null, seed=42, page=0, samples={}, busy=false, urls=[];
function refresh() {
  for (const id of ["mistake","position","roughness"]) $(id+"-value").textContent=$(id).value+"%";
  $("count").textContent=Array.from(text.value).length+" / 2000";
  $("font-value").textContent=$("em").value;
  $("pen-value").textContent=(Number($("pen").value)/100).toFixed(2);
}
function dirty() {
  refresh();
  if (result) {
    statusLine.className="";
    statusLine.textContent="已修改，生成后更新预览";
    $("exports").hidden=true;
  }
}
function link(content,type) {
  const url=URL.createObjectURL(new Blob([content],{type}));
  urls.push(url);return url;
}
const bytes=str=>Uint8Array.from(atob(str),c=>c.charCodeAt(0));
function show(index) {
  page=index;
  $("page").hidden=false;
  $("page").src=result.pages[index];
  $("png").href=result.pages[index];
  $("png").download="墨页-"+(index+1)+".png";
  $("pagecount").textContent=result.pages.length+" 页";
  $("which").textContent=(index+1)+" / "+result.pages.length;
  $("pager").hidden=result.pages.length===1;
  $("prev").disabled=!index;
  $("next").disabled=index===result.pages.length-1;
}
async function write(initial=false) {
  if(busy) return;
  busy=true;
  const options={seed,em:+$("em").value,pen:+$("pen").value/100,ink:editor.elements.ink.value,
    paper:editor.elements.paper.value,size:editor.elements.size.value,heading:$("heading").checked,
    mistake:+$("mistake").value,position:+$("position").value,roughness:+$("roughness").value,background:editor.elements.background.value,dpi:+editor.elements.dpi.value};
  if (!initial && Math.max(options.mistake,options.position,options.roughness)>=30 && !window.confirm("手写效果达到 30% 或以上，继续生成？")) { busy=false; return; }
  const body=JSON.stringify({text:text.value,options});
  $("exports").hidden=true;
  $("paper").classList.add("busy");
  $("shuffle").disabled=true;
  editor.querySelectorAll("input,button,textarea").forEach(node=>node.disabled=true);
  $("submit").querySelector("span").textContent="正在书写…";
  statusLine.textContent="";statusLine.className="";
  try {
    const res=await fetch("/write",{method:"POST",headers:{"Content-Type":"application/json"},body});
    const data=await res.json();
    if(!res.ok) throw new Error(data.error);
    urls.forEach(url=>URL.revokeObjectURL(url)); urls=[];
    result={pages:data.png.map(s=>link(bytes(s),"image/png"))};
    $("pdf").href=link(bytes(data.pdf),"application/pdf");
    $("json").href=link(JSON.stringify(data.meta),"application/json");
    $("exports").hidden=false;
    $("workspace").classList.remove("zoomed");
    show(0);
    if(notebook)showSources(data.meta);
    if(!initial&&window.innerWidth<760) document.querySelector(".desk").scrollIntoView({behavior:"smooth"});
  } catch(err) {
    statusLine.className="error";
    statusLine.textContent=err.message;
  } finally {
    $("paper").classList.remove("busy");
    editor.querySelectorAll("input,button,textarea").forEach(node=>node.disabled=false);
    $("submit").querySelector("span").textContent="生成手写页";
    $("shuffle").disabled=!result;busy=false;
  }
}
editor.addEventListener("submit",e=>{e.preventDefault();write()});
editor.addEventListener("input",dirty);
$("prev").onclick=()=>show(page-1);
$("next").onclick=()=>show(page+1);
$("page").onclick=()=>$("workspace").classList.toggle("zoomed");
$("shuffle").onclick=()=>{seed=crypto.getRandomValues(new Uint32Array(1))[0];write()};
for (const key of ["bands","crystal"]) {
  $(key).onclick=()=>{text.value=samples[key];dirty()};
}
const importInput=$("file");
function fileData(file){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(String(reader.result).replace(/^data:[^,]*,/,""));
    reader.onerror=()=>reject(reader.error||new Error("读取文件失败"));
    reader.readAsDataURL(file);
  });
}
if(importInput){
  $("import-button").onclick=()=>importInput.click();
  importInput.onchange=async()=>{
    const file=importInput.files[0], original=text.value;
    importInput.value="";
    if(!file)return;
    if(file.size>20*1024*1024){
      statusLine.className="error";statusLine.textContent="文件超过 20 MB。";return;
    }
    statusLine.className="";statusLine.textContent="正在读取 "+file.name+"…";
    try{
      const data=await fileData(file);
      const res=await fetch("/import",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({name:file.name,data})});
      const reply=await res.json();
      if(!res.ok)throw new Error(reply.error);
      if(text.value!==original && !window.confirm("读取期间正文已改动。用导入内容替换当前正文？"))return;
      text.value=reply.text;dirty();
      statusLine.textContent="已完整导入 "+file.name+ (Array.from(reply.text).length>2000?"，请分段生成。":"。");
    }catch(err){
      statusLine.className="error";statusLine.textContent=err.message;
    }
  };
}
fetch("/samples").then(r=>r.json()).then(data=>{
  samples=data;text.value=notebook?samples.bands:samples.crystal;refresh();write(true);
}).catch(()=>{statusLine.textContent="示例加载失败，请检查本机服务。"});

function showSources({hanzi, missing, missing_notation="", notation={}, formulas=0}){
  missing+=missing_notation;
  const capture=document.querySelector(".capture-link");
  const chars=Array.from(missing);
  capture.href="/capture"+(chars.length?"#"+encodeURIComponent(missing):"");
  capture.firstChild.textContent=chars.length?"补写 "+chars.length+" 字 ":"采集笔迹 ";
  const stats=[];
  const direct=(hanzi.pdf||0)+(hanzi.pen||0);
  const generated=(hanzi.sdt||0)+(hanzi.guided||0)+(hanzi.structure||0);
  if(direct)stats.push(direct+" 个原字");
  if(hanzi.trace)stats.push(hanzi.trace+" 个描线字");
  if(hanzi.component)stats.push(hanzi.component+" 个部件组合");
  if(generated)stats.push(generated+" 个模型补字");
  const handwritten=(notation.math_pdf||0)+(notation.math_pen||0);
  if(handwritten)stats.push(handwritten+" 个原笔迹符号");
  if(notation.math_model)stats.push(notation.math_model+" 个模型补写符号");
  if(notation.math_template)stats.push(notation.math_template+" 个通用符号");
  if(formulas)stats.push(formulas+" 个公式");
  statusLine.textContent=stats.join(" · ");
  if(missing)statusLine.textContent+="（"+chars.slice(0,8).join("")+(chars.length>8?"…":"")+"）";
}
if(notebook&&window.BroadcastChannel){
  const updated=new BroadcastChannel("inkleaf-notebook");
  updated.onmessage=()=>{if(!busy)write()};
}
