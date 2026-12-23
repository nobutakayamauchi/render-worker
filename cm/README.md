# AI CM Render | RTS-Signal-Feeds の差分描画

開発優先度 **S**。同じCMの見出しや金額を差し替えるとき、変更前の構図や動きを保ち、必要なフレームだけ描き直す。

この例では、架空の介護求人の駐車料金を4日間比較する。[元の照合例](https://github.com/nobutakayamauchi/RTS-Signal-Feeds/blob/main/examples/saved-watch/report.md)の2日目は500円。差し替え後の数字はテスト用。出力は720×1280、24 fps、16秒、音声なしのH.264 MP4。

## 使い方

Linux、Python 3.10以降、Pillow、g++（C++17・OpenMP）、FFmpeg（libx264）とffprobe、Noto Sans CJK Bold、DejaVu Sans Boldが必要。フォントの場所は [masks.py](masks.py) を参照。リポジトリのルートで実行する。

```bash
python3 cm/render.py --output cm/.work/original.mp4
cp cm/example.json cm/.work/edit.json
```

`cm/.work/edit.json` の `ja.headline` だけを「夜勤の報酬、変わった？」に変更する。まず変更範囲を確認し、次に別名で書き出す。

```bash
python3 cm/render.py --input cm/.work/edit.json --plan
python3 cm/render.py --input cm/.work/edit.json --output cm/.work/edited.mp4
python3 cm/render.py --input cm/.work/edit.json --full --output cm/.work/reference.mp4
```

- `--plan` はコンパイルと文字マスク作成、キャッシュの検査まで行う。動画の描画・圧縮は行わない。
- `redraw` と `reuse` はフレーム数。`ranges` は0始まりで両端を含む。`changed_nodes` は前回から変化した文字マスクのID。初回や前回の索引を読めないときは `null`。
- `--full` はキャッシュに触れず、全フレームを描画する。両方式の `sequence_id` を比べると、圧縮前の全フレームが揃っているか確認できる。同じ出力名を指定すると検査後に置き換える。
- `--lang en` で英語版を作成できる。4日間の駐車料金は無料、有料、記載なし、無料の順。金額から差引額を計算する。判定の文言や演出はこの順序専用。
- `--cache DIR` で保存先を変更できる。案件ごとに同じ専用ディレクトリを使う。既定は `cm/.work`。キャッシュは言語ごとに約1.06 GB、全更新時は一時領域を含め約2.13 GBを使う。外部から受け取ったキャッシュは使わない。

## 固定するものと更新するもの

1. [night.cpp](night.cpp) は街・看板・カメラの配置、乱数の種418、各時刻の動きを固定する。雨や反射を含め、絶対フレーム番号から同じ場面を再構成する。描画する先頭位置やスレッド数に依存しない。
2. 文字マスク43個には固定IDがある。金額の変更は看板、説明、差引額、履歴の各マスクに伝わる。マスクの寸法と画素をまとめて比較するため、同じ大きさの文字の変更も検出できる。
3. 描画と依存関係の判定は字幕の表示関数と看板の切替関数を共有する。半透明の終端画面や路面反射も考慮する。浮動小数点での混色の影響を考え、最初の看板は全フレームの依存に残す。
4. フレームのキーは実行ファイル、出力形式、実行環境の識別情報、絶対番号、使用するマスクのIDと内容から決める。実行ファイルの変更は全編を無効にする。変更のある連続区間をC++に渡し、内部で最大8枚ずつ並列処理する。
5. 言語ごとに排他制御し、再利用時に各フレームの長さとキー込みのチェックサムを検査する。索引だけでは再利用しない。新規フレームと動画は一時領域に書き、FFmpegの正常終了とffprobeの検査後にファイルごとに置き換える。

再描画の最小単位は画面全体の1フレーム。変更のないフレームもMP4の圧縮には毎回通す。削減できるフレーム数と、所要時間や利用枠の削減率はそれぞれ異なる。既存のHTML版とStandard v2のカット間の連続性検査はそのまま利用できる。自動受付や公開処理は追加していない。

## 反証テストと再検証

```bash
node scripts/check.mjs
python3 cm/test_render.py -v
OMP_NUM_THREADS=4 python3 cm/test_integration.py
```

実動画テストは上から順に同じ作業領域を使い、見出し・料金の各変更後に独立した全編描画と384枚すべてのRGBハッシュとMP4のハッシュを照合する。

| 変更または障害 | 再描画範囲 | 描画枚数 | 再利用枚数 |
|---|---|---:|---:|
| 初回 | 0〜383 | 384 | 0 |
| 日本語版で英語見出しだけ編集 | なし | 0 | 384 |
| 日本語見出しだけ編集 | 0〜83 | 84 | 300 |
| 駐車代500円から1,500円へ変更 | 106〜383 | 278 | 106 |
| 3番の1バイトを反転、278番を切り詰めて同時実行 | 3、278。後続はなし | 2、0 | 382、384 |

短時間の試験では離れた変更範囲、スレッド数の違い、不正な入力、書き出し失敗時の保護も確認する。

街路の表現は [cpp-3d-styles の作例503](https://github.com/petergpt/cpp-3d-styles/blob/main/skills/code-to-video-cpp/library/recipes/503.json) を参考にした専用実装。[参考元ライセンス](REFERENCE-LICENSE.txt)を同梱。
