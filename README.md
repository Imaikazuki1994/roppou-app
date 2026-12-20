# 自作六法アプリ（roppou-app）

有料の六法アプリの代わりを、e-Gov 法令API の無料データで自作する。計画書：https://claude.ai/artifact/27YXzzaDLzj9neqK6Nm9r8

## 構成

| 場所 | 役割 |
| --- | --- |
| `tools/laws.json` | 取り込む16本の法令名と法令ID |
| `tools/fetch_laws.py` | e-Gov 法令API v2 から本文(JSON)を取って `data/laws/` に保存（`--force` で取り直し） |
| `tools/linkparse.py` | 条文を表示順の行に平らにし、引用（「法第三条第一項」「前条」「同項」…）の行き先を当てる |
| `tools/build_data.py` | アプリ用の軽いデータ `app/data/` を作る（引用リンクを本文に埋め込む） |
| `tools/make_icons.py` | ホーム画面用アイコンを作る |
| `app/` | アプリ本体（素の HTML・CSS・JavaScript。ビルド不要）。このフォルダをそのまま公開すれば動く |
| `reports/` | 引用の読み取り結果 |

## 手順

```
python tools/fetch_laws.py      # 法令を取る（改正があったら --force）
python tools/build_data.py      # app/data/ を作り直す
python -m http.server 8642 --directory app   # 手元で確かめる → http://localhost:8642
```

アプリ本体（app.js など）を変えたら、`app/sw.js` の `SHELL` の番号を1つ上げる（端末の控えを入れ替えるため）。

## アプリの画面

- ホーム：全法令の検索、ブックマーク、法令一覧、「全法令を端末に保存」（オフライン用、約22MB）、ブックマークの書き出し・読み込み
- 目次：編章節と条の一覧、条番号へ移動（「19の2」など）、この法令内を検索
- 条文：引用はタップで行き先の条・項・号へ移動（色付けしてスクロール）、☆でブックマーク、前後の条へ
- 検索：空白で区切ると両方を含む項・号を探す。全法令か1本を選べる

附則・別表・読替え規定の「」の中の引用は未対応。
