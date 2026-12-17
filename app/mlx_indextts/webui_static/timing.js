"use strict";

const timing = (() => {
  const $ = id => document.getElementById(id);
  const L = (zh, en) => uiLanguage === "en" ? en : zh;
  let audioContext, currentClip;
  let doc, values, cuts, selected = 1, editing = false, changed = false;
  let nodes = [], previewNumber = 0, playing = -1, offsets = [];
  const url = () => "/api/jobs/" + doc.id;
  const copy = a => a.map(pair => pair.slice());
  const originalLength = i => (cuts[i] ?? doc.duration) - (cuts[i-1] ?? 0);
  const isGap = i => i % 2 === 0;
  const history = $("history");
  let edge = 1, effects = {}, undo = [], rangeBase = [], waitingEnd = false, activeTake = null;
  const bounds = () => [Math.min(selected,edge), Math.max(selected,edge)];
  const inRange = i => i >= Math.min(selected,edge) && i <= Math.max(selected,edge);
  const cueIndex = () => Math.max(selected,edge) + (isGap(selected) ? 0 : 1);
  const ceiling = i => isGap(i) ? Math.max(30000, originalLength(i)) : Math.max(3000, originalLength(i)*8);
  const floor = i => isGap(i) ? 0 : Math.ceil(originalLength(i)/2);
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi,x));
  const breathNames = {inhale:"吸气",exhale:"呼气",pant:"喘气"};
  const cueNames = {hum:"嗯",hesitate:"呃",sigh:"叹息",gasp:"惊呼",moan:"轻声呻吟",chuckle:"轻笑"};
  const cueLengths = {inhale:360,exhale:520,pant:740};
  const pitchArrows={rise:"↗",fall:"↘",dip:"↘↗",arch:"↗↘",wave:"↗↘↗",reverse:"↘↗↘",shout:"呐喊",oath:"宣誓",crest:"↗→↘",hold:"→",custom:"∿"};
  const endOfSentence=j=>j===doc.units.length-1 || /[。！？!?；;\n…]|\.(?:\s|\.)/.test(doc.marks[j]);
  function toneTargets() {
    const [a,b]=bounds();
    const mode=$("tone-scope").value;
    if (mode==="selection") return [b];
    if (mode==="all") return doc.units.flatMap((_,j)=>endOfSentence(j)?[2*j+1]:[]);
    let j=Math.floor(b/2);
    while (j<doc.units.length-1 && !endOfSentence(j)) j++;
    return [2*j+1];
  }
  function toneWarning(n) {
    return L(n+" 个字没有检测到足够的有声部分，仅应用时长等调整。可校准切点或改选相邻字。",
      n+" units lacked a voiced segment for pitch editing. Check the boundaries or select a nearby unit.");
  }
  function endingHint() {
    const mode=$("ending").value;
    $("ending-hint").textContent=mode==="natural" ?
      L("合成后也可以单独调整某个字或句尾。","Fine-tune a word or ending after synthesis.") :
      mode==="punctuation" ? L("问号拉长上扬，感叹号先扬后落，省略号平稳拖长。其余保留原调。","Questions rise, exclamations rise then fall, ellipses sustain. Other endings stay unchanged.") :
      mode==="lift" ? L("每句末字延长 200 毫秒并上扬 5 个半音。合成后可以微调。","Each ending extends by 200 ms and rises by 5 semitones. Fine-tune after synthesis.") :
      L("作用于每句末字，合成后可微调幅度、起点和长度。","Affects the last unit of each sentence. Fine-tune range, start and length after synthesis.");
  }
  let guide=null, stripView;
  function rangeForGuide() {
    if($("guide-scope").value==="all") return [0,doc.units.length];
    if(isGap(selected)) throw new Error(L("请先选中跟读的字或句子。","Select one or more words."));
    const [a,b]=bounds();
    return [(a-1)/2,(b+1)/2];
  }
  function guideHint(text,kind="") {
    $("guide-status").textContent=text;
    $("guide-status").className="hint "+kind;
  }
  function guideDefault() {
    guideHint(guide?L("绿色为实测，紫色为目标。自动跟读会限制过度变调和拉伸。点参考字可手动微调。","Green shows measured pitch. Purple is editable. Automatic matching limits extreme shifts and stretches."):
     L("直接上传或录制相同内容，自动套用读法。只读一段时请先选字并切换到选区。最长 120 秒、16 MB。","Upload or record matching audio. Select a range for partial readings. Up to 120 s / 16 MB."));
  }
  async function followGuide(mode, file=null) {
    if(!doc || editing || state.busy || capturingGuide)return;
    let lo,hi;
    try { [lo,hi]=rangeForGuide(); }
    catch(e){guideHint(e.message,"error");return;}
    stop();stopPreview();monitor.pause();lock(true);
    guideHint(L("正在本机对齐字音、分析音高和强弱…","Aligning words and measuring pitch locally…"));
    try {
      const data={source:mode,lo,hi,apply:mode!=="reference",rhythm:$("guide-rhythm").checked,
        strength:Number($("guide-strength").value)};
      if(file)data.recording=await referencePayload({kind:"upload",file});
      const result=await requestJSON(url()+"/guide",post({...data,guide}));
      checkpoint();
      guide=result.guide;
      if(result.applied){values=result.values;effects=result.expressions;}
      $("tone-scope").value="selection";
      const first=guide.mapping.findIndex((v,i)=>v>=0 && i>=lo && i<hi);
      if($("guide-scope").value==="all" && first>=0) selected=edge=first*2+1;
      draw();
      if(!result.reliable)guideHint(L("示范与所选内容不够匹配，已显示实测曲线，保留现有读法。请检查跟读范围。","Guide mismatch. Showing measurements without changing the voice."),"error");
      else if(!result.applied)guideHint(L("已读取原参考，点「套用参考读法」即可跟随读法。","Loaded the source. Apply to follow it."));
      else guideHint(L("已套用 "+result.count+"/"+(hi-lo)+" 个字词的语调。未匹配或无稳定音高的字保留原调。可逐字微调或撤销。",
        "Applied pitch to "+result.count+"/"+(hi-lo)+" units. Unmatched or unvoiced units retain their pitch."),"ok");
    } catch(e){guideHint(e.message,"error");}
    finally{lock(false);}
  }
  function bindGuide() {
    stripView=createGuideStrip(i=>{$("tone-scope").value="selection";select(i);});
    bindGuideAudio("guide",file=>followGuide("upload",file));
    bindGuideAudio("drive",async file=>{
      try {await run("generate",false,null,file);}
      finally {$("drive-status").textContent=L("音频驱动使用当前选择的音色，自动识别示范内容和读法。","Audio input uses the selected voice and the guide delivery.");}
    });
    $("guide-strength").oninput=()=>{$("guide-amount").textContent=$("guide-strength").value+"%";};
    $("guide-reference").onclick=()=>followGuide("reference");
    $("guide-apply").onclick=()=>followGuide("current");
    $("guide-clear").onclick=()=>{
      if(!guide || capturingGuide)return;
      checkpoint();guide=null;draw();guideDefault();
    };
    $("guide-preview").onclick=()=>{
      try {const [lo,hi]=rangeForGuide(); listen(false,[lo*2+1,hi*2-1],{},"guide-preview");}
      catch(e){guideHint(e.message,"error");}
    };
  }
  let graph;
  function describePitch() {
    if(!doc || isGap(selected)) return;
    const idx=toneTargets().at(-1), extra=effects[idx]?.tone?.extra||0;
    const base=values[idx][0]-extra;
    const target=clamp(base+Number($("tone-extra").value),floor(idx),ceiling(idx));
    const long=target>2*originalLength(idx) && !effects[idx]?.take;
    $("tone-hint").textContent="「"+title(idx)+"」 "+base+" → "+target+" ms  ·  "+
      (long?L("已超过原字时长的两倍。若有重复感，可缩短延长时间或改用更长的示范。",
        "Over twice the original duration. If it sounds repetitive, shorten the extension or use a longer guide."):
      L("曲线为目标走向。转折起点按有声部分计算，重复应用不累加。","Target contour over the voiced portion. Reapplying won't stack."));
  }
  function toneFields() {
    if(!doc || isGap(selected)) return;
    const targets=toneTargets(), target=targets.at(-1);
    $("tone-target").textContent=targets.length===1 ? "「"+title(target)+"」" : L(targets.length+" 处",targets.length+" endings");
    $("tone-clear").disabled=!targets.some(k=>effects[k]?.tone);
    const pos=(target-1)/2;
    graph.set(effects[target]?.tone,guide?.rows[guide.mapping[pos]]);
    stripView.show(guide,pos);
  }
  function updatePitch(data, k, levels, items) {
    const item={...items[k]};
    const original=clamp(levels[k][0]-(item.tone?.extra||0),floor(k),ceiling(k));
    levels[k][0]=original;
    delete item.tone;
    if(data) {
      const extra=Math.min(data.extra,ceiling(k)-original);
      levels[k][0]+=extra;
      item.tone={...data,extra};
    }
    if(Object.keys(item).length) items[k]=item;
    else delete items[k];
  }
  function stageTone(mode="edit"){
    if(!doc || isGap(selected) || editing) return false;
    if(mode==="edit" && (!$("tone-extra").value || !$("tone-extra").validity.valid)) {
      note(L("延长时间请输入 0 至 2000 的整数毫秒。","Use 0–2000 whole milliseconds."),"error");
      return false;
    }
    const targets=toneTargets();
    const data=mode==="clear" ? null : mode==="quick" ?
      {shape:"rise",steps:5,start:25,extra:200,natural:45,balance:true} : graph.read();
    const different=targets.some(k=>{
      const old=effects[k]?.tone;
      if (!data) return Boolean(old);
      if (!old) return true;
      return [...new Set([...Object.keys(data),...Object.keys(old)])].some(key=>JSON.stringify(data[key])!==JSON.stringify(old[key]));
    });
    if(different){
      checkpoint();stop();
      for(const k of targets){
        updatePitch(data,k,values,effects);
        paint(k);
      }
      const [a,b]=bounds();
      if(a===b) {
        $("time-range").value=values[a][0];$("time-number").value=values[a][0];
      } else {
        rangeBase=copy(values.slice(a,b+1));
        $("time-range").value=$("time-number").value=100;
        $("gain-range").value=$("gain-number").value=0;
      }
      $("tone-clear").disabled=!data;
      if(mode!=="edit") toneFields();
      summary();describePitch();
    }
    return true;
  }
  async function applyTone(mode) {
    if (!doc || isGap(selected) || editing) return;
    if (mode!=="before" && !stageTone(mode)) return;
    const targets=toneTargets(), last=targets.at(-1);
    let first=last;
    while (first>=3 && last-first<6 && !endOfSentence((first-3)/2)) first-=2;
    if(targets.length>1) note(L("已选 "+targets.length+" 处句尾，正在试听最后一处。","Previewing the last of "+targets.length+" endings."));
    if(mode==="before") {
      const sourceValues=copy(values), sourceItems=structuredClone(effects);
      for(const k of targets) updatePitch(null,k,sourceValues,sourceItems);
      await listen(false,[first,last],{values:sourceValues,expressions:sourceItems},"tone-before");
    } else {
      await listen(false,[first,last],{},"tone-apply");
    }
  }
  function setupTone() {
    graph=createPitchEditor({stage:()=>stageTone(), describe:describePitch});
    $("ending").onchange=endingHint;
    $("tone-scope").onchange=toneFields;
    $("tone-quick").onclick=()=>applyTone("quick");
    $("tone-clear").onclick=()=>applyTone("clear");
    $("tone-apply").onclick=()=>applyTone("edit");
    $("tone-before").onclick=()=>applyTone("before");
    endingHint();
  }
  function setEffect(i, value) {
    if (!value.stress) delete value.stress;
    if (!value.tone) delete value.tone;
    if (Object.keys(value).length) effects[i]=value;
    else delete effects[i];
  }
  function checkpoint() {
    if (!doc) return;
    undo.push({values:copy(values),cuts:cuts.slice(),effects:structuredClone(effects),selected,edge,guide,scope:$("tone-scope").value});
    if (undo.length>18) undo.shift();
    $("undo-step").disabled=false;
  }
  function stepBack() {
    if (!undo.length) return;
    stop();
    $("tone-scope").value=undo.at(-1).scope;
    ({values,cuts,effects,selected,edge,guide}=undo.pop());
    draw();guideDefault();
  }
  function effectName(i) {
    const e = effects[i] || {};
    const [kind,amount] = (e.label || "").split("|");
    const name = e.breath ? translate(breathNames[e.breath])+L(" · 合成"," · synth") : kind ? translate(emotionLabels[kind] || kind) : "";
    const pitch=e.tone ? pitchArrows[e.tone.shape]+(e.tone.extra ? " +"+e.tone.extra+"ms" : "") : "";
    return [pitch,name + (name && amount && !isGap(i) ? " "+amount+"%" : ""), e.stress ? L("重","Stress ")+e.stress+"%" : ""].filter(Boolean).join(" · ");
  }
  function setupLists() {
    const old = $("local-emotion").value || "happy";
    const previousCue = $("cue").value || "inhale";
    $("local-emotion").replaceChildren(...["happy","angry","sad","afraid","surprised","melancholic","disgusted","calm"]
      .map(k=>new Option(translate(emotionLabels[k]),k)));
    $("local-emotion").value=old;
    $("cue").replaceChildren(...Object.entries({...breathNames,...cueNames}).map(([v,label]) =>
      new Option(translate(label) + (cueNames[v] ? L(" · 音色合成"," · AI") : ""),v)));
    $("cue").value=previousCue;
  }


  function note(text = "", kind = "") {
    $("edit-result").textContent = text;
    $("edit-result").className = "hint " + kind;
  }
  function stop() {
    previewNumber++;
    if (currentClip) {
      currentClip.onended = null;
      currentClip.stop();
      currentClip.disconnect();
      currentClip = null;
    }
    $("guide-preview").classList.remove("listening");
    $("tone-before").classList.remove("listening");
    $("tone-apply").classList.remove("listening");
    $("preview-one").classList.remove("listening");
    $("preview-context").classList.remove("listening");
  }
  function confirmLeave() {
    return !changed || confirm(L("还有未保存的逐字调整。放弃这些修改吗？", "Discard unsaved timing changes?"));
  }
  function lock(busy) {
    editing = busy;
    $("timing-content").disabled = busy;
    controls();
    updateControls();
  }
  function controls() {
    history.disabled = editing || state.busy || capturingGuide;
    const canDrive=state.connected && currentModel() && state.reference && !editing && !state.busy;
    $("drive-upload").disabled=!canDrive || capturingGuide;
    $("drive-record").disabled=!canDrive || (capturingGuide && $("drive-cancel").hidden);
    $("guide-upload").disabled=state.busy || capturingGuide;
    $("guide-record").disabled=state.busy || (capturingGuide && $("guide-cancel").hidden);
    for(const id of ["guide-reference","guide-apply","guide-scope","guide-preview","guide-clear"]) $(id).disabled=capturingGuide || state.busy;
    $("import-btn").disabled = editing || state.busy || !state.connected || capturingGuide;
    $("follow").disabled = state.busy || editing;
    $("ending").disabled = state.busy || editing;
  }
  async function refreshHistory() {
    const { projects } = await requestJSON("/api/projects");
    history.replaceChildren(new Option(L("打开历史录音", "Open recording"), ""));
    for (const p of projects) {
      const stamp = new Date(p.updated).toLocaleString(uiLanguage === "zh" ? "zh-CN" : "en", {
        month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
      });
      history.add(new Option(stamp + " · " + p.voice + " · " + p.text, p.id));
    }
    history.value = doc?.id || "";
    history.hidden = !projects.length;
  }
  function clear() {
    stop();
    doc = null;guide=null;
    undo=[]; effects={}; waitingEnd=false; edge=1;
    nodes = [];
    changed = false;
    history.value = "";
    $("timing-empty").hidden = false;
    $("timing-content").hidden = true;
    $("download-mp3").hidden = true;
    $("correction").hidden = true;
    $("correct").setAttribute("aria-expanded", "false");
    note();
  }
  function describe() {
    const s = guide?.origin==="audio" ? null : doc.stats;
    const parts = [doc.forced ? L("中文逐字对齐", "CTC alignment") :
      L("匹配 " + doc.matched + "/" + doc.units.length + " 字词", doc.matched + "/" + doc.units.length + " matched")];
    if (s) {
      parts.push(s.source === "audio" ? (s.same ? L("同文跟读", "Same script") : L("参考节奏", "Reference")) :
        s.source === "mel" ? L("按音色声谱估算", "Estimated from NPZ") : L("按音量估算", "Energy estimate"));
      parts.push(L("约 " + s.rate + " 字/秒", "~" + s.rate + " units/s"));
      parts.push(L("建议 " + s.phrases + " 段", s.phrases + " phrases"));
      if (s.pause) parts.push(L("典型停顿 ", "Typical pause ") + s.pause + " ms");
    }
    if(guide?.origin==="audio")parts.push(L("音频示范 · 保留项目音色","Audio guide · project voice"));
    $("analysis").textContent = parts.join("  ·  ");
    $("use-suggestion").hidden = !doc.suggested || guide?.origin==="audio";
  }
  function title(i) {
    if (i === 0) return L("开头", "Lead-in");
    if (i === values.length-1) return L("结尾", "Tail");
    if (!isGap(i)) return doc.units[(i-1)/2];
    return doc.units[i/2-1] + " ↔ " + doc.units[i/2];
  }
  function dirty(i) {
    return JSON.stringify(effects[i] || {})!==JSON.stringify(doc.expressions?.[i] || {}) ||
      values[i][0] !== doc.values[i][0] || values[i][1] !== doc.values[i][1] ||
      cuts[i] !== doc.cuts[i] || cuts[i-1] !== doc.cuts[i-1];
  }
  function paint(i) {
    const node = nodes[i], [ms, gain] = values[i], gap = isGap(i);
    const db = (gain > 0 ? "+" : "") + gain;
    node.className = "unit" + (gap ? " gap" : "") + (gap && ms ? " pause" : "") + (dirty(i) ? " changed" : "");
    node.setAttribute("aria-pressed", String(inRange(i)));
    const extra=effectName(i);
    node.children[1].textContent=extra;
    node.children[1].hidden=!extra;
    node.classList.toggle("with-cue",gap && Boolean(extra));
    node.classList.toggle("inflected",Boolean(effects[i]?.tone));
    const middle = gap && i && i < values.length-1;
    node.firstChild.textContent = middle ? doc.marks[i/2-1].trim() || (ms ? "Ⅱ" : "·") : title(i);
    node.lastChild.textContent = ms + (gain ? " / " + db : "");
    node.title = title(i) + " · " + ms + " ms · " + db + " dB";
    if (extra) node.title+=" · "+extra;
    node.setAttribute("aria-label", node.title);
  }
  function fields() {
    const [a,b]=bounds(), i=selected, group=a!==b, gap=isGap(i), ms=originalLength(i);
    const words = group ? doc.units.slice((a-1)/2,(b+1)/2).join("") : title(i);
    $("selection").textContent = words;
    $("selection").title = words;
    $("source-info").textContent = group ?
      L(((b-a)/2+1)+" 个字词 · 按比例调整","Relative edits · "+((b-a)/2+1)+" units") :
      L("原声 ", "Source ") + ms + " ms · " + L("第 ", "#") + (i+1) + "/" + values.length;
    $("time-label").textContent = group ? L("时长 · %","Time · %") : L("时长 · ms","Time · ms");
    $("gain-label").textContent = group ? L("增减 · dB","Δ gain · dB") : L("强弱 · dB","Gain · dB");
    if (group) rangeBase=copy(values.slice(a,b+1));
    for (const id of ["time-range","time-number"]) {
      $(id).min = group ? 50 : floor(i);
      $(id).max = group ? 800 : ceiling(i);
      $(id).value = group ? 100 : values[i][0];
    }
    for (const id of ["gain-range","gain-number"]) $(id).value = group ? 0 : values[i][1];
    $("direct-voice").hidden = gap;
    toneFields();
    if(gap)stripView.show(guide,-1);
    let shownStress=0;
    for(let k=a;k<=b;k+=2) shownStress=Math.max(shownStress,effects[k]?.stress||0);
    $("stress").value = shownStress;
    $("stress-out").textContent = $("stress").value + "%";
    const [mode, intensity] = (effects[a]?.label || "").split("|");
    if (mode && Object.hasOwn(emotionLabels,mode)) {
      $("local-emotion").value=mode;
      $("local-strength").value=intensity || 75;
    }
    $("strength-out").textContent=$("local-strength").value+"%";
    $("cue-location").textContent=gap ? L("间隔语气","Cue in gap") : L("选区后语气","Cue after selection");
    $("clear-cue").hidden=!effects[cueIndex()];
    $("take-hint").textContent=effects[i]?.label==="参考吸气" ?
      L("这段吸气从参考录音的停顿中提取。请试听确认没有夹杂字音。","Extracted from a pause. Listen for any stray speech.") : gap ?
      L("可添加换气、合成语气词，或导入最长 12 秒的真人录音。时长和强弱可在上方微调。","Add breath, a vocal cue, or a recording up to 12 s. Adjust its duration and gain above.") :
      L("重音改变音高和力度。重新演绎使用本项目的音色，仅替换选区。转折处建议连读试听。","Stress shapes pitch and loudness. Re-perform only the selection with this project's voice. Listen in context.");
    $("cut-start").value = cuts[i-1] ?? 0;
    $("cut-end").value = cuts[i] ?? doc.duration;
    $("cut-start").disabled = i === 0;
    $("cut-end").disabled = i === values.length-1;
    $("correct").hidden=group || Boolean(effects[i]?.take);
    if ($("correct").hidden) {
      $("correction").hidden=true;
      $("correct").setAttribute("aria-expanded","false");
    }
    $("preview-one").hidden = gap && !effects[i];
    $("gap-hint").textContent = gap && !effects[i] ? L("纯静音可插入气息。","Add a breath to a silent gap.") : "";
    $("undo-selected").textContent=group ? L("还原选区","Reset range") : L("重置此项","Reset item");
  }
  function summary() {
    changed = guide!==(doc.guide||null) || values.some((_, i) => dirty(i));
    $("undo-step").disabled=!undo.length;
    $("apply-timing").disabled = $("undo-all").disabled = !changed;
    const length = (values.reduce((sum, pair) => sum + pair[0], 0) / 1000).toFixed(3);
    note((changed ? L("修改未保存，试听可听到新效果。保存后更新上方下载。", "Unsaved. Preview edits, then save to update downloads.") :
      L("点选字或间隔。数字为毫秒和增益 dB，绿色表示停顿。", "Select a word or gap. Figures show ms and gain (dB). Green indicates a pause.")) +
      "  " + L("总时长 ", "Duration ") + length + " s  " + doc.notes.join(" "));
  }
  function draw() {
    const fragment = document.createDocumentFragment();
    let group = fragment;
    nodes = [];
    for (let i=0; i<values.length; i++) {
      if (!isGap(i)) {
        group = document.createElement("span");
        group.className = "pair";
        fragment.append(group);
      }
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.index = i;
      const tag=document.createElement("small");
      tag.className="effect";
      button.append(document.createElement("b"), tag, document.createElement("small"));
      nodes.push(button);
      group.append(button);
      paint(i);
    }
    $("timeline").replaceChildren(fragment);
    fields();
    describe();
    summary();
  }
  function reset(use = "saved") {
    stop();
    if(use==="saved"){guide=doc.guide||null;guideDefault();}
    effects=use==="saved" ? structuredClone(doc.expressions || {}) : {};
    cuts = (use === "saved" ? doc.cuts : doc.initial).slice();
    values = copy(use === "suggestion" ? doc.suggested : doc.values);
    if (use === "original") values = values.map((_,i) => [originalLength(i),0]);
    draw();
  }
  function attach(project, lines = []) {
    const same = doc?.id === project.id;
    doc = project;
    if(!same){
      $("tone-scope").value=doc.guide?"selection":"sentence";
      $("guide-scope").value="all";
      $("guide-strength").value=85;$("guide-amount").textContent="85%";
      $("guide-rhythm").checked=true;
    }
    selected = same ? selected : 1;
    edge=same ? edge : 1;
    undo=[];
    waitingEnd=false;
    $("select-end").setAttribute("aria-pressed","false");
    $("timing-empty").hidden = true;
    $("timing-content").hidden = false;
    $("source-file").href = url() + "/original?download=1";
    $("download-mp3").href = url() + "/mp3?download=1&v=" + doc.revision;
    $("download-mp3").hidden = false;
    showUsedVoice(doc.voice);
    showWav(url() + "/file?v=" + doc.revision, lines);
    playing = -1;
    let t = 0;
    offsets = doc.values.map(pair => (t += pair[0]));
    reset();
    if (doc.toneMisses?.length) note(toneWarning(doc.toneMisses.length),"error");
    refreshHistory().catch(error => note(error.message, "error"));
  }
  async function open(id, lines) {
    stop();
    lock(true);
    try {
      const project = await requestJSON("/api/jobs/" + id + "/timing");
      if (!lines) {
        $("log-box").hidden = true;
        $("correction").hidden = true;
        $("correct").setAttribute("aria-expanded", "false");
      }
      attach(project, lines);
    } catch (error) {
      note(error.message, "error");
      history.value = doc?.id || "";
    } finally { lock(false); }
  }
  function select(i, extend=false) {
    if (!doc || i < 0 || i >= values.length || editing || capturingGuide) return;
    stop();
    const [oa,ob]=bounds();
    if (extend && !isGap(selected) && !isGap(i)) edge=i;
    else selected=edge=i;
    waitingEnd=false;
    $("select-end").setAttribute("aria-pressed","false");
    const [a,b]=bounds();
    for (let k=Math.min(oa,a);k<=Math.max(ob,b);k++) nodes[k].setAttribute("aria-pressed",String(k>=a && k<=b));
    fields();
    summary();
  }
  function sentence() {
    const pos = Math.min(doc.units.length-1,Math.floor(selected/2));
    const boundary=endOfSentence;
    let a=pos, b=pos;
    while (a>0 && !boundary(a-1)) a--;
    while (b<doc.units.length-1 && !boundary(b)) b++;
    select(2*a+1);
    select(2*b+1,true);
  }
  function setStress(value) {
    const [a,b]=bounds();
    for (let i=a;i<=b;i+=2) {
      const count=(b-a)/2+1;
      const scale=count<=2 ? 1 : .72+.28*Math.sin(Math.PI*(i-a+1)/(b-a+2))/
        Math.sin(Math.PI*(Math.floor((count-1)/2)+.5)/count);
      setEffect(i,{...effects[i],stress:Math.round(value*scale)});
      paint(i);
    }
    $("stress").value=value;
    $("stress-out").textContent=value+"%";
    summary();
  }
  async function placeAir(indices,kind,automatic) {
    stop();
    monitor.pause();
    stopPreview();
    let clips={};
    if (kind==="inhale") {
      lock(true);
      note(L("正在参考录音中寻找气息…","Looking for breaths in the reference…"));
      try {
        const result=await requestJSON(url()+"/breaths",{method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({revision:doc.revision,indexes:indices})});
        clips=result.clips;
      } catch(error) {
        note(error.message,"error");
        return;
      } finally { lock(false); }
    }
    checkpoint();
    for (const i of indices) {
      if (clips[i]) {
        setEffect(i,{take:clips[i].take,label:"参考吸气"});
        values[i]=[Math.max(values[i][0],clips[i].ms+55),0];
      } else {
        setEffect(i,{breath:kind});
        values[i]=[Math.max(values[i][0],automatic ? 255+(i*23)%110 : cueLengths[kind]),automatic ? -3 : 0];
      }
    }
    if (!automatic) select(indices[0]);
    draw();
    if (!automatic) await listen(true);
    else {
      const n=Object.keys(clips).length;
      note(L("已添加 "+indices.length+" 处换气，其中 "+n+" 处取自参考录音。可点选试听或撤销。",
        "Added "+indices.length+" breaths, including "+n+" from the reference. Preview or undo."));
    }
  }
  async function addAir() {
    const chosen=[];
    let last=0;
    for (let i=2;i<values.length-1;i+=2) {
      if (effects[i]) continue;
      const sentenceEnd=/[。！？!?；;\n…]/.test(doc.marks[i/2-1]);
      if ((sentenceEnd && i-last>=6 && values[i][0]>=130) ||
          (i-last>=22 && values[i][0]>=210)) {
        chosen.push(i);
        last=i;
      }
    }
    if (!chosen.length) return note(L("没有合适的长停顿。请点字间圆点手动添加。","No suitable pauses. Choose a gap to add a breath."));
    await placeAir(chosen,"inhale",true);
  }
  async function take(kind, file=null) {
    if (editing || state.busy) return;
    const cue=kind!=="emotion", [a,b]=cue ? [cueIndex(),cueIndex()] : bounds();
    if (Object.hasOwn(breathNames,kind)) {
      await placeAir([a],kind,false);
      return;
    }
    if (file && (!file.size || file.size>state.options.referenceLimit))
      return note(L("请选择 16 MB 以内的短录音。","Select a recording up to 16 MB."),"error");
    monitor.pause(); stopPreview(); stop();
    lock(true);
    let played=false;
    try {
      const body={revision:doc.revision,index:a,endIndex:b,emotion:$("local-emotion").value,
        intensity:Number($("local-strength").value)};
      if (cue) body.cue=kind;
      if (file) body.recording=await referencePayload({kind:"upload",file});
      note(L("正在准备片段…","Preparing audio…"));
      const {id}=await requestJSON(url()+"/take",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
      activeTake=id;
      $("cancel-take").hidden=Boolean(file);
      const start=Date.now();
      let job;
      do {
        await new Promise(resolve=>setTimeout(resolve,550));
        job=await requestJSON("/api/jobs/"+id);
        const aligning=job.lines.some(line=>line.startsWith("正在对齐"));
        if (aligning) $("cancel-take").hidden=true;
        note((aligning ? L("正在对齐字音","Aligning audio") : L("正在生成局部演绎","Performing selection"))+" · "+Math.round((Date.now()-start)/1000)+" s");
      } while (["running","stopping"].includes(job.status));
      state.residentModel=job.residentModel;
      if (job.status==="cancelled") return note(L("已取消演绎。","Cancelled."));
      if (!job.takeResult) throw new Error(job.lines.at(-1) || L("片段生成失败。","Could not generate audio."));
      const result=job.takeResult;
      checkpoint();
      for (const [key, ms] of Object.entries(result.ms)) {
        const i=Number(key);
        if (!cue && isGap(i) && (effects[i] || $("keep-timing").checked)) continue;
        const item={stress:effects[i]?.stress,tone:effects[i]?.tone};
        if (ms) Object.assign(item,{take:result.take,label:result.label+"|"+result.intensity});
        setEffect(i,item);
        if (cue || !$("keep-timing").checked) {
          const base=clamp(cue ? Math.max(ms,values[i][0]) : ms,floor(i),ceiling(i));
          if (item.tone) item.tone.extra=Math.min(item.tone.extra,ceiling(i)-base);
          values[i][0]=base+(item.tone?.extra || 0);
        }
        if (cue) values[i][1]=0;
      }
      if (cue) selected=edge=a;
      draw();
      played=true;
    } catch (error) {
      note(error.message,"error");
    } finally {
      activeTake=null;
      $("cancel-take").hidden=true;
      lock(false);
    }
    if (played) await listen(true);
  }
  function correct() {
    const i = selected, start = Number($("cut-start").value), end = Number($("cut-end").value);
    const next = cuts.slice();
    if (!$("cut-start").value || !$("cut-end").value || !Number.isInteger(start) || !Number.isInteger(end)) {
      return note(L("切点需填写整数毫秒。", "Use whole milliseconds."), "error");
    }
    if (i > 0) next[i-1] = start;
    if (i < cuts.length) next[i] = end;
    if (!isGap(i)) {
      if (i >= 3 && (cuts[i-2] === cuts[i-1] || start < cuts[i-2])) next[i-2] = start;
      if (i+1 < cuts.length && i+2 < values.length && (cuts[i+1] === cuts[i] || end > cuts[i+1])) next[i+1] = end;
    }
    const sizes = values.map((_,j) => (next[j] ?? doc.duration) - (next[j-1] ?? 0));
    if (sizes.some((n,j) => n < (isGap(j) ? 0 : 10))) {
      return note(L("切点不能越过相邻字。每字至少保留 10 毫秒。", "Keep the cuts ordered and each original unit at least 10 ms."), "error");
    }
    checkpoint();
    sizes.forEach((n,j) => {
      const before = originalLength(j);
      if (before === n) return;
      if (effects[j]?.tone) effects[j].tone.extra=0;
      const ms = values[j][0];
      values[j][0] = isGap(j) ? (ms === before ? n : Math.min(ms,Math.max(n,30000))) :
        Math.max(Math.ceil(n/2), Math.min(Math.max(3000,n*8), Math.round(ms * n / before)));
    });
    cuts = next;
    draw();
  }
  function post(extra = {}) {
    return {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({revision:doc.revision, cuts, values, expressions:effects, ...extra})};
  }
  async function listen(context,span=null,overrides={},button=null) {
    stop();
    stopPreview();
    monitor.pause();
    const ticket = previewNumber;
    try {
      audioContext ??= new AudioContext();
      if (audioContext.state === "suspended") await audioContext.resume();
      const [index,endIndex]=span||bounds();
      const response = await fetch(url()+"/preview", post({index,endIndex,context,...overrides}));
      if (!response.ok) throw new Error((await response.json()).error);
      const buffer = await audioContext.decodeAudioData(await response.arrayBuffer());
      const missed=Number(response.headers.get("X-Tone-Missed")||0);
      if (missed && ticket===previewNumber) note(toneWarning(missed),"error");
      if (previewNumber !== ticket) return;
      currentClip = audioContext.createBufferSource();
      currentClip.buffer = buffer;
      currentClip.connect(audioContext.destination);
      currentClip.onended = stop;
      currentClip.start();
      $(button||(context ? "preview-context" : "preview-one")).classList.add("listening");
    } catch (error) {
      if (ticket === previewNumber) note(error.message, "error");
    }
  }
  async function save() {
    stop();
    monitor.pause();
    lock(true);
    note(L("正在从原声生成两种格式…", "Rendering both formats from the original…"));
    try {
      const updated = await requestJSON(url()+"/timing", post({guide}));
      attach(updated);
      if (updated.toneMisses?.length) note(L("已保存。","Saved. ")+toneWarning(updated.toneMisses.length),"error");
      else note(L("已保存。上方播放器和两个下载链接都已更新。", "Saved. The player and both downloads have been updated."), "ok");
    } catch (error) { note(error.message, "error"); }
    finally { lock(false); }
  }
  function bind() {
    bindGuide();
    setupTone();
    history.onchange = () => {
      if (!history.value || !confirmLeave()) { history.value = doc?.id || ""; return; }
      open(history.value);
    };
    $("import-btn").onclick = () => {
      if (!manuscript.value.trim()) {
        note(L("请先在下方填入录音对应的文稿，再导入录音。", "Enter the recording's transcript below before importing."), "error");
        manuscript.focus();
        return;
      }
      $("import-file").click();
    };
    $("import-file").onchange = event => {
      const file = event.target.files[0];
      event.target.value = "";
      if (!file) return;
      if (!file.size || file.size > state.options.referenceLimit) return note(L("请选用 16 MB 以内的录音。", "Choose a recording up to 16 MB."), "error");
      run("generate", false, file);
    };
    setupLists();
    let dragStart=null;
    $("timeline").onpointerdown=e=>{
      const b=e.target.closest("button");
      if (!b || e.shiftKey || waitingEnd || e.pointerType!=="mouse") return;
      const i=Number(b.dataset.index);
      dragStart=isGap(i) ? null : i;
    };
    $("timeline").onpointerover=e=>{
      const b=e.target.closest("button");
      if (dragStart===null || !b || e.buttons!==1 || editing) return;
      const i=Number(b.dataset.index);
      if (!isGap(i) && i!==edge) {
        if (selected!==dragStart) select(dragStart);
        select(i,true);
      }
    };
    document.addEventListener("pointerup",()=>{dragStart=null;});
    $("timeline").onclick = e => {
      const b = e.target.closest("button");
      if (b) select(Number(b.dataset.index),e.shiftKey || waitingEnd);
    };
    $("timeline").onkeydown = e => {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      const extend=e.shiftKey && !isGap(selected);
      select(edge + (e.key === "ArrowRight" ? 1 : -1)*(extend?2:1),extend);
      nodes[edge].focus();
    };
    $("select-sentence").onclick=sentence;
    $("select-all").onclick=()=>{select(1); select(values.length-2,true);};
    $("select-end").onclick=()=>{
      if (isGap(selected)) select(Math.min(values.length-2,selected+1));
      waitingEnd=!waitingEnd;
      $("select-end").setAttribute("aria-pressed",String(waitingEnd));
      if (waitingEnd) note(L("点选末字即可选中整段。","Select the final word to complete the range."));
      else summary();
    };
    $("undo-step").onclick=stepBack;
    document.addEventListener("keydown",event=>{
      if (!doc || editing || state.busy || !undo.length || event.target.matches("input,textarea,select")) return;
      if (event.ctrlKey && event.key.toLowerCase()==="z") {event.preventDefault();stepBack();}
    });
    $("stress").oninput=()=>setStress(Number($("stress").value));
    $("stress-mid").onclick=()=>{checkpoint();setStress(50);};
    $("stress-high").onclick=()=>{checkpoint();setStress(90);};
    $("stress-zero").onclick=()=>{checkpoint();setStress(0);};
    $("local-strength").oninput=()=>{$("strength-out").textContent=$("local-strength").value+"%";};
    $("perform").onclick=()=>take("emotion");
    $("place-cue").onclick=()=>take($("cue").value);
    $("auto-air").onclick=addAir;
    $("clear-cue").onclick=()=>{
      const i=cueIndex();
      checkpoint();
      delete effects[i];values[i]=[originalLength(i),0];
      draw();
    };
    $("load-cue").onclick=()=>$("cue-file").click();
    $("cue-file").onchange=e=>{
      const file=e.target.files[0];
      e.target.value="";
      if (file) take("upload",file);
    };
    $("cancel-take").onclick=async()=>{
      if (activeTake) {
        try { await requestJSON("/api/jobs/"+activeTake,{method:"DELETE"}); }
        catch (error) { note(error.message,"error"); }
      }
    };
    for (const key of ["stress","time-range","gain-range","time-number","gain-number"]) {
      const input=$(key);
      input.addEventListener("pointerdown",checkpoint);
      input.addEventListener("keydown",e=>{
        if (!e.repeat && ["ArrowLeft","ArrowRight","ArrowUp","ArrowDown","Home","End","PageUp","PageDown"].includes(e.key)) checkpoint();
      });
    }
    for (const [key, index] of [["time",0], ["gain",1]]) {
      const range = $(key+"-range"), num = $(key+"-number");
      for (const control of [range,num]) {
        control.oninput = () => {
          if (control.value === "" || !control.validity.valid) return;
          (control === range ? num : range).value = control.value;
          const [a,b]=bounds();
          const value=Number(control.value);
          if (index===0) for (let k=a;k<=b;k+=2) {
            if (effects[k]?.tone) effects[k].tone.extra=0;
          }
          if (a===b) {
            values[a][index]=value;
            paint(a);
          } else {
            for(let k=a;k<=b;k+=2) {
              const base=rangeBase[k-a][index];
              values[k][index]=index ? clamp(Math.round((base+value)*10)/10,-48,30)
                                    : clamp(Math.round(base*value/100),floor(k),ceiling(k));
              paint(k);
            }
          }
          if(index===0) toneFields();
          summary();
        };
        control.onchange = () => {
          if (control.value === "" || !control.validity.valid) {
            fields();
            note(L("输入超出范围。可用范围 ", "Enter a value between ") + control.min + " – " + control.max, "error");
          }
        };
      }
    }
    $("undo-selected").onclick = () => {
      checkpoint();
      const [a,b]=bounds();
      for(let i=a;i<=b;i++) {values[i]=[originalLength(i),0]; delete effects[i];}
      draw();
    };
    $("use-suggestion").onclick = () => {checkpoint(); reset("suggestion");};
    $("use-original").onclick = () => {checkpoint(); reset("original");};
    $("undo-all").onclick = () => {checkpoint(); reset();};
    $("preview-one").onclick = () => listen(false);
    $("preview-context").onclick = () => listen(true);
    $("apply-timing").onclick = save;
    $("correct").onclick = () => {
      $("correction").hidden = !$("correction").hidden;
      $("correct").setAttribute("aria-expanded", String(!$("correction").hidden));
    };
    $("set-cuts").onclick = correct;
    preview.addEventListener("play", stop);
    monitor.addEventListener("play", stop);
    monitor.addEventListener("timeupdate", () => {
      if (!doc) return;
      let i = monitor.paused ? -1 : offsets.findIndex(t => t > monitor.currentTime*1000);
      if (i === playing) return;
      nodes[playing]?.classList.remove("playing");
      nodes[i]?.classList.add("playing");
      playing = i;
    });
    monitor.addEventListener("pause", () => { nodes[playing]?.classList.remove("playing"); playing = -1; });
    window.addEventListener("beforeunload", e => {
      if (changed) { e.preventDefault(); e.returnValue = ""; }
    });
  }
  function translateUI() {
    setupLists();
    endingHint();
    if (doc) draw();
    if (state.connected) refreshHistory().catch(error => note(error.message, "error"));
  }
  return { bind, controls, clear, open, confirmLeave, translateUI, refreshHistory, get editing() {return editing || capturingGuide;} };
})();
