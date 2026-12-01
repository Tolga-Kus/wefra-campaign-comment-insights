"""Build a source reference without executing any of the displayed code."""
from __future__ import annotations
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PURPOSES = {
    "connect": "Öffnet die Datenbank mit dem passenden Treiber und lädt ihr Schema.",
    "migrate": "Übernimmt vorhandene Daten in die neue Struktur und sichert den letzten alten Ergebnisstand.",
    "comment_rows": "Verbindet Kommentare mit Posts, Kampagnen und Produkten. Fehlende Beziehungen bleiben sichtbar.",
    "read_csv": "Liest die Kopfzeile und Datensätze aus einer CSV. Fehlerhafte Formen erhalten eine konkrete Meldung.",
    "normalise": "Bereinigt einen Datensatz und sammelt Hinweise, ohne die Quelle zu überschreiben.",
    "ingest": "Importiert die verbundenen Dateien in einer Transaktion und schützt neuere Bearbeitungen.",
    "check_deliveries": "Prüft beide Lieferungen in ihrer Reihenfolge in einer temporären Datenbank im Arbeitsspeicher.",
    "check_delivery": "Ermittelt fehlende Dateien und fasst die Ergebnisse des normalen CSV-Imports zusammen.",
    "check_label_file": "Prüft, ob die optionalen Referenzbewertungen vorliegen und gültig sind.",
    "read_labels": "Liest eindeutige Kommentar-IDs und gültige Referenzbewertungen für den Modellvergleich.",
    "digest": "Erzeugt aus einem Inhalt einen stabilen Fingerabdruck. Gleiche Eingaben ergeben denselben Wert.",
    "timestamp": "Prüft Zeitangaben und vereinheitlicht gültige Werte auf UTC.",
    "clean": "Bereinigt äußere Leerzeichen, BOM und Unicode. Interne Textstruktur bleibt erhalten.",
    "classify": "Holt eine feste Kategorie vom Modell und prüft Format und mögliche Sicherheitshinweise.",
    "input_data": "Legt genau die Felder fest, die das Sprachmodell erhält.",
    "input_hash": "Erkennt Änderungen am Kommentar und am Produktkontext, den das Modell sieht.",
    "validate_result": "Kontrolliert Feldnamen, erlaubte Werte und den echten Boolean der Modellantwort.",
    "safety_backstop": "Markiert mögliche Sicherheitshinweise zusätzlich anhand des Quelltexts.",
    "validate_base_url": "Prüft die Adresse des Modells und verlangt bei entfernten Diensten HTTPS.",
    "classify_comments": "Liest den Cache und analysiert neue oder geänderte Modell-Eingaben.",
    "_run_locked": "Verbindet Import, Klassifikation, API-Abfrage und Export mit einem Laufprotokoll.",
    "run": "Sperrt die Verarbeitung pro Datenbank und startet einen wiederholbaren Lauf.",
    "pipeline_lock": "Verhindert eine zweite aktive Verarbeitung derselben Datenbank.",
    "traced_step": "Speichert Start, Dauer und Ausgang eines Verarbeitungsschritts.",
    "request_json": "Fragt einen HTTP-Endpunkt mit Zeitlimit und begrenzten Wiederholungen ab.",
    "query_url": "Erstellt die openFDA-Abfrage, die die API nach Wirkstoff suchen und Meldungen zählen lässt.",
    "enrich": "Ruft Wirkstoffdaten ab, nutzt den Cache und zeigt Abrufprobleme getrennt.",
    "ingredient_key": "Vereinheitlicht einen Wirkstoffnamen für die Zuordnung zum Cache.",
    "report_data": "Sammelt aktuelle Fälle, frühere Auswertungen, Entscheidungen und Laufdaten.",
    "render_report": "Erzeugt eine portable Browseransicht mit dem aktuellen Datenstand.",
    "export_results": "Schreibt den vorgeschriebenen CSV-Export und einen eigenen Export der Prüfentscheidungen.",
    "csv_campaign_metrics": "Zählt Kommentare, Stimmung und offene Prüffälle pro Kampagne für die Weitergabe an ein BI-Werkzeug.",
    "atomic_text": "Ersetzt eine Datei erst nach dem vollständigen Schreiben ihres neuen Inhalts.",
    "current_versions": "Findet die gespeicherte Version hinter jeder aktuellen Auswertung.",
    "review_state": "Ordnet Entscheidungen der richtigen Version zu und erkennt neu zu prüfende Fälle.",
    "record_review": "Speichert eine menschliche Entscheidung mit Begründung zur aktuell angezeigten Version.",
    "version_history": "Liest frühere Ergebnisse zusammen mit dem damaligen Kommentartext.",
    "evaluate": "Vergleicht Vorhersagen mit Referenzlabels und zählt Treffer, Fehler und fehlende Analysen.",
    "compare": "Vergleicht zwei Modellstände auf denselben bewertbaren Kommentaren.",
    "signature": "Erkennt durch einen Datei-Fingerabdruck neue oder bearbeitete Lieferungen.",
    "scan": "Prüft stabile Lieferordner und verarbeitet sie nacheinander.",
    "heartbeat": "Aktualisiert den Zeitstempel des Ordnerwächters auch während einer Analyse.",
    "update_reference": "Vergleicht die Referenzlabels neu, wenn sich der letzte fertige Lauf oder die Referenzdatei ändert.",
    "delivery_order": "Sortiert nummerierte Lieferungen nach ihrer Zahl.",
    "processing_epoch": "Liest den aktiven Verarbeitungsstand, damit frühere Importquittungen bei einem Modellwechsel nicht fälschlich weitergelten.",
    "stale_reason": "Erkennt Datensätze, die wegen eines älteren Zeitstempels oder einer älteren Lieferung den aktuellen Stand nicht ersetzen dürfen.",
    "invalidate_changed_inputs": "Setzt Fälle schon beim Import wieder auf offen, wenn sich der Text oder sein Modellkontext ändert.",
    "version_issue": "Prüft, ob ein Referenzlabel zur bewerteten Textfassung gehört.",
    "first_delivery_imported": "Prüft anhand der Datenbank, ob Lieferung 1 schon verarbeitet wurde.",
    "delivery_evidence": "Prüft die Importreihenfolge und bindet die Wiederholung an dieselben Eingabedateien, das aktive Modell und die genaue Ergebnis-CSV.",
    "check_result_csv": "Vergleicht die fünf Felder der gespeicherten CSV mit dem aktuellen Datenbankstand.",
    "submission_check": "Prüft Herkunft, Import, Analyse, openFDA und Ergebnisdatei anhand lokaler Nachweise.",
    "check_submission": "Liest einen gespeicherten Stand für den Abgabecheck im Terminal.",
    "demo_check": "Verarbeitet beide Beispiele und wiederholt Lieferung 2 in einer temporären Datenbank.",
    "change_reason": "Unterscheidet neue Kommentare, bearbeiteten Text, geänderten Modellkontext und Modellwechsel.",
    "delivery_changes": "Verbindet neu gespeicherte Analyseversionen mit dem Lauf der zweiten Lieferung.",
    "read_archive": "Liest nur die benötigten CSV-Dateien aus einem ZIP und ordnet sie der jeweiligen Lieferung zu.",
    "resolve_delivery": "Findet die Dateien eines Lieferordners und prüft, ob vorhandene ZIP-Kopien denselben Inhalt haben.",
    "inspect_archives": "Zeigt ZIP-Eingänge im Status an und liest eine Datei erneut, wenn sie sich geändert hat.",
    "caseComparison": "Stellt den Kommentar und seinen Produktkontext aus zwei gespeicherten Versionen gegenüber.",
    "changedFragments": "Markiert die Textteile zwischen dem gemeinsamen Anfang und Ende zweier Versionen.",
    "renderOverview": "Zeigt einen offenen Prüffall und die Wiederverwendung aus dem letzten relevanten Import.",
    "report_revision": "Liest Kennungen des jüngsten Laufs und der jüngsten Prüfentscheidung für die Aktualisierung.",
    "create_backup": "Kopiert den Datenbankstand konsistent und veröffentlicht die Sicherung erst nach der Prüfung.",
    "verify_backup": "Prüft Dateigröße, Prüfsumme und Datenbankstruktur eines vorhandenen Wiederherstellungspunkts.",
    "restore_backup": "Stellt die Datenbank in einer neuen SQLite-Datei oder einer leeren PostgreSQL-Datenbank wieder her.",
    "update_backup": "Sichert einen abgeschlossenen Lauf und fasst schnell aufeinanderfolgende Prüfentscheidungen zusammen.",
    "backup_facts": "Erfasst die Datensatzzahlen und den letzten Lauf für den Vergleich nach der Wiederherstellung.",
    "active_evaluation": "Zeigt, ob eine Auswertung zum aktuellen Lauf gehört, und hält frühere Ergebnisse sichtbar.",
    "workflow": "Liefert Status des Ordnerwächters, Datenbanktyp und Verfügbarkeit der Vorprüfung.",
    "main": "Liest Startoptionen ein und verbindet sie mit dem jeweiligen Programmeinstieg.",
    "load_env": "Ergänzt lokale Einstellungen, falls die Umgebung sie noch nicht definiert.",
    "parser": "Legt Startparameter und die erlaubten Werte fest.",
    "do_GET": "Liefert eine erlaubte Ressource oder den aktuellen Stand an den lokalen Browser.",
    "do_POST": "Kontrolliert die Herkunft des Aufrufs und speichert eine lokale Prüfentscheidung.",
    "openHelp": "Erklärt eine sichtbare Funktion und verweist auf die zugehörige Code-Stelle.",
    "openCode": "Zeigt eine ausgewählte Quelldatei im Erklärfenster.",
    "openCase": "Zeigt den Kommentar, seine Zuordnung und den Verlauf der Auswertung.",
    "saveReview": "Speichert die Entscheidung zur aktuellen Version und aktualisiert den Fallstatus.",
    "render": "Aktualisiert die sichtbare Darstellung mit der aktuellen Filterauswahl.",
    "renderCampaigns": "Zeigt die Stimmung je Kampagne. Ausstehende Analysen haben einen eigenen Status.",
    "renderProducts": "Zeigt Markierungen pro Produkt mit den zugehörigen Wirkstoffdaten.",
    "renderRuns": "Zeigt Laufstatus, Cache und tatsächlich gemessene Schritte.",
    "showScreen": "Wechselt zu einem Arbeitsbereich und markiert ihn in der Navigation.",
    "navigate": "Verknüpft die Navigation mit der Zurück-Taste des Browsers.",
    "renderOverview": "Zeigt die nächste Aufgabe und die Zahlen des letzten Imports.",
    "renderWorkflow": "Zeigt den letzten Status des Ordnerwächters, fehlende Dateien und Wiederholungen.",
    "renderBackups": "Zeigt vorhandene Sicherungen, den gesicherten Lauf und die Zahl der enthaltenen Entscheidungen.",
    "requestBackup": "Startet eine Sicherung oder prüft eine vorhandene Datei über den lokalen Server.",
    "reviewSelection": "Sortiert Prüffälle und wendet die ausgewählte Kombination aus Status und Prüfgrund an.",
    "renderPreflight": "Zeigt die vom Server gelieferten Dateiprüfungen und deren Gründe.",
    "requestPreflight": "Startet die Prüfung des eingerichteten Ordners über den lokalen Server.",
    "revisionKey": "Erkennt, ob sich ein Lauf, ein Prüfergebnis oder der Modellvergleich geändert hat.",
    "pollProgress": "Fragt einen kleinen Status ab und lädt neue Ergebnisse bei einer Änderung nach.",
    "setCampaignFilter": "Bietet die Kampagnen an, die zum ausgewählten Produkt gehören.",
    "downloadServerCSV": "Lädt den für die Abgabe vorgesehenen Export vom laufenden Server.",
    "filtered": "Wählt Kommentare nach Produkt, Kampagne und Suchtext aus.",
    "renderTable": "Erstellt die sichtbaren Zeilen einer Kommentar- oder Prüftabelle.",
    "renderCode": "Verknüpft die ausgewählte Funktion mit ihren Zeilen, Referenzen und Hinweisen.",
    "renderEvaluation": "Zeigt Stichprobengröße sowie falsche und nicht ausgewertete Fälle.",
    "paging": "Teilt längere Tabellen in kleinere Seiten auf.",
    "loadServerState": "Fragt den aktuellen Stand beim laufenden lokalen Server ab.",
    "element": "Erstellt ein Browser-Element und befüllt Inhalte als Text.",
    "$": "Findet das Element mit der angegebenen eindeutigen Kennung auf der Seite.",
    "button": "Erzeugt eine Schaltfläche und verbindet sie mit ihrer Aktion.",
    "helpButton": "Öffnet das passende Erklärfenster und gibt den Zweck für Screenreader an.",
    "dateLabel": "Formatiert ein gespeichertes Datum für die Anzeige im Browser.",
    "readLocalEvents": "Liest bereits gespeicherte Entscheidungen der Vorschau auf diesem Gerät.",
    "activeReview": "Liefert den aktuellen Prüfstatus der angezeigten Analyseversion.",
    "fillSelect": "Ersetzt die Auswahlmöglichkeiten und behält einen weiterhin gültigen Filter bei.",
    "setFilters": "Befüllt die Filter mit Produkten und Kampagnen aus dem aktuellen Stand.",
    "renderProvenance": "Zeigt Herkunft, Modell und Verarbeitungsstand neben der Überschrift.",
    "renderMetrics": "Zählt Kommentare und Prüffälle in der Filterauswahl.",
    "dialogContent": "Öffnet das gemeinsame Fenster und setzt Titel, Größe und Fokus.",
    "handleDialogKey": "Schließt das geöffnete Fenster mit der Escape-Taste.",
    "selectLine": "Markiert eine Quellzeile und zeigt ihren Hinweis an.",
    "setFunctions": "Lädt die Funktionen der ausgewählten Datei und springt zur angefragten Stelle.",
    "chooseFile": "Sucht nach passenden Dateinamen oder Funktionen und aktualisiert die Auswahl.",
    "factList": "Erstellt eine Liste aus Feldnamen und Werten für die Fallansicht.",
    "caseQuote": "Zeigt den Kommentar und hebt einen tatsächlich gefundenen Textausschnitt hervor.",
    "caseHistory": "Ordnet frühere Modellversionen den jeweiligen Prüfentscheidungen zu.",
    "reviewForm": "Zeigt das Bewertungsformular und prüft die Eingaben vor dem Speichern.",
    "refreshView": "Lädt alle sichtbaren Bereiche aus dem aktuellen Datenstand neu.",
    "csvField": "Maskiert Anführungszeichen in einem einzelnen CSV-Feld.",
    "downloadCSV": "Stellt ausgewählte Spalten als herunterladbare Datei bereit.",
    "exportClassifications": "Erstellt die fünf vorgegebenen Felder je Kommentar für die Ergebnisdatei.",
    "exportReviewEvents": "Stellt die gespeicherten menschlichen Entscheidungen für die Weitergabe zusammen.",
    "exportCampaignMetrics": "Erstellt Kennzahlen je Kampagne für die Nutzung in einem BI-Werkzeug.",
    "resetPages": "Zeigt nach einem Filterwechsel wieder die erste Seite der Listen.",
    "resetFilters": "Setzt Produkt, Kampagne, Suche und Prüfstatus auf die Ausgangswerte.",
    "refreshFromButton": "Fragt den lokalen Server ab und zeigt gegebenenfalls eine Fehlermeldung.",
}

