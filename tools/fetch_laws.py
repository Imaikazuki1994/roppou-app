"""e-Gov法令API v2 から laws.json に並べた法令の本文(JSON)を取ってきて data/laws/ に保存する。

使い方:  python tools/fetch_laws.py          (保存済みのものは飛ばす)
         python tools/fetch_laws.py --force  (全部取り直す)
標準ライブラリだけで動く。サイトに負担をかけないよう、1本ごとに2秒あける。
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://laws.e-gov.go.jp/api/2/law_data/{}?law_full_text_format=json"


def main():
    force = "--force" in sys.argv
    laws = json.loads((ROOT / "tools" / "laws.json").read_text(encoding="utf-8"))
    out_dir = ROOT / "data" / "laws"
    out_dir.mkdir(parents=True, exist_ok=True)
    for law in laws:
        path = out_dir / f"{law['id']}.json"
        if path.exists() and not force:
            print(f"skip  {law['title']}")
            continue
        raw = urllib.request.urlopen(API.format(law["id"]), timeout=120).read()
        data = json.loads(raw)  # 壊れたデータを保存しないよう、読めることを確かめる
        title = data["revision_info"]["law_title"]
        if title != law["title"]:
            raise SystemExit(f"法令名が違う: {law['id']} は {title}（期待 {law['title']}）")
        path.write_bytes(raw)
        print(f"saved {title}  {len(raw) // 1024}KB  施行日 {data['revision_info']['amendment_enforcement_date']}")
        time.sleep(2)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
