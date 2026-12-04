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
  failed:"Fehler", demo:"Demo ohne KI", offline:"Offline", ok:"Fertig", error:"Fehler"
};
const sentimentLabels = {positive:"Positiv",neutral:"Neutral",negative:"Negativ",open:"Analyse offen"};
const screens = {
  overview:["Übersicht","Hier siehst du auf einen Blick, wie es steht. Unklar? Klick links auf „Rundgang“."],
  review:["Prüfliste","So geht's: Bei einem Fall auf „Fall prüfen“ klicken, Kommentar lesen, Kürzel eintragen, „Vorschlag freigeben“. Fertig."],
  all:["Kommentare","Alle Kommentare. Oben unter „Ergebnisse filtern“ kannst du nach Produkt, Kampagne oder Wort suchen."],
  runs:["Lieferungen","Für Technik-Interessierte: welche Dateien angekommen sind und was beim Einlesen aufgefallen ist."],
  evaluation:["Modellvergleich","Für Technik-Interessierte: Wie oft lag die KI bei Beispielen mit bekannter Antwort richtig?"],
  backups:["Sicherungen","Ein Klick auf „Sicherung erstellen“ speichert eine Kopie der Datenbank. Nichts wird gelöscht."],
  submission:["Abgabecheck","Für Prüfer: Ist die Ergebnisdatei vollständig und stammt sie aus echten Daten?"]
};
const issueNames = {
  duplicate_id:"Doppelte ID", empty_comment:"Leerer Kommentar", invalid_timestamp:"Ungültige Zeitangabe",
  normalised_value:"Wert bereinigt", unresolved_parent:"Zuordnung fehlt", stale_record:"Älterer Stand verworfen",
  generated_missing_id:"Technische ID vergeben", rejected_missing_id:"ID fehlt", missing_ingredient:"Wirkstoff fehlt",
  missing_name:"Name fehlt", duplicate_conflict:"Widersprüchliches Duplikat",
  parent_id_case_normalised:"ID-Schreibweise angeglichen", normalised_language:"Sprache vereinheitlicht"
};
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
let activeScreen = "overview";
let loadedRevision = null;
let activeLoad = 0;
let loadSequence = 0;
let pollBusy = false;
let backupBusy = false;
let reviewerName = "";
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

