#!/usr/bin/env python3
"""File one weekly dvar Torah: a Word essay, a recording, or both.

The essay text and its title are taken from the Word file you supply.
This script does not write a dvar.

Local page (Git Bash, from the repo root):

  python scripts/publish_weekly.py --serve

Then open http://127.0.0.1:8766/

Command line, preview first:

  python scripts/publish_weekly.py --docx essay.docx --audio recording.m4a
  python scripts/publish_weekly.py --docx essay.docx --audio recording.m4a --apply

Or drop one .docx, one audio file, and an optional .pdf into inbox/weekly/:

  python scripts/publish_weekly.py --inbox
  python scripts/publish_weekly.py --inbox --apply

Requires python-docx (already used by scripts/import_docx.py).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import traceback
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

INBOX = ROOT / "inbox" / "weekly"
CATALOG_PATH = ROOT / "data" / "catalog.json"
CALENDAR_PATH = ROOT / "data" / "parsha-calendar.json"
ARTICLES_DIR = ROOT / "content" / "articles"
AUDIO_DIR = ROOT / "assets" / "audio" / "parsha"
PDF_DIR = ROOT / "assets" / "parsha"

AUDIO_EXT = {".m4a", ".mp3", ".aac", ".wav", ".mp4"}
MAX_BYTES = 120 * 1024 * 1024
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TITLE_PREFIXES = (
    "dvar-torah-on-",
    "d-var-torah-on-",
    "dvar-torah-",
    "parshas-",
    "parshat-",
    "parashat-",
)

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Weekly dvar · Diburim</title>
  <style>
    :root { color-scheme: light; }
    * { box-sizing: border-box; }
    body { margin: 0; background: #f3eee4; color: #252522; font: 18px/1.45 Georgia, "Iowan Old Style", serif; }
    main { max-width: 40rem; margin: 0 auto; padding: 2.5rem 1.25rem 4rem; }
    h1 { font-size: 2rem; font-weight: 560; letter-spacing: -0.02em; color: #17243b; margin: 0 0 .5rem; }
    p { margin: 0 0 1rem; }
    .lede { font-size: 1.05rem; }
    label { display: block; font-size: .95rem; margin: 1.1rem 0 .35rem; color: #17243b; }
    select, input[type="text"], input[type="file"] { width: 100%; font: inherit; }
    select, input[type="text"] { padding: .55rem .7rem; border: 1px solid #c8bfae; background: #fffdf8; color: inherit; }
    input[type="file"] { font-size: .95rem; }
    .row { display: flex; gap: .75rem; flex-wrap: wrap; margin-top: 1.25rem; }
    button { font: inherit; cursor: pointer; border: 1px solid #17243b; background: #17243b; color: #f3eee4; padding: .55rem 1rem; }
    button.secondary { background: transparent; color: #17243b; }
    button:disabled { opacity: .55; cursor: wait; }
    .note, .result { background: #fffdf8; border: 1px solid #e0d6c6; padding: .9rem 1rem; margin-top: 1.25rem; }
    .result.error { border-color: #8c3a32; }
    .result.ok { border-color: #2f5d50; }
    .muted { color: #5c584f; }
    ul { margin: .4rem 0 0; padding-left: 1.2rem; }
    .check { display: flex; gap: .6rem; align-items: flex-start; margin-top: .8rem; }
    .check input { margin-top: .35rem; }
    code { font-family: ui-monospace, Consolas, monospace; font-size: .86em; }
  </style>
</head>
<body>
  <main>
    <h1>Weekly dvar</h1>
    <p class="lede">Add this Shabbat’s Word essay, the recording, or both. The words on the site are the words in the file. Nothing is saved until you publish.</p>
    <p id="coming" class="muted"></p>
    <form id="form">
      <label for="date">Shabbat</label>
      <select id="date" name="date" required></select>
      <p id="parsha-line" class="muted"></p>
      <div id="parsha-slot"></div>
      <label for="docx">Word essay (.docx)</label>
      <input id="docx" name="docx" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document">
      <label for="audio">Recording (.m4a, .mp3, .wav)</label>
      <input id="audio" name="audio" type="file" accept="audio/*,.m4a,.mp3,.wav,.aac,.mp4">
      <label for="pdf">Print PDF, if you already exported one</label>
      <input id="pdf" name="pdf" type="file" accept="application/pdf,.pdf">
      <label for="title">Title</label>
      <input id="title" name="title" type="text" maxlength="180" autocomplete="off">
      <p class="muted">Leave this blank on the first check. A Word file fills it from the document. For a recording alone, type the title you want in the library.</p>
      <div id="extra"></div>
      <div class="row">
        <button type="button" id="check" class="secondary">Check</button>
        <button type="submit" id="publish">Publish</button>
      </div>
    </form>
    <div id="result" class="result" hidden></div>
  </main>
  <script>
    var shabbats = [];
    var comingDate = "";
    var dateEl = document.getElementById("date");
    var titleEl = document.getElementById("title");
    var extraEl = document.getElementById("extra");
    var resultEl = document.getElementById("result");
    var form = document.getElementById("form");

    function selectedRow() {
      for (var i = 0; i < shabbats.length; i++) {
        if (shabbats[i].date === dateEl.value) return shabbats[i];
      }
      return null;
    }

    function showParsha() {
      var row = selectedRow();
      var line = document.getElementById("parsha-line");
      var slot = document.getElementById("parsha-slot");
      if (!row) {
        line.textContent = "";
        slot.innerHTML = "";
        return;
      }
      var mark = row.coming ? "Coming Shabbat. " : "";
      line.textContent = mark + row.parshas.join(" · ") + " · " + row.dateDisplay;
      if (row.parshas.length > 1) {
        slot.innerHTML = '<label for="parsha">Parsha</label><select id="parsha" name="parsha">' +
          row.parshas.map(function (name) {
            return '<option value="' + escapeHtml(name) + '">' + escapeHtml(name) + "</option>";
          }).join("") + "</select>";
      } else {
        slot.innerHTML = "";
      }
    }

    function showResult(ok, html) {
      resultEl.hidden = false;
      resultEl.className = "result " + (ok ? "ok" : "error");
      resultEl.innerHTML = html;
    }

    function formData() {
      var data = new FormData(form);
      extraEl.querySelectorAll("input, select").forEach(function (el) {
        if (!el.name) return;
        if (el.type === "checkbox") {
          if (el.checked) data.set(el.name, el.value || "yes");
          else data.delete(el.name);
        } else {
          data.set(el.name, el.value);
        }
      });
      return data;
    }

    function escapeHtml(text) {
      return String(text).replace(/[&<>"']/g, function (ch) {
        return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch];
      });
    }

    function renderPlan(plan) {
      var bits = [];
      if (plan.title) bits.push("<p><strong>" + escapeHtml(plan.title) + "</strong></p>");
      if (plan.id) bits.push("<p>Library id <code>" + escapeHtml(plan.id) + "</code> · " + escapeHtml(plan.action || "") + "</p>");
      if (plan.words) bits.push("<p>" + escapeHtml(String(plan.words)) + " words in the Word file</p>");
      if (plan.issues && plan.issues.length) {
        bits.push("<ul>" + plan.issues.map(function (item) {
          return "<li>" + escapeHtml(item) + "</li>";
        }).join("") + "</ul>");
      }
      if (plan.wrote && plan.wrote.length) {
        bits.push("<p>Saved:</p><ul>" + plan.wrote.map(function (item) {
          return "<li><code>" + escapeHtml(item) + "</code></li>";
        }).join("") + "</ul><p>Commit and push when you want this on diburim.org.</p>");
      }
      extraEl.innerHTML = "";
      if (plan.needsMismatchConfirm) {
        extraEl.innerHTML += '<label class="check"><input type="checkbox" name="acceptMismatch" value="yes"> File this essay under the Shabbat selected above.</label>';
      }
      if (plan.matches && plan.matches.length > 1) {
        var options = plan.matches.map(function (item) {
          return '<option value="' + escapeHtml(item.id) + '">' + escapeHtml(item.title || item.id) + "</option>";
        }).join("");
        extraEl.innerHTML += '<label for="replaceId">Which piece should this replace?</label><select id="replaceId" name="replaceId">' + options + "</select>";
      }
      showResult(!plan.issues || !plan.issues.length, bits.join(""));
    }

    async function post(url) {
      var response = await fetch(url, { method: "POST", body: formData() });
      var plan = await response.json();
      if (!titleEl.value && plan.title) titleEl.value = plan.title;
      renderPlan(plan);
      return plan;
    }

    fetch("/api/shabbats").then(function (response) { return response.json(); }).then(function (data) {
      shabbats = data.shabbats || [];
      comingDate = data.coming ? data.coming.date : "";
      dateEl.innerHTML = shabbats.map(function (row) {
        var label = row.dateDisplay + " — " + row.parshas.join(" · ");
        if (row.coming) label += " (coming Shabbat)";
        return '<option value="' + row.date + '">' + escapeHtml(label) + "</option>";
      }).join("");
      if (comingDate) dateEl.value = comingDate;
      showParsha();
      var coming = document.getElementById("coming");
      if (data.coming) {
        coming.textContent = "The home page is waiting on " + data.coming.parshas.join(" · ") + " · " + data.coming.dateDisplay + ".";
      } else {
        coming.textContent = "The parsha calendar has no coming Shabbat. Run scripts/fetch_parsha_calendar.py.";
      }
    }).catch(function () {
      document.getElementById("coming").textContent = "Could not load the Shabbat list.";
    });

    dateEl.addEventListener("change", showParsha);
    document.getElementById("check").addEventListener("click", function () {
      post("/api/preview").catch(function () { showResult(false, "<p>Could not check those files.</p>"); });
    });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var button = document.getElementById("publish");
      button.disabled = true;
      post("/api/publish").catch(function () {
        showResult(false, "<p>Could not publish.</p>");
      }).then(function () { button.disabled = false; });
    });
  </script>
</body>
</html>
"""


