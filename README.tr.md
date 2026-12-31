> [README.md](README.md) dosyasının Türkçe çevirisidir ve İngilizce README ile eşzamanlı tutulur. Farklılık olursa [İngilizce README](README.md) esas alınır.

<div align="center">

[English](README.md) · [Português (Brasil)](README.pt-BR.md) · [日本語](README.ja.md) · [Español](README.es.md) · **Türkçe**

<img src="assets/logo.png" width="150" alt="OpenSKP logosu"/>

# OpenSKP

**SketchUp `.skp` dosyalarını okuyun, yazın ve dönüştürün. SketchUp, SDK ve lisans anahtarı gerekmez.**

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
[![Views](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamahsanmehmood%2Fopenskp%2Fbadges%2Fviews-openskp.json)](https://github.com/iamahsanmehmood/openskp/blob/badges/views-history.json)
[![crates.io downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fiamahsanmehmood%2Fopenskp%2Fbadges%2Fdownloads-crates.json)](https://crates.io/crates/openskp)
[![Contributors](https://img.shields.io/github/contributors/iamahsanmehmood/openskp.svg)](https://github.com/iamahsanmehmood/openskp/graphs/contributors)
[![GitHub Stars](https://img.shields.io/github/stars/iamahsanmehmood/openskp?style=social)](https://github.com/iamahsanmehmood/openskp)

### [Tarayıcınızda deneyin](https://iamahsanmehmood.github.io/openskp/) · [Belgeler](https://iamahsanmehmood.github.io/openskp/docs/) · [openskp.com](https://openskp.com) · [Tartışmalar](https://github.com/iamahsanmehmood/openskp/discussions)

<img src="assets/demo.gif" width="760" alt="Bir villa: OpenSKP .skp dosyasını okur; GLB, IFC, DXF ve başka biçimlere dönüştürür; sonra koddan yeniden yazar"/>

<sub>OpenSKP'nin SketchUp olmadan okuduğu, dönüştürdüğü ve koddan yeniden yazdığı bir villa. 3B görseller Blender'da işlendi. Denemek için daha küçük bir model: [bir Python betiğiyle](examples/web-viewer/samples/make_modern_house.py) yazılan [modern_house.skp](examples/web-viewer/samples/modern_house.skp).</sub>

</div>

**OpenSKP'yi 90 saniyede izleyin:**

https://github.com/user-attachments/assets/0f240ab2-31e0-4981-aa88-7525aa6175a6

<sub>Müzik: "Cipher", Kevin MacLeod (incompetech.com), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).</sub>

**Taranmış 25 çizimden koca bir eve:**

<div align="center">
<a href="https://openskp.com/blog/robie-house-from-25-drawings.html"><img src="docs/assets/ai-modeling/robie-drawings-to-model.gif" width="760" alt="Bir yapay zekâ aracı taranmış 25 çizimi sıralıyor, okuyor, Robie Evi'ni sürüm sürüm oluşturuyor ve modeli planın üzerine yerleştiriyor"/></a>
</div>

Bir yapay zekâ aracı, Frank Lloyd Wright'ın Robie Evi'nin 1963 tarihli çizimlerini, yapay zekâ araçları için geliştirdiğimiz [SAIE](https://github.com/iamahsanmehmood/saie) ile okudu; `.skp` dosyasını OpenSKP yazdı. SketchUp bu süre boyunca kapalıydı: yapay zekâ aracı modelin görsellerini de kendisi çizdi ve modeli denetledi. Ana kat planındaki kenarların %95'i, çizilmiş bir çizgiye en fazla 50 mm uzaklıkta. **[Filmi izleyin](https://openskp.com/blog/robie-house-from-25-drawings.html)** · **[Evi 3B olarak döndürün](https://openskp.com/viewer/?model=robie)** · **[Nasıl ölçüldü?](https://github.com/iamahsanmehmood/saie/blob/main/examples/robie-house/README.md)**

<sub>Çizimler: Historic American Buildings Survey, Library of Congress.</sub>

**Tek satırla başlayın:**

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

Aynısı [TypeScript](#-typescript--javascript), [.NET](#-net--c), [Dart](#-dart--flutter), [C++](#%EF%B8%8F-c17--cmake) ve [Rust](#-rust) ile.

<div align="center">

**⭐ OpenSKP işinize yarıyorsa lütfen [yıldız verin](https://github.com/iamahsanmehmood/openskp). Böylece başkaları da projeyi bulabilir.**

**Katkıda bulunmak ister misiniz?** [Yeni başlayanlara uygun bir işle](https://github.com/iamahsanmehmood/openskp/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) başlayın ya da [Tartışmalar](https://github.com/iamahsanmehmood/openskp/discussions) bölümünde sorun.

**Sizin için geliştirilmesini mi istiyorsunuz?** Projenin sorumlusu [ücretli özel iş](#-özel-iş-ve-ücretli-destek) kabul ediyor.

[Hızlı başlangıç](#-hızlı-başlangıç) · [Özellikler](#-özellikler) · [Eklentiler](#-blender-freecad-ve-unreal-eklentileri) · [Özel iş](#-özel-iş-ve-ücretli-destek) · [Yapay zekâyla yapılanlar](#-yapay-zekâyla-da-yapılıyor) · [Yapay zekâ araçları için SAIE](https://openskp.com/saie/) · [Basında](#-basında) · [Üretimde kullananlar](#-üretimde-kullananlar) · [OpenSKP ile yapılanlar](#-openskp-ile-yapılanlar) · [Belgeler](#-belgeler) · [Katkıda bulunma](#-katkıda-bulunma)

</div>

---

## 🌟 OpenSKP nedir?

OpenSKP, SketchUp (`.skp`) dosyaları için tamamen tersine mühendislikle geliştirilmiş açık kaynaklı bir araç takımıdır. Her dilin kendi yerel uygulaması vardır; ortak bir çekirdeğin üzerine yazılmış bir bağlayıcı değildir.

- **Okuma:** SketchUp 2021+ dosyaları ile SketchUp 3'ten 2020'ye kadarki klasik dosyalar ([bilinen istisnalar](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)): geometri, malzemeler ve dokular, bileşenler, etiketler, sahneler, ölçüler ve öznitelikler.
- **Yazma:** Sıfırdan gerçek, düzenlenebilir modeller oluşturun ya da var olan bir dosyayı `open_existing()` ile genişletin. `create()` ve `open_existing()` her dilde SketchUp 2017 klasik biçiminde kaydeder. Python, TypeScript, .NET ve Rust, SketchUp 2021+ dosyaları da yazar (`create_vff()`, `createVff()`, `SkpCreate.NewVffFile()`); Dart'ın `createVff()` işlevinde bunun temel kısmı vardır. Hiçbir yazıcı, SketchUp'ın oluşturduğu bir dosyaya ihtiyaç duymaz: boş belge kodla oluşturulur. Bkz. [Yazma yetenekleri](docs/DEVELOPER_GUIDE.md#write-capabilities) ve [her yazıcının nasıl denetlendiği](docs/LANGUAGE_PARITY.md#writer-validation).
- **Dönüştürme:** CAD veya BIM SDK'sı olmadan GLB, OBJ, STL, PLY, DXF, IFC4, COLLADA (`.dae`), Google Earth KMZ ve JSON'a; Python'da ayrıca OpenUSD'ye (`.usda`). Fragments (`.frag`) biçimine ve bu biçimden de dönüştürür. Bkz. [Dışa aktarma yetenekleri](docs/DEVELOPER_GUIDE.md#export-capabilities).
- **Temizleme ve denetleme:** Kullanılmayan bileşenleri, malzemeleri ve etiketleri `purge` ile kaldırın, hasarlı 2021+ dosyalarını `repair` ile onarın (Python ve TypeScript). Modelin sağlık raporunu alın, iki dosyayı karşılaştırın ve metraj çıkarın (Python). Bkz. [Temizleme](docs/PURGE.md), [Onarım](docs/REPAIR.md), [Sağlık](docs/HEALTH.md), [Karşılaştırma](docs/DIFF.md) ve [Metraj](docs/QUANTITIES.md).
- **Kod üretme:** Bir modeli yeniden oluşturan kodu üretin; örneğin yapay zekâ destekli bir kodlama aracına başlangıç noktası olarak ya da iki modeli metin olarak karşılaştırmak için. Bkz. [Dosyadan kod üretme](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file).

Altısı da yayımlanmış paketlerdir. Her özellik her dilde bulunmaz: [özellik tablosuna](#-dillere-göre-özellik-desteği) bakın.

> [!IMPORTANT]
> Bu proje, tescilli bir ikili dosya biçiminin tersine mühendisliğiyle geliştirildi. Trimble Inc. veya SketchUp ile bağlantılı değildir ve onlar tarafından onaylanmamıştır.

### Kimler için?

- **3B, CAD ve BIM yazılımı geliştirenler:** Uygulamanızın Windows'ta, macOS'ta, Linux'ta veya tarayıcıda, SketchUp SDK'sı olmadan `.skp` dosyalarını açıp kaydetmesi için. [Bunu şimdiden yapanlara](#-üretimde-kullananlar) bakın.
- **Web geliştiricileri:** Bir SketchUp modelini sayfada göstermek için. Modeli sunucuda GLB'ye dönüştürün ya da [web görüntüleyicinin](https://iamahsanmehmood.github.io/openskp/) yaptığı gibi tarayıcıda okuyun.
- **BIM ve inşaat ekipleri:** SketchUp modellerini bir iş akışında, sunucuda veya CI'da IFC4, DXF ya da Fragments olarak kullanmak için.
- **Blender, FreeCAD ve Unreal kullanıcıları:** Yalnızca bir `.skp` açmak isteyenler [eklenti](#-blender-freecad-ve-unreal-eklentileri) kurabilir; kod gerekmez.
- **Model verisiyle çalışanlar:** Model klasörlerinden [makine öğrenmesi veri kümeleri](docs/DATASET.md) oluşturun ya da paylaşmadan önce dosyanın geçmişi hakkında neler içerdiğini [denetleyip temizleyin](docs/PROVENANCE.md).
- **Yapay zekâ destekli kodlama araçları:** [Yalnızca yazma API'siyle](#-yapay-zekâyla-da-yapılıyor) gerçek SketchUp modelleri oluşturabilirler.

### 1.11.0 sürümündeki yenilikler

- **Serbest kenarlar doğru yerde:** Örnek (instance) kullanan sahnelerde, kendi başlangıç noktasından 100 m'den uzağa çizilmiş bir parçanın serbest kenarları altı dilde de yeniden yüzeylerinin üzerine oturuyor.
- **Klasik dosyalarda sahneler:** Artık her dil sahne yazabiliyor (`add_scene` / `addScene` / `AddScene`: bir kamera ve gizlediği etiketler).
- **Dart artık SketchUp 2021+ dosyaları yazıyor** (`createVff()`): şimdilik yüzeyler, düz renkli malzemeler, etiketler, bileşenler ve gruplar.
- **Yol izleyiciler (path tracer) için GLB** (Python): `openskp convert model.skp out.glb --single-surface`, Blender Cycles gibi görselleştirme motorları için her yüzeyi bir kez ve çift taraflı yazar.
- **Rust paketi crates.io'da:** `cargo add openskp`. `layer_by_id()` burada yeni: bir yüzeyin veya kenarın katman kimliğinden katmanını bulur.

Yükseltme notlarıyla birlikte tüm değişiklikler: [CHANGELOG.md](CHANGELOG.md#1110--2026-12-16--all-5-languages) · [sürüm notları](https://openskp.com/release-notes.html#v1-11-0).

---

## ✨ Özellikler

| Özellik | Durum | Açıklama |
|:--------|:------:|:------------|
| **SKP 2021+ okuma (VFF)** | ✅ | Modern VFF ikili kapsayıcısı için tam destek |
| **Klasik SKP 3–2020 okuma (MFC)** | ✅ | Klasik MFC `CArchive` kapsayıcısı; çıktının yapısı VFF ile aynıdır. SketchUp 3–2020 desteklenir; gerçek bir SketchUp 5 dosyasında bilinen bir eksik vardır. Bkz. [docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support) |
| **3B geometri çıkarma** | ✅ | Köşe noktaları, kenarlar, yüzeyler, normaller ve UV koordinatları |
| **Bileşen hiyerarşisi** | ✅ | İç içe bileşen tanımları ve örneklerin (instance) dönüşümleri |
| **Sahne oluşturma / üçgenleme** | ✅ | İsteğe bağlı sahne oluşturma: yerleştirilmiş tüm sahne grafiği dünya koordinatlarına çevrilir, üçgenlere bölünür ve GLB'ye hazır hâle gelir; altı dilin hepsinde |
| **Katmanlar / etiketler** | ✅ | Renkleri ve görünürlükleriyle (`hidden` durumu) katman tanımları; altı dilin hepsinde tam erişim |
| **Malzemeler ve dokular** | ✅ | Malzeme özellikleri, renkler, saydamlık, renklendirilmiş malzemeler ve gömülü doku görselleri |
| **Stiller** | ✅ | SketchUp 4–2025 için `styles[].front_color`/`back_color` (2021+), modelin yüzey renkleri `face_front_color`/`face_back_color` ([#533](https://github.com/iamahsanmehmood/openskp/issues/533)) ve `color_by_tag` ([#697](https://github.com/iamahsanmehmood/openskp/issues/697)); sahneler boyanmamış yüzeyleri bu renklerle gösterir |
| **Dinamik bileşenler** | ✅ | 2021+ ve 2021 öncesi dosyalarda örneklerin, yüzeylerin, tanımların ve modelin öznitelik sözlükleri (dinamik bileşen formülleri ve seçenekleri), tüm değer türleriyle. Bkz. [tablo](docs/LANGUAGE_PARITY.md#2-feature-matrix) |
| **Gözlemlenebilirlik** | ✅ | İsteğe bağlı ilerleme bildirimi ve hatanın yerini de veren yapılandırılmış ayrıştırma hataları. Bkz. [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) |
| **GLB / OBJ / STL / PLY / DXF 3D / COLLADA / KMZ / IFC4 / JSON'a dönüştürme** | ✅ | glTF (GLB), Wavefront OBJ, STL, PLY, DXF 3D (AutoCAD Polyface Mesh), COLLADA (`.dae`), Google Earth KMZ, IFC4 (BIM) ve JSON üst verisine sıfırdan yazılmış yerel dönüştürme, altı dilin hepsinde; Python'da ayrıca OpenUSD (`.usda`). Üçüncü taraf CAD/BIM SDK'sı kullanılmaz. Bkz. [Dışa aktarma yetenekleri](docs/DEVELOPER_GUIDE.md#export-capabilities) |
| **Fragments'a (.frag) dönüştürme** | ✅ | BIM web görüntüleyicileri için, arada IFC olmadan doğrudan SketchUp → [ThatOpen Fragments](https://github.com/ThatOpen/engine_fragment) dışa aktarımı. Python (`openskp[fragments]`), TypeScript, .NET (`OpenSkp.Fragments`), C++ ve Rust'ta yayımlandı; Dart'ta (`openskp_fragments`) `main` dalında, pub.dev'de yayımlanmadı. Bkz. [docs/LANGUAGE_PARITY.md § Fragments](docs/LANGUAGE_PARITY.md#fragments-frag-support) ve [Fragments dışa aktarımı](docs/DEVELOPER_GUIDE.md#fragments-export) |
| **Fragments (.frag) dosyasını geri okuma** | ✅ | `.frag` içindeki `SHELL` geometrisini `InstancedScene` olarak okur (`CIRCLE_EXTRUSION` örnekleri bir uyarıyla atlanır). Python hem gerçek bir ThatOpen `IfcImporter` dosyasında hem de OpenSKP çıktısında doğrulandı; TypeScript, .NET, Dart (`main` dalında, yayımlanmadı), C++ ve Rust ise OpenSKP ile yazıp geri okunarak doğrulandı. Bkz. [docs/LANGUAGE_PARITY.md § Fragments](docs/LANGUAGE_PARITY.md#fragments-frag-support) ve [.frag dosyasını geri okuma](docs/DEVELOPER_GUIDE.md#reading-a-frag-file-back) |
| **Yerel `.skp` dosyaları yazma** | ✅ | Sıfırdan yeni `.skp` dosyaları oluşturur: geometri (gerçek daire/yay eğrileri, serbest çoklu çizgiler, delikli yüzeyler ve düzlemsel olmayan yüzeylerin otomatik üçgenlenmesi dahil), düz renkli/dokulu malzemeler, katmanlar, iç içe bileşen tanımları ve gruplar, örneklerin dönüşü/görünürlüğü ve özel öznitelik sözlükleri. Çalışma sırasında SDK gerekmez. Python ve C++, SketchUp'ın C kütüphanesiyle denetlenir; CI ise altı dilin de aynı baytları yazdığını denetler (rastgele kimlikler ve zaman damgaları hariç). Bkz. [Yazıcı doğrulaması](docs/LANGUAGE_PARITY.md#writer-validation) ve [Yazma yetenekleri](docs/DEVELOPER_GUIDE.md#write-capabilities) |
| **Var olan `.skp` dosyalarını düzenleme** | ✅ | Klasik biçimdeki bir dosyayı yükleyip genişletir: malzemelerini, katmanlarını ve bileşen tanımlarını yeniden kullanır, yeni geometri veya örnekler ekler ve yeni bir dosyaya kaydeder. Altı dilin hepsinde. Bkz. [Var olan bir dosyayı düzenleme](docs/DEVELOPER_GUIDE.md#editing-an-existing-file) |
| **Dosyadan yeniden oluşturma kodu üretme** | ✅ | Okunan bir `.skp` dosyasını, onu yeniden oluşturmak için aynı dilin yazma API'sini çağıran, okunabilir ve yeniden çalıştırılabilir kaynak koda çevirir: malzemeler, dokular, katmanlar, iç içe tanımlar, delikler, örnek düzeyinde boya ve adlar. Altı dilin hepsinde. Bkz. [Dosyadan kod üretme](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file) |
| **Yapay zekâ destekli kodlama araçlarına hazır** | ✅ | Bu araçların serbestçe kullanabileceği genel amaçlı ve iyi belgelenmiş bir yazma API'si (nesneye özel yardımcı işlevler gerekmez). İki ayrı aracın ürettiği beş modelle kanıtlandı; her biri, hazır şekil kütüphanesi olmadan, doğal dilde bir istemden veya referans fotoğraftan oluşturuldu. Bkz. [Yapay zekâyla üretilen modeller](docs/AI_MODELING.md) |
| **Akışla / düşük bellekle okuma** | ✅ | Altı dil de 2021+ dosyasını bileşen tanımlarını tek tek ele alarak gezer; böylece bellek tüm dosyaya göre değil, en büyük tanıma göre gerekir (TypeScript'te tamamlanan `SkpModel`, ~300 MB'lık dosyalarda yine de V8'in yığın sınırına ulaşabilir). Bkz. [Bellek mimarisi](docs/ARCHITECTURE.md#memory-architecture) ve [Başarım](docs/DEVELOPER_GUIDE.md#performance) |
| **SketchUp SDK'sı yok** | ✅ | SketchUp kurulumu veya lisansı gerekmez. TypeScript, .NET, Dart ve Rust yerel bağımlılık kullanmaz; C++, `miniz`, `TinyGLTF` ve `FlatBuffers` başlık dosyalarını CMake ile kendi içinde derler; Python ise `numpy`, `shapely`, `mapbox_earcut` (önceden derlenmiş yerel paketler), `trimesh` ve `defusedxml` gerektirir |
| **Platformlar arası** | ✅ | Linux, macOS ve Windows'ta çalışır |

---

## 📺 Basında

OpenSKP ile Blender ve FreeCAD eklentileri, mimarlık için Blender üzerine bir YouTube kanalı olan [Blender 3D Architect](https://www.youtube.com/@blender3darchitect) tarafından ele alındı:

<table>
<tr>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=q-Gjsa4tuPU"><img src="https://img.youtube.com/vi/q-Gjsa4tuPU/mqdefault.jpg" alt="Blender and FreeCAD Can Now Read and Write SketchUp Files (video, İngilizce)" width="100%"></a><br>
<b>Blender and FreeCAD Can Now Read and Write SketchUp Files</b><br>
<sub>Blender 3D Architect · Ekim 2026</sub>
</td>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=M43s__dC3FM"><img src="https://img.youtube.com/vi/M43s__dC3FM/mqdefault.jpg" alt="Blender 5.3 Just Made Importing SketchUp Files Easier Than Ever (video, İngilizce)" width="100%"></a><br>
<b>Blender 5.3 Just Made Importing SketchUp Files Easier Than Ever</b><br>
<sub>Blender 3D Architect · Kasım 2026</sub>
</td>
</tr>
</table>

Şuralarda da adı geçti:

- **Blender 3D Architect:** BIMCraft'ı, "OpenSKP'nin SketchUp dünyasına getirdiği türden bir atılım" olarak niteleyen [BIMCraft Just Broke Revit's File Lock-In](https://www.youtube.com/watch?v=0uX-DMzZo10)
- **Hacker News:** Ana sayfaya çıkan [açık kaynaklı SketchUp alternatifi KetchUp](https://news.ycombinator.com/item?id=50418176) başlığında bir yorumcu, programın SketchUp dosyalarını OpenSKP ile okuduğunu belirtiyor
- **Digital Production:** IngeTrazo'nun OpenSKP ile `.skp` içe aktarımını anlatan [IngeTrazo: A Home for the Render Farm](https://digitalproduction.com/2026/10/08/ingetrazo-open-source-architectural-modelling/)

---

## 🏭 Üretimde kullananlar

OpenSKP yalnızca bir kütüphane değildir; gerçekten kullanılan üretim uygulamalarının arkasındaki SketchUp okuma motorudur:

| Proje | Açıklama | OpenSKP'yi nasıl kullanıyor |
|:--------|:-------------|:---------------------|
| <img width="82" height="69" alt="image" src="https://frame-smart.com/assets/img/logo.png" /> [FrameSmart](https://frame-smart.com/) | 3B modelleri üst verileriyle (IFC, SketchUp ve daha fazlası) birlikte görüntüleme, paylaşma ve ortak çalışma platformu; Linux'ta barındırılır. | FrameSmart'ın SketchUp içe aktarma sürecinin tamamını baştan sona yürütür. |
|<img width="82" height="69" alt="image" src="https://ingetrazo.com/images/logo.png" /> [IngeTrazo](https://ingetrazo.com/) | İnşaat mühendisliği ve mimarlık için ücretsiz, Linux öncelikli 3B modelleyici; BIM → IFC köprüsü olan bir SketchUp alternatifi. | IngeTrazo'nun yerel `.skp` içe aktarma altyapısı olarak, Wine ve tescilli SketchUp DLL'i bağımlılığının yerini aldı. |
| <picture><source media="(prefers-color-scheme: dark)" srcset="assets/users/rayscaper-dark.svg" /><img width="120" alt="Rayscaper" src="assets/users/rayscaper-light.svg" /></picture> [Rayscaper](https://rayscaper.com/) | SketchUp için, siz modelledikçe canlı güncellenen fotogerçekçi görselleştirme eklentisi. | `.skp` modellerini OpenSKP ile okur. |
| <picture><source media="(prefers-color-scheme: dark)" srcset="assets/users/modlumi-dark.svg" /><img width="120" alt="Modlumi" src="assets/users/modlumi-light.svg" /></picture> [Modlumi](https://modlumi.com/) | Bağımsız tasarımcılar ve zanaatkârlar için, Windows'ta ve tarayıcıda çalışan pratik bir 3B modelleme uygulaması. | Var olan `.skp` modellerini OpenSKP ile açar ve içe aktarır. |
| [Sawhorse](https://sawhorse3d.com/) | Ahşap işleriyle uğraşanlar ve üreticiler için, tarayıcıda ve masaüstünde çalışan, ücretsiz, yerel öncelikli ve SketchUp tarzı bir it-çek modelleyici. | `.skp` dosyalarını `openskp` npm paketiyle açar. |
| <img width="56" height="56" alt="DrawPull" src="assets/users/drawpull.svg" /> [DrawPull](https://drawpull3d.com/) | Mimarlık ve tasarım için, masaüstünde ve tabletlerde çalışan hızlı, platformlar arası 3B it-çek modelleyici. | `.skp` modellerini OpenSKP'nin C++ kütüphanesiyle doğrudan içe ve dışa aktarır. |

OpenSKP'yi kendi projenizde mi kullanıyorsunuz? Buraya eklemek için [bir issue](https://github.com/iamahsanmehmood/openskp/issues) veya PR açın.

---

## 🌍 OpenSKP ile yapılanlar

Yukarıdaki üretim uygulamalarının dışında başka geliştiriciler de OpenSKP'yi kendi yazılımlarına ekledi. Bunlar, Aralık 2026'da GitHub'da bulabildiğimiz herkese açık projelerdir; her biri kodunda, bildirimlerinde veya belgelerinde OpenSKP'nin adını anıyor.

### `.skp` dosyalarını OpenSKP ile açan veya kaydeden uygulamalar

| Proje | Nedir | OpenSKP'yi nasıl kullanıyor |
|:--------|:-----------|:--------------------|
| [Rodeo](https://rodeo.build) | Tarayıcıda ücretsiz ve açık kaynaklı çizim ve 3B modelleme | npm paketiyle (okuyucu ve yazıcı) `.skp` dosyalarını açar ve 3B modeli `.skp` olarak kaydeder |
| [Hestia BIM](https://www.hestiabim.com) | Konut mimarisi için tarayıcı tabanlı BIM | SketchUp mobilyalarını npm paketiyle içe aktarır |
| [Serpentine3D](https://github.com/chisomobanzi/Serpentine3D) | OpenCASCADE üzerinde açık kaynaklı NURBS yüzey modelleyici | Linux, Windows ve Mac'te `.skp` dosyalarını Python paketiyle içe aktarır |
| [ToonStudio](https://www.toonstudio.cloud/) | Webtoon ve web romanı üretim platformu | SketchUp modellerini npm paketiyle 3B arka plan olarak içe aktarır |
| [DeepDraw](https://github.com/lihang185/deepdraw) | Çin'den hafif bir SketchUp alternatifi ([archieast.com](http://www.archieast.com)) | `.skp` içe aktarımı, pybind11 ile eklenmiş OpenSKP C++ kütüphanesidir |
| [PushForm](https://github.com/PushForm/pushform-app) | Marangozlar, mimarlar ve peyzajcılar için 2B/3B it-çek modelleyici | `.skp` dosyaları için npm paketini kullanır |
| [ModraUp](https://www.modraup.com/) | Eklenti destekli, SketchUp tarzı ücretsiz 3B modelleyici | `.skp` dosyalarını OpenSKP ile açar ve kaydeder |
| [BenchUp](https://benchup.io/) | Rust ile yazılmış, masaüstü ve web için ücretsiz 3B ahşap işleri ve mobilya tasarımı | `.skp` dosyalarını, içinde gelen C++ kütüphanesiyle içe aktarır |
| [Ketchup](https://github.com/pietrobb/Ketchup) | Rust ve Open CASCADE ile açık kaynaklı 2B/3B parametrik modelleyici | `.skp` dosyalarını, içinde gelen Rust paketiyle okur |
| [SketchyUp](https://github.com/zygote55/sketchyup) | Linux için yerel 3B modelleyici (C++20, Qt 6) | `.skp` içe aktarımı için OpenSKP'nin belirli bir sürümünü içinde barındırır |
| [Workbench3D](https://github.com/drakeg/workbench3d) | 3B modelleyici | npm paketini kullanır |
| [ARCA](https://github.com/enygma-id/arca) | BIM'den CBS'ye dönüştürücü (GeoJSON, GLB, CityJSON, CityGML) | SketchUp modellerini bir OpenSKP bağdaştırıcısıyla dönüştürür |
| [acoustic-spaces](https://github.com/naelolaiz/acoustic-spaces) | Oda akustiği benzetimi araştırması | Bir akustik veri kümesindeki SketchUp oda modellerini okur |
| [sketchup-to-pdf-converter](https://helggaa.github.io/sketchup-to-pdf-converter/) | Tarayıcıda `.skp` görüntüleyici ve PDF dışa aktarıcı | React, Three.js ve OpenSKP ile geliştirildi |
| [SKP Older](https://skpolder.com/) | Yeni `.skp` dosyalarını, sunucuya yüklemeden SketchUp 2017 biçimine dönüştüren tarayıcı aracı | npm paketiyle okur, 2017 dosyasını paketin klasik yazıcısıyla yazar |

### OpenSKP'den uyarlanan veya onunla karşılaştırılan okuyucular

| Proje | Nedir | OpenSKP ile bağlantısı |
|:--------|:-----------|:----------------|
| [ConstructCraft](https://constructcraft.net) | Rust ile açık kaynaklı BIM modelleme | `.skp` okuyucusu ve yazıcısı, OpenSKP'nin Rust uyarlamasıdır |
| [Curiosity XRay.3D](https://github.com/curiosity-ai/x-ray-others) | Curiosity'nin arama platformu için 3B dosya okuma | C# SketchUp okuyucusu OpenSKP'nin kayıt düzenini izler; üçüncü taraf bildirimlerinde belirtilir |
| [TeamCraft](https://warr-ev.github.io/TeamCraft/) | Rust ile açık kaynaklı PDM/PLM | SketchUp önizlemeleri için OpenSKP'nin bir Rust uyarlamasını içerir |
| [Hoard](https://azazel-labs.github.io/Hoard/) | Oyun varlığı yöneticisi | `.skp` dosyalarını OpenSKP'nin bir Rust uyarlamasıyla okur |
| [Xtrude CAD](https://xtrudecad.org) | Rust ile, 3B yazdırılabilir hassas parçaların it-çek modellemesi | `.skp` okuyucusu OpenSKP'nin okuma kodundan türetilmiştir |
| [ModelCraft](https://getcadcraft.com/apps/modelcraft) | İt-çek 3B modelleme (CadCraft paketi) | Kendi okuyucusunu kullanır; OpenSKP'nin npm paketiyle karşılaştırılarak denetlenir |
| [CivilKit CAD](https://civilkit.io/cad/) | Rust ve WebAssembly ile B-rep CAD çekirdeği | `.skp` okuyucusu OpenSKP'nin çıktısıyla karşılaştırılarak denetlenir |
| [skp2ifc](https://github.com/MTPython406/skp2ifc) | Python ile SketchUp'tan IFC4'e dönüştürücü | Okuyucusu OpenSKP'den türetilmiştir |

### Başka geliştiricilerin eklentileri

| Eklenti | Program | Ne yapar |
|:-------|:----|:-------------|
| [SketchUp Imparator](https://github.com/gurkanerol/sketchup-imparator) | Blender | OpenSKP'yi içinde barındıran yerel `.skp` içe aktarıcı |
| [freecad_sketchup_plugin](https://github.com/djbarrow/freecad_sketchup_plugin) | FreeCAD | `.skp` modellerini gruplar, bileşenler, renkler ve etiketlerle açar |
| [ingetrazo-skp-dc-import](https://github.com/moominot/ingetrazo-skp-dc-import) | IngeTrazo | SketchUp dinamik bileşenlerini içe aktarır |

### Yer aldığı listeler

[awesome-reverse-engineered](https://github.com/alexgaoth/awesome-reverse-engineered) · [3d-resources](https://github.com/devanshutak25/3d-resources) · [Awesome-AECO](https://github.com/osama-ata/Awesome-AECO) · [awesome-digital-built-environment](https://github.com/Z-Arghavan/awesome-digital-built-environment) · [OSArch](https://osarch.org) yazılım listesi

OpenSKP ile burada olmayan bir şey mi yaptınız? Eklemek için [bir issue](https://github.com/iamahsanmehmood/openskp/issues) veya PR açın.

---

## 🧩 Blender, FreeCAD ve Unreal eklentileri

`.skp` dosyalarını zaten kullandığınız araçların içinde kullanın. Üç eklenti de bu proje üzerine kuruludur: Trimble SDK'sı veya SketchUp kurulumu gerekmez.

| Eklenti | Son sürüm | Uyumlu sürümler | Ne yapar | Nasıl edinilir |
|:-------|:------:|:-----------|:-------------|:-------|
| **[Blender](https://github.com/iamahsanmehmood/blender-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/blender-openskp?label=)](https://github.com/iamahsanmehmood/blender-openskp/releases/latest) | Blender 4.2.4 ve sonrası | İçe ve dışa aktarma. Bileşenler koleksiyon örneği veya bağlantılı kopya olur (1.000 kez yerleştirilen bileşen tek bir ağ kadar yer tutar); malzemeler ve dokular, koleksiyon olarak etiketler, kamera olarak sahneler, isteğe bağlı metinler ve ölçüler. Ağları, koleksiyon örneklerini ve malzemeleri dışa aktarır. | Blender'da **Edit → Preferences → Get Extensions** yolunu açıp **OpenSKP** aratın ([Blender Extensions](https://extensions.blender.org/add-ons/openskp-import-export/)); ya da [zip dosyası](https://github.com/iamahsanmehmood/blender-openskp/releases/latest) |
| **[FreeCAD](https://github.com/iamahsanmehmood/freecad-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/freecad-openskp?label=)](https://github.com/iamahsanmehmood/freecad-openskp/releases/latest) | FreeCAD 1.1 ve sonrası | Üçgen ağ değil, gerçek B-rep geometrisi olarak içe ve dışa aktarma. Parça ve bağlantı olarak SketchUp bileşen hiyerarşisi, renkler ve dokular, etiketler, metinler ve ölçüler; katılar, gerçek daire ve silindirler ile montajlar için seçenekler. | [Zip dosyası](https://github.com/iamahsanmehmood/freecad-openskp/releases/latest): içindeki klasörü FreeCAD'in `Mod` klasörüne kopyalayın ve [openskp'yi PyPI'dan kurun](https://github.com/iamahsanmehmood/freecad-openskp#installation) |
| **[Unreal Engine](https://github.com/iamahsanmehmood/unreal-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/unreal-openskp?include_prereleases&label=)](https://github.com/iamahsanmehmood/unreal-openskp/releases) | Windows 11'de Unreal Engine 5.8 (ilk önizleme; Linux'ta henüz doğrulanmadı) | Yalnızca içe aktarma; [Noor Ali](https://github.com/nooraliqureshi) ve Ahsan Mehmood geliştirdi. Her bileşen için bir Static Mesh, dokulu ve saydam malzemeler, aktör olarak model hiyerarşisi, Layers olarak etiketler. | [Zip dosyası](https://github.com/iamahsanmehmood/unreal-openskp/releases): içindeki `OpenSKP` klasörünü projenizin `Plugins` klasörüne kopyalayın |

Her eklentinin kendi deposunda ayrı bir kılavuzu, değişiklik günlüğü ve sorun takibi vardır; Blender, FreeCAD veya Unreal'a özgü sorunları lütfen orada bildirin. Her eklenti, yeni OpenSKP sürümüne kendi bir sonraki sürümüyle geçer.

---

## 💼 Özel iş ve ücretli destek

OpenSKP ücretsizdir ve MIT lisanslıdır; bu değişmeyecek. Hata bildirimleri ve sorular da ücretsiz kalır: eskisi gibi [Issues](https://github.com/iamahsanmehmood/openskp/issues) ve [Tartışmalar](https://github.com/iamahsanmehmood/openskp/discussions) bölümlerini kullanın.

Bunun üzerine geliştirilmesini istediğiniz bir şey varsa ücretli iş alıyorum. Ben Ahsan, projenin sorumlusuyum.

| İhtiyacınız | Yaptığım iş |
|:---------|:----------|
| **Ürününüzde SketchUp dosyaları** | Web uygulamanızda, masaüstü uygulamanızda veya sunucunuzda, dilinize uygun OpenSKP paketiyle içe ve dışa aktarma |
| **Dönüştürücü veya toplu iş akışı** | SKP'den GLB, IFC, DXF, Fragments veya kendi biçiminize; sizin dosyalarınızla çalıştırılır ve onlarla denetlenir |
| **Sizin takviminize göre bir özellik veya düzeltme** | Teslim tarihinize göre geliştirilir ve kabul ederseniz burada herkes için yayımlanır |
| **Eklenti** | Ruby ile SketchUp uzantıları; Blender ve FreeCAD eklentileri |
| **3B ve CAD dosyalarıyla çalışan yapay zekâ** | Claude veya ChatGPT'nin modelleri okuyup değiştirmesini sağlayan MCP sunucuları ve yapay zekâ araçları |

**İletişim:** [Upwork](https://www.upwork.com/freelancers/~013b870f45cd7e4345) veya [Fiverr](https://www.fiverr.com/me_ahsanmehmood). Elinizde hangi dosyaların olduğunu ve onlardan ne elde etmek istediğinizi yazın; sabit bir fiyatla yanıt vereyim.

---

## 🖥️ Platform desteği

| Platform | Sürüm | Durum | Kurulum |
|:---------|:--------|:------:|:--------|
| 🐍 **Python** | [![PyPI](https://img.shields.io/pypi/v/openskp.svg?label=)](https://pypi.org/project/openskp/) | ✅ Kullanılabilir | `pip install openskp` |
| 📘 **TypeScript / JS** | [![npm](https://img.shields.io/npm/v/openskp.svg?label=)](https://www.npmjs.com/package/openskp) | ✅ Kullanılabilir | `npm install openskp` |
| 🚀 **.NET / C#** | [![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?label=)](https://www.nuget.org/packages/OpenSkp) | ✅ Kullanılabilir | `dotnet add package OpenSkp` |
| 🎯 **Dart / Flutter** | [![Pub](https://img.shields.io/pub/v/openskp.svg?label=)](https://pub.dev/packages/openskp) | ✅ Kullanılabilir | `dart pub add openskp` |
| ⚙️ **C++17** | [![C++](https://img.shields.io/github/v/release/iamahsanmehmood/openskp?filter=cpp-v*&label=)](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) | ✅ Kaynak paketi | `find_package(OpenSkp CONFIG REQUIRED)` |
| 🦀 **Rust** | [![crates.io](https://img.shields.io/crates/v/openskp.svg?label=)](https://crates.io/crates/openskp) | ✅ Kullanılabilir | `cargo add openskp` |

Altı dil de 2026-12-16 yayınıyla **1.11.0** sürümünde. Sürüm numaraları aynı, yetenekleri de neredeyse aynı: Python, TypeScript, .NET ve Rust, SketchUp 2021+ dosyaları da yazar; Dart'ta bu yazıcının temel kısmı vardır. Python ve TypeScript'te komut satırı (`openskp info` / `convert`) ve `purge` / `repair` bulunur. Sağlık raporu, `diff`, `quantities`, `evaluate`, yüzey çizgeleri ve nokta bulutları, OpenUSD dışa aktarımı, veri kümesi oluşturucu, köken raporu ve `openskp scrub` yalnızca Python'dadır. Daha küçük birkaç fark aşağıda listelenmiştir. Altı dil de hem modern VFF (2021+) hem de klasik MFC (SketchUp 3–2020) `.skp` kapsayıcılarını okur ve aynı isteğe bağlı sahne oluşturma (`buildScene()`) ve gözlemlenebilirlik API'lerini destekler. Diller arasındaki farkların ve bugün hangi SketchUp dosya sürümlerinin gerçekten okunabildiğinin ayrıntıları hemen aşağıdaki bölümdedir.

---

## 🔀 Dillere göre özellik desteği

Altı dildeki başlıca özellikler: ✅ 1.11.0'da var, 🔶 kısmen var (hücreye bakın), ❌ henüz aktarılmadı. Bu, kısaltılmış tablodur; tüm ayrıntılar **[docs/LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md)** dosyasındadır.

| Özellik | Python | TypeScript | .NET | Dart | C++ | Rust |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| SketchUp 2021+ dosyalarını (VFF) ve SketchUp 3'ten 2020'ye klasik dosyaları okuma ([§4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Geometri, etiketler, malzemeler ve dokular, bileşenler ve gruplar | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Stiller, modelin yüzey renkleri (`face_front_color`/`face_back_color`, sahnelerde kullanılır) ve `color_by_tag` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Örneklerin, yüzeylerin, tanımların ve modelin öznitelik sözlükleri (dinamik bileşenler), tüm değer türleri | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| JSON dışa aktarımında öznitelik sözlükleri (Python'da GLB'nin yanındaki ek dosyada da) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Sahneler, metinler, ölçüler, yardımcı çizgiler ve noktalar | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 2021+ dosyalarının kesit düzlemleri | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ |
| Model ve her sahne için hangi kesit düzleminin etkin olduğu (2021+ dosyaları) | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ |
| Sahne oluşturma, örnekleri koruyan sahneler, renklendirilmiş dokular | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Serbest kenar eğrileri (yapısal iskelet) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Yazıcı (`create()`): malzemeler, etiketler, tanımlar, gruplar, yüzeyler, eğriler, görseller | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Yazıcı: metinler, ölçüler, kesit düzlemleri, yardımcı geometri | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 2021+ dosyaları için yazıcı (`create_vff()` / `createVff()` / `NewVffFile()`), sahneler dahil | ✅ | ✅ | ✅ | 🔶 yüzeyler, düz renkli malzemeler, etiketler, bileşenler, gruplar | ❌ | ✅ |
| Yazıcı: klasik dosyalarda sahneler (`add_scene`: kamera + gizli etiketler) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Düzenleyici (`open_existing()`), kod üretici | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Dışa aktarma: GLB / OBJ / STL / PLY / DXF / IFC4 / JSON | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| IFC: birimler, etiket görünürlüğü, özellik kümeleri, sınıflandırma; açıklama olarak eğriler ve yaylar | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Dışa aktarma: COLLADA (`.dae`) ve Google Earth KMZ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Dışa aktarma: OpenUSD (`.usda`) | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **Fragments (`.frag`) dışa ve içe aktarımı** ([ayrıntılar](docs/LANGUAGE_PARITY.md#fragments-frag-support)) | ✅ | ✅ | ✅ | 🔶 `main` dalında, pub.dev'de yok | ✅ | ✅ |
| Komut satırı (`openskp info` / `openskp convert`) | ✅ | ✅ `npx openskp` | ❌ | ❌ | ❌ | ❌ |
| Sağlık raporu (`openskp info --health`), `openskp diff` ve `openskp quantities` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Veri kümesi oluşturucu, köken raporu ve `openskp scrub` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Yüzey çizgeleri, etiketli nokta bulutları ve `openskp evaluate` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Kullanılmayan tanımları, malzemeleri, etiketleri, etiket klasörlerini, stilleri ve küçük resimleri temizleme (`purge` / `openskp purge`) | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| Hasarlı 2021+ `.skp` dosyalarını onarma (`repair` / `openskp repair`) | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| Bileşen ölçekleme tutamacı maskesi (`Definition.no_scale_mask`) | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |

### Gerçek SketchUp dosya sürümü desteği

**SketchUp 3'ten 2020'ye** kadarki klasik MFC dosyaları ve **SketchUp 2021+** modern VFF dosyaları altı dilin hepsinde okunur; 1.8.0'dan beri buna gerçek SketchUp 3 dosyaları da dahildir. Hâlâ açık bir bildirim var: TypeScript'te okunamayan bir SketchUp 5 dosyası, bu tür dosyalar için yapılan düzeltmeden sonra yeniden sınanmadı. Yazma tarafında `create()` ve `open_existing()`, her dilde SketchUp 2017 ve sonrasının doğrudan açtığı bir **SketchUp 2017** (`{17.0.1}`) klasik MFC dosyası üretir. Python'ın `create_vff()`, TypeScript'in `createVff()`, .NET'in `SkpCreate.NewVffFile()` ve Rust'ın `create_vff()` işlevleri SketchUp 2021+ VFF dosyaları da (SketchUp 2025 biçimi) yazar; Dart'ın `createVff()` işlevi de yüzeyler, düz renkli malzemeler, etiketler, bileşenler ve gruplar için aynısını yapar. Her yazıcı boş belgesini kodla oluşturur; hiçbir pakette SketchUp'ın oluşturduğu bir dosya yoktur.

Sürüm ve dil bazında tam durum tablosu ve kanıtlar (yapay test dosyaları, SDK ile yazılmış dosyalar ve gerçek dosyalarla yapılan çok sürümlü tarama): **[docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)**.

---

## 🚀 Hızlı başlangıç

Dilinizi seçin; aşağıdaki her örnek güncel genel API ile çalışır (İngilizce README yazılırken doğrulandı). Tümü için (üçgenlenmiş ağlar için isteğe bağlı `buildScene()` adımı, bellek/başarım önerileri, ilerleme ve hata izleme, eski biçim desteği ve yazma/düzenleme API'sinin tamamı) **[Geliştirici Kılavuzu](docs/DEVELOPER_GUIDE.md)**'na bakın.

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

**Yazma:**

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

Sıfırdan başlamak yerine var olan bir dosyayı genişletmek için `open_existing()` kullanın. Geliştirici Kılavuzu'nda [Var olan bir dosyayı düzenleme](docs/DEVELOPER_GUIDE.md#editing-an-existing-file) bölümüne bakın.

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

**Yazma:**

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

**Yazma:**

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

**Yazma:**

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

**Yazma:**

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

// Opt-in: the placed, triangulated scene
let scene = skp.build_scene(&ParseOptions::default())?;
export_glb(&scene, "my_model.glb", &GlbOptions::new().with_textures(true))?;
export_obj(&scene, "my_model.obj", true)?;
```

**Yazma:**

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

SketchUp 2021+ dosyaları için `create_vff()` ve tarayıcıdaki görüntüleyici dahil daha fazlası: [Rust kılavuzu](packages/rust/README.md).

---

## 🤖 Yapay zekâyla da yapılıyor

Yukarıdaki yazıcı bilerek genel amaçlı ve iyi belgelenmiş bir API'dir: `add_chair()` veya `add_staircase()` gibi yardımcı işlevler yoktur; yalnızca malzemeler, yüzeyler, bileşenler ve örnekler vardır. Bu da onu yapay zekâ destekli kodlama araçları için alışılmadık ölçüde uygun kılıyor: iki ayrı araçla, yalnızca yukarıda belgelenen API kullanılarak, doğal dilde istemlerden (veya referans fotoğraflardan) beş örnek model üretildi. Bunlardan üçünü Antigravity yaptı:

<table>
<tr>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/chair-table-armchair.png" alt="Yapay zekâyla üretilmiş koltuk ve yan sehpa" width="100%"><br>
<sub>Koltuk ve yan sehpa: incelen ayaklar, kavisli ve bölümlenmiş sırtlık</sub>
</td>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/executive-desk.png" alt="Yapay zekâyla üretilmiş çekmeceli yönetici masası" width="100%"><br>
<sub>Yönetici masası: iç içe 8 bileşen tanımı</sub>
</td>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/phone-front-back.png" alt="Yapay zekâyla referans fotoğraftan modellenmiş akıllı telefon" width="100%"><br>
<sub>Akıllı telefon: doğrudan ürünün referans fotoğrafından modellendi</sub>
</td>
</tr>
</table>

**Bir MCP sunucusuyla koca bir bina.** [SAIE](https://github.com/iamahsanmehmood/saie), yapay zekâ araçlarına SketchUp modelleri için 97 araç sunar ve çevrimdışı `.skp` okuma ve yazma işlerini OpenSKP ile yapar. Bir yapay zekâ aracı, SAIE ile bu iki katlı villayı SketchUp olmadan, tek bir `.skp` dosyasında 1.201 yerleştirilmiş parçayla oluşturdu. [İki dakikalık filmi izleyin](https://github.com/iamahsanmehmood/saie#built-with-saie).

<div align="center">
<img src="docs/assets/ai-modeling/saie-villa-parts.gif" width="720" alt="Çatı, üst kat ve zemin kat olarak ayrılmış villa; odaları, merdivenleri ve mobilyalarıyla"/>
</div>

**Taranmış 25 çizimden koca bir ev.** Başka bir yapay zekâ aracı, Robie Evi'ni 1963 tarihli rölöve çizimlerinden oluşturdu ve sonucu paftalarla karşılaştırarak ölçtü. Ev, [bu sayfanın başında](#openskp) gösteriliyor; [film, hikâye, model ve çizimler](https://openskp.com/blog/robie-house-from-25-drawings.html) openskp.com adresinde.

Yazının tamamı için [Yapay zekâyla üretilen modeller](docs/AI_MODELING.md) belgesine bakın: bunun neden işe yaradığı, başka örnekler (gerçek kod parçaları ve kesin bileşen/malzeme sayılarıyla), kendi yapay zekâ aracınızı bugün OpenSKP ile nasıl çalıştıracağınız ve katkıda bulunmak isteyenler için açık konular (görselleştirme/doğrulama geri bildirim döngüsü, daha fazla örnek model).

---

## 🏛️ Mimari

İkisi de altı dilin hepsinde yerel olarak yazılmış iki bağımsız akış vardır: var olan bir `.skp` dosyasını **okuma ve dönüştürme** ile yalnızca aynı genel API'yi kullanarak yeni bir dosya **yazma** (veya var olanı düzenleme).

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

**Okuma**, TLV ağacının tamamını bellekte kurmak yerine kayıtları tek tek akıtır; altı dil de bileşen tanımları listesini aynı şekilde böler. 100.000'den fazla bileşen tanımı içeren gerçek üretim dosyalarını işleyebilmelerini sağlayan budur: bellek, tüm dosyaya göre değil, en büyük tanıma göre gerekir. TypeScript'te tamamlanan `SkpModel`, ~300 MB'lık dosyalarda yine de V8'in yığın sınırına ulaşabilir; bkz. [Başarım](docs/DEVELOPER_GUIDE.md#performance). `parse()` (hafif, tanım bazında) ile `buildScene()` (isteğe bağlı, yerleştirilmiş sahne grafiğinin tamamı) bilerek ayrı tutulur; böylece en yaygın kullanımda gerekmeyen sahne çözümlemesinin bedeli ödenmez.

**Yazma** ise tersine işler: büyük bir girdiyi akıtmak yerine, boş bir SketchUp belgesini alan alan kodla oluşturur ve ona yeni sınıf/geri başvuru varlıkları ekler. Bu, [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) belgesinde okuma için anlatılan protokolün tersidir. Hiçbir pakette SketchUp'ın veya SDK'sının oluşturduğu bir dosya yoktur. `open_existing()` da bundan yararlanır: önce kaynak dosyayı bütünüyle okur, ardından yeni geometri eklenmeden önce anladığı her şeyi aynı yazma API'sinden yeniden geçirir.

> 📖 Bellek modeli, yazıcının tasarımı, .NET'in neden gerçekten farklı bir bellek çözümüne ihtiyaç duyduğu ve altı dilin iç yapılarının birbirine nasıl karşılık geldiği dahil mimarinin tamamı için [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) belgesine bakın.

---

## 📁 Proje yapısı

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

## 🔬 Nasıl çalışır?

SketchUp `.skp` dosyaları, SketchUp 2021 ile gelen ve **VFF** adı verilen tescilli bir ikili biçim kullanır. OpenSKP bunları şöyle okur:

### 1. Başlığın doğrulanması
Her SKP dosyası sihirli bir işaretle (`FF FE FF 0E`) başlar; ardından UTF-16LE ile yazılmış bir sürüm metni gelir. OpenSKP, biçimin uyumlu olduğundan emin olmak için bu başlığı doğrular.

### 2. ZIP içeriğinin çıkarılması
SKP dosyası, başlıktan sonra gelen bir ZIP arşividir. İçinde şunlar bulunur:
- **`model.dat`**: İkili geometri verisi (TLV ile kodlanmış)
- **`materials/*/material.xml`**: Malzeme tanımları ve dokular
- **`meta/*.png`**: Küçük resimler ve önizleme görselleri

### 3. TLV ayrıştırma
`model.dat` ikili dosyası **Etiket-Uzunluk-Değer (Tag-Length-Value, TLV)** kodlaması kullanır:
- **Etiket (tag)**: 2 baytlık tanımlayıcı (little-endian)
- **Uzunluk (length)**: 4 baytlık veri boyutu (little-endian)
- **Değer (value)**: Belirtilen uzunlukta ham bayt

Bazı etiketler *kapsayıcıdır*: verileri, bir ağaç yapısı oluşturan iç içe TLV öğeleri dizisidir.

### 4. Modelin oluşturulması
OpenSKP, bilinen etiketleri temel geometri öğeleriyle, bileşen hiyerarşileriyle, katmanlarla ve malzemelerle eşleştirerek yapılandırılmış ve sorgulanabilir bir model nesnesi oluşturur.

### 5. Koordinat dönüşümü
SketchUp, **Z ekseninin yukarı baktığı ve birimin inç olduğu** bir koordinat sistemi kullanır. OpenSKP'nin tüm çıktılarında aynı eksen değişimi (Y yukarı) uygulanır; yalnızca birim ölçeği bağlama göre değişir. GLB köşe konumları için (glTF belirtimine göre Y yukarı, **metre**):

```
x_m =  x_inches × 0.0254
y_m =  z_inches × 0.0254
z_m = -y_inches × 0.0254
```

Başlangıç noktasından 100 m'den uzaktaki ağlar, float32 `positions` değerlerini ağ başına float64 bir `origin` noktasına göre saklar. Çizerken veya ham konumları okurken `origin` değerini geri ekleyin (ya da `world_positions` / `worldPositions` / `WorldPositions` yardımcısını kullanın).

Sahne grafiğindeki `position_mm` alanları (`InstanceNode`/`MeshMetadata`) aynı eksen değişimini kullanır, ancak birimleri **milimetredir** (`× 25.4`); çünkü bunlar görselleştiriciye giden köşe verisi değil, yerleştirme ve inceleme için üst veridir.

> 📖 Yukarıdakiler modern VFF (2021+) kapsayıcısını anlatır. 2021 öncesi dosyalar tamamen farklı bir kapsayıcı kullanır (ZIP içermeyen, klasik bir MFC `CArchive` nesne grafiği akışı). OpenSKP, SketchUp 3–2020 dosyalarını kendisi algılar ve aynı `parse()` çağrısıyla işler. Sürüm bazında destek için [docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support), ayrıntılar için [Geliştirici Kılavuzu'nun eski biçim bölümü](docs/DEVELOPER_GUIDE.md#legacy-format-support-sketchup-32020), VFF/TLV belirtiminin tamamı için [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) belgesine bakın.

### Yazma

`create()` ve `open_existing()`, her dilde **SketchUp 2017 (`{17.0.1}`) klasik MFC** kapsayıcısı üretir. SketchUp 2017 ve sonrası bunu doğrudan açar; bu projenin klasik yazıcısı ve düzenleyicisi de bu biçimin tersine mühendisliğiyle geliştirildi. Her dilin klasik yazıcısı [boş SketchUp 2017 belgesini](packages/python/src/openskp/_blank_document.py) alan alan kodla oluşturur ve ona yeni sınıf/geri başvuru nesne grafiği varlıkları ekler. Bu, [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) belgesinde okuma için anlatılan kodlamanın tersidir. Pakete SketchUp'ın veya SDK'sının oluşturduğu hiçbir dosya eklenmez. Python'ın [`create_vff()`](packages/python/src/openskp/create_vff.py), TypeScript'in `createVff()`, .NET'in `SkpCreate.NewVffFile()` ve Rust'ın `create_vff()` işlevleri modern **SketchUp 2021+ VFF** dosyalarını aynı şekilde, kodla oluşturulan boş bir SketchUp 2025 belgesinden yazar; Dart'ın `createVff()` işlevi bunu yüzeyler, düz renkli malzemeler, etiketler, bileşenler ve gruplar için yapar. API'nin tamamı ve davranışı için Geliştirici Kılavuzu'ndaki [Yazma yetenekleri](docs/DEVELOPER_GUIDE.md#write-capabilities) bölümüne bakın.

### Dönüştürme

`parse()` ve `buildScene()` yalnızca bir okuyucu değil, aynı zamanda bir dönüştürücünün ilk yarısıdır: `buildScene()` çıktısı (üçgenlenmiş, dünya koordinatlarında, malzemeye göre gruplanmış) her biçimin dışa aktarıcısının tam ihtiyaç duyduğu yapıdadır. Bu yüzden `.skp` → GLB/OBJ/STL/PLY/DXF/IFC4/COLLADA/KMZ/JSON dönüşümü, her dilde aynı verinin üzerine her biçim için sıfırdan yazılmış bir serileştiricidir; arada CAD/BIM SDK'sı yoktur, başka bir araç da çağrılmaz. OpenSKP ters yönde (glTF/IFC/OBJ → `.skp`) dönüştürücü sunmaz, ancak yukarıdaki yazıcı böyle bir aracı yapmayı kolaylaştırır: `SkpBuilder` nesnesini sıfırdan bir çizim yerine diğer biçimin geometrisiyle doldurun. Dil bazında API'nin tamamı için Geliştirici Kılavuzu'ndaki [Dışa aktarma yetenekleri](docs/DEVELOPER_GUIDE.md#export-capabilities) bölümüne bakın.

### Dosya kökeni (Python)

`.skp` dosyaları çoğu zaman dokuların, yüklenen bileşenlerin, içe aktarılan görsellerin, stillerin, yüklenen sınıflandırma şemalarının ve önceki kayıtların tam disk yollarını; bunların yanında dosya ve tanım GUID'lerini, kayıt zamanlarını, coğrafi konumu, 3D Warehouse ve eklenti sözlüklerini ve iletişim metinlerini taşır. Python'daki `openskp.provenance_report(path)` ve `openskp info --provenance [--json] file.skp`, saklanan her öğeyi geldiği ikili kayıt, etiket yolu veya ZIP girdisiyle birlikte listeler. Ayrıca yollardan çıkarılan kullanıcı klasörü adlarını, sürücü harflerini, ağ paylaşımlarını, işaret edilen işletim sistemlerini ve klasör yolu içeren korunmuş öznitelik sözlüklerini de verir:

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

`openskp.scrub(src, dst, *, remove=..., keep=..., dry_run=False)`, modeli `create()` veya `open_existing()` ile yeniden oluşturmadan, yalnızca seçilen kayıtları değiştirerek `dst` konumuna bir kopya yazar (`src` hiçbir zaman değiştirilmez). Kullanıcının yazdığı adları, açıklamaları, kılavuz çizgisi/ölçü metinlerini, korunan öznitelik değerlerini (klasör yolu, e-posta veya web adresi içerseler bile), yalın doku/bileşen dosya adlarını ve gömülü küçük resimlerin piksellerini **kaldırmaz**. Bunlar, kullanıcı karar verebilsin diye `result.kept` içinde listelenmeye devam eder (korunan bir sözlük klasör yolu içeriyorsa `--remove plugin-dictionaries` önerisiyle birlikte).

Rapor yalnızca dosyada saklananı belirtir, hiçbir zaman tahmin yürütmez: `"3 bilgisayarda oluşturuldu"` veya `"X tarafından yazıldı"` demez; `"saklanan yollarda 3 farklı kullanıcı klasörü geçiyor"` der ve nerede geçtiklerini listeler. Bir doku veya bileşen yolundaki kullanıcı klasörü adı, dosyayı kimin yaptığının kanıtı değildir. Tüm öğe türleri, kaynaklar ve temizleme güvenceleri için **[docs/PROVENANCE.md](docs/PROVENANCE.md)** belgesine bakın.

### Veri kümesi oluşturucu (Python)

Python'daki `openskp.dataset.build(folder, out_dir, ...)` ve `openskp dataset build <folder> <out>`, bir `.skp` klasörünü her çalıştırmada aynı sonucu veren JSONL'ye (`models.jsonl`), model başına NumPy `.npz` dizilerine (`arrays/<model_id>.npz`), isteğe bağlı Parquet'e (`openskp[parquet]` / `pyarrow` kuruluysa `models.parquet`) ve zaman damgası içermeyen bir derleme bildirimine (`summary.json`) dönüştürür. Dünya koordinatlarındaki üçgen ağı, yüzey başına etiketleri (`tag`, `material`, `definition`, `instance_path`), sahne grafiğini (`definitions`, yerleştirilmiş `nodes`, 4x4 yerel/dünya dönüşümleri), metin/ölçü/ad/açıklama alanlarını ve model/sahne kameralarını çıkarır. Her dosya, süre sınırı olan ayrı bir alt süreçte işlenir:

```bash
openskp dataset build ./skp_models ./out_dataset
```

OpenSKP araç sunar, toplanmış model sunmaz: bir `.skp` model kümesinin eğitimde kullanılıp kullanılamayacağı, modellerin nereden geldiğine ve koşullarına bağlıdır. Kayıtların ve `.npz` şemasının tamamı için **[docs/DATASET.md](docs/DATASET.md)** belgesine bakın.

### Model sağlık raporu (Python)

Python'daki `openskp.health_report(path_or_model)` ve `openskp info --health [--json] file.skp`, hem tanım bazında hem de modelin tamamı için geometri, tanım, malzeme, etiket, boyut, kapsayıcı hasarı ve başvuru bilgilerini inceler: katılar (her kenarı iki yüzeyin kullandığı) ve içinde başka yerleştirme olmayan tanımların manifold durumu; açık/başıboş/manifold olmayan/sıfır uzunluklu kenarlar; kullanılmayan/erişilemeyen/boş tanımlar; yinelenen/kullanılmayan/dokusu eksik malzemeler; kullanılmayan etiketler; dosya boyutunun nereye gittiği (en ağır ve kullanılmayan tanımlar, dokular, öznitelik sözlükleri ve temizlemeyle kazanılacak tahmini yer); hasar denetimleri (4 GiB'den büyük `model.dat`, yanlış TLV/ZIP boyut değerleri, VFF bütünlük değeri, hatalı ZIP CRC'leri, klasik dosyalarda kesilme ve kısmi okuma); bozuk tanım, malzeme ve stil başvuruları ve sade bir sonuç (`fine` / `purge would save ...` / `needs repair`). Her bulgu, bulunduğu ikili kayıt, TLV etiket yolu veya ZIP girdisiyle birlikte verilir:

```bash
openskp info --health my_model.skp
openskp info --health --json my_model.skp
```

Raporlanan tüm alanlar, kaynakları ve SketchUp C SDK'sındaki karşılıkları için **[docs/HEALTH.md](docs/HEALTH.md)** belgesine bakın.

### Kullanılmayan verileri temizleme (Python ve TypeScript)

Python (`openskp.purge`, `openskp purge`) ve TypeScript (`purge`, `purgeFile`, `npx openskp purge`; tarayıcı ve Node.js), SketchUp 2021+ (VFF) `.skp` dosyasının daha küçük bir kopyasını yazar. Kopyada kullanılmayan bileşen/grup tanımları (yalnızca başka kullanılmayan tanımların içine yerleştirilmiş olanlar dahil), kullanılmayan boya malzemeleri ve gömülü görselleri, kullanılmayan etiketler (katmanlar), boş etiket klasörleri, kullanılmayan stiller ve arşiv klasörleri ile yalnızca kaldırılan tanımların kullandığı küçük resimler bulunmaz. `model.dat` tanım tanım akıtılır; böylece 4 GiB'den büyük dosyalar sınırlı bellekle temizlenebilir. Korunan her kayıt olduğu gibi kopyalanır ve girdi dosyası hiçbir zaman değiştirilmez:

```bash
openskp purge my_model.skp --dry-run
openskp purge my_model.skp my_model_purged.skp
openskp purge my_model.skp my_model_purged.skp --json
```

Python'da `openskp.purge_check("my_model.skp")`, bunun değip değmeyeceğini önceden söyler: yalnızca kullanılmayan tanımları ve bunların model verisindeki payını bildirir. Bu, deneme çalıştırmasından (`--dry-run`) daha hızlıdır.

Nelerin kaldırılıp nelerin korunduğu (seçili malzemenin `30D6` kaydı, etkin etiketin sıfırlanması, sahnelerin etiket/klasör/stil bilgilerinin ve paylaşılan varlıkların korunması dahil), Python API alanları ve güncel sınırlamalar için **[docs/PURGE.md](docs/PURGE.md)** belgesine bakın.

### Hasarlı dosyaları onarma (Python ve TypeScript)

Python (`openskp.repair`, `openskp repair`) ve TypeScript (`repair`, `repairFile`, `npx openskp repair`; tarayıcı ve Node.js), hasarlı bir SketchUp 2021+ (VFF) `.skp` dosyasının onarılmış bir kopyasını, girdiyi değiştirmeden yazar. Eksik veya kesik ZIP arşiv dizinini sağlam yerel girdilerden yeniden kurar; `model.dat` içindeki yanlış `F401` / `F901` / `7017` / `7117` kapsayıcı boyutlarını, isteğe bağlı `0063` üst 32 bit boyut değerlerini ve VFF başlığındaki bütünlük değerini yeniden hesaplar. Güvenle onarılamayan hasarı tahmin etmek yerine açıkça bildirir:

```bash
openskp repair broken.skp --dry-run
openskp repair broken.skp fixed.skp
openskp repair broken.skp fixed.skp --json
```

Desteklenen onarımlar, onarılamayan hasarın bildirilmesi ve güvenlik güvenceleri için **[docs/REPAIR.md](docs/REPAIR.md)** belgesine bakın.

### Dosya karşılaştırma ve metraj (Python)

`openskp diff`, iki model arasında nelerin değiştiğini listeler. Tanımları, yerleştirmeleri, malzemeleri ve etiketleri iç kimliklerine göre değil içeriklerine göre eşleştirir; böylece aynı modelin iki kaydı, başka bir SketchUp sürümünde yeniden kaydedilmiş olsa bile temiz biçimde karşılaştırılır. `openskp quantities`; dünya koordinatlarındaki yüzey alanlarını (SketchUp'ın kendi değerleriyle eşleşir), kapalı katıların hacimlerini, örnek sayılarını ve kenar uzunluklarını etiket, bileşen veya malzeme bazında CSV ya da JSON olarak verir. Katı sayamadığı her yerleştirmeyi nedeniyle birlikte listeler.

```bash
openskp diff before.skp after.skp
openskp quantities model.skp --by tag --output quantities.csv
openskp quantities model.skp --by material --json
```

Bkz. **[docs/DIFF.md](docs/DIFF.md)** ve **[docs/QUANTITIES.md](docs/QUANTITIES.md)**.

---

## 📖 Belgeler

### 🌐 [iamahsanmehmood.github.io/openskp/docs/](https://iamahsanmehmood.github.io/openskp/docs/)

Gezilebilir bir belge sitesi: her dil için kurulum ve hızlı başlangıç, veri modeli, bellek ve başarım değerleri, gözlemlenebilirlik, hata yönetimi ve altı dil arasındaki bilinen farklar tek bir yerde. [Web görüntüleyiciyle](https://iamahsanmehmood.github.io/openskp/) birlikte [`examples/web-viewer/docs/`](examples/web-viewer/docs/) klasöründen yayımlanır.

Her konunun tam kaynağı burada düz Markdown olarak da bulunur (belgeler İngilizcedir):

| Belge | Açıklama |
|:---------|:------------|
| [Geliştirici Kılavuzu](docs/DEVELOPER_GUIDE.md) | **Buradan başlayın.** Tüm dilleri kapsayan ayrıntılı ve doğrulanmış kılavuz: API, bellek/başarım, eski biçim, hata yönetimi ve altı dil arasındaki bilinen farklar |
| [Diller arası denklik](docs/LANGUAGE_PARITY.md) | Bugün hangi özelliklerin her dilde, hangilerinin yalnızca Python'da olduğu; aktarımlar tamamlandıkça güncellenir |
| [Yol haritası](ROADMAP.md) | Sırada ne var, bilinen sorunlar neler ve katkıda bulunmak isterseniz nereden başlamalı |
| [Yapay zekâyla üretilen modeller](docs/AI_MODELING.md) | OpenSKP'nin yazıcısının yapay zekâ destekli kodlama araçlarıyla neden iyi çalıştığı, gerçek örnekler ve katkıda bulunacaklar için açık konular |
| [Gözlemlenebilirlik kılavuzu](docs/OBSERVABILITY.md) | İlerleme bildirimi ve yapılandırılmış hatalar, ayrıntılı |
| [Dosya kökeni](docs/PROVENANCE.md) | `.skp` dosyasındaki köken izlerini inceleyin ve bunları içermeyen bir kopya yazın (`provenance_report`, `scrub`, `openskp info --provenance`, `openskp scrub`) |
| [Veri kümesi oluşturucu](docs/DATASET.md) | `.skp` klasörlerini makine öğrenmesi iş akışları için her seferinde aynı sonucu veren JSONL'ye, NumPy `.npz` dizilerine ve isteğe bağlı Parquet'e dönüştürün (`openskp.dataset.build`, `openskp dataset build`) |
| [Model sağlığı](docs/HEALTH.md) | Tanım bazında ve model genelinde katılar, açık/başıboş/manifold olmayan kenarlar, kullanılmayan tanımlar, yinelenen/kullanılmayan malzemeler, kullanılmayan etiketler, boyut dökümü ve temizleme tahmini, kapsayıcı/TLV hasar denetimleri, bozuk başvurular ve sonuç (`health_report`, `openskp info --health`) |
| [Kullanılmayan verileri temizleme](docs/PURGE.md) | 2021+ `.skp` dosyalarından kullanılmayan tanımları, malzemeleri, etiketleri, boş etiket klasörlerini, stilleri ve küçük resimleri modeli yeniden oluşturmadan, akışla kaldırma (`purge`, `PurgeResult`, `openskp purge`) |
| [Hasarlı dosyaları onarma](docs/REPAIR.md) | Hasarlı 2021+ `.skp` dosyalarında, girdiyi değiştirmeden kesik ZIP arşiv dizinlerini yeniden kurma; `model.dat` kapsayıcı boyutlarını, `0063` üst değerlerini ve VFF başlığındaki bütünlük değerini yeniden hesaplama (`repair`, `RepairResult`, `openskp repair`) |
| [Anlamsal karşılaştırma](docs/DIFF.md) | İki `.skp` dosyası arasında, iç kimliklere göre değil içeriğe göre eşleştirilerek bulunan değişiklikler (`diff`, `DiffReport`, `openskp diff`) |
| [Metraj](docs/QUANTITIES.md) | Etiket, bileşen veya malzeme bazında yüzey alanları, katı hacimleri, örnek sayıları ve kenar uzunlukları; CSV veya JSON olarak (`quantities`, `QuantitiesReport`, `openskp quantities`) |
| [OpenUSD dışa aktarımı](docs/USD.md) | `pxr` olmadan, ortak bileşen prototipleriyle `.usda` dosyaları yazma (`openskp.export.usd`, `openskp convert model.skp out.usda`) |
| [Yüzey çizgeleri ve nokta bulutları](docs/FACE_GRAPH_AND_POINT_CLOUDS.md) | Makine öğrenmesi için yüzey komşuluk çizgeleri ve sabit başlangıç değerli, etiketli nokta bulutları (`build_face_graph`, `sample_point_cloud`) |
| [Üretilen modelleri değerlendirme](docs/EVALUATION.md) | Üretilen bir modeli tek başına veya bir referansla karşılaştırarak denetleme (`evaluate_model`, `openskp evaluate`) |
| [İkili biçim belirtimi](docs/BINARY_FORMAT.md) | Tersine mühendislikle çıkarılmış VFF / TLV biçiminin belgeleri |
| [Mimari](docs/ARCHITECTURE.md) | Kütüphane tasarımı, bellek modeli ve modül yapısı |
| [API tasarımı](docs/API_DESIGN.md) | Platformlar arası API için hızlı başvuru |
| [Araştırma yöntemi](research/METHODOLOGY.md) | Biçimin tersine mühendisliğini nasıl yaptığımız |
| [Değişiklik günlüğü](CHANGELOG.md) | Sürüm geçmişi ve sürüm notları |
| [Katkıda bulunma](CONTRIBUTING.md) | OpenSKP'ye nasıl katkıda bulunulur |

---

## 🤝 Katkıda bulunma

Herkesin katkısına açığız! Bir hatayı düzeltmek, özellik eklemek, belgeleri iyileştirmek veya yeni bir platform uygulamak: her katkı değerlidir.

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

Pull request göndermeden önce lütfen [Katkı Kılavuzu](CONTRIBUTING.md) ile [Davranış Kuralları](CODE_OF_CONDUCT.md) belgelerini okuyun.

---

## 📄 Lisans

OpenSKP, [MIT Lisansı](LICENSE) ile yayımlanır. Bu yazılımı ticari olan ve olmayan projelerde özgürce kullanabilir, değiştirebilir ve dağıtabilirsiniz.

---

## 🙏 Emeği geçenler ve teşekkürler

**[Ahsan Mehmood](https://github.com/iamahsanmehmood) tarafından geliştirildi ve sürdürülüyor**

Kod, belge ve örneklerle 40'tan fazla kişi katkıda bulundu. OpenSKP'nin büyük bölümlerini şu katkıcılar geliştirdi:

| Katkıcı | Ne geliştirdi |
|:------------|:----------------|
| [Noor Ali Qureshi](https://github.com/nooraliqureshi) | SketchUp 2025 bileşen grupları, eski sürüm düzeltmeleri ve malzeme görselleştirmesi; ilk Fragments dışa aktarıcısı; C++ WebAssembly derlemesi ve akışlı ayrıştırıcı; [Unreal Engine eklentisi](https://github.com/iamahsanmehmood/unreal-openskp) |
| [Marco Sumari](https://github.com/tuxiasumari) | Klasik (2021 öncesi) dosyalar için ilk okuyucu; dokular, renklendirilmiş malzemeler, örnek ve arka yüz malzemeleri ve yüzey başına UV eşlemesi; görsel varlıkları, stiller ve kenar bayrakları; sahneler ve ölçüler |
| [Thomas Loockx](https://github.com/thomasloockx) | CMake derlemesi, platformlar arası CI'ı ve testleriyle C++17 paketi; klasik dosyaların stilleri, sahneleri, metin etiketleri ve birimleri |
| [Francis Rebouças](https://github.com/francisreboucas) | Rust paketi: okuma, yazma, düzenleme, kod üretme, dönüştürücüler ve tarayıcıdaki görüntüleyici |
| [modraup](https://github.com/modraup) | C++'ta ayrıntı kaybetmeden okuma ve yazma: öznitelik türleri, varlık kimlikleri, yardımcı geometri, ölçüler, yaylar ve ölçekleme tutamaçları; 4 GiB'den büyük kapsayıcılı dosyalar |
| [Thomaz Yuji Baba](https://github.com/thomazyujibaba) | TypeScript: SketchUp 2020 dosyaları, örnek (instance) kullanan sahneler ve GLB, gömülü dokular, küçük resimler ve bellek ile dosya boyutunda büyük kazançlar |
| [Đặng Văn Trường](https://github.com/vantruong-dang) | Rust: SketchUp 2021+ dosyaları için yazıcının temeli |
| [Jason Kraus](https://github.com/zbyte64) | Python: dokular, eğriler, öznitelikler, açıklamalar ve sahnelerle SketchUp 2021+ dosyaları için yazıcı |
| [OneDev-004](https://github.com/OneDev-004) | TypeScript: çok büyük dosyaları tanım tanım okuma |
| [ultracat](https://github.com/ultracat) | Python ve Rust'ta etkin kesit düzlemleri; her sahnenin neleri kaydettiği; Rust'ta katman kimlikleri |
| [Ni-zav](https://github.com/Ni-zav) | PLY, OBJ ve MTL dışa aktarımlarında malzeme renkleri ve adları; TypeScript, .NET ve Dart'ta yardımcı çizgiler ve noktalar |
| [Richard Song](https://github.com/richard-epsilla) | Python: COLLADA ve Google Earth KMZ dışa aktarımları ve yüzeyin her iki tarafında dokular |

Şu kişilere de teşekkürler:

- **Özellikler ve düzeltmeler:** [gsuiaoll](https://github.com/gsuiaoll) (serbest kenarlar, gerçek yaylar ve IFC4 uygunluğu), [telcopro](https://github.com/telcopro) (klasik dosyalarda sahneler), [sunwards-art](https://github.com/sunwards-art) (C++ yazıcısında kameralar ve sahneler), [moominot](https://github.com/moominot) (tanımların ve modellerin öznitelik sözlükleri), [Sebastián Papanicolau](https://github.com/sebipap) (TypeScript'te yumuşatılmış normaller ve katman renkleri) ve [Akshat Bhaskar](https://github.com/aksbhaskar) (yazıcı ve renk düzeltmeleri).
- **Komut satırı, örnekler ve çeviriler:** [Muhammad Isyan Maulana](https://github.com/isyanpcr) (Python komut satırı), [Andre Devay](https://github.com/andretorresdg) (`npx openskp`, Portekizce README ve örnekler), [John Sides](https://github.com/jseiden12) ve [Ray W.](https://github.com/rayw-lab) (örnekler), [浅沼 琉音](https://github.com/Ryuto-dev) (Japonca README) ve [Carlos Diosdado](https://github.com/Cdddo) (İspanyolca README).
- **Logo:** [Aaqib Saleem](https://github.com/aaqibsaleem).
- **Diğer herkes** [katkıda bulunanlar sayfasında](https://github.com/iamahsanmehmood/openskp/graphs/contributors); ayrıca test dosyası, hata bildirimi ve fikir gönderen herkese teşekkürler.
- İkili biçim çözümleme kalıpları için [Kaitai Struct](https://kaitai.io/) ve [glTF](https://www.khronos.org/gltf/) belirtimi için Khronos Group.

---

<div align="center">

**⭐ OpenSKP işinize yarıyorsa [GitHub](https://github.com/iamahsanmehmood/openskp)'da yıldız vermeyi düşünün!**

[Ahsan Mehmood](https://github.com/iamahsanmehmood) tarafından ❤️ ile yapıldı

</div>
