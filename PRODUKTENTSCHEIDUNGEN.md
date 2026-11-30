# Produktentscheidungen für den WEFRA-Piloten

Stand der Recherche ist der 30. November 2026. Die Anwendung zielt auf die wiederkehrenden CSV-Exporte einer Kampagne. Sie verbindet Auswertung, menschliche Prüfung und eine nachvollziehbare Übergabe. Die folgenden Vergleiche beruhen auf öffentlich beschriebenen Funktionen. Es wurde keine vergleichende Genauigkeits- oder Kostenmessung mit den Anbietern durchgeführt.

| Referenz | Öffentlich beschriebene Funktion | Entscheidung für dieses Projekt |
| --- | --- | --- |
| IQVIA Vigilance Detect | Analysiert mehrere Quellen auf mögliche Sicherheitsereignisse und leitet Treffer zur Fachprüfung weiter. | Konzentriere den Piloten auf vorhandene Kampagnen-Exporte. Zeige den Originaltext, die Zuordnung und den Grund für die Markierung in einem prüfbaren Fall. |
| Veeva Safety | Verwaltet globale Einzelfallmeldungen und nachgelagerte regulatorische Prozesse. | Halte Vorprüfung und fachliche Entscheidung erkennbar getrennt. Exportiere die Entscheidung mit ihrer Version für eine spätere Anbindung. |
| Sprinklr Insights | Beobachtet mehrere Kanäle und wertet Stimmung und Trends aus. | Nutze die vorhandene Kampagnenstruktur und stelle aggregierte Daten für ein BI-Werkzeug bereit. |
| Langfuse und Label Studio | Ermöglichen über Annahmen und Referenzdaten überprüfbare Modellvergleiche sowie Korrekturen durch Menschen. | Halte Modellhistorie und menschliche Entscheidung getrennt. Vergleiche Konfigurationen mit denselben Labels. Zeige fehlende Vergleiche und übersehene Fälle. |

Die glaubwürdige Stärke für WEFRA ist der kurze Weg vom wiederkehrenden Export zur nachprüfbaren Antwort. Das Team kann denselben Import erneut ausführen, einen konkreten Fall öffnen und nachvollziehen, welche Daten und Entscheidungen sich geändert haben.

| Aufgabe im Arbeitsalltag | Einstieg | Nutzen für das Team |
| --- | --- | --- |
| Die nächste Lieferung kommt an | **Lieferungen** zeigt, was vorliegt, was fehlt und wann der Wächter zuletzt geprüft hat. | Fehler fallen auf, bevor jemand einen langen Modelllauf erwartet. |
| Eine Fachperson muss Hinweise sichten | **Prüfliste** zeigt Text, Produkt, Kampagne, Grund und frühere Entscheidungen. | Die Fachperson kann eine Entscheidung festhalten und einen geänderten Kommentar erneut prüfen. |
| WEFRA will Kampagnen auswerten | **Übersicht** zeigt Stimmung und markierte Kommentare. Die Ergebnis-CSV und Kampagnen-CSV lassen sich weiterverwenden. | Ein Team kann Kampagnen vergleichen und die aggregierten Zahlen in sein Reporting übernehmen. |
| Eine Stichprobe liegt vor | **Modellvergleich** zeigt, welche Referenzfälle zum letzten Lauf vergleichbar waren und ob Signale übersehen wurden. | Das Team kann über Änderungen am Modell oder an den Regeln anhand konkreter Fehler entscheiden. |
| Ein anderer Entwickler übernimmt | Die README beschreibt SQLite und Docker Compose. **Code verstehen** zeigt die zugehörigen Funktionen. | Der Ablauf lässt sich lokal reproduzieren und im Gespräch nachvollziehen. |

Ein Pilot sollte diese Werte mit repräsentativen Originaldaten messen:

- Zeit von der vollständigen Lieferung bis zur verfügbaren Prüfliste
- Zahl der analysierten, wiederverwendeten und aufgeschobenen Kommentare
- Anteil vergleichbarer Referenzlabels, übersehene Sicherheitshinweise und Fehlalarme
- Zeit für die menschliche Prüfung und Zahl der später erneut geöffneten Fälle

Im synthetischen Beispiel wurden beim zweiten Import 18 von 22 Ergebnissen wiederverwendet. Bei der exakten Wiederholung waren es 22 von 22. Für ein Kostenmodell ist die Anzahl vermiedener Modellaufrufe multipliziert mit den tatsächlich gemessenen Kosten pro erfolgreicher Analyse ein Ausgangspunkt. Beobachtete Daten aus dem Pilotlauf müssen Annahmen zu Nutzungsvolumen, Personaleinsatz und Anbieterpreisen ersetzen.

Offen für einen gemeinsamen Pilot sind repräsentative Labels, Zugriffskonzept, Aufbewahrung und die Übergabe an die fachlich zuständigen Personen. openFDA erklärt, dass spontane Meldungen keine Raten oder eine Verursachung belegen. Die Inhalte der regulierten Abläufe müssen die zuständigen Fachpersonen festlegen.

## Quellen

- [IQVIA Vigilance Detect](https://www.iqvia.com/solutions/safety-regulatory-compliance/safety-and-pharmacovigilance/iqvia-vigilance-platform/iqvia-vigilance-detect)
- [Veeva Safety](https://www.veeva.com/eu/products/veeva-safety/)
- [Sprinklr Social Media Monitoring](https://www.sprinklr.com/products/consumer-intelligence/social-media-monitoring-tool/)
- [Langfuse Annotation Queues](https://langfuse.com/docs/evaluation/evaluation-methods/annotation-queues)
- [Langfuse Experiments](https://langfuse.com/docs/evaluation/experiments/experiments-via-ui)
- [Label Studio Predictions](https://labelstud.io/guide/predictions.html)
- [openFDA Drug Adverse Event Overview](https://open.fda.gov/apis/drug/event/)
