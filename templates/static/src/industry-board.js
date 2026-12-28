/* Paths are traversed from the selected product. A company can have multiple
 * paths. Keep paths separate from distinct company counts at every level. */
function industryBoard(ui) {
  const {snapshot, objects, board, experience, node, box, button, action, field, svg, interactive, walk,
    byType, switcher, stat, rowsTable, inspect, locate, context, scrollTo} = ui;
  const products=byType("product");
  const event=byType("industry-event")[0];
  const source=walk(event,"subject")[0] || products[0];
  let product=source, branch="", company="", view="flows", term="", multi=false, change=10, share=25;
  function derive() {
    const children=walk(product,"downstream").map(child=>({child,companies:walk(child,"operates",true)}))
      .sort((a,b)=>b.companies.length-a.companies.length || a.child.id.localeCompare(b.child.id));
    const paths=new Map();
    for(const {child,companies} of children) {
      for(const firm of companies) {
        if(!paths.has(firm))paths.set(firm,[]);
        paths.get(firm).push(child);
      }
    }
    const all=[...paths].sort((a,b)=>b[1].length-a[1].length || a[0].name.localeCompare(b[0].name,"zh-CN"));
    const count=all.reduce((n,[,via])=>n+via.length,0);
    const overlap=all.filter(([,via])=>via.length>1);
    const shown=all.filter(([firm,via])=>(!multi || via.length>1)&&(!branch||via.some(item=>item.id===branch))&&
      [firm.id,firm.name,...via.map(v=>v.name)].join(" ").toLowerCase().includes(term.trim().toLowerCase()));
    return {children, paths, count, all, overlap, shown};
  }
  function select(key) {
    const obj=objects.get(key);
    if(obj?.type==="company") {
      company=key;
      inspect(obj,true);
      if(!derive().paths.get(obj)?.some(p=>p.id===branch)) branch="";
    } else if(obj?.type==="product") {
      if(derive().children.some(row=>row.child===obj)) {
        branch=key===branch?"":key;
      } else {
        product=obj;branch="";
      }
      company="";multi=false;term="";
      inspect(obj,true);
    }
    draw();
  }
  function reset() {
    branch="";company="";term="";multi=false;product=source;change=10;share=25;view="flows";
    draw();
  }
  function flowGraph(data) {
    const {children,paths,count}=data;
    if(!children.length) return box("op-empty","当前样例中该产品没有直接下游经营路径。",button("返回事件主体",reset,"op-btn"));
    const height=Math.max(425,children.length*68+65);
    const graph=svg("svg",{class:"op-flowchart",viewBox:"0 0 900 "+height,role:"group","aria-label":"下游产品与经营企业的路径分布"});
    const top=39, span=(height-top-16)/children.length;
    const defs=svg("defs",{});
    const pattern=svg("pattern",{id:"i-grid",width:22,height:22,patternUnits:"userSpaceOnUse"});
    pattern.append(svg("circle",{cx:1,cy:1,r:1,fill:"#384366"}));
    defs.append(pattern);
    graph.append(defs,svg("rect",{width:900,height,fill:"url(#i-grid)"}));
    const text=(x,y,str,cls,anchor="start")=>svg("text",{x,y,class:cls,"text-anchor":anchor},str);
    graph.append(text(34,34,product===source?"事件主体":"所选产品","op-f-caption"),
      text(385,34,"直接下游","op-f-caption"),text(792,34,"关联企业","op-f-caption","middle"));
    const mid=height/2+16;
    let cursor=mid-Math.min(166,count*4)/2;
    const colors=["#71E0CD","#8CABFF","#EDBA76","#AB9DFF","#7CC6FC","#E79CCE"];
    const via=paths.get(objects.get(company)) || [];
    const max=Math.max(1,...children.map(row=>row.companies.length));
    children.forEach(({child,companies},i)=>{
      const n=companies.length, y=top+span*(i+.5), c=colors[i%colors.length];
      const width=Math.max(1,Math.min(166,count*4)*n/Math.max(count,1));
      const half=Math.max(1,Math.min(span*.32,n*2));
      const start=cursor;cursor+=width;
      const hot=branch?branch===child.id:!company||via.includes(child);
      const path=`M215 ${start} C296 ${start} 296 ${y-half} 365 ${y-half} L365 ${y+half} C296 ${y+half} 296 ${cursor} 215 ${cursor} Z`;
      const g=interactive(svg("g",{class:"op-f-branch"+(hot?"":" muted")}),
        child.name+" · "+n+" 家关联企业",()=>select(child.id));
      g.append(svg("path",{d:path,fill:c,class:"op-ribbon"}),
        svg("rect",{"data-branch":child.id,x:364,y:y-22,width:195,height:44,rx:9,fill:"#1E304B",stroke:branch===child.id?c:"#384F70"}),
        svg("rect",{x:364,y:y-18,width:5,height:36,rx:3,fill:c}),
        text(382,y+6,child.name.length>10?child.name.slice(0,9)+"…":child.name,"op-f-label"),
        svg("path",{d:`M559 ${y} H748`,class:"op-f-edge",stroke:c}),
        svg("rect",{x:580,y:y-6,width:n/max*153,height:12,rx:6,fill:c}),
        text(791,y+7,n+" 家","op-f-count","middle"));
      graph.append(g);
    });
    const hub=interactive(svg("g",{"data-start":product.id}),product.name,()=>{branch="";company="";draw();});
    hub.append(svg("rect",{x:29,y:mid-87,width:188,height:174,rx:16,fill:"#1B2C49",stroke:"#495F89"}),
      text(123,mid-40,product.name.length>10?product.name.slice(0,9)+"…":product.name,"op-f-start","middle"),
      text(123,mid+11,count,"op-f-total","middle"),text(123,mid+44,"经营路径","op-f-caption","middle"));
    graph.append(hub);
    return box("op-flows",graph);
  }
  function matrix(data) {
    const rows=box("op-matrix");
    const labels=box("op-matrix-row",node("span","业务主档"));
    for(const {child} of data.children) labels.append(button(child.name,()=>select(child.id),"op-matrix-head"));
    rows.append(labels);
    if(!data.all.length) rows.append(node("p","当前没有企业路径","op-caption"));
    for (const [firm,via] of data.all) {
      const row=box("op-matrix-row",button(firm.name,()=>select(firm.id),"op-matrix-firm"));
      for (const {child} of data.children) {
        const present=via.includes(child);
        const cell=button(present?"●":"·",()=>select(firm.id),"op-cell"+(present?" yes":""));
        cell.setAttribute("aria-label",firm.name+(present?" 经营 ":" 无已知路径 ")+child.name);
        cell.disabled=!present;
        row.append(cell);
      }
      rows.append(row);
    }
    return rows;
  }
  function detail(data) {
    const selected=objects.get(company)||objects.get(branch)||product;
    const group=data.children.find(e=>e.child===selected);
    const affected=group?.companies||[];
    const via=data.paths.get(selected);
    const title=via?"企业经营路径":group?"下游产品":"覆盖范围";
    const panel=box("op-focus op-industry-focus",box("op-flex",node("h3",title),
      action("查看依据","evidence",()=>locate(selected),"op-text-btn")),node("strong",selected.name));
    if(via) {
      const flow=box("op-paths");
      for(const child of via) flow.append(button(product.name+" → "+child.name,()=>select(child.id),"op-tag"));
      panel.append(flow,node("p","该企业按编码计 1 家，沿 "+via.length+" 条经营路径关联。"));
    } else if(group) {
      const common=affected.filter(f=>data.paths.get(f).length>1);
      panel.append(node("p",affected.length+" 家关联企业，其中 "+common.length+" 家还经营其他下游产品。"),
        box("op-tags",...affected.slice(0,3).map(f=>button(f.name,()=>select(f.id),"op-tag"))));
    } else {
      const leader=data.children[0];
      panel.append(node("p",leader?leader.child.name+"关联 "+leader.companies.length+" 家。多条经营路径可以指向同一家企业，汇总按企业编码去重。":"样例中没有下游关联。"));
    }
    if(data.all.length) panel.append(action("定位企业清单","arrow",()=>scrollTo(board.querySelector(".op-table")),"op-btn op-primary"));
    return panel;
  }
  function whatIf() {
    const body=box("op-assumption",box("op-flex",node("h3","成本敏感性"),node("small","假设试算")));
    const delta=node("b");
    const bar=node("progress");bar.max=50;bar.setAttribute("aria-label","单位成本增幅");
    function update() {
      delta.textContent="+"+(change*share/100).toFixed(2)+"%";
      bar.value=change*share/100;
      sendContext();
    }
    const slider=(label,id,value,max,setter)=>{
      const slider=ui.range(label,id,value,0,max,"%",setter);
      slider.querySelector("input").addEventListener("input",e=>setter(e.target.valueAsNumber));
      return slider;
    };
    body.append(slider("原材料涨幅","price",change,50,n=>{change=n;update();}),
      slider("该原料成本占比","share",share,100,n=>{share=n;update();}),
      box("op-flex",node("span","单位成本增幅"),delta),bar,
      node("p","涨幅 × 占比，假设用量与其他成本不变。参数为手动假设，未使用企业财报。","op-caption"));
    update();
    return body;
  }
  function ledger() {
    const search=node("input");
    search.type="search";
    search.placeholder="企业名称或编码";
    search.setAttribute("aria-label",search.placeholder);
    search.value=term;
    const total=node("small");
    const list=box("op-data");
    function show() {
      const {shown}=derive();
      total.textContent=shown.length+" 家"+(branch?" · "+objects.get(branch).name:"");
      const table=rowsTable(["企业名称","企业编码","关联的下游产品","路径数","核查"],shown.map(([firm,via])=>{
        const link=button(firm.name,()=>{
          select(firm.id);
          scrollTo(board.querySelector(".op-industry-focus"));
        },"op-text-btn");
        link.dataset.object=firm.id;
        return [link,firm.id,box("op-inline",...via.map(p=>button(p.name,()=>select(p.id),"op-tag"))),via.length,
          button("原始依据",()=>locate(firm),"op-text-btn")];
      }));
      list.replaceChildren(shown.length?table:node("p","没有匹配的候选企业。","op-empty"));
    }
    search.addEventListener("input",()=>{term=search.value;show();});
    const seg=switcher([["all","全部路径"],["multi","跨产品经营"]],multi?"multi":"all",value=>{
      multi=value==="multi";draw();
    },"核查范围");
    const left=box("op-inline",node("h2","候选企业"),total);
    if(branch) left.append(button("清除产品筛选 ×",()=>select(branch),"op-tag"));
    show();
    return box("op-surface op-table",box("op-toolbar",left,box("op-inline",seg,search)),list);
  }
  function sendContext() {
    context({subject:product.id,branch,selected:company||branch||product.id,assumptions:{price_change:change,cost_share:share}});
  }
  function draw() {
    const data=derive();
    const picker=field("起始产品",products.map(p=>[p.id,p.name]),product.id,value=>{
      product=objects.get(value);company="";branch="";term="";multi=false;draw();
    },"product");
    const header=box("op-toolbar",box("op-inline",box("op-indicator",ui.icon("network"),
      node("span",product===source&&event?event.name:"产品探索")),node("span",experience.region,"op-region")),
      box("op-inline",picker,action("还原","refresh",reset)));
    const stats=box("op-stats op-industry-stats",stat("直接下游",data.children.length,"种","按产品编码归集"),
      stat("候选企业",data.all.length,"家","按企业编码去重","op-success"),
      stat("经营路径",data.count,"条","主体 → 产品 → 企业"),
      stat("跨产品经营",data.overlap.length,"家","至少两种下游产品"));
    const visual=box("op-surface op-visual",box("op-flex op-visual-head",box("op-inline",node("h2","经营关系"),
      node("small","选择下游产品以联动企业清单")),switcher([["flows","流向","network"],["matrix","矩阵"]],view,id=>{view=id;draw();},"关系图表")),
      view==="flows"?flowGraph(data):matrix(data));
    const side=box("op-surface op-side",detail(data),whatIf());
    board.replaceChildren(header,stats,box("op-grid",visual,side),node("p",experience.caption,"op-caption"),ledger());
    inspect(objects.get(company)||objects.get(branch)||product,true);
    sendContext();
  }
  draw();
  return {select};
}
