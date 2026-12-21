"""取ってきた裁決要旨・最高裁判例を、アプリ用データにする。

使い方:  python tools/build_cases.py   （build_data.py → build_tsutatsu.py の後に実行）
  ・app/data/C-saiketsu.json : 国税不服審判所 公表裁決事例要旨（分野 › 項目 › 事例）
  ・app/data/C-hanrei.json   : 最高裁判例（参照法条に税法を含むもの。新しい順）
  ・本文の「相続税法第19条」などを法令へのリンクにし、法令の条 → 判例・裁決の逆引きを
    app/data/tsutatsu_map.json に書き足す（通達の逆引きと同じ表。アプリは種類で分けて表示）
  ・app/data/index.json に2つを書き足す
行の形は法令・通達と同じ [種類, 番号, 項, 号, 見出し, 件名, 本文, 深さ, 出典URL]。
"""
import hashlib
import json
import re
import sys
import unicodedata
from datetime import date
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_tsutatsu as bt  # noqa: E402  引用→リンクの仕組みを使い回す

ROOT = bt.ROOT
OUT = bt.OUT
TITLE_TO_ID = bt.TITLE_TO_ID
KFS = "https://www.kfs.go.jp/service/MP/"
CATS = {"01": "国税通則法関係", "02": "所得税法関係", "04": "相続税法関係", "12": "租税特別措置法関係"}
NAMES = bt.law_names({"aliases": {}})  # 判例・裁決は法令名を省略しないので、正式名だけで読む


def clean(s):
    s = unescape(re.sub(r"<[^>]+>", "", s or ""))
    return "\n".join(re.sub(r"[ \t\r]+", " ", x).strip() for x in s.split("\n")).strip()


def link(text):
    return bt.link_text(text, {"aliases": {}}, NAMES, set(), "")


# ---------- 裁決要旨 ----------
class Tree(HTMLParser):
    """分野の目次（h2 と入れ子の ol/li）から、項目ページごとの位置（見出しの並び）を読む"""

    def __init__(self):
        super().__init__()
        self.order, self.path, self.stack, self.h2, self.buf, self.href, self.in_h2 = [], {}, [], "", "", None, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "h2":
            self.in_h2, self.buf = True, ""
        elif tag == "li":
            self.stack.append("")
            self.buf, self.href = "", None
        elif tag == "a" and self.stack is not None:
            m = re.search(r"(\d{10})\.html", a.get("href") or "")
            if m:
                self.href = m.group(1)
        elif tag == "ol" and self.stack:
            self.stack[-1] = self.stack[-1] or clean(self.buf).split("（")[0]

    def handle_endtag(self, tag):
        if tag == "h2" and self.in_h2:
            self.h2, self.in_h2, self.stack = clean(self.buf), False, []
        elif tag == "li" and self.stack:
            name = self.stack[-1] or re.sub(r"（\d+件）$", "", clean(self.buf))
            if self.href:
                self.order.append(self.href)
                self.path[self.href] = [self.h2] + [s for s in self.stack[:-1]] + [name]
                self.href = None
            self.stack.pop()
            self.buf = ""

    def handle_data(self, data):
        self.buf += data


def saiketsu():
    rows, keys = [], set()
    last_path = []
    n_cases = 0
    for cat, cname in CATS.items():
        d = ROOT / "data" / "saiketsu" / cat
        if not (d / "index.html").exists():
            continue
        t = Tree()
        t.feed((d / "index.html").read_bytes().decode("cp932", "replace"))
        rows.append(["h", "", "", "", cname, "", "", 1, f"{KFS}{cat}/index.html"])
        last_path = []
        for page in t.order:
            f = d / f"{page}.html"
            if not f.exists():
                continue
            path = t.path[page]
            for lv, name in enumerate(path):
                if lv >= len(last_path) or last_path[lv] != name:
                    rows.append(["h", "", "", "", name, "", "", lv + 2, f"{KFS}{cat}/{page}.html"])
                    last_path = last_path[:lv] + [name]
            last_path = path
            html = f.read_bytes().decode("cp932", "replace")
            # 1事例 = h2（件名）＋ div.article（事例集の巻・頁、要旨、裁決日）
            for m in re.finditer(r'<h2[^>]*id="([^"]+)"[^>]*>(.*?)</h2>(.*?)(?=<h2|<div id="footer"|$)', html, re.S):
                anchor, title, body = m.group(1), clean(m.group(2)), m.group(3)
                point = clean((re.findall(r'class="article_point">(.*?)</p>', body, re.S) or [""])[0]).replace("▼", "").strip()
                when = clean((re.findall(r'class="article_date">(.*?)</p>', body, re.S) or [""])[0])
                full = re.findall(r'href="([^"]*JP/[^"]*)"', body)
                paras = [clean(p) for p in re.findall(r"<p(?![^>]*class=)[^>]*>(.*?)</p>", body, re.S)]
                paras = [p for p in paras if p and p != "トップに戻る"]
                if not paras:
                    continue
                pm = re.search(r"No\.?\s*(\d+)\s*-\s*(\d+)", point)
                key = f"{pm.group(1)}-{pm.group(2)}" if pm else f"{cat}{page}{anchor}"
                k, i = key, 2
                while k in keys:  # 同じ事例が複数の項目に載ることがある
                    k, i = f"{key}#{i}", i + 1
                keys.add(k)
                src = (KFS + cat + "/" + full[0]) if full else f"{KFS}{cat}/{page}.html#{anchor}"
                src = re.sub(r"/MP/\d+/\.\./\.\./", "/", src)
                label = f"{when}" + (f"（{point}）" if point else "")
                rows.append(["a", k, "", "", label, title, "", 0, src])
                for j, p in enumerate(paras, 1):
                    rows.append(["p", k, str(j), "", "", "", p, 1, ""])
                n_cases += 1
    return rows, n_cases


