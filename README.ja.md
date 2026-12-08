> [README.md](README.md) の日本語訳です。英語版と歩調を合わせて更新しています。内容が異なる場合は[英語版 README](README.md) が常に正式版（authoritative）となります。翻訳元の英語版コミット: [`97afe5d`](https://github.com/iamahsanmehmood/openskp/tree/97afe5db84f456d2b1c538ab4dd341c1e8701cff)。

<div align="center">

[English](README.md) · [Português (Brasil)](README.pt-BR.md) · **日本語**

<img src="assets/logo.png" width="150" alt="OpenSKP ロゴ"/>

# OpenSKP

**SketchUp の `.skp` ファイルを読み込み・書き出し・変換します。SketchUp も、SDK も、ライセンスキーも不要です。**

Python · TypeScript · .NET · Dart · C++ · Rust

[![PyPI](https://img.shields.io/pypi/v/openskp.svg?logo=pypi&logoColor=white&label=pypi)](https://pypi.org/project/openskp/)
[![npm](https://img.shields.io/npm/v/openskp.svg?logo=npm&logoColor=white)](https://www.npmjs.com/package/openskp)
[![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?logo=nuget&logoColor=white)](https://www.nuget.org/packages/OpenSkp)
[![Pub](https://img.shields.io/pub/v/openskp.svg?logo=dart&logoColor=white&label=pub.dev)](https://pub.dev/packages/openskp)
[![C++](https://img.shields.io/github/v/release/iamahsanmehmood/openskp?filter=cpp-v*&logo=cplusplus&logoColor=white&label=cpp)](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
<br>
[![PyPI downloads](https://static.pepy.tech/badge/openskp/month)](https://pepy.tech/projects/openskp)
[![npm downloads](https://img.shields.io/npm/dm/openskp.svg?logo=npm&logoColor=white)](https://www.npmjs.com/package/openskp)
[![Contributors](https://img.shields.io/github/contributors/iamahsanmehmood/openskp.svg)](https://github.com/iamahsanmehmood/openskp/graphs/contributors)
[![GitHub Stars](https://img.shields.io/github/stars/iamahsanmehmood/openskp?style=social)](https://github.com/iamahsanmehmood/openskp)

### [ブラウザーで試す](https://iamahsanmehmood.github.io/openskp/) · [ドキュメント](https://iamahsanmehmood.github.io/openskp/docs/) · [openskp.com](https://openskp.com) · [Discussions](https://github.com/iamahsanmehmood/openskp/discussions)

<img src="assets/demo.gif" width="760" alt=".skp ファイルから読み込んだ家のモデルが回転する様子"/>

<sub>[modern_house.skp](examples/web-viewer/samples/modern_house.skp)：[Python スクリプト](examples/web-viewer/samples/make_modern_house.py)で作成し、OpenSKP が SketchUp なしで読み込んで GLB に変換したもの。</sub>

</div>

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

[TypeScript](#-typescript--javascript)、[.NET](#-net--c)、[Dart](#-dart--flutter)、[C++](#%EF%B8%8F-c17--cmake)、[Rust](packages/rust/README.md) でも同じことができます。

<div align="center">

**⭐ OpenSKP が役に立ったら、[GitHub スター](https://github.com/iamahsanmehmood/openskp)をお願いします。より多くの人の目に留まります。**

**貢献してみたい方へ？** まずは [good first issue](https://github.com/iamahsanmehmood/openskp/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) から、または [Discussions](https://github.com/iamahsanmehmood/openskp/discussions) でご質問ください。

[クイックスタート](#-クイックスタート) · [主な機能](#-主な機能) · [アドオン](#-blender-と-freecad-のアドオン) · [AI によるモデル生成](#-ai-によるモデル生成) · [メディアでの紹介](#-メディアでの紹介) · [本番環境での採用](#-本番環境での採用) · [OpenSKP を使って作られたプロダクト](#-openskp-を使って作られたプロダクト) · [ドキュメント](#-ドキュメント) · [コントリビューション](#-コントリビューション)

</div>

---

## 🌟 OpenSKP とは

OpenSKP は、SketchUp（`.skp`）ファイルのためのオープンソースツールキットで、完全にリバースエンジニアリングによって構築されました。各言語の実装はネイティブに書かれており、共通コアのバインディングではありません。

- SketchUp 2021+ のファイルと、SketchUp 3〜2020 のクラシック形式（[既知の例外](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)）を**読み込み**ます。ジオメトリ、マテリアルとテクスチャ、コンポーネント、タグ、シーン、寸法、属性を扱えます。
- `create()` によるゼロからの**本物の編集可能なモデルの書き出し**や、`open_existing()` による既存ファイルの拡張ができます。`create()` と `open_existing()` は全言語で SketchUp 2017 クラシック形式で保存し、Python（`create_vff()`）と TypeScript（`createVff()`）は SketchUp 2021+ のファイルにも書き出せます。どのライターも SketchUp 製のファイルを必要とせず、空ドキュメントはコード内で構築されます。詳細は [Write capabilities](docs/DEVELOPER_GUIDE.md#write-capabilities) と[各ライターの検証方法](docs/LANGUAGE_PARITY.md#writer-validation)を参照してください。
- CAD / BIM SDK なしで GLB、OBJ、STL、PLY、DXF、IFC4、JSON に**変換**します。Fragments（`.frag`）との相互変換にも対応しています。詳細は [Export capabilities](docs/DEVELOPER_GUIDE.md#export-capabilities) を参照してください。
- モデルを再構築する**コードの生成**ができます。たとえば AI コーディングエージェントの出発点として、あるいは 2 つのモデルをテキストとして比較するために使えます。詳細は [Generating code from a file](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file) を参照してください。

Python、TypeScript、.NET、Dart、C++ は公開パッケージです。Rust はこのリポジトリ内にあり（git タグで利用）、まだ crates.io にはありません。すべての機能がすべての言語にあるわけではありません。[機能対応表](#-言語ごとの機能対応)を参照してください。

> [!IMPORTANT]
> 本プロジェクトはプロプライエタリなバイナリ形式のリバースエンジニアリングによって構築されました。Trimble Inc. および SketchUp とは提携・承認関係にありません。

### こんな方におすすめ

- Windows、macOS、Linux、ブラウザーで `.skp` ファイルの読み書きをしたい **3D・CAD・BIM ソフトウェアの開発者**。SketchUp の SDK は不要です。[すでに採用している事例](#-本番環境での採用)を参照。
- ページに SketchUp モデルを表示したい **Web 開発者**。サーバーで GLB に変換するか、[Web ビューアー](https://iamahsanmehmood.github.io/openskp/)と同じようにブラウザーで直接読み込めます。
- パイプラインやサーバー、CI で SketchUp モデルを IFC4・DXF・Fragments として扱いたい **BIM・建設チーム**。
- ただ `.skp` を開きたいだけの **Blender / FreeCAD ユーザー**。[アドオン](#-blender-と-freecad-のアドオン)をインストールするだけでコードは不要です。
- モデルデータを扱う方：モデルフォルダーから[機械学習データセット](docs/DATASET.md)を構築したり、共有前にファイルの来歴を[確認・クリーンアップ](docs/PROVENANCE.md)したりできます。
- **AI コーディングエージェント**。[ライター API だけ](#-ai-によるモデル生成)で本物の SketchUp モデルを構築できます。

### 1.8.0 の新機能

- Python の `create_vff()` と TypeScript の `createVff()` による **SketchUp 2021+ ファイルの書き出し**。
- **どのパッケージも SketchUp 製のファイルを同梱しなくなりました**：すべてのライターが空ドキュメントをコードで構築します。
- **コマンドライン**：Python パッケージでは `openskp info` と `openskp convert`、npm パッケージでは `npx openskp`。
- **データとプライバシー向け機能**（Python）：`openskp dataset build`、`openskp info --provenance`、`openskp scrub` に加え、COLLADA と Google Earth KMZ エクスポート。
- **SketchUp の表示にさらに近く**：着色テクスチャはティントされ、非表示ジオメトリは除外され、SketchUp 3 のファイルも読めるようになりました。

すべての変更内容とアップグレード時の注意点：[CHANGELOG.md](CHANGELOG.md#180--2026-12-04--all-5-languages) · [リリースノート](https://openskp.com/release-notes.html#v1-8-0)。

---

## ✨ 主な機能

| 機能 | 状態 | 説明 |
|:--------|:------:|:------------|
| **SKP 2021+（VFF）のパース** | ✅ | モダンな VFF バイナリコンテナの完全サポート |
| **クラシック SKP 3〜2020（MFC）のパース** | ✅ | クラシックな MFC `CArchive` コンテナ — VFF と同じ出力形状。SketchUp 3〜2020 に対応し、実在する SketchUp 5 のファイル 1 件に既知の不具合があります — 詳細は [docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support) |
| **3D ジオメトリ抽出** | ✅ | 頂点、エッジ、面、法線、UV 座標 |
| **コンポーネント階層** | ✅ | ネストしたコンポーネント定義とインスタンスのトランスフォーム |
| **シーンベイク / 三角分割** | ✅ | オプトインのシーンベイク：配置済みシーングラフ全体をワールド空間・三角分割・GLB 即応の状態に解決 — 5 言語すべてで対応 |
| **レイヤー / タグ** | ✅ | 色と可視性（`hidden` 状態）を持つレイヤー定義 — 5 言語すべてで完全に露出 |
| **マテリアル & テクスチャ** | ✅ | マテリアルのプロパティ、色、透明度、着色マテリアル、埋め込みテクスチャ画像 |
| **スタイル** | ✅ | `styles[].front_color` / `back_color`（2021+）、モデルの面の色 `face_front_color` / `face_back_color`（[#533](https://github.com/iamahsanmehmood/openskp/issues/533)）、`color_by_tag`（[#697](https://github.com/iamahsanmehmood/openskp/issues/697)）に SketchUp 4〜2025 で対応。シーンでは未塗装の面がこれらの色で表示されます |
| **ダイナミックコンポーネント** | ✅ | インスタンス・面・定義・モデル上の属性辞書（Dynamic Components の数式とオプション）。すべての値の型に対応し、2021+ と 2021 未満のファイルの両方を扱います — [対応表](docs/LANGUAGE_PARITY.md#2-feature-matrix)を参照 |
| **オブザーバビリティ** | ✅ | オプトインの進行状況レポート + 位置情報付きの構造化パースエラー — 詳細は [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) |
| **GLB / OBJ / STL / PLY / DXF 3D / IFC4 / JSON への変換** | ✅ | ネイティブかつゼロから実装された glTF（GLB）、Wavefront OBJ、STL、PLY、DXF 3D（AutoCAD Polyface Mesh）、IFC4（BIM）、JSON メタデータへの変換 — 5 言語すべてで利用可能、サードパーティの CAD/BIM SDK は不要 — 詳細は [Export capabilities](docs/DEVELOPER_GUIDE.md#export-capabilities) |
| **Fragments（.frag）への変換** | ✅ | SketchUp → [ThatOpen Fragments](https://github.com/ThatOpen/engine_fragment) の直接エクスポート。BIM Web ビューアー向けで IFC を経由しません。Python（`openskp[fragments]`）、TypeScript、.NET（`OpenSkp.Fragments`）、C++ で公開。Dart（`openskp_fragments`）は `main` ブランチ上にあり pub.dev では未公開。詳細は [docs/LANGUAGE_PARITY.md § Fragments](docs/LANGUAGE_PARITY.md#fragments-frag-support) と [Fragments export](docs/DEVELOPER_GUIDE.md#fragments-export) |
| **Fragments（.frag）ファイルの読み込み** | ✅ | `.frag` の `SHELL` ジオメトリを `InstancedScene` にパースします（`CIRCLE_EXTRUSION` のサンプルは警告付きでスキップ）。Python は実物の ThatOpen `IfcImporter` ファイルと OpenSKP 出力の両方で検証済み。TypeScript、.NET、Dart（`main` 上のみ・未公開）、C++ は OpenSKP のラウンドトリップで検証済み。詳細は [docs/LANGUAGE_PARITY.md § Fragments](docs/LANGUAGE_PARITY.md#fragments-frag-support) と [Reading a .frag file back](docs/DEVELOPER_GUIDE.md#reading-a-frag-file-back) |
| **ネイティブ `.skp` ファイルの書き出し** | ✅ | `.skp` ファイルをゼロから構築 — ジオメトリ（本物の円/円弧カーブ、自由曲線ポリライン、穴あき面、非平面の自動三角分割を含む）、ソリッド/テクスチャ付きマテリアル、レイヤー、ネストしたコンポーネント定義とグループ、インスタンスの回転/可視性、カスタム属性辞書。実行時に SDK は不要 — Python と C++ は SketchUp の C ライブラリと照合され、TypeScript・.NET・Dart は CI で Python とバイト単位で照合されます。詳細は [Writer validation](docs/LANGUAGE_PARITY.md#writer-validation) と [Write capabilities](docs/DEVELOPER_GUIDE.md#write-capabilities) |
| **既存 `.skp` ファイルの編集** | ✅ | 既存のレガシー形式ファイルを読み込んで拡張 — マテリアル・レイヤー・コンポーネント定義を再利用し、新しいジオメトリやインスタンスを追加して新しいファイルとして保存。5 言語すべてに対応。詳細は [Editing an existing file](docs/DEVELOPER_GUIDE.md#editing-an-existing-file) |
| **ファイルからの再構築コード生成** | ✅ | パースした `.skp` ファイルを、人間が読めて再実行可能なソースコードのトランスクリプトに変換。同じ言語のライター API を呼び出してモデルを再構築します — マテリアル、テクスチャ、レイヤー、ネストした定義、穴、インスタンス単位の着色と名前を含む。5 言語すべてに対応。詳細は [Generating code from a file](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file) |
| **AI コーディングエージェント対応** | ✅ | 汎用的でドキュメントの整ったライター API（オブジェクト専用のヘルパーは不要）で、AI コーディングエージェントが自由に組み合わせられます — 2 つの AI コーディングエージェントで 5 つのショーケースモデルを生成して実証（写真の 3 枚は Antigravity の生成物。最初のエージェントによる椅子と家のモデルのスクリーンショットは準備中）。いずれも自然言語やリファレンス写真のプロンプトから、プリミティブライブラリなしで構築されました。詳細は [AI-Generated Models](docs/AI_MODELING.md) |
| **ストリーミング / 低メモリーパース** | ✅ | 遅延評価のトップレベル TLV ウォークが定義ごとにメモリーを制限します（Python・TypeScript・C++。`.NET`/Dart は `F401` のみアンラップ、TypeScript の具現化された `SkpModel` は約 300 MB のファイルで V8 ヒープ上限に到達）— 詳細は [Memory architecture](docs/ARCHITECTURE.md#memory-architecture) と [Performance](docs/DEVELOPER_GUIDE.md#performance) |
| **SketchUp SDK 不要** | ✅ | SketchUp のインストールもライセンスも不要。TypeScript・.NET・Dart・Rust はネイティブ依存なし。C++ は `miniz`、`TinyGLTF`、`FlatBuffers` のヘッダーを CMake 経由で非公開にビルド。Python は `numpy`、`shapely`、`mapbox_earcut`（ビルド済みネイティブホイール）、`trimesh`、`defusedxml` が必要 |
| **クロスプラットフォーム** | ✅ | Linux、macOS、Windows で動作 |

---

## 📺 メディアでの紹介

OpenSKP と Blender / FreeCAD アドオンは、建築向け Blender を扱う YouTube チャンネル [Blender 3D Architect](https://www.youtube.com/@blender3darchitect) で取り上げられました：

<table>
<tr>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=q-Gjsa4tuPU"><img src="https://img.youtube.com/vi/q-Gjsa4tuPU/mqdefault.jpg" alt="Blender and FreeCAD Can Now Read and Write SketchUp Files (video)" width="100%"></a><br>
<b>Blender と FreeCAD で SketchUp ファイルの読み書きが可能に</b><br>
<sub>Blender 3D Architect · 2026 年 10 月</sub>
</td>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=M43s__dC3FM"><img src="https://img.youtube.com/vi/M43s__dC3FM/mqdefault.jpg" alt="Blender 5.3 Just Made Importing SketchUp Files Easier Than Ever (video)" width="100%"></a><br>
<b>Blender 5.3 で SketchUp ファイルの読み込みがかつてなく簡単に</b><br>
<sub>Blender 3D Architect · 2026 年 11 月</sub>
</td>
</tr>
</table>

その他の取り上げ先：

- **Blender 3D Architect:** [BIMCraft Just Broke Revit's File Lock-In](https://www.youtube.com/watch?v=0uX-DMzZo10) — BIMCraft を「OpenSKP が SketchUp の世界にもたらしたのと同じ種類のブレークスルー」と比較
- **Hacker News:** オープンソースの SketchUp 代替 [KetchUp](https://news.ycombinator.com/item?id=50418176) のフロントページスレッド。コメントで OpenSKP による SketchUp ファイルの読み込みに言及
- **Digital Production:** [IngeTrazo: A Home for the Render Farm](https://digitalproduction.com/2026/10/08/ingetrazo-open-source-architectural-modelling/) — IngeTrazo の OpenSKP 経由の `.skp` インポートを紹介

---

## 🏭 本番環境での採用

OpenSKP はライブラリであるだけでなく、実際に活用されている本番アプリケーションの SketchUp パースエンジンです：

| プロジェクト | 説明 | OpenSKP の使い方 |
|:--------|:-------------|:---------------------|
| <img width="82" height="69" alt="image" src="https://frame-smart.com/assets/img/logo.png" /> [FrameSmart](https://frame-smart.com/) | 3D モデルとそのメタデータ（IFC、SketchUp など）を一緒に閲覧・共有・共同作業できる 3D コラボレーションプラットフォーム。Linux でホスト。 | FrameSmart の SketchUp インポートパイプライン全体をエンドツーエンドで支えています。 |
|<img width="82" height="69" alt="image" src="https://ingetrazo.com/images/logo.png" /> [IngeTrazo](https://ingetrazo.com/) | 土木・建築向けの無料で Linux ファーストな 3D モデラー。BIM → IFC ブリッジを持つ SketchUp 代替。 | Wine + プロプライエタリな SketchUp DLL への依存を置き換え、ネイティブな `.skp` インポートバックエンドになりました。 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="assets/users/rayscaper-dark.svg" /><img width="120" alt="Rayscaper" src="assets/users/rayscaper-light.svg" /></picture> [Rayscaper](https://rayscaper.com/) | モデリングに合わせてライブ更新される SketchUp 用のフォトリアルレンダープラグイン。 | OpenSKP を通じて `.skp` モデルを読み込みます。 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="assets/users/modlumi-dark.svg" /><img width="120" alt="Modlumi" src="assets/users/modlumi-light.svg" /></picture> [Modlumi](https://modlumi.com/) | 個人のデザイナーや職人のための実用的な 3D モデリングアプリ。Windows とブラウザーで動作。 | 既存の `.skp` モデルを OpenSKP 経由で開いてインポートします。 |
| [Sawhorse](https://sawhorse3d.com/) | 木工職人・メイカー向けの無料でローカルファーストな SketchUp スタイルの push/pull モデラー。ブラウザーとデスクトップで動作。 | `openskp` npm パッケージを通じて `.skp` ファイルを開きます。 |
| <img width="56" height="56" alt="DrawPull" src="assets/users/drawpull.svg" /> [DrawPull](https://drawpull3d.com/) | デスクトップとタブレットで建築・デザインのための高速クロスプラットフォーム 3D push/pull モデラー。 | OpenSKP の C++ ライブラリを通じて `.skp` モデルをネイティブにインポート / エクスポートします。 |

あなたのプロジェクトで OpenSKP を使っていますか？[Issue](https://github.com/iamahsanmehmood/openskp/issues) または PR でぜひ教えてください。ここに追加します。

---

## 🌍 OpenSKP を使って作られたプロダクト

上記の本番アプリのほかにも、多くの開発者が OpenSKP を自らのソフトウェアに組み込んでいます。以下は 2026 年 12 月時点で GitHub 上で見つけた公開プロジェクトで、いずれもコード・ notices・ドキュメントの中で OpenSKP に言及しています。

### OpenSKP 経由で `.skp` を開く・保存するアプリ

| プロジェクト | 概要 | OpenSKP の使い方 |
|:--------|:-----------|:--------------------|
| [Rodeo](https://rodeo.build) | ブラウザーで動く無料のオープンソース作図・3D モデリング | npm パッケージ（リーダーとライター）で `.skp` ファイルを開き、3D モデルを `.skp` として保存 |
| [Hestia BIM](https://www.hestiabim.com) | 住宅建築向けブラウザーベースの BIM | npm パッケージで SketchUp の家具をインポート |
| [Serpentine3D](https://github.com/chisomobanzi/Serpentine3D) | OpenCASCADE 上のオープンソース NURBS サーフェスモデラー | Python パッケージで Linux・Windows・Mac に `.skp` をインポート |
| [ToonStudio](https://www.toonstudio.cloud/) | ウェブトゥーン・ウェブ小説の創作プラットフォーム | npm パッケージで SketchUp モデルを 3D 背景としてインポート |
| [DeepDraw](https://github.com/lihang185/deepdraw) | 中国発の軽量 SketchUp 代替（[archieast.com](http://www.archieast.com)） | `.skp` インポートは pybind11 で組み込まれた OpenSKP C++ ライブラリ |
| [PushForm](https://github.com/PushForm/pushform-app) | 大工・建築家・造園家向けの 2D/3D push/pull モデラー | `.skp` ファイルのために npm パッケージに依存 |
| [ModraUp](https://www.modraup.com/) | プラグイン対応の無料 SketchUp スタイル 3D モデラー | OpenSKP を通じて `.skp` ファイルを開く・保存 |
| [BenchUp](https://benchup.io/) | Rust 製の無料 3D 木工・家具デザイン。デスクトップと Web 向け | 同梱した C++ ライブラリで `.skp` をインポート |
| [Ketchup](https://github.com/pietrobb/Ketchup) | Open CASCADE 上の Rust 製オープンソース 2D/3D パラメトリックモデラー | 同梱した Rust パッケージで `.skp` を読み込み |
| [SketchyUp](https://github.com/zygote55/sketchyup) | ネイティブ Linux の 3D モデラー（C++20、Qt 6） | `.skp` インポートのためにバージョン固定した OpenSKP を同梱 |
| [Workbench3D](https://github.com/drakeg/workbench3d) | 3D モデラー | npm パッケージに依存 |
| [ARCA](https://github.com/enygma-id/arca) | BIM → GIS コンバーター（GeoJSON、GLB、CityJSON、CityGML） | OpenSKP アダプターを通じて SketchUp モデルを変換 |
| [acoustic-spaces](https://github.com/naelolaiz/acoustic-spaces) | 室内音響シミュレーションの研究 | 音響データセットの SketchUp 部屋モデルを読み込み |
| [sketchup-to-pdf-converter](https://helggaa.github.io/sketchup-to-pdf-converter/) | ブラウザーの `.skp` ビューアーと PDF エクスポーター | React、Three.js、OpenSKP で構築 |

### OpenSKP から移植された、または照合に使われているリーダー

| プロジェクト | 概要 | OpenSKP との関係 |
|:--------|:-----------|:----------------|
| [ConstructCraft](https://constructcraft.net) | Rust 製のオープンソース BIM オーサリング | `.skp` リーダーとライターは OpenSKP の Rust 移植 |
| [Curiosity XRay.3D](https://github.com/curiosity-ai/x-ray-others) | Curiosity の検索プラットフォーム向け 3D ファイル読み込み | C# の SketchUp リーダーは OpenSKP のレコードレイアウトに準拠。サードパーティ notices でクレジット表記 |
| [TeamCraft](https://warr-ev.github.io/TeamCraft/) | Rust 製のオープンソース PDM/PLM | SketchUp プレビューのために OpenSKP の Rust 移植をベンダー同梱 |
| [Hoard](https://azazel-labs.github.io/Hoard/) | ゲームアセットマネージャー | OpenSKP の Rust 移植で `.skp` を読み込み |
| [Xtrude CAD](https://xtrudecad.org) | 3D プリント可能な精密パーツの push/pull モデリング。Rust 製 | `.skp` リーダーは OpenSKP の読み込み経路に由来 |
| [ModelCraft](https://getcadcraft.com/apps/modelcraft) | push/pull 3D モデリング（CadCraft スイート） | 独自のリーダーを OpenSKP の npm パッケージと照合 |
| [CivilKit CAD](https://civilkit.io/cad/) | Rust と WebAssembly の B-rep CAD カーネル | `.skp` リーダーを OpenSKP の出力と照合 |
| [skp2ifc](https://github.com/MTPython406/skp2ifc) | Python 製の SketchUp → IFC4 コンバーター | リーダーは OpenSKP に由来 |

### 他の開発者によるアドオン

| アドオン | 対象 | 概要 |
|:-------|:----|:-------------|
| [SketchUp Imparator](https://github.com/gurkanerol/sketchup-imparator) | Blender | OpenSKP を同梱したネイティブ `.skp` インポーター |
| [freecad_sketchup_plugin](https://github.com/djbarrow/freecad_sketchup_plugin) | FreeCAD | グループ・コンポーネント・色・タグ付きで `.skp` モデルを開く |
| [ingetrazo-skp-dc-import](https://github.com/moominot/ingetrazo-skp-dc-import) | IngeTrazo | SketchUp のダイナミックコンポーネントをインポート |

### 掲載リスト

[awesome-reverse-engineered](https://github.com/alexgaoth/awesome-reverse-engineered) · [3d-resources](https://github.com/devanshutak25/3d-resources) · [Awesome-AECO](https://github.com/osama-ata/Awesome-AECO) · [awesome-digital-built-environment](https://github.com/Z-Arghavan/awesome-digital-built-environment) · [OSArch](https://osarch.org) のソフトウェアリスト

ここにない OpenSKP 製のものを作りましたか？[Issue](https://github.com/iamahsanmehmood/openskp/issues) または PR でお知らせください。追加します。

---

## 🧩 Blender と FreeCAD のアドオン

普段使っているツールの中で `.skp` ファイルを開いて保存できます。どちらのアドオンも本プロジェクトの上に構築され、必要なものをすべて同梱しています。Trimble SDK も SketchUp のインストールも追加パッケージも不要です。

| アドオン | 最新版 | 対応環境 | 概要 | 入手方法 |
|:-------|:------:|:-----------|:-------------|:-------|
| **[Blender](https://github.com/iamahsanmehmood/blender-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/blender-openskp?label=)](https://github.com/iamahsanmehmood/blender-openskp/releases/latest) | Blender 4.2.4 以降 | インポートとエクスポート。コンポーネントはコレクションインスタンスまたはリンク複製として（1,000 個配置しても 1 メッシュのコスト）、マテリアルとテクスチャ、タグはコレクションとして、シーンはカメラとして、テキストと寸法はオプションで対応。メッシュ、コレクションインスタンス、マテリアルをエクスポート。 | Blender の **Edit → Preferences → Get Extensions** で **OpenSKP** を検索（[Blender Extensions](https://extensions.blender.org/add-ons/openskp-import-export/)）、または [zip](https://github.com/iamahsanmehmood/blender-openskp/releases/latest) |
| **[FreeCAD](https://github.com/iamahsanmehmood/freecad-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/freecad-openskp?label=)](https://github.com/iamahsanmehmood/freecad-openskp/releases/latest) | FreeCAD 1.1 以降 | 三角メッシュではなく本物の B-rep ジオメトリとしてインポート / エクスポート。SketchUp のコンポーネント階層をパーツとリンクとして、色とテクスチャ、タグ、テキスト、寸法に対応。ソリッド、真円と円筒、アセンブリのオプションあり。 | [zip](https://github.com/iamahsanmehmood/freecad-openskp/releases/latest)：`OpenSKPImporter` フォルダーを FreeCAD の `Mod` フォルダーにコピー |

各アドオンには独自のガイド・変更履歴・課題管理がリポジトリ内にあります。Blender や FreeCAD 固有の問題はそちらで報告してください。アドオンはリリース済みの OpenSKP を同梱し、次のリリースで新しい版へ移行します。

---

## 🖥️ プラットフォーム対応

| プラットフォーム | バージョン | 状態 | インストール |
|:---------|:--------|:------:|:--------|
| 🐍 **Python** | [![PyPI](https://img.shields.io/pypi/v/openskp.svg?label=)](https://pypi.org/project/openskp/) | ✅ 利用可能 | `pip install openskp` |
| 📘 **TypeScript / JS** | [![npm](https://img.shields.io/npm/v/openskp.svg?label=)](https://www.npmjs.com/package/openskp) | ✅ 利用可能 | `npm install openskp` |
| 🚀 **.NET / C#** | [![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?label=)](https://www.nuget.org/packages/OpenSkp) | ✅ 利用可能 | `dotnet add package OpenSkp` |
| 🎯 **Dart / Flutter** | [![Pub](https://img.shields.io/pub/v/openskp.svg?label=)](https://pub.dev/packages/openskp) | ✅ 利用可能 | `dart pub add openskp` |
| ⚙️ **C++17** | [![C++](https://img.shields.io/github/v/release/iamahsanmehmood/openskp?filter=cpp-v*&label=)](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) | ✅ ソースパッケージ | `find_package(OpenSkp CONFIG REQUIRED)` |

公開されている 5 言語はすべて、2026-12-04 の同期リリースで **1.8.0** となっています。このリポジトリの Rust パッケージも同じバージョンです。バージョン番号は同じでも能力はほぼ同じという程度です：Python と TypeScript は SketchUp 2021+ のファイルにも書き出せ（`create_vff` / `createVff`）コマンドラインを持ち（`openskp info` / `convert`）、データセットビルダー・来歴レポート・`openskp scrub`、そして COLLADA/KMZ エクスポートは Python だけにあります。それ以外の小さな違いは後述のとおりです。5 言語すべてがモダンな VFF（2021+）とクラシックな MFC（SketchUp 3〜2020）の両方の `.skp` コンテナをパースし、同じオプトインのシーンベイク（`buildScene()`）とオブザーバビリティ API をサポートします。言語間で何が異なるか、どの実物の SketchUp ファイルバージョンが実際にパースできるかの詳細は、すぐ下のセクションにあります。

---

## 🔀 言語ごとの機能対応

公開されている 5 言語と Rust にわたる主要機能 — 1.8.0 で ✅、🔶 部分的（セルを参照）、❌ 未移植。Rust はこのリポジトリ内に同じバージョンで存在し、git タグで利用します。詳細は **[docs/LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md)** — これは要約版です。

| 機能 | Python | TypeScript | .NET | Dart | C++ | Rust *(git)* |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| SketchUp 2021+（VFF）と SketchUp 3〜2020 のクラシックファイルの読み込み（[§4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)） | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| ジオメトリ、タグ、マテリアルとテクスチャ、コンポーネントとグループ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| スタイル、モデルの面の色（`face_front_color`/`face_back_color`、シーンで使用）、`color_by_tag` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| インスタンス・面・定義・モデル上の属性辞書（Dynamic Components）、すべての値の型 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| JSON エクスポートでの属性辞書（Python は GLB サイドカーでも） | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| シーン、テキスト、寸法、作図線と作図点 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 2021+ ファイルの断面プレーン | ✅ | ✅ | ❌ | ❌ | ✅ | ❌ |
| シーンベイク、インスタンス保持シーン、着色テクスチャのティント | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 孤立エッジカーブ（構造フレーミング） | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| ライター（`create()`）：マテリアル、タグ、定義、グループ、面、カーブ、画像 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| ライター：テキスト、寸法、断面プレーン、作図ジオメトリ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 2021+ ファイル向けライター（`create_vff()` / `createVff()`）、シーンを含む | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| ライター：クラシックファイルでのシーン（`add_scene`：カメラ + 非表示タグ） | ✅ | ❌ | ❌ | ❌ | ✅ | ❌ |
| エディター（`open_existing()`）、コードジェネレーター | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| エクスポート：GLB / OBJ / STL / PLY / DXF / IFC4 / JSON | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| IFC：単位、タグの可視性、プロパティセット、分類。カーブと円弧はアノテーションとして | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| エクスポート：COLLADA（`.dae`）と Google Earth KMZ | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **Fragments（`.frag`）のエクスポートとインポート**（[詳細](docs/LANGUAGE_PARITY.md#fragments-frag-support)） | ✅ | ✅ | ✅ | 🔶 `main` 上のみ（pub.dev 未公開） | ✅ | ✅ |
| コマンドライン（`openskp info` / `openskp convert`） | ✅ | ✅ `npx openskp` | ❌ | ❌ | ❌ | ❌ |
| データセットビルダー、来歴レポート、`openskp scrub` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| コンポーネントのスケールグリップマスク（`Definition.no_scale_mask`） | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |

### 実ファイルの SketchUp バージョン対応

**SketchUp 3〜2020** のクラシック MFC ファイルと **SketchUp 2021+** のモダン VFF ファイルは 5 言語すべてで読み込めます（既知の例外 1 件：実在する SketchUp 5 のファイルが TypeScript で失敗）。実際の SketchUp 3 ファイルは 1.8.0 以降、すべてのリーダーで読み込めます。書き込みについては、`create()` と `open_existing()` は全言語で **SketchUp 2017**（`{17.0.1}`）のクラシック MFC ファイルを出力し、SketchUp 2017 以降がネイティブに開けます。Python の `create_vff()` と TypeScript の `createVff()` は SketchUp 2021+ の VFF ファイル（SketchUp 2025 形式）にも書き出せます。すべてのライターが空ドキュメントをコードで構築し、どのパッケージも SketchUp 製のファイルを同梱していません。

バージョン別・言語別の完全な対応表と根拠（合成フィクスチャ、SDK 製ファイル、実環境のマルチバージョン調査）：**[docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)**。

---

## 🚀 クイックスタート

言語を選んでください — 以下のサンプルはすべて現在の公開 API に対して動作します（この README の執筆時に検証済み）。全体像（三角分割メッシュのためのオプトイン `buildScene()` ステップ、メモリー/パフォーマンスのガイダンス、進行状況 + エラーのオブザーバビリティ、レガシー形式のサポート、完全なライター/エディター API）については **[Developer Guide](docs/DEVELOPER_GUIDE.md)** を参照してください。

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

**書き込み：**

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

ゼロから始めるのではなく、すでに存在するファイルを拡張するには `open_existing()` を使います — 詳細は Developer Guide の
[Editing an existing file](docs/DEVELOPER_GUIDE.md#editing-an-existing-file) を参照してください。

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

**書き込み：**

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

**書き込み：**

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

**書き込み：**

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

**書き込み：**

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

---

## 🤖 AI によるモデル生成

上記のライターは、意図的に汎用かつドキュメントの整った API になっています — `add_chair()` のような `add_staircase()` のような専用ヘルパーはなく、ただのマテリアル・面・コンポーネント・インスタンスです。これは結果として、AI コーディングエージェントにとって unusually 良いターゲットになっています：2 つの AI コーディングエージェントを横断して、上で説明した生の API だけを使い、自然言語（またはリファレンス写真）のプロンプトから 5 つのショーケースモデルが生成されました（下の写真 3 枚は Antigravity によるもの。最初のエージェントによる椅子と家のモデルのスクリーンショットは準備中）：

<table>
<tr>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/chair-table-armchair.png" alt="AI-generated armchair and side table" width="100%"><br>
<sub>アームチェア + サイドテーブル — 先細りの脚、曲面のテッセレーションされた背もたれ</sub>
</td>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/executive-desk.png" alt="AI-generated executive desk with drawers" width="100%"><br>
<sub>エグゼクティブデスク — 8 つのネストしたコンポーネント定義</sub>
</td>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/phone-front-back.png" alt="AI-generated smartphone modeled from a reference photo" width="100%"><br>
<sub>スマートフォン — 製品のリファレンス写真から直接モデリング</sub>
</td>
</tr>
</table>

なぜこれが機能するのか、さらなる例（実際のコード抜粋と正確なコンポーネント/マテリアル数を含む）、今日から自分の AI コーディングエージェントを OpenSKP に向ける方法、コントリビューター向けの未解決の方向性（レンダー/検証フィードバックループ、MCP サーバーの評価、ショーケースモデルの追加）については、[AI-Generated Models](docs/AI_MODELING.md) を参照してください。

---

## 🏛️ アーキテクチャ

5 言語すべてでネイティブに実装された、独立した 2 つのフローがあります。既存の `.skp` ファイルの**読み込みと変換**と、同じ公開 API だけを使った新しいファイルの**書き出し**（または既存ファイルの編集）です。

```mermaid
graph TB
    subgraph read[" Reading and converting "]
        direction LR
        SKP1[".skp file<br/>VFF 2021+ or<br/>classic MFC 4-2020"] --> WALK["Streaming TLV walk<br/>one top-level record<br/>at a time"]
        WALK --> RAW["Raw parsed data<br/>defs · layers ·<br/>materials · styles"]
        RAW --> PARSE["parse()<br/>-> SkpModel<br/>no scene resolution"]
        RAW --> SCENE["buildScene()<br/>-> Scene<br/>triangulated, world-space"]
        SCENE --> CONVERT["Convert to 7 formats<br/>GLB · OBJ · STL · PLY<br/>DXF · IFC4 · JSON"]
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

**読み込み**は TLV ツリーを一度に 1 つのトップレベルレコードずつストリーミングし、全体をメモリー上に具現化しません — これにより Python・.NET・Dart は 10 万以上のコンポーネント定義を含む実運用ファイルを扱えます（Python・TypeScript・C++ では `F901 > 7017 > 7117` のアンラップにより定義ごとにウォークのメモリーが制限され、`.NET` と `Dart` は `F401` のみアンラップ、TypeScript の具現化された `SkpModel` は約 300 MB のファイルで依然 V8 のオブジェクトごとのヒープ上限に到達します — 詳細は [Performance](docs/DEVELOPER_GUIDE.md#performance)）。
`parse()`（軽量・定義単位）と `buildScene()`
（オプトイン・配置済みシーングラフ全体）が意図的に分離されているため、よくあるケースでは不要なシーングラフ解決のコストを払わずに済みます。

**書き込み**は逆の形をとります。大きな入力をストリーミングするのではなく、コードで空の SketchUp ドキュメントを 1 フィールドずつ構築し、そこに新しい class-ref/back-ref エンティティを追加します — [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) が読み込みについて文書化しているのと同じプロトコルを逆向きに使います。SketchUp やその SDK が作ったファイルはどのパッケージにも含まれません。`open_existing()` はこれを利用し、まずソースファイルを完全にパースしてから、理解したすべてを同じライター API で再生してから、新しいジオメトリを追加します。

> 📖 メモリーモデル、ライターの設計、.NET になぜ本質的に異なるメモリー修正が必要だったか、5 言語の内部実装がどう対応しているかを含むアーキテクチャ全体の解説は、[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) を参照してください。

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
│   └── rust/                  # 🦀 Pure-Rust implementation (std only; not on crates.io yet)
│       ├── src/                # Parser, scene, writer, and exporters
│       ├── tests/
│       └── viewer/             # In-browser wasm32 + WebGL2 viewer
│
├── examples/
│   ├── web-viewer/             # Drag-and-drop 3D viewer (TypeScript + Three.js),
│   │                           # deployed live via GitHub Pages
│   └── python/                 # Python usage examples
│
├── docs/                       # 📖 Documentation
│   ├── DEVELOPER_GUIDE.md      # Start here — the detailed cross-language guide
│   ├── LANGUAGE_PARITY.md      # Canonical feature, version-support, Fragments, and writer-validation tables
│   ├── AI_MODELING.md          # AI coding agents as a writer target, with real examples
│   ├── OBSERVABILITY.md        # Progress reporting + structured errors, in depth
│   ├── ARCHITECTURE.md         # Library architecture, memory model, writer design
│   ├── API_DESIGN.md           # Cross-platform API quick reference
│   ├── BINARY_FORMAT.md        # Reverse-engineered 2021+ VFF/TLV format spec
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

SketchUp の `.skp` ファイルは **VFF** と呼ばれるプロプライエタリなバイナリ形式（SketchUp 2021 で導入）を使っています。OpenSKP がこれを読む仕組みは次のとおりです：

### 1. ヘッダーの検証
すべての SKP ファイルはマジックマーカー（`FF FE FF 0E`）とそれに続く UTF-16LE のバージョン文字列で始まります。OpenSKP はこのヘッダーを検証して形式の互換性を確認します。

### 2. ZIP 展開
SKP ファイルは（ヘッダーに続いて）ZIP アーカイブです。中には次のものが入っています：
- **`model.dat`** — バイナリのジオメトリペイロード（TLV エンコード）
- **`materials/*/material.xml`** — マテリアル定義とテクスチャ
- **`meta/*.png`** — サムネイルとプレビュー画像

### 3. TLV パース
`model.dat` のバイナリは **Tag-Length-Value（TLV）** エンコードを使っています：
- **Tag**: 2 バイトの識別子（リトルエンディアン）
- **Length**: 4 バイトのペイロードサイズ（リトルエンディアン）
- **Value**: 指定された長さの生バイト

一部のタグは*コンテナー*です — そのペイロードはネストした TLV 要素の連なりで、ツリー構造を形成します。

### 4. モデルの構築
OpenSKP は既知のタグをジオメトリプリミティブ・コンポーネント階層・レイヤー・マテリアルにマッピングし、構造化されたクエリ可能なモデルオブジェクトを構築します。

### 5. 座標変換
SketchUp は **Z-up・インチ**の座標系を使います。同じ Y-up 軸の入れ替えは OpenSKP のすべての出力で適用され、コンテキストによって単位スケールのみが異なります。GLB の頂点座標（glTF 仕様に従い Y-up・**メートル**）では次のようになります：

```
x_m =  x_inches × 0.0254
y_m =  z_inches × 0.0254
z_m = -y_inches × 0.0254
```

シーングラフの `position_mm` フィールド（`InstanceNode`/`MeshMetadata`）は同じ軸の入れ替えを使いますが、レンダラー向けの頂点データではなく配置/検査用のメタデータであるため、代わりに**ミリメートル**（`× 25.4`）を使います。

> 📖 上記はモダンな VFF（2021+）コンテナを説明したものです。2021 未満のファイルはまったく異なるコンテナ（ZIP を使わないクラシックな MFC `CArchive` オブジェクトグラフストリーム）を使います — OpenSKP は SketchUp 4〜2020 を同じ `parse()` 呼び出しの背後で透過的に検出・処理します。バージョンごとの対応は
> [docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)、
> 詳細は [Developer Guide のレガシー形式セクション](docs/DEVELOPER_GUIDE.md#legacy-format-support-sketchup-42020)、
> VFF/TLV の完全な仕様は [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) を参照してください。

### 書き込み

`create()` と `open_existing()` は全言語で **SketchUp 2017（`{17.0.1}`）クラシック MFC** コンテナを出力します — SketchUp 2017 以降がネイティブに開け、本プロジェクトのクラシックライターとエディターがリバースエンジニアリングの対象とした形式です。各言語のクラシックライターは
[空の SketchUp 2017 ドキュメントをコードで構築](packages/python/src/openskp/_blank_document.py)し、1 フィールドずつ、そこに新しい class-ref/back-ref のオブジェクトグラフエンティティを追加します — [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) が読み込みについて文書化しているのと同じエンコーディングを逆向きに使うだけです。SketchUp やその SDK が作ったファイルは同梱されていません。Python の
[`create_vff()`](packages/python/src/openskp/create_vff.py) と TypeScript の
`createVff()` は、コードで構築した空の SketchUp 2025 ドキュメントから、同じ方法でモダンな **SketchUp 2021+ VFF** ファイルを書き出します。完全な API と動作は Developer Guide の
[Write capabilities](docs/DEVELOPER_GUIDE.md#write-capabilities) を参照してください。

### 変換

`parse()` と `buildScene()` は単なるリーダーではなくコンバーターの前半部でもあります：`buildScene()` の出力（三角分割・ワールド空間・マテリアルごとにグループ化）は、どのフォーマットのエクスポーターが必要とする形状とも正確に一致するため、`.skp` → GLB/OBJ/STL/PLY/DXF/IFC4/JSON の変換は、その同じデータの上に、各言語でフォーマットごとのゼロから書かれたシリアライザーとして実現されています — 中間の CAD/BIM SDK も、外部ツールへのシェルアウトもありません。逆方向の変換（glTF/IFC/OBJ → `.skp`）も同じように上記のライターを再利用します：新規のスケッチではなく他フォーマットのジオメトリから `SkpBuilder` を構築する、という計画中の今後の方向性で、まだ着手はしていません。言語ごとの完全な API は Developer Guide の
[Export capabilities](docs/DEVELOPER_GUIDE.md#export-capabilities) を参照してください。

### ファイル来歴（Python）

`.skp` ファイルには、テクスチャ・読み込まれたコンポーネント・インポート画像・スタイル・読み込まれた分類スキーマ・過去の保存の完全なディスクパスが、ファイルと定義の GUID、保存タイムスタンプ、地理位置情報、3D Warehouse とプラグインの辞書、連絡先文字列とともに格納されていることがよくあります。Python は
`openskp.provenance_report(path)` と `openskp info --provenance [--json] file.skp` を提供し、格納されたすべての項目を、それが由来する正確なバイナリレコード・タグパス・ZIP エントリーとともに一覧表示します。さらにパスから推測されるユーザーフォルダー名、ドライブレター、ネットワーク共有、推定 OS、フォルダーパスを保持する属性辞書も表示します：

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

`openskp.scrub(src, dst, *, remove=..., keep=..., dry_run=False)` は `create()` や `open_existing()` でモデルを再構築するのではなく、選択されたレコードだけをパッチして `dst` にコピーを書き出します（`src` は決して変更しません）。そして**削除しない**ものがあります：ユーザーが入力した名前、説明、引き出し線/寸法テキスト、保持された属性値（フォルダーパス・メールアドレス・Web アドレスを含んでいても）、裸のテクスチャ/コンポーネントのファイル名、埋め込みサムネイルのピクセル。それらは `result.kept` に一覧表示され（保持された辞書がフォルダーパスを含む場合は `--remove plugin-dictionaries` のヒント付き）、ユーザーが判断できます。

レポートはファイルに格納されていることだけを述べ、決して推測しません：`"3 台のコンピューターで作成"` や `"X によって書かれた"` とは言わず、`"格納されたパスに 3 つの異なるユーザーフォルダーが現れる"` と言い、その場所を列挙します。テクスチャやコンポーネントのパスに現れるユーザーフォルダー名は作成の証明にはなりません。すべての項目の種類・ソース・クリーンアップの保証は
**[docs/PROVENANCE.md](docs/PROVENANCE.md)** を参照してください。

### データセットビルダー（Python）

Python には `openskp.dataset.build(folder, out_dir, ...)` と
`openskp dataset build <folder> <out>` があり、`.skp` モデルのフォルダーを決定論的な JSONL（`models.jsonl`）、モデルごとの NumPy `.npz` 配列
（`arrays/<model_id>.npz`）、オプションの Parquet（`openskp[parquet]` / `pyarrow` がインストールされている場合は `models.parquet`）、タイムスタンプなしのビルドマニフェスト（`summary.json`）に変換します — ワールド空間の三角メッシュ、面ごとのラベル（`tag`、`material`、`definition`、`instance_path`）、シーングラフ（`definitions`、配置された `nodes`、4x4 のローカル/ワールド変換）、テキスト/寸法/名前/説明フィールド、モデル/シーンカメラを、タイムアウト付きでファイルごとに分離された子プロセスで抽出します：

```bash
openskp dataset build ./skp_models ./out_dataset
```

OpenSKP はツールを提供するものであって、収集したモデルを提供するものではありません：`.skp` モデルの集合がトレーニングに使えるかどうかは、その由来と利用条件によります。完全なレコードと `.npz` スキーマは
**[docs/DATASET.md](docs/DATASET.md)** を参照してください。

### モデルヘルスレポート（Python）

Python には `openskp.health_report(path_or_model)` と
`openskp info --health [--json] file.skp` があり、定義ごとおよびモデル全体のジオメトリ・定義・マテリアル・タグ・サイズ・コンテナー損傷・参照の事実を検査できます — ソリッド（すべてのエッジが 2 つの面に使われているか、ネストした配置のない多様体の状態）、開いた/迷子の/非多様体/長さゼロのエッジ、未使用/到達不能/空の定義、重複/未使用/テクスチャ欠落のマテリアル、未使用タグ、ファイルサイズの内訳（最も重い定義と未使用の定義、テクスチャ、属性辞書、パージによる推定節約量）、損傷チェック（4 GiB 超の `model.dat`、間違った TLV/ZIP サイズワード、VFF 整合性ワード、不正な ZIP CRC、クラシック形式の切断と部分的な読み込み）、壊れた定義・マテリアル・スタイル参照、そして平易な判定（`fine` / `purge would
save ...` / `needs repair`）— それぞれが、見つかった正確なバイナリレコード・TLV タグパス・ZIP エントリーと対になっています：

```bash
openskp info --health my_model.skp
openskp info --health --json my_model.skp
```

報告されるすべてのフィールド・ソース・SketchUp C SDK との対応は
**[docs/HEALTH.md](docs/HEALTH.md)** を参照してください。

---

## 📖 ドキュメント

### 🌐 [iamahsanmehmood.github.io/openskp/docs/](https://iamahsanmehmood.github.io/openskp/docs/)

閲覧可能なドキュメントサイト — 言語別のインストール/クイックスタート、データモデル、メモリーとパフォーマンスの数値、オブザーバビリティ、エラーハンドリング、5 つのポート間の既知の違いを 1 か所にまとめています。[Web ビューアー](https://iamahsanmehmood.github.io/openskp/)とともに [`examples/web-viewer/docs/`](examples/web-viewer/docs/) からデプロイされています。

各トピックの完全なソースも、このリポジトリにプレーンな Markdown としてあります：

| ドキュメント | 説明 |
|:---------|:------------|
| [Developer Guide](docs/DEVELOPER_GUIDE.md) | **まずはここから。** 詳細で検証済みのクロス言語ガイド — API、メモリー/パフォーマンス、レガシー形式、エラーハンドリング、5 つのポート間の既知の違い |
| [Language Parity](docs/LANGUAGE_PARITY.md) | どの機能がどの言語にあり、今日どれが Python 専用かを正確に示す表。移植が進むたびに更新 |
| [Roadmap](ROADMAP.md) | 次に何をするか、既知の不具合、貢献したい場合の始め方 |
| [AI-Generated Models](docs/AI_MODELING.md) | なぜ OpenSKP のライターが AI コーディングエージェントのターゲットとしてうまく機能するか、実際の生成例、コントリビューター向けの未解決の方向性 |
| [Observability Guide](docs/OBSERVABILITY.md) | 進行状況レポート + 構造化エラーの詳細 |
| [File Provenance](docs/PROVENANCE.md) | `.skp` の来歴トレースの検査と、それを含まないコピーの書き出し（`provenance_report`、`scrub`、`openskp info --provenance`、`openskp scrub`） |
| [Dataset Builder](docs/DATASET.md) | `.skp` ファイルのフォルダーを決定論的な JSONL・NumPy `.npz` 配列・オプションの Parquet（ML パイプライン向け）に変換（`openskp.dataset.build`、`openskp dataset build`） |
| [Model Health](docs/HEALTH.md) | 定義ごと・モデル全体のソリッド、開いた/迷子/非多様体エッジ、未使用定義、重複/未使用マテリアル、未使用タグ、サイズ内訳とパージ見積もり、コンテナー/TLV 損傷チェック、壊れた参照、判定（`health_report`、`openskp info --health`） |
| [Binary Format Spec](docs/BINARY_FORMAT.md) | リバースエンジニアリングされた VFF / TLV 形式のドキュメント |
| [Architecture](docs/ARCHITECTURE.md) | ライブラリ設計、メモリーモデル、モジュール構成 |
| [API Design](docs/API_DESIGN.md) | クロスプラットフォーム API クイックリファレンス |
| [Research Methodology](research/METHODOLOGY.md) | 形式をリバースエンジニアリングした方法 |
| [Changelog](CHANGELOG.md) | バージョン履歴とリリースノート |
| [Contributing](CONTRIBUTING.md) | OpenSKP への貢献方法 |

---

## 🤝 コントリビューション

どなたからの貢献も歓迎します！バグ修正、機能追加、ドキュメント改善、新しいプラットフォームの実装 — すべての貢献に意味があります。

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

Pull Request を出す前に [Contributing Guide](CONTRIBUTING.md) と [Code of Conduct](CODE_OF_CONDUCT.md) をお読みください。

---

## 📄 ライセンス

OpenSKP は [MIT License](LICENSE) の下で公開されています。商用・非商用を問わず、このソフトウェアを自由に利用・改変・頒布できます。

---

## 🙏 クレジット & 謝辞

**作成・維持：[Ahsan Mehmood](https://github.com/iamahsanmehmood)**

このプロジェクトは以下の方々なしには実現しませんでした：

- [Noor Ali Qureshi](https://github.com/nooraliqureshi) — SketchUp 2025 サポート、古い SKP バージョンの修正、マテリアルレンダリング対応、TypeScript の UTF-8 デコード修正。
- [Marco Sumari](https://github.com/tuxiasumari) — マテリアルの忠実度（テクスチャ、着色マテリアル、インスタンスと裏面のマテリアル、面ごとの UV マッピング）、Image エンティティ、スタイル、エッジ表示フラグ、初期のクラシック MFC 形式リーダー。
- [Thomas Loockx](https://github.com/thomasloockx) — C++17 ポート。CMake パッケージ、クロスプラットフォーム CI、テストスイートを含む。
- インスピレーションとフィードバックをくれたオープンソースコミュニティ
- バイナリ形式分析パターンの [Kaitai Struct](https://kaitai.io/)
- Khronos Group による [glTF](https://www.khronos.org/gltf/) 仕様
- テストファイル、バグ報告、コードを提供してくれたすべての方々

---

<div align="center">

**⭐ OpenSKP が役に立ったら、[GitHub](https://github.com/iamahsanmehmood/openskp) でスターを検討してください！**

Made with ❤️ by [Ahsan Mehmood](https://github.com/iamahsanmehmood)

</div>
