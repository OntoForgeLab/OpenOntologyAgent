/* Domain workspaces use the same published objects and links as the Agent's record view. */
(() => {
  "use strict";
  const snapshot = JSON.parse(document.getElementById("scene-snapshot").textContent);
  const kind = snapshot.scene.delivery?.capability || snapshot.scene.kind;
  const titles = {"supply-impact": "影响分析", "shelter-allocation": "安置调配", "service-recovery": "恢复进程",
    "resource-dispatch": "调度推演"};
  const spec = snapshot.scene.delivery?.workspace;
  if (!spec && !Object.hasOwn(titles, kind)) return;

  const objects = new Map(snapshot.objects.map(o => [o.id, o]));
  const byType = type => snapshot.objects.filter(o => o.type === type);
  const relations = new Map(snapshot.models.flatMap(m => m.links).map(r => [r.id, r.name]));
  const types = new Map(snapshot.models.flatMap(m => m.objects).map(t => [t.id, t]));
  const outgoing = new Map(), incoming = new Map();
  function index(map, key, edge) {
    if (!map.has(key)) map.set(key, []);
    map.get(key).push(edge);
  }
  for (const e of snapshot.links || []) {
    if (!objects.has(e.source) || !objects.has(e.target)) continue;
    index(outgoing, e.source, e);
    index(incoming, e.target, e);
  }
  function walk(obj, relation, reverse = false) {
    const links = (reverse ? incoming : outgoing).get(obj?.id) || [];
    return [...new Set(links.filter(e => e.type === relation).map(e => reverse ? e.source : e.target))].map(id => objects.get(id));
  }
  function node(tag, content, className) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (content != null) el.textContent = String(content);
    return el;
  }
  function button(label, action, className) {
    const el = node("button", label, className);
    el.type = "button";
    el.addEventListener("click", action);
    return el;
  }
  function field(label, opts, initial, onChange, key) {
    const wrapper = node("label", label, "ew-field");
    const el = node("select");
    el.dataset.control = key;
    for (const [value, name] of opts) el.add(new Option(name, value));
    if (initial != null) el.value = initial;
    el.addEventListener("change", () => onChange(el.value));
    wrapper.append(el);
    return wrapper;
  }
  function rowsTable(headings, rows) {
    const wrap = node("div", null, "ew-table-wrap"), table = node("table");
    const head = table.createTHead().insertRow();
    for (const heading of headings) {
      const th = node("th", heading);
      th.scope = "col";
      head.append(th);
    }
    const body = table.createTBody();
    for (const cells of rows) {
      const row = body.insertRow();
      for (const cell of cells) {
        const td = row.insertCell();
        if (cell instanceof Node) td.append(cell);
        else td.textContent = cell ?? "未注明";
      }
    }
    wrap.append(table);
    return wrap;
  }
  function statCards(items) {
    const section = node("div", null, "ew-stats");
    for (const [label, value] of items) {
      const card = node("div");
      card.append(node("span", label), node("strong", value));
      section.append(card);
    }
    return section;
  }
  function sourceLink(value) {
    try {
      const url = new URL(value);
      if (url.protocol !== "https:" && url.protocol !== "http:") return null;
      const a = node("a", "查看发布原文 ↗");
      a.href = url.href;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      return a;
    } catch { return null; }
  }

  const heading = document.querySelector(".page-header");
  // A custom shell may put the details beside the workspace. Only toggle
  // outermost record containers so we preserve the app's own hidden state.
  const recordRoots = [...document.querySelectorAll("#filter-bar, #summary, .workspace, #result-list, #result-detail")];
  const recordSections = recordRoots.filter(el => !recordRoots.some(parent => parent !== el && parent.contains(el)));
  const nav = node("nav", null, "ew-nav");
  nav.setAttribute("aria-label", "应用视图");
  const workspace = node("section", null, "ew-workspace");
  workspace.id = "domain-workspace";
  const content = node("div", null, "ew-main");
  const lineage = node("aside", null, "ew-lineage");
  lineage.setAttribute("aria-label", "证据链");
  workspace.append(content, lineage);
  heading.after(nav, workspace);
  const workButton = button(spec?.title ?? titles[kind], () => showView(true));
  const recordsButton = button("原始记录", () => showView(false));
  nav.append(workButton, recordsButton);
  // app.js runs before the platform views. Move the actual nodes to preserve
  // their listeners and local state across tab changes.
  const extraViews = new Map();
  function showView(work, selected = null) {
    workspace.hidden = !work;
    const records = !work && !selected;
    recordSections.forEach(el => { el.hidden = !records; });
    workButton.setAttribute("aria-pressed", String(work));
    recordsButton.setAttribute("aria-pressed", String(records));
    for (const [panel, tab] of extraViews) {
      panel.hidden = panel !== selected;
      tab.setAttribute("aria-pressed", String(panel === selected));
    }
  }

  let trail = [];
  function inspect(obj, reset = false) {
    if (!obj) return;
    if (reset) trail = [];
    const visited = trail.findIndex(o => o.id === obj.id);
    if (visited >= 0) trail = trail.slice(0, visited);
    trail.push(obj);
    const schema = types.get(obj.type);
    const typeName = schema?.name || obj.type;
    const source = sourceLink(obj.properties?.url || obj.properties?.source_url);
    lineage.replaceChildren(node("h2", "证据链"));
    const breadcrumbs = node("div", null, "ew-trail");
    trail.slice(0,-1).forEach(item => {
      breadcrumbs.append(button(item.name, () => inspect(item), "ew-link"), document.createTextNode(" › "));
    });
    breadcrumbs.append(node("span", typeName));
    const title = node("h3", obj.name);
    title.dataset.objectId = obj.id;
    lineage.append(breadcrumbs, title);
    const dl = node("dl", null, "ew-props");
    const properties = obj.properties || {};
    for (const f of schema?.fields || []) {
      if (!(f.name in properties) || ["source_id", "source_url", "url"].includes(f.name)) continue;
      const row = node("div");
      row.append(node("dt", f.label || f.name), node("dd", properties[f.name] ?? "未注明"));
      dl.append(row);
    }
    if (dl.children.length) lineage.append(dl);
    if (source) lineage.append(source);
    const groupMap = new Map();
    for (const reverse of [false, true]) {
      for (const edge of (reverse ? incoming : outgoing).get(obj.id) || []) {
        const near = objects.get(reverse ? edge.source : edge.target);
        const rel = relations.get(edge.type) || edge.type;
        const key = reverse ? (types.get(near.type)?.name || near.type) + " · " + rel + " → 本条" : rel;
        if (!groupMap.has(key)) groupMap.set(key, new Map());
        groupMap.get(key).set(near.id, near);
      }
    }
    for (const [name, neighbors] of groupMap) {
      const details = node("details", null, "ew-related");
      details.append(node("summary", name + "（" + neighbors.size + "）"));
      for (const next of neighbors.values()) {
        const b = button(next.name, () => inspect(next), "ew-link");
        b.dataset.target = next.id;
        details.append(b);
      }
      lineage.append(details);
    }
  }
  function drill(obj, label) {
    if (!obj) return "未注明";
    const b = button(label ?? obj.name, () => inspect(obj, true), "ew-link");
    b.dataset.object = obj.id;
    return b;
  }
  function section(title, text) {
    const s = node("div", null, "ew-block");
    s.append(node("h2", title));
    if (text) s.append(node("p", text, "ew-note"));
    content.append(s);
    return s;
  }
  const number = value => Number(value).toLocaleString("zh-CN", {maximumFractionDigits: 6});
  function supplyImpact() {
    const products = byType("product");
    if (!products.length) return;
    const sourceEvent = byType("industry-event")[0];
    const defaultProduct = walk(sourceEvent, "subject")[0] || products[0];
    const block = section("原材料影响分析", "沿直接下游产品及企业经营关系筛选待核查企业。");
    const output = node("div");
    function render(id) {
      const product = objects.get(id);
      const downstream = walk(product, "downstream");
      const paths = new Map();
      for (const item of downstream) {
        for (const company of walk(item, "operates", true)) {
          if (!paths.has(company)) paths.set(company, []);
          paths.get(company).push(item);
        }
      }
      const rows = Array.from(paths, ([company, items]) => {
        const links = node("div");
        for (const item of items) links.append(drill(item), document.createTextNode(" "));
        return [drill(company), links];
      });
      output.replaceChildren(statCards([["起始产品", product.name], ["直接下游产品", downstream.length], ["候选企业", paths.size]]),
        rowsTable(["企业", "经营的下游产品"], rows));
      inspect(product, true);
    }
    block.append(field("起始产品", products.map(p => [p.id, p.name]), defaultProduct.id, render, "product"), output);
    render(defaultProduct.id);
  }

  function shelterAllocation() {
    const decision = snapshot.shelter_decision;
    const custom = decision && snapshot.verified_delivery?.custom;
    const households = byType("household");
    const unavailable = new Set(decision?.closed_site_ids || decision?.closed_ids || []);
    if (decision?.closed) unavailable.add(decision.closed);
    const shelters = byType("shelter").filter(s => !unavailable.has(s.id));
    const hasEligibility = snapshot.links.some(edge => edge.type === "eligible");
    const allowed = new Map(households.map(h => [h, hasEligibility ? walk(h, "eligible") : shelters]));
    const needs = h => Number(h.properties.people);
    const usable = (h, s) => !h.properties.accessible || s.properties.accessible;
    const block = section("安置方案", decision
      ? (decision.site ? `演练中已关闭${decision.site}。` : "") +
        `无障碍需求 ${decision.need} 人，可用 ${decision.capacity} 个名额。采用「${decision.title}」。`
      : "按家庭整体分配。优先安排高优先级家庭，同等优先级先处理选择较少的家庭。");
    const output = node("div");
    function allocate(closed, retained = new Map()) {
      const remaining = new Map(shelters.filter(s => s.id !== closed).map(s => [s, Number(s.properties.capacity)]));
      const placements = new Map();
      function place(h, s) {
        placements.set(h, s);
        remaining.set(s, remaining.get(s) - needs(h));
      }
      for (const [h, s] of retained) {
        if (s && remaining.has(s)) place(h, s);
      }
      const options = h => allowed.get(h).filter(s => remaining.has(s) && usable(h, s) && remaining.get(s) >= needs(h));
      const pending = households.filter(h => !placements.has(h));
      pending.sort((a,b) => {
        if (decision) {
          const accessible = Number(b.properties.accessible) - Number(a.properties.accessible);
          const size = decision.id === "small" ? needs(a) - needs(b) : 0;
          return accessible || size || b.properties.priority - a.properties.priority
            || needs(b) - needs(a) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
        }
        return b.properties.priority - a.properties.priority
          || options(a).length - options(b).length || needs(b) - needs(a) || a.id.localeCompare(b.id);
      });
      for (const h of pending) {
        const candidates = options(h).sort((a,b) => Number(a.properties.accessible) - Number(b.properties.accessible)
          || remaining.get(a) - remaining.get(b) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
        if (candidates.length) place(h, candidates[0]);
      }
      return placements;
    }
    const original = decision?.assignments
      ? new Map(Object.entries(decision.assignments).map(([home, site]) => [objects.get(home), objects.get(site)]))
      : allocate("");
    function render(closed) {
      // Offline pages cannot execute extension code. A further closure can
      // show who is displaced, but only the workbench can approve a new plan.
      const plan = !closed ? original : custom
        ? new Map([...original].filter(([, site]) => site.id !== closed))
        : allocate(closed, original);
      const served = [...plan.keys()].reduce((sum,h) => sum + needs(h), 0);
      const demand = households.reduce((sum,h) => sum + needs(h), 0);
      const changed = households.filter(h => plan.get(h) !== original.get(h)).length;
      const spare = new Map(shelters.filter(s => s.id !== closed).map(s => [s, Number(s.properties.capacity)]));
      for (const [home, site] of plan) spare.set(site, spare.get(site) - needs(home));
      function waitingReason(h) {
        const open = allowed.get(h).filter(s => spare.has(s));
        if (!open.length) return "没有开放且可匹配的安置点";
        const candidates = open.filter(s => usable(h, s));
        if (!candidates.length) return "没有可用的无障碍安置点";
        const max = Math.max(...candidates.map(s => spare.get(s)));
        if (custom && max >= needs(h)) return closed
          ? "需回到工作台重新核验" : "受「" + custom.name + "」约束，暂不能追加";
        return max === 0 ? "可匹配安置点已满" : `整户需 ${needs(h)} 人，单点最多余 ${max} 个名额`;
      }
      const table = rowsTable(["家庭", "人数", "需求", "安置点", "方案变化", "等待原因"], households.map(h => {
        const site = plan.get(h), prior = original.get(h);
        return [drill(h), needs(h), h.properties.accessible ? "无障碍" : "普通",
          site ? drill(site) : "等待安置", prior === site ? "—" : (prior?.name || "等待安置") + " → " + (site?.name || "等待安置"),
          site ? "—" : waitingReason(h)];
      }));
      output.replaceChildren(statCards([["已安置人数", served], ["待安置人数", demand-served], ["安排有变的家庭", changed]]), table);
      if (closed) {
        const note = node("div", null, "ew-preview");
        note.setAttribute("role", "status");
        const selected = [...unavailable, closed].map(id => objects.get(id).name).join("、");
        note.append(node("strong", custom ? "停用影响 · 尚未重新分配" : "本地试算 · 未提交"),
          node("p", custom ? "仅列出受停用影响的家庭，保留其他原安排。请回到工作台执行自定义核验和重新分配。"
            : "本地模拟重排，保留其他安置点的已入住家庭。原始方案与任务回放保持不变。"),
          node("p", "正式重算请返回工作台，核对累计停用点和需保留的安排。停用点为" + selected + "。"));
        output.prepend(note);
        inspect(objects.get(closed), true);
      }
    }
    block.append(field(unavailable.size ? "再关闭一个安置点" : "模拟关闭安置点",
      [["", unavailable.size ? "维持核验方案" : "全部开放"], ...shelters.map(s => [s.id,s.name])], "", render, "closed"), output);
    render("");
    if (households[0]) inspect(households[0], true);
  }

  function serviceRecovery() {
    const milestones = byType("milestone").sort((a,b) => a.properties.date.localeCompare(b.properties.date) || a.id.localeCompare(b.id));
    const services = byType("service");
    const dates = [...new Set(milestones.map(m => m.properties.date))];
    if (!dates.length) return;
    let cutoff = dates[dates.length - 1], serviceId = "";
    const block = section("恢复进程", "随评估日期查看当时已公开的服务状态、适用范围和依据。");
    const controls = node("div", null, "ew-controls");
    const output = node("div");
    function render() {
      const visible = milestones.filter(m => m.properties.date <= cutoff && (!serviceId || walk(m, "evaluates-service").some(s => s.id === serviceId)));
      const rows = [...visible].reverse().map(m => {
        const p = m.properties;
        const source = walk(m, "cites")[0];
        return [p.date, drill(m), p.scope || "—", p.status || "—", p.detail || "—",
          sourceLink(p.source_url || source?.properties?.url || source?.properties?.source_url) || "未注明"];
      });
      output.replaceChildren(statCards([["截至日期", cutoff], ["当前记录", visible.length], ["所选服务", objects.get(serviceId)?.name || "全部"]]),
        rowsTable(["公开日期", "事件", "范围", "状态", "进展", "出处"], rows));
      if (visible.length) inspect(visible.at(-1), true);
      else lineage.replaceChildren(node("h2", "证据链"), node("p", "截至所选日期尚无该服务的公开记录。"));
    }
    controls.append(field("截至日期", dates.map(d => [d,d]), cutoff, v => {cutoff=v; render();}, "date"),
      field("服务", [["", "全部服务"], ...services.map(s => [s.id,s.name])], "", v => {serviceId=v; render();}, "service"));
    block.append(controls, output);
    render();
  }
  function configuredView(view) {
    const schema = types.get(view.object_type);
    const fields = new Map(schema.fields.map(f => [f.name, f.label || f.name]));
    const rows = byType(view.object_type);
    const block = section(view.title, view.description);
    const controls = node("div", null, "ew-controls");
    const output = node("div");
    const filters = new Map();
    function input(label, type, key) {
      const wrapper = node("label", label, "ew-field");
      const control = node("input");
      control.type = type;
      control.dataset.control = key;
      if (type === "number") control.step = "any";
      control.placeholder = type === "search" ? "搜索名称" : "不限";
      control.addEventListener("input", render);
      wrapper.append(control);
      controls.append(wrapper);
      return control;
    }
    const search = input(schema.name + "名称", "search", "query");
    for (const key of view.filters || []) {
      const options = [...new Set(rows.map(r => r.properties[key]))];
      const element = field(fields.get(key), [["", "全部"], ...options.map(v => [v,v])], "", render, "filter-" + key);
      filters.set(key, element.querySelector("select"));
      controls.append(element);
    }
    const minimum = view.minimum_field && input("最低" + fields.get(view.minimum_field), "number", "minimum");
    const reset = button("重置筛选", () => {
      search.value = "";
      if (minimum) minimum.value = "";
      for (const select of filters.values()) select.value = "";
      render();
    }, "ew-link");
    controls.append(reset);
    block.append(controls, output);

    function render() {
      const term = search.value.trim().toLowerCase();
      const matches = rows.filter(row => row.name.toLowerCase().includes(term)
        && (!minimum || !minimum.value || row.properties[view.minimum_field] >= minimum.valueAsNumber)
        && [...filters].every(([key, select]) => !select.value || row.properties[key] === select.value));
      if (view.sort_desc) matches.sort((a, b) => b.properties[view.sort_desc] - a.properties[view.sort_desc]);
      const stats = [["匹配记录", String(matches.length)]];
      for (const key of view.totals || []) {
        stats.push([fields.get(key) + "合计", number(matches.reduce((sum,r) => sum + r.properties[key], 0))]);
      }
      output.replaceChildren(statCards(stats));
      if (view.group_by && matches.length) {
        const groups = new Map();
        for (const row of matches) index(groups, row.properties[view.group_by], row);
        const panel = node("div", null, "ew-groups");
        panel.append(node("span", "按" + fields.get(view.group_by) + "查看", "ew-note"));
        for (const [name, items] of groups) {
          const select = filters.get(view.group_by);
          const group = button(name + " · " + items.length, () => {
            select.value = select.value === name ? "" : name;
            render();
          }, "ew-group");
          group.dataset.group = name;
          group.setAttribute("aria-pressed", String(select.value === name));
          panel.append(group);
        }
        output.append(panel);
      }
      if (!matches.length) {
        output.append(node("p", "未找到符合条件的记录，请调整筛选。", "ew-note"));
        lineage.replaceChildren(node("h2", "证据链"), node("p", "暂无可查看的记录。"));
        return;
      }
      const headings = [schema.name, ...view.columns.map(k => fields.get(k) + (k === view.sort_desc ? " ↓" : ""))];
      output.append(rowsTable(headings, matches.map(row => [drill(row), ...view.columns.map(k =>
        typeof row.properties[k] === "boolean" ? (row.properties[k] ? "是" : "否") : row.properties[k])])));
      inspect(matches[0], true);
    }
    render();
  }
  function customVerification(custom, offer) {
    // Match the workbench summary. Only additional fields come from the custom check.
    const standard = new Set(["rows", "served", "waiting", "summary", "verified", "assignments", "title",
      "rationale", "risk", "objective", "preferred", "reason", "conflict", "id", "producer", "proposer",
      "decision", "function", "validation", "revision", "result", "violation"]);
    const summary = node("aside", null, "ew-custom");
    summary.setAttribute("aria-label", "自定义函数核验摘要");
    const caption = node("div", null, "ew-custom-caption");
    caption.append(node("strong", "自定义核验"), node("span", custom.name + " · v" + custom.version));
    const rows = node("dl");
    function addRow(label, fields, empty) {
      const row = node("div"), values = node("dd");
      for (const [key, value] of fields) {
        const text = value == null || value === "" ? "未填写"
          : typeof value === "boolean" ? (value ? "是" : "否")
          : typeof value === "object" ? JSON.stringify(value) : String(value);
        const item = node("span");
        item.append(node("span", key), node("b", text));
        values.append(item);
      }
      if (!fields.length) values.textContent = empty;
      row.append(node("dt", label), values);
      rows.append(row);
    }
    addRow("现场参数", custom.inputs.map(input => [input.label || input.code, input.value]), "未传入额外参数");
    addRow("质量复算", Object.entries(offer).filter(([key]) => !standard.has(key)), "通过");
    summary.append(caption, rows);
    return summary;
  }
  const modules = {"supply-impact": supplyImpact, "shelter-allocation": shelterAllocation, "service-recovery": serviceRecovery};
  const delivery = snapshot.verified_delivery;
  if (delivery) {
    const offer = delivery.candidate;
    const panel = section("本次核验方案", offer.title);
    panel.classList.add("ew-approved");
    panel.append(node("p", offer.summary || offer.rationale));
    if (delivery.custom) panel.append(customVerification(delivery.custom, offer));
    panel.append(node("small", "核验函数 " + delivery.function.code + " · " + delivery.function.revision.slice(0, 12)
      + "　场景版本 " + delivery.scene_revision.slice(0, 12)));
    if (spec && offer.assignments) {
      const list = node("dl", null, "ew-assignments");
      for (const [item, dest] of Object.entries(offer.assignments)) {
        const origin = node("dt", objects.get(item)?.name || item);
        const target = node("dd", objects.get(dest)?.name || dest);
        origin.dataset.item = item;
        target.dataset.destination = dest;
        list.append(origin, target);
      }
      if (!list.children.length) list.append(node("dd", "暂无分配记录"));
      panel.append(list);
    }
  }
  const studio = !!snapshot.scene.delivery?.experience && typeof operations === "function";
  if (spec) configuredView(spec);
  else if (kind !== "resource-dispatch" && !(kind === "supply-impact" && studio)) modules[kind]();
  if (kind === "resource-dispatch" || studio) {
    operations({kind, snapshot, delivery, heading, nav, content, workspace, lineage, objects, types,
      node, button, field, walk, byType, rowsTable, inspect, number, drill, showView, recordsButton});
  }
  for (const panel of document.querySelectorAll("section[data-app-view]")) {
    // A layout section must never take the list or other core controls with it.
    const reserved = ".page-header, .workspace, #app-title, #app-description, #filter-bar, #summary, #result-list, #result-detail, #domain-workspace";
    if (panel.parentElement !== document.body || panel.matches(reserved) || panel.querySelector(reserved)) {
      panel.removeAttribute("data-app-view");
      continue;
    }
    const title = panel.dataset.appView.trim();
    const tab = button(title, () => showView(false, panel));
    tab.dataset.control = "app-view";
    panel.setAttribute("aria-label", title);
    recordsButton.before(tab);
    workspace.after(panel);
    extraViews.set(panel, tab);
  }
  showView(true);
})();
