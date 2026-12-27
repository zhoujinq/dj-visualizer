/* Lofi Cafe. The catalogue contains metadata only. Playback uses selected local files. */
(() => {
  "use strict";
  const data = window.CAFE_DATA;
  if (!data) return;
  const {tracks,groups}=data;
  const byId=id=>document.getElementById(id);
  const pad=n=>String(n).padStart(2,"0");
  function stamp(ms){
    const s=Math.round(ms/1000);
    return pad(Math.floor(s/60))+":"+pad(s%60);
  }
  const duration=ids=>ids.reduce((n,id)=>n+tracks[id].ms,0);
  const nameOf=(family,k)=>(family==="pick"?"精选 ":"网易云 ")+pad(k+1);
  const uid=(family,k)=>"cafe-"+family+"-"+pad(k+1);
  const local=new Map();
  const batches=new Map();
  const elems=(tag,cl,txt)=>{
    const el=document.createElement(tag); el.className=cl;
    if(txt!==undefined) el.textContent=txt;
    return el;
  };
  const link=(url,text)=>{
    const a=elems("a","cf-link",text);
    a.target="_blank";a.rel="noopener noreferrer";a.href=url;
    return a;
  };
  let family="pick",num=0,dialog,dbPromise,reading=false;
  const setMsgLocal=t=>{byId("cfInfo").textContent=t;};
  const norm=s=>s.toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g,"").replace(/[^\p{Letter}\p{Number}]+/gu,"");
  const artist=t=>t.artists.join(" / ");
  const title=t=>t.name+" — "+artist(t);
  // Save a single browser-local copy per song, shared by both views.
  function db(){
    if (!dbPromise) dbPromise=new Promise((resolve,reject)=>{
      const req=indexedDB.open("dj-lofi-cafe-v1",1);
      req.onupgradeneeded=()=>req.result.createObjectStore("tracks");
      req.onsuccess=()=>resolve(req.result);
      req.onerror=()=>reject(req.error);
      req.onblocked=()=>reject(new Error("database blocked"));
    });
    return dbPromise;
  }
  async function writeLocal(id,record){
    const store=await db();
    return new Promise((resolve,reject)=>{
      const tx=store.transaction("tracks","readwrite");
      const files=tx.objectStore("tracks");
      if(id)files.put(record,id);else files.clear();
      tx.oncomplete=()=>resolve();
      tx.onabort=tx.onerror=()=>reject(tx.error);
    });
  }
  async function restore(){
    const store=await db();
    return new Promise((resolve,reject)=>{
      const tx=store.transaction("tracks","readonly");
      const req=tx.objectStore("tracks").openCursor();
      req.onsuccess=()=>{
        const c=req.result;
        if(!c)return;
        if(tracks[c.key] && c.value?.blob instanceof Blob && c.value.seconds>0) local.set(c.key,c.value);
        c.continue();
      };
      tx.oncomplete=()=>resolve();
      tx.onabort=tx.onerror=()=>reject(tx.error);
    });
  }
  // Both original selections remain available in this catalogue.
  function playableSets(key){
    return Array.from(batches.values()).filter(v=>v.cafe===key && v.parts.length);
  }
  function openGroup(key,index){
    if(!dialog.open) dialog.showModal();
    choose(key,index);
    byId("cfRows").querySelector(".cfCurrent")?.scrollIntoView({block:"center"});
  }
  function syncLibrary(){
    batches.clear();
    for(const [key,sets] of Object.entries(groups)){
      sets.forEach((ids,k)=>{
        const parts=[];let seconds=0;
        for(const id of ids){
          const f=local.get(id);if(!f)continue;
          parts.push({file:id,blob:f.blob,start:seconds,dur:f.seconds,label:title(tracks[id])});
          seconds+=f.seconds;
        }
        if(!parts.length && key!=="pick")return;
        const bvid=uid(key,k);
        const status=!parts.length?"未接入音频":parts.length===ids.length?"可播放":"本地 "+parts.length+" 首";
        const detail=stamp(duration(ids))+" · "+ids.length+" 首 · "+status;
        batches.set(bvid,{bvid,cafe:key,cafeIndex:k,cat:"lofi",title:"Lofi Cafe "+nameOf(key,k),
          detail,keywords:ids.map(id=>title(tracks[id])).join("\n").toLowerCase(),
          seconds,parts,play:0,cached:parts.length>0});
      });
    }
    // The platform selections stay inside their catalogue. Keep truly playable imports accessible.
    S.videos=S.videos.filter(v=>!v.cafe);
    const already=byId("cafeCount");
    if(already)already.textContent=local.size?"本地 "+local.size+" / 299 首":"精选 4 组 / 全集 12 组";
    if(dialog?.open)render();
  }
  function buildIndex(){
    const map=new Map();
    function add(s,id){
      const t=norm(s);if(!t)return;
      map.set(t,map.has(t)&&map.get(t)!==id?null:id);
    }
    for(const [id,t] of Object.entries(tracks)){
      add(t.name,id);
      for(const artistName of [t.artists[0],...t.artists,t.artists.join(" ")]){
        add(artistName+t.name,id);add(t.name+artistName,id);
      }
    }
    return map;
  }
  const names=buildIndex();
  function match(f){
    const stem=f.name.replace(/\.[^.]+$/,"");
    const id=stem.match(/(?:^|\D)(\d{8,12})(?:\D|$)/);
    if(id&&tracks[id[1]])return id[1];
    return names.get(norm(stem))||names.get(norm(stem.replace(/^\s*\d{1,3}[ ._、-]+/,"")));
  }
  function probe(file){
    return new Promise(resolve=>{
      const audio=new Audio(),blob=URL.createObjectURL(file);
      let done=false;
      const finish=n=>{
        if(done)return;
        done=true;clearTimeout(timeout);audio.onloadedmetadata=audio.onerror=null;
        URL.revokeObjectURL(blob);audio.removeAttribute("src");audio.load();resolve(n);
      };
      const timeout=setTimeout(()=>finish(0),6000);
      audio.onloadedmetadata=()=>finish(Number.isFinite(audio.duration)?audio.duration:0);
      audio.onerror=()=>finish(0);
      audio.preload="metadata";audio.src=blob;
    });
  }
  function lock(flag){
    reading=flag;
    for(const id of ["cfFiles","cfFolder","cfClear"])byId(id).disabled=flag;
  }
  async function attach(files){
    if(reading || !files.length)return;
    let stored=0,unmatched=0,duplicate=0,invalid=0,volatile=0;
    const pending=new Set();
    lock(true);
    try{
      const checks=Array.from(files).filter(f=>/\.(mp3|m4a|aac|flac|oga|ogg|opus|wav|webm|mp4)$/i.test(f.name));
      setMsgLocal("正在核对 "+checks.length+" 个音频文件…");
      for(const file of checks){
        const id=match(file);
        if(!id){unmatched++;continue;}
        if(pending.has(id)||local.has(id)){duplicate++;continue;}
        const seconds=await probe(file);
        if(!seconds || Math.abs(seconds*1000-tracks[id].ms)>3000){invalid++;continue;}
        const item={seconds,blob:file};
        try{await writeLocal(id,item);}catch{volatile++;}
        pending.add(id);local.set(id,item);stored++;
        setMsgLocal("匹配到 "+stored+" 首，正在加入本地曲库…");
      }
      syncLibrary();renderChans();renderList();
      setMsgLocal("新增 "+stored+" 首，未匹配 "+unmatched+"，重复 "+duplicate+"，时长或格式不符 "+invalid+
        (volatile?"。其中 "+volatile+" 首仅本次有效，浏览器未能保存。":"。"));
    }finally{lock(false);}
  }
  async function forget(){
    if(!local.size||reading)return;
    if(S.cur?.cafe){setMsgLocal("请先切换到原曲库的一首歌，再清除 Lofi Cafe 的本地副本。");return;}
    if(!confirm("仅移除本浏览器保存的 Lofi Cafe 音频副本？原始文件、曲单和旧曲库都会保留。"))return;
    try{await writeLocal(null);local.clear();syncLibrary();renderChans();renderList();setMsgLocal("已清除本地副本。");}
    catch{setMsgLocal("浏览器无法清除本地副本。");}
  }
  function playSet(id){
    const v=batches.get(uid(family,num));
    if(!v?.parts.length)return;
    const from=id?v.parts.find(p=>p.file===id):null;
    if(id&&!from)return;
    dialog.close();
    if(innerWidth<=860){byId("lib").classList.remove("open");syncLibBtn();}
    S.cat="lofi";S.q="";byId("q").value="";renderChans();
    play(v,from?.start||0);
  }
  function choose(key,index){
    family=key;num=index;byId("cfSearch").value="";
    render();byId("cfRows").scrollTop=0;
    byId("cfGroups").querySelector('[aria-pressed="true"]')?.scrollIntoView({block:"nearest",inline:"nearest"});
  }
  function render(){
    const ids=groups[family][num],v=batches.get(uid(family,num)),n=v?.parts.length||0;
    byId("cfPick").setAttribute("aria-pressed",family==="pick");
    byId("cfFull").setAttribute("aria-pressed",family==="full");
    byId("cfPlay").hidden=!n;
    byId("cfPlay").disabled=!n;
    byId("cfPlay").textContent=n===0?"未接入音频":n<ids.length?"播放本地 "+n+" 首":"播放本组";
    byId("cfClear").hidden=!local.size;
    byId("cfHead").textContent=nameOf(family,num);
    byId("cfSummary").textContent=ids.length+" 首  /  "+stamp(duration(ids))+(n?"  /  本地 "+n+" 首":"");
    const gl=byId("cfGroups");
    gl.replaceChildren();
    groups[family].forEach((g,k)=>{
      const btn=elems("button","cf-group");
      btn.setAttribute("aria-pressed",num===k);
      btn.append(elems("b","",nameOf(family,k)),elems("span","cf-clock",stamp(duration(g))),
        elems("small","",g.length+" 首  /  "+tracks[g[0]].name));
      btn.onclick=()=>choose(family,k);gl.append(btn);
    });
    rows();
  }
  function lastMark(){
    try{return JSON.parse(localStorage.getItem("dj.cafe.last")||"null");}catch{return null;}
  }
  function rows(){
    const box=byId("cfRows"),query=norm(byId("cfSearch").value.trim());
    box.replaceChildren();const frag=document.createDocumentFragment();
    let count=0;const previous=lastMark()?.id;
    for(const [k,ids] of groups[family].entries()){
      if(!query&&num!==k)continue;
      let at=0;
      ids.forEach((id,i)=>{
        const t=tracks[id],pos=at;at+=t.ms;
        if(query&&!norm(title(t)+" "+id).includes(query))return;
        count++;
        const line=elems("div","cf-song");line.dataset.id=id;
        const time=elems("button","cf-jump",query?pad(k+1)+" / "+pad(i+1):stamp(pos));
        time.title=query?"跳到"+nameOf(family,k):"本组起播时间";
        if(query)time.onclick=()=>{choose(family,k);box.querySelector('[data-id="'+id+'"]')?.scrollIntoView({block:"center"});};
        else {time.disabled=true;time.tabIndex=-1;}
        const desc=elems("div","cf-desc");
        desc.append(elems("strong","",t.name),elems("small","",artist(t)));
        desc.title=title(t)+"  /  网易云原序 "+t.rank;
        const button=elems("button","cf-listen",local.has(id)?"▶":stamp(t.ms));
        button.disabled=!local.has(id);
        button.title=local.has(id)?"从本曲播放本地音频":"曲长 "+stamp(t.ms);
        button.setAttribute("aria-label",button.title+" "+t.name);
        if(!button.disabled)button.onclick=()=>{num=k;playSet(id);};
        const official=link("https://music.163.com/outchain/player?type=2&id="+encodeURIComponent(id)+"&auto=0&height=66","播放器 ↗");
        official.title="在网易云音乐官方播放器中打开 "+t.name;
        const song=link(t.url,"歌曲页 ↗");song.title="打开网易云单曲页 "+t.name;
        const sources=elems("div","cfSources");sources.append(official,song);
        for(const a of [official,song])a.onclick=()=>{
          if(!au.paused)au.pause();
          try{localStorage.setItem("dj.cafe.last",JSON.stringify({family,k,id}));}catch{}
          for(const x of box.querySelectorAll(".cfCurrent"))x.classList.remove("cfCurrent");
          line.classList.add("cfCurrent");
          setMsgLocal("刚打开 "+nameOf(family,k)+" 第 "+(i+1)+" 首《"+t.name+"》。播放权限由网易云决定。");
        };
        if(previous===id)line.classList.add("cfCurrent");
        line.append(time,desc,button,sources);
        frag.append(line);
      });
    }
    byId("cfSub").textContent=query?"组 / 序号　 搜索结果 "+count+" 首":"起播　　　曲名与艺人";
    byId("cfActions").hidden=!!query;
    if(!count)frag.append(elems("p","cf-empty","当前版本里没有匹配的曲目。"));
    box.append(frag);
  }
  async function copyList(){
    const ids=groups[family][num];
    const text=ids.map(id=>tracks[id].name+" - "+artist(tracks[id])).join("\n");
    try{await navigator.clipboard.writeText(text);setMsgLocal("已复制本组 "+ids.length+" 首的曲名和艺人。");}
    catch{setMsgLocal("浏览器未允许复制，可从 Excel 清单复制。");}
  }
  async function mount(){
    if(dialog)return;
    dialog=elems("dialog","cf");
    dialog.id="cafeDialog";
    dialog.setAttribute("aria-label","Lofi Cafe 选曲");
    dialog.innerHTML=`
     <section class="cf-inner">
      <div class="cf-top">
       <div class="cf-brand"><strong>Lofi Cafe</strong><span>云飞直播候选曲单</span></div>
       <nav><button id="cfPick">精选 110</button><button id="cfFull">网易云 299</button></nav>
       <button id="cfClose" aria-label="关闭">×</button>
      </div>
      <div class="cf-main">
       <aside><div class="cf-caption">分组与时长</div><div id="cfGroups"></div></aside>
       <section class="cf-body">
        <div class="cf-meta">
          <div><strong id="cfHead"></strong><div id="cfSummary"></div></div>
          <div id="cfActions"><button id="cfCopy">复制本组</button><button id="cfPlay"></button></div>
        </div>
        <input id="cfSearch" type="search" autocomplete="off" placeholder="在当前版本的所有分组中搜索曲名、艺人或歌曲 ID" aria-label="搜索当前版本">
        <div class="cf-caption cf-col"><span id="cfSub"></span><span>时长　　　 网易云音乐</span></div>
        <div id="cfRows"></div>
       </section>
      </div>
      <div class="cf-bottom">
        <div class="cf-tools"><a id="cfAll" target="_blank" rel="noopener noreferrer" href="https://music.163.com/outchain/player?type=0&amp;id=14190746491&amp;auto=0&amp;height=430">网易云整单播放器 ↗</a>
         <a id="cfOriginal" target="_blank" rel="noopener noreferrer" href="https://music.163.com/playlist?id=14190746491">原歌单 ↗</a>
         <button id="cfFolder">本地文件夹</button><button id="cfFiles">选文件</button>
         <button id="cfClear" hidden>清除副本</button>
         <a id="cfExport" href="lofi-cafe/selection.xlsx" download="Lofi Cafe.xlsx">Excel 清单 ↓</a>
        </div>
        <input id="cfDirectory" type="file" webkitdirectory multiple hidden>
        <input id="cfSelect" type="file" accept="audio/*,.flac,.m4a,.ogg,.opus" multiple hidden>
        <div id="cfInfo" role="status">点「播放器」在网易云打开单曲。整单播放器使用网易云原顺序，不按这里的小时分组连播。</div>
        <div class="cf-muted">曲目来自歌单比对，直播队列未确认。导入的本地音频仅保存在此浏览器中。</div>
      </div>
     </section>`;
    document.body.append(dialog);
    byId("cafeOpen").hidden=false;
    const previous=lastMark();
    if(previous && groups[previous.family]?.[previous.k]?.includes(previous.id)){
      family=previous.family;num=previous.k;
    }
    for(const a of [byId("cfAll"),byId("cfOriginal")])a.onclick=()=>{if(!au.paused)au.pause();};
    byId("cafeOpen").onclick=()=>openGroup(family,num);
    const jump=()=>{ if(location.hash==="#yunfei"&&!dialog.open)openGroup(family,num); };
    addEventListener("hashchange",jump);
    byId("cfClose").onclick=()=>dialog.close();
    dialog.addEventListener("click",e=>{if(e.target===dialog)dialog.close();});
    byId("cfPick").onclick=()=>choose("pick",0);
    byId("cfFull").onclick=()=>choose("full",0);
    byId("cfPlay").onclick=()=>playSet();
    byId("cfCopy").onclick=copyList;
    byId("cfClear").onclick=forget;
    byId("cfSearch").oninput=()=>{rows();byId("cfRows").scrollTop=0;};
    for(const [button,field] of [["cfFiles","cfSelect"],["cfFolder","cfDirectory"]]){
      const input=byId(field);byId(button).onclick=()=>input.click();
      input.onchange=()=>{const files=Array.from(input.files);input.value="";attach(files).catch(()=>setMsgLocal("读取失败，请检查文件能否在浏览器打开。"));};
    }
    lock(true);
    try{await restore();}catch{setMsgLocal("无法读取浏览器存储。仍可浏览曲单或临时接入文件。");}
    finally{syncLibrary();lock(false);jump();}
  }
  window.CafeDesk={mount,openGroup,playableSets};
})();
