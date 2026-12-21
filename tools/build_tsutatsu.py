"""data/tsutatsu/ に取った通達のページを、アプリ用データ app/data/<通達ID>.json にする。

使い方:  python tools/build_tsutatsu.py      （先に fetch_tsutatsu.py と build_data.py を済ませておく）
  1. 各ページの本文（bodyArea〜「このページの先頭へ」）を見出し・段落・表に分ける
  2. 太字の通達番号（例「19の2－1」）ごとに1件（法令の「条」にあたる）にまとめる
  3. 本文中の「法第19条の2第1項」などを、法令の条へのリンクにする。「19の2－3」など通達どうしの参照もリンクにする
  4. 通達番号から関係する法令の条を読み、法令→通達の逆引き表 app/data/tsutatsu_map.json を作る
  5. app/data/index.json に通達を書き足す（法令の行はそのまま）

行の形は法令と同じ [種類, 番号, 項, 号, 見出し, 件名, 本文, 深さ, 出典URL]。
  種類 t は表（本文に [[セル,...],...] の JSON）、n は図など原文で見るもの
出典：国税庁ホームページ（各ページの URL）を加工して作成。
"""
import hashlib
import html
import json
import re
import sys
import urllib.parse
import unicodedata
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONF = json.loads((ROOT / "tools" / "tsutatsu.json").read_text(encoding="utf-8"))
LAWS = json.loads((ROOT / "tools" / "laws.json").read_text(encoding="utf-8"))
TITLE_TO_ID = {l["title"]: l["id"] for l in LAWS}
OUT = ROOT / "app" / "data"


