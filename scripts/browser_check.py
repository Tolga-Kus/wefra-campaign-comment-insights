"""Browser verification for desktop, mobile, code explanations and human review."""
import argparse
import csv
import re
import io
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT=Path(__file__).resolve().parents[1]

def check_layout(page,width):
    """Exercise controls and verify the page fits its viewport."""
    expect(page.locator("#metrics .number").first).to_have_text("22")
    expect(page.locator("#screen-title")).to_have_text("Übersicht")
    expect(page.locator("#review")).to_be_hidden()
    expect(page.get_by_role("button", name="Nächsten Fall prüfen")).to_be_visible()
    page.get_by_role("button", name="Nächsten Fall prüfen").click()
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    activity = page.locator("#last-activity")
    expect(activity).to_contain_text("Lieferung 2 im Vergleich")
    expect(activity).to_contain_text("18")
    activity.get_by_role("link", name="Änderungen ansehen").click()
    expect(page.locator("#screen-title")).to_have_text("Lieferungen")
    expect(page.get_by_role("heading", name="Änderungen in Lieferung 2")).to_be_focused()
    page.go_back()
    expect(page.locator("#screen-title")).to_have_text("Übersicht")
    page.locator("#filter-panel summary").click()
    page.select_option("#product","prod01")
    assert int(page.locator("#metrics .number").first.inner_text())<22
    page.click("#reset")
    page.fill("#search","Herzrasen")
    expect(page.locator("#metrics .number").first).to_have_text("1")
    page.get_by_role("link", name="Prüfliste öffnen").click()
    expect(page.locator("#screen-title")).to_have_text("Prüfliste")
    page.select_option("#review-filter","all")
    expect(page.locator("#review-rows .case-row")).to_have_count(1)
    expect(page.get_by_role("button", name="Fall prüfen c001")).to_be_visible()
    expect(page.locator("#overview")).to_be_hidden()
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth"),width
    page.go_back()
    expect(page.locator("#screen-title")).to_have_text("Übersicht")
    page.click("#reset")
    expect(page.locator("#metrics .number").first).to_have_text("22")
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth"),width

