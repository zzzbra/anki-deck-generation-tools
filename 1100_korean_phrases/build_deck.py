#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "anthropic>=0.105",
#     "genanki>=0.13",
# ]
# ///
"""
Build an Anki deck from 1100 Short & Useful Korean Phrases.

Stages (run all by default, or specify with --stage):
  render   - Render PDF pages to PNG images
  extract  - Call Claude vision API to extract structured data per pattern
  audio    - Split track MP3s into per-phrase female/male clips
  deck     - Assemble the .apkg Anki deck file

Usage:
    python3 build_deck.py                    # run all stages
    python3 build_deck.py --stage extract    # run only extraction
"""

import argparse
import base64
import json
import re
import subprocess
import time
from pathlib import Path

import anthropic
import genanki

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE     = Path(__file__).parent
PDF      = BASE / "1100 Short Useful Korean Phrases For Beginners (TalkToMeInKorean).pdf"
AUDIO    = BASE / "1100_Short__Useful_Korean_Phrases-Audio_Files"
WORK     = BASE / "work"
PAGES    = WORK / "pages"
MEDIA    = WORK / "media"
DATA     = WORK / "extracted_data.json"
DECK_OUT = BASE / "1100_korean_phrases.apkg"

CONTENT_START = 24   # PDF page number for Pattern 001
NUM_PATTERNS  = 100
DPI           = 150


# ── Stage 1: Render ───────────────────────────────────────────────────────────
def stage_render():
    PAGES.mkdir(parents=True, exist_ok=True)
    end      = CONTENT_START + NUM_PATTERNS * 2 - 1
    existing = list(PAGES.glob("page-*.png"))
    if len(existing) >= NUM_PATTERNS * 2:
        print(f"render: {len(existing)} pages already present, skipping.")
        return
    print(f"render: pages {CONTENT_START}–{end} at {DPI} DPI...")
    subprocess.run(
        ["pdftoppm", "-r", str(DPI),
         "-f", str(CONTENT_START), "-l", str(end),
         "-png", str(PDF), str(PAGES / "page")],
        check=True,
    )
    print("render: done.")


# ── Stage 2: Extract ──────────────────────────────────────────────────────────
EXTRACT_PROMPT = """\
You are extracting structured data from two pages of a Korean language textbook.

LEFT PAGE:
- Heading: "Pattern NNN."
- Korean grammatical pattern formula, where the blank input slot is shown as a box \
(represent it as □ in your output)
- Optional usage note(s) below the pattern
- First set of numbered example phrases

RIGHT PAGE:
- English meaning/description of the pattern as the main heading
- "TRACK NNN" reference in the top-right corner
- Remaining numbered example phrases
- Possibly a phrase inside a speech/thought bubble near a cartoon illustration

Each example phrase has:
- A 4-digit number (e.g. 0001) in small colored text
- The Korean phrase in larger bold text
- Optionally, a pronunciation guide in GREEN brackets on the line immediately below \
the Korean (e.g. [채기에요]). Multiple groups are possible: [조은] [사:라미에요]
- The English translation to the right

Return ONLY the following JSON (no markdown fences, no extra explanation):
{
  "pattern_number": "001",
  "korean_pattern": "□예요.",
  "usage_notes": "Add -예요 to nouns ending in a vowel.",
  "english_pattern": "This is + N. / It is + N.",
  "track_number": "001",
  "phrases": [
    {
      "number": "0001",
      "korean": "친구예요.",
      "pronunciation": null,
      "english": "This is my friend.",
      "in_bubble": false
    }
  ]
}

Rules:
- □ represents the blank input box in korean_pattern
- pronunciation: join multiple bracket groups with a space; null if none present
- usage_notes: null if absent
- Include ALL phrases from BOTH pages in ascending number order
- in_bubble: true only when the phrase appears inside a speech/thought bubble\
"""


def encode_png(path: Path) -> str:
    return base64.standard_b64encode(path.read_bytes()).decode()


def extract_spread(client: anthropic.Anthropic, idx: int) -> dict:
    left_pg  = CONTENT_START + idx * 2
    right_pg = left_pg + 1
    resp = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=2048,
        messages=[{"role": "user", "content": [
            {"type": "text",  "text": "Left page:"},
            {"type": "image", "source": {
                "type": "base64", "media_type": "image/png",
                "data": encode_png(PAGES / f"page-{left_pg:03d}.png"),
            }},
            {"type": "text",  "text": "Right page:"},
            {"type": "image", "source": {
                "type": "base64", "media_type": "image/png",
                "data": encode_png(PAGES / f"page-{right_pg:03d}.png"),
            }},
            {"type": "text",  "text": EXTRACT_PROMPT},
        ]}],
    )
    text = resp.content[0].text.strip()
    # Strip markdown code fences if the model adds them
    text = re.sub(r"^```(?:json)?\s*\n?", "", text)
    text = re.sub(r"\n?```\s*$", "", text).strip()
    return json.loads(text)


