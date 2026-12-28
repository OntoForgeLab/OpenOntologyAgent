/* Trusted offline controls. Snapshot strings are only text or typed SVG values. */
function operations(env) {
  const {snapshot, delivery, kind, heading, nav, workspace, content, lineage, node, button, inspect, objects, types, number} = env;
  const experience = snapshot.scene.delivery.experience || {};
  const application = heading.closest(".page, main") || heading.parentElement;
  const isDispatch = kind === "resource-dispatch";
  document.title = experience.title || snapshot.scene.name;
  // A custom shell owns the visual structure; shared views still need one mount.
  application.classList.add("page", "op");
  application.dataset.theme = experience.theme || "teal";

  function svg(tag, attributes, text) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    if (text != null) element.textContent = text;
    return element;
  }
  function interactive(element, title, onClick) {
    element.setAttribute("role", "button");
    element.setAttribute("aria-label", title);
    element.setAttribute("tabindex", "0");
    element.append(svg("title", {}, title));
    element.addEventListener("click", onClick);
    element.addEventListener("keydown", e => {
      if (!["Enter"," "].includes(e.key)) return;
      e.preventDefault();
      onClick();
    });
    return element;
  }
  const symbols = {
    map: "M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3zM9 3v15m6-12v15",
    network: "M5 7a2 2 0 1 0 0-4 2 2 0 1 0 0 4zm14 6a2 2 0 1 0 0-4 2 2 0 1 0 0 4zM7 21a2 2 0 1 0 0-4 2 2 0 1 0 0 4zM7 6l10 4m0 2L9 18M5 7l2 10",
    clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0zM12 6v6l4 2",
    check: "M3 12l6 6L21 5",
    refresh: "M3 4v6h6M4 9a9 9 0 1 1 0 7",
    search: "M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0zM16 16l6 6",
    tune: "M2 7h5m4 0h11M2 17h11m4 0h5M7 4h4v6H7zM13 14h4v6h-4z",
    evidence: "M6 2h9l4 4v16H5V2h1m8 0v6h5M9 12h6m-6 4h4",
    arrow: "M4 12h16M14 6l6 6-6 6",
    close: "M5 5l14 14M19 5L5 19",
    more: "M6 9l6 6 6-6",
    plus: "M5 12h14m-7-7v14",
    minus: "M5 12h14"
  };
  function icon(name) {
    const graphic = svg("svg", {class:"op-icon",width:18,height:18,viewBox:"0 0 24 24",stroke:"currentColor",fill:"none",
      "stroke-width":"1.85","stroke-linecap":"round","stroke-linejoin":"round","aria-hidden":true});
    graphic.append(svg("path", {d:symbols[name]}));
    return graphic;
  }
  function box(classes, ...children) {
    const div = node("div", null, classes);
    div.append(...children.filter(child => child != null));
    return div;
  }
  function action(label, iconName, fn, cls="op-btn") {
    const b = button(label, fn, cls);
    if (iconName) b.prepend(icon(iconName));
    return b;
  }
  function switcher(options, value, onChange, label) {
    const root = box("op-switch");
    root.setAttribute("role","group");
    root.setAttribute("aria-label",label);
    for (const [id, name, glyph] of options) {
      const b = action(name, glyph, () => onChange(id), "op-choice");
      b.dataset.choice = id;
      b.setAttribute("aria-pressed", String(id === value));
      root.append(b);
    }
    return root;
  }
  function stat(label, value, unit, hint, cls="") {
    const item = box("op-stat "+cls, node("span", label), box("",node("strong",typeof value === "number" ? number(value) : value),node("small",unit)));
    if (hint) item.append(node("p", hint));
    return item;
  }
  function range(label, key, value, min, max, suffix, change, disabled = false) {
    const control = node("label", null, "op-range");
    const output = node("output", number(value) + suffix);
    const slider = node("input");
    slider.type = "range";
    slider.setAttribute("aria-label", label);
    slider.min = min;
    slider.max = max;
    slider.value = value;
    slider.disabled = disabled;
    slider.dataset.control = key;
    slider.addEventListener("input", () => { output.value = number(slider.valueAsNumber) + suffix; });
    slider.addEventListener("change", () => change(slider.valueAsNumber));
    control.append(box("op-flex", node("span", label), output),slider);
    return control;
  }
  function scrollTo(el) {
    el.scrollIntoView({block:"start"});
    el.tabIndex = -1;
    el.focus({preventScroll:true});
  }
  function locate(obj) {
    if (!obj) return;
    inspect(obj, true);
    scrollTo(lineage);
  }
  // Keep the original node, its selections and listeners when replacing the header.
  const original = document.querySelector("#filter-bar");
  if (!original) throw new Error("页面外壳缺少元素 id=filter-bar");
  if (heading.contains(original)) heading.after(original);
  const originalTitle = box("op-generated-title", ...heading.children);
  const headingText = box("op-title", box("op-mark",icon(isDispatch ? "map":"network")),
    node("h1",document.title));
  const look = action("查找数据", "search", () => {
    lookup.showModal();
    search.focus();
  }, "op-btn op-lookup");
  const proof = action("方案依据","evidence", () => {
    env.showView(true);
    changeTab("board");
    scrollTo(content.querySelector(".ew-approved") || lineage);
  }, "op-btn op-proof-btn");
  heading.replaceChildren(headingText, nav, box("op-actions",look,proof));
  original.before(originalTitle);
  originalTitle.hidden = true;
  const board = box("op-board");
  workspace.prepend(board);
  const charts = snapshot.analysis_charts;
  const comparison = snapshot.case_comparison;
  let topic, comparisonPanel, boardView={}, chartSelection={};
  function changeTab(tab) {
    board.hidden=tab!=="board" || !board.childElementCount;
    originalTitle.hidden=env.recordsButton.getAttribute("aria-pressed") !== "true";
    if (topic) {
      topic.hidden=tab!=="analysis";
      topicButton.setAttribute("aria-pressed",String(!topic.hidden));
    }
    if(comparisonPanel) {
      comparisonPanel.hidden=tab!=="compare";
      compareButton.setAttribute("aria-pressed",String(!comparisonPanel.hidden));
    }
    nav.firstElementChild.setAttribute("aria-pressed",String(!workspace.hidden&&tab==="board"));
    context(workspace.hidden?{}:tab==="board"?boardView:tab==="analysis"?chartSelection:{comparison:true});
  }
  const topicButton = button("专题分析",()=>env.showView(true));
  const compareButton = button("方案对照",()=>env.showView(true));
  if (comparison) {
    compareButton.dataset.control="comparison";
    nav.lastElementChild.before(compareButton);
    comparisonPanel=box("op-board op-comparison");
    comparisonPanel.hidden=true;
    board.after(comparisonPanel);
  }
  if (charts?.length) {
    topicButton.dataset.control="analysis";
    nav.lastElementChild.before(topicButton);
    topic=box("op-board op-topics");
    topic.hidden=true;
    board.after(topic);
  }
  nav.addEventListener("click", e => {
    const tab = e.target.closest("button");
    if(tab) changeTab(tab===topicButton?"analysis":tab===compareButton?"compare":"board");
  });
  const detail = content.querySelector(".ew-approved");
  if (detail) {
    detail.querySelector("h2").textContent = "本次交付依据";
    if (delivery.candidate.rationale && delivery.candidate.rationale !== delivery.candidate.summary) {
      detail.append(node("p",delivery.candidate.rationale));
    }
    if (delivery.candidate.risk) detail.append(node("p","需关注 · "+delivery.candidate.risk));
    detail.append(node("p",experience.caption || snapshot.scene.summary,"op-caption"));
    const provenance=node("details",null,"op-source");
    provenance.append(node("summary","这份应用如何生成？"));
    if (comparison) {
      const choices=comparison.plans.map(p=>p.proposer+(p.assignment_ref?"引用了本轮可行名单 "+p.assignment_ref:
        p.assignments?"提交了自拟去向":"提交了分析提案"));
      provenance.append(node("p",choices.join("，")+"。最终选择和理由见方案对照。"));
    }
    if (charts?.length) provenance.append(node("p","架构 Agent 选择专题图的维度和指标。平台按交付快照复算图表数值，点击分组可查成员。"));
    provenance.append(node("p","开发 Agent 编写原始记录视图的交互脚本，平台提供"+
      (isDispatch?"调度示意图和重排组件。地图按场景坐标绘制，连线取自去向和线路记录。":
        "流向图和矩阵组件。连接关系来自快照中的产品和经营路径。")));
    detail.append(provenance);
  }
  const lookup = node("dialog", null, "op-dialog");
  lookup.setAttribute("aria-label", "查找本地数据");
  const search = node("input");
  search.type = "search";
  search.placeholder = "名称、编码或字段值";
  search.setAttribute("aria-label","查找名称、编码或字段值");
  const results = box("op-results");
  const close = action("关闭","close", () => lookup.close(), "op-btn");
  lookup.append(box("op-flex",node("h2","查找本地数据"),close),search,results);
  application.append(lookup);
  function find() {
    const term = search.value.trim().toLowerCase();
    const matches = [...objects.values()].filter(obj =>
      [obj.id, obj.name, types.get(obj.type)?.name, ...Object.values(obj.properties || {})]
        .join(" ").toLowerCase().includes(term));
    results.replaceChildren(node("small", "固定快照 · 共 "+matches.length+" 条匹配记录"));
    for (const obj of matches) {
      const item = button(obj.name, () => {
        lookup.close();
        env.showView(true);
        changeTab("board");
        if (current) current.select(obj.id);
        else context({selected:obj.id});
        locate(obj);
      }, "op-result");
      item.append(node("span", (types.get(obj.type)?.name || obj.type) + " / " + obj.id));
      results.append(item);
    }
  }
  search.addEventListener("input",find);
  find();
  // The sandbox can suggest public object identifiers and proposed conditions
  // to its parent. It has no model key and cannot submit or authorize a query.
  let last;
  function context(view) {
    last = {type:"workbench-view-v1", revision:snapshot.scene.revision, view};
    if (window !== window.parent) window.parent.postMessage(last, "*");
  }
  window.addEventListener("message", e => {
    if (window !== window.parent && e.source === window.parent && e.data?.type === "workbench-ready-v1" && last) {
      window.parent.postMessage(last, "*");
    }
  });
  const ui = {...env, experience, board, action, box, svg, interactive, icon, switcher, stat, range, scrollTo, locate,
    context(view) { boardView=view;context(view); },
    chartContext(view) {chartSelection=view;if(!topic.hidden)context(view);}};
  const current = isDispatch ? dispatchBoard(ui) : kind==="supply-impact"?industryBoard(ui):null;
  if(!current) board.hidden=true;
  if (comparisonPanel) comparisonView(ui,comparisonPanel,comparison,current,plan=>{
    if(plan)current.preview(plan);else current.reset();
    changeTab("board");
    scrollTo(board);
  });
  if (topic) chartView(ui,topic,charts);
}

