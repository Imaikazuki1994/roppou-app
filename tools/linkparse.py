"""条文中の引用（「法第三条第一項」「前条」など）を拾って、行き先の条・項・号を当てる試作。

使い方:  python tools/linkparse.py                  (相続税法施行令を調べる)
         python tools/linkparse.py 325CO0000000071  (法令IDを指定)
結果は reports/links_<法令ID>.md と reports/sample_<法令ID>.tsv に出る。
標準ライブラリだけで動く。

考え方（第1段階の方針どおり、行き先が一つに決まる形だけをリンクにする）:
  1. 法令を「条 → 項 → 号」の表に平らにする（本則だけ。附則は対象外）
  2. 文の中から引用の形（第N条のN第N項第N号、前条、同項 …）を探す
  3. 引用の直前の言葉で、どの法令かを決める
       ・「法」「令」「規則」などの略称 … 法令の中の「（以下「法」という。）」から作った対応表
       ・「所得税法」など正式名 … 16本のどれか
       ・「同法」 … 直前に名前が出た法令
       ・何もない … 直前の引用と「、」「又は」などでつながっていれば同じ法令、なければこの法令自身
       ・知らない法令名（「信託法」など）や「附則」「別表」「様式」 … リンクにしない
  4. 行き先の条・項・号がその法令に実在するかを確かめる
"""
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAWS = json.loads((ROOT / "tools" / "laws.json").read_text(encoding="utf-8"))
TITLE_TO_ID = {l["title"]: l["id"] for l in LAWS}
ID_TO_TITLE = {l["id"]: l["title"] for l in LAWS}

N = "[〇一二三四五六七八九十百千]+"
DIGIT = {c: i for i, c in enumerate("〇一二三四五六七八九")}
UNIT = {"十": 10, "百": 100, "千": 1000}

# 引用の形。長いものから順に試す。
TOKEN = re.compile(
    rf"(?P<rel>前各項|前条|次条|同条|前項|次項|同項|前号|次号|同号)(?:第(?P<rpara>{N})項)?(?:第(?P<ritem>{N})号(?P<ritem_sub>(?:の{N})*))?"
    rf"|第(?P<art>{N})条(?P<art_sub>(?:の{N})*)(?:第(?P<para>{N})項)?(?:第(?P<item>{N})号(?P<item_sub>(?:の{N})*))?"
    rf"|第(?P<para2>{N})項(?:第(?P<item2>{N})号(?P<item2_sub>(?:の{N})*))?"
    rf"|第(?P<item3>{N})号(?P<item3_sub>(?:の{N})*)(?!書式|様式)"
)
CONNECTOR = re.compile(r"^(?:、|，|又は|及び|並びに|若しくは|から|まで|ないし|前段|後段|本文|ただし書|各号|[ァ-ヶ])*$")  # 「第三号ロ及び第二項」のロ（号の細分）もつなぎとみなす
WORD_BEFORE = re.compile(r"([一-龥々ァ-ヶー]+)$")  # 直前の漢字・カタカナの並び（ひらがなや記号で切れる）
ALIAS_DEF = re.compile(r"([一-龥々ァ-ヶー]+)（[^（）]*?「([^」]+)」という。?）")
LAWNUM = re.compile(r"(年(法律|政令)|省令|府令|^法律|^政令)$")  # 「平成七年法律第百五号」の第百五号は引用ではない
OTHER_PREFIX = ("附則", "別表", "様式", "別紙", "付録", "旧")


def k2i(s):
    """漢数字 → 整数（例: 百二十三 → 123）"""
    total, cur = 0, 0
    for ch in s:
        if ch in DIGIT:
            cur = DIGIT[ch]
        else:
            total += (cur or 1) * UNIT[ch]
            cur = 0
    return total + cur


def sub_num(main, subs):
    """第三条の二の四 → '3_2_4'（e-Gov の Num 属性と同じ形）"""
    parts = [str(k2i(main))] + [str(k2i(x)) for x in re.findall(N, subs or "")]
    return "_".join(parts)


