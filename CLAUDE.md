# Campaign Comment Insights — Claude Code project instructions

## Ziel und Ausgangslage
Arbeite mit dem bestehenden Projekt V2.10 für die WEFRA LIFE Junior-Software-Developer-Testaufgabe weiter. Kein Neubau. Erhalte die Git-Historie, die bereits implementierten Funktionen und die klare Trennung von Demo- und Originaldaten. Die Aufgabe hat Vorrang vor unnötigen Zusatzfunktionen. Kommuniziere mit dem Nutzer auf Deutsch; Projektcode und die vorhandene Dokumentationssprache beibehalten.

## Einstieg
- Lies `README.md`, `VALIDATION.md`, `AI_LOG.md`, `CLAUDE_CODE_UEBERGABE.md`, `PRODUKTENTSCHEIDUNGEN.md`, `CODE_VERSTEHEN_DE.md`, `submission_status.json` und `.github/workflows/checks.yml`.
- Prüfe `git status --short`, `git log --oneline -10`, `git fsck --full`.
- V2.10 dokumentiert 84 bestandene Python-Tests; wiederhole diese selbst, bevor du den Status als aktuell bestätigst. Browser, Docker und Originaldaten waren bei Übergabe nicht vollständig validiert.
- Prüfe, ob die originale Aufgabenbeschreibung und beide WEFRA-Datenlieferungen vorliegen; fehlende Unterlagen nicht erfinden.

## Verbindlicher Arbeitsauftrag
1. Führe eine echte Code- und Anforderungsprüfung durch. Priorisiere P0/P1-Fehler, Datenintegrität, korrekte Nebenwirkungskennzeichnung, sichere Wiederholung, Export und Abgabereife. Lege für reproduzierte Fehler Regressionstests an und korrigiere sie in kleinen nachvollziehbaren Commits. Keine Tests abschwächen, um grüne Ergebnisse zu erzwingen.
2. Prüfe CSV-Schema, Unicode, Duplikate, veraltete/änderte Datensätze, Fremdschlüssel, Transaktionen, parallele Läufe, Ausfälle, Wiederaufnahme, Modell-/Prompt-Fingerabdrücke, openFDA-Cache, LLM-Timeouts, ungültige Antworten, Prompt-Injection und nicht erkannte mögliche Nebenwirkungen. Unsichere Fälle konservativ zur menschlichen Prüfung weiterleiten. Keine absolute Erkennungsgarantie behaupten.
3. Prüfe Frontend auf Desktop und Mobilgeräten mit echtem Browser: Navigation, Filter, Charts, Fallprüfung, Statuswechsel, Fehlerzustände, Tastaturbedienung und Barrierefreiheit. Stelle sicher, dass alle Bedienelemente reale Backend-Funktionen nutzen oder als reine Anzeige erkennbar sind.
4. Führe die Tests und Docker-Compose-Prüfungen gemäß CI aus. Prüfe Backup/Restore, PostgreSQL-Bonus, Wiederholungsnachweis und Skalierung. Bei blockierten Voraussetzungen die genaue Ursache, nicht einen erfundenen PASS, dokumentieren.
5. Prüfe alle Pflicht- und Bonusanforderungen einzeln gegen das Originalbriefing. Belege Erfüllung durch Dateien, Testbefehle und Ergebnisse. Keine unnötige Domain, Cloud-Infrastruktur oder kostenpflichtigen Dienste einführen; bei Bedarf erst begründen und freigeben lassen.
6. Aktualisiere README, VALIDATION und AI_LOG mit tatsächlichen Änderungen, Befehlen, Ergebnissen und offenen Risiken. Erhalte die bisherige Historie.

## Prüfbefehle
```sh
python3 -m unittest discover -s tests -v
python3 check_deliveries.py examples
python3 verify_submission.py --demo
python3 scripts/check_scale.py
python3 start_demo.py --prepare-only
```
Browser: in einem zweiten Terminal `python3 app.py --output output/demo --inbox examples` starten und `python3 scripts/browser_check.py http://127.0.0.1:8000` ausführen. Playwright und Chromium sind Voraussetzungen. Docker: die Befehle in `.github/workflows/checks.yml` in einer isolierten Testumgebung ausführen; keine fremden Datenbankvolumes löschen.

## Abgabe-Gate
Die Originaldaten müssen tatsächlich vorliegen. Verwende nie Beispieldaten als Originalergebnis. Nutze dieselbe lokale Modellkonfiguration für beide Lieferungen und die Wiederholungsprüfung. Originaldaten nur nach den bestehenden Projektanweisungen verarbeiten:
```sh
python3 check_deliveries.py data
python3 watch.py data --once --prove-replay --output output/original --fda live
python3 verify_submission.py --output output/original --export output/classified_comments.csv
```
Nur bei Exitcode 0 und Status `ready` ist der aktuelle Originalexport zur Prüfung bereit. Prüfe zusätzlich die exakt geforderten fünf CSV-Spalten und die menschliche Prüfliste. Ein GitHub-Repository mit Zugriff für die vorgesehenen Prüfer und vollständiger Historie vorbereiten. Keine Veröffentlichung, E-Mail, externen Datenübertragungen oder kostenpflichtigen Aktionen ohne ausdrückliche Freigabe. Rechnerische Frist laut vorhandener Übergabe: 7. Dezember 2026, 08:55 Uhr.

## Abschluss jedes Arbeitsblocks
Berichte konkret: reproduzierte Fehler, behobene Ursachen, geänderte Dateien, Commit-IDs, ausgeführte Tests und deren tatsächliche Ergebnisse, verbleibende Blocker. Wiederhole die Prüfung nach jeder Änderung bis keine reproduzierbaren relevanten Fehler mehr offen sind oder eine externe Voraussetzung fehlt. Keine Behauptung absoluter Fehlerfreiheit. Der Nutzer soll das Projekt und die technischen Entscheidungen im Bewerbungsgespräch selbst erklären können.
