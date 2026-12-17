"use strict";

// The editor and the renderer use the same monotone cubic between knots.
function createPitchEditor({stage, describe}) {
  const $=id=>document.getElementById(id);
  const L=(cn,en)=>uiLanguage==="zh"?cn:en;
  const canvas=$("tone-curve"), ctx=canvas.getContext("2d"), list=$("curve-rows");
  const shape=$("tone-shape"), steps=$("tone-steps"), turn=$("tone-start");
  const natural=$("tone-natural"), balance=$("tone-balance"), extra=$("tone-extra");
  const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
  const round=n=>Math.round(n*100)/100;
  const sign=n=>(n>0?"+":"")+round(n);
  const preset=key=>state.options.pitchTemplates[key];
  let points=[[0,0],[100,5]], active=1, drag=null, geom=null, scaleBasis=null;
  let bends=[0], reference=null;
  const speed=$("tone-bend"), shift=$("tone-offset"), punch=$("tone-punch");
  const maxLevel=()=>Math.max(...points.map(p=>Math.abs(p[1])));
  function evaluate(x) {
    const d=i=>(points[i+1][1]-points[i][1])/(points[i+1][0]-points[i][0]);
    function slope(i) {
      if (i===0 || i===points.length-1) return 0;
      const a=d(i-1),b=d(i);
      if (a*b<=0) return 0;
      const s=points[i][0]-points[i-1][0],t=points[i+1][0]-points[i][0];
      return 3*(s+t)/((2*t+s)/a+(t+2*s)/b);
    }
    let i=1;
    while(i<points.length-1 && x>points[i][0]) i++;
    const [a,p]=points[i-1], [b,q]=points[i], v=clamp((x-a)/(b-a),0,1);
    const bend=bends[i-1]||0,power=1+Math.abs(bend)*.04;
    const u=bend>0?v**power:1-(1-v)**power;
    return p+(q-p)*u*u*(3-2*u)+(b-a)*u*(1-u)*((1-u)*slope(i-1)-u*slope(i));
  }
  function plot() {
    const w=canvas.clientWidth,h=canvas.clientHeight;
    if (!w || !h) return;
    const ratio=window.devicePixelRatio||1;
    canvas.width=Math.round(w*ratio); canvas.height=Math.round(h*ratio);
    ctx.setTransform(ratio,0,0,ratio,0,0);
    const left=35, top=18, width=w-left-20,height=h-top-30;
    const X=x=>left+x*width/100, Y=y=>top+height*(9-y)/18;
    geom={left,top,width,height,X,Y};
    ctx.font="11px system-ui";ctx.textBaseline="middle";
    function line(x1,y1,x2,y2,color,weight=1) {
      ctx.strokeStyle=color;ctx.lineWidth=weight;
      ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke();
    }
    ctx.fillStyle="#f4f1ff";
    ctx.fillRect(X(points[active-1][0]),top,X(points[active][0])-X(points[active-1][0]),height);
    for(let a=-9;a<=9;a+=3) {
      line(left,Y(a),X(100),Y(a),a?"#e5e8f2":"#adb4ca",a?1:1.4);
      ctx.fillStyle="#626a88";ctx.textAlign="right";ctx.fillText(sign(a),left-9,Y(a));
    }
    for (let a=0;a<=100;a+=w>405?10:25) {
      line(X(a),top,X(a),Y(-9),"#e5e8f2");
      ctx.textAlign="center";ctx.fillText(a+"%",X(a),Y(-9)+16);
    }
    if(reference?.track) {
      const track=reference.track, origin=track[0][0], length=track.at(-1)[0]-origin;
      const start=Number(turn.value)/100;
      const at=origin+length*start;
      const j=Math.max(1,track.findIndex(p=>p[0]>=at));
      const [a,f]=track[j-1], [b,g]=track[j];
      const base=start?f+(g-f)*(at-a)/(b-a):reference.startHz;
      ctx.save();ctx.beginPath();ctx.rect(left,top,width,height);ctx.clip();
      ctx.beginPath();
      for(const [time,hz] of track) {
        ctx.lineTo(X((time-at)/length*100/(1-start)),Y(12*Math.log2(hz/base)));
      }
      ctx.lineWidth=2.2;ctx.strokeStyle="#008576";ctx.setLineDash([5,3]);ctx.stroke();ctx.restore();
    }
    const path=new Path2D();
    path.moveTo(X(0),Y(0));
    for(let i=1;i<=Math.ceil(width);i++) {
      const x=100*i/Math.ceil(width);
      path.lineTo(X(x),Y(evaluate(x)));
    }
    const fill=new Path2D(path);
    fill.lineTo(X(100),Y(0));fill.closePath();
    ctx.fillStyle="rgba(97,70,213,.09)";ctx.fill(fill);
    ctx.lineJoin="round";ctx.lineWidth=2.7;ctx.strokeStyle="#5641cd";ctx.stroke(path);
    points.forEach(([x,y],i)=>{
      if(i>0 && i<points.length-1) {
        ctx.setLineDash([3,4]);
        line(X(x),Y(y),X(x),Y(-9),i===active?"#8176d5":"#b2b9d1");
        ctx.setLineDash([]);
      }
      ctx.beginPath();ctx.arc(X(x),Y(y),i===active?6.6:5.2,0,Math.PI*2);
      ctx.fillStyle=i===active?"#5641cd":"white";ctx.fill();
      ctx.strokeStyle=i===active?"#4329b4":i?"#5641cd":"#939cb7";ctx.lineWidth=2.3;ctx.stroke();
    });
    if(drag!==null) {
      const [x,y]=points[active],label=x+"%   "+sign(y)+" st";
      const tw=Math.ceil(ctx.measureText(label).width)+18;
      const cx=clamp(X(x)-tw/2,1,w-tw-1), cy=Y(y)<46?Y(y)+12:Y(y)-36;
      ctx.fillStyle="#26294d";ctx.beginPath();ctx.roundRect(cx,cy,tw,24,5);ctx.fill();
      ctx.fillStyle="#fff";ctx.fillText(label,cx+tw/2,cy+12);
    }
  }
  function syncRows() {
    if (list.childElementCount!==points.length-1) {
      list.replaceChildren();
      for(let i=1;i<points.length;i++) {
        const row=document.createElement("div");row.className="curve-row";
        const tag=document.createElement("button");tag.type="button";
        tag.onclick=()=>{active=i;refresh();canvas.focus({preventScroll:true});};
        row.append(tag);
        for(const axis of [0,1]) {
          const input=document.createElement("input");input.type="number";
          input.step=axis?"0.01":"1";
          input.onfocus=()=>{active=i; updateSelection();plot();};
          input.onchange=()=>{
            const val=input.valueAsNumber;
            if(!input.validity.valid || !Number.isFinite(val)) {
              input.value=round(points[i][axis]-points[i-1][axis]);
              $("curve-readout").textContent=L("此处范围 ","Range ")+input.min+" – "+input.max;
              return;
            }
            if(axis===0) {
              if(i===points.length-1) points[i-1][0]=100-val;
              else points[i][0]=points[i-1][0]+val;
            } else {
              const diff=val-(points[i][1]-points[i-1][1]);
              for(let j=i;j<points.length;j++) points[j][1]=round(points[j][1]+diff);
            }
            edited(true);
          };
          input.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();input.blur();}};
          row.append(input);
        }
        list.append(row);
      }
    }
    for(let i=1;i<points.length;i++) {
      const [tag,share,delta]=list.children[i-1].children;
      const dx=points[i][0]-points[i-1][0],dy=round(points[i][1]-points[i-1][1]);
      tag.textContent=i+"  "+(dy>0?L("↗ 升","↗ Up"):dy<0?L("↘ 降","↘ Down"):L("→ 平","→ Flat"));
      share.setAttribute("aria-label",L("第 "+i+" 段占比","Section "+i+" time percentage"));
      delta.setAttribute("aria-label",L("第 "+i+" 段变化半音","Section "+i+" semitone change"));
      share.min=3;share.disabled=points.length===2;
      share.max=points.length===2?100:i<points.length-1?points[i+1][0]-points[i-1][0]-3:97-points[i-2][0];
      const trailing=points.slice(i).map(p=>p[1]);
      delta.min=round(dy-9-Math.min(...trailing)); delta.max=round(dy+9-Math.max(...trailing));
      share.value=dx;delta.value=dy;
    }
    updateSelection();
  }
  function updateSelection() {
    [...list.children].forEach((r,i)=>r.classList.toggle("chosen",i===active-1));
    const [x,y]=points[active];
    speed.value=bends[active-1]||0;
    const speedValue=Number(speed.value);
    $("bend-name").textContent=L("第 "+active+" 段变速","Bend "+active);
    $("bend-detail").textContent=speedValue === 0 ? L("平滑","Smooth") :
      (speedValue<0?L("先快 ","Early "):L("先慢 ","Late "))+Math.abs(speedValue);
    $("offset-detail").textContent=sign(Number(shift.value));
    $("punch-detail").textContent=punch.value+"%";
    $("curve-readout").textContent=L("节点 ","Point ")+active+"  ·  "+x+"%  /  "+sign(y)+L(" 半音"," st");
    $("curve-add").disabled=points.length>=12;
    $("curve-remove").disabled=active===points.length-1;
    canvas.setAttribute("aria-label",L("可拖动语调曲线，方向键移动节点。","Pitch curve. Move a point with the arrow keys. ")+$("curve-readout").textContent);
  }
  function refresh() {
    steps.disabled=shape.value==="hold";
    $("tone-amount").textContent=round(maxLevel())+L(" 半音"," st");
    $("tone-turn").textContent=turn.value+"%";
    $("tone-variation").textContent=natural.value+"%";
    syncRows();plot();describe();
  }
  function edited(commit) {
    shape.value="custom";scaleBasis=null;
    steps.value=Math.max(.1,maxLevel());
    refresh();
    if(commit) stage();
  }
  function chooseTemplate() {
    points=preset(shape.value).map(([x,y])=>[x,round(y*Number(steps.value))]);
    active=1;scaleBasis=null;
  }
  function set(t, row=null) {
    reference=row;
    $("guide-overlay").hidden=!row?.track;
    shift.value=t?.offset??0; punch.value=t?.punch??0;
    shape.value=t?.shape||"rise";
    steps.value=Math.max(.1,t?.steps??4);
    turn.value=t?.start??25;extra.value=t?.extra??200;
    natural.value=t?.natural??45;balance.checked=t?.balance!==false;
    if (t?.shape==="custom") {
      points=t.points.map(p=>p.slice());
      active=1;scaleBasis=null;
      steps.value=Math.max(.1,maxLevel());
    } else chooseTemplate();
    bends=t?.bends?.slice()||Array(points.length-1).fill(0);
    refresh();
  }
  function read() {
    const t={shape:shape.value,steps:shape.value==="hold"?0:Number(steps.value),
      start:Number(turn.value),extra:Number(extra.value),natural:Number(natural.value),balance:balance.checked};
    if(t.shape==="custom") t.points=points.map(p=>p.slice());
    if(bends.some(Boolean)) t.bends=bends.slice();
    if(Number(shift.value)) t.offset=Number(shift.value);
    if(Number(punch.value)) t.punch=Number(punch.value);
    return t;
  }
  function add(x=null,y=null) {
    if(points.length>=12) return;
    if(x===null) {
      let j=active;
      for(let k=1;k<points.length;k++)
        if(points[k][0]-points[k-1][0]>points[j][0]-points[j-1][0]) j=k;
      x=Math.round((points[j-1][0]+points[j][0])/2);
      y=round(evaluate(x));
    }
    const idx=points.findIndex(p=>p[0]>=x);
    if(idx<1 || x-points[idx-1][0]<3 || points[idx][0]-x<3) return;
    bends.splice(idx-1,1,0,0);
    points.splice(idx,0,[x,y]);active=idx;edited(true);
  }
  function remove() {
    if(active>=points.length-1) return;
    bends.splice(active-1,2,0);
    points.splice(active,1);edited(true);
  }
  function coords(e) {
    const r=canvas.getBoundingClientRect();
    return [e.clientX-r.left,e.clientY-r.top];
  }
  function fromPixel(x,y) {
    return [clamp(Math.round((x-geom.left)*100/geom.width),0,100),
      clamp(Math.round((9-(y-geom.top)*18/geom.height)*10)/10,-9,9)];
  }
  function move(x,y) {
    if(active===points.length-1) x=100;
    else x=clamp(x,points[active-1][0]+3,points[active+1][0]-3);
    points[active]=[x,clamp(round(y),-9,9)];
  }
  function disabled(){return !geom || canvas.closest("fieldset").disabled;}
  canvas.onpointerdown=e=>{
    if(disabled() || e.button!==0 || drag!==null) return;
    const [px,py]=coords(e);
    let near=0,best=19;
    points.forEach(([x,y],i)=>{
      const dist=Math.hypot(px-geom.X(x),py-geom.Y(y));
      if(i && dist<best){near=i;best=dist;}
    });
    if(!near) return;
    active=near;drag={id:e.pointerId,moved:false};
    canvas.setPointerCapture(e.pointerId);canvas.focus({preventScroll:true});refresh();
  };
  canvas.onpointermove=e=>{
    if(drag?.id!==e.pointerId) return;
    drag.moved=true;move(...fromPixel(...coords(e)));edited(false);
  };
  canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=e=>{
    if(drag?.id!==e.pointerId) return;
    const changed=drag.moved;drag=null;
    if(changed) stage();plot();
  };
  canvas.ondblclick=e=>{if(!disabled())add(...fromPixel(...coords(e)));};
  canvas.onkeydown=e=>{
    if(disabled()) return;
    if(e.key==="Delete" || e.key==="Backspace"){e.preventDefault();remove();return;}
    const arrows={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,.1],ArrowDown:[0,-.1]};
    if(!Object.hasOwn(arrows,e.key)) return;
    e.preventDefault();
    const [dx,dy]=arrows[e.key], [x,y]=points[active], size=e.shiftKey?5:1;
    move(x+dx*size,y+dy*size);edited(true);
  };
  $("curve-add").onclick=()=>add();
  $("curve-remove").onclick=remove;
  shape.onchange=()=>{
    if(shape.value==="custom"){edited(true);return;}
    const main=state.options.pitchTemplates[shape.value];
    const multi=main.length>3;
    steps.value=multi?3:shape.value==="hold"?3:4;
    turn.value=multi?10:main.length===3?12:25;
    if(multi && Number(extra.value)<160) extra.value=200;
    const accent=state.options.pitchAccents[shape.value];
    bends=accent?.bends.slice()||Array(main.length-1).fill(0);
    punch.value=accent?.punch||0;shift.value=accent?.offset||0;
    if(accent){
      const shout=shape.value==="shout";
      steps.value=shout?5:4;turn.value=0;extra.value=shout?250:145;
    }
    chooseTemplate();refresh();stage();
  };
  steps.oninput=()=>{
    if(shape.value==="custom"){
      if(!scaleBasis) scaleBasis=points.map(p=>p.slice());
      const high=Math.max(...scaleBasis.map(p=>Math.abs(p[1])));
      if(high) points=scaleBasis.map(([x,y])=>[x,round(y*Number(steps.value)/high)]);
    } else chooseTemplate();
    refresh();
  };
  speed.oninput=()=>{bends[active-1]=Number(speed.value);refresh();};
  speed.onchange=()=>stage();
  for (const input of [steps,turn,natural,extra,balance,shift,punch]) {
    if(input!==steps) input.oninput=refresh;
    input.onchange=()=>{
      if(input===extra && (!extra.value || !extra.validity.valid)) {
        extra.value=clamp(Math.round(Number(extra.value)||0),0,2000);
      }
      refresh();stage();
    };
  }
  new ResizeObserver(plot).observe(canvas);
  return {set,read};
}