def display_date(iso: str) -> str:
    dt = datetime.strptime(iso, "%Y-%m-%d")
    return dt.strftime("%B %d, %Y").replace(" 0", " ")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_readings() -> list[dict]:
    if not CALENDAR_PATH.is_file():
        return []
    readings = []
    for row in load_json(CALENDAR_PATH).get("readings", []):
        if row.get("date") and row.get("parshas"):
            readings.append({"date": row["date"], "parshas": list(row["parshas"])})
    readings.sort(key=lambda row: row["date"])
    return readings


def featured_reading(readings: list[dict], today: str) -> dict | None:
    for row in readings:
        if row["date"] >= today:
            return row
    return None


def reading_on(readings: list[dict], iso: str) -> dict | None:
    for row in readings:
        if row["date"] == iso:
            return row
    return None


def shabbat_choices(readings: list[dict], today: str) -> list[dict]:
    start = (date.fromisoformat(today) - timedelta(days=56)).isoformat()
    end = (date.fromisoformat(today) + timedelta(days=84)).isoformat()
    featured = featured_reading(readings, today)
    choices = []
    for row in readings:
        if not (start <= row["date"] <= end):
            continue
        choices.append(
            {
                "date": row["date"],
                "parshas": list(row["parshas"]),
                "dateDisplay": display_date(row["date"]),
                "coming": bool(featured and row["date"] == featured["date"]),
            }
        )
    return choices


