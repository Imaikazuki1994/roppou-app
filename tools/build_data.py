"""data/laws/ の e-Gov データから、アプリ用の軽いデータ app/data/ を作る。

使い方:  python tools/build_data.py
  1. 各法令を表示順の行に平らにする（linkparse.flatten）
  2. 引用を読み取り、行き先が実在するものだけを本文にリンクとして埋め込む
  3. app/data/<法令ID>.json と、一覧 app/data/index.json を書き出す

アプリ用データの形（配列にして軽くしている）:
  {"id", "title", "num"(法令番号), "enf"(施行日), "fetched"(取得日), "rows": [[種類, 条, 項, 号, 見出し, 条見出し, 本文, 深さ], ...]}
  種類: h=編章節 a=条 p=項 i=号 s=号の細分 n=表など
  本文中のリンク: \u0001法令ID|条|項|号\u0002見える文字\u0003
"""
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import linkparse as lp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "data"
KIND = {"heading": "h", "article": "a", "para": "p", "item": "i", "sub": "s", "note": "n"}
GROUPS = [("相続税", ["相続税法"]), ("国税通則", ["国税通則法"]), ("所得税", ["所得税法"]),
          ("租税特別措置", ["租税特別措置法"]), ("会社法", ["会社法", "会社計算規則"]), ("民法", ["民法"])]


def group_of(title):
    for name, bases in GROUPS:
        if any(title.startswith(b) for b in bases):
            return name
    return "その他"


def build_one(law_id):
    raw = lp.load(law_id)
    title, _, refs, rows = lp.extract(law_id)
    # 行ごとに、リンクにする引用の位置を集める
    by_row = {}
    for r in refs:
        if r["status"] == "ok":
            t_title, art, para, item = r["target"]
            code = "|".join([lp.TITLE_TO_ID[t_title], art, para or "", item or ""])
            by_row.setdefault(r["row"], []).append((r["span"][0], r["span"][1], code))
    out_rows = []
    for i, row in enumerate(rows):
        text = row["text"]
        if text and i in by_row:
            # 後ろから埋め込むと、前の位置がずれない
            for s, e, code in sorted(by_row[i], reverse=True):
                text = text[:s] + "\u0001" + code + "\u0002" + text[s:e] + "\u0003" + text[e:]
        out_rows.append([KIND[row["kind"]], row["art"], row["para"], row["item"],
                         row["label"], row["caption"], text, row["level"]])
    info = raw["revision_info"]
    law = {"id": law_id, "title": title, "num": raw["law_info"]["law_num"],
           "enf": info["amendment_enforcement_date"], "fetched": date.today().isoformat(), "rows": out_rows}
    links = sum(len(v) for v in by_row.values())
    return law, links


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    index = []
    for entry in lp.LAWS:
        law, links = build_one(entry["id"])
        body = json.dumps(law, ensure_ascii=False, separators=(",", ":"))
        (OUT / f"{law['id']}.json").write_text(body, encoding="utf-8")
        size = len(body.encode("utf-8"))
        arts = sum(1 for r in law["rows"] if r[0] == "a")
        index.append({"id": law["id"], "title": law["title"], "group": group_of(law["title"]),
                      "num": law["num"], "enf": law["enf"], "fetched": law["fetched"], "size": size,
                      "v": hashlib.sha1(body.encode("utf-8")).hexdigest()[:10]})
        print(f"{law['title']}: 条 {arts}・リンク {links}・{size // 1024}KB")
    (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"合計 {sum(x['size'] for x in index) / 1024 / 1024:.1f}MB")


if __name__ == "__main__":
    main()
