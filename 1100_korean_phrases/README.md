# 1100 Short & Useful Korean Phrases — Anki Deck Builder

Generates an Anki deck from **1100 Short & Useful Korean Phrases For Beginners** by TalkToMeInKorean.

This tool is for people who have **already purchased the book and its accompanying audio**. No book content is included in this repository.

## What it produces

An `.apkg` file with 1,100 notes and 2,200 cards — one **reading** card and one **listening** card per phrase:

| Card type | Front | Back |
|-----------|-------|------|
| Reading | Korean text + pronunciation guide | English · female audio · male audio · pattern info |
| Listening | Female audio + male audio | Korean text + pronunciation guide · English · pattern info |

The pronunciation guide is a phonetic hint in Korean script (e.g. `[어떠케]`, `[조아요]`), shown only when the book provides one. Each audio clip has a short trailing pause so back-to-back playback in the listening card feels natural.

## Prerequisites

### Book and audio

Place the following at the project root with these exact names:

**PDF** — the book scanned to a single PDF file:
```
1100 Short Useful Korean Phrases For Beginners (TalkToMeInKorean).pdf
```

**Audio folder** — the official accompanying audio files:
```
1100_Short__Useful_Korean_Phrases-Audio_Files/
  Track 01.mp3
  Track 02.mp3
  …
  Track 100.mp3
```

Each track corresponds to one pattern (Pattern 001 → Track 01, etc.) and contains 11 phrases read twice each — once by a female speaker, once by a male speaker — separated by silence.

### Software

- Python 3.10+
- [ffmpeg](https://ffmpeg.org/) — audio splitting and encoding
- [pdftoppm](https://poppler.freedesktop.org/) — only needed if re-running the `extract` stage

### Python packages

```bash
pip install anthropic genanki
```

An `ANTHROPIC_API_KEY` is only required if re-running the `extract` stage (see below).

## Usage

With the PDF and audio in place, run all four stages:

```bash
export ANTHROPIC_API_KEY=sk-...
uv run build_deck.py           # runs all four stages (uv installs anthropic + genanki on first run)
```

Then import `1100_korean_phrases.apkg` into Anki.

Individual stages can be run with `--stage <name>`. Each stage is resumable — already-completed work is skipped on re-run.

### Stages

**`render`** — Renders PDF pages 24–223 to PNG images in `work/pages/`. Requires `pdftoppm`.

**`extract`** — Reads each two-page spread (one pattern per spread) and calls the Claude vision API to extract structured phrase data into `work/extracted_data.json`. Requires an `ANTHROPIC_API_KEY`. Results are checkpointed after each pattern so the stage can be safely interrupted and resumed.

**`audio`** — Detects silence in each track MP3 to locate individual phrase recordings, then cuts them into per-phrase female and male clips in `work/media/`. Each clip gets a short trailing pause appended so back-to-back playback feels natural. Requires `ffmpeg`.

**`deck`** — Reads `work/extracted_data.json` and `work/media/`, then assembles the Anki `.apkg` with two card templates per note: a reading card (Korean text on front, English + audio on back) and a listening card (both audio clips on front, Korean text + English on back).

## Note fields

| Field | Description |
|-------|-------------|
| Phrase Number | 4-digit identifier (0001–1100) |
| Korean | The Korean phrase |
| Pronunciation | Phonetic guide in Korean script, if provided by the book |
| English | English translation |
| Female Audio | Female speaker recording |
| Male Audio | Male speaker recording |
| Pattern Number | Pattern group (001–100) |
| Korean Pattern | Grammatical pattern template (□ marks the variable slot) |
| English Pattern | English description of the pattern |
