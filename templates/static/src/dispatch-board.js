/* The published result stays immutable. Local what-if calculations use only
 * vetted eligibility edges and keep mandatory locks. No routing service. */
function dispatchBoard(ui) {
  const {snapshot, delivery, objects, board, experience, node, box, button, action, icon, svg, interactive,
    field, range, switcher, stat, number, rowsTable, inspect, locate, context, scrollTo} = ui;
  const policy = snapshot.scene.delivery.dispatch;
  const graph = delivery.network;
  const {jobs, hubs, origins, lanes, locked} = graph;
  const entries = Object.entries;
  const keys = Object.keys;
  const all = keys(jobs);
  const baseline = delivery.candidate.assignments;
  const unit = policy.unit;
  const total = all.reduce((n,key) => n+jobs[key].qty,0);
  const quantity = n => number(n) + " " + unit;
  const name = key => objects.get(key)?.name || "待分配";
  const title = policy.together ? policy.item : ui.types.get("job").name;
  const controlsDisabled = Boolean(delivery.custom);
  const data = () => ({closed:new Set(graph.closed), blocked:new Set(graph.blocked), budget:graph.budget,
    delay:graph.delay, preference:"stable", pinned:{}, simulated:false, plan:{...baseline}});
  let state = data(), focus = "", tab = "map", filter = "all", query = "", notice = "";
  let viewScale = 1;
  const sum = (ids, fn) => ids.reduce((n,k) => n+fn(k), 0);
  const laneOf = (id, dest) => jobs[id].routes[dest];
  function track(plan) {
    const used = Object.fromEntries(keys(hubs).map(k => [k,0]));
    const traffic = {};
    let cost=0, carbon=0, assigned=0, duration=0, weight=0, changes=0;
    for (const [k,target] of entries(plan)) {
      const lane = laneOf(k,target);
      const route = lanes[lane], q=jobs[k].qty;
      cost += q*route.rate;
      carbon += q*route.carbon;
      assigned += q;
      weight += jobs[k].priority*q;
      duration = Math.max(duration,route.minutes+state.delay);
      used[target] += q;
      traffic[lane] = (traffic[lane] || 0)+q;
      if (baseline[k]!==target) changes++;
    }
    return {used, traffic, cost, carbon, assigned, weight, duration, changes};
  }
  const original = track(baseline);
  const capacity = key => state.closed.has(key) ? 0 : hubs[key].capacity;
  const fixed = () => ({...locked,...state.pinned});
  function rejected(id, dest, stats) {
    const row = jobs[id];
    if (state.closed.has(dest)) return "已停用";
    const lane = row.routes[dest];
    if (!lane) return row.rejected[dest].join("、");
    if (state.blocked.has(lane)) return "线路中断";
    const route = lanes[lane];
    if (route.minutes+state.delay > row.deadline) return "超时 "+(route.minutes+state.delay-row.deadline)+" 分钟";
    if (capacity(dest)-stats.used[dest]<row.qty) return "容量差 "+quantity(row.qty+stats.used[dest]-capacity(dest));
    if (stats.cost+row.qty*route.rate>state.budget) return "预算差 "+number(stats.cost+row.qty*route.rate-state.budget)+" 元";
    return "";
  }
  function fill() {
    const pins = fixed(), seed = track(pins);
    for (const [id,dest] of entries(pins)) {
      const reason = rejected(id,dest,{used:{[dest]:seed.used[dest]-jobs[id].qty},
        cost:seed.cost-jobs[id].qty*lanes[laneOf(id,dest)].rate});
      if (reason) return name(id)+" 已固定到"+name(dest)+"，"+reason+"。请先解除试算固定或更改条件。";
    }
    // Compare whole feasible lists, not a single arbitrary sort. The heuristic
    // deliberately makes no global optimality claim.
    const available = new Map(all.map(k => [k, keys(jobs[k].routes).filter(dest => !rejected(k,dest,seed))]));
    let best, score;
    const cmp = (left,right) => {
      for (let i=0; i<left.length; i++) if (left[i]!==right[i]) return left[i]-right[i];
      return 0;
    };
    for (const primary of ["original","priority","size","deadline","scarce","count"]) {
      const rank = k => {
        const row=jobs[k];
        return [{original: baseline[k] ? 0:1, priority:-row.priority, size:-row.qty, deadline:row.deadline,
          scarce:available.get(k).length, count:row.qty}[primary],-row.priority,-row.qty];
      };
      const sorted = all.filter(k => !pins[k]).sort((a,b)=>cmp(rank(a),rank(b)) || a.localeCompare(b));
      for (const mode of ["original","rate","time","space","carbon"]) {
        const plan={...pins}, stats=track(plan);
        for (const k of sorted) {
          const row=jobs[k];
          const pricing = dest => {
            const lane=lanes[laneOf(k,dest)];
            return [{original:baseline[k]===dest ? -1:lane.minutes, rate:lane.rate, time:lane.minutes,
              space:capacity(dest)-stats.used[dest], carbon:lane.carbon}[mode],lane.rate,lane.minutes];
          };
          const dest=available.get(k).filter(d=>!rejected(k,d,stats)).sort((a,b)=>cmp(pricing(a),pricing(b)))[0];
          if (!dest) continue;
          plan[k]=dest;
          stats.cost += row.qty*lanes[laneOf(k,dest)].rate;
          stats.used[dest] += row.qty;
        }
        const s=track(plan);
        const kept=sum(keys(baseline),k=>plan[k]===baseline[k] ? jobs[k].qty:0);
        const rankScore={stable:[-kept,-s.assigned,-s.weight,s.cost], coverage:[-s.assigned,-s.weight,s.cost],
          priority:[-s.weight,-s.assigned,s.cost], economical:[-s.assigned,s.cost,s.carbon]}[state.preference];
        if (!best || cmp(rankScore,score)<0) {score=rankScore;best=plan;}
      }
    }
    state.plan=best;
    return "";
  }

  function change(fn, nextFocus=focus) {
    if (controlsDisabled) return;
    const previous=state;
    state={...state,closed:new Set(state.closed),blocked:new Set(state.blocked),pinned:{...state.pinned},simulated:true};
    state.previewName="";
    fn(state);
    notice=fill();
    if (notice) state=previous;
    focus=nextFocus;
    draw();
  }
  function toggle(key, set) {
    change(s=>s[set].has(key) ? s[set].delete(key) : s[set].add(key),key);
  }
  function select(id) {
    focus=id;
    notice="";
    draw();
  }
  function reset() {
    state=data();tab="map";focus="";filter="all";query="";notice="";viewScale=1;
    draw();
  }
  function differences() { return all.filter(k=>state.plan[k]!==baseline[k]); }
  function delta(val, before, suffix="") {
    const diff=val-before;
    return diff ? "较交付 "+(diff>0?"+":"−")+number(Math.abs(diff))+suffix : "与交付一致";
  }
  function statistics(s) {
    const changed = state.simulated;
    const stats = box("op-stats",
      stat("已分配", s.assigned, "/ "+quantity(total),changed?delta(s.assigned,original.assigned):"完成率 "+(100*s.assigned/total).toFixed(1)+"%","op-success"),
      stat("待分配", total-s.assigned,unit,all.length-keys(state.plan).length+" 项待处理",total>s.assigned?"op-warn":""),
      stat("运输费用","¥"+number(s.cost),"",changed?delta(s.cost,original.cost," 元"):"预算余量 ¥"+number(state.budget-s.cost)),
      stat("预估排放",s.carbon,"kg",changed?delta(s.carbon,original.carbon," kg"):"按分配量与线路累计"),
      stat("最长用时",s.duration,"分钟",changed?delta(s.duration,original.duration," 分钟"):keys(s.traffic).length+" 条线路在用"));
    stats.setAttribute("aria-label","当前方案指标");
    stats.querySelector("strong").dataset.total=String(s.assigned);
    return stats;
  }
  function background(canvas) {
    const defs=svg("defs",{});
    const grid=svg("pattern",{id:"op-grid",width:40,height:40,patternUnits:"userSpaceOnUse"});
    grid.append(svg("path",{d:"M40 0H0V40",class:"op-grid-line"}),svg("circle",{cx:0,cy:0,r:1,class:"op-dot"}));
    const bands=svg("pattern",{id:"op-bands",width:16,height:16,patternTransform:"rotate(28)",patternUnits:"userSpaceOnUse"});
    bands.append(svg("path",{d:"M0 0V16",class:"op-channel"}));
    defs.append(grid,bands);
    canvas.append(defs,svg("rect",{x:-10,y:-10,width:980,height:620,fill:"url(#op-grid)"}));
    // Decorative contours have no geographic or route semantics.
    for (const [x,y] of [[28,580],[950,18]]) {
      for(let i=0;i<11;i++) canvas.append(svg("ellipse",{cx:x,cy:y,rx:40+13*i,ry:50+9*i,
        transform:"rotate(-36 "+x+" "+y+")",class:"op-contour"}));
    }
    if (experience.water?.length>1) {
      const path = experience.water.map(p=>p.join(",")).join(" ");
      for (const cls of ["op-bank","op-water","op-ripple"]) canvas.append(svg("polyline",{points:path,class:cls,fill:"none"}));
    }
    const north=svg("g",{transform:"translate(911 45)",class:"op-north","aria-hidden":true});
    north.append(svg("text",{x:0,y:-9,"text-anchor":"middle"},"N"),svg("path",{d:"M0 -2L-8 21L0 15L8 21Z"}));
    canvas.append(north);
  }
  function networkMap(stats) {
    const scene=svg("svg",{viewBox:"0 0 960 600",class:"op-map",role:"group","aria-label":(experience.region||"线路")+"相对位置示意图"});
    background(scene);
    const highlight = new Set();
    for (const [k, lane] of entries(lanes)) {
      if ([k,lane.origin,lane.hub].includes(focus) || (jobs[focus]&&state.plan[focus]&&laneOf(focus,state.plan[focus])===k)) highlight.add(k);
    }
    const ordered=keys(lanes).sort((a,b)=>+(!!stats.traffic[a])-(+!!stats.traffic[b]) || (+highlight.has(a))-(+highlight.has(b)));
    for(const k of ordered) {
      const lane=lanes[k], a=origins[lane.origin], b=hubs[lane.hub], count=stats.traffic[k]||0;
      const hot=highlight.has(k), off=state.blocked.has(k), dim=highlight.size&&!hot;
      if(!count&&!off&&!hot) continue;
      const d=`M${a.x} ${a.y} Q${(a.x+b.x)/2+(b.y-a.y)*.15} ${(a.y+b.y)/2-(b.x-a.x)*.15} ${b.x} ${b.y}`;
      const g=interactive(svg("g",{class:"op-route"+(dim?" is-dim":"")+(off?" is-off":count?" is-used":"")+(hot?" is-hot":""),
          "data-lane":k}),lane.name+" · "+quantity(count)+" · "+(lane.minutes+state.delay)+" 分钟", ()=>select(k));
      const width=Math.min(10,2+Math.sqrt(count)*1.45);
      g.append(svg("path",{d,class:"op-hit"}),svg("path",{d,class:"op-line","stroke-width":count?width:2}));
      if(count&&!dim) g.append(svg("path",{d,class:"op-flow"}));
      scene.append(g);
    }
    for (const [id,p] of entries({...origins,...hubs})) {
      const hub=hubs[id], closed=state.closed.has(id);
      const people=all.filter(k=>jobs[k].origin===id);
      const amount=hub?stats.used[id]:sum(people.filter(k=>state.plan[k]),k=>jobs[k].qty);
      const capacityLabel=hub?capacity(id):sum(people,k=>jobs[k].qty);
      const label=closed?"停用":amount+" / "+capacityLabel;
      const short=p.name.length>8?p.name.slice(0,7)+"…":p.name;
      const selected=focus===id || (jobs[focus] && [state.plan[focus],jobs[focus].origin].includes(id))
        || (lanes[focus] && [lanes[focus].hub,lanes[focus].origin].includes(id));
      const g=interactive(svg("g",{transform:`translate(${p.x} ${p.y})`,
        class:"op-point "+(hub?"is-hub":"is-origin")+(closed?" is-off":"")+(selected?" is-selected":""),
        "data-node":id}),p.name+" · "+label+" "+unit,()=>select(id));
      const size=Math.max(90,short.length*19+14);
      const shift=Math.max(size/2+3-p.x,Math.min(957-size/2-p.x,0));
      const offset=p.y>526?-74:22;
      g.append(svg("circle",{cx:0,cy:0,r:23,class:"op-halo"}),
        hub?svg("rect",{x:-12,y:-12,width:24,height:24,rx:6,class:"op-site"}):svg("circle",{r:11,class:"op-site"}),
        closed?svg("path",{d:"M-5 -5L5 5M-5 5L5 -5",class:"op-stop"}):svg("circle",{r:4,class:"op-core"}),
        svg("rect",{x:shift-size/2,y:offset,width:size,height:52,rx:9,class:"op-label-bg"}),
        svg("text",{x:shift,y:offset+20,class:"op-label"},short),
        svg("text",{x:shift,y:offset+42,class:"op-count"},label));
      scene.append(g);
    }
    const inner=box("op-scale",scene);
    inner.dataset.scale=viewScale;
    const viewport=box("op-viewport",inner);
    const zoom=box("op-zoom", ...[["放大","plus",1],["缩小","minus",-1]].map(([label,glyph,delta])=>{
      const b=action("",glyph,()=>{viewScale=Math.max(1,Math.min(3,viewScale+delta)); inner.dataset.scale=viewScale;},
        "op-zoom-btn");
      b.setAttribute("aria-label",label+"线路图");
      b.title=label;
      return b;
    }));
    const legend=box("op-legend",node("span",ui.types.get("origin").name+" · 已发 / 需求","origin"),
      node("span",policy.destination+" · 已用 / 容量","hub"),node("span","线宽表示运量","route"));
    return box("op-map-frame",viewport,zoom,legend);
  }
  function schedule() {
    const rows=box("op-deadlines");
    const max=Math.max(...all.map(k=>jobs[k].deadline));
    for (const k of [...all].sort((a,b)=>jobs[a].deadline-jobs[b].deadline)) {
      const row=jobs[k], dest=state.plan[k], minute=dest?lanes[laneOf(k,dest)].minutes+state.delay:0;
      const b=button("",()=>select(k),"op-gantt");
      const bar=svg("svg",{viewBox:"0 0 500 24",preserveAspectRatio:"none","aria-hidden":"true"});
      bar.append(svg("rect",{x:0,y:6,width:500*row.deadline/max,height:12,rx:3,class:"op-time-slot"}),
        svg("rect",{x:0,y:6,width:500*minute/max,height:12,rx:3,class:"op-time-taken"}),
        svg("path",{d:`M${500*row.deadline/max} 2v20`,class:"op-time-bound"}));
      b.append(node("span",row.name),bar,node("span",(minute||"待定")+" / "+row.deadline));
      b.dataset.jobTime=k;
      b.setAttribute("aria-pressed",String(k===focus));
      rows.append(b);
    }
    return box("op-schedule",node("p","按抵达时限升序 · 实际用时 / 时限（分钟）","op-caption"),rows);
  }

  function capacityChart(stats) {
    const rows=box("op-bars");
    for (const [key,hub] of entries(hubs)) {
      const stopped=state.closed.has(key), used=stats.used[key], qty=capacity(key);
      const bar=node("progress");
      bar.max=Math.max(1,qty);
      bar.value=used;
      bar.setAttribute("aria-label",hub.name+"已用量");
      const b=button("",()=>select(key),"op-bar"+(stopped?" is-off":used===qty?" is-full":""));
      b.title=stopped ? hub.name+"已停用" : hub.name+" · 总量 "+quantity(hub.total)+" · 预留 "+quantity(policy.reserve)
        +" · 已用 "+quantity(used)+" · 余量 "+quantity(qty-used);
      b.setAttribute("aria-label",b.title);
      b.setAttribute("aria-pressed",String(focus===key));
      b.dataset.hub=key;
      b.append(node("span",hub.name),bar,node("b",stopped?"停用":used+" / "+qty));
      rows.append(b);
    }
    return box("op-load",box("op-flex",node("h3",policy.destination+"负荷"),
      node("small","每处预留 "+quantity(policy.reserve))),rows);
  }
  function limits() {
    const input = field("线路", [["","选择一条线路"], ...entries(lanes).map(([id,l])=>[id,(state.blocked.has(id)?"已中断 · ":"")+l.name])],
      lanes[focus]?focus:"",select,"route");
    const controls=box("op-parameters",
      range("统一延误","delay",state.delay,0,Math.max(90,graph.delay), " 分钟",d=>change(s=>s.delay=d),controlsDisabled),
      range("可用预算","budget",state.budget,0,Math.min(100000000,Math.max(100,Math.ceil(graph.budget*1.4),policy.budget)), " 元",
        n=>change(s=>s.budget=n),controlsDisabled));
    return box("op-limits",box("op-flex",box("op-caption-title",icon("tune"),node("h3","推演条件")),
      node("small","限本页 · 不写回")),controls,input);
  }
  function synopsis(stats) {
    const header=box("op-flex");
    const frame=box("op-focus",header);
    const back = action("全部","refresh",()=>select(""),"op-text-btn");
    const actionRow=box("op-focus-buttons");
    const source=action("依据","evidence",()=>locate(objects.get(focus)),"op-text-btn");
    if (!focus || !objects.has(focus)) {
      const active=keys(hubs).filter(key=>!state.closed.has(key)&&!Object.values(fixed()).includes(key));
      const top=active.sort((a,b)=>stats.used[b]-stats.used[a])[0];
      const waiting=all.filter(k=>!state.plan[k]);
      header.append(node("h3","调度观察"),node("small", waiting.length+" 项未分配"));
      const busiest=top&&stats.used[top];
      const hint=top&&busiest ? name(top)+"当前承接 "+quantity(stats.used[top])+"，可模拟停用并查看改派。"
        : "点选节点或线路查看约束与流向。";
      frame.append(node("p",hint));
      if(top&&!controlsDisabled) {
        const trigger=action("模拟停用"+name(top),"minus",()=>toggle(top,"closed"),"op-btn op-primary");
        trigger.dataset.action="disrupt";
        actionRow.append(trigger);
      }
      if(waiting.length) actionRow.append(button("查看待分配",()=>{filter="waiting";query="";draw();scrollTo(board.querySelector(".op-table"));},"op-text-btn"));
    } else if (hubs[focus] || lanes[focus]) {
      const hub=hubs[focus],lane=lanes[focus];
      const set=hub?"closed":"blocked", off=state[set].has(focus);
      const count=hub?stats.used[focus]:stats.traffic[focus]||0;
      const meta=hub?(off ? "已停用，本轮不接收，容量和预留均不计入。"
        : "总量 "+quantity(hub.total)+" · 预留 "+quantity(policy.reserve)+" · 已用 "+quantity(count)+" · 余量 "+quantity(capacity(focus)-count))
        :("承运 "+quantity(count)+" · "+(lane.minutes+state.delay)+" 分钟 · 每"+unit+" ¥"+lane.rate+" / "+lane.carbon+" kg");
      header.append(node("h3",name(focus)),back);
      frame.append(node("p",meta));
      if(hub) {
        const fields=ui.types.get("hub").fields;
        const details=(policy.checks||[]).map(rule=>{
          const raw=objects.get(focus).properties[rule.supply];
          return fields.find(f=>f.name===rule.supply).label+" "+(typeof raw==="boolean"?(raw?"有":"无"):raw);
        });
        if (details.length) frame.append(node("p",details.join(" · ")));
      }
      if(!controlsDisabled) {
        const trigger=action(off?"恢复使用":(hub?"停用"+policy.destination:"中断线路"),
          off?"plus":"minus",()=>toggle(focus,set),"op-btn op-primary");
        trigger.dataset.action=hub?"toggle-hub":"toggle-lane";
        actionRow.append(trigger);
      }
      actionRow.append(source);
    } else if(jobs[focus]) {
      const job=jobs[focus], dest=state.plan[focus];
      header.append(node("h3",job.name),back);
      frame.append(node("p",quantity(job.qty)+" · 最迟 "+job.deadline+" 分钟 · "+name(job.origin)+" → "+name(dest)));
      const memberRows=job.members.map(k=>objects.get(k));
      const features=(policy.checks||[]).map(rule=>{
        const values = [...new Set(memberRows.map(m=>m.properties[rule.demand]))];
        const label=ui.types.get("job").fields.find(f=>f.name===rule.demand).label;
        return rule.operator==="requires" ? (values.includes(true)?label:null) : label+" "+values.join(" / ");
      }).filter(Boolean);
      if(features.length) frame.append(node("p",features.join(" · ")));
      if (!dest) {
        frame.append(node("p",keys(hubs).map(k=>name(k)+" · "+(rejected(focus,k,stats)||"可追加")).join("，"),"op-reasons"));
      }
      if(!controlsDisabled&&!locked[focus]) {
        const pins={...fixed()};delete pins[focus];
        const fixedStats=track(pins);
        const destPick=field("试算固定",[["","自动安排"],...keys(hubs).filter(d=>!rejected(focus,d,fixedStats)).map(d=>[d,name(d)])],
          state.pinned[focus]||"", val=>change(s=>{if(val) s.pinned[focus]=val;else delete s.pinned[focus];}),"pin");
        actionRow.append(destPick);
      }
      if(locked[focus]) actionRow.append(node("span","本轮已锁定"));
      actionRow.append(source);
    } else {
      header.append(node("h3",name(focus)),back);
      const items=all.filter(k=>jobs[k].origin===focus);
      if(items.length) frame.append(node("p","总需求 "+quantity(sum(items,k=>jobs[k].qty))+" · 待分配 "+
        quantity(sum(items.filter(k=>!state.plan[k]),k=>jobs[k].qty))));
      actionRow.append(source);
    }
    frame.append(actionRow);
    if(notice) {
      const msg=node("p",notice,"op-error");
      msg.setAttribute("role","alert");
      frame.append(msg);
    }
    return frame;
  }
  function rollup(stats) {
    const amount=sum(keys(hubs),capacity);
    const status=state.simulated?(state.previewName||"本地试算")+" · "+differences().length+" 项变化":"交付方案";
    const flag=box("op-indicator"+(state.simulated?" is-simulated":""),icon(state.simulated?"tune":"check"),node("span",status));
    flag.setAttribute("role","status");
    const resetBtn=action("还原","refresh",reset,"op-btn");
    resetBtn.dataset.action="reset";
    resetBtn.disabled=!state.simulated&&!notice;
    const strategy=field("重排偏好", [["stable","尽量保留原安排"],["coverage","提高覆盖量"],["priority","优先级加权"],["economical","同覆盖量省费用"]],
      state.preference,val=>change(s=>s.preference=val),"strategy");
    strategy.querySelector("select").disabled=controlsDisabled;
    const controlHeader=box("op-toolbar",box("op-inline",flag,node("span",experience.region||snapshot.scene.name,"op-region")),
      box("op-inline",strategy,resetBtn));
    const visual=box("op-surface op-visual",
      box("op-flex op-visual-head",box("op-inline",node("h2",tab==="map"?"线路分布":"抵达时限"),
        node("small","容量 "+quantity(amount)+" · 已用 "+quantity(stats.assigned))),
      switcher([["map","示意图","map"],["time","时限","clock"]],tab,value=>{tab=value;draw();},"图表切换")),
      tab==="map"?networkMap(stats):schedule());
    const side=box("op-surface op-side",capacityChart(stats),synopsis(stats),limits());
    const grid=box("op-grid",visual,side);
    const hint=box("op-caption",node("span",experience.caption || "示意图仅供桌面演练。"),
      node("span",controlsDisabled?"含自定义核验函数，请在平台发起重算。":
        "采用方案由本体核验。试算从多组可行排序中比较，不保证全局最优。"));
    const tags=box("op-tags");
    for(const [set,label] of [["closed","停用"],["blocked","中断"]]) {
      for(const k of state[set]) {
        const t=button(label+" · "+name(k)+" ×",()=>toggle(k,set),"op-tag");
        t.disabled=controlsDisabled;
        tags.append(t);
      }
    }
    for(const [key,target] of entries(state.pinned)) {
      tags.append(button("固定 · "+name(key)+" → "+name(target)+" ×",()=>change(s=>{delete s.pinned[key];},key),"op-tag"));
    }
    return [controlHeader,statistics(stats),tags,grid,hint];
  }
  function detailTable() {
    const header=box("op-toolbar",box("op-inline",node("h2",title+"明细"),node("small",all.length+" 项")));
    const matchesFocus=k=>!focus||[k,jobs[k].origin,state.plan[k],laneOf(k,state.plan[k])].includes(focus);
    const items=all.filter(k=>({waiting:!state.plan[k],changed:state.plan[k]!==baseline[k],current:matchesFocus(k),all:true})[filter]);
    const selector=switcher([["all","全部"],["waiting","待分配 "+(all.length-keys(state.plan).length)],
      ["changed","有变化 "+differences().length],["current","所选关联"]],filter,val=>{filter=val;draw();},"明细范围");
    const find=node("input");
    find.type="search";
    find.value=query;
    find.placeholder="查找"+title+"或地点";
    find.setAttribute("aria-label",find.placeholder);
    header.append(box("op-inline",selector,find));
    const list=box("op-data");
    function renderList() {
      const rows=items.filter(k=> [k,name(k),name(jobs[k].origin),name(state.plan[k])].join(" ").toLowerCase().includes(query.toLowerCase()));
      const table=rowsTable([title,"起点","用量","优先级","原去向","当前去向","用时 / 时限","费用","排放"],rows.map(k=>{
        const dest=state.plan[k], row=jobs[k], lane=lanes[laneOf(k,dest)];
        const link=button(row.name,()=>{select(k);scrollTo(board.querySelector(".op-focus"));},"op-text-btn");
        link.dataset.job=k;
        const placement=button((fixed()[k]?"已固定 · ":"")+name(dest),()=>{
          select(k);scrollTo(board.querySelector(".op-focus"));
        },dest?"op-placed":"op-pending");
        placement.dataset.destination=dest||"";
        return [link,name(row.origin),quantity(row.qty),row.priority,name(baseline[k]),placement,
          (lane?lane.minutes+state.delay:"—")+" / "+row.deadline+" 分",lane?"¥"+number(lane.rate*row.qty):"—",lane?lane.carbon*row.qty+" kg":"—"];
      }));
      table.querySelectorAll("tbody tr").forEach((tr,i)=>{
        const key=rows[i];
        if(state.plan[key]!==baseline[key]) tr.classList.add("is-changed");
        if(focus===key) tr.classList.add("is-active");
      });
      list.replaceChildren(rows.length?table:node("p","当前筛选下没有匹配的记录。","op-empty"));
    }
    find.addEventListener("input",()=>{query=find.value.trim();renderList();});
    renderList();
    return box("op-surface op-table",header,list);
  }
  function draw() {
    const active=document.activeElement?.dataset;
    const stats=track(state.plan);
    if(filter==="current"&&!focus)filter="all";
    board.replaceChildren(...rollup(stats),detailTable());
    if(focus) inspect(objects.get(focus),true);
    else inspect(objects.get(all[0]),true);
    for(const attr of ["control","node","lane","hub","action","choice","jobTime"]) {
      if(!active?.[attr])continue;
      [...board.querySelectorAll("[data-"+attr.replace(/[A-Z]/g,c=>"-"+c.toLowerCase())+"]")].find(el=>el.dataset[attr]===active[attr])?.focus({preventScroll:true});
      break;
    }
    context({selected:focus, ...(state.simulated?{simulation:{closed_hubs:[...state.closed],closed_lanes:[...state.blocked],
      delay_minutes:state.delay,budget:state.budget,assignments:state.plan}}:{})});
  }
  draw();
  function preview(plan) {
    // Use the exact validated proposal. Re-ranking happens only after the
    // next interactive edit. Leave the adopted plan immutable.
    state={...data(),plan:{...plan.assignments},simulated:true,previewName:plan.proposer+"提案"};
    focus="";query="";notice="";tab="map";filter="all";viewScale=1;
    draw();
  }
  return {select,preview,reset};
}
