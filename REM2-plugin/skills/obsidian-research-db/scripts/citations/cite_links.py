"""Citation links: which DB papers does each DB paper list in its own reference list?

Usage, from the vault root (this folder is <vault>/_citations):
  python _citations/cite_links.py run [id,id,...]   read the papers that have no stored answer yet (only the listed
                                                    ids when given) and write `cites` into 00_candidates.json
  python _citations/cite_links.py merge             no API call: check the stored answers again, apply
                                                    overrides.json and write `cites`
Run build_db.py afterwards to show the links in the notes.

A string matcher proposes candidates, a model reads the full text of each citing paper and decides, and merge()
keeps a link only when the reference entry the model quoted occurs in that paper's own text.
Every step of `run` keeps its result, so a repeated run pays only for what is new:
  text/<id>.txt         text of each PDF in pdf/
  meta/<id>.json        author surnames, volume and pages from the first page, for the catalog
  out/<id>.<tier>.json  the model's answer for one citing paper (tier light or strong, see route())
  rejected.txt          exact-title candidates the model rejected, with its reasons, for review
  ledger.jsonl          cost of every call; calls stop at budget_usd (config.json)
"""
import base64
import concurrent.futures as cf
import functools
import json
import pathlib
import re
import sys
import unicodedata

import pymupdf

import api

HERE = pathlib.Path(__file__).resolve().parent
VAULT = HERE.parent
SRC = VAULT / "00_candidates.json"
TEXT, META, OUT = HERE / "text", HERE / "meta", HERE / "out"
ROLES = ("기반", "비교", "방법", "배경")  # the same roles as in build_db.py and prompt.txt
META_SYS = ("You extract bibliographic data from the first page text of a paper or thesis. Reply with JSON only: "
            '{"authors": ["Surname1", "Surname2", ...], "volume": "", "issue": "", "pages": ""}. '
            "authors: family names of all listed authors in order (max 8), romanized as printed. "
            "Leave a field empty when the text does not show it. Never guess.")
TRANSLATE_SYS = ("Translate each English sentence into one natural Korean sentence of at most 90 characters. Keep "
                 "technical terms, symbols, numbers and reference labels such as [14] as they are. Reply with a JSON "
                 "list of strings in the same order, nothing else.")


def extract_text(papers):
    """Write text/<id>.txt (pages joined by form feeds) for every paper whose PDF is in pdf/."""
    TEXT.mkdir(exist_ok=True)
    for p in papers:
        pdf, out = VAULT / "pdf" / p["filename"], TEXT / f"{p['id']}.txt"
        if pdf.exists() and not out.exists():
            try:
                with pymupdf.open(pdf) as doc:
                    out.write_text("\f".join(page.get_text() for page in doc), encoding="utf-8")
            except Exception as e:  # damaged or encrypted PDF: build_db.py reports it as well
                print(f"cannot read {p['filename']}: {e}")


@functools.lru_cache(maxsize=None)
def text(pid):
    """Text of a paper after NFKC (ligatures such as U+FB01 become plain letters); "" when it has no text file."""
    f = TEXT / f"{pid}.txt"
    return unicodedata.normalize("NFKC", f.read_text(encoding="utf-8")) if f.exists() else ""


def scanned(pid):
    """True for a PDF without a text layer: under 50 words per page (a stamped download notice stays below that)."""
    t = text(pid)
    return len(t.split()) < 50 * (t.count("\f") + 1)


def has_answer(pid):
    return (OUT / f"{pid}.light.json").exists() or (OUT / f"{pid}.strong.json").exists()


def parse(txt):
    """The first JSON object in a model answer, or None."""
    m = re.search(r"\{.*\}", txt, re.S)
    try:
        return json.JSONDecoder().raw_decode(m.group(0))[0] if m else None
    except ValueError:
        return None


