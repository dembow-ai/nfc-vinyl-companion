#!/usr/bin/env python3
"""Build /bpm/ — standalone mic + tap tempo page.

All DSP lives in static/tempo.js, shared with the sleeve overlay, so there is one
estimator, one set of octave rules, and one place to fix a bug.
"""

PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#08080b">
<title>Tempo — vinyl crate</title>
<style>
:root{
  --bg:#08080b; --card:#0c0c11; --ink:#f3f1eb;
  --ink2:rgba(243,241,235,.62); --ink3:rgba(243,241,235,.30);
  --ok:#6de3a8; --warn:#e3a86d;
  --mono:ui-monospace,"SF Mono",SFMono-Regular,Menlo,monospace;
  --pad:20px;
}
*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent}
html,body{background:var(--bg);color:var(--ink)}
body{font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",Arial,sans-serif;
  -webkit-font-smoothing:antialiased;min-height:100dvh;display:flex;justify-content:center;
  padding-top:env(safe-area-inset-top);padding-bottom:env(safe-area-inset-bottom)}
.page{width:100%;max-width:430px;background:var(--card);display:flex;flex-direction:column;
  min-height:100dvh;padding:22px var(--pad) calc(20px + env(safe-area-inset-bottom))}
@media (min-width:520px){body{padding:28px 16px;align-items:flex-start}
  .page{min-height:auto;border-radius:26px;box-shadow:0 40px 100px -40px #000,0 0 0 1px rgba(255,255,255,.06)}}

.top{display:flex;justify-content:space-between;align-items:baseline;
  font:500 9px/1 var(--mono);letter-spacing:.16em;color:var(--ink3);text-transform:uppercase}
.top a{color:var(--ink3);text-decoration:none}

.read{display:flex;align-items:baseline;gap:10px;margin:34px 0 6px}
.num{font:600 64px/.85 var(--mono);letter-spacing:-.05em;font-variant-numeric:tabular-nums}
.num.dim{color:rgba(243,241,235,.18)}
.num.locked{color:#6de3a8}
.num.prov{color:#e3a86d}
.unit{font:500 11px/1 var(--mono);letter-spacing:.18em;color:var(--ink3)}
.pct{font:500 11px/1 var(--mono);letter-spacing:.06em;color:var(--ink3);margin-left:auto;
  font-variant-numeric:tabular-nums;transition:color .2s}
.pct.good{color:#6de3a8}.pct.mid{color:#e3a86d}.pct.low{color:rgba(243,241,235,.34)}

.conf{margin-top:14px;height:2px;background:rgba(255,255,255,.08);border-radius:2px;overflow:hidden}
.conf i{display:block;height:100%;width:0%;background:var(--ok);transition:width .25s,background .25s}
/* the class lands on the bar itself, so the rule names the bar: an ".conf
   .scanning i" descendant selector would never match it */
.conf i.scanning{width:100%!important;background:linear-gradient(90deg,
  rgba(243,241,235,0) 0%, rgba(243,241,235,.35) 45%, rgba(243,241,235,.5) 50%,
  rgba(243,241,235,.35) 55%, rgba(243,241,235,0) 100%);
  background-size:220% 100%;animation:scan 1.15s linear infinite}
@keyframes scan{from{background-position:120% 0}to{background-position:-120% 0}}
.state{margin-top:10px;font:500 9px/1.5 var(--mono);letter-spacing:.13em;color:var(--ink3);
  text-transform:uppercase;min-height:14px}

.acts{display:flex;gap:10px;margin-top:26px}
.act{flex:1;min-height:52px;border:0;border-radius:13px;cursor:pointer;appearance:none;
  font:500 10px/1 var(--mono);letter-spacing:.14em;text-transform:uppercase;
  transition:background .16s,transform .1s,color .16s}
.act:active{transform:scale(.985)}
.act.primary{background:rgba(243,241,235,.94);color:#08080b}
.act.primary.on{background:var(--ok);color:#06120c}
.act.ghost{background:rgba(255,255,255,.06);color:var(--ink2)}

.tapzone{flex:1;margin-top:22px;border-radius:16px;background:rgba(255,255,255,.035);
  display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;
  min-height:150px;cursor:pointer;user-select:none;transition:background .12s}
.tapzone:active{background:rgba(255,255,255,.09)}
.tapzone .big{font:500 11px/1 var(--mono);letter-spacing:.2em;color:var(--ink2);text-transform:uppercase}
.tapzone .sub{font:500 8.5px/1 var(--mono);letter-spacing:.14em;color:var(--ink3)}
.bars{display:flex;gap:3px;align-items:flex-end;height:22px;margin-top:4px}
.bars i{width:3px;background:rgba(243,241,235,.35);border-radius:1px;height:3px}

.foot{margin-top:auto;padding-top:18px;font:500 8px/1.5 var(--mono);letter-spacing:.11em;
  color:var(--ink3);text-transform:uppercase}
</style></head>
<body>
<div class="page">
  <div class="top"><span>tempo · tap or listen</span><a href="/">crate</a></div>

  <div class="read">
    <span class="num dim" id="num">—</span>
    <span class="unit">BPM</span><span class="pct" id="pct">—</span>
  </div>
  <div class="conf"><i id="conf"></i></div>
  <div class="state" id="state">no signal</div>

  <div class="acts">
    <button class="act primary" id="listen">Listen</button>
    <button class="act ghost" id="reset">Reset</button>
  </div>

  <div class="tapzone" id="tap">
    <span class="big">tap the beat</span>
    <span class="sub" id="tapinfo">0 taps</span>
    <div class="bars" id="bars"></div>
  </div>

  <div class="foot">mic never leaves the device · audio is analysed in-page only</div>
</div>
<script src="/tempo.js"></script>
<script>
const numEl=document.getElementById("num"), confEl=document.getElementById("conf"),
      stateEl=document.getElementById("state"), listenEl=document.getElementById("listen"),
      resetEl=document.getElementById("reset"), tapEl=document.getElementById("tap"),
      tapInfo=document.getElementById("tapinfo"), barsEl=document.getElementById("bars"),
      pctEl=document.getElementById("pct");

function paint(kind, bpm, conf, extra){
  const isLocked = kind==="locked";
  const isProv = kind==="provisional";
  const isTap = kind==="tap";
  const settled = isLocked || isTap;

  numEl.classList.toggle("locked", isLocked);

  /* Digits are a promise, exactly as on the sleeve: until a reading has
     settled, show nothing rather than a number that is about to change. */
  if ((settled || isProv) && bpm != null && isFinite(bpm)){
    numEl.textContent=(Math.round(bpm*10)/10).toFixed(1);
    numEl.classList.remove("dim");
    numEl.classList.toggle("prov", isProv);
  } else {
    numEl.textContent="—";
    numEl.classList.add("dim");
    numEl.classList.remove("prov");
  }

  confEl.classList.toggle("scanning", !settled && kind!=="stopped" && kind!=="error");
  if (settled){
    confEl.style.width=Math.round(Math.min(1,conf)*100)+"%";
    confEl.style.background="var(--ok)";
  } else {
    confEl.style.width="0%"; confEl.style.background="";
  }

  /* the percentage is part of the promise, so it only appears with a number */
  if ((settled || isProv) && typeof conf==="number" && isFinite(conf)){
    const p=Math.round(conf*100);
    pctEl.textContent=p+"%";
    pctEl.className="pct "+(isProv ? "mid" : p>=80 ? "good" : p>=55 ? "mid" : "low");
  } else {
    pctEl.textContent="—"; pctEl.className="pct";
  }

  if (kind==="listening") stateEl.textContent="listening… hold still";
  else if (kind==="provisional") stateEl.textContent="two candidates · best guess";
  else if (kind==="settling") stateEl.textContent="finding the beat…";
  else if (kind==="locked") stateEl.textContent="locked";
  else if (kind==="unlocked") stateEl.textContent="confidence fell · re-listening";
  else if (kind==="slow") stateEl.textContent="too slow to listen · keep this tab in front";
  else if (kind==="weak") stateEl.textContent="weak signal · keep it playing";
  else if (kind==="tap"){
    tapInfo.textContent=(extra||0)+(extra===1?" tap":" taps");
    stateEl.textContent=extra>1 ? "tap · median of "+(extra-1)+" intervals" : "tap again";
  }
  else if (kind==="stopped") stateEl.textContent="stopped";
  else if (kind==="error") stateEl.textContent=extra || "microphone unavailable";
}

const mic=Tempo.mountMic({onState:paint});
const tap=Tempo.mountTap({onState:paint});

listenEl.onclick=async()=>{
  if (mic.listening){ mic.stop(); listenEl.textContent="Listen"; listenEl.classList.remove("on"); return; }
  stateEl.textContent="requesting microphone…";
  try{ await mic.start(); listenEl.textContent="Stop"; listenEl.classList.add("on"); }
  catch(e){
    const why = e && e.name === "BlockedError" ? "audio blocked · tap listen again"
              : e && e.name === "NotAllowedError" ? "blocked · allow microphone in settings"
              : e && e.name === "NotFoundError"  ? "no microphone found"
              : "microphone unavailable";
    paint("error", null, 0, why);
  }
};
tapEl.onclick=()=>{ tap.tap(); pulse(); };
resetEl.onclick=()=>{
  tap.reset(); mic.stop();
  numEl.textContent="—"; numEl.classList.add("dim"); numEl.classList.remove("prov");
  confEl.classList.remove("scanning");
  confEl.style.width="0%"; stateEl.textContent="no signal";
  tapInfo.textContent="0 taps"; barsEl.innerHTML="";
  listenEl.textContent="Listen"; listenEl.classList.remove("on");
};

let pulseT=0;
function pulse(){
  pulseT=performance.now();
  barsEl.innerHTML="";
  for(let i=0;i<12;i++){
    const b=document.createElement("i");
    b.style.height=(3+Math.round(19*Math.abs(Math.sin(i*1.7))*(1-(i/14))))+"px";
    barsEl.appendChild(b);
  }
}
setInterval(()=>{ if(performance.now()-pulseT>380) barsEl.innerHTML=""; },200);
</script>
</body></html>
"""


def build(dist):
    import os
    d = os.path.join(dist, "bpm")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "index.html"), "w") as f:
        f.write(PAGE)
    return d
