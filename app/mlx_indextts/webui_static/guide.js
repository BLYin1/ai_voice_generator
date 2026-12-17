"use strict";

// This module never uses the guide as a speaker reference.
let capturingGuide = false;

function bindGuideAudio(prefix, accept) {
  const $=id=>document.getElementById(prefix+"-"+id);
  const L=(zh,en)=>uiLanguage==="zh"?zh:en;
  const file=$("file"),record=$("record"),cancel=$("cancel"),status=$("status");
  let recorder, original, stream, interval, cancelled=false;
  function error(message) {status.textContent=message;status.className="hint error";}
  async function submit(f) {
    if(!f?.size || f.size>state.options.referenceLimit)
      return error(L("请选择 16 MB 以内的录音。","Choose audio up to 16 MB."));
    status.className="hint";
    status.textContent=L("正在本机识别示范音频…","Recognizing guide locally…");
    try {await accept(f);}
    catch(e) {error(e.message);}
  }
  function reset() {
    clearInterval(interval);
    stream?.getTracks().forEach(t=>t.stop());
    stream=null;recorder=null;capturingGuide=false;
    record.textContent=original; record.classList.remove("recording");
    cancel.hidden=true;
    updateControls();
  }
  $("upload").onclick=()=>{if(!capturingGuide && !state.busy) file.click();};
  file.onchange=()=>{
    const f=file.files[0];file.value="";
    if(f) submit(f);
  };
  cancel.onclick=()=>{cancelled=true;if(recorder?.state==="recording") recorder.stop();};
  record.onclick=async()=>{
    if(recorder?.state==="recording"){recorder.stop();return;}
    if(capturingGuide || state.busy || timing.editing) return;
    if(!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder)
      return error(L("浏览器无法使用麦克风，请上传示范音频。","Microphone unavailable. Upload a guide."));
    original=record.textContent; cancelled=false;capturingGuide=true;
    status.className="hint";status.textContent=L("请允许使用麦克风。","Please allow microphone access.");
    updateControls();
    try {
      stream=await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,autoGainControl:false,
        echoCancellation:false,noiseSuppression:false}});
      const type=["audio/webm;codecs=opus","audio/ogg;codecs=opus","audio/mp4"].find(t=>MediaRecorder.isTypeSupported(t));
      recorder=new MediaRecorder(stream,type?{mimeType:type}:{});
      const chunks=[], start=Date.now();
      recorder.ondataavailable=e=>{if(e.data.size) chunks.push(e.data);};
      recorder.onerror=()=>{cancelled=true;reset();error(L("录音失败，请检查麦克风。","Recording failed."));};
      recorder.onstop=()=>{
        const type=chunks[0]?.type||"audio/webm";
        reset();
        if(cancelled){status.textContent=L("已取消录音。","Recording cancelled.");return;}
        const suffix=type.includes("mp4")?"m4a":type.includes("ogg")?"ogg":"webm";
        submit(new File(chunks,"guide."+suffix,{type}));
      };
      recorder.start(500);
      record.classList.add("recording");cancel.hidden=false;updateControls();
      record.textContent=prefix==="drive"?L("停止并合成","Stop and synthesize"):L("停止并套用","Stop and apply");
      const tick=()=>{
        const elapsed=Math.floor((Date.now()-start)/1000);
        status.textContent=L("正在录音 ","Recording ")+elapsed+" / 120 s";
        if(elapsed>=119 && recorder.state==="recording")recorder.stop();
      };
      tick();interval=setInterval(tick,300);
    } catch(e) {reset();error(L("无法录音。请检查麦克风权限或上传文件。","Check microphone permissions or upload audio."));}
  };
  window.addEventListener("pagehide",()=>{if(stream){cancelled=true;reset();}});
}