def load(law_id):
    return json.loads((ROOT / "data" / "laws" / f"{law_id}.json").read_text(encoding="utf-8"))


def text_of(node):
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        return "".join(text_of(c) for c in node.get("children", []))
    return ""


HEADINGS = {"Part": 1, "Chapter": 2, "Section": 3, "Subsection": 4, "Division": 5}
NOTE_TAGS = {"TableStruct": "表", "FigStruct": "図", "StyleStruct": "様式", "FormatStruct": "書式", "NoteStruct": "注記"}


def sentence_text(node):
    """文の部分の文字。定義の号のように Column（欄）に分かれているものは全角空白でつなぐ。"""
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return ""
    kids = node.get("children", [])
    if any(isinstance(c, dict) and c.get("tag") == "Column" for c in kids):
        return "\u3000".join(sentence_text(c) for c in kids if isinstance(c, dict) and c.get("tag") == "Column")
    return "".join(sentence_text(c) for c in kids)


def child(node, tag):
    for c in node.get("children", []):
        if isinstance(c, dict) and c.get("tag") == tag:
            return c
    return None


def flatten(law_json):
    """本則を表示順の行の並びにし、実在する番号の集合も返す。
    行: {kind, art, para, item, label, caption, text, level}
      kind = heading(編章節) / article(条見出し) / para(項) / item(号) / sub(号の細分 イロハ) / note(表など)
    引用を探すのは para・item・sub の text。附則・目次・別表・様式は対象外。"""
    rows, exist = [], set()

    def add(kind, art=None, para=None, item=None, label="", caption="", text=None, level=0):
        rows.append({"kind": kind, "art": art, "para": para, "item": item,
                     "label": label, "caption": caption, "text": text, "level": level})

    def notes(node, art, para, item):
        for c in node.get("children", []):
            if isinstance(c, dict) and c.get("tag") in NOTE_TAGS:
                add("note", art, para, item, label=NOTE_TAGS[c["tag"]])

    def walk_sub(node, n, art, para, item):
        tag = f"Subitem{n}"
        for c in node.get("children", []):
            if isinstance(c, dict) and c.get("tag") == tag:
                add("sub", art, para, item, label=text_of(child(c, f"{tag}Title") or {}),
                    text=sentence_text(child(c, f"{tag}Sentence") or {}), level=n)
                notes(c, art, para, item)
                walk_sub(c, n + 1, art, para, item)

    def walk(node, art=None):
        if not isinstance(node, dict):
            return
        tag = node.get("tag")
        if tag in ("SupplProvision", "TOC", "AppdxTable", "AppdxStyle", "AppdxFormat", "AppdxFig", "AppdxNote", "Appdx"):
            return
        if tag in HEADINGS:
            add("heading", label=text_of(child(node, tag + "Title") or {}), level=HEADINGS[tag])
        elif tag == "Article":
            art = node["attr"]["Num"]
            exist.add((art,))
            add("article", art, label=text_of(child(node, "ArticleTitle") or {}),
                caption=text_of(child(node, "ArticleCaption") or {}))
        elif tag == "Paragraph":
            para = node["attr"].get("Num", "1")
            exist.add((art, para))
            add("para", art, para, label=text_of(child(node, "ParagraphNum") or {}),
                caption=text_of(child(node, "ParagraphCaption") or {}),
                text=sentence_text(child(node, "ParagraphSentence") or {}))
            notes(node, art, para, None)
            for c in node.get("children", []):
                if isinstance(c, dict) and c.get("tag") == "Item":
                    item = c["attr"]["Num"]
                    exist.add((art, para, item))
                    add("item", art, para, item, label=text_of(child(c, "ItemTitle") or {}),
                        text=sentence_text(child(c, "ItemSentence") or {}))
                    notes(c, art, para, item)
                    walk_sub(c, 1, art, para, item)
            return
        for c in node.get("children", []):
            walk(c, art)

    walk(law_json["law_full_text"])
    return rows, exist