def check_tour(page):
    """The guided tour walks all steps, lights the radar, closes and leaves the overview usable."""
    page.get_by_role("link",name="Übersicht",exact=True).click()
    page.locator("#hero-tour").click()
    card = page.get_by_role("dialog",name="Worum geht es?")
    expect(card).to_be_visible()
    expect(page.locator("#tour-step")).to_have_text("Schritt 1 von 7")
    page.locator("#tour-next").click()
    expect(page.locator("#tour-title")).to_have_text("Das Radar")
    expect(page.locator("#tour-hole")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#tour-card")).to_be_hidden()
    page.locator("#tour-start").click()
    for _ in range(7):
        page.locator("#tour-next").click()
    expect(page.locator("#tour-card")).to_be_hidden()
    expect(page.locator("#tour-hole")).to_be_hidden()


def check_code(page):
    """Open a contextual explanation, jump to real code and inspect a line."""
    page.get_by_role("link", name="Lieferungen", exact=True).click()
    expect(page.locator("#filters")).to_be_hidden()
    page.get_by_role("button",name="Laufhistorie erklären").click()
    page.get_by_role("heading",name="Was zeigt der Laufverlauf?").wait_for()
    page.get_by_role("button",name="Zugehörigen Code zeigen").click()
    page.get_by_role("heading",name="Code verstehen",exact=True).wait_for()
    assert page.locator("#code-info").get_by_text("traced_step",exact=True).is_visible()
    line=page.locator("#code-lines .code-line button").first
    line.click()
    assert "Zeile" in page.locator("#line-detail").inner_text()
    page.get_by_role("searchbox",name="Datei oder Funktion finden").fill("record_review")
    assert page.locator("#code-info").get_by_text("record_review",exact=True).is_visible()
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).not_to_be_visible()
    page.get_by_role("button", name="CSV-Vorprüfung erklären").click()
    page.get_by_role("heading", name="Wie prüfe ich die CSV-Lieferungen vor dem Import?").wait_for()
    page.get_by_role("button", name="Zugehörigen Code zeigen").click()
    expect(page.locator("#code-info").get_by_text("check_deliveries", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).not_to_be_visible()

def check_review(page):
    """Save a version-bound decision, reload and find it in the CSV export."""
    page.locator('#screen-nav a[href="#review"]').click()
    expect(page.locator("#review-progress")).to_contain_text("Fällen entschieden")
    expect(page.locator("#review-progress [role=progressbar]")).to_be_visible()
    page.get_by_role("button",name="Nächsten offenen Fall prüfen").click()
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    page.select_option("#review-filter","all")
    page.select_option("#review-reason","flag")
    page.get_by_role("button",name="Fall prüfen c001").click()
    assert "Herzrasen" in page.locator("#drawer-body blockquote").first.inner_text()
    if page.locator("#drawer-body .case-more").get_attribute("open") is None:
        page.get_by_text("Mehr Details",exact=False).click()
    page.get_by_text("Verlauf · 2 Analysen",exact=False).click()
    assert page.locator("#drawer-body").get_by_text("Version 1",exact=True).is_visible()
    # A flagged comment must be suggested for escalation, never for "no further step".
    expect(page.locator("#suggestion")).to_contain_text("An die Arzneimittelsicherheit weitergeben")
    expect(page.get_by_label("Begründung",exact=True)).to_have_value(re.compile("Herzrasen"))
    page.get_by_label("Name oder Kürzel").fill("")
    page.get_by_role("button",name="Vorschlag freigeben").click()
    expect(page.locator("#drawer-body .status-message")).to_contain_text("Kürzel")
    page.get_by_label("Name oder Kürzel").fill("TK Test")
    page.get_by_role("button",name="Vorschlag freigeben").click()
    page.get_by_text("Entscheidung gespeichert.",exact=False).wait_for()
    page.get_by_role("button",name="Nächsten offenen Fall öffnen").click()
    expect(page.get_by_role("dialog")).not_to_contain_text("Kommentar c001")
    expect(page.get_by_label("Name oder Kürzel")).to_have_value("TK Test")
    page.get_by_role("button",name="Schließen",exact=False).click()
    page.reload()
    page.select_option("#review-filter","closed")
    page.get_by_role("button",name="Fall prüfen c001").wait_for()
    with page.expect_download() as event:
        page.get_by_role("button",name="Prüfverlauf als CSV").click()
    download=event.value
    rows=list(csv.DictReader(io.StringIO(Path(download.path()).read_text(encoding="utf-8"))))
    assert any(row["comment_id"]=="c001" and row["decision"]=="escalate" for row in rows)
    page.get_by_role("link",name="Übersicht",exact=True).click()
    with page.expect_download() as event:
        page.get_by_role("button",name="Kampagnen als CSV").click()
    rollup=list(csv.DictReader(io.StringIO(Path(event.value.path()).read_text(encoding="utf-8"))))
    assert sum(int(row["comments"]) for row in rollup)==22

def check_workflow(page, live, archive=None):
    """Follow the actual connection to preflight and the automatic reference result."""
    page.get_by_role("link",name="Lieferungen",exact=True).click()
    expect(page.get_by_role("heading",name="Ordnerwächter")).to_be_visible()
    if archive:
        expect(page.locator("#archive-board")).to_contain_text(archive)
        expect(page.locator("#delivery-board")).to_contain_text("Quelle "+archive)
    if live:
        expect(page.locator("#delivery-board")).to_contain_text("delivery_2", timeout=15000)
        page.get_by_role("button",name="Lieferungen vorprüfen").click()
        expect(page.locator("#preflight-result")).to_contain_text("Beide Lieferungen sind einlesbar.")
        expect(page.locator("#preflight-result")).to_contain_text("20 gültige Labels")
        if archive:
            expect(page.locator("#preflight-result")).to_contain_text("ZIP-Eingänge")
    else:
        expect(page.get_by_role("button",name="Lieferungen vorprüfen")).to_be_hidden()
    page.get_by_role("link",name="Modellvergleich",exact=True).click()
    expect(page.get_by_role("heading",name="Referenzstichprobe")).to_be_visible()
    expect(page.locator("#evaluation-data")).to_contain_text("19 / 20", timeout=15000)
    if live:
        expect(page.locator("#evaluation-data")).to_contain_text("Vergleich zum letzten Lauf")


def check_backups(page, live, width):
    """Use the real local backup actions and inspect recovery data on small screens."""
    page.get_by_role("link", name="Sicherungen", exact=True).click()
    expect(page.get_by_role("heading", name="Wiederherstellungspunkte")).to_be_visible()
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth"), width
    if live:
        verify = page.get_by_role("button",name="Sicherung prüfen",exact=True).first
        expect(verify).to_be_visible(timeout=22000)
        if width == 390:
            verify.click()
            expect(page.locator("#backup-message")).to_contain_text("Sicherung geprüft.")
            page.get_by_role("button",name="Sicherung erstellen",exact=True).click()
            expect(page.locator("#backup-message")).to_contain_text("Sicherung erstellt und geprüft.")
    else:
        expect(page.get_by_role("button",name="Sicherung erstellen",exact=True)).to_be_hidden()
    page.get_by_role("button",name="Sicherungen erklären",exact=True).click()
    expect(page.get_by_role("heading",name="Was wird gesichert?")).to_be_visible()
    page.get_by_role("button",name="Zugehörigen Code zeigen",exact=True).click()
    expect(page.locator("#code-info")).to_contain_text("create_backup")
    page.keyboard.press("Escape")

def check_submission_and_changes(page, width):
    """Tie the hand-in result and the changed cases to the rendered data."""
    page.get_by_role("link", name="Abgabecheck", exact=True).click()
    expect(page.locator("#submission-data")).to_contain_text("Vorschau mit Beispieldaten")
    expect(page.locator("#submission-data")).to_contain_text("22 Kommentare in fünf Spalten geprüft")
    expect(page.locator("#submission-data")).to_contain_text("Abschließender Lauf mit WEFRA-Daten steht aus")
    expect(page.get_by_role("heading", name="GitHub-Abgabe")).to_be_visible()
    page.get_by_role("button", name="Abgabecheck erklären").click()
    page.get_by_role("button", name="Zugehörigen Code zeigen").click()
    expect(page.locator("#code-info")).to_contain_text("submission_check")
    page.keyboard.press("Escape")
    page.get_by_role("link", name="Zu den Lieferungen").click()
    changes = page.locator("#delivery-changes")
    expect(changes).to_contain_text("18 frühere Ergebnisse wiederverwendet")
    expect(changes).to_contain_text("1 × Text geändert")
    if width == 390:
        changes.get_by_text("Betroffene Kommentare ansehen").click()
        changes.locator(".delivery-row").filter(has_text="c001").get_by_role("button", name="Fall öffnen").click()
        expect(page.get_by_role("heading", name="Kommentar c001")).to_be_visible()
        compare = page.locator(".case-comparison")
        expect(compare).to_have_attribute("open", "")
        expect(compare.locator(".comparison-before")).to_contain_text("Einschlafen")
        expect(compare.locator(".comparison-after mark")).to_contain_text("Herzrasen")
        page.keyboard.press("Escape")
        with page.expect_download() as download:
            page.get_by_role("button", name="Änderungen als CSV").click()
        rows = list(csv.DictReader(io.StringIO(Path(download.value.path()).read_text(encoding="utf-8"))))
        assert len(rows) == 4 and any(row["comment_id"] == "c001" and row["change_reason"] == "edited" for row in rows)
    page.get_by_role("link", name="Modellvergleich", exact=True).click()
    expect(page.get_by_role("heading", name="Treffer nach Feld")).to_be_visible()
    expect(page.get_by_role("heading", name="Treffer nach Sprache")).to_be_visible()
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth"),width


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report",nargs="?",default=str(ROOT/"output/demo/report.html"))
    parser.add_argument("--screenshot",type=Path)
    parser.add_argument("--browser",default=os.getenv("CAMPAIGN_CHROMIUM"),
                        help="Optional Chromium executable. Default: Playwright Chromium.")
    parser.add_argument("--expect-archive", help="Assert that this source ZIP appears in the delivery workflow.")
    args=parser.parse_args()
    live = args.report.startswith("http://")
    address = args.report if live else Path(args.report).resolve().as_uri()
    results=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,executable_path=args.browser)
        for width,height in [(1440,1000),(390,844),(320,700)]:
            page=browser.new_page(viewport={"width":width,"height":height},accept_downloads=True)
            errors=[]
            page.on("pageerror",lambda exc:errors.append(str(exc)))
            # V2.12: a CSP-blocked background image only showed up as a console error, so fail on those too.
            page.on("console",lambda msg:msg.type=="error" and errors.append("console: "+msg.text))
            page.goto(address)
            check_layout(page,width)
            if args.screenshot and width==1440:
                page.screenshot(path=str(args.screenshot))
            check_tour(page)
            check_code(page)
            check_workflow(page,live,args.expect_archive)
            if width==390:
                check_review(page)
            check_backups(page,live,width)
            check_submission_and_changes(page,width)
            assert not errors,errors
            results.append({"width":width,"navigation":"passed","tour":"passed","filters":"passed","explanations":"passed",
                            "workflow":"checked_live" if live else "checked_static","backups":"passed",
                            "submission_and_changes":"passed",
                            "saved_review":"passed" if width==390 else "not exercised",
                            "page_errors":errors})
            page.close()
        browser.close()
    print(json.dumps(results))

if __name__=="__main__":
    main()
