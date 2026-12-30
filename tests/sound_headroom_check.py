#!/usr/bin/env python3
"""听感输出防削波回归测试。用法：python tests/sound_headroom_check.py"""
import json
import math
import os
import shutil
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "fx.js").read_text(encoding="utf-8")

RENDER = r"""
async (source) => {
 const sr = 48000;
 async function render(mode, kind, opts = {}) {
   const length = sr * 2;
   const ctx = new OfflineAudioContext(2, length, sr);
   const buf = ctx.createBuffer(2, length, sr);
   for (let c = 0; c < 2; c++) {
     const d = buf.getChannelData(c);
     for (let i = 0; i < length; i++) {
       const t = i / sr;
       if (kind === 'loud') d[i] = 0.65*Math.sin(2*Math.PI*80*t) + 0.34*Math.sin(2*Math.PI*1000*t) + (c ? .08 : 0)*Math.sin(2*Math.PI*10000*t);
       else if (kind === 'quiet') d[i] = opts.freq ? .1*Math.sin(2*Math.PI*opts.freq*t) : .2*Math.sin(2*Math.PI*80*t)+.1*Math.sin(2*Math.PI*1000*t);
     }
   }
   const src=ctx.createBufferSource(); src.buffer=buf;
   const an=ctx.createAnalyser(), ban=ctx.createGain(); ban.gain.value=0;
   src.connect(an); an.connect(ctx.destination); ban.connect(ctx.destination);
   const media=Object.assign(new EventTarget(),{paused:false,ended:false,muted:!!opts.muted,volume:opts.volume??1});
   const active=media;
   const graph=opts.remote ? new EventTarget() : media;
   const env={DJBridge:{A:{ctx,src,an,ban},graphAudio:graph,slots:opts.remote?[media]:[],au:()=>active,initAudio:()=>{},lsGet:()=>mode,lsSet:()=>{}}};
   const doc={getElementById:()=>null,querySelectorAll:()=>[]};
   let created=0;
   for(const key of ['createGain','createBiquadFilter','createConvolver','createBufferSource','createDynamicsCompressor','createWaveShaper','createDelay']){
     const original=ctx[key].bind(ctx);
     ctx[key]=(...args)=>{created++;return original(...args);};
   }
   let seed=12345;
   const random=Math.random;
   Math.random=()=>{seed=(seed*1664525+1013904223)>>>0;return seed/4294967296;};
   try {
     new Function('window','document',source)(env,doc);
     env.DJFxInstall();
   } finally { Math.random=random; }
   if(opts.noCrackle) env.DJSound.state().crackleNode.disconnect();
   const initialNodes=created;
   if(opts.stop){
     ctx.suspend(281*128/sr).then(()=>{
       if(opts.stop==='pause') media.paused=true;
       if(opts.stop==='mute') media.muted=true;
       if(opts.stop==='volume') media.volume=0;
       media.dispatchEvent(new Event(opts.stop==='pause'?'pause':'volumechange'));
       setTimeout(()=>ctx.resume(),30);
     });
   }
   if(opts.switches){
     ['vinyl','bass','hall','flat'].forEach((m,i)=>{
       ctx.suspend((281+i*94)*128/sr).then(()=>{env.DJSound.set(m,false);ctx.resume();});
     });
   }
   src.start();
   const out=await ctx.startRendering();
   let peak=0, over=0, sum=0, tail=0, count=0;
   const re=[0],im=[0];
   for(let i=Math.floor(sr*.5);i<length;i+=1024){
     let bp=0;
     for(let c=0;c<2;c++){
       const d=out.getChannelData(c);
       for(let j=i;j<Math.min(length,i+1024);j++){
         if(!Number.isFinite(d[j])) throw new Error('Non-finite audio sample');
         bp=Math.max(bp,Math.abs(d[j]));
         if(j>=sr*1.5) tail=Math.max(tail,Math.abs(d[j]));
       }
     }
     peak=Math.max(peak,bp);if(bp>1)over++;
   }
   const d=out.getChannelData(0);
   let early=0;
   for(let i=Math.floor(sr*.5);i<Math.floor(sr*.75);i++)early+=d[i]*d[i];
   for(let i=sr*.5;i<length;i++){
     sum+=d[i]*d[i];count++;
     if(opts.freq){
       re[0]+=d[i]*Math.cos(2*Math.PI*opts.freq*i/sr);
       im[0]+=d[i]*Math.sin(2*Math.PI*opts.freq*i/sr);
     }
   }
   env.DJSound.set('bass',false);env.DJSound.set('vinyl',false);env.DJSound.set(mode,false);
   return {peak,over,rms:Math.sqrt(sum/count),tail,early:Math.sqrt(early/(sr*.25)),
           amplitude:2*Math.hypot(re[0],im[0])/count,leaked:created-initialNodes};
 }
 const result={loud:{},quiet:{},response:{},radio:{}};
 for(const m of ['flat','vinyl','bass','hall']){
   result.loud[m]=await render(m,'loud');
   result.quiet[m]=await render(m,'quiet');
   result.response[m]={};
   for(const f of [80,1000,10000]) result.response[m][f]=(await render(m,'quiet',{freq:f,noCrackle:true})).amplitude;
 }
 for(const v of [1,.5,.25,0]) result.radio[v]=await render('vinyl','silence',{remote:true,volume:v});
 for(const stop of ['pause','mute','volume']) result.radio[stop]=await render('vinyl','silence',{remote:true,stop});
 result.radio.muted=await render('vinyl','silence',{remote:true,muted:true});
 result.switches=await render('flat','loud',{switches:true});
 return result;
}
"""

