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

In web/report.html steht pageSize=50. Ändere den Wert testweise auf 10, führe main.py erneut aus und lade die Seite neu. Jetzt zeigt eine Tabellenseite höchstens zehn Kommentare. Die Datenbank und die Klassifikation ändern sich dadurch nicht.

## Fragen, auf die du vorbereitet sein solltest

1. Was ist bei dir der Unterschied zwischen Demo-Modus und echter KI-Auswertung?
2. Warum verlierst du Kommentare mit einem fehlenden Post nicht?
3. Warum verursacht dieselbe Lieferung nicht wieder alle KI-Kosten?
4. Was passiert, wenn das Modell 'false' als Text statt als echtes JSON-Boolean liefert?
5. Warum sind openFDA-Meldezahlen keine Nebenwirkungsraten?
6. Welche Annahmen sind noch offen, weil die Originaldateien fehlen?
7. Welche Teile entstanden mit KI, und welche Fehler haben wir bei der Prüfung korrigiert?

Eine ehrliche Antwort auf eine unbekannte Detailfrage lautet beispielsweise: „Die Stelle würde ich mir im Code kurz ansehen und mit einem kleinen Test prüfen.“ Das ist besser als eine erfundene Erklärung.