def stage_extract():
    done: dict[str, dict] = {}
    if DATA.exists():
        for entry in json.loads(DATA.read_text()):
            done[entry["pattern_number"]] = entry
        print(f"extract: {len(done)} patterns already in {DATA}.")

    client = anthropic.Anthropic()

    for i in range(NUM_PATTERNS):
        pnum = f"{i + 1:03d}"
        if pnum in done:
            continue
        print(f"  pattern {pnum}...", end=" ", flush=True)
        try:
            data = extract_spread(client, i)
            done[pnum] = data
            DATA.parent.mkdir(parents=True, exist_ok=True)
            DATA.write_text(
                json.dumps(
                    sorted(done.values(), key=lambda x: x["pattern_number"]),
                    ensure_ascii=False, indent=2,
                )
            )
            print("ok")
            time.sleep(0.3)
        except Exception as exc:
            print(f"ERROR: {exc}")
            time.sleep(5)

    print(f"extract: done — {len(done)} patterns saved.")


# ── Stage 3: Audio ────────────────────────────────────────────────────────────
SILENCE_DB  = "-35dB"
SILENCE_DUR = 0.4   # minimum silence duration in seconds
TAIL_PAD    = 1.0   # seconds of silence appended after each clip


def audio_segments(mp3: Path) -> list[tuple[float, float]]:
    """Return (start_s, end_s) for each non-silent segment in the file."""
    r = subprocess.run(
        ["ffmpeg", "-i", str(mp3),
         "-af", f"silencedetect=noise={SILENCE_DB}:d={SILENCE_DUR}",
         "-f", "null", "-"],
        capture_output=True, text=True,
    )
    stderr = r.stderr

    m = re.search(r"Duration: (\d+):(\d+):(\d+\.?\d*)", stderr)
    total = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))

    events = [
        (g[0], float(g[1]))
        for g in re.findall(r"silence_(start|end): (\S+)", stderr)
    ]

    # Build ordered list of silence intervals
    silences: list[tuple[float, float]] = []
    i = 0
    if events and events[0][0] == "end":        # file starts mid-silence
        silences.append((0.0, events[0][1]))
        i = 1
    while i + 1 < len(events):
        if events[i][0] == "start" and events[i + 1][0] == "end":
            silences.append((events[i][1], events[i + 1][1]))
            i += 2
        else:
            i += 1
    if events and events[-1][0] == "start":     # file ends with silence
        silences.append((events[-1][1], total))

    # Audio segments are the gaps between silence intervals
    segs, pos = [], 0.0
    for ss, se in silences:
        if ss > pos + 0.05:
            segs.append((pos, ss))
        pos = se
    if pos < total - 0.05:
        segs.append((pos, total))

    return segs


def cut_segment(mp3: Path, start: float, end: float, out: Path):
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-i", str(mp3),
         "-af", f"atrim=start={start}:end={end},asetpts=PTS-STARTPTS,apad=pad_dur={TAIL_PAD}",
         str(out)],
        check=True,
    )


def stage_audio():
    MEDIA.mkdir(parents=True, exist_ok=True)
    patterns = json.loads(DATA.read_text())

    for pat in sorted(patterns, key=lambda p: p["pattern_number"]):
        tnum    = pat["track_number"].zfill(3)
        phrases = pat["phrases"]
        mp3     = AUDIO / f"Track {int(tnum):02d}.mp3"

        first_out = MEDIA / f"t{tnum}_p{phrases[0]['number']}_f.mp3"
        if first_out.exists():
            print(f"audio: track {tnum} already split, skipping.")
            continue

        if not mp3.exists():
            print(f"audio: WARNING — {mp3.name} not found, skipping.")
            continue

        print(f"audio: track {tnum} ({len(phrases)} phrases)...", end=" ", flush=True)
        segs     = audio_segments(mp3)
        expected = len(phrases) * 2
        if len(segs) != expected:
            print(f"\n  WARNING: expected {expected} segments, got {len(segs)}", end=" ")

        for pi, phrase in enumerate(phrases):
            pnum = phrase["number"]
            for gi, gender in enumerate(("f", "m")):
                si = pi * 2 + gi
                if si < len(segs):
                    cut_segment(mp3, segs[si][0], segs[si][1],
                                MEDIA / f"t{tnum}_p{pnum}_{gender}.mp3")
        print("ok")

    print("audio: done.")


# ── Stage 4: Deck ─────────────────────────────────────────────────────────────
MODEL_ID = 1100250601
DECK_ID  = 1100250602

