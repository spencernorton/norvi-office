#!/usr/bin/env python3
"""Generate the Norvi templates through UNO in a private headless LibreOffice.

    python3 make_templates.py --out DIR --scratch DIR [--port N]

Writes, under --out:
    templates/Norvi/Report.ott Letter.ott Brief.ott Budget.ots Aurora.otp Paper.otp Studio.otp
    defaults/writer.ott calc.ots impress.otp   (what File > New opens)

Every document is fictional. Fonts must be resolvable by LibreOffice when this
runs; missing ones fall back silently, so run it with the pack's fonts visible.
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lab  # noqa: E402
import writer_templates as wt  # noqa: E402
import calc_templates as ct  # noqa: E402
import impress_templates as it  # noqa: E402

WRITER = (("Report", wt.build_report), ("Letter", wt.build_letter), ("Brief", wt.build_memo))
DECKS = ("Aurora", "Paper", "Studio")


def save_template(session, doc, path, kind):
    path.parent.mkdir(parents=True, exist_ok=True)
    session.save(doc, path, {"writer": "writer8_template", "calc": "calc8_template",
                             "impress": "impress8_template"}[kind])


def generate(out, scratch, port=2250):
    out = Path(out)
    group = out / "templates" / "Norvi"
    defaults = out / "defaults"
    with lab.Session(Path(scratch) / "profile-templates", port) as lo:
        for name, build in WRITER:
            doc = lo.new("writer")
            build(doc)
            save_template(lo, doc, group / (name + ".ott"), "writer")
            doc.close(True)
        doc = lo.new("calc")
        ct.build_budget(doc, lo.ctx)
        save_template(lo, doc, group / "Budget.ots", "calc")
        doc.close(True)
        for deck in DECKS:
            doc = lo.new("impress")
            it.build_deck(doc, deck)
            save_template(lo, doc, group / (deck + ".otp"), "impress")
            doc.close(True)
        # defaults: styles only, no sample content
        doc = lo.new("writer")
        wt.style_writer(doc)
        wt.style_pages(doc, footer_text="")
        save_template(lo, doc, defaults / "writer.ott", "writer")
        doc.close(True)
        doc = lo.new("calc")
        import table_styles
        table_styles.install_calc_autoformats(lo.ctx, doc=doc)
        table_styles.install_cell_styles(doc)
        save_template(lo, doc, defaults / "calc.ots", "calc")
        doc.close(True)
        doc = lo.new("impress")
        deck, masters = it.build_masters(doc, "Paper")
        page = doc.DrawPages.getByIndex(0)
        page.MasterPage = masters["Content"]
        page.Layout = 1
        save_template(lo, doc, defaults / "impress.otp", "impress")
        doc.close(True)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--port", type=int, default=2250)
    args = parser.parse_args()
    print(generate(args.out, args.scratch, args.port))
