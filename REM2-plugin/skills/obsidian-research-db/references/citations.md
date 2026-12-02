# Citation links

Read this when the user chose citations as the relation between papers: "paper A lists paper B in its reference list". `scripts/citations/cite_links.py` finds every such pair inside the DB and writes it into `00_candidates.json`; `build_db.py` shows it in the notes.

## What the user gets

- In `00_candidates.json`, a `cites` list on each citing paper (the file is rewritten with one-space indentation; no other key changes). One entry: `id` (the cited paper), `role`, `context` (one Korean sentence: what the citing paper does with the cited one), `ref` (the reference entry as printed), `how`, and `variant: true` when the reference is another publication of the same work (conference version, thesis, patent).
- `how` says where the link comes from: `title`, `title~` or `doi` (the string matcher saw it and the model confirmed it), `llm` (only the model found it, for example a reference printed without a title), `manual` (`overrides.json`).
- `role`, from the citing paper's side: `기반` builds on the cited work, `비교` compares against it, `방법` uses its method, `배경` mentions it as background.
- In every note: the properties `인용` and `피인용` (links, so the backlinks pane and the graph view show them) and a callout that lists both directions by role, with the printed reference entries folded below.
- No canvas edges: there are far too many links for a map to stay readable. For the network, open the graph view with the filter `path:detail`.

## Setup, before any call

1. Copy `scripts/citations/` into the vault as `_citations/`.
2. Fill `_citations/config.json` with the user:

| Key | Value |
|---|---|
| `api_key_env` | Name of the environment variable that holds the user's Anthropic API key. Only the name is stored; the key stays out of every file. |
| `workspace_id` | Workspace id, for a key that is not bound to one workspace. Such a key gets HTTP 400 without the `anthropic-workspace-id` header. Empty otherwise. |
| `budget_usd` | The amount the user agreed to. No call starts once `ledger.jsonl` reaches it; the up to 8 calls already running may end slightly above it. |
| `domain` | A few words for the field of the DB. It completes the first sentence of `prompt.txt`. |
| `models` | `light` and `strong` model ids (routing below). |
| `usd_per_mtok` | Per model id, `[input, output, cache read, cache write]` in USD per million tokens. Look the prices up on the provider's pricing page on the day of the run; none are bundled because they change. Where long prompts have a higher rate, enter the higher rate, so the ledger errs on the high side. |

3. In a vault built before this feature, check that its `build_db.py` contains `cite_block`. If not, it ignores `cites` silently: replace it with the bundled script when the vault copy was never edited, otherwise copy over the parts that mention `cites`, `ROLES`, `인용` and `피인용`.

The script refuses to start while a value is missing.

For the budget talk, measure: run about 10 papers, read `spent` in the last output line, and tell the user the projected total before running the rest. The strong readings make up most of the cost, so a pilot that happens to hold only light ones underestimates it.

## Running

In the vault root:

```powershell
python _citations/cite_links.py run P001,P002,P003
python _citations/cite_links.py run
python build_db.py
```

The first line is the pilot (any ids), the second reads every paper that has no stored answer yet. Each step stores its result under `_citations/` (`text/`, `meta/`, `out/`), so an interrupted or repeated run pays only for what is missing. Papers without a PDF cannot be read, but they can be cited.

## How a link is decided

String matching alone is wrong in both directions, and a model alone invents entries, so the script uses three stages.

