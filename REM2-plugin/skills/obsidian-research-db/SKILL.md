---
name: obsidian-research-db
description: Build and maintain an image-first prior-research (literature) database as an Obsidian vault. Each paper gets one note with a cover cut from its own PDF, shown in a Bases card gallery and on a Canvas map that groups papers and draws their relations, all generated from one JSON list by a re-runnable script. Use when the user wants to organize prior work, related work or reference papers in Obsidian, turn a folder of paper PDFs into a visual DB, add papers to such a DB, pick or crop representative figures, lay papers out on a canvas, or link the papers by which one cites which (backlinks read from their reference lists), even without the words "Bases" or "Canvas" — including korean requests like 선행 연구 DB 구축, 옵시디언 선행연구 정리, 논문 DB 만들기, 논문 갤러리, 대표 그림 넣기, 캔버스 지도, 관련 연구 연결 관계, 논문 간 인용 관계 백링크, 00_Guide.md 규칙대로 논문 추가. Not for formatting a single Obsidian note or writing literature-review prose.
---

# Obsidian Research DB

Requires: Python 3.9+, `pip install pymupdf pyyaml`, Obsidian 1.9+ (Bases core plugin).

## The idea, and the bundled default

People remember a paper by its device or system picture far longer than by its title, and they understand a field by seeing which papers back which point. The bundled template and `scripts/build_db.py` implement one way of showing both:

| View | File | What the reader gets |
|---|---|---|
| Card gallery | `00_Database.base` | One card per paper with a PDF, showing 1–2 figures from that paper; one view per track; a table of every paper |
| Map | `00_Map.canvas` | Cards grouped by track, with an edge for every `related` pair |
| Paper note | `detail/DB_<PDF name>.md` | Cover, metadata, why the paper is in the DB, key numbers, figure candidates, the reader's own memo |

`00_candidates.json` (tracks + papers) is the single source of truth, and `build_db.py` regenerates everything else from it, so the DB stays consistent past 100 papers. Every user's DB serves a different purpose, so this default is a starting point to adjust with the user, not a specification.

## Ask before building

What the DB is for decides which papers go in, what a card shows, how the map is grouped and whether the agent fetches PDFs. These are the user's decisions, and changing them after 100 notes exist costs far more than asking first. Before creating any file:

1. Collect what is already known: the request itself, the PDF folder if one is named, and for an existing vault its `00_Guide.md` and `00_candidates.json`, which record the decisions made for that DB.
2. Ask the questions of the table below that are still open, in one message, with the bundled default next to each, so the user can accept most defaults in one word. Put first the questions without a default and the ones that are expensive to change later (purpose, grouping, card picture). The table is all that asking needs; open the references and the template after the user has answered.
3. Restate the resulting plan in a few lines (vault folder, groups, card picture, relations, PDF source). When questions were asked, start building after the user agrees. When the request already settles everything (for example a named folder plus "use the defaults"), state the plan and build without another round.

| Question | Why it matters | Bundled default |
|---|---|---|
| What is the DB for, and who reads it? (thesis related-work chapter, review paper, lab onboarding, a personal reading list) | Decides which papers belong and how much text a note needs | Prior research behind the user's own thesis or paper |
| Where do the papers come from? (PDFs in a folder, DOIs or a reference list, a Zotero/BibTeX export) | Decides whether collecting metadata or PDFs is part of the job | — |
| Should the agent look for open-access PDFs, or does the user supply every PDF? | Publisher terms and institutional download quotas are the user's to manage | The user supplies PDFs; papers without one stay in the table view |
| What should a card show? (device or prototype photo, system diagram, a key result figure, the first page) | Decides which figures become the cover; result plots are usually vector graphics that need manual crops | Device photo, else system overview; 1–2 figures |
| How should papers be grouped? (research claims, method family, application, period, research group) | Becomes `tracks`; of a paper's tracks, the one that comes first in the `tracks` object decides its canvas group | Claims, novelty first: `[Novelty]`, `[한계]`, `[선행 연구]` |
| Which relations matter? Pairs picked by hand (follow-up, same lab, same mechanism, compared against), or citations read from the PDFs (paper A lists paper B in its reference list)? | Hand-picked pairs become `related`, one undirected canvas edge per pair that the user can label. Citations are checked against each PDF and become note links and backlinks, but a model has to read every PDF, which costs API money on the user's key (see Citation links) | Hand-picked direct relations only, unlabelled |

A question the request already answers needs no asking. For an existing vault, ask only what its guide leaves open, typically the PDF source when a paper arrives without one.

Nothing else is asked. The DB is a new folder opened as its own vault (ask where to put it only when the request names no folder), with the gallery, the map and the fields of `references/candidates-schema.md`. When the user brings up a subfolder of an existing vault or extra fields per paper, `references/tailoring.md` has the edit.

## Building