def decode(b):
    for enc in ("utf-8", "cp932"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("cp932", errors="replace")


def clean(s):
    s = html.unescape(s).replace("\u3000", "　").replace("\xa0", " ")
    return re.sub(r"[ \t\r\n]+", " ", s).strip()


# ---------- 1. ページを部品に分ける ----------
class Blocks(HTMLParser):
    """本文を [("h1",文字), ("h2",文字,アンカー), ("p",段,文字,太字), ("table",[[...]]), ("img",src,alt)] の並びにする"""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out, self.cur, self.anchor = [], None, None
        self.cell, self.table, self.row = None, None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and (a.get("id") or a.get("name")) and not a.get("href"):
            self.anchor = a.get("id") or a.get("name")
        if tag in ("h1", "h2", "h3", "h4", "p", "li", "dt", "dd"):
            if self.table is not None and self.cell is not None:
                return  # 表の中の段落はセルの文字として扱う
            self.cur = {"tag": tag, "cls": a.get("class") or "", "text": "", "strong": "", "in_strong": False,
                        "id": a.get("id")}
        elif tag == "strong" and self.cur is not None and not self.cur["text"].strip():
            self.cur["in_strong"] = True
        elif tag == "br" and self.cur is not None:
            self.cur["text"] += "\n"
        elif tag == "br" and self.cell is not None:
            self.cell += "\n"
        elif tag == "table":
            self.table, self.cur = [], None
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = ""
        elif tag == "img":
            self.out.append(("img", a.get("src") or "", a.get("alt") or ""))

    def handle_endtag(self, tag):
        if tag == "strong" and self.cur is not None:
            self.cur["in_strong"] = False
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(clean(self.cell))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            if any(self.row):
                self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            if self.table:
                self.out.append(("table", self.table))
            self.table = None
        elif self.cur is not None and tag == self.cur["tag"]:
            c = self.cur
            self.cur = None
            text = "\n".join(clean(x) for x in c["text"].split("\n")).strip()
            strong = clean(c["strong"])
            anchor = c["id"] or self.anchor
            self.anchor = None if tag == "h2" else self.anchor
            if not text and not strong:
                return
            if tag in ("h1", "h2", "h3", "h4"):
                self.out.append((tag, text, anchor))
            else:
                m = re.search(r"indent(\d)", c["cls"])
                level = int(m.group(1)) if m else (2 if tag in ("li", "dd") else 1)
                self.out.append(("p", level, text, strong, tag))

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data
        elif self.cur is not None:
            if self.cur["in_strong"]:
                self.cur["strong"] += data
            else:
                self.cur["text"] += data

    def handle_entityref(self, name):
        self.handle_data(html.unescape(f"&{name};"))

    def handle_charref(self, name):
        self.handle_data(html.unescape(f"&#{name};"))


def page_blocks(path):
    s = decode(path.read_bytes())
    a = s.find('id="bodyArea"')
    a = s.find(">", a) + 1 if a >= 0 else s.find("<h1")
    b = s.find('class="page-top-link"', a)
    p = Blocks()
    p.feed(s[a:b if b > 0 else len(s)])
    return p.out


# ---------- 2. 通達番号ごとにまとめる ----------
DASH = "－ー―‐−\\-"
NUMBER = re.compile(rf"^[0-9０-９][0-9０-９のノ・共～〜から\s]*[{DASH}][0-9０-９]+(?:の[0-9０-９]+)*$|^[0-9０-９]+(?:の[0-9０-９]+)*$")


def norm_key(s):
    s = unicodedata.normalize("NFKC", s).replace(" ", "")
    return re.sub(f"[{DASH}]", "-", s)


def build_rows(conf, pages):
    base_dir = conf["index"].rsplit("/", 1)[0] + "/"
    rows, keys = [], set()
    cur = None  # いま組み立て中の1件
    last_chapters = []  # 直前に出した章・節（ページごとに繰り返されるので、変わったときだけ出す）

    def new_article(key, label, caption, src):
        nonlocal cur
        k, n = key, 2
        while k in keys:
            k, n = f"{key}#{n}", n + 1
        keys.add(k)
        rows.append(["a", k, "", "", label, caption, "", 0, src])
        cur = k
        return k

    for url in pages:
        path = ROOT / "data" / "tsutatsu" / conf["id"] / url[len(base_dir):]
        if not path.exists():
            continue
        blocks = page_blocks(path)
        while blocks and blocks[0][0] == "p" and blocks[0][4] == "li":  # パンくず（ホーム > 法令等 …）
            blocks.pop(0)
        pending = None  # 直前の h2（次の通達の件名）
        page_title = None
        para = 0
        cur = None
        # h1 より前はパンくず（ホーム > 法令等 …：li）と、太字だけの章・節の表示
        first_h1 = next((i for i, b in enumerate(blocks) if b[0] == "h1"), 0)
        page_title = blocks[first_h1][1] if blocks and blocks[first_h1][0] == "h1" else None
        chapters = [b[3] for b in blocks[:first_h1] if b[0] == "p" and b[4] == "p" and b[3] and not b[2]]
        flat = lambda cs: re.sub(r"\s", "", "".join(cs))
        if chapters and flat(chapters) != flat(last_chapters):
            for c in chapters:
                if re.sub(r"\s", "", c) not in flat(last_chapters):
                    # 章・節は上の階層、「第12条《…》関係」などはページ見出しと同じ階層
                    lv = 1 if re.match(r"第[0-9０-９一二三四五六七八九十]+[編章]", c) else 2 if re.match(r"第[0-9０-９一二三四五六七八九十]+[節款]", c) else 3
                    rows.append(["h", "", "", "", c, "", "", lv, url])
            last_chapters = chapters
        if page_title:
            rows.append(["h", "", "", "", page_title, "", "", 3, url])
        for i, b in enumerate(blocks):
            kind = b[0]
            if i < first_h1 and kind == "p" and (b[4] == "li" or (b[3] and not b[2])):
                continue
            if kind == "h1":
                if i != first_h1:
                    pending = (b[1], b[2])
                continue
            elif kind in ("h2", "h3", "h4"):
                if pending:  # 件名が2つ続いたら、前のものは区切りの見出し
                    rows.append(["h", "", "", "", pending[0], "", "", 4, url])
                pending = (b[1], b[2])
            elif kind == "p":
                level, text, strong = b[1], b[2], b[3]
                # 通則法通達のように、件名「（…）」や用語の見出しが普通の段落で書かれている形
                nxt = blocks[i + 1] if i + 1 < len(blocks) else None
                nxt_num = nxt is not None and nxt[0] == "p" and nxt[3] and NUMBER.match(nxt[3].strip())
                if strong and not text and not NUMBER.match(strong.strip()) and len(strong) <= 60:
                    # 太字だけの段落：「（…）」は次の通達の件名、それ以外は区切りの見出し
                    if re.fullmatch(r"[（(].+[)）]", strong):
                        if pending:
                            rows.append(["h", "", "", "", pending[0], "", "", 4, url])
                        pending = (strong, None)
                    else:
                        rows.append(["h", "", "", "", strong, "", "", 4, url])
                    continue
                if not strong and re.fullmatch(r"[（(][^（）()]{1,60}[)）]", text) and nxt_num:
                    if pending:
                        rows.append(["h", "", "", "", pending[0], "", "", 4, url])
                    pending = (text, None)
                    continue
                if not strong and len(text) <= 25 and "。" not in text and nxt is not None and nxt[0] == "p" and not nxt[3] \
                        and re.fullmatch(r"[（(][^（）()]{1,60}[)）]", nxt[2]):
                    rows.append(["h", "", "", "", text, "", "", 4, url])
                    continue
                if strong and NUMBER.match(strong.strip()):
                    cap = pending[0] if pending else ""
                    anchor = pending[1] if pending and pending[1] else None
                    key, label = norm_key(strong), strong.strip()
                    pm = re.match(r"第([0-9０-９]+)条((?:の[0-9０-９]+)*)関係", page_title or "")
                    if conf.get("per_article") and pm and re.fullmatch(r"[0-9]+", key):
                        art = norm_key(pm.group(1) + pm.group(2))
                        key, label = f"{art}条-{key}", f"第{pm.group(1)}条{pm.group(2)}関係 {label}"
                    new_article(key, label, cap, url + (f"#{anchor}" if anchor else ""))
                    pending, para = None, 1
                    rows.append(["p", cur, "1", "", "", "", text, 1, ""])
                    continue
                am = re.fullmatch(r"a-(\d+)(?:_(\d+))?", (pending[1] or "") if pending else "")
                if conf.get("anchor_number") and am and not strong:
                    # 財産評価：太字の番号がないページは、アンカー「a-20」「a-4_2」から番号を読む
                    num = am.group(1) + (f"－{am.group(2)}" if am.group(2) else "")
                    new_article(norm_key(num), num, pending[0], url + f"#{pending[1]}")
                    pending, para = None, 0
                if pending:  # 番号のない件名＋本文（前文など）
                    new_article(f"{norm_key(page_title or '')}:{len(keys)}", pending[0], "", url + (f"#{pending[1]}" if pending[1] else ""))
                    pending, para = None, 0
                if cur is None:
                    new_article(f"{norm_key(page_title or 'p')}:{len(keys)}", page_title or "本文", "", url)
                    para = 0
                if strong:
                    text = f"{strong}　{text}" if text else strong
                if level <= 1:
                    para += 1
                    rows.append(["p", cur, str(para), "", "", "", text, 1, ""])
                else:
                    m = re.match(r"^([（(][0-9０-９]+[)）]|[（(][イロハニホヘトチリヌルヲワカヨタレソツネナラム][)）]|[イロハニホヘトチリヌルヲワカヨタレソツネナラム](?=[\s　])|[0-9０-９]+(?=[\s　])|[（(]注[0-9０-９]*[)）])[\s　]*(.*)$", text, re.S)
                    label, body = (m.group(1), m.group(2)) if m else ("", text)
                    rows.append(["i" if level == 2 else "s", cur, str(max(para, 1)), "", label, "", body, level, ""])
            elif kind == "table":
                if cur is None:
                    new_article(f"{norm_key(page_title or 'p')}:{len(keys)}", page_title or "表", "", url)
                rows.append(["t", cur, str(max(para, 1)), "", "", "", json.dumps(b[1], ensure_ascii=False), 1, ""])
            elif kind == "img":
                if cur is None or "icon" in b[1]:
                    continue
                src = urllib.parse.urljoin(url, b[1])
                rows.append(["n", cur, str(max(para, 1)), "", b[2] or "図", "", "", 1, src])
        if pending:
            rows.append(["h", "", "", "", pending[0], "", "", 4, url])
    return rows


# ---------- 3. 本文中の引用をリンクにする ----------
LAW_KEYS = None


def law_names(conf):
    names = {t: t for t in TITLE_TO_ID}
    names.update(conf["aliases"])
    return sorted(names.items(), key=lambda x: -len(x[0]))


NUM = r"[0-9０-９]+"
REF = re.compile(
    rf"(同条|同項|第({NUM})条((?:の{NUM})*))(?:第({NUM})項)?(?:第({NUM})号)?"
    rf"|第({NUM})項(?:第({NUM})号)?|第({NUM})号")
CONNECT = re.compile(r"^(?:、|，|,|又は|及び|並びに|若しくは|から|まで|ないし|本文|ただし書|各号|前段|後段|[ァ-ヶ])*$")
WORD = re.compile(r"([一-龥々ァ-ヶー]+)$")


def h(s):
    return unicodedata.normalize("NFKC", s) if s else s


_EXIST = {}


def exists(law, art, para, item):
    """法令データに実在する条・項・号か（実在しない行き先はリンクにしない）"""
    if law not in _EXIST:
        d = json.loads((OUT / f"{law}.json").read_text(encoding="utf-8"))
        st = set()
        for r in d["rows"]:
            if r[0] == "a":
                st.add((r[1], "", ""))
            elif r[0] == "p":
                st.add((r[1], r[2], ""))
            elif r[0] == "i":
                st.add((r[1], r[2], r[3]))
        _EXIST[law] = st
    st = _EXIST[law]
    return (art, "", "") in st and (not para or (art, para, "") in st) and (not item or (art, para or "1", item) in st)


def link_text(text, conf, names, art_keys, self_id):
    """本文の引用に \u0001ID|条|項|号\u0002…\u0003 を埋め込む"""
    if not text:
        return text, 0
    spans = []
    last = None  # (law_id, art, para, end)
    for m in REF.finditer(text):
        before = text[:m.start()]
        gap = before[last[3]:] if last else None
        chained = last is not None and gap is not None and CONNECT.match(re.sub(r"[（(][^（）()]*[)）]", "", gap)) is not None
        law = None
        if m.group(1) in ("同条", "同項"):
            if not last:
                continue
            law, art = last[0], last[1]
            para = h(m.group(4)) or (last[2] if m.group(1) == "同項" else "")
            item = h(m.group(5)) or ""
            if m.group(1) == "同項" and not m.group(5):
                continue
        elif m.group(2):
            art = h(m.group(2)) + "".join("_" + x for x in re.findall(NUM, h(m.group(3) or "")))
            para, item = h(m.group(4)) or "", h(m.group(5)) or ""
            stripped = re.sub(r"[（(][^（）()]*[)）]$", "", before)
            if re.search(r"[（(][^（）()]*(改正前|改正後)[^（）()]*[)）]$", before):
                last = None  # 「（…による改正前のもの）第35条」は今の条番号と合うとは限らないので結ばない
                continue
            w = WORD.search(stripped)
            word = w.group(1) if w else ""
            if word.endswith("同法") and last:
                law = last[0]
            elif word:
                for name, title in names:
                    if word.endswith(name) and (word == name or name in TITLE_TO_ID):
                        law = TITLE_TO_ID.get(title)
                        break
                if law is None:
                    last = None  # 知らない法令の条：鎖を切る
                    continue
            elif last is not None:
                # 前に何もない「第1条の4第1項」は、同じ段落で直前に引いた法令の続きとみなす
                law = last[0]
            else:
                continue
        else:  # 「第2項」「第3号」だけ：直前の引用からの続きのときだけ
            if not chained:
                continue
            law, art = last[0], last[1]
            if m.group(6):
                para, item = h(m.group(6)), h(m.group(7)) or ""
            else:
                para, item = last[2], h(m.group(8))
        if not law:
            continue
        if not exists(law, art, para, item):
            last = None
            continue
        spans.append((m.start(), m.end(), f"{law}|{art}|{para}|{item}"))
        last = (law, art, para, m.end())
    # 通達どうしの参照（例「19の2－3」「1の3・1の4共－5」）。前が漢字・数字なら改正履歴（平15課資2－1）なので除く
    for m in re.finditer(rf"(?<![一-龥0-9０-９の－\-])([0-9０-９]+(?:の[0-9０-９]+)*(?:・[0-9０-９]+(?:の[0-9０-９]+)*)*共?[{DASH}][0-9０-９]+(?:の[0-9０-９]+)?)", text):
        k = norm_key(m.group(1))
        if k in art_keys and not any(s <= m.start() < e for s, e, _ in spans):
            spans.append((m.start(), m.end(), f"{self_id}|{k}||"))
    for s, e, code in sorted(spans, reverse=True):
        text = text[:s] + "\u0001" + code + "\u0002" + text[s:e] + "\u0003" + text[e:]
    return text, len(spans)


# ---------- 4. 法令の条 → 通達 ----------
def law_arts_of(key, page_title):
    """通達番号「19の2－1」「1の3・1の4共－1」から法令の条 ['19_2'] などを読む"""
    k = key.split("#")[0]
    if "-" not in k:
        return []
    head = k.split("-")[0].replace("共", "").replace("条", "")
    rng = re.fullmatch(r"(\d+)(?:～|〜|から)(\d+)", head)
    if rng:
        return [str(n) for n in range(int(rng.group(1)), int(rng.group(2)) + 1)]
    out = []
    for part in head.split("・"):
        nums = re.findall(r"\d+", part)
        if nums:
            out.append("_".join(nums))
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    index_path = OUT / "index.json"
    index = [x for x in json.loads(index_path.read_text(encoding="utf-8")) if x.get("kind") != "tsutatsu"]
    law_index = {x["id"]: x for x in index}
    rmap = {}
    for conf in CONF:
        pages_file = ROOT / "data" / "tsutatsu" / conf["id"] / "_pages.json"
        if not pages_file.exists():
            print(f"{conf['title']}: 未取得（fetch_tsutatsu.py を先に）")
            continue
        pages = json.loads(pages_file.read_text(encoding="utf-8"))
        rows = build_rows(conf, pages)
        names = law_names(conf)
        art_keys = {r[1] for r in rows if r[0] == "a"}
        nlinks = 0
        for r in rows:
            if r[0] in ("p", "i", "s"):
                r[6], n = link_text(r[6], conf, names, art_keys, conf["id"])
                nlinks += n
        # 逆引き
        base_id = TITLE_TO_ID[conf["base"]]
        if not conf.get("no_article_map"):
            for r in rows:
                if r[0] == "a":
                    for art in law_arts_of(r[1], None):
                        rmap.setdefault(base_id, {}).setdefault(art, []).append([conf["id"], r[1], r[4], r[5]])
        fetched = date.fromtimestamp(pages_file.stat().st_mtime).isoformat()
        doc = {"id": conf["id"], "title": conf["title"], "kind": "tsutatsu", "num": "国税庁 法令解釈通達",
               "enf": "", "fetched": fetched, "src": conf["index"], "rows": rows}
        body = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        (OUT / f"{conf['id']}.json").write_text(body, encoding="utf-8")
        base = law_index.get(base_id, {})
        index.append({"id": conf["id"], "title": conf["title"], "group": base.get("group", "その他"), "kind": "tsutatsu",
                      "num": doc["num"], "enf": "", "fetched": fetched, "size": len(body.encode("utf-8")), "src": conf["index"],
                      "v": hashlib.sha1(body.encode("utf-8")).hexdigest()[:10]})
        arts = sum(1 for r in rows if r[0] == "a")
        print(f"{conf['title']}: {arts}件・リンク {nlinks}・{len(body.encode('utf-8')) // 1024}KB")
    mbody = json.dumps(rmap, ensure_ascii=False, separators=(",", ":"))
    (OUT / "tsutatsu_map.json").write_text(mbody, encoding="utf-8")
    for x in index:  # 逆引き表の版（中身が変わると URL が変わり、端末の控えが入れ替わる）
        x["mapv"] = hashlib.sha1(mbody.encode("utf-8")).hexdigest()[:10]
    (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print("逆引き:", {k: sum(len(v) for v in m.values()) for k, m in rmap.items()})


if __name__ == "__main__":
    main()
