"use strict";

const $ = (id) => document.getElementById(id);
const embedded = JSON.parse($("report-data").textContent);
const dialog = $("drawer");
const topicNames = {
  effect:"Wirkung", side_effect:"Sicherheitshinweis", price_availability:"Preis und Verfügbarkeit",
  usage_question:"Anwendung", other:"Sonstiges", spam:"Spam"
};
const reviewNames = {
  unreviewed:"Offen", stale:"Erneut zu prüfen", escalate:"Zur Fachprüfung",
  dismiss:"Kein weiterer Schritt", needs_info:"Information fehlt", reopen:"Wieder geöffnet"
};
const stageNames = {
  csv_import:"CSV-Import", classification:"KI-Analyse", openfda:"openFDA", csv_export:"CSV-Export"
};
const runNames = {
  complete:"Abgeschlossen", incomplete:"Nicht vollständig", running:"Läuft", interrupted:"Unterbrochen",
  failed:"Fehler", demo:"Regelbasierte Demo", offline:"Offline", ok:"Fertig", error:"Fehler"
};
const sentimentLabels = {positive:"Positiv",neutral:"Neutral",negative:"Negativ",open:"Analyse offen"};
const fmt = new Intl.NumberFormat("de-DE");
const percentage = new Intl.NumberFormat("de-DE", {style:"percent",maximumFractionDigits:1});
const storageKey = "campaign-insights-v2-reviews-" +
  (embedded.data.summary.dataset_kind || "preview") + "-" +
  (embedded.data.rows[0]?.history?.at(-1)?.classified_at || embedded.data.generated_at);
let state = embedded.data;
let evaluation = embedded.evaluation;
let csrfToken = "";
let browserSaved = true;
let localEvents = readLocalEvents();
let reviewPage = 0;
let allPage = 0;
const pageSize = 20;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}

function button(label, callback, className = "button") {
  const node = element("button", label, className);
  node.type = "button";
  node.addEventListener("click", callback);
  return node;
}

function helpButton(key, label) {
  const node = button("?", () => openHelp(key), "help");
  node.setAttribute("aria-label", label);
  return node;
}

function dateLabel(value) {
  return value ? new Date(value).toLocaleString("de-DE", {dateStyle:"short", timeStyle:"short"}) : "–";
}

function readLocalEvents() {
  if (embedded.interactive) return [];
  try {
    const events = JSON.parse(localStorage.getItem(storageKey) || "[]");
    if (Array.isArray(events)) {
      return events.filter(e => e && typeof e.comment_id === "string" &&
        Number.isInteger(e.version_id) && Object.hasOwn(reviewNames, e.decision) &&
        typeof e.note === "string" && typeof e.reviewer === "string");
    }
  } catch {
    browserSaved = false;
  }
  return [];
}

function activeReview(row) {
  const last = localEvents.findLast(e => e.comment_id === row.id);
  if (!last) return row.review;
  const reviewState = last.version_id === row.version_id ? last.decision : "stale";
  return {state:reviewState, event:last, closed:["escalate", "dismiss"].includes(reviewState)};
}

function filtered() {
  const product = $("product").value;
  const campaign = $("campaign").value;
  const query = $("search").value.trim().toLocaleLowerCase("de");
  return state.rows.filter(row => {
    const matchesProduct = !product || (product === "__unassigned" ? !row.product_id : row.product_id === product);
    const searchable = [row.id, row.text, row.reason, row.product_name, row.campaign_name].join(" ").toLocaleLowerCase("de");
    return matchesProduct && (!campaign || campaign === row.campaign_id) && (!query || searchable.includes(query));
  });
}

function fillSelect(control, entries, label) {
  const selected = control.value;
  control.replaceChildren(new Option(label, ""));
  for (const [value, title] of entries) control.append(new Option(title, value));
  control.value = [...control.options].some(option => option.value === selected) ? selected : "";
}