with sync_playwright() as p:
    executable = os.environ.get("CHROME_BIN") or shutil.which("google-chrome") or shutil.which("chromium")
    browser = p.chromium.launch(**({"executable_path": executable} if executable else {}))
    try:
        page = browser.new_page()
        page.set_content("<!doctype html><html><body></body></html>")
        result = page.evaluate(RENDER, SOURCE)
    finally:
        browser.close()

for mode, data in result["loud"].items():
    assert data["peak"] <= 1.0 and data["over"] == 0, (mode, data)
    assert data["leaked"] == 0, (mode, data)
    assert result["quiet"][mode]["leaked"] == 0, (mode, result["quiet"][mode])

# 原声在正常电平下保持线性，不应被压缩。
expected_flat = math.sqrt((0.2**2 + 0.1**2) / 2)
assert abs(result["quiet"]["flat"]["rms"] - expected_flat) < 0.005, result["quiet"]["flat"]

fr = result["response"]
bass_boost = (fr["bass"]["80"] / fr["bass"]["1000"]) / (fr["flat"]["80"] / fr["flat"]["1000"])
assert bass_boost > 2, ("bass boost", bass_boost)
vinyl_high = (fr["vinyl"]["10000"] / fr["vinyl"]["1000"]) / (fr["flat"]["10000"] / fr["flat"]["1000"])
assert vinyl_high < 0.2, ("vinyl high-frequency roll-off", vinyl_high)

radio = result["radio"]
full = radio["1"]["rms"]
assert full > 0.003, radio
for volume in ["0.5", "0.25", "0"]:
    assert abs(radio[volume]["rms"] - full * float(volume)) < 1e-6, radio
for stop in ["pause", "mute", "volume"]:
    assert radio[stop]["early"] > 0.001, (stop, radio[stop])
    assert radio[stop]["tail"] < 1e-5, (stop, radio[stop])
assert radio["muted"]["peak"] == 0, radio["muted"]
assert result["switches"]["peak"] <= 1.0, result["switches"]
assert result["switches"]["leaked"] == 0, result["switches"]

print(json.dumps({
    "loud": result["loud"],
    "bass_relative_db": 20 * math.log10(bass_boost),
    "vinyl_10k_relative_db": 20 * math.log10(vinyl_high),
    "switches": result["switches"],
}, ensure_ascii=False, indent=2))
print("sound headroom: OK")