def ascii_slug(text: str) -> str:
    import import_docx as imp

    slug = imp.slugify(text or "")
    if slug == "piece" and not re.search(r"[A-Za-z0-9]", text or ""):
        return ""
    return slug


def title_slug_for_id(title: str) -> str:
    slug = ascii_slug(title)
    changed = True
    while changed and slug:
        changed = False
        for prefix in TITLE_PREFIXES:
            if slug.startswith(prefix):
                slug = slug[len(prefix) :].strip("-")
                changed = True
    return slug


def proposed_new_id(title: str, parsha: str, shabbat: str, existing: set[str]) -> str:
    base = ascii_slug(parsha)
    rest = title_slug_for_id(title)
    if not rest or rest == base:
        pid = base or "dvar"
    elif base and rest.startswith(base + "-"):
        pid = rest
    elif base:
        pid = f"{base}-{rest}"
    else:
        pid = rest or "dvar"
    pid = pid[:80].strip("-")
    if not ID_RE.fullmatch(pid):
        raise ValueError("Could not build a library id from that title.")
    if pid not in existing:
        return pid
    year_id = f"{pid}-{shabbat[:4]}"[:80].strip("-")
    if year_id not in existing and ID_RE.fullmatch(year_id):
        return year_id
    dated = f"{pid}-{shabbat}"[:80].strip("-")
    if dated not in existing and ID_RE.fullmatch(dated):
        return dated
    raise ValueError(f"Could not choose a free id near {pid}.")


def choose_id(title: str, parsha: str, shabbat: str, pieces: list[dict], replace_id: str = "") -> dict:
    matches = [
        p
        for p in pieces
        if p.get("parsha") == parsha
        and p.get("date") == shabbat
        and p.get("kind") not in ("study-guide", "kuntres")
        and p.get("id")
    ]
    brief = [{"id": p["id"], "title": p.get("title") or p["id"]} for p in matches]
    if replace_id:
        if not any(p["id"] == replace_id for p in matches):
            return {"error": "Choose which existing piece this should replace.", "matches": brief}
        return {"id": replace_id, "action": "update", "matches": brief}
    if len(matches) == 1:
        return {"id": matches[0]["id"], "action": "update", "matches": brief}
    if len(matches) > 1:
        return {
            "error": "More than one piece is already dated for this Shabbat. Choose which one to replace.",
            "matches": brief,
        }
    try:
        pid = proposed_new_id(title, parsha, shabbat, {p["id"] for p in pieces if p.get("id")})
    except ValueError as exc:
        return {"error": str(exc), "matches": []}
    return {"id": pid, "action": "create", "matches": []}