1. Copy `assets/template/` (including `.obsidian/`) and `scripts/build_db.py` into the vault folder. That copy of the script belongs to the vault.
2. Apply the answers. Groups go into `tracks` in `00_candidates.json`. A change that needs code (extra fields, a subfolder location) is an edit to the vault's copy of `build_db.py`, described in `references/tailoring.md`; the bundled `scripts/build_db.py` stays as it is.
3. Add papers to `papers` (fields, filename rule, dedupe: `references/candidates-schema.md`) and obtain PDFs the way the user chose. PDFs from a folder the user named are copied into the vault under their `filename`; the originals stay where they are.
4. Run `python build_db.py` in the vault root and read the output: `notes N, covers M, canvas +K cards +E edges`, the list of PDFs without a usable cover, and the list of PDFs that could not be opened.
5. Review the covers against the card picture the user asked for (see Covers), then re-run.
6. Fill `related` with the relation kinds the user named, then re-run to add the edges. When the user chose citations, extract them now (see Citation links).
7. Fill the `## 이 DB의 결정 사항` table at the top of the vault's `00_Guide.md` with the user's answers (purpose and readers, grouping, card picture, relations, PDF source), and change any guide section the tailoring affected. Later sessions and labmates read this file instead of asking again.
8. Tell the user to open the vault folder itself with "폴더를 보관함으로 열기" (Open folder as vault). Opened from a parent folder, the Base stays empty and canvas cards break, unless the subfolder setup in `references/tailoring.md` was applied.

## Changing an existing DB

The vault's `00_Guide.md` holds the decisions made for that DB, the steps for adding a paper (dedupe, JSON entry, PDF, run, cover review) and the rules for every other change (relations, covers, renaming, removing a paper, new tracks); follow it. The script never deletes a file and rewrites only what it generates, so a change is three steps: edit the JSON or the note, run `python build_db.py`, read its output. A rehearsal copy or a backup of the vault is therefore unnecessary, and none is left beside the user's vault.

When several PDFs arrive at once, match each to an entry by DOI or title. Duplicates (same DOI, or byte-identical files) are removed only after telling the user which ones.

## Covers

The first run cuts up to 6 raster figures per PDF into `img/DB_<name>_c1..c6.jpg` and puts the two best-scored numbers into the note's `hw` property. The score favours large, colourful figures on early pages and cannot tell what a figure shows, so open the candidate images, look at them, and set `hw` to the figures that match the card picture the user chose. When no candidate fits, a hand crop saved as `img/DB_<name>_c7.png` with `hw: [7]` becomes the cover. Scoring, cover geometry and crop recipes, including scanned PDFs: `references/figures.md`.

## Citation links

A relation picked by hand is a judgment; "paper A lists paper B in its reference list" can be checked against the PDF. When the user chooses citations, `scripts/citations/` finds those pairs. A string matcher proposes candidates from titles and DOIs, a model reads the full text of each citing paper and decides, and a link is kept only when the reference entry the model quoted really occurs in that text. The result is a `cites` list per paper in `00_candidates.json`. `build_db.py` turns it into the note properties `인용` and `피인용`, so Obsidian's graph view and backlinks show the citation network, and into a callout that lists both directions with the role of each citation. Citations are not drawn on the canvas, because hundreds of edges make the map unreadable.

The model calls go to the Messages API on the user's key and cost money. Before the first call, ask which environment variable holds the key and what budget to set; the script stops at that budget. Setup, the pilot run that estimates the cost, the review of doubtful links and later updates: `references/citations.md`.

## How the generator behaves

The three properties of `build_db.py` that every session relies on:

| Behaviour | Consequence |
|---|---|
| Managed properties (`title aliases authors year venue tracks tier status doi url pdf cover related 인용 피인용`) and the block between `<!-- auto:start -->` and `<!-- auto:end -->` are rewritten from the JSON on every run. Text below `<!-- auto:end -->` and every other property, `hw` included, is kept. | Corrections belong in the JSON; memos go below the auto block; `hw` chooses the cover. |
| The canvas only grows: missing cards go into the first free slot of their group and missing `related` edges are added. Existing edges are never changed or removed; existing cards are never removed or moved sideways. | Edge labels and a hand layout survive. A card or `related` edge deleted on the canvas comes back on the next run. |
| Only papers with a cover go on the canvas; the gallery and track views show only papers whose PDF is in `pdf/`. | Papers without a PDF appear in the table view only. |

The vault's `00_Guide.md` covers the rest: renaming, removing a paper, adding or renaming a track, how canvas groups grow, and the error messages.

## References

- `references/tailoring.md`: grouping other than claims, extra fields, other card pictures, a DB inside an existing vault, PDF sourcing
- `references/candidates-schema.md`: `00_candidates.json` structure, fields, filename rule, dedupe, an entry template
- `references/citations.md`: citation links: setup and cost, how a link is decided and checked, review, later updates
- `references/figures.md`: candidate scoring, cover geometry, choosing `hw`, manual crops and scanned PDFs
- `assets/template/00_Guide.md`: the in-vault guide for people who add papers later (Korean)
- `scripts/citations/`: `cite_links.py` (citation extraction), `api.py`, `prompt.txt`, `config.json`; copied into a vault as `_citations/`
- `scripts/selftest.py`: builds throwaway vaults from synthetic PDFs and checks the generator and, with a stand-in for the API, the citation scripts; run it after any change to the bundled scripts