# ---------- 最高裁判例 ----------
def dd(html, name):
    m = re.search(rf"<dt>{name}</dt>\s*<dd>(.*?)</dd>", html, re.S)
    return clean(m.group(1)) if m else ""


ZEN = str.maketrans("０１２３４５６７８９", "0123456789")


def refs_of(text, spans=None):
    """参照法条「相続税法２２条，所得税法（平成…のもの）34条1項」→ [(法令ID, 条, 項, 号)]
    「（…改正前のもの）」「旧…」は今の条番号と合わないことがあるので結ばない。spans に本文での位置も返す"""
    out = []
    t = unicodedata.normalize("NFKC", text)
    for name, title in NAMES:
        if title not in TITLE_TO_ID:
            continue
        for m in re.finditer(re.escape(name) + r"(?![施])(?:[（(][^）)]*[)）])?\s*(?:第)?(\d+)条((?:の\d+)*)(?:第?(\d+)項)?(?:第?(\d+)号)?", t):
            # 「所得税法」が「所得税法施行令」の一部に当たらないように
            if re.match(r"施行", t[m.start() + len(name):]):
                continue
            if re.search(r"[（(][^）)]*(改正前|昭和22年|昭和15年)[^）)]*[)）]", m.group(0)) or t[max(0, m.start() - 1):m.start()] == "旧":
                continue
            if spans is not None and (m.start() == 0 or not re.match(r"[一-龥]", t[m.start() - 1])):
                spans.append((m.start(), m.end(), m))
            art = m.group(1) + "".join("_" + x for x in re.findall(r"\d+", m.group(2) or ""))
            r = (TITLE_TO_ID[title], art, m.group(3) or "", m.group(4) or "")
            if not bt.exists(*r):
                r = (r[0], art, "", "")
            if bt.exists(*r):
                if r not in out:
                    out.append(r)
                if spans is not None and spans and spans[-1][2] is m:
                    spans[-1] = (m.start(), m.end(), "|".join(r))
            elif spans is not None and spans and spans[-1][2] is m:
                spans.pop()
    return out


def to_seireki(s):
    m = re.match(r"(昭和|平成|令和)(\d+|元)年(\d+)月(\d+)日", s)
    if not m:
        return "0000-00-00"
    y = 1 if m.group(2) == "元" else int(m.group(2))
    y += {"昭和": 1925, "平成": 1988, "令和": 2018}[m.group(1)]
    return f"{y:04d}-{int(m.group(3)):02d}-{int(m.group(4)):02d}"