CSS = """\
.card {
    font-family: 'Noto Sans KR', 'Apple SD Gothic Neo', sans-serif;
    text-align: center;
    font-size: 20px;
    background: #fafafa;
    padding: 20px;
}
.korean { font-size: 30px; font-weight: bold; margin-bottom: 6px; }
.pronunciation { font-size: 14px; color: #4a7c4e; margin-bottom: 14px; }
.english { font-size: 22px; margin: 14px 0; }
.pattern-label {
    font-size: 11px; color: #aaa; text-transform: uppercase;
    letter-spacing: 1px; margin-top: 18px;
}
.pattern-kr { font-size: 15px; color: #555; margin: 3px 0; }
.pattern-en { font-size: 13px; color: #777; margin: 3px 0; }
hr { border: none; border-top: 1px solid #e0e0e0; margin: 14px 0; }\
"""

QFMT_READING = """\
<div class="korean">{{Korean}}</div>
{{#Pronunciation}}<div class="pronunciation">{{Pronunciation}}</div>{{/Pronunciation}}\
"""

AFMT_READING = """\
{{FrontSide}}
<hr>
<div class="english">{{English}}</div>
<div>{{Female Audio}}</div>
<div>{{Male Audio}}</div>
<div class="pattern-label">Pattern {{Pattern Number}}</div>
<div class="pattern-kr">{{Korean Pattern}}</div>
<div class="pattern-en">{{English Pattern}}</div>\
"""

QFMT_LISTENING = """\
<div>{{Female Audio}}</div>
<div>{{Male Audio}}</div>\
"""

AFMT_LISTENING = """\
{{FrontSide}}
<hr>
<div class="korean">{{Korean}}</div>
{{#Pronunciation}}<div class="pronunciation">{{Pronunciation}}</div>{{/Pronunciation}}
<div class="english">{{English}}</div>
<div class="pattern-label">Pattern {{Pattern Number}}</div>
<div class="pattern-kr">{{Korean Pattern}}</div>
<div class="pattern-en">{{English Pattern}}</div>\
"""


def stage_deck():
    patterns = json.loads(DATA.read_text())
    model    = genanki.Model(
        MODEL_ID,
        "Korean Phrase (1100)",
        fields=[
            {"name": "Phrase Number"},
            {"name": "Korean"},
            {"name": "Pronunciation"},
            {"name": "English"},
            {"name": "Female Audio"},
            {"name": "Male Audio"},
            {"name": "Pattern Number"},
            {"name": "Korean Pattern"},
            {"name": "English Pattern"},
        ],
        templates=[
            {"name": "Korean → English", "qfmt": QFMT_READING,    "afmt": AFMT_READING},
            {"name": "Audio → Korean",   "qfmt": QFMT_LISTENING,  "afmt": AFMT_LISTENING},
        ],
        css=CSS,
    )

    deck   = genanki.Deck(DECK_ID, "1100 Short & Useful Korean Phrases")
    media  = []
    missing = 0

    for pat in sorted(patterns, key=lambda p: p["pattern_number"]):
        tnum = pat["track_number"].zfill(3)
        for phrase in pat["phrases"]:
            pnum  = phrase["number"]
            f_fn  = f"t{tnum}_p{pnum}_f.mp3"
            m_fn  = f"t{tnum}_p{pnum}_m.mp3"
            f_ok  = (MEDIA / f_fn).exists()
            m_ok  = (MEDIA / m_fn).exists()

            if f_ok: media.append(str(MEDIA / f_fn))
            if m_ok: media.append(str(MEDIA / m_fn))
            if not f_ok: missing += 1

            note = genanki.Note(
                model=model,
                guid=genanki.guid_for("1100KR", pnum),
                fields=[
                    pnum,
                    phrase["korean"],
                    phrase.get("pronunciation") or "",
                    phrase["english"],
                    f"[sound:{f_fn}]" if f_ok else "",
                    f"[sound:{m_fn}]" if m_ok else "",
                    pat["pattern_number"],
                    pat["korean_pattern"],
                    pat["english_pattern"],
                ],
            )
            deck.add_note(note)

    pkg = genanki.Package(deck)
    pkg.media_files = media
    pkg.write_to_file(str(DECK_OUT))
    print(f"deck: {len(deck.notes)} notes, {len(media)} media files → {DECK_OUT}")
    if missing:
        print(f"deck: WARNING — {missing} phrases are missing female audio.")


# ── Main ──────────────────────────────────────────────────────────────────────
STAGES = {
    "render":  stage_render,
    "extract": stage_extract,
    "audio":   stage_audio,
    "deck":    stage_deck,
}


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", choices=[*STAGES, "all"], default="all",
                    help="Which stage to run (default: all)")
    args = ap.parse_args()

    to_run = list(STAGES.values()) if args.stage == "all" else [STAGES[args.stage]]
    for fn in to_run:
        fn()


if __name__ == "__main__":
    main()
