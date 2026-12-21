"""国税不服審判所「公表裁決事例要旨」のページを取って data/saiketsu/ に保存する。

使い方:  python tools/fetch_saiketsu.py          （保存済みは飛ばす）
         python tools/fetch_saiketsu.py --force  （取り直す：新しい裁決の反映）
・取るのは、アプリに入っている法令の分野（通則法・所得税法・相続税法・措置法）の目次と、その下の項目ページ
・1ページごとに1.5秒あける
・出典：国税不服審判所ホームページ（https://www.kfs.go.jp/service/MP/）
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "saiketsu"
BASE = "https://www.kfs.go.jp/service/MP/"
# 審判所の分類番号 → 分野名
CATS = {"01": "国税通則法関係", "02": "所得税法関係", "04": "相続税法関係", "12": "租税特別措置法関係"}
UA = {"User-Agent": "Mozilla/5.0 (personal roppou-app; occasional fetch)"}


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    force = "--force" in sys.argv
    for cat, name in CATS.items():
        d = OUT / cat
        d.mkdir(parents=True, exist_ok=True)
        idx = d / "index.html"
        if force or not idx.exists():
            idx.write_bytes(get(f"{BASE}{cat}/index.html"))
            time.sleep(1.5)
        html = idx.read_bytes().decode("cp932", errors="replace")
        pages = list(dict.fromkeys(re.findall(r'href="(?:/service/MP/\d+/)?(\d{10}\.html)"', html)))
        got = 0
        for p in pages:
            f = d / p
            if f.exists() and not force:
                continue
            try:
                f.write_bytes(get(f"{BASE}{cat}/{p}"))
                got += 1
            except Exception as e:  # 1ページの失敗で止めない
                print(f"  失敗 {cat}/{p}: {e}")
            time.sleep(1.5)
        print(f"{name}: 項目ページ {len(pages)}（今回取得 {got}）")


if __name__ == "__main__":
    main()
