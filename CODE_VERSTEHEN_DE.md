# Dein Projekt verständlich erklärt

Diese Anleitung erklärt die tatsächlich gebaute Anwendung. KI-Hilfe ist in der Aufgabe ausdrücklich erlaubt. Du musst die Lösung trotzdem nachvollziehen können; gemeinsames Prüfen ist dafür sinnvoll.

## Der Ablauf in einem Satz

Vier CSV-Dateien werden eingelesen, bereinigt und in einer Datenbank verbunden. Eine KI ordnet Kommentare ein. Eine Webseite zeigt die Ergebnisse und die Kommentare, die ein Mensch prüfen muss.

## Die Dateien und ihre Aufgaben

| Datei | Was sie macht | So kannst du es erklären |
| --- | --- | --- |
| main.py | Nimmt den Ordner und Einstellungen entgegen | „Hier starte ich die Verarbeitung einer Lieferung.“ |
| campaign_insights/ingest.py | Liest CSVs, bereinigt Werte und ergänzt die Datenbank | „Ein Datensatz mit derselben ID wird aktualisiert, nicht doppelt angelegt.“ |
| campaign_insights/db.py | Legt Tabellen und Beziehungen fest | „Ein Kommentar gehört zu einem Post, der Post zu einer Kampagne und diese zu einem Produkt.“ |
| campaign_insights/llm.py | Ruft das Sprachmodell auf und kontrolliert seine Antwort | „Die KI liefert feste Kategorien; ich prüfe Format, Werte und mögliche Sicherheitssignale.“ |
| prompts/classify.txt | Enthält den Arbeitsauftrag für die KI | „Mögliche Nebenwirkungen haben Vorrang und werden für menschliche Prüfung markiert.“ |
| campaign_insights/fda.py | Ruft aggregierte Meldungen zu Wirkstoffen ab | „Ich lasse die API zählen und speichere die Antwort, statt Tausende Berichte herunterzuladen.“ |
| campaign_insights/pipeline.py | Führt alle Schritte in der richtigen Reihenfolge aus | „Das ist die Kette, ähnlich wie die Abläufe, an denen ich bei MASCHINE OS arbeite.“ |
| campaign_insights/report.py | Exportiert CSV und befüllt die Webseite | „Ich zeige echte gespeicherte Ergebnisse und kennzeichne Testdaten oder Fehler.“ |
| app.py | Zeigt den fertigen Bericht im lokalen Browser | „Der Server zeigt nur den erzeugten Ausgabeordner.“ |
| tests/test_pipeline.py | Prüft wichtige Fehlerfälle automatisch | „Ich kontrolliere unter anderem, dass Wiederholungen keine Duplikate und keine zusätzlichen KI-Aufrufe erzeugen.“ |

## Fünf Begriffe, die du kennen solltest

**Variable:** Ein benannter gespeicherter Wert, zum Beispiel der Kommentartext.

**Funktion:** Ein benannter Arbeitsschritt. classify bedeutet hier: einen Kommentar einordnen.

**Bedingung:** Eine Entscheidung. Wenn der Kommentar neu oder geändert ist, analysieren wir ihn.

**Schleife:** Wiederholt einen Schritt für mehrere Datensätze, hier etwa für jeden Kommentar.

**Hash:** Eine Art digitaler Fingerabdruck. Gleicher relevanter Inhalt ergibt denselben Fingerabdruck. So erkennen wir, dass eine vorhandene Analyse wiederverwendet werden kann.

## Warum vier Tabellen?

Stell dir das wie Lagerlogistik vor: Ein Artikel hat eine eindeutige Nummer. Lieferungen und Positionen verweisen auf diese Nummer, statt alle Angaben jedes Mal neu zu erfinden. Hier sind Produkte, Kampagnen, Posts und Kommentare die verbundenen Datensätze.

Eine **Primärschlüssel-ID** ist die eindeutige Nummer in einer Tabelle. Ein **Fremdschlüssel** verweist auf die Nummer in einer anderen Tabelle. Dadurch kann die Datenbank kontrollieren, welche Angaben zusammengehören.

## Warum keine doppelten Kommentare?

In ingest.py wird mit INSERT ... ON CONFLICT ... DO UPDATE gearbeitet. Das bedeutet: Neue ID anlegen; bekannte ID gezielt aktualisieren. Ein älterer Datensatz darf eine neuere Bearbeitung nicht zurückdrehen.

Der Hash für die KI umfasst den Kommentar und den relevanten Produktkontext. Ein neuer Lieferordner allein ist kein Grund für einen erneuten KI-Aufruf.

Für den **Abgabecheck** gibt es Fingerabdrücke für die vier Eingabedateien und die fertige Ergebnis-CSV. Beides wird mit dem aktiven Modellstand verbunden. Wenn sich die erste Lieferung, die Ergebnisdatei oder das Modell ändert, braucht die Abgabe einen neuen Nachweis. Steht ein Kommentar zweimal im Export, vergleichen wir am Ende den tatsächlich gespeicherten Text mit dem früheren Text. Eine vorübergehende Änderung während des Imports löst dadurch keinen überflüssigen Aufruf aus.