def read_docx(path: Path) -> dict:
    import import_docx as imp

    plain, html_body, words = imp.extract_doc(path)
    if not any(line.strip() for line in plain):
        raise ValueError("The Word file has no text.")
    title, header = imp.pick_title(plain, path.name)
    html_body = imp.body_after_title(html_body, plain, title, header)
    return {
        "title": (title or "").strip(),
        "parsha": imp.detect_parsha(path.name, plain),
        "html": html_body,
        "words": words,
        "sourceFile": path.name,
    }


def sefer_for(parsha: str) -> str | None:
    import import_docx as imp

    return imp.SEFER_BY_PARSHA.get(parsha)


def scan_inbox() -> tuple[Path | None, Path | None, Path | None, list[str]]:
    INBOX.mkdir(parents=True, exist_ok=True)
    docx: list[Path] = []
    audio: list[Path] = []
    pdf: list[Path] = []
    other: list[Path] = []
    for path in sorted(INBOX.iterdir()):
        if not path.is_file() or path.name.startswith((".", "~$")):
            continue
        suffix = path.suffix.lower()
        if suffix == ".docx":
            docx.append(path)
        elif suffix in AUDIO_EXT:
            audio.append(path)
        elif suffix == ".pdf":
            pdf.append(path)
        else:
            other.append(path)
    issues: list[str] = []
    if len(docx) > 1:
        issues.append("Leave only one Word file in inbox/weekly.")
    if len(audio) > 1:
        issues.append("Leave only one recording in inbox/weekly.")
    if len(pdf) > 1:
        issues.append("Leave only one PDF in inbox/weekly.")
    if other:
        issues.append("Move other files out of inbox/weekly: " + ", ".join(p.name for p in other))
    if not docx and not audio and not pdf and not issues:
        issues.append("Put a Word file, a recording, or both in inbox/weekly.")
    return (
        docx[0] if len(docx) == 1 else None,
        audio[0] if len(audio) == 1 else None,
        pdf[0] if len(pdf) == 1 else None,
        issues,
    )