function showScreen(name, focus = false) {
  const screen = name === "analysis" ? "overview" : name;
  if (!Object.hasOwn(screens,screen)) return;
  activeScreen = screen;
  for (const section of document.querySelectorAll("[data-screen]")) section.hidden = section.id !== screen;
  for (const link of $("screen-nav").querySelectorAll("a")) {
    if (link.getAttribute("href") === "#"+screen) link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  $("filters").hidden = !["overview","all","review"].includes(screen);
  $("filter-panel").hidden = $("filters").hidden;
  $("screen-title").textContent = screens[screen][0];
  $("report-context").textContent = screens[screen][1];
  if (focus) {
    $("screen-title").focus({preventScroll:true});
    window.scrollTo(0,0);
  }
}

function navigate(event) {
  const link = event.target.closest('a[href^="#"]');
  const name = link?.getAttribute("href")?.slice(1);
  if (!name || !Object.hasOwn(screens,name) || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (name !== activeScreen) {
    try { history.pushState(null,"","#"+name); } catch { /* The embedded preview may restrict browser history. */ }
  }
  showScreen(name,true);
  if (link.dataset.focusTarget) {
    const target = $(link.dataset.focusTarget);
    target?.focus({preventScroll:true});
    target?.scrollIntoView({block:"start"});
  }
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
  setCampaignFilter();
}

function setCampaignFilter() {
  const product = $("product").value;
  const campaigns = new Map();
  for (const row of state.rows) {
    if (product && !(product === "__unassigned" ? !row.product_id : row.product_id === product)) continue;
    if (row.campaign_id) campaigns.set(row.campaign_id,row.campaign_name);
  }
  fillSelect($("campaign"), campaigns, "Alle Kampagnen");
}

function renderProvenance() {
  const summary = state.summary;
  const latest = state.runs[0];
  const kind = summary.dataset_kind === "synthetic" ? "Testdaten (erfunden)" :
    summary.dataset_kind === "supplied" ? "Bereitgestellte Daten" : "Warte auf erste Lieferung";
  const tags = [kind, runNames[summary.status] || "Bereit"];
  if (state.database) tags.push(state.database);
  if (latest) tags.push(latest.model + " · " + latest.provider);
  $("provenance").replaceChildren(...tags.map(t => element("span",t,"pill")));
  const notices = [];
  if (state.rows.some(row => row.status === "demo")) notices.push("Demo-Modus: Hier bewertet eine einfache Wortliste statt einer KI. So läuft die Vorschau ohne Internet und ohne Kosten. Mit echter KI siehe README.");
  if (summary.classification?.budget_limited) notices.push("Das Limit für neue Analysen wurde erreicht. Offene Fälle bleiben in der Prüfliste und können beim nächsten Lauf bearbeitet werden.");
  if (summary.openfda?.failures) notices.push("openFDA-Abruf teilweise fehlgeschlagen. Quelle und Stand stehen am jeweiligen Produkt.");
  $("notices").replaceChildren(...notices.map(n => element("p", n, "notice")));
}

const reactionNamesDe = {
  "FATIGUE":"Müdigkeit", "NAUSEA":"Übelkeit", "PAIN":"Schmerzen", "HEADACHE":"Kopfschmerzen",
  "DYSPNOEA":"Atemnot", "DIARRHOEA":"Durchfall", "ARTHRALGIA":"Gelenkschmerzen", "DIZZINESS":"Schwindel",
  "VOMITING":"Erbrechen", "RASH":"Hautausschlag", "PRURITUS":"Juckreiz", "SOMNOLENCE":"Schläfrigkeit",
  "INSOMNIA":"Schlaflosigkeit", "ASTHENIA":"Schwäche", "MALAISE":"Unwohlsein", "PYREXIA":"Fieber",
  "ANXIETY":"Angst", "DEPRESSION":"Depression", "CONFUSIONAL STATE":"Verwirrtheit", "TREMOR":"Zittern",
  "ABDOMINAL PAIN":"Bauchschmerzen", "ABDOMINAL PAIN UPPER":"Oberbauchschmerzen", "CONSTIPATION":"Verstopfung",
  "PAIN IN EXTREMITY":"Schmerzen in Armen/Beinen", "BACK PAIN":"Rückenschmerzen", "COUGH":"Husten",
  "CHRONIC KIDNEY DISEASE":"Chronische Nierenerkrankung", "ACUTE KIDNEY INJURY":"Akutes Nierenversagen",
  "RENAL FAILURE":"Nierenversagen", "PNEUMONIA":"Lungenentzündung", "DEATH":"Tod", "FALL":"Sturz",
  "HYPERSENSITIVITY":"Überempfindlichkeit/Allergie", "URTICARIA":"Nesselsucht", "ERYTHEMA":"Hautrötung",
  "OEDEMA PERIPHERAL":"Wassereinlagerung in Beinen", "WEIGHT INCREASED":"Gewichtszunahme",
  "HYPERTENSION":"Bluthochdruck", "PALPITATIONS":"Herzklopfen", "SEIZURE":"Krampfanfall",
  "OFF LABEL USE":"Anwendung außerhalb der Zulassung", "DRUG INEFFECTIVE":"Medikament wirkt nicht",
  "OVERDOSE":"Überdosis", "TOXICITY TO VARIOUS AGENTS":"Vergiftung", "COMPLETED SUICIDE":"Suizid",
  "INTENTIONAL OVERDOSE":"Absichtliche Überdosis", "FEELING ABNORMAL":"Sich komisch fühlen"
};

function reactionName(term) {
  const german = reactionNamesDe[String(term).toUpperCase()];
  return german ? german + " (" + term + ")" : term;
}

function modelFlag(row) {
  return row.side_effect_flag && (row.status === "ok" || row.status === "demo");
}

function reviewReasons(row) {
  const causes = [];
  if (modelFlag(row)) causes.push(["flag","Sicherheitshinweis"]);
  if (["pending","error"].includes(row.status)) causes.push(["waiting","Analyse offen"]);
  if (row.unresolved || row.source_id_missing) causes.push(["data","Datenlücke"]);
  if (row.duplicate_conflict) causes.push(["data","Widersprüchliches Duplikat"]);
  if (["stale","reopen"].includes(activeReview(row).state)) causes.push(["changed","Erneut geöffnet"]);
  return causes;
}

// Suggest a decision so the reviewer only has to confirm it. Conservative on purpose:
// anything that may be a side effect is never suggested as "no further step".
function suggestDecision(row) {
  const evidence = row.evidence ? " Textstelle: \u201e" + row.evidence + "\u201c." : "";
  const product = row.product_name ? " Produkt: " + row.product_name + "." : "";
  if (modelFlag(row)) return {decision:"escalate", title:"An die Arzneimittelsicherheit weitergeben",
    why:"Der Kommentar nennt eine mögliche Nebenwirkung. Das muss eine Fachperson ansehen.",
    note:"Mögliche Nebenwirkung erkannt." + evidence + product + " Zur fachlichen Prüfung weitergegeben."};
  if (row.duplicate_conflict) return {decision:"escalate", title:"An die Arzneimittelsicherheit weitergeben",
    why:"Derselbe Kommentar kam zweimal mit unterschiedlichem Text. Sicherheitshalber prüfen lassen.",
    note:"Widersprüchliches Duplikat in der Lieferung. Beide Fassungen zur fachlichen Prüfung weitergegeben."};
  if (["pending","error"].includes(row.status)) return {decision:"escalate", title:"An die Arzneimittelsicherheit weitergeben",
    why:"Die KI konnte diesen Kommentar nicht bewerten. Ein Mensch muss ihn lesen.",
    note:"Automatische Analyse fehlgeschlagen. Kommentar zur manuellen Prüfung weitergegeben."};
  if (row.unresolved || row.source_id_missing) return {decision:"needs_info", title:"Fehlende Angaben nachfordern",
    why:"Der Kommentar gehört zu einem Beitrag, der in der Lieferung fehlt. Das Produkt ist deshalb unklar.",
    note:"Beitrag " + (row.source_post_id || "ohne ID") + " fehlt in der Lieferung. Zuordnung beim Datenlieferanten nachfragen."};
  return {decision:"dismiss", title:"Kein weiterer Schritt",
    why:"Kein Hinweis auf eine Nebenwirkung und keine Datenlücke.",
    note:"Geprüft: kein Hinweis auf eine Nebenwirkung."};
}

function reviewSelection(rows, mode, reason = "all") {
  return rows.filter(row => {
    const decision = activeReview(row);
    return (row.needs_review || Boolean(decision.event)) &&
      (mode === "all" || decision.closed === (mode === "closed")) &&
      (reason === "all" || reviewReasons(row).some(([key]) => key === reason));
  }).sort((a,b) => Number(modelFlag(b))-Number(modelFlag(a)) ||
      Number(b.status === "error" || b.status === "pending")-Number(a.status === "error" || a.status === "pending") ||
      a.id.localeCompare(b.id));
}

function renderMetrics(rows, openCount) {
  const stats = [
    ["Kommentare",rows.length,"comments",""],
    ["Mögliche Nebenwirkung",rows.filter(modelFlag).length,"safety","safety"],
    ["Noch von Mensch zu prüfen",openCount,"review","safety"],
    ["Einem Produkt zugeordnet",rows.filter(r => !r.unresolved).length,"quality",""]
  ];
  $("metrics").replaceChildren(...stats.map(([label,value,help,style]) => {
    const metric = element("div", null, "metric " + style);
    const head = element("div", label, "metric-head");
    head.append(helpButton(help, label + " erklären"));
    const number = element("strong",fmt.format(value),"number");
    metric.append(head, number);
    countUp(number, value);
    return metric;
  }));
}

const prefersStill = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const COUNT_UP_MS = 900;
let countedOnce = false;

// Animate a number once on first load; later renders show the value directly.
function countUp(target, value) {
  if (countedOnce || prefersStill || !value) return;
  const started = performance.now();
  const step = now => {
    const progress = Math.min(1, (now - started) / COUNT_UP_MS);
    const eased = 1 - Math.pow(1 - progress, 3);
    target.textContent = fmt.format(progress < 1 ? Math.round(value * eased) : value);
    if (progress < 1) requestAnimationFrame(step);
  };
  target.textContent = fmt.format(0);
  requestAnimationFrame(step);
}

const SVG_NS = "http://www.w3.org/2000/svg";
const RADAR_RADIUS = 92;

function svgNode(name, attrs) {
  const node = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
  return node;
}

// Stable pseudo-random position per comment so dots do not jump between renders.
function idHash(text) {
  let hash = 2166136261;
  for (const char of String(text)) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619);
  return (hash >>> 0) / 4294967295;
}

// Guided tour: dims the page, cuts a lit "hole" around one element and explains it in one sentence.
const TOUR_STEPS = [
  {screen:"overview", target:"#intro .hero-copy", title:"Worum geht es?",
    text:"Eine (erfundene) Pharmafirma bekommt Kommentare zu ihrer Werbung. Das Programm sucht darin nach möglichen Nebenwirkungen. Die große orange Zahl sagt: So viele Kommentare muss sich noch ein Mensch ansehen."},
  {screen:"overview", target:".radar-wrap", title:"Das Radar",
    text:"Jeder Punkt ist ein Kommentar, in dem eine Nebenwirkung stecken könnte. Orange heißt: noch offen. Grün heißt: schon entschieden. Ein Klick auf einen Punkt öffnet den Kommentar."},
  {screen:"overview", target:"#metrics", title:"Die vier Zahlen",
    text:"Von links: alle Kommentare, davon mit möglicher Nebenwirkung, davon noch offen, und wie viele einem Produkt zugeordnet sind. Das Fragezeichen erklärt jede Zahl."},
  {screen:"overview", target:"#analysis .panel:first-child", title:"Stimmung je Kampagne",
    text:"Ein Balken pro Werbekampagne. Grün = Leute finden es gut, grau = neutral, rot = Leute sind unzufrieden."},
  {screen:"overview", target:"#analysis .panel:last-child", title:"Nebenwirkungen je Produkt",
    text:"Pro Produkt: wie viele Kommentare eine mögliche Nebenwirkung nennen. Darunter, was in den USA offiziell am häufigsten gemeldet wurde (Daten der US-Behörde FDA)."},
  {screen:"overview", target:'#screen-nav a[href="#review"]', title:"Hier arbeitest du",
    text:"In der Prüfliste stehen alle offenen Fälle. Die Zahl zeigt, wie viele noch fehlen. Alles unter „Technik und Nachweise“ brauchst du nicht – das ist für Prüfer."},
  {screen:"overview", target:".hero-cta", title:"Jetzt du",
    text:"Klick auf „Prüfung starten“, dann: Kommentar lesen → Kürzel eintragen → „Vorschlag freigeben“. Das Programm hat schon alles ausgefüllt. Du bestätigst nur."}
];
let tourIndex = -1;

function tourPlace() {
  const step = TOUR_STEPS[tourIndex];
  const target = step && document.querySelector(step.target);
  const hole = $("tour-hole");
  if (!target) { hole.hidden = true; return; }
  const rect = target.getBoundingClientRect();
  const pad = 8;
  hole.hidden = false;
  hole.style.transform = "translate(" + (rect.left - pad) + "px," + (rect.top - pad) + "px)";
  hole.style.width = (rect.width + pad * 2) + "px";
  hole.style.height = (rect.height + pad * 2) + "px";
}

function tourShow(index) {
  if (index < 0 || index >= TOUR_STEPS.length) { tourEnd(); return; }
  tourIndex = index;
  const step = TOUR_STEPS[index];
  if (location.hash.slice(1) !== step.screen) { location.hash = step.screen; showScreen(step.screen); }
  $("tour-step").textContent = "Schritt " + (index + 1) + " von " + TOUR_STEPS.length;
  $("tour-title").textContent = step.title;
  $("tour-text").textContent = step.text;
  $("tour-back").disabled = index === 0;
  $("tour-next").textContent = index === TOUR_STEPS.length - 1 ? "Fertig – los geht's" : "Weiter";
  $("tour-card").hidden = false;
  document.body.classList.add("touring");
  document.querySelector(step.target)?.scrollIntoView({block:"start", behavior: prefersStill ? "auto" : "smooth"});
  tourPlace();
  setTimeout(tourPlace, 450);
  $("tour-next").focus();
}

function tourEnd() {
  tourIndex = -1;
  $("tour-card").hidden = true;
  $("tour-hole").hidden = true;
  document.body.classList.remove("touring");
}

function initTour() {
  $("tour-start").addEventListener("click", () => tourShow(0));
  $("hero-tour").addEventListener("click", () => tourShow(0));
  $("tour-next").addEventListener("click", () => tourShow(tourIndex + 1));
  $("tour-back").addEventListener("click", () => tourShow(tourIndex - 1));
  $("tour-close").addEventListener("click", tourEnd);
  document.addEventListener("keydown", event => {
    if (tourIndex < 0) return;
    if (event.key === "Escape") tourEnd();
    if (event.key === "ArrowRight") tourShow(tourIndex + 1);
    if (event.key === "ArrowLeft" && tourIndex > 0) tourShow(tourIndex - 1);
  });
  window.addEventListener("resize", () => { if (tourIndex >= 0) tourPlace(); });
  window.addEventListener("scroll", () => { if (tourIndex >= 0) tourPlace(); }, {passive:true});
}

const RADAR_DENSE = 120;

function renderRadar(rows) {
  const dots = $("radar-dots");
  const sectors = $("radar-sectors");
  if (!dots || !sectors) return;
  const open = reviewSelection(rows,"open").length;
  $("hero-open").textContent = fmt.format(open);
  $("hero-open-label").textContent = open === 1 ? "Kommentar wartet auf einen Menschen." :
    open ? "Kommentare warten auf einen Menschen." : "Alles geprüft. Keine offenen Fälle.";
  const products = state.products.length ? state.products : [{id:"",name:"Ohne Produkt"}];
  const slice = (2 * Math.PI) / products.length;
  sectors.replaceChildren();
  dots.replaceChildren();
  products.forEach((product, index) => {
    const angle = index * slice - Math.PI / 2 + slice / 2;
    const label = svgNode("text", {x: Math.cos(angle) * 60, y: Math.sin(angle) * 60 + 3, class: "radar-label"});
    label.textContent = product.name;
    sectors.append(label);
  });
  const signals = rows.filter(row => modelFlag(row) || row.needs_review);
  // Real deliveries flag hundreds of comments: draw small static dots that stay out of the tab order.
  const dense = signals.length > RADAR_DENSE;
  signals.forEach(row => {
    const index = Math.max(0, products.findIndex(product => product.id === row.product_id));
    const jitter = idHash(row.id);
    const angle = index * slice - Math.PI / 2 + slice * (0.12 + 0.76 * jitter);
    const radius = 26 + (RADAR_RADIUS - 26) * idHash(row.id + "r");
    const closed = activeReview(row).closed;
    const dot = svgNode("circle", {cx: (Math.cos(angle) * radius).toFixed(1), cy: (Math.sin(angle) * radius).toFixed(1),
      r: dense ? (closed ? 1.2 : 1.6) : (closed ? 3.2 : 4.4),
      class: "radar-dot " + (closed ? "done" : "open") + (dense ? " dense" : "")});
    if (!dense) { dot.setAttribute("tabindex", "0"); dot.setAttribute("role", "button"); }
    dot.style.animationDelay = (jitter * 2.4).toFixed(2) + "s";
    const title = svgNode("title", {});
    title.textContent = row.id + ": " + String(row.text || "").slice(0, 80);
    dot.append(title);
    dot.setAttribute("aria-label", "Fall " + row.id + " öffnen");
    dot.addEventListener("click", () => openCase(row.id));
    dot.addEventListener("keydown", event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); openCase(row.id); } });
    dots.append(dot);
  });
  // Product names on top of the dots so they stay readable.
  dots.append(...sectors.querySelectorAll(".radar-label"));
}