## Was passiert bei einem Fehler?

- Fehlt der Post, bleibt der Kommentar mit seiner ursprünglichen Post-ID erhalten. Er erscheint zur menschlichen Prüfung.
- Fehlt die Kommentar-ID, bekommt er eine klar gekennzeichnete technische Quarantäne-ID und bleibt ebenfalls sichtbar.
- Liefert die KI kaputtes JSON, wird der Kommentar nicht als unauffällig behandelt. Die Analyse bleibt als fehlerhaft markiert und wird später erneut versucht.
- Fällt openFDA aus, zeigt die Seite den Ausfall. Sie erfindet keine Zahlen.

## Gemeinsam prüfen: drei kurze Übungen

### 1. Wiederholung

```bash
python3 main.py examples/delivery_1 --provider demo --fda offline --output output/lernen
python3 main.py examples/delivery_1 --provider demo --fda offline --output output/lernen
```

Beim zweiten Aufruf muss classification.attempted gleich 0 sein. Die gespeicherten Analysen werden wiederverwendet. Die Demo verwendet Testregeln, kein echtes Sprachmodell.

### 2. Neue Lieferung

```bash
python3 main.py examples/delivery_2 --provider demo --fda offline --output output/lernen
```

Jetzt kommen zwei neue Kommentare dazu. c001 wurde bearbeitet. Außerdem wird ein zuvor fehlender Post geliefert, wodurch c011 erstmals einen bekannten Produktkontext bekommt. Deshalb werden genau vier Kommentare neu analysiert. Die übrigen 18 Analysen bleiben erhalten.

### 3. Eine kleine Änderung erklären

Öffne in einer Übungskopie `web/app.js`. Suche `const pageSize = 20` und ändere die Zahl testweise auf `10`. Lade den laufenden lokalen Bericht neu. Unter „Alle Kommentare“ zeigt die Seitennavigation jetzt „1 bis 10 von 22“. Du veränderst damit die Anzahl sichtbarer Zeilen pro Seite.

## Fragen, auf die du vorbereitet sein solltest

1. Was ist bei dir der Unterschied zwischen Demo-Modus und echter KI-Auswertung?
2. Warum verlierst du Kommentare mit einem fehlenden Post nicht?
3. Warum verursacht dieselbe Lieferung nicht wieder alle KI-Kosten?
4. Was passiert, wenn das Modell 'false' als Text statt als echtes JSON-Boolean liefert?
5. Warum sind openFDA-Meldezahlen keine Nebenwirkungsraten?
6. Welche Annahmen sind noch offen, weil die Originaldateien fehlen?
7. Welche Teile entstanden mit KI, und welche Fehler haben wir bei der Prüfung korrigiert?

Eine ehrliche Antwort auf eine unbekannte Detailfrage lautet beispielsweise: „Die Stelle würde ich mir im Code kurz ansehen und mit einem kleinen Test prüfen.“ Das ist besser als eine erfundene Erklärung.

## Die Oberfläche ausprobieren

Starte `python3 start_demo.py` und klicke in der Übersicht auf „Prüfliste öffnen“. Aus dem ZIP kannst du auch `output/preview/report.html` direkt öffnen. Unter „Lieferungen“ stehen der Stand des Ordnerwächters und die Laufhistorie. Die Fragezeichen öffnen Erklärungen. „Zugehörigen Code zeigen“ springt an die passende Stelle. In „Code verstehen“ kannst du nach Dateinamen und Funktionen suchen. Wähle eine Zeilennummer, um eine Erklärung zu sehen.

Nutze in der Prüfliste den **Prüfgrund**, um Sicherheitshinweise, offene Analysen und fehlende Zuordnungen einzeln zu sehen. Nach dem Speichern kannst du direkt zum nächsten offenen Fall aus derselben Auswahl gehen.

Mit `python3 start_demo.py` öffnest du die lokale Oberfläche mit aktivem Backend. Gehe auf „Lieferungen“ und klicke auf „Lieferungen vorprüfen“. Die Antwort kommt von demselben CSV-Import, den die automatischen Läufe verwenden. Unter „Modellvergleich“ erkennst du, zu welchem Lauf die ausgewertete Stichprobe gehört.

Unter **Sicherungen** siehst du, wie viele Kommentare und Prüfentscheidungen der gespeicherte Datenbankstand enthält. Eine Prüfsumme ist der Fingerabdruck der Datei. Ändert sich ihr Inhalt, meldet die Prüfung die Abweichung. Für einen Wiederherstellungstest verwendest du ein neues Ziel, sodass du beide Datenbankstände vergleichen kannst. Das Erklärfenster verlinkt auf `campaign_insights/backups.py`.

