const PASS_GUEST="8888", PASS_OWNER="9999";
const K_ROLE="max_role_v1", K_API="max_api_v1", K_STK="max_stk_v1", K_CORE="max_core_v1";
const DEF_CORE="你是 MaX 的私人隨身助手。講話白話自然、禁止翻譯腔。投資回答遵守停損1R(-8%~-10%)與30天智慧單紀律。";
let srvStocks=[], latestCtx="";

window.addEventListener("DOMContentLoaded", ()=>{
  const r=localStorage.getItem(K_ROLE);
  if(r==="owner"||r==="guest") applyRole(r);
  const k=localStorage.getItem(K_API);
  if(k) document.getElementById("gemini-key-input").value=k;
  document.getElementById("core-memory-input").value=localStorage.getItem(K_CORE)||DEF_CORE;
  loadData();
});

function handleLogin(){
  const v=document.getElementById("pass-input").value.trim();
  if(v===PASS_OWNER){ localStorage.setItem(K_ROLE,"owner"); applyRole("owner"); }
  else if(v===PASS_GUEST){ localStorage.setItem(K_ROLE,"guest"); applyRole("guest"); }
  else document.getElementById("login-err").textContent="通行碼錯誤，請重新輸入";
}
function applyRole(r){
  document.getElementById("login-screen").style.display="none";
  document.querySelectorAll(".owner-only").forEach(el=>el.style.display=(r==="owner")?"flex":"none");
}
function handleLogout(){ localStorage.removeItem(K_ROLE); location.reload(); }
function switchTab(idx){
  document.querySelectorAll(".tab-btn").forEach((b,i)=>b.classList.toggle("active",i===idx));
  document.querySelectorAll(".page").forEach((p,i)=>p.classList.toggle("active",i===idx));
}
function getWatch(){
  try{ const raw=localStorage.getItem(K_STK); if(raw) return JSON.parse(raw); }catch(e){}
  return srvStocks.map(s=>({code:s.code,name:s.name}));
}
function saveWatch(list){ localStorage.setItem(K_STK,JSON.stringify(list.slice(0,10))); renderStocks(); }
function addCustomStock(){
  const cEl=document.getElementById("new-stock-code"), nEl=document.getElementById("new-stock-name");
  const code=cEl.value.trim().toUpperCase(), name=nEl.value.trim()||code;
  if(!code) return;
  const list=getWatch();
  if(list.length>=10) return alert("最多 10 檔，請先刪除舊的！");
  if(list.some(x=>x.code===code)) return alert("清單已有 "+code);
  list.push({code,name}); cEl.value=""; nEl.value=""; saveWatch(list);
}
function removeCustomStock(code){ saveWatch(getWatch().filter(x=>x.code!==code)); }

function renderStocks(){
  const list=getWatch();
  document.getElementById("stock-count").textContent=list.length+" / 10";
  const el=document.getElementById("stock-list");
  if(!list.length){ el.innerHTML="清單為空，請在上方輸入代號新增"; return; }
  const qMap={}; srvStocks.forEach(s=>qMap[s.code]=s);
  el.innerHTML=list.map(it=>{
    const q=qMap[it.code], nm=(q&&q.name)?q.name:it.name;
    const pHtml=q?`<div class="stock-price ${q.trend}">${q.price}</div><div class="stock-chg ${q.trend}">${q.change_text}</div>`
                 :`<div class="stock-price flat">--</div><div class="stock-chg flat">待桌機同步</div>`;
    return `<div class="stock-row"><div class="stock-left"><div class="stock-name">${nm}</div><div class="stock-code">${it.code}</div></div><div class="stock-right">${pHtml}</div><button class="del-btn" onclick="removeCustomStock('${it.code}')">✕</button></div>`;
  }).join("");
}