// The architect returns validated dimensions, measures, questions and styles.
// Bars are drawn from independently compiled groups and link back to every id.
function chartView(ui, topic, charts) {
  const {box, node, button, objects, action, icon, number, locate, svg, inspect} = ui;
  const details=box("op-surface op-chart-list");
  const group=box("op-chart-grid");
  const choices=[];
  topic.append(box("op-toolbar",box("op-inline",icon("network"),node("h2","本轮专题分析")),
    node("small","架构 Agent 选择维度和指标 · 数值来自交付时的固定快照，不随本地试算变化")),group,details);
  function view(btn,chart,row) {
    choices.forEach(el=>el.setAttribute("aria-pressed",String(el===btn)));
    const items=box("op-chart-items");
    for(const key of row.ids) {
      const obj=objects.get(key);
      const link=button(obj.name,()=>locate(obj),"op-text-btn");
      link.dataset.member=key;
      items.append(link);
    }
    details.replaceChildren(box("op-flex",node("h3",row.label+" · "+chart.metric+" "+number(row.value)),
      node("small","可查看 "+row.ids.length+" 条依据")),items);
    ui.chartContext({chart:{axis:chart.axis,row:chart.rows.indexOf(row)}});
    if(row.ids.length && !topic.hidden) inspect(objects.get(row.ids[0]),true);
  }
  charts.forEach((chart,i)=>{
    const cells=box("op-cells "+chart.style);
    const panel=box("op-surface op-chart",node("small","专题 "+(i+1)+" / "+chart.metric),node("h2",chart.title),
      node("p",chart.dimension.split(" · ")[0]+" · "+(chart.sort==="desc"?"由高到低":"由低到高")+" · 选择图形查看明细","op-caption"),cells);
    panel.dataset.axis=chart.axis;
    const max=Math.max(1,...chart.rows.map(row=>row.value));
    for (const row of chart.rows) {
      const btn=button("",()=>view(btn,chart,row),"op-chart-button");
      btn.append(node("span",row.label));
      const ratio=row.value/max;
      const bar=svg("svg",{viewBox:"0 0 200 26",preserveAspectRatio:"none","aria-hidden":"true"});
      if(chart.style==="columns") {
        bar.setAttribute("viewBox","0 0 42 116");
        bar.append(svg("rect",{x:4,y:116-116*ratio,width:34,height:116*ratio,rx:4}));
      } else if (chart.style==="dots") {
        bar.append(svg("line",{x1:6,y1:13,x2:6+188*ratio,y2:13,stroke:"currentColor","stroke-width":2}),
          svg("circle",{cx:6+188*ratio,cy:13,r:5}));
      } else {
        bar.append(svg("rect",{x:0,y:6,width:200*ratio,height:14,rx:4}));
      }
      btn.append(bar,node("b",number(row.value)));
      choices.push(btn);
      cells.append(btn);
    }
    group.append(panel);
  });
  if(choices.length) choices[0].click();
}

