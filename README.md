# 自作六法アプリ（roppou-app）

有料の六法アプリの代わりを、e-Gov 法令API の無料データで自作する。計画書：https://claude.ai/artifact/27YXzzaDLzj9neqK6Nm9r8

## 構成

| 場所 | 役割 |
| --- | --- |
| `tools/laws.json` | 取り込む16本の法令名と法令ID |
| `tools/fetch_laws.py` | e-Gov 法令API v2 から本文(JSON)を取って `data/laws/` に保存（`--force` で取り直し） |
| `tools/linkparse.py` | 条文を表示順の行に平らにし、引用（「法第三条第一項」「前条」「同項」…）の行き先を当てる |
| `tools/build_data.py` | アプリ用の軽いデータ `app/data/` を作る（引用リンクを本文に埋め込む） |
| `tools/tsutatsu.json` | 取り込む通達（国税庁HPの目次ページと、本文中の略語「法」「令」「措置法」などがどの法令か） |
| `tools/fetch_tsutatsu.py` | 国税庁HPから通達のページを取って `data/tsutatsu/` に保存（1ページごとに1.5秒あける。`--force` で取り直し） |
| `tools/build_tsutatsu.py` | 通達をアプリ用データにする。引用を法令へのリンクにし、法令の条→通達の逆引き表 `app/data/tsutatsu_map.json` を作る |
| `tools/fetch_saiketsu.py` | 国税不服審判所の公表裁決事例要旨（通則法・所得税法・相続税法・措置法の分野）を `data/saiketsu/` に保存 |
| `tools/fetch_hanrei.py` | 裁判所の裁判例検索（最高裁）で、参照法条に税法を含む判例の詳細ページを `data/hanrei/` に保存 |
| `tools/build_cases.py` | 裁決・判例をアプリ用データ（`C-saiketsu` `C-hanrei`）にし、条との紐付けを逆引き表に足す |
| `tools/make_icons.py` | ホーム画面用アイコンを作る |
| `app/` | アプリ本体（素の HTML・CSS・JavaScript。ビルド不要）。このフォルダをそのまま公開すれば動く |
| `reports/` | 引用の読み取り結果 |

## 手順

```
python tools/fetch_laws.py      # 法令を取る（改正があったら --force）
python tools/build_data.py      # app/data/ を作り直す
python tools/fetch_tsutatsu.py  # 通達を取る（改正があったら --force）
python tools/build_tsutatsu.py  # 通達を app/data/ に足す（build_data.py の後に必ず実行）
python tools/fetch_saiketsu.py  # 裁決要旨を取る
python tools/fetch_hanrei.py    # 最高裁判例を取る
python tools/build_cases.py     # 判例・裁決を足す（build_tsutatsu.py の後に必ず実行）
python -m http.server 8642 --directory app   # 手元で確かめる → http://localhost:8642
```

アプリ本体（app.js など）を変えたら、`app/sw.js` の `SHELL` の番号を1つ上げる（端末の控えを入れ替えるため）。

## アプリの画面

- ホーム：全法令の検索、ブックマーク、法令一覧、「全法令を端末に保存」（オフライン用、約22MB）、ブックマークの書き出し・読み込み
- 目次：編章節と条の一覧、条番号へ移動（「19の2」など）、この法令内を検索
- 条文：引用はタップで行き先の条・項・号へ移動（色付けしてスクロール）、☆でブックマーク、前後の条へ
- 検索：空白で区切ると両方を含む項・号を探す。全法令か1本を選べる

- 通達：法令と同じ画面で読める。番号（「19の2-1」など）で移動。法令の条文の下に「関係する通達」が出る（財産評価基本通達は条との対応がないので出ない）

- 判例・裁決：要旨と原文リンク。法令の条文の下に「関係する判例・裁決」が出る。紐付けは、判例は参照法条、裁決は要旨中の引用から。「（…改正前のもの）」の引用は今の条とずれることがあるので結ばない

データの版（index.json の `v` `mapv`）は中身から作るので、作り直すと端末の控えも自動で入れ替わる。

附則・別表・読替え規定の「」の中の引用は未対応。

通達の出典：国税庁ホームページ（各ページの URL）を加工して作成。利用条件は https://www.nta.go.jp/chuijiko/copy.htm （公共データ利用規約 第1.0版：出典と加工した旨を書けば利用可。国が作ったように見せてはいけない）。