def read_meta(citing, cfg):
    """Write meta/<id>.json. A reference printed without a title can only be matched by author, volume and pages."""
    META.mkdir(exist_ok=True)

    def one(p):
        user = (f"Known: title={p['title']!r}, year={p['year']}, venue={p['venue_abbrev']!r}\n\n"
                f"First page text:\n{text(p['id'])[:5000]}")
        txt, _ = api.call(cfg["models"]["light"], META_SYS, user, max_tokens=4000, effort="low", tag=f"meta {p['id']}")
        (META / f"{p['id']}.json").write_text(json.dumps(parse(txt) or {}, ensure_ascii=False), encoding="utf-8")

    todo = [p for p in citing if not scanned(p["id"]) and not (META / f"{p['id']}.json").exists()]
    with cf.ThreadPoolExecutor(8) as ex:
        list(ex.map(one, todo))


def system_prompt(papers, cfg):
    """Instructions plus one catalog line per DB paper. It is the same for every call, so the API caches it."""
    def line(p):
        f = META / f"{p['id']}.json"
        m = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        names = m.get("authors") if isinstance(m.get("authors"), list) else []
        authors = p.get("authors") or "; ".join(map(str, names[:4])) or "?"
        vp = " ".join(str(m[k]) for k in ("volume", "pages") if m.get(k))
        return f"{p['id']} | {p['year']} | {authors} | {p['title']} | {p['venue_abbrev']} | {vp} | {p.get('doi', '')}"

    return ((HERE / "prompt.txt").read_text(encoding="utf-8").replace("{domain}", cfg["domain"])
            + "\n\nDB CATALOG (id | year | authors | title | venue | volume pages | doi):\n"
            + "\n".join(line(p) for p in papers))


def norm_map(s):
    """s reduced to a-z0-9 (accents decomposed by NFKD) and, for each kept character, its index in s."""
    out, idx = [], []
    for i, ch in enumerate(s):
        for c in (ch if ch.isascii() else unicodedata.normalize("NFKD", ch)).lower():
            if c.isascii() and c.isalnum():
                out.append(c)
                idx.append(i)
    return "".join(out), idx


