"""Self-test for build_db.py: build a throwaway vault from the template with synthetic PDFs,
run the generator twice, and check notes, covers, Base, canvas groups/edges, and that user edits survive.
Then run citations/cite_links.py on a second vault with a stand-in for the API (no key, no network, no cost).

Usage: python selftest.py        (needs: pip install pymupdf pyyaml)
"""
import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

import pymupdf
import yaml

HERE = pathlib.Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "assets" / "template"


def make_pdf(path, colors, lines=()):
    """One page with a title line, one two-tone raster figure per colour, and the given text lines."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Synthetic paper", fontsize=14)
    assert page.insert_textbox(pymupdf.Rect(72, 90, 540, 800), "\n".join(lines), fontsize=8) >= 0
    for i, c in enumerate(colors):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 160, 120), False)
        pix.set_rect(pix.irect, c)
        pix.set_rect(pymupdf.IRect(0, 0, 80, 60), tuple(255 - v for v in c))
        page.insert_image(pymupdf.Rect(72, 120 + i * 260, 392, 360 + i * 260), pixmap=pix)
    doc.save(path)


def paper(pid, tracks, filename, **extra):
    return {"id": pid, "title": f"Title {pid}", "authors": "Kim, Lee", "year": 2020 + int(pid[1:]),
            "venue_abbrev": "ICRA", "tracks": tracks, "tier": 2, "doi": "", "landing_url": "",
            "filename": filename, "status": "대기", **extra}


def run(vault, ok=True):
    r = subprocess.run([sys.executable, str(vault / "build_db.py")], capture_output=True, text=True,
                       encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert (r.returncode == 0) == ok, r.stdout + r.stderr
    return r.stdout + r.stderr


def front(note):
    return yaml.safe_load(note.read_text(encoding="utf-8").split("---\n")[1])


def citations(vault):
    """cite_links.py end to end. The stand-in model confirms every matcher candidate and also returns one entry
    that is not in the text, so the checks in merge() have something to reject."""
    titles = {"P001": "A Highly Efficient Tactile Sensor Design for Robotic Hands and Grippers",
              "P002": "Learning Contact Rich Manipulation With a Vision Based Tactile Fingertip",
              "P003": "Slip Detection for Multi Fingered Hands Using High Speed Tactile Feedback",
              "P004": "A Survey of Tactile Sensing Technologies for Dexterous Robot Manipulation",
              "P005": "Whole Body Control of Legged Robots Over Rough Terrain With Proprioception",
              "P006": "A Paper That No Reference List in This Test Database Ever Mentions at All",
              "P007": "An Old Scanned Report on Pneumatic Grippers Without Any Text Layer in It",
              "P008": "Force Estimation From Fingertip Deformation Images With a Compact Network"}
    years = {"P001": 2019, "P002": 2021, "P003": 2022, "P004": 2020, "P005": 2018, "P006": 2017, "P007": 2023}
    # reference entries as printed: citing id -> cited id -> entry. P005 is printed without its title, and P003's
    # text spells "Efficient" with the fi ligature, as publisher PDFs do.
    refs = {"P002": {"P001": f"[6] Kim, Lee, {titles['P001']}, ICRA, 2019.",
                     "P004": f"[7] Park, {titles['P004']}, IROS, 2020.",
                     "P005": "[8] J. Choi and M. Han, Int. J. Robot. Res. 37, 1021-1043 (2018).",
                     "P008": f"[10] Yoon, {titles['P008']}, RSS, 2021."},  # P008 joins the DB later
            "P003": {"P001": f"[3] Kim and Lee, {titles['P001'].replace('fi', chr(0xFB01))}, 2019."},
            "P007": {"P001": "[2] Kim, Lee, entry read from the scanned page, 2019."}}
    fabricated = {"id": "P006", "ref_entry": "[9] Seo, An Entry the Model Made Up and No Page of This Paper Prints.",
                  "role": "기반", "context": "지어낸 항목"}
    body = ["word " * 80]

    shutil.copytree(TEMPLATE, vault)
    shutil.copy(HERE / "build_db.py", vault)
    shutil.copytree(HERE / "citations", vault / "_citations", ignore=shutil.ignore_patterns("__pycache__"))
    cdir = vault / "_citations"
    conf = json.loads((cdir / "config.json").read_text(encoding="utf-8"))
    conf.update(api_key_env="CITE_SELFTEST_KEY", budget_usd=1, domain="tactile sensing",
                usd_per_mtok={m: [2, 10, 0.5, 4] for m in conf["models"].values()})
    (cdir / "config.json").write_text(json.dumps(conf), encoding="utf-8")
    os.environ["CITE_SELFTEST_KEY"] = "not a key: api.call is replaced below"
    cfg = vault / "00_candidates.json"
    data = json.loads(cfg.read_text(encoding="utf-8"))
    data["papers"] = [paper(i, ["A"], f"{y}_ICRA_{i}.pdf", title=titles[i], year=y, authors="")
                      for i, y in years.items()]  # no paper has a `related` key; P004 to P006 have no PDF
    cfg.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (vault / "pdf").mkdir()
    make_pdf(vault / "pdf" / "2019_ICRA_P001.pdf", [(200, 40, 40)], body)
    make_pdf(vault / "pdf" / "2021_ICRA_P002.pdf", [], body + list(refs["P002"].values()))
    make_pdf(vault / "pdf" / "2023_ICRA_P007.pdf", [(40, 40, 200)])  # an image and a title only: no text layer
    (cdir / "text").mkdir()  # P003: text as extracted elsewhere, because the built-in PDF font has no ligature glyph
    (cdir / "text" / "P003.txt").write_text("\n".join(body + list(refs["P003"].values())), encoding="utf-8")

    sys.path.insert(0, str(cdir))
    import api
    import cite_links
    calls = []

    def model(name, system, user, max_tokens=16000, effort="high", tag=""):
        calls.append(tag)
        res = {"usage": {"input_tokens": 1, "output_tokens": 1}, "stop_reason": "end_turn"}
        if tag.startswith("meta"):
            return '{"authors": ["Kim", "Lee"], "volume": 7, "issue": "", "pages": "1-8"}', res
        if tag.startswith("translate"):
            return json.dumps(["설계를 이어받았다"] * len(json.loads(user)), ensure_ascii=False), res
        pid = tag.split()[1]
        assert "papers on tactile sensing." in system and f"\n{pid} | " in system, system[:300]
        assert isinstance(user, list) == (pid == "P007"), pid
        if pid == "P007":  # scanned PDF: the pages travel as a document block
            assert user[0]["type"] == "document" and user[0]["source"]["data"]
        elif pid in ("P002", "P003"):
            assert "- P001 (title): " in user, user[:600]  # the matcher saw the title, ligature or not
        found = [{"id": k, "ref_entry": e, "role": "기반", "context": "Extends it." if pid == "P003" else "설계를 확장"}
                 for k, e in refs.get(pid, {}).items() if f"\n{k} | " in system]
        return json.dumps({"citations": found + [fabricated] * (pid == "P002"), "rejected": [], "note": ""},
                          ensure_ascii=False), res

    api.call = model
    assert abs(api.cost([2, 10, 0.5, 4], {"input_tokens": 1e6, "output_tokens": 5e5, "cache_read_input_tokens": 2e6,
                                          "cache_creation_input_tokens": 1e6}) - 12) < 1e-9

    def links(*args):
        with contextlib.redirect_stdout(io.StringIO()) as log:
            cite_links.main(*args)
        assert "FAIL" not in log.getvalue(), log.getvalue()
        return log.getvalue()

    def cites():
        return {p["id"]: [(c["id"], c["how"]) for c in p.get("cites", [])]
                for p in json.loads(cfg.read_text(encoding="utf-8"))["papers"]}

    assert "kept valid edges only P002 strong" in links("run")
    got = cites()
    # P002: the title-less entry is found by the model alone, the made-up entry is dropped; order is year, then id
    assert got["P002"] == [("P005", "llm"), ("P001", "title"), ("P004", "title")], got
    assert got["P003"] == [("P001", "title")] and got["P007"] == [("P001", "llm")] and not got["P001"], got
    assert (cdir / "out" / "P002.strong.json").exists() and not (cdir / "out" / "P002.light.json").exists()
    p3 = next(p for p in json.loads(cfg.read_text(encoding="utf-8"))["papers"] if p["id"] == "P003")
    assert p3["cites"][0]["context"] == "설계를 이어받았다", p3  # the English context was translated
    assert calls.count("cite P002") == 2 and not any("P004" in c for c in calls), calls  # one re-read; no PDF, no call

    # nothing new: no call, no change
    n, before = len(calls), cfg.read_bytes()
    links("run")
    assert len(calls) == n and cfg.read_bytes() == before, calls[n:]

    # a paper added later: the paper that lists it is read again, once, although a re-read had settled it
    data = json.loads(cfg.read_text(encoding="utf-8"))
    data["papers"].append(paper("P008", ["A"], "2021_ICRA_P008.pdf", title=titles["P008"], year=2021))
    cfg.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    links("run")
    assert calls[n:] == ["cite P002"] and cites()["P002"][3] == ("P008", "title"), (calls[n:], cites())

    # hand decisions, a paper removed from the DB, and lost answers (those papers keep the links they have): no call
    (cdir / "overrides.json").write_text(json.dumps({"edges": [
        {"from": "P002", "to": "P004", "action": "reject"},
        {"from": "P003", "to": "P004", "action": "accept", "role": "비교", "context": "비교 대상"}]}), encoding="utf-8")
    data = json.loads(cfg.read_text(encoding="utf-8"))
    data["papers"] = [p for p in data["papers"] if p["id"] != "P005"]
    cfg.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (cdir / "out" / "P002.strong.json").unlink()
    (cdir / "out" / "P007.strong.json").unlink()
    n = len(calls)
    assert "not read ['P002', 'P007']" in links("merge")
    got = cites()
    assert got["P002"] == [("P001", "title"), ("P008", "title")] and ("P004", "manual") in got["P003"], got
    assert len(calls) == n

    run(vault)  # the generator accepts what the pipeline wrote
    cited = front(vault / "detail" / "DB_2019_ICRA_P001.md")["피인용"]
    assert cited == ["[[DB_2021_ICRA_P002]]", "[[DB_2022_ICRA_P003]]", "[[DB_2023_ICRA_P007]]"], cited
    assert "> - \\[6] Kim, Lee, A Highly" in (vault / "detail" / "DB_2021_ICRA_P002.md").read_text(encoding="utf-8")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        vault = pathlib.Path(tmp) / "TestDB"
        shutil.copytree(TEMPLATE, vault)
        shutil.copy(HERE / "build_db.py", vault)
        cfg = vault / "00_candidates.json"
        data = json.loads(cfg.read_text(encoding="utf-8"))
        data["papers"] = [
            paper("P001", ["A"], "2021_ICRA_Alpha.pdf"),
            paper("P002", ["A", "C"], "2022_ICRA_Beta.pdf", related=["P001"], reason="r", key_numbers="1 ms",
                  cites=[{"id": "P001", "role": "기반", "context": "설계를 확장", "ref": "[6] Kim,  Title P001, 2021."}]),
            paper("P003", ["B"], "2023_ICRA_Gamma.pdf"),  # list-only: no PDF
        ]
        cfg.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        make_pdf(vault / "2021_ICRA_Alpha.pdf", [(200, 40, 40)])  # dropped in the vault root
        (vault / "pdf").mkdir()
        make_pdf(vault / "pdf" / "2022_ICRA_Beta.pdf", [(40, 200, 40), (40, 40, 200)])

        out = run(vault)
        assert "notes 3, covers 2, canvas +2 cards +1 edges" in out, out
        assert (vault / "pdf" / "2021_ICRA_Alpha.pdf").exists() and not (vault / "2021_ICRA_Alpha.pdf").exists()

        beta = vault / "detail" / "DB_2022_ICRA_Beta.md"
        fm = front(beta)
        assert fm["status"] == "다운로드 완료" and fm["hw"] == [1, 2], fm
        assert fm["related"] == ["[[DB_2021_ICRA_Alpha]]"] and fm["cover"] == "[[DB_2022_ICRA_Beta_cover.jpg]]", fm
        assert "[!info]-" in beta.read_text(encoding="utf-8")
        gamma = front(vault / "detail" / "DB_2023_ICRA_Gamma.md")
        assert gamma["status"] == "대기" and "cover" not in gamma, gamma

        # `cites`: a link property on both papers, a callout in both notes, nothing on a paper without links
        alpha = vault / "detail" / "DB_2021_ICRA_Alpha.md"
        assert fm["인용"] == ["[[DB_2021_ICRA_Alpha]]"] and "피인용" not in fm, fm
        assert front(alpha)["피인용"] == ["[[DB_2022_ICRA_Beta]]"] and "인용" not in front(alpha)
        text = beta.read_text(encoding="utf-8")
        assert "> [!abstract]+ 인용 관계 · 인용 1 · 피인용 0" in text, text
        assert "> - 기반 · [[DB_2021_ICRA_Alpha|2021 · Title P001]] — 설계를 확장" in text, text
        assert "> - \\[6] Kim, Title P001, 2021." in text, text  # "- [6]" would render as a checkbox
        assert "인용 0 · 피인용 1" in alpha.read_text(encoding="utf-8")
        assert not {"인용", "피인용"} & set(gamma)
        assert "[!abstract]" not in (vault / "detail" / "DB_2023_ICRA_Gamma.md").read_text(encoding="utf-8")
        cover = vault / "img" / "DB_2022_ICRA_Beta_cover.jpg"
        width_two = pymupdf.Pixmap(str(cover)).width

        base = yaml.safe_load((vault / "00_Database.base").read_text(encoding="utf-8"))
        views = [v["name"] for v in base["views"]]
        assert views[0] == "그림 갤러리" and views[-1] == "전체 목록", views
        assert [v.split(":")[0] for v in views[1:-1]] == ["트랙 C", "트랙 B", "트랙 A"], views

        canvas = json.loads((vault / "00_Map.canvas").read_text(encoding="utf-8"))
        groups = {n["label"][0]: n for n in canvas["nodes"] if n["type"] == "group"}
        cards = {n["file"]: n for n in canvas["nodes"] if n["type"] == "file"}
        assert set(groups) == {"A", "C"}, groups  # P003 has no cover, so no B group yet
        b, g = cards["detail/DB_2022_ICRA_Beta.md"], groups["C"]  # tracks A+C -> C is listed first
        assert g["x"] <= b["x"] and b["x"] + b["width"] <= g["x"] + g["width"]
        assert g["y"] <= b["y"] and b["y"] + b["height"] <= g["y"] + g["height"]
        assert len(canvas["edges"]) == 1

        # user edits: keep one figure and add a memo; both must survive the re-run
        text = beta.read_text(encoding="utf-8")
        edited = text.replace(yaml.safe_dump({"hw": [1, 2]}), yaml.safe_dump({"hw": [2]})) + "내 메모\n"
        assert edited != text + "내 메모\n", "hw block not found"
        beta.write_text(edited, encoding="utf-8")
        canvas_before = (vault / "00_Map.canvas").read_bytes()
        out = run(vault)
        assert "canvas +0 cards +0 edges" in out, out
        assert front(beta)["hw"] == [2] and beta.read_text(encoding="utf-8").endswith("내 메모\n")
        assert pymupdf.Pixmap(str(cover)).width < width_two
        assert (vault / "00_Map.canvas").read_bytes() == canvas_before

        # group C moved beside group A, level with A's bottom edge, must stay put when A gains a row
        canvas = json.loads(canvas_before)
        groups = {n["label"][0]: n for n in canvas["nodes"] if n["type"] == "group"}
        ga, gc = groups["A"], groups["C"]
        beside = [gc, next(n for n in canvas["nodes"] if n.get("file") == "detail/DB_2022_ICRA_Beta.md")]
        dx, dy = ga["x"] + ga["width"] + 200 - gc["x"], ga["y"] + ga["height"] - gc["y"]
        for n in beside:
            n["x"] += dx
            n["y"] += dy
        (vault / "00_Map.canvas").write_text(json.dumps(canvas), encoding="utf-8")
        for i in range(4, 9):  # five more A papers: six cards need a second row
            data["papers"].append(paper(f"P00{i}", ["A"], f"202{i}_ICRA_A{i}.pdf"))
            make_pdf(vault / "pdf" / f"202{i}_ICRA_A{i}.pdf", [(30 * i, 90, 160)])
        cfg.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        assert "canvas +5 cards" in run(vault)
        after = {n["id"]: n for n in json.loads((vault / "00_Map.canvas").read_text(encoding="utf-8"))["nodes"]}
        assert after[ga["id"]]["height"] > ga["height"]
        assert [(after[n["id"]]["x"], after[n["id"]]["y"]) for n in beside] == [(n["x"], n["y"]) for n in beside]

        # a PDF that cannot be opened is reported with a non-zero exit, after every note is written
        data["papers"].append(paper("P009", ["B"], "2029_ICRA_Broken.pdf"))
        (vault / "pdf" / "2029_ICRA_Broken.pdf").write_bytes(b"not a pdf")
        cfg.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        out = run(vault, ok=False)
        assert "notes 9, covers 7" in out and "2029_ICRA_Broken.pdf: " in out, out
        assert "수동 크롭 필요" not in out, out  # listed once, as unreadable, not as needing a crop
        assert "cover" not in front(vault / "detail" / "DB_2029_ICRA_Broken.md")
        (vault / "pdf" / "2029_ICRA_Broken.pdf").unlink()
        assert "notes 9, covers 7" in run(vault)

        # bad input stops before writing anything
        before = beta.read_bytes()
        data["papers"][2]["tracks"] = ["Z"]
        data["papers"][1]["cites"] = [{"id": "P999", "role": "기반"}, {"id": "P001", "role": "핵심"}, "P001"]
        cfg.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        out = run(vault, ok=False)
        assert "track 'Z'" in out and out.count("cites entry needs") == 3, out
        assert beta.read_bytes() == before
        citations(pathlib.Path(tmp) / "CiteDB")
    print("selftest passed")


if __name__ == "__main__":
    main()