async function loadData(){
  try{
    const res=await fetch("./data.json?t="+Date.now());
    const data=await res.json();
    document.getElementById("updated-at").textContent="更新："+(data.updated_at||"--");
    srvStocks=data.stocks||[];
    allDeals=data.deals||[];
    renderDeals();
    if(!localStorage.getItem(K_STK)&&srvStocks.length) localStorage.setItem(K_STK,JSON.stringify(srvStocks.map(s=>({code:s.code,name:s.name}))));
    renderStocks();
    if(data.indices){ ["twii","otc","txf"].forEach(k=>{ if(data.indices[k]){ document.getElementById("idx-"+k).textContent=data.indices[k].price; const c=document.getElementById("idx-"+k+"-chg"); c.textContent=data.indices[k].change_text; c.className="m-chg "+data.indices[k].trend; } }); }
    const nEl=document.getElementById("news-list");
    if(data.news&&data.news.length){
      nEl.innerHTML=data.news.map(n=>`<div class="card"><div class="news-meta"><span>${n.source}</span><span>${n.time}</span></div><div class="news-title">${n.title}</div><div class="news-oneliner">${n.oneliner}</div><ul class="news-bullets">${(n.bullets||[]).map(b=>`<li>${b}</li>`).join("")}</ul><a class="news-link" href="${n.url}" target="_blank">閱讀原始報導 →</a></div>`).join("");
    }
    latestCtx="時間："+data.updated_at+"；報價："+srvStocks.map(s=>s.name+"("+s.code+"):"+s.price+" "+s.change_text).join(", ");
  }catch(e){ document.getElementById("updated-at").textContent="讀取失敗"; }
}

function saveApiKey(){ const k=document.getElementById("gemini-key-input").value.trim(); if(k){ localStorage.setItem(K_API,k); alert("金鑰已儲存！"); } }
function saveCoreMemory(){ localStorage.setItem(K_CORE,document.getElementById("core-memory-input").value.trim()); alert("核心記憶已儲存！"); }
function copyCoreMemory(){ navigator.clipboard.writeText(document.getElementById("core-memory-input").value).then(()=>alert("已複製核心記憶！")); }

async function sendChat(){
  const inp=document.getElementById("chat-input"), txt=inp.value.trim();
  const key=localStorage.getItem(K_API)||document.getElementById("gemini-key-input").value.trim();
  if(!txt) return;
  if(!key) return alert("請先展開上方設定貼上 Google API 金鑰並儲存！");
  appendMsg(txt,"user"); inp.value="";
  const loadDiv=appendMsg("思考中...","ai");
  const sys=(localStorage.getItem(K_CORE)||DEF_CORE)+"\n\n【當前同步盤面】\n"+latestCtx;
  const host=["generativelanguage","googleapis","com"].join(".");
  const url="https://"+host+"/v1beta/models/gemini-3.5-flash:generateContent?key="+encodeURIComponent(key);
  try{
    const res=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({systemInstruction:{parts:[{text:sys}]},contents:[{role:"user",parts:[{text:txt}]}]})});
    const j=await res.json();
    loadDiv.textContent=(j.candidates&&j.candidates[0]&&j.candidates[0].content&&j.candidates[0].content.parts[0].text)||(j.error&&j.error.message)||"無法取得回覆";
  }catch(err){ loadDiv.textContent="連線錯誤："+err.message; }
}
function appendMsg(t,w){ const b=document.getElementById("chat-box"), d=document.createElement("div"); d.className="msg "+w; d.textContent=t; b.appendChild(d); b.scrollTop=b.scrollHeight; return d; }
let allDeals=[], curDealCat="all";
function filterDeals(cat, btn){
  curDealCat=cat;
  document.querySelectorAll("#deal-pills .pill").forEach(b=>b.classList.remove("active"));
  if(btn) btn.classList.add("active");
  renderDeals();
}
function renderDeals(){
  const el=document.getElementById("deals-list");
  if(!el) return;
  let list=allDeals;
  if(curDealCat==="atl") list=allDeals.filter(d=>d.is_atl);
  else if(curDealCat!=="all") list=allDeals.filter(d=>d.cat===curDealCat);
  if(!list.length){ el.innerHTML=`<div class="card" style="color:var(--muted);font-size:13px;">此分類目前無符合 5 折／6 折條件之優惠</div>`; return; }
  el.innerHTML=list.map(d=>`
    <a class="d-card" href="${d.url}" target="_blank">
      <div class="d-row1">${d.store}</div>
      <div class="d-row2">${d.name}</div>
      <div class="d-row3">${d.price_text}</div>
      <div class="d-row4">
        ${d.is_atl ? `<span class="d-tag atl">🏆 史低</span>` : ""}
        <span class="d-tag">${d.pay_tag}</span>
        <span class="d-tag">${d.cond_tag}</span>
      </div>
    </a>
  `).join("");
}