LINE_TEXT = {
    "blank": "Leerzeile zur Gliederung des Codes.",
    "comment": "Kommentar für Menschen. Python oder der Browser führt ihn nicht aus.",
    "import": "Lädt Bausteine, die diese Datei verwendet.",
    "function": "Definiert eine Funktion. Der Rumpf läuft beim Aufruf.",
    "class": "Definiert einen Typ, der Daten und passende Funktionen zusammenfasst.",
    "assign": "Speichert einen Wert oder ein Zwischenergebnis unter einem Namen.",
    "return": "Gibt das Ergebnis an den Aufrufer zurück.",
    "if": "Prüft eine Bedingung und wählt abhängig vom Ergebnis den nächsten Schritt.",
    "loop": "Wiederholt Schritte für mehrere Werte.",
    "with": "Verwaltet Eintritt und Abschluss, zum Beispiel für Dateien und Transaktionen.",
    "try": "Beginnt einen Bereich mit definierter Fehlerbehandlung.",
    "except": "Behandelt einen passenden Fehler.",
    "raise": "Meldet eine fehlerhafte Eingabe oder einen fehlerhaften Zustand.",
    "assert": "Prüft eine Erwartung. Eine Abweichung lässt den Test fehlschlagen.",
    "call": "Ruft eine Funktion oder Methode auf.",
    "sql": "SQL liest oder ändert Daten. Der genaue Befehl steht im Quelltext.",
    "text": "Textwert oder Teil einer mehrzeiligen Beschreibung.",
    "flow": "Steuert die nächste Position im Programmablauf.",
    "decorator": "Ergänzt die darunter definierte Funktion um ein bestimmtes Verhalten.",
    "code": "Teil der Anweisung im gewählten Funktionsbereich.",
    "html": "Definiert die Struktur der Oberfläche.",
    "css": "Regelt Darstellung, Platzierung oder den Wechsel des Layouts.",
    "yaml": "Legt eine Einstellung im Aufbau der Container oder der Prüfautomation fest.",
}