def alias_map(rows, self_title):
    """「相続税法（以下「法」という。）」のような定義から 略称 → 法令名 の表を作る。"""
    amap = {}
    for r in rows:
        for m in ALIAS_DEF.finditer(r["text"] or ""):
            name, alias = m.group(1), m.group(2)
            # 法令名の定義だけを拾う（「相続税額（以下「X」という。）」のような用語の定義は除く）
            if (name in TITLE_TO_ID or re.search(r"(法|令|規則)$", name)) and alias not in amap:
                amap[alias] = name  # 16本以外の法令の略称も入れておく（外部扱いにするため）
    # 定義が見当たらないときの決まった略称（税法の政省令でよく使う形）
    base = re.sub(r"施行(令|規則)$", "", self_title)
    amap.setdefault("法", base if base in TITLE_TO_ID else None)
    if self_title.endswith("施行規則"):
        amap.setdefault("令", base + "施行令" if base + "施行令" in TITLE_TO_ID else None)
    amap = {k: v for k, v in amap.items() if v}
    return amap


def strip_paren(before):
    """末尾の（…）を取り除く。「保険業法（平成七年法律第百五号）第二条」の法令名を見つけるため。"""
    while before.endswith("）"):
        depth = 0
        for i in range(len(before) - 1, -1, -1):
            if before[i] == "）":
                depth += 1
            elif before[i] == "（":
                depth -= 1
                if depth == 0:
                    before = before[:i]
                    break
        else:
            break
    return before


def classify_prefix(before, amap, self_title, last_named):
    """引用の直前の言葉から法令名を決める。戻り値 (kind, title)
    kind: named(16本のどれか) / external(16本以外) / other(附則・別表など) / lawnum(法令番号) / unknown / none(名前なし)"""
    m = WORD_BEFORE.search(before)
    if m and LAWNUM.search(m.group(1)):
        return "lawnum", None
    m = WORD_BEFORE.search(strip_paren(before))
    word = m.group(1) if m else ""
    if not word:
        return "none", None
    if word in ("同法", "同令", "同規則"):
        return last_named if last_named else ("unknown", None)
    if word in amap:
        name = amap[word]
        return ("named", name) if name in TITLE_TO_ID else ("external", name)
    if word in TITLE_TO_ID:
        return "named", word
    if word in ("この政令", "この省令", "この法律"):
        return "named", self_title
    for p in OTHER_PREFIX:
        if word.endswith(p) or word.startswith(p):
            return "other", word
    if re.search(r"(法|令|規則|法律|省令|政令)$", word):
        return "external", word  # 16本に入っていない法令
    return "none", None  # 「当該」など、法令名ではない言葉


