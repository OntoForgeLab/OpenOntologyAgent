// Standard record view. Field order comes from the developer's validated selection.
(() => {
  const fields = [] /* FIELD_ORDER */;
  const snapshot = JSON.parse(document.getElementById("scene-snapshot").textContent);
  const records = snapshot.objects.filter(item => item.type === snapshot.record_view.object_type);
  const byId = new Map(snapshot.objects.map(item => [item.id, item.name]));
  const byName = id => document.getElementById(id);
  const list = byName("result-list"), detail = byName("result-detail");
  function element(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }
  function display(value) {
    if (value == null || value === "") return "未填写";
    if (typeof value === "object") return JSON.stringify(value);
    return byId.get(value) || String(value);
  }
  const select = document.createElement("select");
  select.dataset.test = "primary-filter";
  select.setAttribute("aria-label", "按名称或编号筛选");
  select.add(new Option("全部记录", "all"));
  for (const row of records) select.add(new Option(row.name + " · " + row.id, row.id));
  byName("filter-bar").replaceChildren(select);
  byName("app-title").textContent = snapshot.scene.name;
  byName("app-description").textContent = "选择记录查看原始字段和关联对象";
  const notice = element("p", "已启用标准记录组件。本次交付仅包含内置视图，未包含自定义页签。");
  notice.setAttribute("role", "status");
  document.querySelector(".page-header").after(notice);
  function inspect(row) {
    const data = element("dl", "");
    for (const key of fields) {
      if (!Object.hasOwn(row.properties || {}, key)) continue;
      data.append(element("dt", key), element("dd", display(row.properties[key])));
    }
    const links = element("ul", "");
    for (const edge of snapshot.links || []) {
      if (edge.source !== row.id && edge.target !== row.id) continue;
      const other = edge.source === row.id ? edge.target : edge.source;
      links.append(element("li", edge.type + " · " + display(other)));
    }
    detail.replaceChildren(element("h2", row.name), element("p", row.id), data, links);
  }
  function render() {
    const visible = records.filter(row => select.value === "all" || row.id === select.value);
    byName("summary").textContent = "当前 " + visible.length + " 条，共 " + records.length + " 条";
    list.replaceChildren();
    for (const row of visible) {
      const values = fields.filter(key => Object.hasOwn(row.properties || {}, key)).slice(0, 2);
      const button = element("button", [row.name, ...values.map(key => display(row.properties[key]))].join(" · "));
      button.type = "button";
      button.dataset.test = "result";
      button.dataset.id = row.id;
      button.onclick = () => inspect(row);
      list.append(button);
    }
    if (visible.length) inspect(visible[0]);
    else detail.replaceChildren();
  }
  select.onchange = render;
  render();
})();
