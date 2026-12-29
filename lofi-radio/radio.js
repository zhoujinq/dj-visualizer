/* Local, already mixed CC0 recordings. No streaming services or accounts involved. */
(() => {
  const hours=window.RADIO_HOURS;
  if(!Array.isArray(hours)||!hours.length) return;
  const id=s=>document.getElementById(s);
  const localFiles=new Map();
  const queueKey=v=>v.bvid;
  for (const v of hours) {
    // Preserve station IDs and the original Lo-Fi search label across the rename.
    const original=v.title;
    v.title=original.replace(/^Lo-Fi /,"CC0 电台 ");
    v.keywords=[original,"lo-fi","lofi",...v.cues.map(c=>c.title+" "+c.artist)].join("\n").toLowerCase();
  }
  function init(){
    if(id("allRadio").dataset.ready)return;
    id("allRadio").hidden=false;
    id("allRadio").dataset.ready="true";
    id("allRadio").onclick=()=>select("radio");
    id("rcClose").onclick=()=>id("radioCues").close();
    id("radioCues").addEventListener('click',e=>{
      if(e.target===id("radioCues"))id("radioCues").close();
    });
    if(location.hash==="#radio"||/^#yunfei(?:-12|-110)?$/.test(location.hash))S.cat="radio";
    else if(location.hash==="#lofi")S.cat="lofi";
    window.addEventListener("hashchange",()=>{
      if (location.hash==="#radio"||location.hash==="#lofi")select(location.hash.slice(1));
    });
  }
  function select(cat){
    S.cat=cat;S.q="";id("q").value="";
    S.themeAuto=true;try{localStorage.setItem("dj.themeAuto","1");}catch{/* 存不了也继续切换 */}
    setTheme("lofi",true,true);renderChans();renderList();id("list").scrollTop=0;
  }
  function fits(v,category){
    if(category==="radio")return !!v.radio;

    return v.cat===category;
  }
  // Hold at most the current and the next compressed hour. Never decode an hour into a PCM buffer.
  function read(v){
    const name=queueKey(v);
    if(!/^CC0-LoFi-\d\d$/.test(name))return Promise.reject(new Error("未知的本地节目"));
    if(localFiles.has(name))return localFiles.get(name);
    const address=new URL("./audio/"+name+"/hour.m4a",location.href);
    if(address.origin!==location.origin || !['127.0.0.1','localhost','[::1]'].includes(address.hostname))
      return Promise.reject(new Error("请从桌面 DJ 听歌启动本地播放器"));
    for(const key of [...localFiles.keys()]){
      if(localFiles.size<2)break;
      if(key!==S.cur?.bvid)localFiles.delete(key);
    }
    const pending=fetch(address,{mode:"same-origin",redirect:"error"}).then(async res=>{
      if(!res.ok)throw new Error("无法读取本地节目 "+name);
      const content=await res.blob();
      if(content.size<1000000)throw new Error("节目文件不完整");
      return content.type==="audio/mp4"?content:content.slice(0,content.size,"audio/mp4");
    }).catch(e=>{if(localFiles.get(name)===pending)localFiles.delete(name);throw e;});
    localFiles.set(name,pending);
    return pending;
  }
  let upcoming="";
  function tick(){
    const v=S.cur;
    if (!v?.radio || loadedBvid!==v.bvid || !au.src)return;
    const sec=au.currentTime;
    let idx=0;
    while (idx+1<v.cues.length && v.cues[idx+1].cue<=sec)idx++;
    const t=v.cues[idx],text=(idx+1)+"/"+v.cues.length+"  ·  "+t.title+" — "+t.artist;
    if(id("nowSt").textContent!==text)id("nowSt").textContent=text;
    if(v.seconds-sec>40){upcoming="";return;}
    if(S.mode!=="list"||upcoming===v.bvid)return;
    upcoming=v.bvid;
    const a=listForNav(),at=a.findIndex(x=>x.bvid===v.bvid);
    const nextHour=a[(at+1)%a.length];
    if(nextHour?.radio&&nextHour!==v){
      if(LOCAL_FS)read(nextHour).catch(()=>{upcoming="";});
      else PublicStream.prime(nextHour,true);
    }
  }
  function details(v){
    id("rcHeading").textContent=v.title;
    id("rcDetail").textContent=v.cues.length+" 首  /  60:00  /  点曲名跳播";
    const body=id("rcBody");body.replaceChildren();
    for (const [i,t] of v.cues.entries()){
      const el=document.createElement("div");
      const a=document.createElement("button");
      a.className="rcJump";
      const time=document.createElement("span");
      time.textContent=fmt(t.at);
      const name=document.createElement("span");name.textContent=t.title;
      const author=document.createElement("a");author.textContent=t.artist+" ↗";
      author.href=t.url;author.rel="noreferrer noopener";author.target="_blank";
      author.title="查看曲目来源与 CC0 声明";
      a.append(time,name);
      a.onclick=()=>{
        id("radioCues").close();
        if(innerWidth<=860){id("lib").classList.remove("open");syncLibBtn();}
        if(S.cur?.bvid===v.bvid&&loadedBvid===v.bvid&&au.src){
          au.currentTime=t.at;initAudio();A.ctx.resume();au.play().catch(()=>play(v,t.at));
        }else play(v,t.at);
      };
      if(S.cur?.bvid===v.bvid&&curTime()>=t.cue&&curTime()<(v.cues[i+1]?.cue??3600))el.className="highlight";
      el.append(a,author);body.append(el);
    }
    const modal=id("radioCues");modal.showModal();body.scrollTop=0;
    body.querySelector(".highlight")?.scrollIntoView({block:"center"});
  }
  function decorate(el,v){
    const text=el.querySelector(".m");text.textContent="60:00 · "+v.cues.length+" 首";
    text.style.color="var(--ink-2)";
    const b=document.createElement("button");
    b.type="button";b.className="rcIndex";b.textContent="曲目";
    b.setAttribute("aria-label","查看 "+v.title+" 的曲目");
    b.onclick=e=>{e.stopPropagation();details(v);};
    el.insertBefore(b,el.querySelector(".fav"));
  }
  window.LoRadio={init,hours,fits,tick,read,decorate};
})();