def extract(law_id):
    law = load(law_id)
    self_title = ID_TO_TITLE[law_id]
    rows, _ = flatten(law)
    amap = alias_map(rows, self_title)
    exist_cache = {}

    def exists(title, key):
        lid = TITLE_TO_ID[title]
        if lid not in exist_cache:
            exist_cache[lid] = flatten(load(lid))[1]
        return key in exist_cache[lid]

    art_order = [r["art"] for r in rows if r["kind"] == "article"]

    refs = []
    last_any, last_ko, last_art = None, None, None  # 「同条」「同項」用：直前の引用（同じ条の中なら項・号をまたぐ）
    for row_no, r in enumerate(rows):
        text = r["text"]
        if not text or r["art"] is None:
            continue
        if r["art"] != last_art:
            last_any, last_ko, last_art = None, None, r["art"]
        prev_at = {}  # 括弧の深さごとの直前の引用（括弧の中の引用で列挙が切れないように）
        last_named = None
        for m in TOKEN.finditer(text):
            g = m.groupdict()
            before = text[: m.start()]
            ref = {"src": (r["art"], r["para"], r["item"]), "match": m.group(0), "row": row_no, "span": (m.start(), m.end()),
                   "context": text[max(0, m.start() - 25): m.end() + 10]}

            # 読替え（「…」とあるのは「…」）の中の引用は、読み替えられる側の条文を指すので第1段階ではリンクにしない
            if before.count("「") > before.count("」"):
                ref.update(kind="quote", status="quote", target=None)
                refs.append(ref)
                continue

            depth = before.count("（") - before.count("）")
            for d in [d for d in prev_at if d > depth]:
                del prev_at[d]
            prev = prev_at.get(depth)
            chained = False
            if prev:
                gap = text[prev["end"]: m.start()]
                while re.search(r"（[^（）]*）", gap):
                    gap = re.sub(r"（[^（）]*）", "", gap)
                chained = CONNECTOR.match(gap) is not None

            kind, title = classify_prefix(before, amap, self_title, last_named)
            if kind == "lawnum":
                continue  # 法令番号の一部。引用ではないので数えない
            if kind in ("named", "external"):
                last_named = (kind, title)
            same = g["rel"] in ("同条", "同項")
            # 名前がなく直前の引用につながる → 直前と同じ法令（直前が対象外なら、これも対象外）
            src_prev = (last_any if g["rel"] == "同条" else last_ko) if same else (prev if chained else None)
            if kind == "none" and src_prev and src_prev["title"] is None:
                kind, title = src_prev["skip"], src_prev["prefix"]
            ref["kind"] = kind

            def remember(info):
                nonlocal last_any
                info["end"] = m.end()
                prev_at[depth] = info
                nonlocal last_ko
                last_ko = info  # 「同項」の相手：前項も含む直前の引用
                if g["rel"] not in ("前条", "次条", "前項", "次項", "前各項"):
                    last_any = info  # 「同条」の相手：前項・前条などは含めない

            if kind in ("external", "other", "unknown"):
                ref.update(status=kind, target=None, prefix=title)
                refs.append(ref)
                remember({"title": None, "skip": kind, "prefix": title, "art": None, "para": None})
                continue

            # どの法令か
            if kind == "none":
                title = prev["title"] if chained else self_title
                ref["kind"] = "chained" if chained else "self"

            # どの条・項・号か
            art = para = item = None
            if g["rel"]:
                rel = g["rel"]
                i = art_order.index(r["art"])
                if rel == "前条":
                    art = art_order[i - 1] if i > 0 else None
                elif rel == "次条":
                    art = art_order[i + 1] if i + 1 < len(art_order) else None
                elif rel == "同条":
                    if last_any:
                        title, art = last_any["title"], last_any["art"]
                elif rel in ("前項", "次項"):
                    art = r["art"]
                    d = -1 if rel == "前項" else 1
                    para = str(int(r["para"]) + d) if r["para"] and r["para"].isdigit() else None
                elif rel == "同項":
                    if last_ko and last_ko["para"]:
                        title, art, para = last_ko["title"], last_ko["art"], last_ko["para"]
                elif rel == "前各項":
                    art = r["art"]
                else:  # 前号・次号・同号 は第1段階ではリンクにしない
                    ref.update(status="rel_skip", target=None)
                    refs.append(ref)
                    continue
                # 「同条第三項」「前項第二号」のように続く番号
                if g["rpara"] and rel in ("前条", "次条", "同条"):
                    para = str(k2i(g["rpara"]))
                if g["ritem"] and art:
                    para = para or "1"
                    item = sub_num(g["ritem"], g["ritem_sub"])
            elif g["art"]:
                art = sub_num(g["art"], g["art_sub"])
                para = str(k2i(g["para"])) if g["para"] else None
                item = sub_num(g["item"], g["item_sub"]) if g["item"] else None
            elif g["para2"]:
                # 項だけ: つながっていれば直前と同じ条、なければこの条
                art = prev["art"] if chained else r["art"]
                if kind == "named":  # 「法第二項」のような形はまず無い
                    art = None
                para = str(k2i(g["para2"]))
                item = sub_num(g["item2"], g["item2_sub"]) if g["item2"] else None
            else:
                # 号だけ: つながっていれば直前と同じ条・項、なければこの条・項
                if chained:
                    art, para = prev["art"], prev["para"] or "1"
                else:
                    art, para = r["art"], r["para"]
                item = sub_num(g["item3"], g["item3_sub"])

            if not art:
                ref.update(status="unresolved", target=None)
            else:
                key = (art,) if para is None else (art, para) if item is None else (art, para, item)
                ok = exists(title, key)
                ref.update(status="ok" if ok else "missing", target=(title, art, para, item))
            refs.append(ref)
            remember({"title": title, "art": art, "para": para})
    return self_title, amap, refs, rows


