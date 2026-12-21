"""国税庁HPから通達のページを取ってきて data/tsutatsu/<ID>/ に保存する。

使い方:  python tools/fetch_tsutatsu.py            (保存済みのページは飛ばす)
         python tools/fetch_tsutatsu.py --force    (全部取り直す：改正の反映)
         python tools/fetch_tsutatsu.py T-sozoku-kihon   (1つだけ)
・取るのは tools/tsutatsu.json の目次ページと、そこから同じフォルダ以下へリンクされたページだけ
・サイトに負担をかけないよう、1ページごとに1.5秒あける
・出典：国税庁ホームページ（各ページの URL）。利用条件は https://www.nta.go.jp/chuijiko/copy.htm
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONF = json.loads((ROOT / "tools" / "tsutatsu.json").read_text(encoding="utf-8"))
UA = {"User-Agent": "Mozilla/5.0 (personal roppou-app; monthly fetch)"}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=60).read()


def decode(b):
    for enc in ("utf-8", "cp932"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("cp932", errors="replace")


def page_list(conf, index_html):
    """目次ページから、同じフォルダ以下の本文ページを表示順に（重複なく）集める。"""
    base_dir = conf["index"].rsplit("/", 1)[0] + "/"
    seen, out = set(), []
    for href in re.findall(r'<a[^>]+href="([^"#]+)(?:#[^"]*)?"', index_html):
        url = urllib.parse.urljoin(conf["index"], href)
        if url.startswith(base_dir) and url.endswith(".htm") and "/kaisei/" not in url and url != conf["index"]:
            if url not in seen:
                seen.add(url)
                out.append(url)
    return out


def local_path(conf, url):
    base_dir = conf["index"].rsplit("/", 1)[0] + "/"
    rel = url[len(base_dir):] if url.startswith(base_dir) else url.rsplit("/", 1)[1]
    return ROOT / "data" / "tsutatsu" / conf["id"] / rel


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    force = "--force" in sys.argv
    only = [a for a in sys.argv[1:] if not a.startswith("--")]
    for conf in CONF:
        if only and conf["id"] not in only:
            continue
        idx_path = local_path(conf, conf["index"])
        if force or not idx_path.exists():
            idx_path.parent.mkdir(parents=True, exist_ok=True)
            idx_path.write_bytes(get(conf["index"]))
            time.sleep(1.5)
        pages = page_list(conf, decode(idx_path.read_bytes()))
        got = 0
        for url in pages:
            path = local_path(conf, url)
            if path.exists() and not force:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                path.write_bytes(get(url))
                got += 1
            except Exception as e:  # 1ページの失敗で全体を止めない
                print(f"  失敗 {url}: {e}")
            time.sleep(1.5)
        (idx_path.parent / "_pages.json").write_text(json.dumps(pages, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{conf['title']}: ページ {len(pages)}（今回取得 {got}）")


if __name__ == "__main__":
    main()
