> これは [README.md](README.md) の日本語訳です。`main` の README.md（コミット [`c91fd38df755ba744ef32886162e6d2273925b64`](https://github.com/iamahsanmehmood/openskp/commit/c91fd38df755ba744ef32886162e6d2273925b64)）を基準に翻訳しました。英語版の README と同期を保てるよう、引き続き更新していきます。内容に差異がある場合は、[英語版の README](README.md) が正式な版となります。

<div align="center">

[English](README.md) · [Português (Brasil)](README.pt-BR.md) · **日本語** · [Español](README.es.md) · [Türkçe](README.tr.md)

<img src="assets/logo.png" width="150" alt="OpenSKP ロゴ"/>

# OpenSKP

**SketchUp の `.skp` ファイルを読み、書き、変換する。SketchUp も SDK もライセンスキーも不要。**

Python · TypeScript · .NET · Dart · C++ · Rust

[![PyPI](https://img.shields.io/pypi/v/openskp.svg?logo=pypi&logoColor=white&label=pypi)](https://pypi.org/project/openskp/)
[![npm](https://img.shields.io/npm/v/openskp.svg?logo=npm&logoColor=white)](https://www.npmjs.com/package/openskp)
[![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?logo=nuget&logoColor=white)](https://www.nuget.org/packages/OpenSkp)
[![Pub](https://img.shields.io/pub/v/openskp.svg?logo=dart&logoColor=white&label=pub.dev)](https://pub.dev/packages/openskp)
[![C++](https://img.shields.io/github/v/release/iamahsanmehmood/openskp?filter=cpp-v*&logo=cplusplus&logoColor=white&label=cpp)](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-)
[![crates.io](https://img.shields.io/crates/v/openskp.svg?logo=rust&logoColor=white&label=crates.io)](https://crates.io/crates/openskp)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
<br>
[![Total downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamahsanmehmood%2Fopenskp%2Fbadges%2Fdownloads-total.json)](https://github.com/iamahsanmehmood/openskp/blob/badges/downloads.json)
[![PyPI downloads](https://static.pepy.tech/badge/openskp/month)](https://pepy.tech/projects/openskp)
[![npm downloads](https://img.shields.io/npm/dm/openskp.svg?logo=npm&logoColor=white)](https://www.npmjs.com/package/openskp)
[![NuGet downloads](https://img.shields.io/nuget/dt/OpenSkp.svg?logo=nuget&logoColor=white&label=nuget%20downloads)](https://www.nuget.org/packages/OpenSkp)
[![pub.dev downloads](https://img.shields.io/pub/dm/openskp.svg?logo=dart&logoColor=white&label=pub.dev%20downloads)](https://pub.dev/packages/openskp)
[![crates.io downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamahsanmehmood%2Fopenskp%2Fbadges%2Fdownloads-crates.json)](https://crates.io/crates/openskp)
[![Contributors](https://img.shields.io/github/contributors/iamahsanmehmood/openskp.svg)](https://github.com/iamahsanmehmood/openskp/graphs/contributors)
[![GitHub Stars](https://img.shields.io/github/stars/iamahsanmehmood/openskp?style=social)](https://github.com/iamahsanmehmood/openskp)

### [ブラウザで試す](https://iamahsanmehmood.github.io/openskp/) · [ドキュメント](https://iamahsanmehmood.github.io/openskp/docs/) · [openskp.com](https://openskp.com) · [ディスカッション](https://github.com/iamahsanmehmood/openskp/discussions)

<img src="assets/demo.gif" width="760" alt="1 棟の住宅: OpenSKP が .skp ファイルを読み込み、GLB、IFC、DXF などに変換し、コードからもう一度書き出す"/>

<sub>1 棟の住宅を、SketchUp なしで OpenSKP が読み込み、変換し、コードからもう一度書き出したもの。3D 画像は Blender でレンダリング。試すための小さなモデル: [modern_house.skp](examples/web-viewer/samples/modern_house.skp)（[Python スクリプト](examples/web-viewer/samples/make_modern_house.py)で作成）。</sub>

</div>

**90 秒でわかる OpenSKP（英語音声）:**

https://github.com/user-attachments/assets/0f240ab2-31e0-4981-aa88-7525aa6175a6

<sub>音楽: "Cipher"、Kevin MacLeod (incompetech.com)、[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。</sub>

**スキャンした 25 枚の図面から、住宅をまるごと:**

<div align="center">
<a href="https://openskp.com/blog/robie-house-from-25-drawings.html"><img src="docs/assets/ai-modeling/robie-drawings-to-model.gif" width="760" alt="AI エージェントがスキャンした 25 枚の図面を整理して読み取り、ロビー邸を版を重ねながら組み立て、モデルを平面図に重ねる"/></a>
</div>

AI エージェントが、AI エージェント向けツール [SAIE](https://github.com/iamahsanmehmood/saie) を使ってフランク・ロイド・ライトのロビー邸の 1963 年の図面を読み取り、OpenSKP が `.skp` ファイルを書き出しました。その間、SketchUp は一度も開いていません。モデルの画像の作成も確認も、エージェントが自分で行いました。主階平面図では、エッジの 95 % が図面の線から 50 mm 以内に収まっています。**[動画を見る（英語）](https://openskp.com/blog/robie-house-from-25-drawings.html)** · **[住宅を 3D で回してみる](https://openskp.com/viewer/?model=robie)** · **[測定方法（英語）](https://github.com/iamahsanmehmood/saie/blob/main/examples/robie-house/README.md)**

<sub>図面: Historic American Buildings Survey, Library of Congress.</sub>

**1 行で始める:**

```bash
pip install openskp
```

```python
from openskp import SkpFile
from openskp.export import glb

skp = SkpFile.open("house.skp")
model = skp.parse()                  # layers, components, faces, materials, scenes ...
glb.export(skp, "house.glb")         # ... or OBJ, STL, PLY, DXF, IFC4 and JSON
```

同じことを [TypeScript](#-typescript--javascript)、[.NET](#-net--c)、[Dart](#-dart--flutter)、[C++](#%EF%B8%8F-c17--cmake)、[Rust](#-rust) でも。

<div align="center">

**⭐ OpenSKP が役に立ったら、[スターを付けてください](https://github.com/iamahsanmehmood/openskp)。他の人が見つけやすくなります。**

**手伝いたい？** まずは [good first issue](https://github.com/iamahsanmehmood/openskp/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) から始めるか、[Discussions](https://github.com/iamahsanmehmood/openskp/discussions) で質問してください。

[クイックスタート](#-クイックスタート) · [機能](#-機能) · [アドオン](#-blenderfreecadunreal-のアドオン) · [AI による生成](#-ai-でも作られている) · [AI エージェント向けの SAIE](https://openskp.com/saie/) · [紹介された記事](#-紹介) · [実運用での利用](#-実運用での利用) · [OpenSKP で作られたもの](#-openskp-で作られたもの) · [ドキュメント](#-ドキュメント) · [コントリビュート](#-コントリビュート)

</div>

---

## 🌟 OpenSKP とは？

OpenSKP は、SketchUp（`.skp`）ファイルのためのオープンソースツールキットで、すべてリバースエンジニアリングによって作られています。各言語がそれぞれネイティブの実装を持ち、共通コアを包むバインディングではありません。

- **読み込み**: SketchUp 2021 以降のファイルと、SketchUp 3〜2020 のクラシックなファイル（[既知の例外](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)）から、ジオメトリ、マテリアルとテクスチャ、コンポーネント、タグ、シーン、寸法、属性を読み取ります。
- **書き込み**: 実物の編集可能なモデルをゼロから作ることも、`open_existing()` で既存ファイルを拡張することもできます。`create()` と `open_existing()` はどの言語でも SketchUp 2017 のクラシック形式で保存し、Python、TypeScript、.NET、Rust は SketchUp 2021 以降のファイルも書き出します（`create_vff()`、`createVff()`、`SkpCreate.NewVffFile()`）。Dart の `createVff()` は基本部分に対応しています。どのライターも SketchUp で作ったファイルを必要としません。空のドキュメントはコード内で組み立てられます。[書き込み機能](docs/DEVELOPER_GUIDE.md#write-capabilities)と[各ライターの検証方法](docs/LANGUAGE_PARITY.md#writer-validation)を参照してください。
- **変換**: CAD や BIM の SDK なしで GLB、OBJ、STL、PLY、DXF、IFC4、COLLADA（`.dae`）、Google Earth KMZ、JSON に変換できます。Fragments（`.frag`）への変換と読み込みも可能です。[エクスポート機能](docs/DEVELOPER_GUIDE.md#export-capabilities)を参照してください。
- **整理と点検**: `purge` で未使用のコンポーネント、マテリアル、タグを取り除き、`repair` で壊れた 2021 以降のファイルを直せます（Python と TypeScript）。モデルの健全性レポート、2 つのファイルの比較、数量の拾い出しもできます（Python）。[パージ](docs/PURGE.md)、[修復](docs/REPAIR.md)、[健全性](docs/HEALTH.md)、[差分](docs/DIFF.md)、[数量](docs/QUANTITIES.md)を参照してください。
- **コード生成**: モデルを再構築するコードを生成できます。AI コーディングエージェントの出発点にしたり、2 つのモデルをテキストとして比較したりするのに使えます。[ファイルからのコード生成](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file)を参照してください。

6 言語すべてが公開済みのパッケージです。すべての機能がすべての言語にあるわけではありません。[言語別の機能表](#-言語別の機能サポート)を参照してください。

> [!IMPORTANT]
> このプロジェクトは、プロプライエタリなバイナリ形式をリバースエンジニアリングして作られています。Trimble Inc. や SketchUp とは提携しておらず、承認も受けていません。

### 誰のためのもの？

- **3D・CAD・BIM ソフトウェアの開発者** — 自分のアプリで `.skp` ファイルを Windows、macOS、Linux、あるいはブラウザ上で開いたり保存したりしたい人。SketchUp の SDK は不要です。[すでに使っているプロジェクト](#-実運用での利用)を参照してください。
- **Web 開発者** — SketchUp モデルをページに載せたい人。サーバーで GLB に変換するか、[Web ビューア](https://iamahsanmehmood.github.io/openskp/)のようにブラウザで直接読めます。
- **BIM・建設チーム** — SketchUp モデルをパイプラインの中で IFC4、DXF、Fragments として必要とする人。サーバー上でも CI の中でも動きます。
- **Blender・FreeCAD・Unreal ユーザー** — とにかく `.skp` を開きたいだけの人。[アドオン](#-blenderfreecadunreal-のアドオン)を入れるだけで、コードは要りません。
- **モデルデータを扱う人** — モデルのフォルダから[機械学習データセット](docs/DATASET.md)を作ったり、共有する前にファイルがどこを経由してきたかを[検査してきれいに](docs/PROVENANCE.md)したりしたい人。
- **AI コーディングエージェント** — [ライター API だけで](#-ai-でも作られている)本物の SketchUp モデルを組み立てられます。

### 1.11.0 の新機能

- **単独エッジが正しい位置に**: インスタンスを保つシーンで、自身の原点から 100 m より遠くに描かれた部品の単独エッジが、再び面と同じ位置に来ます。6 言語すべてで修正しました。
- **クラシックファイルのシーン**: すべての言語で書き出せるようになりました（`add_scene` / `addScene` / `AddScene` — カメラと非表示にするタグ）。
- **Dart で SketchUp 2021 以降のファイルを書き出し**（`createVff()`）: 現在は面、単色マテリアル、タグ、コンポーネント、グループに対応しています。
- **パストレーサー向けの GLB**（Python）: `openskp convert model.skp out.glb --single-surface` は各面を両面表示の 1 枚として書き出します。Blender Cycles などのレンダラー向けです。
- **Rust が crates.io に登場**: `cargo add openskp`。新しい `layer_by_id()` で、面やエッジのレイヤー ID からレイヤーを取得できます。

アップグレード時の注意を含む全詳細: [CHANGELOG.md](CHANGELOG.md#1110--2026-12-16--all-5-languages) · [リリースノート](https://openskp.com/release-notes.html#v1-11-0)

---

## ✨ 機能

| 機能 | 状態 | 説明 |
|:--------|:------:|:------------|
| **SKP 2021 以降（VFF）のパース** | ✅ | モダンな VFF バイナリコンテナを完全サポート |
| **クラシック SKP 3〜2020（MFC）のパース** | ✅ | クラシックな MFC `CArchive` コンテナ。VFF と同じ形の出力になります。SketchUp 3〜2020 に対応していますが、実在する SketchUp 5 のファイル 1 件について既知のギャップがあります — [docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support) を参照 |
| **3D ジオメトリの抽出** | ✅ | 頂点、エッジ、面、法線、UV 座標 |
| **コンポーネント階層** | ✅ | 入れ子になったコンポーネント定義とインスタンスの変換行列 |
| **シーンのベイク / 三角形分割** | ✅ | オプトインのシーンベイク: 配置済みのシーングラフ全体をワールド座標に解決し、三角形分割して GLB にそのまま渡せる形にします。6 言語すべてで利用可能 |
| **レイヤー / タグ** | ✅ | 色と表示状態（`hidden`）を持つレイヤー定義。6 言語すべてで公開 |
| **マテリアルとテクスチャ** | ✅ | マテリアルのプロパティ、色、透明度、色付きマテリアル、埋め込みテクスチャ画像 |
| **スタイル** | ✅ | `styles[].front_color`/`back_color`（2021 以降）、モデルの面の色 `face_front_color`/`face_back_color`（[#533](https://github.com/iamahsanmehmood/openskp/issues/533)）、`color_by_tag`（[#697](https://github.com/iamahsanmehmood/openskp/issues/697)）が SketchUp 4〜2025 で利用可能。シーンでは塗装されていない面がこれらの色で表示されます |
| **ダイナミックコンポーネント** | ✅ | インスタンス、面、定義、モデルの属性辞書（ダイナミックコンポーネントの数式とオプション）を、すべての値型で、2021 以降と 2021 以前の両方のファイルで — [表](docs/LANGUAGE_PARITY.md#2-feature-matrix)を参照 |
| **可観測性** | ✅ | オプトインの進捗報告と、位置情報を持つ構造化されたパースエラー — [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) を参照 |
| **GLB / OBJ / STL / PLY / DXF 3D / COLLADA / KMZ / IFC4 / JSON への変換** | ✅ | glTF（GLB）、Wavefront OBJ、STL、PLY、DXF 3D（AutoCAD ポリフェイスメッシュ）、COLLADA（`.dae`）、Google Earth KMZ、IFC4（BIM）、JSON メタデータへの、サードパーティ製 CAD/BIM SDK を使わないゼロからのネイティブ変換。6 言語すべてで利用可能。OpenUSD（`.usda`）は Python で利用可能 — [エクスポート機能](docs/DEVELOPER_GUIDE.md#export-capabilities)を参照 |
| **Fragments（.frag）への変換** | ✅ | IFC を介さずに SketchUp → [ThatOpen Fragments](https://github.com/ThatOpen/engine_fragment) へ直接エクスポートし、BIM の Web ビューアで使えます。Python（`openskp[fragments]`）、TypeScript、.NET（`OpenSkp.Fragments`）、C++、Rust で公開済み。Dart（`openskp_fragments`）は `main` 上のみ（pub.dev 未公開）。[docs/LANGUAGE_PARITY.md § Fragments](docs/LANGUAGE_PARITY.md#fragments-frag-support) と [Fragments エクスポート](docs/DEVELOPER_GUIDE.md#fragments-export)を参照 |
| **Fragments（.frag）ファイルの読み戻し** | ✅ | `.frag` の `SHELL` ジオメトリを `InstancedScene` としてパースします（`CIRCLE_EXTRUSION` のサンプルは警告とともにスキップ）。Python は本物の ThatOpen `IfcImporter` ファイルと OpenSKP の出力の両方で検証済み。TypeScript、.NET、Dart（`main` 上、未公開）、C++、Rust は OpenSKP のラウンドトリップで検証済み。[docs/LANGUAGE_PARITY.md § Fragments](docs/LANGUAGE_PARITY.md#fragments-frag-support) と [.frag ファイルの読み戻し](docs/DEVELOPER_GUIDE.md#reading-a-frag-file-back)を参照 |
| **ネイティブな `.skp` ファイルの書き込み** | ✅ | `.skp` ファイルをゼロから作成 — ジオメトリ（本物の円弧・円曲線、自由曲線ポリライン、穴のあいた面、非平面の自動三角形分割を含む）、ソリッド/テクスチャ付きマテリアル、レイヤー、入れ子のコンポーネント定義とグループ、インスタンスの回転と表示状態、カスタム属性辞書。実行時に SDK は不要 — Python と C++ は SketchUp の C ライブラリと突き合わせて検証し、6 言語すべてが同じバイト列を書き出すことを CI で検証しています（ランダムな ID と日時を除く）。[ライターの検証](docs/LANGUAGE_PARITY.md#writer-validation)と[書き込み機能](docs/DEVELOPER_GUIDE.md#write-capabilities)を参照 |
| **既存の `.skp` ファイルの編集** | ✅ | 既存のレガシー形式ファイルを読み込んで拡張 — そのマテリアル、レイヤー、コンポーネント定義を再利用し、新しいジオメトリやインスタンスを追加して新しいファイルとして保存します。6 言語すべて。[既存ファイルの編集](docs/DEVELOPER_GUIDE.md#editing-an-existing-file)を参照 |
| **ファイルから再構築コードを生成** | ✅ | パース済みの `.skp` ファイルを、人が読めて再実行できるソースコードに変換します。同じ言語のライター API を呼んでモデルを再構築するコードで、マテリアル、テクスチャ、レイヤー、入れ子定義、穴、インスタンス単位の塗装と名前も含みます。6 言語すべて。[ファイルからのコード生成](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file)を参照 |
| **AI コーディングエージェント対応** | ✅ | 汎用的でよく文書化されたライター API（オブジェクト専用のヘルパーは不要）を AI コーディングエージェントが自由に組み合わせられます。2 体の AI コーディングエージェントによる 5 つの生成モデルで実証済み。いずれも自然言語または参考写真のプロンプトから、プリミティブ用ライブラリを使わずに作られたもの。[AI 生成モデル](docs/AI_MODELING.md)を参照 |
| **ストリーミング / 低メモリのパース** | ✅ | 6 言語すべてが 2021 以降のファイルをコンポーネント定義 1 つずつたどるので、必要なメモリはファイル全体ではなく最大の定義の分だけです（TypeScript の完成した `SkpModel` は、約 300 MB のファイルで V8 のヒープ上限に達することがあります）— [メモリアーキテクチャ](docs/ARCHITECTURE.md#memory-architecture)と[パフォーマンス](docs/DEVELOPER_GUIDE.md#performance)を参照 |
| **SketchUp SDK 不要** | ✅ | SketchUp のインストールもライセンスも不要。TypeScript、.NET、Dart、Rust はネイティブ依存を使いません。C++ は CMake を通して `miniz`、`TinyGLTF`、`FlatBuffers` のヘッダーをプライベートにビルドします。Python は `numpy`、`shapely`、`mapbox_earcut`（ビルド済みネイティブホイール）、`trimesh`、`defusedxml` を必要とします |
| **クロスプラットフォーム** | ✅ | Linux、macOS、Windows で動作 |

---

## 📺 紹介

OpenSKP と、その Blender・FreeCAD アドオンは、建築向け Blender の YouTube チャンネル [Blender 3D Architect](https://www.youtube.com/@blender3darchitect) で紹介されました:

<table>
<tr>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=q-Gjsa4tuPU"><img src="https://img.youtube.com/vi/q-Gjsa4tuPU/mqdefault.jpg" alt="Blender and FreeCAD Can Now Read and Write SketchUp Files（動画）" width="100%"></a><br>
<b>Blender and FreeCAD Can Now Read and Write SketchUp Files</b><br>
<sub>Blender 3D Architect · 2026 年 10 月</sub>
</td>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=M43s__dC3FM"><img src="https://img.youtube.com/vi/M43s__dC3FM/mqdefault.jpg" alt="Blender 5.3 Just Made Importing SketchUp Files Easier Than Ever（動画）" width="100%"></a><br>
<b>Blender 5.3 Just Made Importing SketchUp Files Easier Than Ever</b><br>
<sub>Blender 3D Architect · 2026 年 11 月</sub>
</td>
</tr>
</table>

そのほか、次の媒体でも取り上げられています:

- **Blender 3D Architect:** [BIMCraft Just Broke Revit's File Lock-In](https://www.youtube.com/watch?v=0uX-DMzZo10) — BIMCraft を「OpenSKP が SketchUp 界にもたらしたのと同じ種類のブレークスルー」と評しています
- **Hacker News:** オープンソースの SketchUp 代替「KetchUp」に関する[トップページのスレッド](https://news.ycombinator.com/item?id=50418176)で、コメント投稿者が OpenSKP を使って SketchUp ファイルを読んでいると言及しています
- **Digital Production:** [IngeTrazo: A Home for the Render Farm](https://digitalproduction.com/2026/10/08/ingetrazo-open-source-architectural-modelling/) — IngeTrazo が OpenSKP 経由で `.skp` をインポートしていることを紹介

---

## 🏭 実運用での利用

OpenSKP は単なるライブラリではありません。実際に稼働している本番アプリケーションの背後で SketchUp をパースするエンジンです:

| プロジェクト | 説明 | OpenSKP の使われ方 |
|:--------|:-------------|:---------------------|
| <img width="82" height="69" alt="image" src="https://frame-smart.com/assets/img/logo.png" /> [FrameSmart](https://frame-smart.com/) | 3D モデルをメタデータ（IFC、SketchUp など）ごと閲覧・共有・共同作業するための 3D コラボレーションプラットフォーム（Linux 上でホスト）。 | FrameSmart の SketchUp インポートパイプライン全体を、端から端まで支えています。 |
|<img width="82" height="69" alt="image" src="https://ingetrazo.com/images/logo.png" /> [IngeTrazo](https://ingetrazo.com/) | 土木工学と建築のための、無料で Linux ファーストの 3D モデラー。BIM → IFC の橋渡しを持つ SketchUp 代替です。 | IngeTrazo の Wine + プロプライエタリな SketchUp DLL 依存を置き換え、ネイティブな `.skp` インポートのバックエンドになりました。 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="assets/users/rayscaper-dark.svg" /><img width="120" alt="Rayscaper" src="assets/users/rayscaper-light.svg" /></picture> [Rayscaper](https://rayscaper.com/) | モデリング中にライブで更新される、SketchUp 向けのフォトリアルレンダリングプラグイン。 | OpenSKP を通して `.skp` モデルを読み込みます。 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="assets/users/modlumi-dark.svg" /><img width="120" alt="Modlumi" src="assets/users/modlumi-light.svg" /></picture> [Modlumi](https://modlumi.com/) | 独立系デザイナーや職人のための実用的な 3D モデリングアプリ。Windows とブラウザで動作します。 | OpenSKP を通して既存の `.skp` モデルを開いてインポートします。 |
| [Sawhorse](https://sawhorse3d.com/) | 木工やメイカーのための、無料でローカルファーストの SketchUp 風プッシュ/プルモデラー。ブラウザとデスクトップで動作します。 | `openskp` npm パッケージを通して `.skp` ファイルを開きます。 |
| <img width="56" height="56" alt="DrawPull" src="assets/users/drawpull.svg" /> [DrawPull](https://drawpull3d.com/) | デスクトップとタブレット向けの、建築・デザインのための高速でクロスプラットフォームな 3D プッシュ/プルモデラー。 | OpenSKP の C++ ライブラリを通して `.skp` モデルをネイティブにインポート・エクスポートします。 |

自分のプロジェクトで OpenSKP を使っていますか？ [Issue](https://github.com/iamahsanmehmood/openskp/issues) か PR で教えてください。ここに追加します。

---

## 🌍 OpenSKP で作られたもの

上の本番アプリ以外にも、開発者たちが OpenSKP を自分のソフトウェアに組み込んでいます。以下は 2026 年 12 月に GitHub で見つけられた公開プロジェクトで、いずれもコード、NOTICE、ドキュメントのいずれかで OpenSKP に言及しています。

### OpenSKP 経由で `.skp` を開いたり保存したりするアプリ

| プロジェクト | 内容 | OpenSKP の使われ方 |
|:--------|:-----------|:--------------------|
| [Rodeo](https://rodeo.build) | ブラウザで動く、無料のオープンソース製図・3D モデリング | npm パッケージ（リーダーとライター）で `.skp` ファイルを開き、3D モデルを `.skp` として保存 |
| [Hestia BIM](https://www.hestiabim.com) | 住宅建築向けのブラウザベース BIM | npm パッケージで SketchUp の家具をインポート |
| [Serpentine3D](https://github.com/chisomobanzi/Serpentine3D) | OpenCASCADE 上のオープンソース NURBS サーフェスモデラー | Python パッケージで Linux、Windows、Mac 上の `.skp` をインポート |
| [ToonStudio](https://www.toonstudio.cloud/) | Webtoon・Web 小説の制作プラットフォーム | npm パッケージで SketchUp モデルを 3D 背景としてインポート |
| [DeepDraw](https://github.com/lihang185/deepdraw) | 中国発の軽量な SketchUp 代替（[archieast.com](http://www.archieast.com)） | `.skp` のインポート部分が OpenSKP の C++ ライブラリで、pybind11 で組み込まれています |
| [PushForm](https://github.com/PushForm/pushform-app) | 大工、建築家、造園家のための 2D/3D プッシュ/プルモデラー | `.skp` ファイルのために npm パッケージに依存 |
| [ModraUp](https://www.modraup.com/) | プラグイン対応の無料の SketchUp 風 3D モデラー | OpenSKP を通して `.skp` ファイルを開いて保存 |
| [BenchUp](https://benchup.io/) | Rust で書かれた、デスクトップと Web 向けの無料 3D 木工・家具デザイン | 同梱した C++ ライブラリで `.skp` をインポート |
| [Ketchup](https://github.com/pietrobb/Ketchup) | Open CASCADE 上の Rust 製オープンソース 2D/3D パラメトリックモデラー | 同梱した Rust パッケージで `.skp` を読み込み |
| [SketchyUp](https://github.com/zygote55/sketchyup) | Linux ネイティブの 3D モデラー（C++20、Qt 6） | `.skp` インポートのために OpenSKP の固定バージョンを同梱 |
| [Workbench3D](https://github.com/drakeg/workbench3d) | 3D モデラー | npm パッケージに依存 |
| [ARCA](https://github.com/enygma-id/arca) | BIM から GIS へのコンバーター（GeoJSON、GLB、CityJSON、CityGML） | OpenSKP アダプターを通して SketchUp モデルを変換 |
| [acoustic-spaces](https://github.com/naelolaiz/acoustic-spaces) | 室内音響シミュレーションの研究 | 音響データセットの SketchUp 室内モデルを読み込み |
| [sketchup-to-pdf-converter](https://helggaa.github.io/sketchup-to-pdf-converter/) | ブラウザで動く `.skp` ビューアと PDF エクスポーター | React、Three.js、OpenSKP で構築 |

### OpenSKP から移植された、または OpenSKP と突き合わせて検証されているリーダー

| プロジェクト | 内容 | OpenSKP との関係 |
|:--------|:-----------|:----------------|
| [ConstructCraft](https://constructcraft.net) | Rust 製のオープンソース BIM オーサリング | `.skp` のリーダーとライターは OpenSKP の Rust 移植 |
| [Curiosity XRay.3D](https://github.com/curiosity-ai/x-ray-others) | Curiosity の検索プラットフォーム向け 3D ファイル読み込み | C# の SketchUp リーダーが OpenSKP のレコード構成に従っており、サードパーティライセンスに明記 |
| [TeamCraft](https://warr-ev.github.io/TeamCraft/) | Rust 製のオープンソース PDM/PLM | SketchUp プレビューのために OpenSKP の Rust 移植を同梱 |
| [Hoard](https://azazel-labs.github.io/Hoard/) | ゲームアセットマネージャー | OpenSKP の Rust 移植で `.skp` を読み込み |
| [Xtrude CAD](https://xtrudecad.org) | Rust による、3D プリント可能な精密部品のプッシュ/プルモデリング | `.skp` リーダーは OpenSKP の読み込み経路から派生 |
| [ModelCraft](https://getcadcraft.com/apps/modelcraft) | プッシュ/プル 3D モデリング（CadCraft スイート） | 独自のリーダーを OpenSKP の npm パッケージと突き合わせて検証 |
| [CivilKit CAD](https://civilkit.io/cad/) | Rust と WebAssembly による B-rep CAD カーネル | `.skp` リーダーを OpenSKP の出力と突き合わせて検証 |
| [skp2ifc](https://github.com/MTPython406/skp2ifc) | Python 製の SketchUp → IFC4 コンバーター | リーダーは OpenSKP から派生 |

### 他の開発者によるアドオン

| アドオン | 対象 | 内容 |
|:-------|:----|:-------------|
| [SketchUp Imparator](https://github.com/gurkanerol/sketchup-imparator) | Blender | OpenSKP を内蔵したネイティブな `.skp` インポーター |
| [freecad_sketchup_plugin](https://github.com/djbarrow/freecad_sketchup_plugin) | FreeCAD | グループ、コンポーネント、色、タグを保ったまま `.skp` モデルを開きます |
| [ingetrazo-skp-dc-import](https://github.com/moominot/ingetrazo-skp-dc-import) | IngeTrazo | SketchUp のダイナミックコンポーネントをインポート |

### 掲載リスト

[awesome-reverse-engineered](https://github.com/alexgaoth/awesome-reverse-engineered) · [3d-resources](https://github.com/devanshutak25/3d-resources) · [Awesome-AECO](https://github.com/osama-ata/Awesome-AECO) · [awesome-digital-built-environment](https://github.com/Z-Arghavan/awesome-digital-built-environment) · [OSArch](https://osarch.org) のソフトウェア一覧

OpenSKP で何か作ったのにここに載っていない？ [Issue](https://github.com/iamahsanmehmood/openskp/issues) か PR で教えてください。

---

## 🧩 Blender、FreeCAD、Unreal のアドオン

いつも使っているツールの中で `.skp` ファイルを使えます。3 つのアドオンはどれもこのプロジェクトの上に作られていて、Trimble の SDK も SketchUp のインストールも不要です。

| アドオン | 最新版 | 対応バージョン | 内容 | 入手方法 |
|:-------|:------:|:-----------|:-------------|:-------|
| **[Blender](https://github.com/iamahsanmehmood/blender-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/blender-openskp?label=)](https://github.com/iamahsanmehmood/blender-openskp/releases/latest) | Blender 4.2.4 以降 | インポートとエクスポート。コンポーネントはコレクションインスタンスまたはリンク複製として（1,000 回配置されたコンポーネントでもメッシュは 1 つ）、マテリアルとテクスチャ、タグはコレクションとして、シーンはカメラとして、テキストと寸法は任意で。メッシュ、コレクションインスタンス、マテリアルをエクスポートします。 | Blender で **Edit → Preferences → Get Extensions** を開き、**OpenSKP** を検索（[Blender Extensions](https://extensions.blender.org/add-ons/openskp-import-export/)）、または [zip](https://github.com/iamahsanmehmood/blender-openskp/releases/latest) から |
| **[FreeCAD](https://github.com/iamahsanmehmood/freecad-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/freecad-openskp?label=)](https://github.com/iamahsanmehmood/freecad-openskp/releases/latest) | FreeCAD 1.1 以降 | 三角形メッシュではなく、本物の B-rep ジオメトリとしてインポート・エクスポート。SketchUp のコンポーネント階層はパーツとリンクとして、色とテクスチャ、タグ、テキスト、寸法も。ソリッド、真円と円柱、アセンブリのオプション付き。 | [zip](https://github.com/iamahsanmehmood/freecad-openskp/releases/latest) を入手し、中の `OpenSKPImporter` フォルダーを FreeCAD の `Mod` フォルダーにコピー |
| **[Unreal Engine](https://github.com/iamahsanmehmood/unreal-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/unreal-openskp?include_prereleases&label=)](https://github.com/iamahsanmehmood/unreal-openskp/releases) | Windows 11 上の Unreal Engine 5.8（最初のプレビュー版。Linux では未確認） | インポートのみ。[Noor Ali](https://github.com/nooraliqureshi) と Ahsan Mehmood が制作。コンポーネントごとに 1 つの Static Mesh、テクスチャと透明度を持つマテリアル、モデルの階層はアクターとして、タグは Layers として。 | [zip](https://github.com/iamahsanmehmood/unreal-openskp/releases) を入手し、中の `OpenSKP` フォルダーをプロジェクトの `Plugins` フォルダーにコピー |

どのアドオンにも、それぞれのリポジトリに専用のガイド、変更履歴、Issue トラッカーがあります。Blender、FreeCAD、Unreal に固有の問題は、そちらで報告してください。新しい OpenSKP には、それぞれのアドオンが次のリリースで移行します。

---

## 🖥️ 対応プラットフォーム

| プラットフォーム | バージョン | 状態 | インストール |
|:---------|:--------|:------:|:--------|
| 🐍 **Python** | [![PyPI](https://img.shields.io/pypi/v/openskp.svg?label=)](https://pypi.org/project/openskp/) | ✅ 公開中 | `pip install openskp` |
| 📘 **TypeScript / JS** | [![npm](https://img.shields.io/npm/v/openskp.svg?label=)](https://www.npmjs.com/package/openskp) | ✅ 公開中 | `npm install openskp` |
| 🚀 **.NET / C#** | [![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?label=)](https://www.nuget.org/packages/OpenSkp) | ✅ 公開中 | `dotnet add package OpenSkp` |
| 🎯 **Dart / Flutter** | [![Pub](https://img.shields.io/pub/v/openskp.svg?label=)](https://pub.dev/packages/openskp) | ✅ 公開中 | `dart pub add openskp` |
| ⚙️ **C++17** | [![C++](https://img.shields.io/github/v/release/iamahsanmehmood/openskp?filter=cpp-v*&label=)](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) | ✅ ソースパッケージ | `find_package(OpenSkp CONFIG REQUIRED)` |
| 🦀 **Rust** | [![crates.io](https://img.shields.io/crates/v/openskp.svg?label=)](https://crates.io/crates/openskp) | ✅ 公開中 | `cargo add openskp` |

6 言語はすべて、2026-12-16 のリリースで **1.11.0** になりました。バージョン番号は同じで、機能もほぼ同じです。Python、TypeScript、.NET、Rust は SketchUp 2021 以降のファイルも書き出せます。Python と TypeScript にはコマンドライン（`openskp info` / `convert`）と `purge` / `repair` があります。健全性レポート、`diff`、`quantities`、`evaluate`、面のグラフと点群、OpenUSD エクスポート、データセットビルダー、来歴レポート、`openskp scrub` は Python だけにあります。細かな違いを以下に挙げます。6 言語すべてがモダンな VFF（2021 以降）とクラシックな MFC（SketchUp 3〜2020）の `.skp` コンテナをパースし、同じオプトインのシーンベイク（`buildScene()`）と可観測性 API に対応しています。言語ごとの違いの詳細と、実際にどの SketchUp ファイルのバージョンが今日パースできるかは、すぐ下の節にあります。

---

## 🔀 言語別の機能サポート

6 言語における主要機能 — 1.11.0 で ✅、🔶 一部対応（セルを参照）、❌ 未移植。詳細は **[docs/LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md)** — ここはその要約版です。

| 機能 | Python | TypeScript | .NET | Dart | C++ | Rust |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| SketchUp 2021 以降のファイル（VFF）と、SketchUp 3〜2020 のクラシックファイルの読み込み（[§4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)） | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| ジオメトリ、タグ、マテリアルとテクスチャ、コンポーネントとグループ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| スタイル、モデルの面の色（`face_front_color`/`face_back_color`、シーンで使用）、`color_by_tag` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| インスタンス、面、定義、モデルの属性辞書（ダイナミックコンポーネント）、すべての値型 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| JSON エクスポートの属性辞書（Python は GLB のサイドカーにも出力） | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| シーン、テキスト、寸法、作図線と作図点 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 2021 以降のファイルの断面平面 | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ |
| どの断面平面が切断しているか（モデルとシーンごと、2021 以降のファイル） | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ |
| シーンベイク、インスタンシングを保ったシーン、色を変えたテクスチャへの色付け | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 独立したエッジの曲線（木造の軸組など） | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| ライター（`create()`）: マテリアル、タグ、定義、グループ、面、曲線、画像 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| ライター: テキスト、寸法、断面平面、作図ジオメトリ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 2021 以降のファイル用ライター（`create_vff()` / `createVff()` / `NewVffFile()`）、シーンを含む | ✅ | ✅ | ✅ | ❌ | ❌ | ✅ |
| ライター: クラシックファイルのシーン（`add_scene` — カメラ + 非表示タグ） | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| エディター（`open_existing()`）、コード生成 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| エクスポート: GLB / OBJ / STL / PLY / DXF / IFC4 / JSON | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| IFC: 単位、タグの可視性、プロパティセット、分類。曲線と円弧は注記として | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| エクスポート: COLLADA（`.dae`）と Google Earth KMZ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| エクスポート: OpenUSD（`.usda`） | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **Fragments（`.frag`）のエクスポートとインポート**（[詳細](docs/LANGUAGE_PARITY.md#fragments-frag-support)） | ✅ | ✅ | ✅ | 🔶 `main` 上のみ、pub.dev 未公開 | ✅ | ✅ |
| コマンドライン（`openskp info` / `openskp convert`） | ✅ | ✅ `npx openskp` | ❌ | ❌ | ❌ | ❌ |
| 健全性レポート（`openskp info --health`）、`openskp diff`、`openskp quantities` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| データセットビルダー、来歴レポート、`openskp scrub` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 面のグラフ、ラベル付き点群、`openskp evaluate` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| 未使用の定義、マテリアル、タグ、タグフォルダー、スタイル、サムネイルのパージ（`purge` / `openskp purge`） | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| 壊れた 2021 以降の `.skp` ファイルの修復（`repair` / `openskp repair`） | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| コンポーネントのスケールグリップマスク（`Definition.no_scale_mask`） | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |

### 実際の SketchUp ファイルのバージョン対応

**SketchUp 3〜2020** のクラシック MFC ファイルと、**SketchUp 2021 以降** のモダンな VFF ファイルを、6 言語すべてで読み込めます。本物の SketchUp 3 のファイルも 1.8.0 から読めます。未解決の報告が 1 件あります。TypeScript で失敗していた SketchUp 5 のファイルは、その種のファイルへの修正後にまだ再テストされていません。書き込みでは、`create()` と `open_existing()` がすべての言語で **SketchUp 2017**（`{17.0.1}`）のクラシック MFC ファイルを出力し、SketchUp 2017 以降でそのまま開けます。Python の `create_vff()`、TypeScript の `createVff()`、.NET の `SkpCreate.NewVffFile()`、Rust の `create_vff()` は、SketchUp 2021 以降の VFF ファイル（SketchUp 2025 形式）も書き出します。Dart の `createVff()` は、面、単色マテリアル、タグ、コンポーネント、グループに対応しています。どのライターも空のドキュメントをコード内で組み立てており、SketchUp で作ったファイルを同梱しているパッケージはありません。

バージョン別・言語別の状態表とその根拠（合成フィクスチャ、SDK で書き出したファイル、実在する複数バージョンの一括テスト）: **[docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)**。

---

## 🚀 クイックスタート

使う言語を選んでください。以下のサンプルはどれも現在の公開 API で動作します（この README を書いたときに検証済み）。全体像（三角形分割されたメッシュのためのオプトインの `buildScene()` ステップ、メモリとパフォーマンスの指針、進捗とエラーの可観測性、レガシー形式の対応、ライター/エディター API のすべて）は **[開発者ガイド](docs/DEVELOPER_GUIDE.md)** を参照してください。

### 🐍 Python

```bash
pip install openskp
```

```python
from openskp import SkpFile

model = SkpFile.open("my_model.skp").parse()

print(f"SketchUp version: {model.version}")
print(f"Layers: {[l.name for l in model.layers]}")

for def_id, defn in model.definitions.items():
    print(f"{defn.name}: {len(defn.vertices)} verts, {len(defn.faces)} faces")

for material in model.materials:
    print(f"Material: {material.name}", "(has texture)" if material.texture else "")

# Opt-in: full placed scene graph, triangulated, world-space, GLB-ready
scene = SkpFile.open("my_model.skp").build_scene()
print(f"{len(scene.glb_primitives)} renderable mesh primitives")
```

**書き込み:**

```python
from openskp import create

builder = create()
red = builder.add_material("Red", (255, 0, 0))
with builder.add_component_definition("Chair") as chair:
    chair.add_face([(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0)])
builder.add_instance(chair, translation=(50, 0, 0))
builder.add_instance(chair, translation=(100, 0, 0), hidden=True)
builder.add_face([(0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0)], material=red)
builder.save("output.skp")
```

既存のファイルをゼロからではなく拡張したい場合は、`open_existing()` を使ってください。開発者ガイドの[既存ファイルの編集](docs/DEVELOPER_GUIDE.md#editing-an-existing-file)を参照してください。

### 📘 TypeScript / JavaScript

```bash
npm install openskp
```

```typescript
import { SkpFile, toGLB } from 'openskp';

// Node.js
const model = SkpFile.open('my_model.skp').parse();

// Browser (isomorphic - same package, no Node APIs)
// const buffer = await fetch('my_model.skp').then(r => r.arrayBuffer());
// const model = parseSkp(buffer);

console.log(model.version, model.layers);

// Opt-in: full placed scene graph, triangulated, world-space, GLB-ready
const scene = SkpFile.open('my_model.skp').buildScene();
const glb = toGLB(scene);   // ready to write to a .glb file
```

**書き込み:**

```typescript
import { create } from 'openskp';

const builder = create();
const red = builder.addMaterial('Red', [255, 0, 0]);
const chair = builder.addComponentDefinition('Chair', (def) => {
  def.addFace([[0, 0, 0], [20, 0, 0], [20, 20, 0], [0, 20, 0]]);
});
builder.addInstance(chair, { translation: [50, 0, 0] });
builder.addInstance(chair, { translation: [100, 0, 0], hidden: true });
builder.addFace([[0, 0, 0], [100, 0, 0], [100, 100, 0], [0, 100, 0]], { material: red });
builder.save('output.skp');   // Node.js; use builder.toBytes() in the browser
```

### 🚀 .NET / C#

```bash
dotnet add package OpenSkp
```

```csharp
using OpenSkp;

var model = SkpFile.Open("my_model.skp");
Console.WriteLine($"{model.Version} - {model.Layers.Count} layers");

// Opt-in: full placed scene graph, triangulated, world-space, GLB-ready
var scene = SkpFile.BuildScene("my_model.skp");
Console.WriteLine($"{scene.GlbPrimitives.Count} renderable mesh primitives");

var glb = GlbExport.ToGlb(scene);       // ready to write to a .glb file
GlbExport.ExportGlb(scene, "my_model.glb");
IfcExport.ExportIfc(scene, "my_model.ifc");
```

**書き込み:**

```csharp
var builder = SkpCreate.NewFile();
int red = builder.AddMaterial("Red", (255, 0, 0));
var chair = builder.AddComponentDefinition("Chair");
using (chair)
{
    chair.AddFace(new (double, double, double)[] { (0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0) });
}
builder.AddInstance(chair, translation: (50, 0, 0));
builder.AddInstance(chair, translation: (100, 0, 0), hidden: true);
builder.AddFace(new (double, double, double)[] { (0, 0, 0), (100, 0, 0), (100, 100, 0), (0, 100, 0) }, material: red);
builder.Save("output.skp");
```

### 🎯 Dart / Flutter

```bash
dart pub add openskp
```

```dart
import 'package:openskp/openskp.dart';

final model = SkpFile.open('my_model.skp').parse();
print('${model.version} - ${model.layers.length} layers');

// Opt-in: full placed scene graph, triangulated, world-space, GLB-ready
final scene = SkpFile.open('my_model.skp').buildScene();
print('${scene.glbPrimitives.length} renderable mesh primitives');

final glb = toGlb(scene);               // ready to write to a .glb file
exportGlb(scene, 'my_model.glb');
exportIfc(scene, 'my_model.ifc');
```

**書き込み:**

```dart
final builder = create();
final red = builder.addMaterial('Red', [255, 0, 0]);
final chair = builder.addComponentDefinition('Chair', (def) {
  def.addFace([(0.0, 0.0, 0.0), (20.0, 0.0, 0.0), (20.0, 20.0, 0.0), (0.0, 20.0, 0.0)]);
});
builder.addInstance(chair, translation: (50.0, 0.0, 0.0));
builder.addInstance(chair, translation: (100.0, 0.0, 0.0), hidden: true);
builder.addFace([(0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (100.0, 100.0, 0.0), (0.0, 100.0, 0.0)], material: red);
builder.save('output.skp');
```

### ⚙️ C++17 / CMake

```cmake
find_package(OpenSkp CONFIG REQUIRED)
target_link_libraries(your_target PRIVATE OpenSkp::OpenSkp)
```

```cpp
#include <openskp/openskp.hpp>

auto skp = openskp::SkpFile::open("my_model.skp");
auto model = skp.parse();
auto scene = skp.build_scene();
auto glb = openskp::to_glb(scene);
openskp::export_glb(scene, "my_model.glb");
openskp::export_ifc(scene, "my_model.ifc");
```

**書き込み:**

```cpp
using namespace openskp;

auto builder = create();
int red = builder->add_material("Red", Color3{255, 0, 0});
auto& chair = builder->add_component_definition("Chair");
chair.add_face({{0, 0, 0}, {20, 0, 0}, {20, 20, 0}, {0, 20, 0}});
chair.close();

InstanceOptions opts1;
opts1.translation = {50, 0, 0};
builder->add_instance(chair, opts1);

InstanceOptions opts2;
opts2.translation = {100, 0, 0};
opts2.hidden = true;
builder->add_instance(chair, opts2);

FaceOptions face_opts;
face_opts.material = red;
builder->add_face({{0, 0, 0}, {100, 0, 0}, {100, 100, 0}, {0, 100, 0}}, face_opts);

builder->save("output.skp");
```

### 🦀 Rust

```bash
cargo add openskp
```

```rust
use openskp::{export_glb, export_obj, GlbOptions, ParseOptions, SkpFile};

let skp = SkpFile::open("my_model.skp")?;
let model = skp.parse(&ParseOptions::default())?;
println!("{}: {} materials", model.version, model.materials.len());

// オプトイン: 配置済みで三角形分割されたシーン
let scene = skp.build_scene(&ParseOptions::default())?;
export_glb(&scene, "my_model.glb", &GlbOptions::new().with_textures(true))?;
export_obj(&scene, "my_model.obj", true)?;
```

**書き込み:**

```rust
use openskp::{create, DefinitionOptions, FaceOptions, InstanceOptions};

let mut builder = create();
let red = builder.add_material("Red", [255, 0, 0], None)?;

let mut chair = builder.add_component_definition("Chair", &DefinitionOptions::default())?;
chair.add_face(
    &[[0.0, 0.0, 0.0], [20.0, 0.0, 0.0], [20.0, 20.0, 0.0], [0.0, 20.0, 0.0]],
    &FaceOptions::default(),
)?;
let chair = chair.close()?;

builder.add_instance(chair, &InstanceOptions { translation: [50.0, 0.0, 0.0], ..Default::default() })?;
builder.add_face(
    &[[0.0, 0.0, 0.0], [100.0, 0.0, 0.0], [100.0, 100.0, 0.0], [0.0, 100.0, 0.0]],
    &FaceOptions { material: Some(red), ..Default::default() },
)?;
builder.save("output.skp")?;
```

SketchUp 2021 以降のファイルを書く `create_vff()` やブラウザ内ビューアなど、詳しくは [Rust ガイド](packages/rust/README.md)を参照してください。

---

## 🤖 AI でも作られている

上のライターは、あえて汎用的でよく文書化された API にしています。`add_chair()` や `add_staircase()` のようなヘルパーはなく、マテリアル、面、コンポーネント、インスタンスだけです。そのおかげで、AI コーディングエージェントにとって並外れて扱いやすい対象になっています。自然言語（または参考写真）のプロンプトから、2 体の AI コーディングエージェントが 5 つのショーケースモデルを生成しました。使ったのは上で説明した素の API だけです。そのうち、Antigravity が作った 3 つ:

<table>
<tr>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/chair-table-armchair.png" alt="AI が生成した肘掛け椅子とサイドテーブル" width="100%"><br>
<sub>肘掛け椅子 + サイドテーブル — テーパーの付いた脚、曲線的なテッセレーションの背もたれ</sub>
</td>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/executive-desk.png" alt="AI が生成した引き出し付きの役員用デスク" width="100%"><br>
<sub>役員用デスク — 入れ子になった 8 つのコンポーネント定義</sub>
</td>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/phone-front-back.png" alt="AI が参考写真からモデリングしたスマートフォン" width="100%"><br>
<sub>スマートフォン — 製品の参考写真から直接モデリング</sub>
</td>
</tr>
</table>

**MCP サーバーを通じて、建物をまるごと。** [SAIE](https://github.com/iamahsanmehmood/saie) は、SketchUp モデル用の 97 個のツールを AI エージェントに提供し、オフラインでの `.skp` の読み書きに OpenSKP を使っています。エージェントはこれを使い、SketchUp なしで、この 2 階建ての住宅（配置された部品 1,201 個）を 1 つの `.skp` ファイルとして作りました。[2 分の動画を見る（英語）](https://github.com/iamahsanmehmood/saie#built-with-saie)。

<div align="center">
<img src="docs/assets/ai-modeling/saie-villa-parts.gif" width="720" alt="屋根、2 階、1 階に分けて持ち上げた住宅。部屋、階段、家具が見える"/>
</div>

**スキャンした 25 枚の図面から、住宅をまるごと。** 別のエージェントが 1963 年の実測図面からロビー邸を組み立て、結果を図面と照らし合わせて測定しました。[このページの冒頭](#openskp)で紹介しています。[動画、経緯、モデル、図面（英語）](https://openskp.com/blog/robie-house-from-25-drawings.html)は openskp.com にあります。

詳しい解説は [AI 生成モデル](docs/AI_MODELING.md) を参照してください。なぜうまくいくのか、さらに多くの例（実際のコードの抜粋やコンポーネント/マテリアルの正確な数を含む）、今日から自分の AI コーディングエージェントを OpenSKP に向ける方法、コントリビューター向けの未着手の方向性（レンダリング/検証のフィードバックループ、ショーケースモデルの追加）をまとめています。

---

## 🏛️ アーキテクチャ

6 言語すべてでネイティブに動く、独立した 2 つの流れがあります。**読み込みと変換**（既存の `.skp` ファイル）と、**書き込み**（同じ公開 API だけを使った、新しいファイルの作成または既存ファイルの編集）です。

```mermaid
graph TB
    subgraph read[" Reading and converting "]
        direction LR
        SKP1[".skp file<br/>VFF 2021+ or<br/>classic MFC 3-2020"] --> WALK["Streaming TLV walk<br/>one top-level record<br/>at a time"]
        WALK --> RAW["Raw parsed data<br/>defs · layers ·<br/>materials · styles"]
        RAW --> PARSE["parse()<br/>-> SkpModel<br/>no scene resolution"]
        RAW --> SCENE["buildScene()<br/>-> Scene<br/>triangulated, world-space"]
        SCENE --> CONVERT["Convert to 9 formats<br/>GLB · OBJ · STL · PLY · DXF<br/>COLLADA · KMZ · IFC4 · JSON"]
    end

    subgraph write[" Writing and editing "]
        direction LR
        NEW["create()"] --> SPLICE["Add new entities to an<br/>empty document built in code"]
        SKP2[".skp file<br/>to extend"] --> EDIT["open_existing()<br/>parse -> replay -> extend"]
        EDIT --> SPLICE
        SPLICE --> OUT["New .skp file"]
    end

    style SKP1 fill:#f59e0b,color:#000,stroke:#d97706
    style SKP2 fill:#f59e0b,color:#000,stroke:#d97706
    style RAW fill:#8b5cf6,color:#fff,stroke:#7c3aed
    style SPLICE fill:#8b5cf6,color:#fff,stroke:#7c3aed
    style PARSE fill:#3b82f6,color:#fff,stroke:#2563eb
    style SCENE fill:#3b82f6,color:#fff,stroke:#2563eb
    style NEW fill:#3b82f6,color:#fff,stroke:#2563eb
    style EDIT fill:#3b82f6,color:#fff,stroke:#2563eb
    style CONVERT fill:#10b981,color:#fff,stroke:#059669
    style OUT fill:#10b981,color:#fff,stroke:#059669
```

**読み込み**では、TLV ツリー全体をメモリに実体化するのではなく、レコードを 1 つずつストリーミングします。6 言語すべてがコンポーネント定義のリストも分割します。そのため、コンポーネント定義が 10 万以上ある実際の本番ファイルを扱えます。必要なメモリはファイル全体ではなく、最大の定義の分だけです。TypeScript の完成した `SkpModel` は、約 300 MB のファイルで V8 のヒープ上限に達することがあります — [パフォーマンス](docs/DEVELOPER_GUIDE.md#performance)を参照。`parse()`（軽量、定義ごと）と `buildScene()`（オプトイン、配置済みのシーングラフ全体）は意図的に分かれているので、よくある使い方で不要なシーングラフ解決のコストを払うことはありません。

**書き込み**は逆の形をとります。大きな入力をストリーミングするのではなく、空の SketchUp ドキュメントをコード内でフィールドごとに組み立て、そこへ新しい class-ref/back-ref エンティティを追加していきます。読み込みについて [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) が説明しているのと同じプロトコルを、裏返して使う形です。SketchUp やその SDK で作ったファイルを同梱しているパッケージはありません。`open_existing()` はこれを再利用します。まず元のファイルを完全にパースし、理解できた内容をすべて同じライター API で再生してから、新しいジオメトリを追加します。

> 📖 アーキテクチャの全体像（メモリモデル、ライターの設計、.NET になぜ根本的に
> 別のメモリ対策が必要だったのか、6 言語の内部実装がどう対応しているか）は
> [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) を参照してください。

---

## 📁 プロジェクト構成

```
openskp/
├── README.md                  # You are here
├── LICENSE                    # MIT License
├── CONTRIBUTING.md            # Contribution guide
├── CODE_OF_CONDUCT.md         # Contributor Covenant v2.1
├── CHANGELOG.md               # Release history
│
├── packages/
│   ├── python/                # 🐍 Python implementation — parse + write
│   │   ├── src/openskp/       # _core.py, legacy.py, model.py, scene.py, create.py, edit.py, ...
│   │   └── tests/
│   ├── typescript/            # 📘 TypeScript / JavaScript implementation — parse + write
│   │   ├── src/                # index.ts, model.ts, legacy.ts, create.ts, edit.ts, observability.ts, ...
│   │   └── tests/
│   ├── dotnet/                # 🚀 .NET / C# implementation — parse + write + Fragments
│   │   ├── OpenSkp/            # Core.cs, Legacy.cs, Model.cs, Scene.cs, Create.cs, Edit.cs, ...
│   │   ├── OpenSkp.Tests/
│   │   ├── OpenSkp.Fragments/  # Separate NuGet package for ThatOpen Fragments (.frag) export/import
│   │   └── OpenSkp.Fragments.Tests/
│   ├── dart/                  # 🎯 Dart / Flutter implementation — parse + write
│   │   ├── lib/src/            # core.dart, legacy.dart, model.dart, scene.dart, create.dart, edit.dart, ...
│   │   └── test/
│   ├── dart_fragments/        # 🎯 Dart Fragments (.frag) export/import (on main, not published to pub.dev)
│   │   ├── lib/
│   │   └── test/
│   ├── cpp/                   # ⚙️ C++17 / CMake implementation — parse + write
│   │   ├── include/openskp/    # Public API (create.hpp, edit.hpp, fragments_export.hpp, ...)
│   │   ├── src/                # Parser, scene, writer, and exporter implementation
│   │   └── tests/
│   └── rust/                  # 🦀 Pure-Rust implementation (std only; `openskp` on crates.io)
│       ├── src/                # Parser, scene, writer, and exporters
│       ├── tests/
│       └── viewer/             # In-browser wasm32 + WebGL2 viewer
│
├── examples/
│   ├── web-viewer/             # Drag-and-drop 3D viewer (TypeScript + Three.js),
│   │                           # deployed live via GitHub Pages
│   ├── python/                 # Python: converters, writers, reports, notebooks
│   ├── typescript/             # TypeScript: read, export and write a 2021+ file
│   ├── dotnet/                 # .NET: read a file and export GLB
│   ├── dart/                   # Dart: read a file and export GLB
│   ├── cpp/                    # C++: read a file and export GLB, with CMake
│   ├── rust/                   # Rust: read a file and export GLB
│   └── threejs/                # Minimal three.js page
│
├── docs/                       # 📖 Documentation
│   ├── DEVELOPER_GUIDE.md      # Start here — the detailed cross-language guide
│   ├── LANGUAGE_PARITY.md      # Canonical feature, version-support, Fragments, and writer-validation tables
│   ├── AI_MODELING.md          # AI coding agents as a writer target, with real examples
│   ├── OBSERVABILITY.md        # Progress reporting + structured errors, in depth
│   ├── ARCHITECTURE.md         # Library architecture, memory model, writer design
│   ├── API_DESIGN.md           # Cross-platform API quick reference
│   ├── BINARY_FORMAT.md        # Reverse-engineered 2021+ VFF/TLV format spec
│   ├── PURGE.md, REPAIR.md, HEALTH.md, DIFF.md, QUANTITIES.md, ...  # One page per file tool
│   └── assets/                 # Images referenced by the docs above
│
├── research/                   # 🔬 Research notes
│   └── METHODOLOGY.md          # Reverse engineering methodology
│
└── .github/
    ├── workflows/               # CI, per-language release, GitHub Pages deploy
    ├── PULL_REQUEST_TEMPLATE.md
    └── ISSUE_TEMPLATE/
```

---

## 🔬 仕組み

SketchUp の `.skp` ファイルは **VFF** と呼ばれるプロプライエタリなバイナリ形式（SketchUp 2021 で導入）を使っています。OpenSKP はこれを次のように読み取ります:

### 1. ヘッダーの検証
SKP ファイルはすべて、マジックマーカー（`FF FE FF 0E`）とそれに続く UTF-16LE のバージョン文字列で始まります。OpenSKP はこのヘッダーを検証して、形式の互換性を確認します。

### 2. ZIP の展開
SKP ファイルは（ヘッダーに続いて）ZIP アーカイブになっています。中には次のものがあります:
- **`model.dat`** — バイナリのジオメトリ本体（TLV エンコード）
- **`materials/*/material.xml`** — マテリアルの定義とテクスチャ
- **`meta/*.png`** — サムネイルとプレビュー画像

### 3. TLV のパース
`model.dat` のバイナリは **Tag-Length-Value（TLV）** エンコーディングを使っています:
- **Tag**: 2 バイトの識別子（リトルエンディアン）
- **Length**: 4 バイトのペイロードサイズ（リトルエンディアン）
- **Value**: 指定された長さの生のバイト列

一部のタグは*コンテナ*です。ペイロードが入れ子になった TLV 要素の並びになっていて、木構造を形作ります。

### 4. モデルの構築
OpenSKP は既知のタグをジオメトリのプリミティブ、コンポーネントの階層、レイヤー、マテリアルに対応づけ、構造化された問い合わせ可能なモデルオブジェクトを組み立てます。

### 5. 座標の変換
SketchUp は **Z 上・インチ** の座標系を使います。OpenSKP の出力ではどこでも同じ Y 上の軸の入れ替えが行われ、変わるのは文脈による単位のスケールだけです。GLB の頂点座標（glTF 仕様に従い Y 上・**メートル**）では:

```
x_m =  x_inches × 0.0254
y_m =  z_inches × 0.0254
z_m = -y_inches × 0.0254
```

シーングラフの `position_mm` フィールド（`InstanceNode`/`MeshMetadata`）は同じ軸の入れ替えを使いますが、こちらはレンダラーに渡す頂点データではなく配置・検査用のメタデータなので、単位は**ミリメートル**（`× 25.4`）です。

> 📖 ここまではモダンな VFF（2021 以降）コンテナの話です。2021 より前のファイルは
> まったく別のコンテナ（クラシックな MFC `CArchive` のオブジェクトグラフのストリームで、
> ZIP は使われません）を使いますが、OpenSKP は同じ `parse()` 呼び出しの裏で
> SketchUp 3〜2020 を透過的に検出して扱います。バージョンごとの対応は
> [docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)、
> 詳細は[開発者ガイドのレガシー形式の節](docs/DEVELOPER_GUIDE.md#legacy-format-support-sketchup-32020)、
> VFF/TLV 仕様の全体は [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) を参照してください。

### 書き込み

`create()` と `open_existing()` は、どの言語でも **SketchUp 2017（`{17.0.1}`）のクラシック MFC** コンテナを出力します。SketchUp 2017 以降でそのまま開けますし、このプロジェクトのクラシックライターとエディターがリバースエンジニアリングの対象とした形式でもあります。各言語のクラシックライターは、空の SketchUp 2017 ドキュメントを[コード内でフィールドごとに組み立て](packages/python/src/openskp/_blank_document.py)、そこに新しい class-ref/back-ref のオブジェクトグラフのエンティティを追加していきます。読み込みについて [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) が説明しているのと同じエンコーディングを、裏返して使う形です。SketchUp やその SDK で作ったファイルを同梱しているパッケージはありません。Python の [`create_vff()`](packages/python/src/openskp/create_vff.py)、TypeScript の `createVff()`、.NET の `SkpCreate.NewVffFile()`、Rust の `create_vff()` は、同じ方法でコード内で組み立てた空の SketchUp 2025 ドキュメントから、モダンな **SketchUp 2021 以降の VFF** ファイルを書き出します。Dart の `createVff()` は、面、単色マテリアル、タグ、コンポーネント、グループに対応しています。API と挙動の全体は、開発者ガイドの[書き込み機能](docs/DEVELOPER_GUIDE.md#write-capabilities)を参照してください。

### 変換

`parse()` と `buildScene()` は、リーダーであるだけでなくコンバーターの前半分でもあります。`buildScene()` の出力（三角形分割済み、ワールド座標、マテリアルごとにまとめられた形）は、あらゆる形式のエクスポーターが必要とする形そのものなので、`.skp` → GLB/OBJ/STL/PLY/DXF/IFC4/COLLADA/KMZ/JSON の変換は、どの言語でも同じデータの上に形式ごとのゼロからのシリアライザーを載せるだけです。中間の CAD/BIM SDK もなく、他のツールを呼び出すこともありません。OpenSKP は逆方向（glTF/IFC/OBJ → `.skp`）のコンバーターを同梱していませんが、上のライターを使えば簡単に作れます。まっさらなスケッチからではなく、他の形式のジオメトリから `SkpBuilder` を組み立てます。言語ごとの API の全体は、開発者ガイドの[エクスポート機能](docs/DEVELOPER_GUIDE.md#export-capabilities)を参照してください。

### ファイルの来歴（Python）

`.skp` ファイルには、テクスチャ、読み込んだコンポーネント、インポートした画像、スタイル、読み込んだ分類スキーマ、以前の保存の完全なディスクパスが、ファイルと定義の GUID、保存日時、ジオローケーション、3D Warehouse やプラグインの辞書、連絡先文字列とともに、しばしば残っています。Python では `openskp.provenance_report(path)` と `openskp info --provenance [--json] file.skp` を使って、保存されている項目をすべて、それが由来する正確なバイナリレコード、タグパス、ZIP エントリとともに一覧できます。さらにパスから導き出したユーザーフォルダー名、ドライブレター、ネットワーク共有、推定される OS、フォルダーパスを含む残存属性辞書も表示します:

```python
import openskp

report = openskp.provenance_report("my_model.skp")
for item in report.paths:
    print(item.kind, item.value, "<-", item.source.format_short())
print(report.derived.distinct_user_folder_count, report.derived.user_folders)
```

```bash
openskp info --provenance my_model.skp
openskp info --provenance --json my_model.skp

# Write a copy without these traces (default: contributor, folder prefixes on paths, definition load times)
openskp scrub my_model.skp my_model_clean.skp
openskp scrub my_model.skp my_model_clean.skp --remove location history guids plugin-dictionaries warehouse
```

`openskp.scrub(src, dst, *, remove=..., keep=..., dry_run=False)` は、選んだレコードだけをパッチして `dst` へのコピーを書き出します（`src` は決して変更しません）。`create()` や `open_existing()` でモデルを組み立て直すことはしません。また、**削除しません**: ユーザーが入力した名前、説明、引出線や寸法のテキスト、残存属性の値（フォルダーパス、メールアドレス、Web アドレスを含む場合でも）、テクスチャやコンポーネントの裸のファイル名、埋め込みサムネイルのピクセル。これらは `result.kept` に一覧として残り（残存辞書にフォルダーパスが含まれる場合は `--remove plugin-dictionaries` のヒント付き）、ユーザーが判断できます。

レポートはファイルに保存されていることだけを述べ、推測はしません。`"created on 3 computers"` や `"written by X"` とは書かず、`"3 different user folders appear in stored paths"` と書いて、その場所を一覧します。テクスチャやコンポーネントのパスに含まれるユーザーフォルダー名は、作者の証明にはなりません。項目の種類、ソース、クリーンアップの保証のすべては **[docs/PROVENANCE.md](docs/PROVENANCE.md)** を参照してください。

### データセットビルダー（Python）

Python には `openskp.dataset.build(folder, out_dir, ...)` と `openskp dataset build <folder> <out>` があり、`.skp` モデルのフォルダーから、決定的な JSONL（`models.jsonl`）、モデルごとの NumPy `.npz` 配列（`arrays/<model_id>.npz`）、任意の Parquet（`openskp[parquet]` / `pyarrow` がインストールされているときは `models.parquet`）、タイムスタンプを含まないビルドマニフェスト（`summary.json`）を作れます。ワールド座標の三角形メッシュ、面ごとのラベル（`tag`、`material`、`definition`、`instance_path`）、シーングラフ（`definitions`、配置された `nodes`、4x4 のローカル/ワールド変換）、テキスト・寸法・名前・説明のフィールド、モデルとシーンのカメラを、ファイルごとに隔離した子プロセスでタイムアウト付きで抽出します:

```bash
openskp dataset build ./skp_models ./out_dataset
```

OpenSKP が同梱するのはツールであり、収集されたモデルではありません。`.skp` モデルの集合を学習に使えるかどうかは、その出所と利用条件によります。レコードと `.npz` スキーマの全体は **[docs/DATASET.md](docs/DATASET.md)** を参照してください。

### モデルの健全性レポート（Python）

Python には `openskp.health_report(path_or_model)` と `openskp info --health [--json] file.skp` があり、定義ごと・モデル全体のジオメトリ、定義、マテリアル、タグ、サイズ、コンテナの破損、参照の事実を検査できます。ソリッド（すべてのエッジが 2 つの面に使われているか、入れ子の配置がない多様体か）、開いた/迷子の/非多様体の/長さ 0 のエッジ、未使用/到達不能/空の定義、重複/未使用/テクスチャ欠落のマテリアル、未使用のタグ、ファイルサイズがどこに消えているか（最も重い定義と未使用の定義、テクスチャ、属性辞書、パージで節約できる見積もり）、破損チェック（`model.dat` が 4 GiB 超、TLV/ZIP のサイズワードの誤り、VFF の整合性ワード、不正な ZIP CRC、クラシック形式の切り詰めと部分読み込み）、壊れた定義・マテリアル・スタイルの参照、そして平易な判定（`fine` / `purge would save ...` / `needs repair`）— それぞれを、見つかった正確なバイナリレコード、TLV タグパス、ZIP エントリと対にして示します:

```bash
openskp info --health my_model.skp
openskp info --health --json my_model.skp
```

報告されるすべてのフィールド、ソース、SketchUp C SDK の対応物は **[docs/HEALTH.md](docs/HEALTH.md)** を参照してください。

### 未使用データのパージ（Python と TypeScript）

Python には `openskp.purge(src, dst=None, *, dry_run=False)` と `openskp purge` があり（TypeScript では `purge`、`purgeFile`、`npx openskp purge`。ブラウザーと Node.js で動きます）、SketchUp 2021 以降（VFF）の `.skp` ファイルから、未使用のコンポーネント/グループ定義（ほかの未使用定義の中にだけ配置されている入れ子の定義を含む）、未使用の塗装マテリアルとその埋め込み画像ファイル、未使用のタグ、空のタグフォルダー、未使用のスタイル、削除された定義からだけ参照されているサムネイルを除いた、より小さなコピーを書き出します。`model.dat` を定義 1 つずつストリーミングするので、4 GiB を超えるファイルでもメモリを抑えてパージでき、残すレコードはすべてそのままコピーし、入力ファイルは決して変更しません:

```bash
openskp purge my_model.skp --dry-run
openskp purge my_model.skp my_model_purged.skp
openskp purge my_model.skp my_model_purged.skp --json
```

何が削除され何が残るか（選択中マテリアルの `30D6` の扱いや共有テクスチャの保護を含む）、Python API のフィールド、現在の制限は **[docs/PURGE.md](docs/PURGE.md)** を参照してください。

### 壊れたファイルの修復（Python と TypeScript）

Python（`openskp.repair`、`openskp repair`）と TypeScript（`repair`、`repairFile`、`npx openskp repair`）は、壊れた SketchUp 2021 以降（VFF）の `.skp` ファイルの修復済みコピーを、入力を変更せずに書き出します。失われた ZIP のディレクトリを無傷のエントリから組み立て直し、`model.dat` のコンテナサイズと VFF ヘッダーの整合性ワードを計算し直します。安全に直せない破損は推測で埋めず、そのまま報告します。

```bash
openskp repair broken.skp --dry-run
openskp repair broken.skp fixed.skp
```

詳細は **[docs/REPAIR.md](docs/REPAIR.md)** を参照してください。

### 2 つのファイルの比較と数量の拾い出し（Python）

`openskp diff` は、定義、配置、マテリアル、タグを内部 ID ではなく内容で突き合わせ、2 つのモデルの違いを一覧にします。`openskp quantities` は、タグ、コンポーネント、マテリアルごとに、ワールド空間での面の面積（SketchUp 自身の値と一致）、閉じたソリッドの体積、インスタンス数、エッジの長さを CSV または JSON で出力します。

```bash
openskp diff before.skp after.skp
openskp quantities model.skp --by tag --output quantities.csv
```

詳細は **[docs/DIFF.md](docs/DIFF.md)** と **[docs/QUANTITIES.md](docs/QUANTITIES.md)** を参照してください。

---

## 📖 ドキュメント

### 🌐 [iamahsanmehmood.github.io/openskp/docs/](https://iamahsanmehmood.github.io/openskp/docs/)

閲覧できるドキュメントサイトです。言語ごとのインストールとクイックスタート、データモデル、メモリとパフォーマンスの数値、可観測性、エラーハンドリング、6 言語の間の既知の違いが、すべて 1 か所にまとまっています。[Web ビューア](https://iamahsanmehmood.github.io/openskp/)と一緒に [`examples/web-viewer/docs/`](examples/web-viewer/docs/) からデプロイされています。

各トピックの全文は、プレーンな Markdown としてここにもあります:

| ドキュメント | 説明 |
|:---------|:------------|
| [開発者ガイド](docs/DEVELOPER_GUIDE.md) | **まずここから。** 詳細で検証済みの言語横断ガイド — API、メモリとパフォーマンス、レガシー形式、エラーハンドリング、6 言語の間の既知の違い |
| [言語別の対応状況](docs/LANGUAGE_PARITY.md) | どの機能が各言語にあり、どれが今のところ Python だけか。移植が進むたびに更新 |
| [ロードマップ](ROADMAP.md) | 次にやること、既知の不具合、参加したい人のための入り口 |
| [AI 生成モデル](docs/AI_MODELING.md) | OpenSKP のライターが AI コーディングエージェントの対象としてよく機能する理由、実際に生成した例、コントリビューター向けの未着手の方向性 |
| [可観測性ガイド](docs/OBSERVABILITY.md) | 進捗報告と構造化されたエラーを詳しく |
| [ファイルの来歴](docs/PROVENANCE.md) | `.skp` の来歴の痕跡を検査し、痕跡のないコピーを書き出す（`provenance_report`、`scrub`、`openskp info --provenance`、`openskp scrub`） |
| [データセットビルダー](docs/DATASET.md) | `.skp` ファイルのフォルダーを、ML パイプライン向けの決定的な JSONL、NumPy `.npz` 配列、任意の Parquet に変換する（`openskp.dataset.build`、`openskp dataset build`） |
| [モデルの健全性](docs/HEALTH.md) | 定義ごと・モデル全体のソリッド、開いた/迷子の/非多様体のエッジ、未使用の定義、重複/未使用のマテリアル、未使用のタグ、サイズの内訳とパージの見積もり、コンテナ/TLV の破損チェック、壊れた参照、判定（`health_report`、`openskp info --health`） |
| [未使用データのパージ](docs/PURGE.md) | モデルを組み立て直さずに、2021 以降の `.skp` ファイルから未使用の定義、マテリアル、タグ、空のタグフォルダー、スタイル、サムネイルをストリーミングで削除する（`purge`、`PurgeResult`、`openskp purge`） |
| [壊れたファイルの修復](docs/REPAIR.md) | 壊れた 2021 以降の `.skp` ファイルの ZIP ディレクトリ、コンテナサイズ、整合性ワードを、入力を変更せずに直す（`repair`、`RepairResult`、`openskp repair`） |
| [差分](docs/DIFF.md) | 2 つの `.skp` ファイルの違いを内部 ID ではなく内容で突き合わせる（`diff`、`DiffReport`、`openskp diff`） |
| [数量の拾い出し](docs/QUANTITIES.md) | タグ、コンポーネント、マテリアルごとの面の面積、ソリッドの体積、インスタンス数、エッジの長さを CSV または JSON で（`quantities`、`QuantitiesReport`、`openskp quantities`） |
| [OpenUSD エクスポート](docs/USD.md) | `pxr` なしで、コンポーネントのプロトタイプを共有する `.usda` ファイルを書き出し（`openskp.export.usd`、`openskp convert model.skp out.usda`） |
| [面グラフと点群](docs/FACE_GRAPH_AND_POINT_CLOUDS.md) | 機械学習のための、面の隣接グラフと再現可能なラベル付き点群（`build_face_graph`、`sample_point_cloud`） |
| [生成モデルの評価](docs/EVALUATION.md) | 生成したモデルを単体で、または参照モデルと比べてチェック（`evaluate_model`、`openskp evaluate`） |
| [バイナリ形式の仕様](docs/BINARY_FORMAT.md) | リバースエンジニアリングした VFF / TLV 形式のドキュメント |
| [アーキテクチャ](docs/ARCHITECTURE.md) | ライブラリの設計、メモリモデル、モジュール構成 |
| [API 設計](docs/API_DESIGN.md) | クロスプラットフォーム API のクイックリファレンス |
| [研究手法](research/METHODOLOGY.md) | どのように形式をリバースエンジニアリングしたか |
| [変更履歴](CHANGELOG.md) | バージョン履歴とリリースノート |
| [コントリビュート](CONTRIBUTING.md) | OpenSKP への貢献のしかた |

---

## 🤝 コントリビュート

どなたからの貢献も歓迎します！ バグの修正、機能の追加、ドキュメントの改善、新しいプラットフォームの実装 — どんな貢献も大切です。

```bash
# Clone the repository
git clone https://github.com/iamahsanmehmood/openskp.git
cd openskp

# Python
cd packages/python
python -m venv .venv
source .venv/bin/activate   # or .venv\Scripts\activate on Windows
pip install -e ".[dev]"
pytest

# TypeScript
cd packages/typescript
npm install
npm test

# .NET
cd packages/dotnet/OpenSkp.Tests
dotnet test

# Dart
cd packages/dart
dart pub get
dart test

# C++
cmake -S packages/cpp -B build/cpp -DOPENSKP_BUILD_TESTS=ON
cmake --build build/cpp
ctest --test-dir build/cpp --output-on-failure

# Rust
cd packages/rust
cargo test --release
```

プルリクエストを出す前に、[コントリビュートガイド](CONTRIBUTING.md)と[行動規範](CODE_OF_CONDUCT.md)をお読みください。

---

## 📄 ライセンス

OpenSKP は [MIT ライセンス](LICENSE)の下で公開されています。商用・非商用のどちらのプロジェクトでも、自由に使用、変更、配布できます。

---

## 🙏 クレジットと謝辞

**制作・メンテナンス: [Ahsan Mehmood](https://github.com/iamahsanmehmood)**

40 人以上がコード、ドキュメント、サンプルで貢献しています。OpenSKP の大きな部分を作ったのは次の人たちです:

| コントリビューター | 作ったもの |
|:------------|:----------------|
| [Noor Ali Qureshi](https://github.com/nooraliqureshi) | SketchUp 2025 のコンポーネントグループ、古いバージョンの修正、マテリアルのレンダリング。最初の Fragments エクスポーター。C++ の WebAssembly ビルドとストリーミングパーサー。[Unreal Engine プラグイン](https://github.com/iamahsanmehmood/unreal-openskp) |
| [Marco Sumari](https://github.com/tuxiasumari) | クラシック（2021 より前）ファイルの最初のリーダー。テクスチャ、色付き・インスタンス・裏面のマテリアル、面ごとの UV マッピング。Image エンティティ、スタイル、エッジのフラグ。シーンと寸法 |
| [Thomas Loockx](https://github.com/thomasloockx) | C++17 パッケージ（CMake ビルド、クロスプラットフォーム CI、テストを含む）。クラシックファイルのスタイル、シーン、テキスト、単位 |
| [Francis Rebouças](https://github.com/francisreboucas) | Rust パッケージ: 読み込み、書き込み、編集、コード生成、各種コンバーター、ブラウザ内ビューア |
| [modraup](https://github.com/modraup) | 細部を失わない C++ の読み書き: 属性の型、エンティティ ID、補助線と補助点、寸法、円弧、スケールハンドル。4 GiB を超えるコンテナを持つファイル |
| [Thomaz Yuji Baba](https://github.com/thomazyujibaba) | TypeScript: SketchUp 2020 のファイル、インスタンスを保つシーンと GLB、埋め込みテクスチャ、サムネイル、メモリとファイルサイズの大幅な削減 |
| [Đặng Văn Trường](https://github.com/vantruong-dang) | Rust: SketchUp 2021 以降のファイルを書くライターの土台 |
| [Jason Kraus](https://github.com/zbyte64) | Python: SketchUp 2021 以降のファイルを書くライター（テクスチャ、曲線、属性、注釈、シーンを含む） |
| [OneDev-004](https://github.com/OneDev-004) | TypeScript: 非常に大きなファイルを定義 1 つずつ読む仕組み |
| [ultracat](https://github.com/ultracat) | Python と Rust の、どの断面平面が切断しているかの読み取り。各シーンが保存する項目。Rust のレイヤー ID |
| [Ni-zav](https://github.com/Ni-zav) | PLY、OBJ、MTL エクスポートのマテリアルの色と名前。TypeScript、.NET、Dart の補助線と補助点 |
| [Richard Song](https://github.com/richard-epsilla) | Python: COLLADA と Google Earth KMZ のエクスポート、面の両側のテクスチャ |

次の方々にも感謝します:

- **機能と修正:** [gsuiaoll](https://github.com/gsuiaoll)（孤立エッジ、本物の円弧、IFC4 への準拠）、[telcopro](https://github.com/telcopro)（クラシックファイルのシーン）、[sunwards-art](https://github.com/sunwards-art)（C++ ライターのカメラとシーン）、[moominot](https://github.com/moominot)（定義とモデルの属性辞書）、[Sebastián Papanicolau](https://github.com/sebipap)（TypeScript の滑らかな法線とレイヤーの色）、[Akshat Bhaskar](https://github.com/aksbhaskar)（ライターと色の修正）。
- **コマンドライン、サンプル、翻訳:** [Muhammad Isyan Maulana](https://github.com/isyanpcr)（Python のコマンドライン）、[Andre Devay](https://github.com/andretorresdg)（`npx openskp`、ポルトガル語の README、サンプル）、[John Sides](https://github.com/jseiden12) と [Ray W.](https://github.com/rayw-lab)（サンプル）、[浅沼 琉音](https://github.com/Ryuto-dev)（日本語の README）、[Carlos Diosdado](https://github.com/Cdddo)（スペイン語の README）。
- **ロゴ:** [Aaqib Saleem](https://github.com/aaqibsaleem)。
- [コントリビューターのページ](https://github.com/iamahsanmehmood/openskp/graphs/contributors)にいる**すべての方々**と、テストファイル、バグ報告、アイデアを寄せてくれた方々。
- バイナリ形式の分析パターンについて [Kaitai Struct](https://kaitai.io/)、[glTF](https://www.khronos.org/gltf/) 仕様について Khronos Group。

---

<div align="center">

**⭐ OpenSKP が役に立ったら、[GitHub](https://github.com/iamahsanmehmood/openskp) でスターを付けてもらえると嬉しいです！**

Made with ❤️ by [Ahsan Mehmood](https://github.com/iamahsanmehmood)

</div>