function createGuideStrip(choose) {
  const $=id=>document.getElementById(id);
  const L=(zh,en)=>uiLanguage==="zh"?zh:en;
  const strip=$("guide-strip");
  let current=null,active=-1;
  function focus(idx) {
    strip.children[active]?.setAttribute("aria-pressed","false");
    active=idx;
    const row=current?.rows[idx],item=strip.children[idx];
    if(!item || !row){
      $("guide-word").textContent=L("该字未对齐。可点上方参考字查看实测数据。","Unmatched. Click a guide word for measurements.");
      return;
    }
    item.setAttribute("aria-pressed","true");
    const rect=item.getBoundingClientRect(),view=strip.getBoundingClientRect();
    if(rect.left<view.left || rect.right>view.right)strip.scrollLeft+=rect.left-view.left-view.width/2+rect.width/2;
    const parts=["「"+row.word+"」",row.ms+" ms",L("后停顿 ","Pause ")+row.gap+" ms",row.db+" dB"];
    if(row.track) {
      const hz=row.track.map(p=>p[1]);
      parts.push(Math.round(Math.min(...hz))+"–"+Math.round(Math.max(...hz))+" Hz");
      parts.push(...row.points.slice(1).map(([at,level],i)=>{
        const delta=Math.round((level-row.points[i][1])*100)/100;
        return (at-row.points[i][0])+"% "+(delta>0?"↗ +":delta<0?"↘ ":"→ ")+delta+L(" 半音"," st");
      }));
    } else parts.push(L("有声段不足，保留原调","Insufficient voicing"));
    $("guide-word").textContent=parts.join("  ·  ");
  }
  function show(guide,target) {
    for(const id of ["guide-view","guide-apply","guide-clear","guide-preview"]) $(id).hidden=!guide;
    if(!guide){current=null;active=-1;strip.replaceChildren();return;}
    if(current!==guide){
      current=guide;active=-1;
      const rows=guide.rows, hz=rows.flatMap(r=>(r.track||[]).map(p=>p[1]));
      let low=Infinity, high=0;
      for(const f of hz){low=Math.min(low,f); high=Math.max(high,f);}
      if(!hz.length) low=0;
      const count=guide.mapping.filter(i=>i>=0).length;
      $("guide-info").textContent=(guide.origin==="audio"?L("示范录音","Guide"):L("原参考","Reference"))+
        L(" · 对齐 "," · Matched ")+count+"/"+guide.mapping.length+
        (hz.length?" · "+Math.floor(low)+"–"+Math.ceil(high)+" Hz":"")+
        L(" · 点字看升降，横向滚动查看全句"," · Click a word for details");
      const frag=document.createDocumentFragment();
      rows.forEach((row,j)=>{
        const node=document.createElement("button"),idx=guide.mapping.indexOf(j);
        node.type="button";node.setAttribute("aria-pressed","false");
        node.className="guide-unit"+(idx<0?" unmatched":"");
        node.title=row.word+" · "+row.ms+" ms"+(idx<0?L(" · 未对齐"," · Unmatched"):"");
        node.style.width=Math.min(160,Math.max(56,row.ms*.31))+"px";
        node.style.marginRight=Math.min(52,row.gap*.13)+"px";
        const canvas=document.createElement("canvas"),label=document.createElement("span");
        canvas.width=320;canvas.height=108;
        const ctx=canvas.getContext("2d");
        if(row.track) {
          ctx.beginPath();
          for(const [ms,hz] of row.track)ctx.lineTo(ms/row.ms*318+1,96-(hz-low)*84/Math.max(high-low,5));
          ctx.lineWidth=5;ctx.lineJoin="round";ctx.lineCap="round";ctx.strokeStyle="#007d72";ctx.stroke();
        }
        label.textContent=row.word;
        node.append(canvas,label);
        node.onclick=()=>{if(idx>=0)choose(2*idx+1);focus(j);};
        frag.append(node);
      });
      strip.replaceChildren(frag);
    }
    focus(guide.mapping[target]??-1);
  }
  return {show};
}
