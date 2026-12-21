"""裁判所「裁判例検索」から、参照法条に税法を含む最高裁判例を取って data/hanrei/ に保存する。

使い方:  python tools/fetch_hanrei.py          （保存済みの判例は飛ばす）
         python tools/fetch_hanrei.py --force  （一覧も詳細も取り直す）
・最高裁判所タブ（search2）で「参照法条」に法令名を入れて検索し、出てきた判例の詳細ページを保存する
・詳細ページには 事件番号・裁判年月日・判示事項・裁判要旨・参照法条・全文PDF がある
・1ページごとに1.5秒あける
・出典：裁判所ウェブサイト（https://www.courts.go.jp/）
"""
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "hanrei"
SEARCH = "https://www.courts.go.jp/hanrei/search2/index.html"
DETAIL = "https://www.courts.go.jp/hanrei/{}/detail2/index.html"
# 参照法条で探す法令（施行令・施行規則も名前に含まれるので一緒に出てくる）。民法・会社法は数が多く税務と関係が薄いので入れない
LAWS = ["相続税法", "所得税法", "国税通則法", "租税特別措置法"]
UA = {"User-Agent": "Mozilla/5.0 (personal roppou-app; occasional fetch)"}


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read().decode("utf-8", "replace")


def search(law):
    ids, offset = [], 0
    while True:
        q = urllib.parse.urlencode({"filter[reference]": law, "offset": offset})
        html = get(f"{SEARCH}?{q}")
        time.sleep(1.5)
        found = list(dict.fromkeys(re.findall(r"\./\.\./(\d+)/detail2/", html)))
        ids += [i for i in found if i not in ids]
        total = int((re.findall(r"(\d+)件中", html) or ["0"])[0])
        offset += 30
        if not found or offset >= total:
            return ids, total


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    force = "--force" in sys.argv
    OUT.mkdir(parents=True, exist_ok=True)
    all_ids = {}
    for law in LAWS:
        ids, total = search(law)
        print(f"{law}: {total}件")
        for i in ids:
            all_ids.setdefault(i, []).append(law)
    (OUT / "_ids.json").write_text(json.dumps(all_ids, ensure_ascii=False, indent=1), encoding="utf-8")
    got = 0
    for i in all_ids:
        f = OUT / f"{i}.html"
        if f.exists() and not force:
            continue
        try:
            f.write_text(get(DETAIL.format(i)), encoding="utf-8")
            got += 1
        except Exception as e:
            print(f"  失敗 {i}: {e}")
        time.sleep(1.5)
    print(f"判例 {len(all_ids)}件（今回取得 {got}）")


if __name__ == "__main__":
    main()