function setFilters() {
  fillSelect($("product"), [...state.products.map(p => [p.id,p.name]), ["__unassigned","Ohne Produktzuordnung"]], "Alle Produkte");
  const campaigns = new Map();
  for (const row of state.rows) {
    if (row.campaign_id) campaigns.set(row.campaign_id,row.campaign_name);
  }
  fillSelect($("campaign"), campaigns, "Alle Kampagnen");
}

function renderProvenance() {
  const summary = state.summary;
  const latest = state.runs[0];
  const kind = summary.dataset_kind === "synthetic" ? "Synthetische Daten" :
    summary.dataset_kind === "supplied" ? "Bereitgestellte Daten" : "Warte auf erste Lieferung";
  const tags = [kind, runNames[summary.status] || "Bereit"];
  if (latest) tags.push(latest.model + " · " + latest.provider);
  $("provenance").replaceChildren(...tags.map(t => element("span",t,"pill")));
  const notices = [];
  if (summary.dataset_kind === "synthetic") notices.push("Beispieldaten für die Arbeitsprobe.");
  if (state.rows.some(row => row.status === "demo")) notices.push("Regelbasierter Lauf ohne Sprachmodell.");
  if (summary.classification?.budget_limited) notices.push("Das Limit für neue Analysen wurde erreicht. Offene Fälle bleiben in der Prüfliste und können beim nächsten Lauf bearbeitet werden.");
  if (summary.openfda?.failures) notices.push("openFDA-Abruf teilweise fehlgeschlagen. Quelle und Stand stehen am jeweiligen Produkt.");
  $("notices").replaceChildren(...notices.map(n => element("p", n, "notice")));
}

function renderMetrics(rows, openCount) {
  const stats = [
    ["Kommentare",rows.length,"comments",""],
    ["Mögliche Sicherheitshinweise",rows.filter(r => r.side_effect_flag).length,"safety","safety"],
    ["Offene Prüffälle",openCount,"review","safety"],
    ["Vollständig zugeordnet",rows.filter(r => !r.unresolved).length,"quality",""]
  ];
  $("metrics").replaceChildren(...stats.map(([label,value,help,style]) => {
    const metric = element("div", null, "metric " + style);
    const head = element("div", label, "metric-head");
    head.append(helpButton(help, label + " erklären"));
    metric.append(head, element("strong",fmt.format(value),"number"));
    return metric;
  }));
}

function renderCampaigns(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = row.campaign_id || "";
    if (!groups.has(key)) groups.set(key,{name:row.campaign_name || "Ohne Kampagne",positive:0,neutral:0,negative:0,open:0});
    const status = ["ok","demo"].includes(row.status) ? row.sentiment : "open";
    groups.get(key)[status] += 1;
  }
  $("campaigns").replaceChildren();
  for (const group of groups.values()) {
    const card = element("div", null, "campaign");
    const groupsAndColors = [["positive","pos"],["neutral","neu"],["negative","neg"],["open","open"]];
    const total = groupsAndColors.reduce((sum, [key]) => sum + group[key], 0);
    const bar = element("div", null, "bar");
    bar.setAttribute("aria-hidden","true");
    for (const [key, color] of groupsAndColors) {
      const segment = element("span",null,color);
      segment.style.width = ((group[key] / total) * 100) + "%";
      bar.append(segment);
    }
    const caption = groupsAndColors.map(([key]) => sentimentLabels[key] + " " + fmt.format(group[key])).join(" · ");
    card.append(element("h3",group.name),bar,element("div",caption,"bar-caption"));
    $("campaigns").append(card);
  }
  if (!groups.size) $("campaigns").append(element("p","Keine Kommentare in dieser Auswahl.","empty"));
}