def build_plan(
    *,
    docx: Path | None,
    audio: Path | None,
    pdf: Path | None,
    shabbat: str,
    title: str,
    parsha: str,
    accept_mismatch: bool,
    replace_id: str,
    pieces: list[dict],
    readings: list[dict],
    today: str,
) -> dict:
    issues: list[str] = []
    row = reading_on(readings, shabbat) if shabbat else featured_reading(readings, today)
    if not shabbat and row:
        shabbat = row["date"]
    if not row:
        issues.append(
            "Choose a Shabbat from the parsha calendar. If the week is missing, run scripts/fetch_parsha_calendar.py."
        )
    if not docx and not audio and not pdf:
        issues.append("Add a Word file, a recording, or both.")
    if audio and audio.suffix.lower() not in AUDIO_EXT:
        issues.append("The recording needs to be .m4a, .mp3, .wav, .aac, or .mp4.")
    if pdf and pdf.suffix.lower() != ".pdf":
        issues.append("The print file needs to be a PDF.")

    extracted: dict | None = None
    if docx:
        try:
            extracted = read_docx(docx)
        except Exception as exc:
            issues.append(f"Could not read the Word file: {exc}")

    typed = title.strip()
    extracted_title = (extracted or {}).get("title") or ""
    if typed:
        final_title = typed
    elif extracted_title and len(extracted_title) <= 180:
        final_title = extracted_title
    else:
        final_title = ""
        if len(extracted_title) > 180:
            issues.append("Type a title. The opening line of the Word file is too long to use as one.")
    if typed and len(typed) > 180:
        issues.append("Use a title of 180 characters or fewer.")
    if (
        not final_title
        and (docx or audio or pdf)
        and not any(item.startswith("Type a title") or item.startswith("Could not read") for item in issues)
    ):
        if audio and not docx:
            issues.append("Enter a title. A recording alone does not supply one.")
        else:
            issues.append("Enter a title.")

    choices = list(row["parshas"]) if row else []
    detected = (extracted or {}).get("parsha")
    chosen_parsha = parsha.strip()
    if not chosen_parsha and len(choices) == 1:
        chosen_parsha = choices[0]
    elif not chosen_parsha and detected in choices:
        chosen_parsha = detected
    if row and chosen_parsha and chosen_parsha not in choices:
        issues.append("Choose a parsha read on that Shabbat.")
        chosen_parsha = ""
    if row and not chosen_parsha and not any(item.startswith("Choose a parsha") for item in issues):
        issues.append("Choose the parsha for this Shabbat.")

    needs_mismatch = bool(detected and chosen_parsha and detected != chosen_parsha)
    if needs_mismatch and not accept_mismatch:
        issues.append(
            f"The Word file looks like {detected}, and this Shabbat is {', '.join(choices)}. "
            "Confirm that it should be filed on this Shabbat."
        )

    chosen: dict = {"matches": []}
    ready_for_id = bool(final_title and chosen_parsha and row) and not any(
        item.startswith("Could not read") or item.startswith("The recording") or item.startswith("The print")
        for item in issues
    )
    if ready_for_id and len(final_title) <= 180:
        chosen = choose_id(final_title, chosen_parsha, row["date"], pieces, replace_id)
        if chosen.get("error"):
            issues.append(chosen["error"])

    return {
        "ok": not issues and bool(chosen.get("id")),
        "issues": issues,
        "title": final_title,
        "titleFromDocument": bool(not typed and final_title and extracted_title == final_title),
        "detectedParsha": detected,
        "parsha": chosen_parsha,
        "parshaChoices": choices,
        "date": row["date"] if row else shabbat,
        "dateDisplay": display_date(row["date"]) if row else "",
        "id": chosen.get("id"),
        "action": chosen.get("action"),
        "matches": chosen.get("matches") or [],
        "needsMismatchConfirm": needs_mismatch,
        "words": (extracted or {}).get("words"),
        "html": (extracted or {}).get("html"),
        "sourceFile": (extracted or {}).get("sourceFile") or (docx.name if docx else None),
        "audioName": audio.name if audio else None,
        "pdfName": pdf.name if pdf else None,
    }


def catalog_entry(plan: dict) -> dict:
    entry = {
        "id": plan["id"],
        "title": plan["title"],
        "kind": "parsha",
        "series": "Weekly Torah",
        "parsha": plan["parsha"],
        "categories": ["torah"],
        "date": plan["date"],
        "dateDisplay": plan["dateDisplay"],
    }
    sefer = sefer_for(plan["parsha"])
    if sefer:
        entry["sefer"] = sefer
    return entry


def sidecar_from(entry: dict) -> dict:
    data = {key: value for key, value in entry.items() if key != "id"}
    return data


def merge_article(existing: dict | None, plan: dict, audio_rel: str | None, pdf_rel: str | None) -> dict:
    article = dict(existing or {})
    if plan.get("html") is not None:
        article["body"] = plan["html"]
        article["bodyFormat"] = "html"
    else:
        article.setdefault("bodyFormat", "html")
        if "body" not in article:
            article["body"] = None
    if pdf_rel:
        article["pdf"] = pdf_rel
    if plan.get("sourceFile"):
        article["printSource"] = plan["sourceFile"]
    if audio_rel:
        article["audio"] = audio_rel
    article["catalog"] = sidecar_from(catalog_entry(plan))
    ordered = {}
    for key in ("body", "bodyFormat", "pdf", "printSource", "audio", "catalog"):
        if key in article:
            ordered[key] = article[key]
    for key, value in article.items():
        if key not in ordered:
            ordered[key] = value
    return ordered


def copy_audio(src: Path, piece_id: str) -> str:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    dest = AUDIO_DIR / f"{piece_id}{src.suffix.lower()}"
    for old in AUDIO_DIR.glob(piece_id + ".*"):
        if old.suffix.lower() in AUDIO_EXT and old.resolve() != dest.resolve():
            old.unlink()
    shutil.copy2(src, dest)
    return f"assets/audio/parsha/{dest.name}"


def copy_pdf(src: Path, piece_id: str) -> str:
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    dest = PDF_DIR / f"{piece_id}.pdf"
    shutil.copy2(src, dest)
    return f"assets/parsha/{dest.name}"


def upsert_piece(pieces: list[dict], entry: dict) -> None:
    for index, piece in enumerate(pieces):
        if piece.get("id") != entry["id"]:
            continue
        updated = dict(piece)
        for key, value in entry.items():
            if key == "id":
                continue
            updated[key] = value
        pieces[index] = updated
        return
    pieces.append(entry)


