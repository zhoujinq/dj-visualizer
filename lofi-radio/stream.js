/* Cross-origin public-domain radio streams. Playback is native and does not depend on the disk copy. */
(() => {
  const mediaRoot="https://github.com/zhoujinq/dj-visualizer/releases/download/cc0-radio-v1/";
  const slots=[new Audio(),new Audio()];
  const bins=[1,2,3,4,5,6,7,8,10,12,15,18,22,26,32,39,47,57,69,83,101,122,147,178,215,260,315,381,461,558,675,817,1000];
  const envelope=new Map();
  function file(v) {
    if(!Number.isInteger(v.radio)||v.radio<1||v.radio>13)throw new Error("电台编号无效");
    return "lofi-"+String(v.radio).padStart(2,"0");
  }
  function spectrum(v){
    const key=file(v);
    if(envelope.has(key))return;
    while(envelope.size>=2)envelope.delete(envelope.keys().next().value);
    envelope.set(key,null);
    fetch("lofi-radio/levels/"+key+".bin").then(r=>r.ok?r.arrayBuffer():null).then(buf=>{
      if(buf?.byteLength===43200*32&&envelope.has(key))envelope.set(key,new Uint8Array(buf));
    }).catch(()=>{envelope.delete(key);});
  }
  // Release assets do not supply a Web Audio origin grant. Use separately measured 32-band data.
  let lastRate=0,binMap;
  function analyse(v,t,engine) {
    const data=envelope.get(file(v));
    if(!data || !Number.isFinite(t)){engine.freq.fill(0);engine.bf.fill(-100);return;}
    const rate=engine.ctx.sampleRate;
    if(lastRate!==rate){
      lastRate=rate;
      binMap=Array.from(engine.freq,(_,i)=>{
        const k=i*rate/24000;let j=0;
        while(j<31 && k>=bins[j+1])j++;
        return j;
      });
    }
    const f=Math.max(0,Math.min(43199,t*12)),offset=Math.floor(f)*32;
    const b=Math.min(offset+32,data.length-32),a=f-Math.floor(f);
    const gain=au.muted?0:au.volume;
    for(let i=0;i<binMap.length;i++){
      const band=binMap[i];
      const x=(data[offset+band]*(1-a)+data[b+band]*a)*gain;
      engine.freq[i]=Math.round(x*(i*rate/2048>12000?.2:1));
      if(i<engine.bf.length)engine.bf[i]=-100+x*70/255;
    }
    engine.time.fill(128);
  }
  function prime(v,preload) {
    let slot=slots.find(s=>s.dataset.track===v.bvid&&s.src&&!s.error);
    if(!slot) {
      slot=slots.find(s=>s!==au);
      slot.preload=preload?"metadata":"auto";
      slot.dataset.track=v.bvid;
      slot.src=mediaRoot+file(v)+".m4a";
    }
    if(!preload)slot.preload="auto";
    spectrum(v);return slot;
  }
  function select(v) {
    const next=(!LOCAL_FS && v.radio)?prime(v,false):graphAudio;
    if(au===next)return;
    const old=au;
    next.volume=old.volume;
    next.muted=old.muted;
    au=next;
    old.pause();
    if(old._url){URL.revokeObjectURL(old._url);old._url="";}
    old.removeAttribute("src");old.load();delete old.dataset.track;
    clearTimeout(streamGuard);streamKey="";
    clearStall();resetBeat();
  }
  window.PublicStream={slots,analyse,select,prime};
})();