function renderProducts(rows) {
  const target = $("products");
  target.replaceChildren();
  const selected = $("product").value;
  for (const product of state.products.filter(p => !selected || selected === p.id)) {
    const card = element("div", null, "product");
    const count = rows.filter(row => row.product_id === product.id && row.side_effect_flag).length;
    card.append(element("h3", product.name), element("span", fmt.format(count) + " markiert", "tag warn"),
      element("p", product.active_ingredient || "Wirkstoff fehlt", "muted"));
    const fda = product.fda;
    if (fda?.reactions?.length) {
      card.append(element("p", fda.reactions.slice(0,5).map(r => r.term+" · "+fmt.format(r.count)).join("  /  "), "muted"));
    } else {
      const label = fda?.status === "no_matches" ? "Die Abfrage lieferte keine passenden Meldungen."
        : fda?.status === "error" ? "Die Abfrage ist fehlgeschlagen." : "Für diese Auswahl stehen keine openFDA-Daten bereit.";
      card.append(element("p",label,"muted"));
    }
    if (fda && fda.status !== "error" && (fda.stale || fda.error)) {
      card.append(element("p","Letzter verfügbarer Stand. Aktualisierung fehlgeschlagen oder ausstehend.","notice"));
    }
    if (fda?.fetched_at) card.append(element("p","Abrufstand "+dateLabel(fda.fetched_at),"note"));
    if (fda?.query_url?.startsWith("https://api.fda.gov/drug/event.json?")) {
      const link = element("a","openFDA-Abfrage öffnen","source-link");
      link.href = fda.query_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      card.append(link);
    }
    target.append(card);
  }
  const unassigned = rows.filter(row => row.unresolved).length;
  if (unassigned) target.append(element("p",fmt.format(unassigned)+" Kommentare mit offener Zuordnung","notice"));
  if (!target.children.length) target.append(element("p","Keine Produkte in dieser Auswahl.","empty"));
}

function renderTable(target, rows, page, review) {
  target.replaceChildren();
  if (!rows.length) {
    target.append(element("p", review ? "Keine Prüffälle in dieser Auswahl." : "Keine passenden Kommentare.", "empty"));
    return;
  }
  const headers = element("div",null,"grid-head");
  for (const label of ["Fall","Kommentar","Kontext","Aktion"]) headers.append(element("span",label));
  target.append(headers);
  for (const row of rows.slice(page * pageSize, (page + 1) * pageSize)) {
    const entry = element("article",null,"case-row");
    const first = element("div");
    const decision = activeReview(row);
    first.append(element("strong",row.id),element("br"),element("span",
      review ? reviewNames[decision.state] : topicNames[row.topic],
      "tag " + (decision.closed ? "ok" : row.side_effect_flag ? "warn" : "")));
    const context = element("div",null,"meta");
    context.append(element("strong",row.product_name || "Produkt offen"),
      element("div",row.campaign_name || "Kampagne offen"),
      element("div","Post "+(row.source_post_id || "fehlt")));
    const trigger = button(review ? "Fall prüfen" : "Details", () => openCase(row.id), "button open-case");
    trigger.setAttribute("aria-label",(review ? "Fall prüfen " : "Details ") + row.id);
    entry.append(first,element("div",row.text || "Kommentartext fehlt","excerpt"),context,trigger);
    target.append(entry);
  }
}

function paging(target, count, page, update) {
  target.replaceChildren(element("span",count ? fmt.format(page * pageSize + 1) + " bis " +
    fmt.format(Math.min((page + 1) * pageSize,count)) + " von " + fmt.format(count) : "0 Einträge","muted"));
  const controls = element("div");
  const back = button("Zurück", () => update(page-1));
  const next = button("Weiter", () => update(page+1));
  back.disabled = page === 0;
  next.disabled = (page+1) * pageSize >= count;
  controls.append(back,next);
  target.append(controls);
}