def fmt_num(art, para, item):
    """('1_2', '3', '4') → 第1条の2第3項第4号"""
    a = art.split("_")
    s = f"第{a[0]}条" + "".join(f"の{x}" for x in a[1:])
    if para:
        s += f"第{para}項"
    if item:
        s += f"第{item.replace('_', 'の')}号"
    return s


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    law_id = sys.argv[1] if len(sys.argv) > 1 else "325CO0000000071"
    self_title, amap, refs, _ = extract(law_id)
    st = Counter(r["status"] for r in refs)
    kinds = Counter(r["kind"] for r in refs if r["status"] == "ok")
    targets = Counter(r["target"][0] for r in refs if r["status"] == "ok")
    linkable = [r for r in refs if r["status"] in ("ok", "missing", "unresolved")]
    ok = st["ok"]

    lines = [f"# 引用の読み取り結果：{self_title}", "",
             f"- 拾った引用：{len(refs)} 件",
             f"- リンクにした（行き先が実在）：{ok} 件（16本の中を指す引用 {len(linkable)} 件のうち {ok / max(1, len(linkable)):.1%}）",
             f"- 行き先が見つからない：{st['missing']} 件／決められない：{st['unresolved']} 件",
             f"- 対象外（16本以外の法令 {st['external']}・附則や別表 {st['other']}・前号など {st['rel_skip']}・読替えの中 {st['quote']}・同法の相手不明 {st['unknown']}）",
             "", f"略称の対応表：{amap}", "",
             "## リンク先の法令", ""] + [f"- {t}：{c} 件" for t, c in targets.most_common()] + [
             "", "## 法令の決め方", ""] + [f"- {k}：{c} 件" for k, c in kinds.most_common()] + [
             "", "## 行き先が見つからない・決められない引用（先頭30件）", ""]
    for r in [r for r in refs if r["status"] in ("missing", "unresolved")][:30]:
        tgt = f"{r['target'][0]} {fmt_num(*r['target'][1:])}" if r["target"] else "-"
        lines.append(f"- 第{r['src'][0]}条 … 「{r['context']}」 → {tgt}")
    lines += ["", "## 16本以外の法令名（多い順）", ""]
    lines += [f"- {p}：{c} 件" for p, c in Counter(r["prefix"] for r in refs if r["status"] == "external").most_common(15)]

    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / f"links_{law_id}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 目で確かめるための見本（リンクにしたものから無作為に50件）
    random.seed(1)
    sample = random.sample([r for r in refs if r["status"] == "ok"], min(50, ok))
    with open(ROOT / "reports" / f"sample_{law_id}.tsv", "w", encoding="utf-8") as f:
        f.write("引用元\t前後の文\t読み取った行き先\t判定(手で記入)\n")
        for r in sample:
            f.write(f"第{r['src'][0]}条第{r['src'][1]}項\t{r['context']}\t{r['target'][0]} {fmt_num(*r['target'][1:])}\t\n")
    print("\n".join(lines[:12]))


if __name__ == "__main__":
    main()
