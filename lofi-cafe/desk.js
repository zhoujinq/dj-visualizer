/* Lofi Cafe. The catalogue contains metadata only. Playback uses selected local files. */
(() => {
  "use strict";
  const data = window.CAFE_DATA;
  if (!data) return;
  // Clip positions come from the 12/26 viewer list. Reuse the 7 common entries by ID.
  const clipTimes=new Map([["2036238220",0],["2639598002",60],["2028539548",150],["2166654086",270],["2012290187",360],["3361758544",450],["3428498332",550],["1947304846",690],["am1559158551",710],["2024750890",720],["am1728168830",750],["2078552393",870]]);
  const extras={
  "3361758544": {
    "name": "you, me & the breeze",
    "artists": [
      "L.Dre"
    ],
    "ms": 127407,
    "url": "https://music.163.com/song?id=3361758544"
  },
  "3428498332": {
    "name": "Lucia&West",
    "artists": [
      "Jamieff89"
    ],
    "ms": 143111,
    "url": "https://music.163.com/song?id=3428498332"
  },
  "1947304846": {
    "name": "draft one",
    "artists": [
      "Kranolà"
    ],
    "ms": 128000,
    "url": "https://music.163.com/song?id=1947304846"
  },
  "am1559158551": {
    "name": "Daydreams of Her",
    "artists": [
      "xiexe"
    ],
    "ms": 150126,
    "url": "https://music.apple.com/us/album/daydreams-of-her/1559158550?i=1559158551"
  },
  "am1728168830": {
    "name": "Badhairkut.",
    "artists": [
      "gingerdoodle"
    ],
    "ms": 161287,
    "url": "https://music.apple.com/us/album/badhairkut/1728168401?i=1728168830"
  }
};
  const tracks={...data.tracks,...extras};
  const groups={...data.groups,clip:[[...clipTimes.keys()]]};
  const clipUrl="https://www.bilibili.com/video/BV1N92GzmEDK/";
  const hits=new Map();
  groups.pick.forEach((ids,k)=>ids.forEach((id,i)=>{
    if(clipTimes.has(id))hits.set(id,{group:k,pos:i+1});
  }));
  const byId=id=>document.getElementById(id);
  const pad=n=>String(n).padStart(2,"0");
  function stamp(ms){
    const s=Math.round(ms/1000);
    return pad(Math.floor(s/60))+":"+pad(s%60);
  }
  const duration=ids=>ids.reduce((n,id)=>n+tracks[id].ms,0);
  const nameOf=(family,k)=>family==="clip"?"云飞切片 12 首":(family==="pick"?"云飞精选 ":"网易云 ")+pad(k+1);
  const groupName=(family,k)=>family==="pick"?nameOf(family,k)+" / 04":nameOf(family,k);
  const uid=(family,k)=>"cafe-"+family+"-"+pad(k+1);
  const local=new Map();
  // User files only. A complete set takes priority over matches for individual tracks.
  const mixIds=groups.pick.map((_,k)=>uid("pick",k));
  const mixKey=file=>{
    const stem=file.name.replace(/\.[^.]+$/,"");
    const hit=stem.match(/^(?:云飞(?:直播)?精选|yunfei(?:[ _-]*pick)?|cafe[ _-]*pick)[ _.-]*0?([1-4])(?:$|[ _·.-])/i);
    return hit?mixIds[Number(hit[1])-1]:null;
  };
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
  // Save a single browser-local copy per song across all selections.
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
        if((tracks[c.key]||mixIds.includes(c.key)) && c.value?.blob instanceof Blob && c.value.seconds>0) local.set(c.key,c.value);
        c.continue();
      };
      tx.oncomplete=()=>resolve();
      tx.onabort=tx.onerror=()=>reject(tx.error);
    });
  }
  /* v4.4 本地桌面版：整组录音可以直接放在硬盘上（lofi-cafe/recordings/云飞精选0N.m4a）。
     启动时只读时长、不搬文件，第一次播放才由播放器读盘 —— 省掉「接入整组录音」的手动选择。
     线上版不启用；浏览器里已接入的录音优先。 */
  const DISK_DIR="lofi-cafe/recordings/";
  const diskOff=new Set((()=>{try{const a=JSON.parse(localStorage.getItem("dj.cafe.diskOff")||"[]");return Array.isArray(a)?a.filter(id=>typeof id==="string"):[];}catch{return [];}})());
  const saveDiskOff=()=>{try{localStorage.setItem("dj.cafe.diskOff",JSON.stringify([...diskOff]));}catch{}};
  function probeUrl(url){
    return new Promise(resolve=>{
      const audio=new Audio();
      let done=false;
      const finish=n=>{
        if(done)return;
        done=true;clearTimeout(timeout);
        audio.onloadedmetadata=audio.onerror=null;
        audio.removeAttribute("src");audio.load();resolve(n);
      };
      const timeout=setTimeout(()=>finish(0),8000);
      audio.onloadedmetadata=()=>finish(Number.isFinite(audio.duration)?audio.duration:0);
      audio.onerror=()=>finish(0);
      audio.preload="metadata";audio.src=url;
    });
  }
  async function loadDisk(){
    if(typeof LOCAL_FS==="undefined"||!LOCAL_FS)return;
    for(let k=0;k<groups.pick.length;k++){
      const id=mixIds[k];
      if(local.has(id)||diskOff.has(id))continue;
      for(const ext of [".m4a",".mp3"]){
        const url=DISK_DIR+encodeURIComponent("云飞精选"+pad(k+1)+ext);
        let seconds=0;
        try{seconds=await probeUrl(url);}catch{seconds=0;}
        if(!seconds)continue;
        if(Math.abs(seconds-duration(groups.pick[k])/1000)>300)continue;   // 与「接入整组录音」同一道时长闸
        local.set(id,{seconds,url});
        break;
      }
    }
  }
  /* v4.5 线上版：整组录音按 7 分钟切成小段放 CDN（单段 <10 MB，避开 jsDelivr 对 >20 MB 单文件的 403），
     清单由 lofi-cafe/online.json 静态给出。浏览器里已接入的录音优先。 */
  const ONLINE_MANIFEST="lofi-cafe/online.json";
  async function loadOnline(){
    if(typeof LOCAL_FS!=="undefined"&&LOCAL_FS)return;
    let man=null;
    try{
      const r=await fetch(ONLINE_MANIFEST,{cache:"no-store"});
      if(!r.ok)return;
      man=await r.json();
    }catch{return;}
    if(!man||!Array.isArray(man.groups))return;
    const bases=(typeof CDN!=="undefined"&&Array.isArray(CDN))?CDN:[""];
    const first=(man.groups[0]&&man.groups[0].parts&&man.groups[0].parts[0])?man.groups[0].dir+"/"+man.groups[0].parts[0].file:"";
    let base=bases[0]||"";
    for(const b of bases){
      if(!first)break;
      try{const r=await fetch(b+first,{method:"HEAD",cache:"no-store"});if(r.ok){base=b;break;}}catch{}
    }    for(const g of man.groups){
      const id=mixIds[g.index];
      if(!id||local.has(id)||diskOff.has(id))continue;
      const list=g.parts||[];
      if(!list.length)continue;
      local.set(id,{seconds:g.seconds,online:true,parts:list.map((p,i)=>({
        file:p.file,
        url:base+g.dir+"/"+p.file,
        dur:p.dur,
        label:"整组录音 · 分段 "+pad(i+1)+"/"+pad(list.length)
      }))});
    }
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
        const bvid=uid(key,k),mix=key==="pick"?local.get(bvid):null;
        const parts=[];let seconds=0;
        if(mix&&mix.parts){
          for(const p of mix.parts){
            parts.push({file:bvid+"/"+p.file,blob:null,url:p.url,start:seconds,dur:p.dur,label:p.label});
            seconds+=p.dur;
          }
        }else if(mix){
          parts.push({file:bvid,blob:mix.blob||null,url:mix.url||"",start:0,dur:mix.seconds,label:"整组录音 · "+stamp(mix.seconds*1000)});
          seconds=mix.seconds;
        }
        for(const id of (mix?[]:ids)){
          const f=local.get(id);if(!f)continue;
          parts.push({file:id,blob:f.blob,start:seconds,dur:f.seconds,label:title(tracks[id])});
          seconds+=f.seconds;
        }
        if(!parts.length && key!=="pick")return;
        const pending=parts.length===0,whole=!!mix;
        const status=pending?"缺音频":whole?"整组录音":parts.length===ids.length?"已就绪":"已接入 "+parts.length+"/"+ids.length+" 首";
        const length=stamp(pending?duration(ids):seconds*1000);
        const detail=pending?ids.length+" 首 · 预计 "+length+" · "+status:length+" · "+status;
        const brief=pending?"缺音频":whole||parts.length===ids.length?length:parts.length+"/"+ids.length+" 首";
        batches.set(bvid,{bvid,cafe:key,cafeIndex:k,cat:"lofi",title:nameOf(key,k),whole,brief,
          detail,keywords:[groupName(key,k),...ids.map(id=>title(tracks[id]))].join("\n").toLowerCase(),
          seconds,parts,play:0,cached:parts.length>0});
      });
    }
    // The native Lo-Fi list owns a stable slot for each pick group. The clip and
    // full selection share the same local files, without adding duplicate slots.
    S.videos=S.videos.filter(v=>!v.cafe).concat(mixIds.map(id=>batches.get(id)));
    byId("cafeClipOpen").title="按切片时间排列的 12 首候选曲目，"+hits.size+" 首在云飞精选 01 里";
    byId("cafeOpen").title="云飞精选 110 首，共 4 组。另有网易云 299 首歌单。";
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
    for(const id of ["cfFiles","cfFolder","cfClear","cfBindSet"])byId(id).disabled=flag;
  }
  async function attach(files,chosenSet=null){
    if(reading || !files.length)return;
    if(chosenSet && (!mixIds.includes(chosenSet)||files.length!==1))return;
    let stored=0,unmatched=0,duplicate=0,invalid=0,volatile=0;
    const pending=new Set();
    lock(true);
    try{
      const checks=Array.from(files).filter(f=>/\.(mp3|m4a|aac|flac|oga|ogg|opus|wav|webm|mp4)$/i.test(f.name));
      setMsgLocal("正在核对 "+checks.length+" 个音频文件…");
      for(const file of checks){
        const inferredSet=mixKey(file);
        if(chosenSet && inferredSet && inferredSet!==chosenSet){
          setMsgLocal("文件名的组号与所选组不一致，请核对后再接入。");return;
        }
        const id=chosenSet||inferredSet||match(file);
        if(!id){unmatched++;continue;}
        const cur=local.get(id);
        if(pending.has(id)||(cur&&!(cur.url&&!cur.blob))){duplicate++;continue;}   // 硬盘录音可被手动选的整组录音顶替
        const seconds=await probe(file);
        const k=mixIds.indexOf(id);
        const badLength=k>=0 ? Math.abs(seconds-duration(groups.pick[k])/1000)>300 :
            Math.abs(seconds*1000-tracks[id].ms)>3000;
        if(!seconds || badLength){
          if(chosenSet){setMsgLocal("无法读取录音，或时长与本组相差超过 5 分钟。单曲请用「选文件」。");return;}
          invalid++;continue;
        }
        const item={seconds,blob:file};
        try{await writeLocal(id,item);}catch{volatile++;}
        pending.add(id);local.set(id,item);stored++;
        if(diskOff.delete(id))saveDiskOff();
        setMsgLocal("匹配到 "+stored+" 个音频文件，正在加入本地曲库…");
      }
      syncLibrary();renderChans();renderList();
      setMsgLocal("新增 "+stored+" 个音频文件，未匹配 "+unmatched+"，重复 "+duplicate+"，时长或格式不符 "+invalid+
        (volatile?"。其中 "+volatile+" 首仅本次有效，浏览器未能保存。":"。"));
    }finally{lock(false);}
  }
  let binding=null;
  async function bindMix(){
    if(reading||family!=="pick")return;
    const id=mixIds[num];
    if(!local.has(id)){
      binding=id;
      byId("cfOneMix").click();
      return;
    }
    if(S.cur?.bvid===id){setMsgLocal("请先切换到另一组，再移除这份录音。");return;}
    if(!confirm("仅移除「"+nameOf("pick",num)+"」的浏览器录音副本？已匹配的单曲和原文件都会保留。"))return;
    lock(true);
    try{
      const rec=local.get(id),fromDisk=!!(rec?.url&&!rec.blob);
      const store=await db();
      await new Promise((resolve,reject)=>{
        const tx=store.transaction("tracks","readwrite");
        tx.objectStore("tracks").delete(id);
        tx.oncomplete=()=>resolve();tx.onerror=tx.onabort=()=>reject(tx.error);
      });
      if(fromDisk){diskOff.add(id);saveDiskOff();}
      local.delete(id);syncLibrary();renderChans();renderList();
      setMsgLocal(fromDisk?"已隐藏这组的硬盘录音；重新「接入整组录音」即可恢复。":"已移除这组录音的本地副本。");
    }catch{setMsgLocal("移除失败，副本仍保留。");}finally{lock(false);}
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
    const clip=family==="clip";
    const bind=byId("cfBindSet");
    bind.hidden=family!=="pick";
    bind.textContent=v?.whole?"移除整组录音":"接入整组录音";
    bind.title="选用本组约 60 分钟的本地录音。单曲可通过本地文件夹批量匹配。";
    byId("cfClip").setAttribute("aria-pressed",clip);
    byId("cfPick").setAttribute("aria-pressed",family==="pick");
    byId("cfAll").hidden=clip;
    byId("cfOriginal").hidden=clip;
    byId("cfClipSource").hidden=!clip;
    byId("cfExport").hidden=clip;
    byId("cfPlatform").textContent=clip?"时长　　　 平台链接":"时长　　　 网易云音乐";
    byId("cfGroupType").textContent=clip?"切片曲单与原曲总时长":"分组与时长";
    if(!reading)setMsgLocal(clip?"左侧时间对应 12 月 26 日切片。点击时间可回看，点「精选 01」可定位到对应曲目。":
      family==="pick"&&num===0?"本组前 7 首来自切片曲单。其余 5 首请点「切片 12」查看。":
      "点「播放器」在网易云打开单曲。整单播放器按网易云原顺序播放。");
    byId("cfFull").setAttribute("aria-pressed",family==="full");
    byId("cfPlay").hidden=!n;
    byId("cfPlay").disabled=!n;
    byId("cfPlay").textContent=v?.whole||n===ids.length?"播放本组":n?"播放本地 "+n+" 首":"缺音频";
    byId("cfClear").hidden=!local.size;
    byId("cfHead").textContent=groupName(family,num);
    byId("cfSummary").textContent=(clip?hits.size+" 首在精选 01，另 5 首仅在切片曲单":
      ids.length+" 首  /  "+stamp(duration(ids))+(family==="pick"&&num===0?"  /  前 7 首来自切片":""))+(v?.whole?"  /  已接入整组":n?"  /  本地 "+n+" 首":"");
    if(family==="pick"&&!reading&&!n)setMsgLocal("本组缺音频。可接入整组录音，或一次选择包含四组单曲的文件夹。录音只保存在此浏览器。");
    const gl=byId("cfGroups");
    gl.replaceChildren();
    groups[family].forEach((g,k)=>{
      const btn=elems("button","cf-group");
      btn.setAttribute("aria-pressed",num===k);
      btn.append(elems("b","",nameOf(family,k)),elems("span","cf-clock",stamp(duration(g))),
        elems("small","",clip?"12 月 26 日切片":g.length+" 首  /  "+(family==="pick"&&k===0?"含切片 7 首":tracks[g[0]].name)));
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
        const clip=family==="clip";
        const time=clip?elems("a","cf-jump",stamp(clipTimes.get(id)*1000)):elems("button","cf-jump",query?pad(k+1)+" / "+pad(i+1):stamp(pos));
        time.title=query?"跳到"+nameOf(family,k):"本组起播时间";
        if(clip){
          time.href=clipUrl+"?t="+clipTimes.get(id);time.target="_blank";time.rel="noopener noreferrer";
          time.title="回看切片 "+time.textContent;time.onclick=()=>{if(!au.paused)au.pause();};
        }else if(query)time.onclick=()=>{choose(family,k);box.querySelector('[data-id="'+id+'"]')?.scrollIntoView({block:"center"});};
        else {time.disabled=true;time.tabIndex=-1;}
        const desc=elems("div","cf-desc");
        desc.append(elems("strong","",t.name),elems("small","",artist(t)));
        desc.title=title(t)+(t.rank?"  /  网易云原序 "+t.rank:"");
        const hit=hits.get(id);
        if(clip&&hit){
          const move=elems("button","cfHit","精选 "+pad(hit.group+1)+" · 第 "+hit.pos+" 首");
          move.onclick=()=>{
            choose("pick",hit.group);
            const target=box.querySelector('[data-id="'+id+'"]');
            target?.classList.add("cfFocus");target?.scrollIntoView({block:"center"});
          };
          desc.append(move);
        } else if(clip){
          desc.append(elems("small","cfOnly","未收录在 110 首中"));
        } else if(family==="pick"&&hit){
          const back=elems("button","cfHit","切片 "+stamp(clipTimes.get(id)*1000));
          back.onclick=()=>{
            choose("clip",0);
            const target=box.querySelector('[data-id="'+id+'"]');
            target?.classList.add("cfFocus");target?.scrollIntoView({block:"center"});
          };
          desc.append(back);
        }
        const button=elems("button","cf-listen",local.has(id)?"▶":stamp(t.ms));
        button.disabled=!local.has(id)||!!batches.get(uid(family,k))?.whole;
        if(button.disabled)button.textContent=stamp(t.ms);
        button.title=!button.disabled?"从本曲播放本地音频":"曲长 "+stamp(t.ms);
        button.setAttribute("aria-label",button.title+" "+t.name);
        if(!button.disabled)button.onclick=()=>{num=k;playSet(id);};
        const apple=id.startsWith("am");
        const sources=elems("div","cfSources");
        if(!apple){
          const official=link("https://music.163.com/outchain/player?type=2&id="+encodeURIComponent(id)+"&auto=0&height=66","播放器 ↗");
          official.title="在网易云音乐官方播放器中打开 "+t.name;
          sources.append(official);
        }
        const song=link(t.url,apple?"Apple Music ↗":"歌曲页 ↗");
        song.title=(apple?"Apple Music 美区":"网易云音乐")+" · "+t.name;
        sources.append(song);
        for(const a of sources.children)a.onclick=()=>{
          if(!au.paused)au.pause();
          try{localStorage.setItem("dj.cafe.last",JSON.stringify({family,k,id}));}catch{}
          for(const x of box.querySelectorAll(".cfCurrent"))x.classList.remove("cfCurrent");
          line.classList.add("cfCurrent");
          setMsgLocal("刚打开 "+nameOf(family,k)+" 第 "+(i+1)+" 首《"+t.name+"》。播放权限由对应平台决定。");
        };
        if(previous===id)line.classList.add("cfCurrent");
        line.append(time,desc,button,sources);
        frag.append(line);
      });
    }
    byId("cfSub").textContent=family==="clip"?"切片时间　 曲名与艺人":query?"组 / 序号　 搜索结果 "+count+" 首":"起播　　　曲名与艺人";
    byId("cfActions").hidden=!!query;
    if(!count)frag.append(elems("p","cf-empty","当前版本里没有匹配的曲目。"));
    box.append(frag);
  }
  async function copyList(){
    const ids=groups[family][num];
    const text=ids.map(id=>tracks[id].name+" - "+artist(tracks[id])).join("\n");
    try{await navigator.clipboard.writeText(text);setMsgLocal("已复制本组 "+ids.length+" 首的曲名和艺人。");}
    catch{setMsgLocal("浏览器未允许复制，可选中曲名复制。");}
  }
  async function mount(){
    if(dialog)return;
    dialog=elems("dialog","cf");
    dialog.id="cafeDialog";
    dialog.setAttribute("aria-label","云飞直播候选曲单");
    dialog.innerHTML=`
     <section class="cf-inner">
      <div class="cf-top">
       <div class="cf-brand"><strong>云飞直播</strong><span>候选曲单</span></div>
       <nav><button id="cfClip">切片 12</button><button id="cfPick">精选 110</button><button id="cfFull">网易云 299</button></nav>
       <button id="cfClose" aria-label="关闭">×</button>
      </div>
      <div class="cf-main">
       <aside><div class="cf-caption" id="cfGroupType">分组与时长</div><div id="cfGroups"></div></aside>
       <section class="cf-body">
        <div class="cf-meta">
          <div><strong id="cfHead"></strong><div id="cfSummary"></div></div>
          <div id="cfActions"><button id="cfCopy">复制本组</button><button id="cfPlay"></button></div>
        </div>
        <input id="cfSearch" type="search" autocomplete="off" placeholder="在当前版本的所有分组中搜索曲名、艺人或歌曲 ID" aria-label="搜索当前版本">
        <div class="cf-caption cf-col"><span id="cfSub"></span><span id="cfPlatform">时长　　　 网易云音乐</span></div>
        <div id="cfRows"></div>
       </section>
      </div>
      <div class="cf-bottom">
        <div class="cf-tools"><a id="cfClipSource" hidden href="https://www.bilibili.com/video/BV1N92GzmEDK/" target="_blank" rel="noopener noreferrer">回看原切片 ↗</a><a id="cfAll" target="_blank" rel="noopener noreferrer" href="https://music.163.com/outchain/player?type=0&amp;id=14190746491&amp;auto=0&amp;height=430">网易云整单播放器 ↗</a>
         <a id="cfOriginal" target="_blank" rel="noopener noreferrer" href="https://music.163.com/playlist?id=14190746491">原歌单 ↗</a>
         <button id="cfBindSet" hidden>接入整组录音</button>
         <button id="cfFolder">本地文件夹</button><button id="cfFiles">选文件</button>
         <button id="cfClear" hidden>清除副本</button>
         <a id="cfExport" href="lofi-cafe/selection.xlsx" download="Lofi Cafe.xlsx">Excel 清单 ↓</a>
        </div>
        <input id="cfOneMix" type="file" accept="audio/*,.flac,.m4a,.ogg,.opus" hidden>
        <input id="cfDirectory" type="file" webkitdirectory multiple hidden>
        <input id="cfSelect" type="file" accept="audio/*,.flac,.m4a,.ogg,.opus" multiple hidden>
        <div id="cfInfo" role="status">点「播放器」在网易云打开单曲。整单播放器使用网易云原顺序，不按这里的小时分组连播。</div>
        <div class="cf-muted">切片曲名来自识别记录。精选为歌单比对结果，直播实际队列未确认。音频仅保存在本浏览器。</div>
      </div>
     </section>`;
    document.body.append(dialog);
    byId("yfStations").hidden=false;
    const previous=lastMark();
    if(previous && groups[previous.family]?.[previous.k]?.includes(previous.id)){
      family=previous.family;num=previous.k;
    }
    for(const a of [byId("cfAll"),byId("cfOriginal"),byId("cfClipSource")])a.onclick=()=>{if(!au.paused)au.pause();};
    byId("cafeClipOpen").onclick=()=>openGroup("clip",0);
    byId("cafeOpen").onclick=()=>openGroup("pick",0);
    const jump=()=>{
      const hash=location.hash;
      if(hash==="#yunfei-12")openGroup("clip",0);
      else if(hash==="#yunfei-110")openGroup("pick",0);
      else if(hash==="#yunfei")openGroup(family,num);
      else if(dialog.open && (hash==="#lofi"||hash==="#radio"))dialog.close();
    };
    addEventListener("hashchange",jump);
    byId("cfClose").onclick=()=>dialog.close();
    dialog.addEventListener("click",e=>{if(e.target===dialog)dialog.close();});
    byId("cfClip").onclick=()=>choose("clip",0);
    byId("cfPick").onclick=()=>choose("pick",0);
    byId("cfFull").onclick=()=>choose("full",0);
    byId("cfPlay").onclick=()=>playSet();
    byId("cfCopy").onclick=copyList;
    byId("cfClear").onclick=forget;
    byId("cfBindSet").onclick=bindMix;
    byId("cfOneMix").onchange=event=>{
      const files=Array.from(event.target.files),target=binding;
      event.target.value="";binding=null;
      if(target)attach(files,target).catch(()=>setMsgLocal("读取整组录音失败。"));
    };
    byId("cfSearch").oninput=()=>{rows();byId("cfRows").scrollTop=0;};
    for(const [button,field] of [["cfFiles","cfSelect"],["cfFolder","cfDirectory"]]){
      const input=byId(field);byId(button).onclick=()=>input.click();
      input.onchange=()=>{const files=Array.from(input.files);input.value="";attach(files).catch(()=>setMsgLocal("读取失败，请检查文件能否在浏览器打开。"));};
    }
    lock(true);
    try{
      try{await restore();}catch{setMsgLocal("无法读取浏览器存储。仍可浏览曲单或临时接入文件。");}
      try{await loadDisk();}catch{}
      try{await loadOnline();}catch{}    }finally{syncLibrary();lock(false);jump();}
  }
  window.CafeDesk={mount,openGroup,playableSets};
})();
