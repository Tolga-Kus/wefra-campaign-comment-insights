# WEFRA LIFE – V2.10 Übergabe an Claude Code

Arbeite im entpackten Git-Projekt weiter; erhalte die vorhandene Historie. Lies README.md, VALIDATION.md, AI_LOG.md und submission_status.json. Die 84 Python-Tests bestanden in der lokalen Prüfungsumgebung. Die Originaldaten sind nicht im Projekt enthalten; verwende Beispieldaten niemals als Abgabe.

1. Führe `python3 -m unittest discover -s tests -v` und `python3 verify_submission.py --demo` aus.
2. Führe `python3 start_demo.py --prepare-only` aus, starte `python3 app.py --output output/demo --inbox examples` und prüfe mit `python3 scripts/browser_check.py http://127.0.0.1:8000` (Playwright/Chromium erforderlich).
3. Prüfe Docker Compose mit `docker compose up --build -d --wait`, `python3 scripts/compose_smoke.py` und den weiteren Schritten in `.github/workflows/checks.yml`. Die lokale Umgebung konnte diese beiden Prüfbereiche nicht vollständig ausführen.
4. Sobald die Originale eintreffen: `python3 check_deliveries.py data`; dann `python3 watch.py data --once --prove-replay --output output/original --fda live` mit demselben lokalen Modell; schließlich `python3 verify_submission.py --output output/original --export output/classified_comments.csv`. Nur Status `ready` und Exitcode 0 erlauben die aktuelle Abgabe. Vorhandene alte Exporte werden nicht gelöscht.
5. Dokumentiere konkrete Datenfehler, prüfe die menschliche Prüfliste, vergleiche optionale Referenzlabels, und zeige die Abgabe vor GitHub-Freigabe oder Mailversand.

Einladung: 30. November 2026, 08:55 Uhr. Rechnerische Siebentagesfrist: 7. Dezember 2026, 08:55 Uhr.