function renderRuns() {
  const target = $("run-rows");
  target.replaceChildren();
  for (const run of state.runs) {
    const card = element("details",null,"run-record");
    const numbers = run.summary.classification || {};
    const reused = numbers.cache_hits ?? 0;
    const asked = numbers.attempted ?? 0;
    card.append(element("summary","Lauf "+run.id+" · "+run.delivery+" · "+(runNames[run.status] || run.status)));
    card.append(element("p",dateLabel(run.started_at)+" · "+fmt.format(asked)+" neu analysiert · "+
      fmt.format(reused)+" wiederverwendet · "+fmt.format(numbers.failures ?? 0)+" offen oder fehlerhaft","muted"));
    if (run.steps.length) {
      for (const step of run.steps) {
        const line = element("div",null,"audit-grid");
        line.append(element("span",stageNames[step.step] || step.step),
          element("span",runNames[step.status] || step.status),
          element("span",step.elapsed_ms === null ? "läuft" : fmt.format(step.elapsed_ms)+" ms"));
        card.append(line);
      }
    } else {
      card.append(element("p","Dieser frühere Lauf wurde vor Einführung der Zeitmessung aufgezeichnet.","note"));
    }
    target.append(card);
  }
  if (!state.runs.length) target.append(element("p","Noch keine Lieferungen verarbeitet.","empty"));
  $("quality-summary").textContent = "Datenqualität · " + fmt.format(state.issues.length) + " Hinweise";
  $("issues").replaceChildren(...state.issues.map(issue => {
    const node = element("div",null,"issue");
    node.append(element("strong",issue.entity+" · "+(issue.record_id || "Quell-ID fehlt")),
      element("div",issue.detail,"muted"));
    return node;
  }));
}

function renderEvaluation() {
  const root = $("evaluation-data");
  root.replaceChildren();
  if (!evaluation) {
    root.append(element("p","Für dieses Paket liegt noch keine Auswertung mit Referenzlabels vor.","empty"));
    return;
  }
  const grid = element("div",null,"eval-grid");
  const items = [
    ["Auswertbare Labels",evaluation.scored],
    ["Vollständige Übereinstimmung",evaluation.exact_agreement === null ? "–" : percentage.format(evaluation.exact_agreement)],
    ["Übersehene markierte Fälle",evaluation.safety_false_negatives],
    ["Vorsorgliche Fehlalarme",evaluation.safety_false_positives]
  ];
  for (const [label, value] of items) {
    const card = element("div",label);
    card.append(element("strong",value));
    grid.append(card);
  }
  const skipped = evaluation.skipped || [];
  root.append(element("p",evaluation.sample_kind === "supplied" ? "Bereitgestellte Referenzlabels" :
    "Synthetische Entwicklungsstichprobe", "muted"),grid,
    element("p",fmt.format(skipped.length)+" Referenzfälle waren nicht vergleichbar.","muted"));
  if (evaluation.comparison) {
    const c = evaluation.comparison;
    root.append(element("p","Modellvergleich auf "+c.shared+" gemeinsamen Fällen · Veränderung bei übersehenen Fällen "+c.false_negative_delta,"muted"));
  }
  const details = element("details",null,"section-details");
  details.append(element("summary","Abweichungen und fehlende Vergleiche ansehen"));
  for (const item of evaluation.disagreements || []) {
    const issue = element("div",null,"issue");
    const missed = item.expected.side_effect_flag && !item.predicted.side_effect_flag;
    issue.append(element("strong",item.comment_id+(missed ? " · Sicherheitshinweis übersehen" : "")),
      element("div","Erwartet "+item.expected.topic+" / "+item.expected.sentiment+
        " · Ergebnis "+item.predicted.topic+" / "+item.predicted.sentiment,"muted"));
    details.append(issue);
  }
  for (const item of skipped) details.append(element("div",item.comment_id+" · "+item.reason,"issue muted"));
  root.append(details);
}

function render() {
  const rows = filtered();
  const eligible = rows.filter(row => row.needs_review || Boolean(activeReview(row).event));
  const pending = eligible.filter(row => !activeReview(row).closed);
  const reviewMode = $("review-filter").value;
  const queue = reviewMode === "all" ? eligible :
    reviewMode === "closed" ? eligible.filter(row => activeReview(row).closed) : pending;
  queue.sort((a,b) => Number(b.side_effect_flag) - Number(a.side_effect_flag) || a.id.localeCompare(b.id));
  $("review-count").textContent = fmt.format(pending.length) + " offen";
  $("nav-count").textContent = fmt.format(pending.length);
  reviewPage = Math.min(reviewPage, Math.max(0, Math.ceil(queue.length/pageSize)-1));
  allPage = Math.min(allPage, Math.max(0, Math.ceil(rows.length/pageSize)-1));
  renderMetrics(rows,pending.length);
  renderTable($("review-rows"),queue,reviewPage,true);
  renderTable($("all-rows"),rows,allPage,false);
  paging($("review-pager"),queue.length,reviewPage,p => {reviewPage=p;render()});
  paging($("all-pager"),rows.length,allPage,p => {allPage=p;render()});
  renderCampaigns(rows);
  renderProducts(rows);
}