def hanrei():
    d = ROOT / "data" / "hanrei"
    ids_file = d / "_ids.json"
    if not ids_file.exists():
        return [], 0, {}
    cases = []
    for i in json.loads(ids_file.read_text(encoding="utf-8")):
        f = d / f"{i}.html"
        if not f.exists():
            continue
        h = f.read_text(encoding="utf-8")
        c = {k: dd(h, k) for k in ["事件番号", "事件名", "裁判年月日", "法廷名", "裁判種別", "結果", "判例集等巻・号・頁", "判示事項", "裁判要旨", "参照法条"]}
        pdf = re.findall(r'href="[./]*(assets/hanrei/[^"]+\.pdf)"', h)
        c["id"], c["pdf"] = i, ("https://www.courts.go.jp/" + pdf[0]) if pdf else ""
        c["sort"] = to_seireki(c["裁判年月日"])
        cases.append(c)
    cases.sort(key=lambda c: c["sort"], reverse=True)
    rows, refmap = [], {}
    era = None
    for c in cases:
        e = c["裁判年月日"][:2]
        if e != era:
            rows.append(["h", "", "", "", f"{e}", "", "", 1, ""])
            era = e
        key = c["id"]
        label = f"最高裁 {c['裁判年月日']} {c['裁判種別']}".strip()
        caption = c["事件名"]
        src = f"https://www.courts.go.jp/hanrei/{key}/detail2/index.html"
        rows.append(["a", key, "", "", label, caption, "", 0, src])
        meta = "・".join(x for x in [c["事件番号"], c["法廷名"], c["結果"], c["判例集等巻・号・頁"]] if x)
        rows.append(["p", key, "1", "", "", "", meta, 1, ""])
        n = 2
        for head in ["判示事項", "裁判要旨", "参照法条"]:
            if c[head]:
                text = c[head]
                if head == "参照法条":
                    # 参照法条の中の法令名＋条を、そのままリンクにする
                    sp = []
                    refs_of(text, sp)
                    t = unicodedata.normalize("NFKC", text)
                    for a, b, code in sorted([x for x in sp if isinstance(x[2], str)], reverse=True):
                        t = t[:a] + "\u0001" + code + "\u0002" + t[a:b] + "\u0003" + t[b:]
                    text = t
                rows.append(["i", key, str(n), "", f"【{head}】", "", text, 2, ""])
                n += 1
        if c["pdf"]:
            rows.append(["n", key, str(n), "", "判決全文（PDF）", "", "", 1, c["pdf"]])
        refmap[key] = refs_of(c["参照法条"])
    return rows, len(cases), refmap


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    index = [x for x in json.loads((OUT / "index.json").read_text(encoding="utf-8")) if x.get("kind") != "case"]
    tmap = json.loads((OUT / "tsutatsu_map.json").read_text(encoding="utf-8"))
    # 前回の判例・裁決の分を消してから足す
    for law in tmap.values():
        for art in list(law):
            law[art] = [e for e in law[art] if not e[0].startswith("C-")]
    today = date.today().isoformat()
    docs = []
    rows, n = saiketsu()
    docs.append(("C-saiketsu", "公表裁決事例要旨（国税不服審判所）", rows, n, {}, "https://www.kfs.go.jp/service/MP/index.html"))
    rows, n, refmap = hanrei()
    docs.append(("C-hanrei", "最高裁判例（租税）", rows, n, refmap, "https://www.courts.go.jp/hanrei/search2/index.html"))
    for did, title, rows, n, refmap, src in docs:
        if not rows:
            print(f"{title}: 未取得")
            continue
        nlinks = 0
        linked = {}  # 事例 → 本文から読めた法令の条
        for r in rows:
            if r[0] in ("p", "i") and r[6] and "\u0001" not in r[6]:
                r[6], k = link(r[6])
                nlinks += k
                for code in re.findall(r"\u0001([^\u0002]*)\u0002", r[6]):
                    lid, art = code.split("|")[:2]
                    linked.setdefault(r[1], set()).add((lid, art))
        cap = {r[1]: (r[4], r[5]) for r in rows if r[0] == "a"}
        n_rel = 0
        for key, (label, caption) in cap.items():
            arts = set(linked.get(key, set()))
            arts |= {(x[0], x[1]) for x in refmap.get(key, [])}
            for lid, art in arts:
                tmap.setdefault(lid, {}).setdefault(art, []).append([did, key, label, caption])
                n_rel += 1
        no_link = sum(1 for k in cap if not linked.get(k) and not refmap.get(k))
        doc = {"id": did, "title": title, "kind": "case", "num": "", "enf": "", "fetched": today, "src": src, "rows": rows}
        body = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        (OUT / f"{did}.json").write_text(body, encoding="utf-8")
        index.append({"id": did, "title": title, "group": "判例・裁決", "kind": "case", "num": "", "enf": "",
                      "fetched": today, "size": len(body.encode("utf-8")), "src": src,
                      "v": hashlib.sha1(body.encode("utf-8")).hexdigest()[:10]})
        print(f"{title}: {n}件・本文リンク {nlinks}・条との紐付け {n_rel}（条と結べない事例 {no_link}）・{len(body.encode('utf-8')) // 1024}KB")
    # 判例・裁決は新しい順（判例は日付、裁決は事例集番号の大きい順）
    for law in tmap.values():
        for art, lst in law.items():
            ts = [e for e in lst if not e[0].startswith("C-")]
            hs = sorted([e for e in lst if e[0] == "C-hanrei"], key=lambda e: to_seireki(e[2].replace("最高裁 ", "")), reverse=True)
            ss = sorted([e for e in lst if e[0] == "C-saiketsu"], key=lambda e: -int((re.findall(r"No\.\s*(\d+)", e[2]) or [0])[0]))
            cs = hs + ss
            law[art] = ts + cs
    mbody = json.dumps(tmap, ensure_ascii=False, separators=(",", ":"))
    (OUT / "tsutatsu_map.json").write_text(mbody, encoding="utf-8")
    for x in index:
        x["mapv"] = hashlib.sha1(mbody.encode("utf-8")).hexdigest()[:10]
    (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