def keys(title):
    """Normalized title and three 30-character chunks (start, middle, end); under 40 characters there are no chunks."""
    n, _ = norm_map(title)
    if len(n) < 40:
        return n, []
    return n, [n[:30], n[len(n) // 2 - 15:len(n) // 2 + 15], n[-30:]]


def find_candidates(papers):
    """{citing id: {cited id: {"how", "snip"}}}: DB titles and DOIs found anywhere in each citing paper's text.
    how is "title" (the first 70 normalized characters of the title, or all of a title under 40), "title~" (two of
    the three chunks close together: a typo or a variant spelling) or "doi".
    These are candidates only. A phrase in the body, a publisher's "related articles" box and part I/II titles match
    too, and a reference printed without a title never matches, so a model decides (read_one)."""
    K = {p["id"]: keys(p["title"]) for p in papers}
    cand = {}
    for p in papers:
        t = text(p["id"])
        nt, idx = norm_map(t)
        low = t.lower().replace(" ", "")
        hits = {}
        for q in papers:
            if q is p or q["year"] > p["year"] + 1:  # a reference is not newer than the paper that lists it
                continue
            full, chunks = K[q["id"]]
            pos, how = -1, None
            if chunks:
                found = [f for f in (nt.find(c) for c in chunks) if f >= 0]
                if nt.find(full[:70]) >= 0:
                    pos, how = nt.find(full[:70]), "title"
                elif len(found) >= 2 and max(found) - min(found) < len(full) + 60:
                    pos, how = min(found), "title~"
            elif len(full) >= 20 and nt.find(full) >= 0:
                pos, how = nt.find(full), "title"
            if how is None and q.get("doi") and q["doi"].lower() in low:
                how = "doi"
            if how:
                at = idx[pos] if pos >= 0 else None
                snip = t[max(0, at - 160):at + 220].replace("\n", " ") if at is not None else ""
                hits[q["id"]] = {"how": how, "snip": snip}
        cand[p["id"]] = hits
    return cand


def route(pid, cand):
    """Tier for a first reading. Strong when a link is easy to miss or to get wrong: a text over about 60k tokens
    (4 characters per token), a fuzzy or DOI-only candidate, 8 or more candidates, or no candidate at all."""
    c = cand.get(pid, {})
    hard = len(text(pid)) // 4 > 60000 or any(h["how"] != "title" for h in c.values()) or len(c) >= 8 or not c
    return "strong" if hard else "light"


def read_one(p, tier, ctx, redo=False):
    """Ask one model which catalog papers p lists as references; store the answer as out/<id>.<tier>.json."""
    sysprompt, cand, cfg = ctx
    pid = p["id"]
    head = f"CITING PAPER: {pid} | {p['year']} | {p['title']} | {p['venue_abbrev']}\n\n"
    is_scan = scanned(pid)
    if is_scan:  # no text layer: the model reads the PDF pages themselves
        pdf = base64.b64encode((VAULT / "pdf" / p["filename"]).read_bytes()).decode()
        user = [{"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": pdf}},
                {"type": "text", "text": head + "STRING-MATCHER CANDIDATES: - (none, the PDF has no text layer)\n\n"
                 "The full citing paper is the attached PDF (scanned pages). Copy ref_entry as printed on the page."}]
    else:
        lines = [f"- {k} ({h['how']}): ...{h['snip'][60:330]}..." for k, h in cand.get(pid, {}).items()]
        user = (head + "STRING-MATCHER CANDIDATES (confirm or reject each; also find missed ones):\n"
                + "\n".join(lines or ["- (none)"])
                + "\n\nFULL TEXT OF THE CITING PAPER (pages separated by form feeds):\n" + text(pid))
    txt, res = api.call(cfg["models"][tier], sysprompt, user, max_tokens=32000, effort="high", tag=f"cite {pid}")
    d = parse(txt)
    OUT.mkdir(exist_ok=True)
    (OUT / f"{pid}.{tier}.json").write_text(json.dumps(
        {"model": cfg["models"][tier], "stop": res.get("stop_reason"), "usage": res["usage"], "result": d,
         "raw": None if d else txt, "redo": redo, "scanned": is_scan, "shown": sorted(cand.get(pid, {}))},
        ensure_ascii=False, indent=1), encoding="utf-8")
    if tier == "strong":  # a strong answer replaces the light one
        (OUT / f"{pid}.light.json").unlink(missing_ok=True)


def read(jobs, ctx, redo=False):
    """read_one for every (paper, tier). The first call of each tier runs alone: it fills the prompt cache that the
    parallel calls then reuse, and a wrong key, model id or workspace stops the run before anything else is spent."""
    jobs = sorted(jobs, key=lambda j: scanned(j[0]["id"]))  # a scanned PDF can be refused for its size: never first
    first = {}
    for p, tier in jobs:
        first.setdefault(tier, p)
    for tier, p in first.items():
        read_one(p, tier, ctx, redo)
    with cf.ThreadPoolExecutor(8) as ex:
        futs = {ex.submit(read_one, p, tier, ctx, redo): p["id"] for p, tier in jobs if first[tier] is not p}
        for fu in cf.as_completed(futs):
            try:
                fu.result()
            except Exception as e:  # one failed paper does not stop the others; it stays unread or unsettled
                print("FAIL", futs[fu], e, flush=True)


def norm(s):
    return re.sub(r"[^a-z0-9]+", "", unicodedata.normalize("NFKD", s).lower())


def in_text(entry, nt):
    """True when the quoted reference entry occurs in the normalized text nt: two of its three 20-character chunks
    (start, middle, end), or all of an entry shorter than 45 characters."""
    n = re.sub(r"^\d+", "", norm(entry))  # a leading reference number may be printed apart from the entry
    if len(n) < 12:
        return False
    if len(n) < 45:
        return n in nt
    k = 20
    return sum(c in nt for c in (n[:k], n[len(n) // 2 - k // 2:len(n) // 2 + k // 2], n[-k:])) >= 2


def check(p, r, cand, by, is_scan):
    """Links of one stored answer that hold, and the problems that make the paper worth a strong re-read.
    A scanned PDF has no text layer, so its reference entries cannot be checked against text."""
    pid = p["id"]
    nt = norm(text(pid))
    edges, problems = {}, []
    for c in r.get("citations", []):
        q = by.get(c.get("id"))
        if q is None:  # not in the DB (any more): no link, and no reason to read the paper again
            continue
        if q is p:
            problems.append("lists itself")
        elif q["year"] > p["year"] + (3 if c.get("variant") else 1):
            problems.append(f"{q['id']} newer than citing paper")
        # the string matcher saw the title or DOI in the text, which holds even when OCR garbles the entry
        elif not is_scan and q["id"] not in cand.get(pid, {}) and not in_text(c.get("ref_entry", ""), nt):
            problems.append(f"{q['id']} entry not in text")
        else:
            if c.get("role") not in ROLES:
                c["role"] = "배경"
            old = edges.get(q["id"])
            if old is None or (old.get("variant") and not c.get("variant")):  # same id twice: keep the non-variant
                edges[q["id"]] = c
    handled = set(edges) | {x.get("id") for x in r.get("rejected", [])}
    missed = [k for k, h in cand.get(pid, {}).items() if h["how"] == "title" and k not in handled]
    if missed:
        problems.append(f"exact-title candidates ignored {missed}")
    return edges, problems


def merge(papers, cand, log=True):
    """Check every stored answer and apply overrides.json.
    Returns ({citing id: [edge, ...]} for the settled papers, [ids worth a strong re-read])."""
    say = print if log else (lambda *a: None)
    by = {p["id"]: p for p in papers}
    final, redo, rejected = {}, [], []
    for p in papers:
        pid = p["id"]
        tier = next((t for t in ("strong", "light") if (OUT / f"{pid}.{t}.json").exists()), None)
        if tier is None:
            continue  # not read yet: no PDF, a failed call, or outside the ids of a partial run
        d = json.loads((OUT / f"{pid}.{tier}.json").read_text(encoding="utf-8"))
        usable = d["result"] is not None and d["stop"] != "max_tokens"
        if usable:
            try:
                edges, problems = check(p, d["result"], cand, by, d["scanned"])
            except (AttributeError, TypeError):  # JSON, but not in the shape the prompt asks for
                usable = False
        if not usable:
            if d["redo"]:  # one re-read is paid for automatically; a second one is the user's decision
                say(f"UNPARSED after re-read: {pid} keeps its old links (delete out/{pid}.strong.json to read it again)")
            else:
                redo.append(pid)
            continue
        ignored = any(x.startswith("exact-title") for x in problems)
        # a re-read settles a paper, until the matcher finds a candidate that reading did not see (a new DB paper)
        unseen = set(cand.get(pid, {})) - set(d["shown"])
        if (problems and not d["redo"] and (tier == "light" or ignored)) or unseen:
            redo.append(pid)
            say("re-read", pid, tier, problems or f"new candidates {sorted(unseen)}")
            continue
        if problems:
            say("kept valid edges only", pid, tier, problems)
        final[pid] = [{"id": k, "role": c["role"], "context": c.get("context", ""), "ref": c.get("ref_entry", ""),
                       **({"variant": True} if c.get("variant") else {}),
                       "how": cand.get(pid, {}).get(k, {}).get("how", "llm")} for k, c in edges.items()]
        rejected += [(pid, x["id"], x.get("reason", "")) for x in d["result"].get("rejected", [])
                     if cand.get(pid, {}).get(x.get("id"), {}).get("how") == "title"]
    f = HERE / "overrides.json"
    for o in json.loads(f.read_text(encoding="utf-8"))["edges"] if f.exists() else []:
        if o["from"] not in by or o["to"] not in by:
            say("override skipped, id not in the DB:", o["from"], "->", o["to"])
            continue
        edges = [e for e in final.get(o["from"], by[o["from"]].get("cites", [])) if e["id"] != o["to"]]
        if o["action"] == "accept":
            snip = cand.get(o["from"], {}).get(o["to"], {}).get("snip", "")
            edges.append({"id": o["to"], "role": o.get("role", "배경"), "context": o.get("context", ""),
                          "ref": o.get("ref", snip), **({"variant": True} if o.get("variant") else {}), "how": "manual"})
        final[o["from"]] = edges
    if log:
        open_ = [f"{a} -> {b}: {why}" for a, b, why in rejected if b not in {e["id"] for e in final[a]}]
        (HERE / "rejected.txt").write_text("\n".join(open_) + "\n", encoding="utf-8")
        print(f"exact-title candidates the model rejected: {len(open_)} (reasons in _citations/rejected.txt)")
    return final, redo


def translate(cfg):
    """Contexts that came back without Hangul are translated in place in out/*.json, once per answer file."""
    todo = []  # (file, citation index, text)
    for f in sorted(OUT.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if not d.get("translated"):
            todo += [(f, i, c["context"]) for i, c in enumerate((d["result"] or {}).get("citations", []))
                     if isinstance(c, dict) and c.get("context") and not re.search(r"[가-힣]", c["context"])]
    if not todo:
        return
    txt, _ = api.call(cfg["models"]["strong"], TRANSLATE_SYS, json.dumps([t for _, _, t in todo], ensure_ascii=False),
                      max_tokens=16000, effort="medium", tag="translate contexts")
    m = re.search(r"\[.*\]", txt, re.S)
    try:
        ko = json.loads(m.group(0)) if m else []
    except ValueError:
        ko = []
    if len(ko) != len(todo):
        print(f"{len(todo)} contexts stay in English: the translation returned {len(ko)} items")
        return
    for (f, i, _), k in zip(todo, ko):
        d = json.loads(f.read_text(encoding="utf-8"))
        d["result"]["citations"][i]["context"] = k
        d["translated"] = True
        f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def write(data, final):
    """Put the settled papers' edges into 00_candidates.json as `cites`. A paper that is not settled keeps the list
    it has, and links to a paper that is no longer in the DB are dropped. The file is rewritten only on a change."""
    year = {p["id"]: p["year"] for p in data["papers"]}
    before = json.dumps(data, ensure_ascii=False)
    for p in data["papers"]:
        edges = [e for e in final.get(p["id"], p.get("cites", [])) if e["id"] in year]
        if edges:
            p["cites"] = sorted(edges, key=lambda e: (ROLES.index(e["role"]), year[e["id"]], e["id"]))
        else:
            p.pop("cites", None)
    if json.dumps(data, ensure_ascii=False) != before:
        SRC.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main(cmd, ids=None):
    data = json.loads(SRC.read_text(encoding="utf-8"))
    papers = data["papers"]
    by = {p["id"]: p for p in papers}
    extract_text(papers)
    citing = [p for p in papers if (TEXT / f"{p['id']}.txt").exists()]
    cand = find_candidates(papers)
    if cmd == "run":
        cfg = api.settings()
        read_meta(citing, cfg)
        ctx = (system_prompt(papers, cfg), cand, cfg)
        todo = [p for p in citing if (ids is None or p["id"] in ids) and not has_answer(p["id"])]
        read([(p, "strong" if scanned(p["id"]) else route(p["id"], cand)) for p in todo], ctx)
        redo = merge(papers, cand, log=False)[1]
        read([(by[i], "strong") for i in redo], ctx, redo=True)
        translate(cfg)
    final, redo = merge(papers, cand)
    write(data, final)
    print(f"papers with text {len(citing)} of {len(papers)}, links {sum(len(p.get('cites', [])) for p in papers)}, "
          f"not read {[p['id'] for p in citing if not has_answer(p['id'])]}, not settled {redo}, "
          f"spent {api.spent():.2f} USD")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # cp949 consoles cannot print every character
    if len(sys.argv) < 2 or sys.argv[1] not in ("run", "merge"):
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2].split(",") if len(sys.argv) > 2 else None)