function dialogContent(title, wide = false) {
  $("drawer-title").textContent = title;
  $("drawer-body").replaceChildren();
  dialog.classList.toggle("wide",wide);
  if (!dialog.open) dialog.showModal();
  else dialog.querySelector(".dialog-head button").focus();
  dialog.scrollTop=0;
  return $("drawer-body");
}

function handleDialogKey(event) {
  if (event.key === "Escape") {
    event.preventDefault();
    dialog.close();
  }
}

function openHelp(key) {
  const item = embedded.help[key];
  if (!item) return;
  const body = dialogContent(item.title);
  body.append(element("p",item.body));
  if (item.code) body.append(button("Zugehörigen Code zeigen", () => openCode(item.code,item.function)));
}

function renderCode(file, selected) {
  const info = $("code-info");
  const display = $("code-lines");
  const details = $("line-detail");
  info.replaceChildren();
  if (selected) {
    info.append(element("h3",selected.name),element("p",selected.purpose));
    if (selected.doc && selected.doc !== selected.purpose) info.append(element("p",selected.doc,"note"));
    const references = [];
    if (selected.arguments.length) references.push("Parameter "+selected.arguments.join(", "));
    if (selected.calls.length) references.push("Aufrufe "+selected.calls.join(", "));
    if (references.length) info.append(element("p",references.join(" · "),"muted"));
  } else {
    info.append(element("p", file.path + " · Vollständige Datei","muted"));
  }
  const lines = file.source.split("\n");
  const first = selected?.line || 1;
  const last = selected?.end || lines.length - Number(lines.at(-1) === "");
  const fragment = document.createDocumentFragment();
  function selectLine(number, row) {
    display.querySelector(".selected")?.classList.remove("selected");
    row.classList.add("selected");
    const [kind,hint] = file.hints[number] || ["code",""];
    const description = embedded.code.line_text[kind];
    details.textContent = "Zeile "+number+" · "+description+(hint ? " "+hint : "");
  }
  for (let n = first; n <= last; n += 1) {
    const row = element("div",null,"code-line");
    const control = button(n,() => selectLine(n,row),"");
    control.setAttribute("aria-label","Zeile "+n+" erklären");
    row.append(control,element("code",lines[n-1] || " "));
    fragment.append(row);
  }
  details.textContent = "Wähle eine Zeilennummer für einen Hinweis.";
  display.replaceChildren(fragment);
  display.scrollTop=0;
}