1. **Candidates (free).** Texts and titles are reduced to `a-z0-9` after Unicode normalization. Publisher PDFs print "fi" and "fl" as ligature characters, and title matching fails silently without the normalization. A candidate is the first 70 normalized characters of a DB title found in the text (`title`), two of three 30-character chunks of it found close together (`title~`: a typo or a spelling variant), or the DOI (`doi`). The cited paper's year may be at most the citing paper's year plus one. Candidates are not links: a phrase in the body, a publisher box such as "Articles you may be interested in", the paper's own title and part I/II/III titles all match, and a reference printed without a title never does.
2. **Model reading.** The system prompt is `prompt.txt` plus one catalog line per DB paper (`id | year | authors | title | venue | volume pages | doi`). It is identical for every call, so the API caches it. The user message is the full text of one citing paper with its candidates. Authors, volume and pages are in the catalog because some reference styles (APS, AIP) print no title; the script reads them from each first page with the light model. A paper goes to the strong model when its text is longer than about 60k tokens, a candidate is `title~` or `doi`, there are 8 or more candidates, or there is none; otherwise to the light model. Both run with adaptive thinking at high effort; in a pilot both tiers returned almost the same links. A PDF without a text layer (under 50 words per page) is sent as a PDF document to the strong model. The answer holds, per citation, the reference entry copied verbatim, the role, the context and the variant flag.
3. **Checks (`merge`, free).** A link stays only when its copied entry occurs in the citing paper's text (two of three 20-character chunks). The entry check is skipped when the matcher saw that pair itself, because OCR can garble an entry, and for scanned PDFs. A light answer that fails a check, or any answer that neither confirmed nor rejected an exact-title candidate, is read once more by the strong model. Each answer records the candidates it was shown, so a paper is read again when a paper added later creates a new candidate in its text. Contexts that came back in English are translated in one call.

The roles and the context language are Korean like the bundled template. To change them, edit `prompt.txt` and `ROLES` in `cite_links.py` and in the vault's `build_db.py`.

## Review before reporting

- `_citations/rejected.txt` lists the exact-title candidates the model rejected, with its reasons. Most are right (a body mention, a publisher box). Look for reasons that contradict the rejection: models have rejected a pair while writing that the paper is cited. Check those against the PDF.
- Output lines: `kept valid edges only` (a link failed a check after the re-read and was dropped), `UNPARSED after re-read`, `FAIL` (a call failed; run again), and `not read` / `not settled` in the last line.
- Hand decisions go into `_citations/overrides.json`, then `python _citations/cite_links.py merge` (no API call) and `python build_db.py`:

```json
{"edges": [
 {"from": "P010", "to": "P003", "action": "accept", "role": "기반", "context": "...", "ref": "[14] ..."},
 {"from": "P021", "to": "P008", "action": "reject"}
]}
```

- `cites` is rewritten from the stored answers and the overrides on every `run` and `merge`, so a correction made directly in the JSON or in a note does not last.
- Repeat `run` and `build_db.py` once. The same `spent`, an unchanged `00_candidates.json` and `canvas +0 cards +0 edges` show that nothing is pending.
- Write the decision into the `연결 관계` row of the decision table in the vault's `00_Guide.md`. The guide's `## 인용 관계` section already explains the notes and the update commands to later readers.

## Later changes

- **New paper:** add it as the guide says, then `run` and `build_db.py`. `run` reads the new paper and re-reads the papers in whose text the matcher finds it. A title-less reference to the new paper is found only by a fresh reading: delete `out/<id>.*.json` of the papers likely to cite it.
- **Removed paper:** `merge` drops the links to it.
- **Read a paper again:** delete its `out/<id>.*.json`, and `text/<id>.txt` as well when the PDF was replaced.

## Follow-up edges on the map (not bundled)

Citations can also replace a hand-made lineage. Check such a lineage against the citations before trusting it: in one DB many "base paper / derived paper" pairs assigned by hand had no citation behind them. The rules that worked there, for a script written for the vault:

- B is the base of A when A cites B and both carry the same research-line label (a `series` key the user assigns per paper). Without such a label every citation would become an edge.
- When two papers cite each other, the earlier one is the base; in the same year they get an undirected `related` pair.
- Hand-entered `related` pairs stay.
- `build_db.py` only adds canvas edges, so that script has to delete the edges that no longer match. This breaks the "nothing on the canvas is removed" behaviour, so tell the user first. Run it twice: the second run must change nothing.