function renderOverview(pending) {
  const action = $("next-step");
  const hasData = Boolean(state.rows.length);
  const first = pending[0];
  const title = first ? fmt.format(pending.length) + " offene Prüffälle" : hasData ?
    "Keine offenen Fälle in der Auswahl" : "Bereit für die erste Lieferung";
  action.replaceChildren(element("h2",title));
  const actions = element("div",null,"actions");
  if (first) {
    const preview = element("div",null,"case-preview");
    const context = [first.product_name, first.campaign_name, first.id].filter(Boolean).join(" · ");
    preview.append(element("p",context,"case-location"), caseQuote(first),
      element("p",reviewReasons(first).map(([,label]) => label).join(" · ") || "Menschliche Prüfung offen", "case-reason"));
    action.append(preview);
    actions.append(button("Nächsten Fall prüfen",()=>openCase(first.id),"button primary"));
  }
  const link = element("a",hasData ? "Prüfliste öffnen" : "Lieferungen ansehen",first ? "button quiet" : "button primary");
  link.href = hasData ? "#review" : "#runs";
  actions.append(link);
  action.append(actions);
  const last = state.runs[0];
  const card = $("last-activity");
  const delta = state.delivery_changes;
  card.replaceChildren(element("h2",delta ? "Lieferung 2 im Vergleich" : "Letzter Import"));
  if (delta) {
    const updates = delta.changes.length;
    const reused = delta.reused;
    const bar = element("div",null,"bar reuse-bar");
    bar.setAttribute("role","img");
    bar.setAttribute("aria-label",fmt.format(updates)+" neue Analyseversionen, "+fmt.format(reused)+" wiederverwendet");
    for (const [value,className] of [[updates,"updated-part"],[reused,"reused-part"]]) {
      if (!value) continue;
      const segment = element("span",null,className);
      segment.style.flexGrow = String(value);
      bar.append(segment);
    }
    const counts = element("div",null,"import-counts");
    card.append(element("p","Bei der zweiten Lieferung hat das Programm nur neue oder geänderte Kommentare bewertet. Alles andere wurde übernommen – das spart Zeit und KI-Kosten.","muted"));
    for (const [value,label] of [[updates,"neu bewertet"],[reused,"übernommen, nicht neu bewertet"]]) {
      const count = element("div",null,"import-count");
      count.append(element("strong",fmt.format(value)),element("span",label));
      counts.append(count);
    }
    card.append(counts,bar);
    const replay = state.submission?.delivered?.replay;
    if (replay) card.append(element("p","0 neue Analysen bei der unveränderten Wiederholung","note"));
    const changes = element("a","Änderungen ansehen","button");
    changes.href = "#runs";
    changes.dataset.focusTarget = "delivery-changes-title";
    const proof = element("div",null,"actions");
    proof.append(changes);
    card.append(proof);
  } else if (last) {
    const stats = last.summary.classification;
    card.append(element("p",last.delivery+" · "+(runNames[last.status] || last.status),"activity-name"),
      element("p",dateLabel(last.finished_at || last.started_at),"muted"));
    if (stats) card.append(element("p",fmt.format(stats.attempted)+" neu analysiert · "+
      fmt.format(stats.cache_hits)+" wiederverwendet","activity-counts"));
  } else {
    card.append(element("p","CSV-Ordner und ZIP-Dateien erscheinen unter Lieferungen.","muted"));
  }
  const checkLink = element("a","Abgabecheck öffnen","button");
  checkLink.href = "#submission";
  const cardActions = card.querySelector(".actions") || element("div",null,"actions");
  cardActions.append(checkLink);
  if (!cardActions.parentNode) card.append(cardActions);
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
    const productRows = rows.filter(row => row.product_id === product.id);
    const count = productRows.filter(modelFlag).length;
    const awaiting = productRows.filter(row => ["pending","error"].includes(row.status)).length;
    card.append(element("h3", product.name), element("span", fmt.format(count) + " mögliche Nebenwirkungen in Kommentaren", "tag warn"),
      element("p", product.active_ingredient || "Wirkstoff fehlt", "muted"));
    if (awaiting) card.append(element("p",fmt.format(awaiting)+" Analysen offen","note"));
    const fda = product.fda;
    if (fda?.reactions?.length) {
      const reactions = fda.adverse_reactions || fda.reactions;
      const list = element("ol", null, "fda-list");
      const top = Math.max(1, ...reactions.slice(0,5).map(r => r.count));
      for (const r of reactions.slice(0,5)) {
        const item = element("li", null);
        const meter = element("span", null, "fda-meter");
        meter.style.setProperty("--share", (r.count / top).toFixed(3));
        meter.setAttribute("aria-hidden", "true");
        item.append(element("span", reactionName(r.term), "fda-term"), element("span", fmt.format(r.count) + " Meldungen", "muted fda-count"), meter);
        list.append(item);
      }
      card.append(element("p", "Häufigste Meldungen in den USA zum Wirkstoff:", "muted"), list);
      if (fda.non_reaction_terms?.length) {
        card.append(element("p", "Nicht mitgezählt, weil keine Körperreaktion: " +
          fda.non_reaction_terms.slice(0,3).map(r => reactionName(r.term)).join(", "), "note"));
      }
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

function renderReviewProgress(rows, pending) {
  const target = $("review-progress");
  const total = reviewSelection(rows,"all").length;
  const done = total - pending.length;
  target.replaceChildren();
  if (!total) {
    target.append(element("p","Keine Prüffälle in dieser Auswahl. Hier gibt es nichts zu tun.","progress-text"));
    return;
  }
  const share = done / total;
  const text = element("div",null,"progress-copy");
  text.append(element("strong",pending.length ? "Noch "+fmt.format(pending.length)+" offen" : "Alles erledigt ✓"),
    element("span",fmt.format(done)+" von "+fmt.format(total)+" Fällen entschieden"));
  const bar = element("div",null,"progress-bar");
  bar.setAttribute("role","progressbar");
  bar.setAttribute("aria-label","Prüffortschritt");
  bar.setAttribute("aria-valuemin","0");
  bar.setAttribute("aria-valuemax",String(total));
  bar.setAttribute("aria-valuenow",String(done));
  bar.style.setProperty("--share",String(share));
  bar.append(element("span"));
  target.append(text,bar);
  if (pending.length) {
    const next = pending[0];
    const go = button("Nächsten offenen Fall prüfen →",()=>openCase(next.id),"button primary progress-go");
    target.append(go,element("p","Wichtigste zuerst: mögliche Nebenwirkungen stehen oben.","progress-text"));
  }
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
    if (review && !activeReview(row).closed && row.side_effect_flag) entry.classList.add("is-flag");
    const first = element("div");
    const decision = activeReview(row);
    const analysed = row.status === "ok" || row.status === "demo";
    first.append(element("strong",row.id),element("br"),element("span",
      review ? reviewNames[decision.state] : analysed ? topicNames[row.topic] : "Analyse offen",
      "tag " + (decision.closed ? "ok" : row.side_effect_flag ? "warn" : "")));
    if (review) {
      const causes = reviewReasons(row).map(([,label]) => label);
      if (causes.length) first.append(element("div",causes.join(" · "),"note"));
      if (!decision.closed) first.append(element("div","Vorschlag: "+suggestDecision(row).title,"note suggestion-hint"));
    }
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

function renderWorkflow() {
  const status = $("workflow-status");
  const board = $("delivery-board");
  const data = state.automation;
  board.replaceChildren();
  renderArchives($("archive-board"),data?.archives);
  const preflight = embedded.interactive && state.preflight_available;
  $("preflight-run").hidden = !preflight;
  $("preflight-hint").textContent = preflight ?
    "Prüft CSV-Ordner, ZIP-Dateien und die Referenzstichprobe. Dafür sind keine KI-Aufrufe nötig." :
    "Die Vorprüfung ist im lokalen Server mit eingerichtetem Lieferordner verfügbar.";
  if (!data) {
    status.replaceChildren(element("p",embedded.interactive ? "Warte auf den ersten Status des Ordnerwächters." :
      "Diese Vorschau zeigt einen gespeicherten Arbeitsstand.","empty"));
    return;
  }
  const age = (Date.now() - Date.parse(data.heartbeat_at)) / 1000;
  const fresh = Number.isFinite(age) && age < Math.max(12,(data.heartbeat_seconds || 8)*3);
  const modes = {starting:"Startet",scanning:"Prüft Dateien",processing:"Verarbeitet",evaluating:"Vergleicht Labels",
    backing_up:"Erstellt eine Sicherung",
    waiting:"Aktiv · wartet auf Dateien",attention:"Lieferung braucht Aufmerksamkeit",finished:"Einmalscan abgeschlossen",
    stopped:"Gestoppt",failed:"Unterbrochen"};
  const archived = !embedded.interactive;
  const disconnected = !archived && !data.stopped_at && !fresh;
  const badge = archived ? "Gespeicherter Lauf" : disconnected ? "Seit längerem kein Status" : modes[data.phase];
  status.replaceChildren(element("span",badge || "Status offen","status-chip"+(disconnected ? " status-hold" : "")));
  const info = [data.inbox ? "Ordner „"+data.inbox+"“" : "",data.last_scan_at ? "Letzte Prüfung "+dateLabel(data.last_scan_at) : ""].filter(Boolean);
  if (info.length) status.append(element("p",info.join(" · "),"muted"));
  if (!archived && data.inbox) status.append(element("p","Lege CSV-Ordner oder ein ZIP in den Eingang.","note"));
  if (data.active_delivery && !disconnected) status.append(element("p",data.active_delivery+" wird verarbeitet.","activity-name"));
  const counts = data.counts || {};
  if (Object.keys(counts).length) {
    const row = element("div",null,"workflow-counts");
    for (const [key,label] of [["complete","verarbeitet"],["missing","unvollständig"],["waiting_previous","warten auf Vorgänger"],
      ["retry","mit Wiederholung"],["invalid","Korrektur nötig"]]) {
      if (key !== "complete" && !counts[key]) continue;
      row.append(element("span",fmt.format(counts[key] || 0)+" "+label,"tag"));
    }
    status.append(row);
  }
  const names = {complete:"Verarbeitet",missing:"Dateien fehlen",stabilising:"Wartet auf stabilen Stand",
    waiting_previous:"Wartet auf frühere Lieferung",retry:"Wiederholung geplant",invalid:"Korrektur nötig"};
  for (const entry of data.deliveries || []) {
    const row = element("div",null,"delivery-row");
    const head = element("div",null,"delivery-head");
    head.append(element("strong",entry.name),element("span",names[entry.status] || entry.status,
      "tag "+(entry.status === "complete" ? "ok" : "warn")));
    row.append(head);
    if (entry.archive) row.append(element("p","Quelle "+entry.archive,"note"));
    const reason = entry.missing_files?.join(", ") || entry.previous_delivery || entry.message ||
      (entry.retry_seconds ? "Erneuter Versuch in ungefähr "+fmt.format(entry.retry_seconds)+" s" : "");
    if (reason) row.append(element("p",reason,"note"));
    board.append(row);
  }
  if (!board.children.length) board.append(element("p","Im Ordner wurden noch keine Lieferungen erfasst.","empty"));
}

function renderArchives(target, archives = []) {
  target.replaceChildren();
  if (!archives.length) return;
  const states = {read:"Dateien erkannt",invalid:"Korrektur nötig",stabilising:"Wartet auf stabilen Stand"};
  target.append(element("h3","ZIP-Eingänge"));
  for (const archive of archives) {
    const row = element("div",null,"delivery-row");
    const head = element("div",null,"delivery-head");
    head.append(element("strong",archive.name),element("span",states[archive.status],
      "tag "+(archive.status === "read" ? "ok" : "warn")));
    row.append(head);
    const contents = [...(archive.deliveries || []),...(archive.labels ? ["Referenzstichprobe"] : [])].join(" · ");
    if (archive.message || contents) row.append(element("p",archive.message || contents,"note"));
    target.append(row);
  }
}

function renderPreflight(result) {
  const root = $("preflight-result");
  const names = {valid:"Importstruktur geprüft",missing:"Dateien fehlen",invalid:"Datei oder Spalte prüfen",
    check_rows:"Zeilen prüfen",empty:"Leer"};
  root.replaceChildren(element("p",result.input_ready ? "Beide Lieferungen sind einlesbar." :
    "Bei der Vorprüfung sind noch Punkte offen.","activity-name"));
  if (result.error) root.append(element("p",result.error,"notice error"));
  for (const delivery of result.deliveries || []) {
    const row = element("div",null,"delivery-row");
    const head = element("div",null,"delivery-head");
    head.append(element("strong",delivery.folder),element("span",names[delivery.status] || delivery.status,
      "tag "+(delivery.status === "valid" ? "ok" : "warn")));
    row.append(head);
    if (delivery.archive) row.append(element("p","Quelle "+delivery.archive,"note"));
    const details = delivery.missing_files?.join(", ") || delivery.error;
    if (details) row.append(element("p",details,"note"));
    if (delivery.import) row.append(element("p",fmt.format(delivery.import.unresolved_comments)+" offene Kommentarzuordnungen", "note"));
    if (delivery.issues?.length) {
      const list = element("ul",null,"issue-list");
      for (const issue of delivery.issues) list.append(element("li", fmt.format(issue.count)+" × "+(issueNames[issue.issue] || issue.issue)));
      row.append(list);
    }
    root.append(row);
  }
  const sample = result.labelled_sample;
  if (sample) root.append(element("p","Referenzdatei · "+(sample.status === "missing" ? "ausstehend (optional)" :
    sample.status === "valid" ? fmt.format(sample.rows)+" gültige Labels" : names[sample.status] || sample.status),"note"));
  if (sample?.error) root.append(element("p",sample.error,"note"));
  const archives = element("div",null,"archive-findings");
  renderArchives(archives,result.archives);
  root.append(archives);
}

async function requestPreflight() {
  const control = $("preflight-run");
  control.disabled = true;
  $("preflight-result").replaceChildren(element("p","Der Lieferordner wird geprüft …","note"));
  try {
    if (!csrfToken) await loadServerState();
    const response = await fetch("/api/preflight",{
      method:"POST", headers:{"Content-Type":"application/json","X-Review-Token":csrfToken},body:"{}"
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Vorprüfung fehlgeschlagen.");
    renderPreflight(result);
  } catch (error) {
    $("preflight-result").replaceChildren(element("p",error.message,"notice error"));
  } finally {
    control.disabled = false;
  }
}

function renderEvaluation() {
  const root = $("evaluation-data");
  root.replaceChildren();
  const labels = state.automation?.labels;
  const messages = {missing:"Im Lieferordner fehlt die optionale Datei labelled_sample.csv.",
    waiting:"Der Vergleich wartet auf einen abgeschlossenen Import.",invalid:"Die Referenzdatei konnte nicht ausgewertet werden.",
    empty:"Die Referenzdatei enthält keine Bewertungen."};
  if (labels?.status && messages[labels.status]) root.append(element("p",messages[labels.status],"notice"));
  if (labels?.message) root.append(element("p",labels.message,"note"));
  if (!evaluation) {
    if (!root.children.length) root.append(element("p","Sobald ein Import und gültige Referenzlabels zusammen vorliegen, kann der Vergleich beginnen.","empty"));
    return;
  }
  const current = evaluation.current_run && (!labels || evaluation.evaluation_mode === "manual" ||
    (labels.status === "ready" && labels.evaluated_at === evaluation.evaluated_at));
  const scope = current ? "Vergleich zum letzten Lauf" : "Gespeicherter Vergleich";
  root.append(element("span",scope,"status-chip"+(current ? "" : " status-hold")));
  const grid = element("div",null,"eval-grid");
  const items = [
    ["Verglichene Labels",fmt.format(evaluation.scored)+" / "+fmt.format(evaluation.labelled)],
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
  if (evaluation.evaluated_at) root.append(element("p","Geprüft am "+dateLabel(evaluation.evaluated_at),"note"));
  if (evaluation.unscored_positive_references) {
    root.append(element("p",fmt.format(evaluation.unscored_positive_references)+
      " markierte Referenzfälle konnten nicht mit dem aktuellen Modellstand verglichen werden.","notice"));
  }
  if (evaluation.field_matches) {
    const breakdown = element("div",null,"eval-splits");
    const fields = element("section");
    fields.append(element("h3","Treffer nach Feld"));
    for (const [field,label] of [["topic","Thema"],["sentiment","Stimmung"],["side_effect_flag","Sicherheitsmarkierung"]]) {
      fields.append(element("p",label+" · "+fmt.format(evaluation.field_matches[field])+
        " von "+fmt.format(evaluation.scored)));
    }
    const languages = element("section");
    languages.append(element("h3","Treffer nach Sprache"));
    const names = {de:"Deutsch",en:"Englisch",other:"Andere Sprache",unknown:"Sprache fehlt"};
    for (const [code,bucket] of Object.entries(evaluation.language_breakdown || {})) {
      languages.append(element("p",names[code]+" · "+fmt.format(bucket.exact)+
        " von "+fmt.format(bucket.scored)+" vollständig richtig"));
    }
    if (!languages.querySelector("p")) languages.append(element("p","Keine vergleichbaren Fälle.","muted"));
    breakdown.append(fields,languages);
    root.append(breakdown);
  }
  const details = element("details",null,"section-details");
  details.append(element("summary","Abweichungen und fehlende Vergleiche ansehen"));
  details.open = Boolean(evaluation.safety_false_negatives);
  for (const item of evaluation.disagreements || []) {
    const issue = element("div",null,"issue");
    const missed = item.expected.side_effect_flag && !item.predicted.side_effect_flag;
    issue.append(element("strong",item.comment_id+(missed ? " · Sicherheitshinweis übersehen" : "")),
      element("div","Erwartet "+topicNames[item.expected.topic]+" / "+sentimentLabels[item.expected.sentiment]+
        " · Ergebnis "+topicNames[item.predicted.topic]+" / "+sentimentLabels[item.predicted.sentiment],"muted"));
    if (item.reason) issue.append(element("p",item.reason,"note"));
    issue.append(button("Kommentar "+item.comment_id+" öffnen",()=>openCase(item.comment_id)));
    details.append(issue);
  }
  const skipReasons = {prediction_unavailable:"Erfolgreiche Analyse fehlt",
    edited_text:"Die Referenz gehört zu einer anderen Textfassung",
    edited_revision:"Das Änderungsdatum der Referenz passt nicht zur aktuellen Fassung",
    unverified_revision:"Für den bearbeiteten Kommentar fehlt eine eindeutige Referenzfassung"};
  for (const item of skipped) {
    const issue = element("div",item.comment_id+" · "+(skipReasons[item.kind] || item.reason),"issue muted");
    if (item.reference_flag) issue.append(element("p","Als möglicher Sicherheitshinweis markiert","note"));
    details.append(issue);
  }
  root.append(details);
}

function renderDeliveryChanges() {
  const root = $("delivery-changes");
  const record = state.delivery_changes;
  root.replaceChildren();
  if (!record) {
    root.append(element("p","Nach der ersten Neuanalyse in Lieferung 2 erscheint hier der Vergleich.","empty"));
    return;
  }
  const names = {new:"Neu",edited:"Text geändert",context:"Modellkontext geändert",
    configuration:"Modellkonfiguration geändert",reanalysed:"Erneut analysiert"};
  const counts = Object.fromEntries(Object.keys(names).map(key=>[key,0]));
  for (const change of record.changes) counts[change.reason]++;
  root.append(element("p","Lauf "+record.run_id+" · "+(runNames[record.status] || record.status)+
    " · "+fmt.format(record.reused)+" frühere Ergebnisse wiederverwendet","muted"));
  const summary = element("ul",null,"change-summary");
  for (const [key,label] of Object.entries(names)) {
    if (counts[key]) summary.append(element("li",fmt.format(counts[key])+" × "+label,"tag"));
  }
  root.append(summary);
  const details = element("details",null,"section-details");
  details.append(element("summary","Betroffene Kommentare ansehen"));
  for (const change of record.changes.slice(0,12)) {
    const row = element("div",null,"delivery-row delivery-head");
    row.append(element("span",change.comment_id+" · "+names[change.reason]+
      (["ok","demo"].includes(change.status) ? "" : " · Analyse offen")),
      button("Fall öffnen",()=>openCase(change.comment_id,change.version_id)));
    details.append(row);
  }
  if (record.changes.length > 12) details.append(element("p","Die CSV enthält alle Änderungen dieses Laufs.","note"));
  root.append(details,button("Änderungen als CSV",()=>downloadCSV(
    ["comment_id","version_id","change_reason","analysis_status"],record.changes.map(change=>
      [change.comment_id,change.version_id,change.reason,change.status]),"delivery_2_changes.csv")));
}

function renderSubmission() {
  const root = $("submission-data");
  const check = state.submission;
  root.replaceChildren();
  if (!check) return;
  const headlines = {example:"Vorschau mit Beispieldaten",ready:"Technische Prüfung bestanden",pending:"Technische Prüfung offen"};
  root.append(element("p",headlines[check.status],"status-chip"+(check.status === "ready" ? "" : " status-hold")));
  if (state.automation?.phase === "processing" || state.revision?.status === "running") {
    root.append(element("p","Ein neuer Import läuft. Die Nachweise zeigen den Stand des letzten geladenen Berichts.","notice"));
  }
  if (check.inbox_pending) root.append(element("p","Im überwachten Eingang sind Lieferungen offen oder widersprüchlich. Abgabe gesperrt.","notice"));
  const {delivered,csv,model,openfda,labels} = check;
  const csvStatus = {matched:fmt.format(csv.records)+" Kommentare in fünf Spalten geprüft",
    missing:"Ergebnisdatei fehlt",unreadable:"Ergebnisdatei ist nicht lesbar",mismatch:"Ergebnisdatei weicht von der Datenbank ab"};
  const proof = [
    ["Originaldaten",check.origin === "supplied" ? "Bereitgestellte Daten im aktiven Lauf" :
      "Abschließender Lauf mit WEFRA-Daten steht aus",check.origin === "supplied"],
    ["Lieferung 1",delivered.first ? "Abgeschlossen in Lauf "+delivered.first : "Importnachweis fehlt",delivered.first],
    ["Lieferung 2",delivered.second ? "Nach Lieferung 1 verarbeitet in Lauf "+delivered.second :
      "Geordneter Importnachweis fehlt",delivered.second],
    ["Wiederholung",delivered.replay ? "0 neue Analysen · "+fmt.format(delivered.replay.reused)+
      " wiederverwendet in Lauf "+delivered.replay.id : "Wiederholung der vier CSV-Dateien für den aktuellen Stand steht aus",delivered.replay],
    ["Ergebnis-CSV",csvStatus[csv.status],csv.status === "matched" && csv.records > 0],
    ["Sprachmodell",fmt.format(model.real)+" von "+fmt.format(model.total)+" durch ein Sprachmodell analysiert"+
      (model.demo ? " · "+fmt.format(model.demo)+" mit Demoregeln" : "")+
      (model.verified !== undefined ? " · "+fmt.format(model.verified)+" aktuelle Eingabe-/Modell-Fingerabdrücke" : ""),
      model.total > 0 && model.real === model.total && (model.verified ?? 0) === model.total],
    ["openFDA",fmt.format(openfda.checked)+" von "+fmt.format(openfda.total)+" Produkten mit geprüfter Abfrage",
      openfda.total > 0 && openfda.checked === openfda.total],
    ["Referenzlabels (optional)",labels ? fmt.format(labels.scored)+" von "+fmt.format(labels.labelled)+" vergleichbar" :
      "Aktueller Vergleich steht aus",labels?.scored]
  ];
  for (const [label,detail,done] of proof) {
    const row = element("div",null,"delivery-row");
    const head = element("div",null,"delivery-head");
    head.append(element("strong",label),element("span",done ? "Belegt" : "Offen","tag "+(done ? "ok" : "warn")));
    row.append(head,element("p",detail,"note"));
    root.append(row);
  }
}

function renderBackups() {
  const summary = $("backup-summary");
  const list = $("backup-list");
  const automation = state.automation?.backup;
  const newest = automation?.latest;
  const records = state.backups?.items ?? (newest ? [newest] : []);
  const current = state.revision || state.summary;
  const labels = {ready:"Automatische Sicherung aktuell",waiting:"Wartet auf den ersten abgeschlossenen Lauf",
    running:"Automatische Sicherung läuft",retry:"Erneuter Versuch geplant",scheduled:"Weitere Prüfentscheidungen werden zusammen gesichert",
    disabled:"Manuelle Sicherungen verfügbar"};
  $("backup-actions").hidden = !embedded.interactive;
  $("backup-create").disabled = backupBusy;
  summary.replaceChildren();
  if (automation?.status || !embedded.interactive) {
    const label = embedded.interactive ? labels[automation.status] : "Gespeicherter Arbeitsstand";
    if (label) summary.append(element("span",label,"status-chip"+(automation?.status === "retry" ? " status-hold" : "")));
  }
  if (embedded.interactive && automation?.message) summary.append(element("p",automation.message,"note"));
  if (embedded.interactive && automation?.next_at) summary.append(element("p","Frühestens "+dateLabel(automation.next_at),"note"));
  if (state.backups?.error) summary.append(element("p",state.backups.error,"notice error"));
  if (state.backups?.unreadable) summary.append(element("p",fmt.format(state.backups.unreadable)+" Sicherungsverzeichnisse sind unlesbar.","notice"));
  list.replaceChildren();
  if (!records.length) {
    list.append(element("p",embedded.interactive ? "Für diese Datenbank liegt noch keine Sicherung vor." :
      "Am lokalen Server kannst du Wiederherstellungspunkte erstellen und prüfen.","empty"));
    return;
  }
  for (const item of records) {
    const row = element("article",null,"delivery-row backup-record");
    const info = element("div");
    const revision = item.revision || {};
    const same = revision.run_id === current.run_id && revision.review_event_id === current.review_event_id && revision.status === current.status;
    info.append(element("h3",dateLabel(item.created_at)+" · "+item.engine),
      element("p",(item.trigger === "automatic" ? "Automatisch" : "Manuell")+" · "+fmt.format(Math.ceil(item.bytes/1024))+" KiB"+
        (revision.run_id ? " · Lauf "+fmt.format(revision.run_id) : ""),"note"),
      element("p",fmt.format(item.counts.comments)+" Kommentare · "+fmt.format(item.counts.review_events)+" Prüfentscheidungen","note"),
      element("span",same ? "Aktueller Stand" : "Gesicherter Stand","tag"));
    row.append(info);
    if (embedded.interactive) {
      const verify = button("Sicherung prüfen",()=>requestBackup(item.id));
      verify.disabled = backupBusy;
      row.append(verify);
    }
    list.append(row);
  }
}

async function requestBackup(ident = null) {
  if (backupBusy) return;
  backupBusy = true;
  const result = $("backup-message");
  result.hidden = false;
  result.classList.remove("error");
  result.textContent = ident ? "Sicherung wird geprüft …" : "Sicherung wird erstellt und geprüft …";
  renderBackups();
  try {
    if (!csrfToken) await loadServerState();
    const response = await fetch(ident ? "/api/backups/verify" : "/api/backups", {method:"POST",
      headers:{"Content-Type":"application/json","X-Review-Token":csrfToken},body:JSON.stringify(ident ? {id:ident} : {})});
    const backup = await response.json();
    if (!response.ok) throw Error(backup.error || "Sicherung fehlgeschlagen.");
    result.textContent = ident ? "Sicherung geprüft. Prüfsumme und Dateiformat stimmen." :
      "Sicherung erstellt und geprüft. Stand vom "+dateLabel(backup.created_at)+".";
    if (!ident) {
      const current = state.backups || {items:[],unreadable:0};
      state.backups = {...current,items:[{...backup,trigger:"manual"},...current.items].slice(0,12)};
      try { await loadServerState(); } catch { setConnectionMessage("Die Sicherung wurde erstellt. Der Anzeigenstand konnte gerade nicht neu geladen werden."); }
    }
  } catch (error) {
    result.classList.add("error");
    result.textContent = error.message;
  } finally {
    backupBusy = false;
    renderBackups();
  }
}

function render() {
  const rows = filtered();
  const pending = reviewSelection(rows,"open");
  const reviewMode = $("review-filter").value;
  const reason = $("review-reason").value;
  const queue = reviewMode === "open" && reason === "all" ? pending : reviewSelection(rows,reviewMode,reason);
  const filterActive = Boolean($("product").value || $("campaign").value || $("search").value.trim());
  $("filter-state").textContent = filterActive ? fmt.format(rows.length)+" von "+fmt.format(state.rows.length) : "";
  $("review-count").textContent = fmt.format(pending.length) + " offen";
  const openTotal = state.rows.filter(row => (row.needs_review || activeReview(row).event) && !activeReview(row).closed).length;
  $("nav-count").textContent = fmt.format(openTotal);
  $("nav-count").hidden = !openTotal;
  reviewPage = Math.min(reviewPage, Math.max(0, Math.ceil(queue.length/pageSize)-1));
  allPage = Math.min(allPage, Math.max(0, Math.ceil(rows.length/pageSize)-1));
  renderMetrics(rows,pending.length);
  renderRadar(rows);
  countedOnce = true;
  renderOverview(pending);
  renderTable($("review-rows"),queue,reviewPage,true);
  renderReviewProgress(rows,pending);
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

function changedFragments(before, after) {
  const earlier = before.match(/\s+|\S+/g) || [];
  const later = after.match(/\s+|\S+/g) || [];
  const commonLimit = Math.min(earlier.length,later.length);
  let start = 0;
  let end = 0;
  while (start < commonLimit && earlier[start] === later[start]) start++;
  while (start + end < commonLimit && earlier.at(-1-end) === later.at(-1-end)) end++;
  return [earlier,later].map(words => [
    words.slice(0,start).join(""),
    words.slice(start,words.length-end).join(""),
    words.slice(words.length-end).join("")
  ]);
}

function caseComparison(row, versionId = null) {
  const versions = row.history || [];
  const index = versionId === null ? versions.length-1 : versions.findIndex(version=>version.id===versionId);
  if (index < 1) return null;
  const previous = versions[index-1], current = versions[index];
  if (previous.input_hash === current.input_hash) return null;
  const box = element("details",null,"section-details case-comparison");
  box.open = versionId !== null || activeReview(row).state === "stale";
  box.append(element("summary","Vorher und nachher · Version "+previous.id+" → "+current.id));
  const grid = element("div",null,"comparison-grid");
  const textChanged = previous.text_snapshot !== current.text_snapshot;
  const fragments = changedFragments(previous.text_snapshot || "",current.text_snapshot || "");
  for (const [i, version] of [previous,current].entries()) {
    const item = element("div",null,i ? "comparison-after" : "comparison-before");
    item.append(element("h3",i ? "Nachher" : "Vorher"));
    if (textChanged) {
      const quote = element("blockquote");
      const [leading,change,trailing] = fragments[i];
      quote.append(document.createTextNode(leading));
      if (change) quote.append(element("mark",change));
      quote.append(document.createTextNode(trailing));
      if (!quote.textContent) quote.textContent = "Kommentartext fehlte";
      item.append(quote);
    }
    item.append(factList([
      ["Produkt",version.product_name_snapshot || "Produkt offen"],
      ["Wirkstoff",version.ingredient_snapshot || "Wirkstoff offen"],
      ["Sprache",version.language_snapshot || "Sprache offen"],
      ["Auswertung",topicNames[version.topic]+" · "+sentimentLabels[version.sentiment]]
    ]));
    grid.append(item);
  }
  box.append(grid,button("Vergleich erklären",()=>openHelp("comparison")));
  return box;
}

function openCase(id, comparisonVersion = null) {
  const row = state.rows.find(item => item.id === id);
  if (!row) return;
  const body = dialogContent("Kommentar " + row.id);
  const labels = [
    ["Vorschlag",suggestDecision(row).title],
    ["Bezug",[row.product_name || "Produkt offen",row.campaign_name || "Kampagne offen",
      "Post "+(row.source_post_id || "fehlt")].join(" · ")],
    ["Auswertung",topicNames[row.topic]+" · "+(["ok","demo"].includes(row.status) ? sentimentLabels[row.sentiment] : "Analyse offen")],
    ["Prüfstatus",reviewNames[activeReview(row).state]]
  ];
  const technical = [["Modell und Version",row.version_id ? row.model+" · "+row.version_id : "Steht aus"]];
  const causes = reviewReasons(row).map(([,label]) => label);
  if (causes.length) labels.push(["Prüfgrund",causes.join(" · ")]);
  const usage = row.meta?.usage;
  if (typeof row.meta?.latency_ms === "number") technical.push(["Analysedauer",fmt.format(row.meta.latency_ms)+" ms"]);
  if (usage) technical.push(["Modell-Token",fmt.format(usage.input_tokens || 0)+" Eingabe · "+fmt.format(usage.output_tokens || 0)+" Ausgabe"]);
  body.append(caseQuote(row),factList(labels));
  if (row.evidence) body.append(element("p","Die hervorgehobene Textstelle wurde im Kommentar gefunden.","note"));
  if (row.version_id) body.append(reviewForm(row));
  const more = document.createElement("details");
  more.className = "case-more";
  more.append(element("summary","Mehr Details (Begründung der KI, Technik, Verlauf)"));
  more.append(element("h3","Begründung der Auswertung"),element("p",row.reason),factList(technical));
  const actions = element("div",null,"actions");
  actions.append(button("Markierung erklären",()=>openHelp("safety")),
    button("Versionen erklären",()=>openHelp("versions")));
  const comparison = caseComparison(row,comparisonVersion);
  more.append(actions);
  if (comparison) { more.open = true; more.append(comparison); }
  more.append(caseHistory(row));
  body.append(more);
}

function reviewForm(row) {
  const form = element("form",null,"review-form");
  form.noValidate = true; // validated below with a visible German message instead of a browser bubble
  form.append(element("h3","Deine Entscheidung"));
  const proposal = suggestDecision(row);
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
  reviewer.value = reviewerName;
  reviewerLabel.append(reviewer);
  const noteLabel = element("label","Begründung");
  const note = document.createElement("textarea");
  note.required = true;
  note.minLength = 5;
  note.maxLength = 2000;
  noteLabel.append(note);
  decision.value = proposal.decision;
  note.value = proposal.note;
  const suggestion = element("div",null,"suggestion");
  suggestion.id = "suggestion";
  suggestion.append(element("p","Vorschlag des Programms","suggestion-kicker"),
    element("p",proposal.title,"suggestion-title"),
    element("p",proposal.why,"muted"),
    element("p","Bitte zuerst den Kommentar oben lesen. Freigeben speichert deine Entscheidung mit deinem Kürzel.","note"),
    reviewerLabel);
  const approve = button("Vorschlag freigeben",()=>{
    decision.value = proposal.decision;
    note.value = proposal.note;
    form.requestSubmit();
  },"button primary");
  const adjust = button("Selbst anpassen",()=>{
    custom.open = true;
    decision.focus();
  });
  const quick = element("div",null,"actions");
  quick.append(approve,adjust);
  suggestion.append(quick);
  const custom = document.createElement("details");
  custom.className = "custom-decision";
  custom.append(element("summary","Andere Entscheidung oder eigener Text"));
  const submit = element("button","Entscheidung speichern","button");
  submit.type = "submit";
  const message = element("p","","status-message");
  message.setAttribute("role","status");
  form.append(element("p",embedded.interactive ?
    "Die Entscheidung wird in der lokalen Datenbank gespeichert." :
    "In dieser Vorschau bleibt die Entscheidung in deinem Browser. Mit dem CSV-Export kannst du sie mitnehmen.","note"),
    suggestion,custom,message);
  custom.append(decisionLabel,noteLabel,submit);
  form.addEventListener("submit",async event => {
    event.preventDefault();
    const data = {comment_id:row.id,version_id:row.version_id,decision:decision.value,
      reviewer:reviewer.value.trim(),note:note.value.trim()};
    if (!data.reviewer || data.note.length < 5) {
      message.textContent="Bitte gib oben dein Kürzel ein (z. B. TK) und mindestens fünf Zeichen Begründung.";
      if (!data.reviewer) reviewer.focus();
      return;
    }
    submit.disabled=true;
    try {
      await saveReview(data);
      reviewerName = data.reviewer;
      render();
      openCase(row.id);
      const confirmation = element("div",null,"review-result");
      confirmation.append(element("p",browserSaved ?
        "Entscheidung gespeichert. Der Verlauf zeigt den neuen Eintrag." :
        "Entscheidung in dieser Sitzung erfasst. Sichere sie über den CSV-Export."));
      const reason = activeScreen === "review" ? $("review-reason").value : "all";
      const next = reviewSelection(filtered(),"open",reason).find(item => item.id !== row.id);
      if (next) confirmation.append(button("Nächsten offenen Fall öffnen",()=>openCase(next.id),"button primary"));
      $("drawer-body").prepend(confirmation);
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
    const row = state.rows.find(item => item.id === data.comment_id);
    if (row && row.version_id === data.version_id) {
      const decision = result.event.decision;
      row.review_events = [...row.review_events,result.event];
      row.review = {state:decision,event:result.event,closed:["escalate","dismiss"].includes(decision)};
    }
    try { await loadServerState(); } catch { setConnectionMessage("Die Entscheidung wurde gespeichert. Der Anzeigenstand konnte gerade nicht neu geladen werden."); }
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
  const request = ++loadSequence;
  activeLoad = request;
  try {
    const response = await fetch("/api/state", {cache:"no-store"});
    if (!response.ok) throw Error("Der lokale Datenstand konnte nicht gelesen werden.");
    const result = await response.json();
    if (activeLoad !== request) return;
    state = result.data;
    evaluation = result.evaluation;
    csrfToken = result.review_token;
    loadedRevision = revisionKey(state);
    setConnectionMessage("");
    refreshView();
  } finally {
    if (activeLoad === request) activeLoad = 0;
  }
}

function revisionKey(data) {
  const labels = data.automation?.labels;
  return JSON.stringify([data.revision?.run_id,data.revision?.status,data.revision?.review_event_id,
    labels?.status,labels?.evaluated_at]);
}

function setConnectionMessage(message) {
  const block = $("connection-status");
  block.hidden = !message;
  if (block.textContent !== message) block.textContent = message;
}

async function pollProgress() {
  if (pollBusy || activeLoad || document.hidden) return;
  pollBusy = true;
  try {
    const response = await fetch("/api/progress", {cache:"no-store"});
    if (!response.ok) throw Error("Der Status des lokalen Servers ist gerade nicht verfügbar.");
    const progress = await response.json();
    if (activeLoad) return;
    if (revisionKey(progress) !== loadedRevision && !dialog.open && progress.revision?.status !== "running") {
      await loadServerState();
    } else {
      const backupBefore = JSON.stringify([state.automation?.backup,state.backups]);
      const importingBefore = state.automation?.phase === "processing";
      state.automation = progress.automation;
      renderWorkflow();
      if (importingBefore !== (state.automation?.phase === "processing")) renderSubmission();
      state.backups = progress.backups;
      if (!backupBusy && backupBefore !== JSON.stringify([state.automation?.backup,state.backups])) renderBackups();
      setConnectionMessage("");
    }
  } catch (error) {
    setConnectionMessage(error.message);
  } finally {
    pollBusy = false;
  }
}

function refreshView() {
  setFilters();
  renderProvenance();
  render();
  renderRuns();
  renderDeliveryChanges();
  renderWorkflow();
  renderEvaluation();
  renderBackups();
  renderSubmission();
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

function downloadServerCSV(filename) {
  const link = element("a");
  link.href = "/" + filename;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
}

function exportClassifications() {
  if (embedded.interactive) return downloadServerCSV("classified_comments.csv");
  downloadCSV(["comment_id","topic","sentiment","side_effect_flag","reason"],
     state.rows.map(r=>[r.id,r.topic,r.sentiment,r.side_effect_flag,r.reason]),"classified_comments.csv");
}

function exportReviewEvents() {
  if (embedded.interactive) return downloadServerCSV("review_events.csv");
  const source = [...state.rows.flatMap(row=>row.review_events), ...localEvents];
  const columns = ["event_id","comment_id","version_id","decision","note","reviewer","created_at"];
  downloadCSV(columns,source.map(event=>[event.id,event.comment_id,event.version_id,event.decision,
    event.note,event.reviewer,event.created_at]),"review_events.csv");
}

function exportCampaignMetrics() {
  if (embedded.interactive) return downloadServerCSV("campaign_metrics.csv");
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
    group.flagged += Number(modelFlag(row));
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
  setCampaignFilter();
  $("campaign").value="";
  $("search").value="";
  $("review-filter").value="open";
  $("review-reason").value="all";
  resetPages();
}

async function refreshFromButton() {
  try {
    await loadServerState();
  } catch (error) {
    setConnectionMessage(error.message);
  }
}

for (const control of document.querySelectorAll("[data-help]")) {
  control.addEventListener("click",()=>openHelp(control.dataset.help));
}
$("product").addEventListener("change",()=>{setCampaignFilter();resetPages();});
for (const id of ["campaign","review-filter","review-reason"]) $(id).addEventListener("change",resetPages);
$("search").addEventListener("input",resetPages);
$("filters").addEventListener("submit",event=>event.preventDefault());
$("filters").addEventListener("reset",resetFilters);
$("show-code").addEventListener("click",()=>openCode());
$("refresh").addEventListener("click",refreshFromButton);
$("csv").addEventListener("click",exportClassifications);
$("review-export").addEventListener("click",exportReviewEvents);
$("campaign-csv").addEventListener("click",exportCampaignMetrics);
$("preflight-run").addEventListener("click",requestPreflight);
$("backup-create").addEventListener("click",()=>requestBackup());
dialog.addEventListener("keydown",handleDialogKey);
document.addEventListener("click",navigate);
window.addEventListener("hashchange",()=>showScreen(location.hash.slice(1),true));
window.addEventListener("popstate",()=>showScreen(location.hash.slice(1) || "overview",true));
$("refresh").hidden = !embedded.interactive;
refreshView();
showScreen(location.hash.slice(1) || "overview");
initTour();
if (embedded.interactive) {
  refreshFromButton();
  window.setInterval(pollProgress,6000);
}