function openCode(path = "main.py", name = null) {
  const body = dialogContent("Code verstehen",true);
  const files = embedded.code.files;
  body.append(element("p",fmt.format(files.length)+" Dateien · "+fmt.format(embedded.code.function_count)+
    " Funktionen und Methoden · "+fmt.format(embedded.code.line_count)+" Quellzeilen","muted"));
  const controls = element("div",null,"code-controls");
  const fileLabel = element("label","Datei");
  const filesSelect = document.createElement("select");
  const fnLabel = element("label","Funktion");
  const functionSelect = document.createElement("select");
  const searchLabel = element("label","Datei oder Funktion finden");
  const search = document.createElement("input");
  search.type = "search";
  search.placeholder = "z. B. ingest";
  fileLabel.append(filesSelect);
  fnLabel.append(functionSelect);
  searchLabel.append(search);
  controls.append(fileLabel,fnLabel,searchLabel);
  const info = element("div"); info.id = "code-info";
  const lines = element("div",null,"code-panel"); lines.id="code-lines";
  const lineDetail = element("div",null,"line-detail"); lineDetail.id="line-detail";
  lineDetail.setAttribute("aria-live","polite");
  body.append(controls,info,lines,lineDetail);
  function setFunctions(focusName) {
    const selectedFile=files.find(f => f.path === filesSelect.value);
    if (!selectedFile) return;
    functionSelect.replaceChildren(new Option("Vollständige Datei",""));
    for (const fn of selectedFile.functions) functionSelect.append(new Option(fn.name,fn.name));
    functionSelect.value=selectedFile.functions.find(fn => fn.name === focusName || fn.name.endsWith("."+focusName))?.name || "";
    renderCode(selectedFile,selectedFile.functions.find(fn=>fn.name===functionSelect.value));
  }
  function chooseFile(query="") {
    const matched = files.filter(f=>f.path.toLowerCase().includes(query) || f.functions.some(fn=>fn.name.toLowerCase().includes(query)));
    const previous = filesSelect.value || path;
    filesSelect.replaceChildren(...matched.map(f => new Option(f.path,f.path)));
    const initial = matched.find(f => f.path === previous) || matched[0];
    if (!initial) {
      functionSelect.replaceChildren();
      info.replaceChildren(element("p","Keine Datei oder Funktion gefunden.","empty"));
      lines.replaceChildren();
      lineDetail.textContent="";
      return;
    }
    filesSelect.value=initial.path;
    const matchingFunction = query ? initial.functions.find(fn=>fn.name.toLowerCase().includes(query))?.name : name;
    setFunctions(matchingFunction);
  }
  filesSelect.addEventListener("change",()=>setFunctions(null));
  functionSelect.addEventListener("change",()=>{
    const file=files.find(f=>f.path===filesSelect.value);
    renderCode(file,file.functions.find(fn=>fn.name===functionSelect.value));
  });
  search.addEventListener("input",()=>chooseFile(search.value.trim().toLowerCase()));
  chooseFile();
}

function factList(items) {
  const facts = element("dl",null,"factlist");
  for (const [key,value] of items) facts.append(element("dt",key),element("dd",value ?? "–"));
  return facts;
}

function caseQuote(row) {
  const quote = element("blockquote");
  const text = row.text || "Kommentartext fehlt";
  const position = row.evidence ? text.toLocaleLowerCase("de").indexOf(row.evidence.toLocaleLowerCase("de")) : -1;
  if (position < 0) {
    quote.textContent = text;
    return quote;
  }
  const end = position + row.evidence.length;
  quote.append(document.createTextNode(text.slice(0,position)),element("mark",text.slice(position,end)),
    document.createTextNode(text.slice(end)));
  return quote;
}

function caseHistory(row) {
  const container = element("details",null,"section-details");
  const history = row.history || [];
  const reviews = [...row.review_events, ...localEvents.filter(e=>e.comment_id===row.id)];
  container.append(element("summary","Verlauf · "+history.length+" Analysen · "+reviews.length+" Prüfentscheidungen"));
  for (const version of [...history].reverse()) {
    const block = element("div", null, "timeline");
    const info = [version.model, dateLabel(version.classified_at), topicNames[version.topic]].join(" · ");
    block.append(element("strong","Version "+version.id),element("p",info,"muted"),
      element("blockquote",version.text_snapshot || "Kommentartext fehlte"),
      element("p",version.reason));
    for (const decision of reviews.filter(review=>review.version_id===version.id)) {
      block.append(element("div",reviewNames[decision.decision]+" · "+decision.reviewer+" · "+dateLabel(decision.created_at),"tag"),
        element("p",decision.note,"muted"));
    }
    container.append(block);
  }
  return container;
}