// No hidden agent context is included. Each public offer is independently
// validated for the same revision and task conditions before this view exists.
function comparisonView(ui, target, record, board, activate) {
  const {delivery, box, node, button, icon, action, objects, number, rowsTable, locate} = ui;
  const {plans, votes, decision} = record;
  const adopted = delivery.candidate;
  const modes={"delegated":"受托裁决","local-user":"人工裁决","automated-test":"测试裁决",
    "agent-vote":"专家表决","model-review":"评审推荐",consensus:"专家共识"};
  const option=plans.find(p=>p.id===decision.option_id);
  const based=plans.find(p=>p.id===decision.based_on);
  const verdict=option?"采用"+option.proposer+"方案":based?"在"+based.proposer+"方案上调整":adopted.title;
  const tally=plans.map(p=>votes[p.id]);
  const voting=tally.every(Number.isInteger);
  const title=box("op-inline",box("op-indicator",icon("check"),modes[decision.operator]||"已裁决"),
    node("h2",verdict));
  if(voting) title.append(node("strong",tally.join(" ∶ "),"op-vote"));
  const result=box("op-flex",title);
  if(board?.reset && delivery.network) {
    const back=action("查看最终方案","map",()=>activate(null),"op-btn op-primary");
    back.dataset.final="true";
    result.append(back);
  }
  const note=node("p",decision.rationale,"op-verdict-text");
  const summary=box("op-surface op-verdict",result,note);
  if(delivery.network)summary.append(node("small","专家可以引用本轮本体函数算出的可行名单，也可以自行填写去向。两种方式均逐项核验。","op-caption"));
  const grid=box("op-chart-grid");
  target.append(summary,grid);
  for(const plan of plans) {
    const status=option===plan?"已采用":based===plan?"调整基础":voting?votes[plan.id]+" 票":"备选提案";
    const badge=node("span",voting&&option===plan?votes[plan.id]+" 票 · "+status:status,"op-ribbon");
    const header=box("op-flex",node("strong",plan.proposer),badge);
    const body=box("op-surface op-offer",header,node("h2",plan.title));
    if(delivery.network)body.append(node("small",plan.assignment_ref?"引用本轮可行名单 "+plan.assignment_ref:"专家自拟名单","op-caption"));
    body.dataset.offer=plan.id;
    if(plan===option || plan===based) body.classList.add("is-base");
    for(const [label,key] of [["目标","objective"],["理由","rationale"],["风险","risk"]]) {
      if(plan[key])body.append(box("op-offer-line",node("b",label),node("span",plan[key])));
    }
    if(board?.preview && delivery.network && !delivery.custom && plan.assignments) {
      const preview=action("在图上查看这份提案","map",()=>activate(plan),"op-btn");
      preview.dataset.inspectOffer=plan.id;
      body.append(preview);
    }
    grid.append(body);
  }
  if(!delivery.network)return;
  const unit=ui.snapshot.scene.delivery.dispatch.unit;
  const indicators=Object.keys(adopted.verified);
  const metrics=indicators.map(key=>{
    const label=["完成量","待分配量"].includes(key)?key+"（"+unit+"）":key;
    return [label,...plans.map(p=>number(p.verified[key])),node("b",number(adopted.verified[key]))];
  });
  const name=id=>objects.get(id)?.name || "待分配";
  const jobs=Object.keys(delivery.network.jobs);
  const changed=jobs.filter(key=>plans.some(p=>p.assignments[key]!==adopted.assignments[key]));
  const byPerson=changed.map(key=>{
    const link=button(name(key),()=>locate(objects.get(key)),"op-text-btn");
    link.dataset.diff=key;
    return [link,...plans.map(p=>name(p.assignments[key])),node("b",name(adopted.assignments[key]))];
  });
  const columns=plans.map(p=>p.proposer).concat("最终方案");
  const checks=box("op-surface op-compare-table",node("h3","同一条件下的核验结果"),
    rowsTable(["指标",...columns],metrics),
    node("small","优先级加权量为各项用量乘登记优先级后求和。只核对可行性，不宣称全局最优。"));
  const differences=box("op-surface op-compare-table",node("h3","去向不同的记录 · "+changed.length+" 项"),
    changed.length?rowsTable(["对象",...columns],byPerson):node("p","两份建议与最终方案的去向一致。"));
  target.append(box("op-compare-grid",checks,differences),
    node("small","显示交付时的完整提案。切换提案或查看最终方案会还原本页试算，不会改写任务、裁决或本体。","op-caption"));
}
