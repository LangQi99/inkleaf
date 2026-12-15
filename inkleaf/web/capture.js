const $=id=>document.getElementById(id), pad=$("pad"), ctx=pad.getContext("2d");
const prompts=["天光落在纸上","春风吹过山谷","我把今天写下","你好明天再见"];
const notebook=document.body.hasAttribute("data-notebook");
const changes=notebook&&window.BroadcastChannel?new BroadcastChannel("inkleaf-notebook"):null;
if(notebook){
  const wanted=Array.from(decodeURIComponent(location.hash.slice(1))).filter(c=>/^[一-鿿a-zA-Z0-9]$/u.test(c));
  prompts.length=0;
  for(let i=0;i<wanted.length;i+=5)prompts.push(wanted.slice(i,i+5).join(""));
  $("prompt").value=prompts[0]||"天光落在纸上";
  $("save-line").textContent="保存到本机字库";
  document.querySelector(".capture p").textContent="每格写一个汉字、数字或英文字母，核对预览后保存。笔迹只存到本机项目里。";
}
const lines=[];
let pen=null, strokes=[], owners=[];
const chars=()=>Array.from($("prompt").value.replace(/\s/g,""));
function pt(e,state) {
  const r=pad.getBoundingClientRect();
  return {x:(e.clientX-r.left)*pad.width/r.width,y:(e.clientY-r.top)*pad.height/r.height,
    t:e.timeStamp,pressure:e.pressure,tiltX:e.tiltX,tiltY:e.tiltY,state,device:e.pointerType};
}
function paint(c,stroke,highlight=false) {
  c.strokeStyle=highlight?"#cc654b":"#172522";c.lineCap="round";
  for(let i=1;i<stroke.length;i++){
    const a=stroke[i-1],b=stroke[i];
    c.lineWidth=3+7*(a.pressure||.4);
    c.beginPath();c.moveTo(a.x,a.y);c.lineTo(b.x,b.y);c.stroke();
  }
}
function draw(hover=-1) {
  ctx.clearRect(0,0,pad.width,pad.height);
  ctx.strokeStyle="#cbd6cd";ctx.lineWidth=1;
  const step=1200/chars().length;
  for(let i=1;i<chars().length;i++){
    ctx.beginPath();ctx.moveTo(i*step,0);ctx.lineTo(i*step,pad.height);ctx.stroke();
  }
  strokes.forEach((stroke,i)=>paint(ctx,stroke,i===hover));
}
function refresh() {
  draw();
  const letters=chars();
  $("prompt").disabled=!!strokes.length;
  $("labels").replaceChildren();$("thumbs").replaceChildren();$("assign").replaceChildren();
  for(const [i,ch] of letters.entries()){
    let label=document.createElement("span");label.textContent=ch;$("labels").append(label);
    const image=document.createElement("canvas");image.width=140;image.height=140;
    const c=image.getContext("2d"), w=1200/letters.length, zoom=134/Math.max(250,w);
    c.translate(70-(i+.5)*w*zoom,70-125*zoom);c.scale(zoom,zoom);
    strokes.forEach((s,k)=>{if(owners[k]===i) paint(c,s)});
    $("thumbs").append(image);
  }
  for(const [idx,owner] of owners.entries()){
    const el=document.createElement("label");el.textContent="第 "+(idx+1)+" 笔";
    const sel=document.createElement("select");
    letters.forEach((ch,i)=>sel.add(new Option((i+1)+" "+ch,i)));
    sel.value=owner;sel.onchange=()=>{owners[idx]=+sel.value;refresh()};
    el.onpointerenter=()=>draw(idx);el.onpointerleave=()=>draw();
    el.append(sel);$("assign").append(el);
  }
  $("undo").disabled=!strokes.length;
  $("download").disabled=!lines.length;
  $("total").textContent=lines.reduce((n,x)=>n+Array.from(x.text).length,0)+" 字";
}
pad.onpointerdown=e=>{
  if(pen||!chars().length||e.button!==0)return;
  pad.setPointerCapture(e.pointerId);
  pen={id:e.pointerId,data:[pt(e,"down")]};
};
pad.onpointermove=e=>{
  if(pen?.id!==e.pointerId)return;
  const entries=e.getCoalescedEvents?.() || [];
  for(const sample of entries.length?entries:[e]){
    const point=pt(sample,"move");
    paint(ctx,[pen.data.at(-1),point]);pen.data.push(point);
  }
};
pad.onpointerup=e=>{
  if(pen?.id!==e.pointerId)return;
  const s=pen.data;pen=null;s.push(pt(e,"up"));
  strokes.push(s);
  const x=s.reduce((n,p)=>n+p.x,0)/s.length;
  owners.push(Math.max(0,Math.min(chars().length-1,Math.floor(x*chars().length/1200))));
  refresh();
};
pad.onpointercancel=()=>{pen=null;draw()};
$("undo").onclick=()=>{owners.pop();strokes.pop();refresh()};
$("prompt").oninput=refresh;
$("save-line").onclick=async()=>{
  if(!chars().length || chars().some((_,i)=>!owners.includes(i))){
    $("message").textContent="还有格子没写，或需调整笔画归属。";return;
  }
  const row={text:chars().join(""),width:pad.width,height:pad.height,strokes,owners};
  if(notebook){
    $("save-line").disabled=true;
    try{
      const reply=await fetch("/add",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({version:1,lines:[row]})});
      const data=await reply.json();
      if(!reply.ok)throw new Error(data.error);
    }catch(e){$("message").textContent=e.message;return}
    finally{$("save-line").disabled=false}
  }
  lines.push(row);
  strokes=[];owners=[];
  if(notebook){
    $("message").textContent="已保存「"+row.text+"」，可以回到试写页查看。";
    $("prompt").value=prompts[lines.length]||"";
    changes?.postMessage("refresh");
    refresh();
    return;
  }
  $("message").textContent="本行已暂存。离开前请导出采集文件。";
  $("prompt").value=prompts[lines.length%prompts.length];refresh();
};
$("download").onclick=()=>{
  const url=URL.createObjectURL(new Blob([JSON.stringify({version:1,lines})],{type:"application/json"}));
  const link=document.createElement("a");link.href=url;link.download="capture.json";link.click();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
};
refresh();