function openCase(id) {
  const row = state.rows.find(item => item.id === id);
  if (!row) return;
  const body = dialogContent("Kommentar " + row.id);
  const labels = [
    ["Bezug",[row.product_name || "Produkt offen",row.campaign_name || "Kampagne offen",
      "Post "+(row.source_post_id || "fehlt")].join(" · ")],
    ["Auswertung",topicNames[row.topic]+" · "+(["ok","demo"].includes(row.status) ? sentimentLabels[row.sentiment] : "Analyse offen")],
    ["Modell und Version",row.version_id ? row.model+" · "+row.version_id : "Steht aus"],
    ["Prüfstatus",reviewNames[activeReview(row).state]]
  ];
  const usage = row.meta?.usage;
  if (typeof row.meta?.latency_ms === "number") labels.push(["Analysedauer",fmt.format(row.meta.latency_ms)+" ms"]);
  if (usage) labels.push(["Modell-Token",fmt.format(usage.input_tokens || 0)+" Eingabe · "+fmt.format(usage.output_tokens || 0)+" Ausgabe"]);
  body.append(caseQuote(row),factList(labels));
  if (row.evidence) body.append(element("p","Die hervorgehobene Textstelle wurde im Kommentar gefunden.","note"));
  body.append(element("h3","Begründung der Auswertung"),element("p",row.reason));
  const actions = element("div",null,"actions");
  actions.append(button("Markierung erklären",()=>openHelp("safety")),
    button("Versionen erklären",()=>openHelp("versions")));
  body.append(actions,caseHistory(row));
  if (row.version_id) body.append(reviewForm(row));
}

function reviewForm(row) {
  const form = element("form",null,"review-form");
  form.append(element("h3","Menschliche Entscheidung erfassen"));
  const decisionLabel = element("label","Entscheidung");
  const decision = document.createElement("select");
  for (const value of ["escalate","dismiss","needs_info","reopen"]) {
    decision.append(new Option(reviewNames[value],value));
  }
  decisionLabel.append(decision);
  const reviewerLabel = element("label","Name oder Kürzel");
  const reviewer = document.createElement("input");
  reviewer.required = true;
  reviewer.maxLength = 80;
  reviewerLabel.append(reviewer);
  const noteLabel = element("label","Begründung");
  const note = document.createElement("textarea");
  note.required = true;
  note.minLength = 5;
  note.maxLength = 2000;
  noteLabel.append(note);
  const submit = element("button","Entscheidung speichern","button");
  submit.type = "submit";
  const message = element("p","","status-message");
  message.setAttribute("role","status");
  form.append(element("p",embedded.interactive ?
    "Die Entscheidung wird in der lokalen Datenbank gespeichert." :
    "In dieser Vorschau bleibt die Entscheidung in deinem Browser. Mit dem CSV-Export kannst du sie mitnehmen.","note"),
    decisionLabel,reviewerLabel,noteLabel,submit,message);
  form.addEventListener("submit",async event => {
    event.preventDefault();
    const data = {comment_id:row.id,version_id:row.version_id,decision:decision.value,
      reviewer:reviewer.value.trim(),note:note.value.trim()};
    if (!data.reviewer || data.note.length < 5) {
      message.textContent="Bitte gib ein Kürzel und mindestens fünf Zeichen Begründung ein.";
      return;
    }
    submit.disabled=true;
    try {
      await saveReview(data);
      render();
      openCase(row.id);
      $("drawer-body").prepend(element("p",browserSaved ?
        "Entscheidung gespeichert. Der Verlauf zeigt den neuen Eintrag." :
        "Entscheidung in dieser Sitzung erfasst. Sichere sie über den CSV-Export.","notice"));
    } catch (error) {
      message.textContent=error.message;
      message.classList.add("error");
      submit.disabled=false;
    }
  });
  return form;
}

async function saveReview(data) {
  if (embedded.interactive) {
    if (!csrfToken) await loadServerState();
    const response = await fetch("/api/review", {method:"POST",
      headers:{"Content-Type":"application/json","X-Review-Token":csrfToken},body:JSON.stringify(data)});
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Speichern fehlgeschlagen.");
    await loadServerState();
    return;
  }
  localEvents.push({...data,id:"browser-"+(localEvents.length+1),created_at:new Date().toISOString()});
  try {
    localStorage.setItem(storageKey,JSON.stringify(localEvents));
  } catch {
    browserSaved=false;
  }
}