NODE_KINDS = (
    ((ast.FunctionDef, ast.AsyncFunctionDef), "function"), (ast.ClassDef, "class"),
    ((ast.Import, ast.ImportFrom), "import"), ((ast.Assign, ast.AnnAssign, ast.AugAssign), "assign"),
    (ast.Return, "return"), ((ast.If, ast.IfExp), "if"),
    ((ast.For, ast.AsyncFor, ast.While), "loop"), ((ast.With, ast.AsyncWith), "with"),
    (ast.Try, "try"), (ast.ExceptHandler, "except"), (ast.Raise, "raise"),
    (ast.Assert, "assert"), (ast.Call, "call"), ((ast.Break, ast.Continue, ast.Pass), "flow"),
)

def call_name(node):
    """Resolve a dotted name from syntax without running the function."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = call_name(node.value)
        return (parent + "." if parent else "") + node.attr
    return ""

def line_kind(line, language):
    """Describe source lines that do not begin a Python syntax node."""
    line = line.strip()
    if not line: return "blank"
    if line.startswith(("#", "//", "<!--")): return "comment"
    if line.startswith("@") and language == "python": return "decorator"
    if re.match(r"(?:async\s+)?function ", line): return "function"
    if line.startswith(("const ", "let ")): return "assign"
    if line.startswith("return "): return "return"
    if line.startswith(("if ", "if (")): return "if"
    if line.startswith(("for ", "while ")): return "loop"
    if re.search(r"\b(SELECT|INSERT INTO|UPDATE SET|CREATE TABLE|JOIN)\b", line): return "sql"
    return language if language in LINE_TEXT else "code"

def python_reference(path, source):
    """Index all methods and functions, including tests and nested helpers."""
    tree = ast.parse(source, filename=path)
    functions, hints, parents = [], {}, {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    for node in ast.walk(tree):
        line = getattr(node, "lineno", None)
        kind = next((label for node_type, label in NODE_KINDS if isinstance(node, node_type)), None)
        if line and kind and line not in hints:
            value = call_name(node.func) if isinstance(node, ast.Call) else getattr(node, "name", "")
            hints[line] = [kind, value]
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        names = [node.name]
        parent = parents.get(node)
        while parent:
            if isinstance(parent, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                names.insert(0, parent.name)
            parent = parents.get(parent)
        purpose = PURPOSES.get(node.name)
        doc = ast.get_docstring(node) or ""
        if node.name.startswith("test_"):
            purpose = "Automatisierter Test für " + node.name.removeprefix("test_").replace("_", " ") + "."
        callees = sorted({call_name(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)} - {""})
        functions.append({"name":".".join(names), "line":line, "end":node.end_lineno,
                          "purpose":purpose or doc or LINE_TEXT["function"], "doc":doc[:500],
                          "arguments": [a.arg for a in node.args.posonlyargs+node.args.args+node.args.kwonlyargs],
                          "calls":callees[:25]})
    return sorted(functions, key=lambda f:f["line"]), hints

def javascript_reference(source):
    """Index named JS functions and variable-bound arrows, including nested helpers."""
    declarations = re.finditer(
        r"(?m)^([ \t]*)(?:(?:async\s+)?function\s+([\w$]+)\s*\(([^)\n]*)\)"
        r"|(?:const|let)\s+([\w$]+)\s*=\s*(?:async\s+)?\(([^)\n]*)\)\s*=>)", source
    )
    functions = []
    for match in declarations:
        indent, name, arguments, arrow_name, arrow_args = match.groups()
        name = name or arrow_name
        arguments = arguments if arguments is not None else arrow_args
        line = source.count("\n", 0, match.start()) + 1
        line_tail = source[match.end():].split("\n", 1)[0].strip()
        # Multiline functions close at the same indentation as their declaration.
        close = re.search(r"(?m)^" + re.escape(indent) + r"}[ \t]*;?[ \t]*$",
                          source[match.end():]) if line_tail == "{" else None
        end = source.count("\n", 0, match.end() + close.start()) + 1 if close else line
        functions.append({"name":name, "line":line, "end":end,
                          "purpose":PURPOSES.get(name, LINE_TEXT["function"]),
                          "arguments":[p.strip() for p in arguments.split(",") if p.strip()], "calls":[],"doc":""})
    return functions, {}

def code_catalog():
    """Include source, tests, prompts and configuration. Exclude credentials and data files."""
    paths = [ROOT / file for file in ("main.py", "app.py", "start_demo.py", "evaluate.py", "watch.py", "check_deliveries.py", "backup.py", "verify_submission.py",
             "compose.yaml", "Dockerfile", ".github/workflows/checks.yml")]
    for folder in ("campaign_insights", "scripts", "tests"):
        paths.extend(sorted((ROOT / folder).glob("*.py")))
    paths.extend(ROOT / file for file in ("web/app.js", "web/style.css", "web/report.html", "prompts/classify.txt"))
    files = []
    for path in paths:
        if not path.is_file():
            continue
        name = path.relative_to(ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        language = {".py":"python", ".js":"javascript", ".css":"css", ".html":"html",
                    ".yaml":"yaml",".yml":"yaml"}.get(path.suffix, "text")
        functions, hints = [], {}
        if language == "python":
            functions, hints = python_reference(name, source)
        elif language == "javascript":
            functions, hints = javascript_reference(source)
        for n, line in enumerate(source.splitlines(), 1):
            hints.setdefault(n, [line_kind(line, language), ""])
        files.append({"path":name, "language":language, "source":source,
                      "functions":functions, "hints":hints})
    return {"files":files,"line_text":LINE_TEXT,
            "function_count":sum(len(f["functions"]) for f in files),
            "line_count":sum(len(f["source"].splitlines()) for f in files)}

def help_item(title, body, code, function):
    return {"title":title, "body":body, "code":code, "function":function}

HELP = {
    "overview":help_item("Was zeigt die Übersicht?", "Die Kennzahlen beziehen sich auf die aktuelle Filterauswahl. Der Kopf nennt Herkunft, Modell und Stand der Daten.", "campaign_insights/report.py", "report_data"),
    "comments":help_item("Wie werden Kommentare verbunden?", "Ein Kommentar verweist auf einen Post, der zu einer Kampagne und einem Produkt gehört. Fehlt der Post, bleiben der Kommentar und die ursprüngliche Post-ID erhalten.", "campaign_insights/db.py", "comment_rows"),
    "safety":help_item("Was bedeutet eine Markierung?", "Modell und Textregeln können einen Kommentar markieren. Ausstehende Analysen bleiben ebenfalls in der Prüfliste. Ein Mensch sieht den Quelltext und entscheidet über die weitere Bearbeitung.", "campaign_insights/llm.py", "safety_backstop"),
    "review":help_item("Wie funktioniert die menschliche Prüfung?", "Jede Entscheidung gilt für genau die angezeigte Analyseversion. Ändert sich diese Version, erscheint ein bislang abgeschlossener Fall wieder in der Liste. Der lokale Server speichert in der Datenbank. Die HTML-Vorschau speichert auf diesem Gerät.", "campaign_insights/reviews.py", "record_review"),
    "sentiment":help_item("Wie wird Stimmung gezählt?", "Die Übersicht zählt positive, neutrale und negative Kommentare je Kampagne. Offene und fehlgeschlagene Analysen werden als offene Analysen gezählt.", "web/app.js", "renderCampaigns"),
    "fda":help_item("Was zeigt openFDA?", "Die Werte zählen Reaktionen in spontan eingegangenen Meldungen zu einem Wirkstoff. Die Behörde weist darauf hin, dass sich daraus weder Häufigkeiten in der Bevölkerung noch Kausalität ableiten lassen.", "campaign_insights/fda.py", "enrich"),
    "quality":help_item("Was passiert mit Datenfehlern?", "Die Anwendung meldet Duplikate, fehlende Zuordnungen und ungültige Zeitangaben. Kommentare ohne Quell-ID erhalten eine technische Kennung und bleiben prüfbar.", "campaign_insights/ingest.py", "ingest"),
    "preflight":help_item("Wie prüfe ich die CSV-Lieferungen vor dem Import?", "Klicke beim lokalen Server auf Lieferungen vorprüfen. Die Prüfung verwendet die CSV-Ordner und ZIP-Dateien im Eingang. Sie meldet fehlende Dateien, fehlerhafte Spalten und auffällige Zeilen.", "check_deliveries.py", "check_deliveries"),
    "cache":help_item("Wann wird die KI erneut aufgerufen?", "Text, Sprache und relevanter Produktkontext bilden den Eingabe-Fingerabdruck. Erfolgreiche Ergebnisse mit gleichem Fingerabdruck und gleicher Modellkonfiguration können wiederverwendet werden.", "campaign_insights/pipeline.py", "classify_comments"),
    "versions":help_item("Welchen Stand habe ich geprüft?", "Zu jeder Auswertung gehören die damaligen Eingaben und eine Versionsnummer. Die Historie macht sichtbar, was sich geändert hat und welche Entscheidung damals getroffen wurde.", "campaign_insights/reviews.py", "version_history"),
    "runs":help_item("Was zeigt der Laufverlauf?", "Er zeigt Import, Analyse, API-Abfrage und Export. Jede Zeile stammt aus einem echten Lauf. Unterbrochene Verarbeitung und aufgeschobene Analysen haben einen sichtbaren Status.", "campaign_insights/tracing.py", "traced_step"),
    "export":help_item("Welche Daten werden exportiert?", "Die Abgabe-CSV enthält die fünf vorgegebenen Felder. Prüfentscheidungen sind als eigene CSV mit Version, Datum und Begründung verfügbar.", "campaign_insights/report.py", "export_results"),
    "bi":help_item("Wie lassen sich die Zahlen weiterverwenden?", "Der BI-Export enthält Kennzahlen je Kampagne und Produkt ohne einzelne Kommentartexte. So kann ein Team sie in ein eigenes Reporting übernehmen.", "campaign_insights/report.py", "csv_campaign_metrics"),
    "code":help_item("Wie lese ich den Code?", "Wähle eine Datei und eine Funktion. Das Fenster zeigt den echten Quelltext und seine Zeilen. Ein Klick auf die Zeilennummer erklärt die Anweisung oder ihre Rolle.", "campaign_insights/explain.py", "code_catalog"),
    "eval":help_item("Wie wurde die Analyse bewertet?", "Referenzlabels werden mit der Vorhersage verglichen. Das Ergebnis zeigt Treffer pro Feld und Sprache, verpasste Sicherheitshinweise sowie markierte Referenzfälle ohne aktuellen Vergleich.", "evaluate.py", "evaluate"),
    "automation":help_item("Wie startet die Verarbeitung automatisch?", "Der Ordnerwächter erkennt CSV-Ordner und ZIP-Dateien. Er verarbeitet vollständige Lieferungen in der richtigen Reihenfolge. Ändert sich eine fehlerhafte Datei, prüft er ihren neuen Inhalt. Eine erfolgreiche Lieferung erhält einen Beleg und aktualisiert den Referenzvergleich.", "watch.py", "scan"),
    "docker":help_item("Was startet Docker Compose?", "Compose startet PostgreSQL, die lokale Weboberfläche und den Ordnerwächter. Der Datenbankdienst meldet seine Bereitschaft, bevor die anderen Dienste starten.", "compose.yaml", None),
    "backup":help_item("Was wird gesichert?", "Die Sicherung enthält die Datenbank mit Kommentaren, Modellversionen, Prüfentscheidungen, Laufhistorie und openFDA-Daten. Zu jeder Datei gehören eine Prüfsumme und die Datensatzzahlen.", "campaign_insights/backups.py", "create_backup"),
    "restore":help_item("Wie stelle ich eine Sicherung wieder her?", "Die Projektanleitung zeigt die Wiederherstellung in eine neue SQLite-Datei oder eine leere PostgreSQL-Datenbank. So kannst du den wiederhergestellten Stand öffnen und Vergleiche durchführen.", "campaign_insights/backups.py", "restore_backup"),
    "changes":help_item("Warum wurde ein Kommentar erneut analysiert?", "Die Liste vergleicht gespeicherte Versionen aus Lieferung 2. Sie zeigt neue Kommentare, Textänderungen, neuen Modellkontext und Modellwechsel. Wiederverwendete Ergebnisse stehen in der Summe.", "campaign_insights/submission.py", "delivery_changes"),
    "comparison":help_item("Woher kommen Vorher und Nachher?", "Beide Seiten zeigen gespeicherte Werte aus den angegebenen Versionen. Die Farbhervorhebung zeigt die geänderte Textstelle. Produkt, Wirkstoff, Sprache und Auswertung stehen bei beiden Versionen.", "web/app.js", "caseComparison"),
    "submission":help_item("Was prüft der Abgabecheck?", "Der lokale Check prüft Datenherkunft, die Reihenfolge der Lieferungen, Wiederverwendung, Analyse, openFDA und die gespeicherte Ergebnis-CSV. Vor der Abgabe muss WEFRA Zugriff auf das GitHub-Repository erhalten.", "campaign_insights/submission.py", "submission_check"),
}