| Aufgabe im Gespräch | Was du zeigen und erklären kannst |
| --- | --- |
| Warum fehlen keine Kommentare wegen kaputter Zuordnung? | Öffne Lieferung 1. Ein unbekannter Post bleibt als Quell-ID erhalten. Lieferung 2 ergänzt ihn und verbindet den Kommentar mit dem Produkt. |
| Was passiert mit einer bearbeiteten Nachricht? | Suche c001. Im Verlauf stehen der frühere Text und die spätere Bearbeitung. Die Ergebnisse bleiben versioniert. Eine Entscheidung zu einer alten Version gilt nicht für die neue. |
| Was kostet eine Wiederholung? | Öffne die Laufhistorie. Zeige neue Analysen und Cache-Treffer. Bei identischer zweiter Lieferung werden alle 22 Ergebnisse wiederverwendet. Kosten in Euro hängen vom Anbieter ab. |
| Was passiert, wenn die API ausfällt? | Die Seite zeigt die Störung. Bei einer früher erfolgreichen Abfrage bleiben die letzten Zahlen und ihr Abrufdatum sichtbar. |
| Warum ist eine Bewertung nur ein Hinweis? | Zeige den Originaltext, den markierten Ausdruck und die Modellbegründung. Entscheide dann selbst, ob der Fall zur Fachprüfung gehört. |
| Welche Pluspunkte sind eingebaut? | Vergleich mit Referenzlabels, automatischer Ordnerwächter und lokaler Docker-Start mit PostgreSQL. |

### So führst du in 90 Sekunden durch die Demo

„Ich habe die Aufgabe mit KI-Unterstützung in einzelne Schritte zerlegt. Die Anwendung liest vier CSV-Dateien ein, verbindet sie und zeigt in der Prüfliste, welche Kommentare ein Mensch ansehen sollte.“

1. Öffne **Übersicht → Änderungen ansehen → c001**. Zeige den Wechsel von „Hilft mir beim Einschlafen“ zu „Jetzt habe ich nach der Einnahme Herzrasen“. Das erklärt, warum eine neue Analyse und eine menschliche Prüfung folgen.
2. Öffne `c011` in derselben Liste. In Lieferung 1 fehlte sein Post. Der Kommentar blieb in der Prüfliste. Lieferung 2 lieferte den Post nach und änderte so den Kontext, den die KI sah. Frühere Prüfeinträge gehören zur alten Analyseversion.
3. Öffne **Abgabecheck**. In der Demo wurden bei Lieferung 2 vier Kommentare neu analysiert und 18 Ergebnisse wiederverwendet. Bei identischen Dateien und derselben Modellkonfiguration wurden alle 22 Ergebnisse wiederverwendet. Zeige anschließend die fünf Felder mit „CSV herunterladen“. Im Terminal-Demoordner liegt die Datei unter `output/demo/classified_comments.csv`.

Für eine Nachfrage zur KI öffne **Modellvergleich**. Der gespeicherte lokale Modelltest stimmte in 14 von 19 bewertbaren, selbst erstellten Beispielen exakt mit den Referenzlabels überein. Das Label für die ältere Fassung von `c001` wurde getrennt ausgewiesen. Für eine Bewertung mit WEFRA-Referenzen brauchen wir deren Stichprobe.

### Dateien prüfen, bevor du die KI startest

Beim Start von `python3 check_deliveries.py` liest die Vorprüfung beide Ordner in der richtigen Reihenfolge. Sie verwendet denselben Import wie der Hauptlauf. In `check_deliveries.py` siehst du, wie die Funktion `check_delivery` die vier erwarteten Dateinamen mit dem Inhalt des Ordners abgleicht. `check_label_file` prüft die optionale Liste mit Referenzbewertungen. Die Ausgabe enthält Dateinamen, Zahlen und Prüfhinweise. Die temporäre Datenbank verschwindet nach dem Lauf.

## Das Prinzip hinter den Bonuspunkten

| Begriff | Erklärung in Alltagssprache |
| --- | --- |
| Referenzlabel | Eine erwartete Bewertung, die wir als Vergleich für dieselbe Eingabe verwenden. |
| Falsch negativ | In der Stichprobe war ein Sicherheitshinweis markiert. Das Programm hat ihn übersehen. |
| Falsch positiv | Das Programm hat vorsorglich markiert, obwohl die Referenz diese Markierung nicht enthält. |
| Ordnerwächter | Ein Programm prüft regelmäßig, ob eine vollständige neue Lieferung bereitliegt. Es merkt sich erfolgreiche Lieferungen. |
| Docker Compose | Eine Datei startet die verbundenen Programme mit ihren Einstellungen. |
| PostgreSQL | Die Datenbank läuft als eigener Dienst. Oberfläche und Ordnerwächter verwenden dieselben Tabellen. |
| Sperre | Pro Datenbank darf eine Verarbeitung gleichzeitig schreiben. Zwei gestartete Importe analysieren nicht parallel dieselben Kommentare. |