async function loadServerState() {
  const response = await fetch("/api/state", {cache:"no-store"});
  if (!response.ok) throw Error("Der lokale Datenstand konnte nicht gelesen werden.");
  const result = await response.json();
  state = result.data;
  evaluation = result.evaluation;
  csrfToken = result.review_token;
  refreshView();
}

function refreshView() {
  setFilters();
  renderProvenance();
  render();
  renderRuns();
  renderEvaluation();
}

function csvField(value) {
  const string = String(value ?? "");
  return '"' + string.replaceAll('"','""') + '"';
}

function downloadCSV(columns, records, filename) {
  const csv = columns.join(",")+"\n"+records.map(row=>row.map(csvField).join(",")).join("\n")+"\n";
  const url = URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));
  const link = element("a");
  link.href=url;
  link.download=filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
}

function exportClassifications() {
  downloadCSV(["comment_id","topic","sentiment","side_effect_flag","reason"],
     state.rows.map(r=>[r.id,r.topic,r.sentiment,r.side_effect_flag,r.reason]),"classified_comments.csv");
}

function exportReviewEvents() {
  const source = [...state.rows.flatMap(row=>row.review_events), ...localEvents];
  const columns = ["event_id","comment_id","version_id","decision","note","reviewer","created_at"];
  downloadCSV(columns,source.map(event=>[event.id,event.comment_id,event.version_id,event.decision,
    event.note,event.reviewer,event.created_at]),"review_events.csv");
}

function exportCampaignMetrics() {
  const groups = new Map();
  for (const row of state.rows) {
    const values = [row.campaign_id,row.campaign_name,row.product_id,row.product_name];
    const key = JSON.stringify(values);
    if (!groups.has(key)) groups.set(key,{values,comments:0,positive:0,neutral:0,negative:0,
      awaiting_analysis:0,flagged:0,open_reviews:0});
    const group = groups.get(key);
    group.comments += 1;
    const sentiment = ["ok","demo"].includes(row.status) ? row.sentiment : "awaiting_analysis";
    group[sentiment] += 1;
    group.flagged += Number(row.side_effect_flag);
    group.open_reviews += Number((row.needs_review || Boolean(activeReview(row).event)) && !activeReview(row).closed);
  }
  const columns = ["campaign_id","campaign_name","product_id","product_name","comments","positive",
    "neutral","negative","awaiting_analysis","flagged","open_reviews","data_origin"];
  downloadCSV(columns,[...groups.values()].map(g=>[...g.values,...columns.slice(4,-1).map(k=>g[k]),
    state.summary.dataset_kind || "unknown"]),"campaign_metrics.csv");
}

function resetPages() {
  reviewPage=0;
  allPage=0;
  render();
}

function resetFilters(event) {
  event.preventDefault();
  $("product").value="";
  $("campaign").value="";
  $("search").value="";
  $("review-filter").value="open";
  resetPages();
}

async function refreshFromButton() {
  try {
    await loadServerState();
  } catch (error) {
    $("notices").prepend(element("p",error.message,"notice error"));
  }
}

for (const control of document.querySelectorAll("[data-help]")) {
  control.addEventListener("click",()=>openHelp(control.dataset.help));
}
for (const id of ["product","campaign","review-filter"]) $(id).addEventListener("change",resetPages);
$("search").addEventListener("input",resetPages);
$("filters").addEventListener("submit",event=>event.preventDefault());
$("filters").addEventListener("reset",resetFilters);
$("show-code").addEventListener("click",()=>openCode());
$("refresh").addEventListener("click",refreshFromButton);
$("csv").addEventListener("click",exportClassifications);
$("review-export").addEventListener("click",exportReviewEvents);
$("campaign-csv").addEventListener("click",exportCampaignMetrics);
dialog.addEventListener("keydown",handleDialogKey);
$("refresh").hidden = !embedded.interactive;
refreshView();
if (embedded.interactive) refreshFromButton();