def archive_paths(paths: list[Path]) -> str | None:
    inbox = INBOX.resolve()
    movable = []
    for path in paths:
        if not path or not path.is_file():
            continue
        try:
            path.resolve().relative_to(inbox)
        except ValueError:
            continue
        if "done" in path.resolve().parts:
            continue
        movable.append(path)
    if not movable:
        return None
    dest = inbox / "done" / datetime.now().strftime("%Y%m%d-%H%M%S")
    dest.mkdir(parents=True, exist_ok=True)
    for path in movable:
        shutil.move(str(path), str(dest / path.name))
    return str(dest.relative_to(ROOT)).replace("\\", "/")


def apply_plan(plan: dict, docx: Path | None, audio: Path | None, pdf: Path | None, from_inbox: bool) -> dict:
    if not plan.get("ok"):
        return plan
    piece_id = plan["id"]
    if not ID_RE.fullmatch(piece_id or ""):
        plan = dict(plan)
        plan["ok"] = False
        plan["issues"] = list(plan.get("issues") or []) + ["Refusing an unsafe library id."]
        return plan

    audio_rel = copy_audio(audio, piece_id) if audio else None
    pdf_rel = copy_pdf(pdf, piece_id) if pdf else None
    article_path = ARTICLES_DIR / f"{piece_id}.json"
    existing = load_json(article_path) if article_path.is_file() else None
    article = merge_article(existing, plan, audio_rel, pdf_rel)
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)
    article_path.write_text(json.dumps(article, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    catalog = load_json(CATALOG_PATH)
    pieces = catalog.get("pieces", [])
    upsert_piece(pieces, catalog_entry(plan))
    catalog["pieces"] = pieces
    CATALOG_PATH.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    wrote = [
        str(article_path.relative_to(ROOT)).replace("\\", "/"),
        "data/catalog.json",
    ]
    if audio_rel:
        wrote.append(audio_rel)
    if pdf_rel:
        wrote.append(pdf_rel)
    if from_inbox:
        archived = archive_paths([path for path in (docx, audio, pdf) if path])
        if archived:
            wrote.append(archived)
    plan = dict(plan)
    plan["wrote"] = wrote
    plan.pop("html", None)
    return plan


def public_plan(plan: dict) -> dict:
    hidden = {"html"}
    return {key: value for key, value in plan.items() if key not in hidden}


def print_plan(plan: dict) -> None:
    print(f"Shabbat: {plan.get('dateDisplay') or plan.get('date')} — {plan.get('parsha') or ''}")
    if plan.get("title"):
        print(f"Title: {plan['title']}")
    if plan.get("id"):
        print(f"Id: {plan['id']} ({plan.get('action')})")
    if plan.get("words"):
        print(f"Words: {plan['words']}")
    if plan.get("audioName"):
        print(f"Audio: {plan['audioName']}")
    if plan.get("pdfName"):
        print(f"PDF: {plan['pdfName']}")
    if plan.get("issues"):
        print("Needs attention:")
        for item in plan["issues"]:
            print(f"  - {item}")
    if plan.get("wrote"):
        print("Wrote:")
        for item in plan["wrote"]:
            print(f"  - {item}")


def parse_multipart(body: bytes, content_type: str) -> dict[str, list[dict]]:
    match = re.search(r'boundary="?([^";]+)"?', content_type)
    if not match:
        raise ValueError("Missing upload boundary.")
    delimiter = b"--" + match.group(1).encode("utf-8", "replace")
    fields: dict[str, list[dict]] = {}
    for part in body.split(delimiter)[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        elif part.startswith(b"\n"):
            part = part[1:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        elif part.endswith(b"\n"):
            part = part[:-1]
        head, sep, data = part.partition(b"\r\n\r\n")
        if not sep:
            head, sep, data = part.partition(b"\n\n")
        if not sep:
            continue
        disposition = ""
        for line in head.decode("utf-8", "replace").split("\r\n"):
            if line.lower().startswith("content-disposition:"):
                disposition = line
        name_match = re.search(r'name="([^"]+)"', disposition)
        if not name_match:
            continue
        file_match = re.search(r'filename="([^"]*)"', disposition)
        fields.setdefault(name_match.group(1), []).append(
            {"filename": file_match.group(1) if file_match else None, "data": data}
        )
    return fields


def field_text(fields: dict[str, list[dict]], name: str) -> str:
    items = fields.get(name) or []
    if not items or items[0].get("filename"):
        return ""
    return items[0]["data"].decode("utf-8", "replace").strip()


def field_file(fields: dict[str, list[dict]], name: str) -> Path | None:
    for item in fields.get(name) or []:
        filename = item.get("filename") or ""
        if not filename or not item.get("data"):
            continue
        safe = Path(filename).name
        if safe.startswith(".") or safe.startswith("~$"):
            continue
        folder = Path(tempfile.mkdtemp(prefix="diburim-weekly-"))
        path = folder / safe
        path.write_bytes(item["data"])
        return path
    return None


class WeeklyHandler(BaseHTTPRequestHandler):
    server_version = "DiburimWeekly/1.0"

    def log_message(self, fmt: str, *args) -> None:
        print("[%s] %s" % (self.log_date_time_string(), fmt % args))

    def _allowed_host(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in {"127.0.0.1", "localhost"}

    def _send(self, status: int, content_type: str, payload: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def do_GET(self) -> None:
        if not self._allowed_host():
            self._send(403, "text/plain; charset=utf-8", b"Localhost only.")
            return
        path = urlparse(self.path).path
        if path == "/":
            self._send(200, "text/html; charset=utf-8", PAGE.encode("utf-8"))
            return
        if path == "/api/shabbats":
            today = date.today().isoformat()
            readings = load_readings()
            coming = featured_reading(readings, today)
            payload = {
                "today": today,
                "shabbats": shabbat_choices(readings, today),
                "coming": None
                if not coming
                else {
                    "date": coming["date"],
                    "parshas": coming["parshas"],
                    "dateDisplay": display_date(coming["date"]),
                },
            }
            self._json(200, payload)
            return
        self._send(404, "text/plain; charset=utf-8", b"Not found.")

    def do_POST(self) -> None:
        if not self._allowed_host():
            self._send(403, "text/plain; charset=utf-8", b"Localhost only.")
            return
        path = urlparse(self.path).path
        if path not in {"/api/preview", "/api/publish"}:
            self._send(404, "text/plain; charset=utf-8", b"Not found.")
            return
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0 or length > MAX_BYTES:
            self._json(400, {"ok": False, "issues": ["That upload is empty or larger than 120 MB."]})
            return
        body = self.rfile.read(length)
        temps: list[Path] = []
        try:
            fields = parse_multipart(body, self.headers.get("Content-Type") or "")
            docx = field_file(fields, "docx")
            audio = field_file(fields, "audio")
            pdf = field_file(fields, "pdf")
            temps = [path for path in (docx, audio, pdf) if path]
            pieces = load_json(CATALOG_PATH).get("pieces", [])
            plan = build_plan(
                docx=docx,
                audio=audio,
                pdf=pdf,
                shabbat=field_text(fields, "date"),
                title=field_text(fields, "title"),
                parsha=field_text(fields, "parsha"),
                accept_mismatch=field_text(fields, "acceptMismatch") == "yes",
                replace_id=field_text(fields, "replaceId"),
                pieces=pieces,
                readings=load_readings(),
                today=date.today().isoformat(),
            )
            if path == "/api/publish":
                plan = apply_plan(plan, docx, audio, pdf, from_inbox=False)
            status = 200 if plan.get("ok") or path == "/api/preview" else 400
            self._json(status, public_plan(plan))
        except Exception as exc:
            traceback.print_exc()
            self._json(400, {"ok": False, "issues": [str(exc) or "Could not read that upload."]})
        finally:
            for path in temps:
                shutil.rmtree(path.parent, ignore_errors=True)


def serve(port: int, open_browser: bool = False) -> None:
    INBOX.mkdir(parents=True, exist_ok=True)
    last_error: OSError | None = None
    for candidate in range(port, port + 10):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", candidate), WeeklyHandler)
        except OSError as exc:
            last_error = exc
            continue
        url = f"http://127.0.0.1:{candidate}/"
        print(f"Weekly upload at {url}")
        print("This page is only on this computer. Close this window to stop it.")
        if open_browser:
            import threading
            import webbrowser

            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nStopped.")
        finally:
            httpd.server_close()
        return
    raise SystemExit(f"Could not listen near port {port}: {last_error}")


def run_cli(args: argparse.Namespace) -> int:
    if args.inbox:
        docx, audio, pdf, issues = scan_inbox()
        if issues:
            for item in issues:
                print(item)
            return 1
    else:
        docx = args.docx
        audio = args.audio
        pdf = args.pdf
        for label, path in (("Word file", docx), ("recording", audio), ("PDF", pdf)):
            if path and not path.is_file():
                print(f"Missing {label}: {path}")
                return 1
    pieces = load_json(CATALOG_PATH).get("pieces", [])
    plan = build_plan(
        docx=docx,
        audio=audio,
        pdf=pdf,
        shabbat=args.date,
        title=args.title,
        parsha=args.parsha,
        accept_mismatch=args.anyway,
        replace_id=args.replace_id,
        pieces=pieces,
        readings=load_readings(),
        today=date.today().isoformat(),
    )
    if args.apply:
        plan = apply_plan(plan, docx, audio, pdf, from_inbox=args.inbox)
    print_plan(plan)
    if not plan.get("ok"):
        return 1
    if not args.apply:
        print("Preview only. Run again with --apply to write the library files.")
    return 0


def self_check() -> int:
    boundary = "----diburimtest"
    content_type = f"multipart/form-data; boundary={boundary}"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="title"\r\n\r\n'
        "Hello\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="audio"; filename="note.m4a"\r\n'
        "Content-Type: audio/mp4\r\n\r\n"
    ).encode("utf-8") + b"\x00\x01" + f"\r\n--{boundary}--\r\n".encode("utf-8")
    parsed = parse_multipart(body, content_type)
    assert field_text(parsed, "title") == "Hello"
    assert parsed["audio"][0]["filename"] == "note.m4a"
    assert parsed["audio"][0]["data"] == b"\x00\x01"
    trailing = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="audio"; filename="note.m4a"\r\n\r\n'
    ).encode("utf-8") + b"abc\r\n\x00" + f"\r\n--{boundary}--\r\n".encode("utf-8")
    assert parse_multipart(trailing, content_type)["audio"][0]["data"] == b"abc\r\n\x00"

    pieces = [
        {"id": "vayeshev", "title": "Older", "parsha": "Vayeshev", "date": "2025-12-13", "kind": "parsha"},
        {
            "id": "toldot-digging-beneath-the-surface",
            "title": "Toldot",
            "parsha": "Toldot",
            "date": "2026-11-14",
            "kind": "parsha",
        },
    ]
    created = choose_id("A new essay", "Vayeshev", "2026-12-05", pieces)
    assert created["action"] == "create"
    assert created["id"] not in {p["id"] for p in pieces}
    assert created["id"] != "toldot-digging-beneath-the-surface"
    updated = choose_id("Same week", "Toldot", "2026-11-14", pieces)
    assert updated == {
        "id": "toldot-digging-beneath-the-surface",
        "action": "update",
        "matches": [{"id": "toldot-digging-beneath-the-surface", "title": "Toldot"}],
    }
    plain = choose_id("Parshas Vayeshev", "Vayeshev", "2026-12-05", pieces)
    assert plain["id"] == "vayeshev-2026"

    readings = [
        {"date": "2026-11-14", "parshas": ["Toldot"]},
        {"date": "2026-11-21", "parshas": ["Vayetzei"]},
        {"date": "2026-12-05", "parshas": ["Vayeshev"]},
    ]
    assert featured_reading(readings, "2026-11-30")["date"] == "2026-12-05"
    assert featured_reading(readings, "2026-11-14")["parshas"] == ["Toldot"]
    assert featured_reading([{"date": "2026-11-14", "parshas": ["Toldot"]}], "2026-11-30") is None

    today = date.today().isoformat()
    live = featured_reading(load_readings(), today)
    if live is None or live["date"] < today:
        print("Parsha calendar does not include a coming Shabbat.")
        return 1
    if today > "2026-11-14" and live["date"] <= "2026-11-14":
        print("Coming Shabbat is still Toldot's date.")
        return 1
    print(f"Self-check ok. Coming Shabbat {live['date']} ({', '.join(live['parshas'])}).")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true", help="Open the local upload page")
    parser.add_argument("--open", action="store_true", help="With --serve, open the page in the browser")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--inbox", action="store_true", help="Read files from inbox/weekly")
    parser.add_argument("--docx", type=Path)
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--date", default="", help="Shabbat date YYYY-MM-DD; default is the coming Shabbat")
    parser.add_argument("--title", default="")
    parser.add_argument("--parsha", default="")
    parser.add_argument("--replace-id", default="")
    parser.add_argument("--anyway", action="store_true", help="File the essay even if its parsha does not match the Shabbat")
    parser.add_argument("--apply", action="store_true", help="Write the article, assets, and catalog row")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    if args.self_check:
        raise SystemExit(self_check())
    if args.serve:
        serve(args.port, open_browser=args.open)
        return
    if not args.inbox and not args.docx and not args.audio and not args.pdf:
        parser.print_help()
        raise SystemExit(2)
    raise SystemExit(run_cli(args))


if __name__ == "__main__":
    main()
