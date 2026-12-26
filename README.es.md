> Traducción al español de [README.md](README.md), mantenida en sincronía con el README en inglés. Si hay alguna diferencia, el [README en inglés](README.md) es la versión de referencia.

<div align="center">

[English](README.md) · [Português (Brasil)](README.pt-BR.md) · [日本語](README.ja.md) · **Español** · [Türkçe](README.tr.md)

<img src="assets/logo.png" width="150" alt="Logotipo de OpenSKP"/>

# OpenSKP

**Lee, escribe y convierte archivos `.skp` de SketchUp. Sin SketchUp, sin SDK y sin clave de licencia.**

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

### [Pruébalo en el navegador](https://iamahsanmehmood.github.io/openskp/) · [Documentación](https://iamahsanmehmood.github.io/openskp/docs/) · [openskp.com](https://openskp.com) · [Discusiones](https://github.com/iamahsanmehmood/openskp/discussions)

<img src="assets/demo.gif" width="760" alt="Una casa: OpenSKP lee el archivo .skp, lo convierte a GLB, IFC, DXF y otros formatos, y lo vuelve a escribir desde código"/>

<sub>Una casa leída, convertida y escrita de nuevo desde código por OpenSKP, sin SketchUp. Las imágenes 3D se renderizaron en Blender. Un modelo más pequeño para probar: [modern_house.skp](examples/web-viewer/samples/modern_house.skp), escrito con [un script de Python](examples/web-viewer/samples/make_modern_house.py).</sub>

</div>

**Mira OpenSKP en 90 segundos (en inglés):**

https://github.com/user-attachments/assets/0f240ab2-31e0-4981-aa88-7525aa6175a6

<sub>Música: "Cipher", de Kevin MacLeod (incompetech.com), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).</sub>

**De 25 planos escaneados a una casa completa:**

<div align="center">
<a href="https://openskp.com/blog/robie-house-from-25-drawings.html"><img src="docs/assets/ai-modeling/robie-drawings-to-model.gif" width="760" alt="Un agente de IA ordena 25 planos escaneados, los lee, construye la Robie House versión a versión y superpone el modelo a la planta"/></a>
</div>

Un agente de IA leyó los planos de 1963 de la Robie House, de Frank Lloyd Wright, con [SAIE](https://github.com/iamahsanmehmood/saie), nuestra herramienta para agentes de IA, y OpenSKP escribió el archivo `.skp`. SketchUp estuvo cerrado todo el tiempo: el agente también generó sus propias imágenes del modelo y lo comprobó. El 95 % de las aristas de la planta principal queda a 50 mm o menos de una línea dibujada. **[Mira la película (en inglés)](https://openskp.com/blog/robie-house-from-25-drawings.html)** · **[Gira la casa en 3D](https://openskp.com/viewer/?model=robie)** · **[Cómo se midió (en inglés)](https://github.com/iamahsanmehmood/saie/blob/main/examples/robie-house/README.md)**

<sub>Planos: Historic American Buildings Survey, Library of Congress.</sub>

**Empieza con una línea:**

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

Lo mismo en [TypeScript](#-typescript--javascript), [.NET](#-net--c), [Dart](#-dart--flutter), [C++](#%EF%B8%8F-c17--cmake) y [Rust](#-rust).

<div align="center">

**⭐ Si OpenSKP te sirve, [dale una estrella](https://github.com/iamahsanmehmood/openskp). Así otras personas lo encuentran.**

**¿Quieres ayudar?** Empieza por un [buen primer issue](https://github.com/iamahsanmehmood/openskp/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) o pregunta en [Discusiones](https://github.com/iamahsanmehmood/openskp/discussions).

[Inicio rápido](#-inicio-rápido) · [Funciones](#-funciones) · [Complementos](#-complementos-para-blender-freecad-y-unreal) · [Hecho con IA](#-hecho-con-ia-también) · [SAIE para agentes de IA](https://openskp.com/saie/) · [Destacado](#-destacado) · [En producción](#-en-producción) · [Hecho con OpenSKP](#-hecho-con-openskp) · [Documentación](#-documentación) · [Cómo contribuir](#-cómo-contribuir)

</div>

---

## 🌟 Qué es OpenSKP

OpenSKP es un conjunto de herramientas de código abierto para archivos de SketchUp (`.skp`), construido por completo mediante ingeniería inversa. Cada lenguaje tiene su propia implementación nativa, no un binding sobre un núcleo compartido.

- **Lee** archivos de SketchUp 2021+ y los clásicos, del SketchUp 3 al 2020 ([excepciones conocidas](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)): geometría, materiales y texturas, componentes, etiquetas, escenas, cotas y atributos.
- **Escribe** modelos reales y editables desde cero, o amplía un archivo existente con `open_existing()`: `create()` y `open_existing()` guardan archivos en el formato clásico de SketchUp 2017 en todos los lenguajes, y Python, TypeScript, .NET y Rust también escriben archivos de SketchUp 2021+ (`create_vff()`, `createVff()`, `SkpCreate.NewVffFile()`); `createVff()` de Dart tiene lo esencial. Ningún escritor necesita un archivo hecho por SketchUp: el documento vacío se construye en código. Consulta [Capacidades de escritura](docs/DEVELOPER_GUIDE.md#write-capabilities) y [cómo se comprueba cada escritor](docs/LANGUAGE_PARITY.md#writer-validation).
- **Convierte** a GLB, OBJ, STL, PLY, DXF, IFC4, COLLADA (`.dae`), KMZ de Google Earth y JSON sin un SDK de CAD o BIM; también hacia y desde Fragments (`.frag`). Consulta [Capacidades de exportación](docs/DEVELOPER_GUIDE.md#export-capabilities).
- **Limpia y revisa** archivos: quita componentes, materiales y etiquetas sin uso con `purge`, repara archivos 2021+ dañados con `repair` (Python y TypeScript); reporta la salud de un modelo, compara dos archivos y realiza cuantificaciones (Python). Consulta [Purge](docs/PURGE.md), [Reparación](docs/REPAIR.md), [Salud](docs/HEALTH.md), [Diff](docs/DIFF.md) y [Cuantificación](docs/QUANTITIES.md).
- **Genera código** que reconstruye un modelo, por ejemplo como punto de partida para un agente de programación con IA o para comparar dos modelos como texto. Consulta [Generar código a partir de un archivo](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file).

Los seis son paquetes publicados. No todas las funciones están en todos los lenguajes: mira la [tabla de funciones](#-soporte-de-funciones-por-lenguaje).

> [!IMPORTANT]
> Este proyecto se construyó mediante ingeniería inversa de un formato binario propietario. No está afiliado a Trimble Inc. ni a SketchUp, y tampoco cuenta con su respaldo.

### Para quién es

- **Desarrolladores de software 3D, CAD y BIM** que quieren que su aplicación abra o guarde archivos `.skp` en Windows, macOS, Linux o en el navegador, sin el SDK de SketchUp. Mira [quién ya lo hace](#-en-producción).
- **Desarrolladores web** que quieren un modelo de SketchUp en una página: conviértelo a GLB en un servidor, o léelo en el navegador como hace el [visor web](https://iamahsanmehmood.github.io/openskp/).
- **Equipos de BIM y de construcción** que necesitan modelos de SketchUp como IFC4, DXF o Fragments en un flujo, en un servidor o en CI.
- **Usuarios de Blender, FreeCAD y Unreal** que solo quieren abrir un `.skp`: instala un [complemento](#-complementos-para-blender-freecad-y-unreal), sin escribir código.
- **Quienes trabajan con datos de modelos**: arma [conjuntos de datos para aprendizaje automático](docs/DATASET.md) a partir de carpetas de modelos, o [revisa y limpia](docs/PROVENANCE.md) lo que un archivo dice de por dónde ha pasado antes de compartirlo.
- **Agentes de programación con IA**, que pueden construir modelos reales de SketchUp [solo con la API de escritura](#-hecho-con-ia-también).

### Novedades de la 1.11.0

- **Aristas sueltas en su sitio**: en las escenas con instancias, las aristas sueltas de una pieza dibujada a más de 100 m de su propio origen vuelven a coincidir con sus caras, en los seis lenguajes.
- **Escenas en archivos clásicos**: ahora todos los lenguajes pueden escribirlas (`add_scene` / `addScene` / `AddScene`: una cámara y las etiquetas que oculta).
- **Dart escribe archivos de SketchUp 2021+** (`createVff()`): por ahora caras, materiales de color sólido, etiquetas, componentes y grupos.
- **GLB para trazadores de rayos** (Python): `openskp convert model.skp out.glb --single-surface` escribe cada cara una sola vez, visible por ambos lados, para motores como Blender Cycles.
- **Rust está en crates.io**: `cargo add openskp`. `layer_by_id()` es nuevo ahí: encuentra la capa a partir del identificador de una cara o arista.

Todo, con las notas de actualización: [CHANGELOG.md](CHANGELOG.md#1110--2026-12-16--all-5-languages) · [notas de la versión](https://openskp.com/release-notes.html#v1-11-0).

---

## ✨ Funciones

| Función | Estado | Descripción |
|:--------|:------:|:------------|
| **Leer SKP 2021+ (VFF)** | ✅ | Soporte completo del contenedor binario VFF moderno |
| **Leer SKP clásico 3–2020 (MFC)** | ✅ | Contenedor MFC clásico `CArchive`, con la misma forma de salida que VFF. SketchUp 3–2020 están soportados, con un hueco conocido en un archivo real de SketchUp 5. Consulta [docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support) |
| **Extracción de geometría 3D** | ✅ | Vértices, aristas, caras, normales y coordenadas UV |
| **Jerarquía de componentes** | ✅ | Definiciones de componentes anidadas y transformaciones de instancias |
| **Horneado de escena / triangulación** | ✅ | Horneado de escena opcional: el grafo completo de la escena colocada, resuelto a espacio de mundo, triangulado y listo para GLB, en los seis lenguajes |
| **Capas / etiquetas** | ✅ | Definiciones de capas con colores y visibilidad (estado `hidden`), expuestas por completo en los seis lenguajes |
| **Materiales y texturas** | ✅ | Propiedades de materiales, colores, transparencia, materiales coloreados e imágenes de textura incrustadas |
| **Estilos** | ✅ | `styles[].front_color`/`back_color` (2021+), los colores de cara del modelo `face_front_color`/`face_back_color` ([#533](https://github.com/iamahsanmehmood/openskp/issues/533)) y `color_by_tag` ([#697](https://github.com/iamahsanmehmood/openskp/issues/697)) de SketchUp 4 a 2025; las escenas muestran las caras sin pintar con esos colores |
| **Componentes dinámicos** | ✅ | Diccionarios de atributos en instancias, caras, definiciones y el modelo (fórmulas y opciones de los Componentes dinámicos), con todos los tipos de valor, en archivos 2021+ y anteriores a 2021. Consulta [la tabla](docs/LANGUAGE_PARITY.md#2-feature-matrix) |
| **Observabilidad** | ✅ | Informe de progreso opcional y errores de lectura estructurados que indican el lugar. Consulta [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) |
| **Convertir a GLB / OBJ / STL / PLY / DXF 3D / COLLADA / KMZ / IFC4 / JSON** | ✅ | Conversión nativa, hecha desde cero, a glTF (GLB), Wavefront OBJ, STL, PLY, DXF 3D (malla poliface de AutoCAD), COLLADA (`.dae`), KMZ de Google Earth, IFC4 (BIM) y metadatos JSON. Disponible en los seis lenguajes, sin un SDK de CAD o BIM de terceros; OpenUSD (`.usda`) en Python. Consulta [Capacidades de exportación](docs/DEVELOPER_GUIDE.md#export-capabilities) |
| **Convertir a Fragments (.frag)** | ✅ | Exportación directa de SketchUp a [ThatOpen Fragments](https://github.com/ThatOpen/engine_fragment) para visores BIM en la web, sin pasar por IFC. Publicado en Python (`openskp[fragments]`), TypeScript, .NET (`OpenSkp.Fragments`), C++ y Rust; en `main` (no publicado en pub.dev) en Dart (`openskp_fragments`). Consulta [docs/LANGUAGE_PARITY.md § Fragments](docs/LANGUAGE_PARITY.md#fragments-frag-support) y [Exportación a Fragments](docs/DEVELOPER_GUIDE.md#fragments-export) |
| **Leer de vuelta un archivo Fragments (.frag)** | ✅ | Lee la geometría `SHELL` de un `.frag` y la convierte en un `InstancedScene` (las muestras `CIRCLE_EXTRUSION` se omiten con una advertencia). Python está comprobado con un archivo real del `IfcImporter` de ThatOpen y también con la salida de OpenSKP; TypeScript, .NET, Dart (en `main`, no publicado), C++ y Rust están comprobados con idas y vueltas de OpenSKP. Consulta [docs/LANGUAGE_PARITY.md § Fragments](docs/LANGUAGE_PARITY.md#fragments-frag-support) y [Leer de vuelta un archivo .frag](docs/DEVELOPER_GUIDE.md#reading-a-frag-file-back) |
| **Escribir archivos `.skp` nativos** | ✅ | Construye archivos `.skp` nuevos desde cero: geometría (curvas circulares y arcos de verdad, polilíneas libres, caras con agujeros recortados y triangulación automática de caras no planas), materiales sólidos y con textura, capas, definiciones de componentes y grupos anidados, rotación y visibilidad de instancias, y diccionarios de atributos propios. Sin SDK en tiempo de ejecución. Python y C++ se comprueban contra la biblioteca de C de SketchUp, y el CI comprueba que los seis lenguajes escriben los mismos bytes (salvo identificadores aleatorios y fechas). Consulta [Validación del escritor](docs/LANGUAGE_PARITY.md#writer-validation) y [Capacidades de escritura](docs/DEVELOPER_GUIDE.md#write-capabilities) |
| **Editar archivos `.skp` existentes** | ✅ | Carga un archivo existente en formato clásico y lo amplía: reutiliza sus materiales, capas y definiciones de componentes, agrega geometría o instancias nuevas y guarda un archivo nuevo. En los seis lenguajes. Consulta [Editar un archivo existente](docs/DEVELOPER_GUIDE.md#editing-an-existing-file) |
| **Generar código de reconstrucción a partir de un archivo** | ✅ | Convierte un `.skp` ya leído en una transcripción de código fuente legible y que se puede volver a ejecutar, que llama a la API de escritura del mismo lenguaje para reconstruirlo: materiales, texturas, capas, definiciones anidadas, agujeros, pintura y nombres a nivel de instancia. En los seis lenguajes. Consulta [Generar código a partir de un archivo](docs/DEVELOPER_GUIDE.md#generating-code-from-a-file) |
| **Listo para agentes de programación con IA** | ✅ | Una API de escritura genérica y bien documentada (sin necesidad de ayudas específicas por objeto) que los agentes de programación con IA pueden combinar con libertad. Comprobado con cinco modelos generados por dos agentes. Cada modelo se construyó a partir de un prompt en lenguaje natural o de una foto de referencia, sin una biblioteca de primitivas. Consulta [Modelos generados por IA](docs/AI_MODELING.md) |
| **Lectura en streaming / poca memoria** | ✅ | Los seis lenguajes recorren un archivo 2021+ una definición de componente a la vez: el recorrido necesita memoria para la definición más grande, no para todo el archivo (el `SkpModel` terminado de TypeScript aún puede llegar al límite de heap de V8 en archivos de unos 300 MB). Consulta [Arquitectura de memoria](docs/ARCHITECTURE.md#memory-architecture) y [Rendimiento](docs/DEVELOPER_GUIDE.md#performance) |
| **Sin SDK de SketchUp** | ✅ | No hace falta instalar SketchUp ni tener una licencia. TypeScript, .NET, Dart y Rust no usan dependencias nativas; C++ compila en privado las cabeceras de `miniz`, `TinyGLTF` y `FlatBuffers` mediante CMake; Python requiere `numpy`, `shapely`, `mapbox_earcut` (wheels nativos ya compilados), `trimesh` y `defusedxml` |
| **Multiplataforma** | ✅ | Funciona en Linux, macOS y Windows |

---

## 📺 Destacado

OpenSKP y sus complementos para Blender y FreeCAD han salido en [Blender 3D Architect](https://www.youtube.com/@blender3darchitect), un canal de YouTube sobre Blender para arquitectura:

<table>
<tr>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=q-Gjsa4tuPU"><img src="https://img.youtube.com/vi/q-Gjsa4tuPU/mqdefault.jpg" alt="Blender and FreeCAD Can Now Read and Write SketchUp Files (video)" width="100%"></a><br>
<b>Blender and FreeCAD Can Now Read and Write SketchUp Files</b><br>
<sub>Blender 3D Architect · octubre de 2026</sub>
</td>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=M43s__dC3FM"><img src="https://img.youtube.com/vi/M43s__dC3FM/mqdefault.jpg" alt="Blender 5.3 Just Made Importing SketchUp Files Easier Than Ever (video)" width="100%"></a><br>
<b>Blender 5.3 Just Made Importing SketchUp Files Easier Than Ever</b><br>
<sub>Blender 3D Architect · noviembre de 2026</sub>
</td>
</tr>
</table>

También se menciona en:

- **Blender 3D Architect:** [BIMCraft Just Broke Revit's File Lock-In](https://www.youtube.com/watch?v=0uX-DMzZo10), que compara BIMCraft con «el mismo tipo de avance que OpenSKP trajo al mundo de SketchUp»
- **Hacker News:** el hilo de portada sobre [KetchUp, una alternativa de código abierto a SketchUp](https://news.ycombinator.com/item?id=50418176), donde alguien comenta que lee archivos de SketchUp con OpenSKP
- **Digital Production:** [IngeTrazo: A Home for the Render Farm](https://digitalproduction.com/2026/10/08/ingetrazo-open-source-architectural-modelling/), sobre la importación de `.skp` de IngeTrazo mediante OpenSKP

---

## 🏭 En producción

OpenSKP es el motor de lectura de SketchUp detrás de aplicaciones reales que ya están en uso:

| Proyecto | Descripción | Cómo usa OpenSKP |
|:--------|:-------------|:---------------------|
| <img width="82" height="69" alt="imagen" src="https://frame-smart.com/assets/img/logo.png" /> [FrameSmart](https://frame-smart.com/) | Plataforma de colaboración 3D para ver, compartir y colaborar en modelos 3D junto con sus metadatos (IFC, SketchUp y más), alojada en Linux. | Alimenta todo el flujo de importación de SketchUp de FrameSmart, de punta a punta. |
|<img width="82" height="69" alt="imagen" src="https://ingetrazo.com/images/logo.png" /> [IngeTrazo](https://ingetrazo.com/) | Modelador 3D gratuito, pensado primero para Linux, para ingeniería civil y arquitectura: una alternativa a SketchUp con un puente de BIM a IFC. | Sustituyó la dependencia de Wine y de una DLL propietaria de SketchUp como backend nativo de importación de `.skp`. |
| <picture><source media="(prefers-color-scheme: dark)" srcset="assets/users/rayscaper-dark.svg" /><img width="120" alt="Rayscaper" src="assets/users/rayscaper-light.svg" /></picture> [Rayscaper](https://rayscaper.com/) | Complemento de render fotorrealista para SketchUp que se actualiza en vivo mientras modelas. | Lee modelos `.skp` mediante OpenSKP. |
| <picture><source media="(prefers-color-scheme: dark)" srcset="assets/users/modlumi-dark.svg" /><img width="120" alt="Modlumi" src="assets/users/modlumi-light.svg" /></picture> [Modlumi](https://modlumi.com/) | Aplicación práctica de modelado 3D para diseñadores independientes y artesanos, en Windows y en el navegador. | Abre e importa modelos `.skp` existentes mediante OpenSKP. |
| [Sawhorse](https://sawhorse3d.com/) | Modelador gratuito, local primero, de empujar/tirar al estilo de SketchUp, para carpinteros y makers, en el navegador y en el escritorio. | Abre archivos `.skp` mediante el paquete npm `openskp`. |
| <img width="56" height="56" alt="DrawPull" src="assets/users/drawpull.svg" /> [DrawPull](https://drawpull3d.com/) | Modelador 3D de empujar/tirar, rápido y multiplataforma, para arquitectura y diseño en escritorio y tabletas. | Importa y exporta modelos `.skp` de forma nativa con la biblioteca de C++ de OpenSKP. |

¿Usas OpenSKP en tu propio proyecto? [Abre una issue](https://github.com/iamahsanmehmood/openskp/issues) o un PR para agregarlo aquí.

---

## 🌍 Hecho con OpenSKP

Además de las aplicaciones de producción de arriba, otras personas han integrado OpenSKP en su propio software. Estos son los proyectos públicos que encontramos en GitHub en diciembre de 2026; cada uno menciona OpenSKP en su código, avisos o documentación.

### Aplicaciones que abren o guardan `.skp` con OpenSKP

| Proyecto | Qué es | Cómo usa OpenSKP |
|:--------|:-----------|:--------------------|
| [Rodeo](https://rodeo.build) | Dibujo y modelado 3D gratuitos y de código abierto en el navegador | Abre archivos `.skp` y guarda el modelo 3D como `.skp` con el paquete npm (lector y escritor) |
| [Hestia BIM](https://www.hestiabim.com) | BIM en el navegador para arquitectura residencial | Importa mobiliario de SketchUp con el paquete npm |
| [Serpentine3D](https://github.com/chisomobanzi/Serpentine3D) | Modelador de superficies NURBS de código abierto sobre OpenCASCADE | Importa `.skp` en Linux, Windows y Mac con el paquete de Python |
| [ToonStudio](https://www.toonstudio.cloud/) | Plataforma para crear webtoons y novelas web | Importa modelos de SketchUp como fondos 3D con el paquete npm |
| [DeepDraw](https://github.com/lihang185/deepdraw) | Alternativa ligera a SketchUp, hecha en China ([archieast.com](http://www.archieast.com)) | Su importación de `.skp` es la biblioteca de C++ de OpenSKP, integrada mediante pybind11 |
| [PushForm](https://github.com/PushForm/pushform-app) | Modelador 2D/3D de empujar/tirar para carpinteros, arquitectos y paisajistas | Depende del paquete npm para los archivos `.skp` |
| [ModraUp](https://www.modraup.com/) | Modelador 3D gratuito al estilo de SketchUp, con soporte de plugins | Abre y guarda archivos `.skp` mediante OpenSKP |
| [BenchUp](https://benchup.io/) | Diseño 3D gratuito de carpintería y muebles en Rust, para escritorio y web | Importa `.skp` con una copia incluida de la biblioteca de C++ |
| [Ketchup](https://github.com/pietrobb/Ketchup) | Modelador paramétrico 2D/3D de código abierto en Rust sobre Open CASCADE | Lee `.skp` con una copia incluida del paquete de Rust |
| [SketchyUp](https://github.com/zygote55/sketchyup) | Modelador 3D nativo para Linux (C++20, Qt 6) | Incluye una copia fijada de OpenSKP para importar `.skp` |
| [Workbench3D](https://github.com/drakeg/workbench3d) | Modelador 3D | Depende del paquete npm |
| [ARCA](https://github.com/enygma-id/arca) | Conversor de BIM a GIS (GeoJSON, GLB, CityJSON, CityGML) | Convierte modelos de SketchUp mediante un adaptador de OpenSKP |
| [acoustic-spaces](https://github.com/naelolaiz/acoustic-spaces) | Investigación de simulación de acústica de recintos | Lee los modelos de recintos en SketchUp de un conjunto de datos de acústica |
| [sketchup-to-pdf-converter](https://helggaa.github.io/sketchup-to-pdf-converter/) | Visor de `.skp` y exportador de PDF en el navegador | Hecho con React, Three.js y OpenSKP |

### Lectores portados desde OpenSKP o contrastados con él

| Proyecto | Qué es | Relación con OpenSKP |
|:--------|:-----------|:----------------|
| [ConstructCraft](https://constructcraft.net) | Autoría BIM de código abierto en Rust | Su lector y su escritor de `.skp` son un porte de OpenSKP a Rust |
| [Curiosity XRay.3D](https://github.com/curiosity-ai/x-ray-others) | Lectura de archivos 3D para la plataforma de búsqueda de Curiosity | Su lector de SketchUp en C# sigue la disposición de registros de OpenSKP, con crédito en sus avisos de terceros |
| [TeamCraft](https://warr-ev.github.io/TeamCraft/) | PDM/PLM de código abierto en Rust | Incluye un porte de OpenSKP a Rust para las vistas previas de SketchUp |
| [Hoard](https://azazel-labs.github.io/Hoard/) | Gestor de recursos de juegos | Lee `.skp` con un porte de OpenSKP a Rust |
| [Xtrude CAD](https://xtrudecad.org) | Modelado por empujar/tirar de piezas precisas para impresión 3D, en Rust | Su lector de `.skp` deriva de la ruta de lectura de OpenSKP |
| [ModelCraft](https://getcadcraft.com/apps/modelcraft) | Modelado 3D de empujar/tirar (suite CadCraft) | Su propio lector, contrastado con el paquete npm de OpenSKP |
| [CivilKit CAD](https://civilkit.io/cad/) | Núcleo CAD B-rep en Rust y WebAssembly | Su lector de `.skp` está contrastado con la salida de OpenSKP |
| [skp2ifc](https://github.com/MTPython406/skp2ifc) | Conversor de SketchUp a IFC4 en Python | Su lector deriva de OpenSKP |

### Complementos de otras personas

| Complemento | Para | Qué hace |
|:-------|:----|:-------------|
| [SketchUp Imparator](https://github.com/gurkanerol/sketchup-imparator) | Blender | Importador nativo de `.skp` con OpenSKP incluido |
| [freecad_sketchup_plugin](https://github.com/djbarrow/freecad_sketchup_plugin) | FreeCAD | Abre modelos `.skp` con grupos, componentes, colores y etiquetas |
| [ingetrazo-skp-dc-import](https://github.com/moominot/ingetrazo-skp-dc-import) | IngeTrazo | Importa componentes dinámicos de SketchUp |

### Listado en

[awesome-reverse-engineered](https://github.com/alexgaoth/awesome-reverse-engineered) · [3d-resources](https://github.com/devanshutak25/3d-resources) · [Awesome-AECO](https://github.com/osama-ata/Awesome-AECO) · [awesome-digital-built-environment](https://github.com/Z-Arghavan/awesome-digital-built-environment) · la lista de software de [OSArch](https://osarch.org)

¿Hiciste algo con OpenSKP que no aparece aquí? [Abre una issue](https://github.com/iamahsanmehmood/openskp/issues) o un PR para agregarlo.

---

## 🧩 Complementos para Blender, FreeCAD y Unreal

Usa archivos `.skp` dentro de las herramientas que ya usas. Los tres complementos están construidos sobre este proyecto: sin SDK de Trimble y sin instalar SketchUp.

| Complemento | Última | Funciona con | Qué hace | Consíguelo |
|:-------|:------:|:-----------|:-------------|:-------|
| **[Blender](https://github.com/iamahsanmehmood/blender-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/blender-openskp?label=)](https://github.com/iamahsanmehmood/blender-openskp/releases/latest) | Blender 4.2.4 y posterior | Importación y exportación. Componentes como instancias de colección o duplicados vinculados (un componente colocado mil veces cuesta una sola malla), materiales y texturas, etiquetas como colecciones, escenas como cámaras, textos y cotas opcionales. Exporta mallas, instancias de colección y materiales. | En Blender: **Editar → Preferencias → Obtener extensiones** (en inglés: **Edit → Preferences → Get Extensions**), busca **OpenSKP** ([Blender Extensions](https://extensions.blender.org/add-ons/openskp-import-export/)), o el [zip](https://github.com/iamahsanmehmood/blender-openskp/releases/latest) |
| **[FreeCAD](https://github.com/iamahsanmehmood/freecad-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/freecad-openskp?label=)](https://github.com/iamahsanmehmood/freecad-openskp/releases/latest) | FreeCAD 1.1 y posterior | Importación y exportación como geometría B-rep real, no como una malla de triángulos. La jerarquía de componentes de SketchUp como piezas y vínculos, colores y texturas, etiquetas, textos y cotas; opciones para sólidos, círculos y cilindros verdaderos, y ensambles. | El [zip](https://github.com/iamahsanmehmood/freecad-openskp/releases/latest): copia su carpeta `OpenSKPImporter` a la carpeta `Mod` de FreeCAD |
| **[Unreal Engine](https://github.com/iamahsanmehmood/unreal-openskp)** | [![release](https://img.shields.io/github/v/release/iamahsanmehmood/unreal-openskp?include_prereleases&label=)](https://github.com/iamahsanmehmood/unreal-openskp/releases) | Unreal Engine 5.8 en Windows 11 (una primera versión preliminar; aún sin confirmar en Linux) | Solo importación, por [Noor Ali](https://github.com/nooraliqureshi) y Ahsan Mehmood. Una Static Mesh por componente, materiales con texturas y transparencia, la jerarquía del modelo como actores y las etiquetas como Layers. | El [zip](https://github.com/iamahsanmehmood/unreal-openskp/releases): copia su carpeta `OpenSKP` a la carpeta `Plugins` de tu proyecto |

Cada complemento tiene su propia guía, su changelog y su seguimiento de issues en su repositorio; lo que sea específico de Blender, FreeCAD o Unreal, repórtalo ahí. Cada complemento pasa a una versión nueva de OpenSKP en su propia siguiente publicación.

---

## 🖥️ Plataformas

| Plataforma | Versión | Estado | Instalación |
|:---------|:--------|:------:|:--------|
| 🐍 **Python** | [![PyPI](https://img.shields.io/pypi/v/openskp.svg?label=)](https://pypi.org/project/openskp/) | ✅ Disponible | `pip install openskp` |
| 📘 **TypeScript / JS** | [![npm](https://img.shields.io/npm/v/openskp.svg?label=)](https://www.npmjs.com/package/openskp) | ✅ Disponible | `npm install openskp` |
| 🚀 **.NET / C#** | [![NuGet](https://img.shields.io/nuget/v/OpenSkp.svg?label=)](https://www.nuget.org/packages/OpenSkp) | ✅ Disponible | `dotnet add package OpenSkp` |
| 🎯 **Dart / Flutter** | [![Pub](https://img.shields.io/pub/v/openskp.svg?label=)](https://pub.dev/packages/openskp) | ✅ Disponible | `dart pub add openskp` |
| ⚙️ **C++17** | [![C++](https://img.shields.io/github/v/release/iamahsanmehmood/openskp?filter=cpp-v*&label=)](https://github.com/iamahsanmehmood/openskp/releases?q=cpp-) | ✅ Paquete de código fuente | `find_package(OpenSkp CONFIG REQUIRED)` |
| 🦀 **Rust** | [![crates.io](https://img.shields.io/crates/v/openskp.svg?label=)](https://crates.io/crates/openskp) | ✅ Disponible | `cargo add openskp` |

Los seis lenguajes están en la **1.11.0** desde la publicación del 16 de diciembre de 2026. El número de versión es el mismo y la capacidad, casi también: Python, TypeScript, .NET y Rust también escriben archivos de SketchUp 2021+; Python y TypeScript tienen línea de comandos (`openskp info` / `convert`) y `purge` / `repair`; solo Python tiene el informe de salud, `diff`, `quantities`, `evaluate`, los grafos de caras y las nubes de puntos, la exportación a OpenUSD, el constructor de conjuntos de datos, el informe de procedencia y `openskp scrub`. Abajo hay unas diferencias más pequeñas. Los seis leen tanto el contenedor VFF moderno (2021+) como el MFC clásico (SketchUp 3–2020) de los `.skp`, y soportan las mismas API opcionales de horneado de escena (`buildScene()`) y de observabilidad. El detalle de qué cambia entre lenguajes, y qué versiones reales de archivos de SketchUp se leen hoy, está en la sección de justo abajo.

---

## 🔀 Soporte de funciones por lenguaje

Las funciones principales en los seis lenguajes: ✅ en la 1.11.0, 🔶 parcial (mira la celda), ❌ aún no portado. El detalle completo está en **[docs/LANGUAGE_PARITY.md](docs/LANGUAGE_PARITY.md)**; esta es la versión resumida.

| Función | Python | TypeScript | .NET | Dart | C++ | Rust |
|:---|:---:|:---:|:---:|:---:|:---:|:---:|
| Leer archivos de SketchUp 2021+ (VFF) y archivos clásicos del SketchUp 3 al 2020 ([§4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Geometría, etiquetas, materiales y texturas, componentes y grupos | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Estilos, colores de cara del modelo (`face_front_color`/`face_back_color`, usados en las escenas) y `color_by_tag` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Diccionarios de atributos en instancias, caras, definiciones y el modelo (Componentes dinámicos), todos los tipos de valor | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Diccionarios de atributos en la exportación JSON (en Python, también en un archivo lateral del GLB) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Escenas, textos, cotas, líneas y puntos guía | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Planos de sección de archivos 2021+ | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ |
| Qué plano de sección corta, en el modelo y en cada escena (archivos 2021+) | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ |
| Horneado de escena, escenas que conservan el instanciado, texturas recoloreadas teñidas | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Curvas de aristas sueltas (estructura) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Escritor (`create()`): materiales, etiquetas, definiciones, grupos, caras, curvas, imágenes | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Escritor: textos, cotas, planos de sección, geometría de construcción | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Escritor de archivos 2021+ (`create_vff()` / `createVff()` / `NewVffFile()`), con escenas | ✅ | ✅ | ✅ | 🔶 caras, materiales de color sólido, etiquetas, componentes, grupos | ❌ | ✅ |
| Escritor: escenas en archivos clásicos (`add_scene`: cámara + etiquetas ocultas) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Editor (`open_existing()`), generador de código | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Exportación: GLB / OBJ / STL / PLY / DXF / IFC4 / JSON | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| IFC: unidades, visibilidad de etiquetas, conjuntos de propiedades, clasificación; curvas y arcos como anotaciones | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Exportación: COLLADA (`.dae`) y KMZ de Google Earth | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Exportación: OpenUSD (`.usda`) | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **Exportación e importación de Fragments (`.frag`)** ([detalles](docs/LANGUAGE_PARITY.md#fragments-frag-support)) | ✅ | ✅ | ✅ | 🔶 en `main`, no publicado en pub.dev | ✅ | ✅ |
| Línea de comandos (`openskp info` / `openskp convert`) | ✅ | ✅ `npx openskp` | ❌ | ❌ | ❌ | ❌ |
| Reporte de salud (`openskp info --health`), `openskp diff` y `openskp quantities` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Constructor de conjuntos de datos, reporte de procedencia y `openskp scrub` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Grafos de caras, nubes de puntos etiquetadas y `openskp evaluate` | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| Purga de definiciones, materiales, etiquetas, carpetas de etiquetas, estilos y miniaturas sin uso (`purge` / `openskp purge`) | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| Reparación de archivos `.skp` 2021+ dañados (`repair` / `openskp repair`) | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| Máscara de pinzamientos de escala de componentes (`Definition.no_scale_mask`) | ❌ | ❌ | ❌ | ❌ | ✅ | ✅ |

### Compatibilidad con versiones reales de archivos de SketchUp

Los archivos MFC clásicos del **SketchUp 3 al 2020** y los archivos VFF modernos de **SketchUp 2021+** se leen en los seis lenguajes, incluidos los archivos reales de SketchUp 3 desde la 1.8.0. Queda un reporte abierto: un archivo de SketchUp 5 que fallaba en TypeScript no se ha vuelto a probar desde la corrección para esos archivos. Al escribir, `create()` y `open_existing()` emiten un archivo MFC clásico de **SketchUp 2017** (`{17.0.1}`) en todos los lenguajes, que SketchUp 2017 y posteriores abren de forma nativa; `create_vff()` de Python, `createVff()` de TypeScript, `SkpCreate.NewVffFile()` de .NET y `create_vff()` de Rust también escriben archivos VFF de SketchUp 2021+ (formato de SketchUp 2025), y `createVff()` de Dart lo hace con caras, materiales de color sólido, etiquetas, componentes y grupos. Cada escritor construye en código su documento vacío; ningún paquete incluye un archivo hecho por SketchUp.

Tabla completa de estado por versión y por lenguaje, con la evidencia (archivos de prueba sintéticos, archivos escritos por el SDK y el barrido real de varias versiones): **[docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support)**.

---

## 🚀 Inicio rápido

Elige tu lenguaje: cada ejemplo de abajo corre contra la API pública actual (comprobado al redactar este README). Para el panorama completo (el paso opcional `buildScene()` para mallas trianguladas, la guía de memoria y rendimiento, el progreso y la observabilidad de errores, el soporte del formato clásico y la API completa de escritor y editor), consulta la **[guía del desarrollador](docs/DEVELOPER_GUIDE.md)**.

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

**Escritura:**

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

Y para ampliar un archivo que ya existe, en lugar de empezar de cero, usa `open_existing()`. Consulta [Editar un archivo existente](docs/DEVELOPER_GUIDE.md#editing-an-existing-file) en la guía del desarrollador.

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

**Escritura:**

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

**Escritura:**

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

**Escritura:**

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

**Escritura:**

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

// Opcional: la escena colocada y triangulada
let scene = skp.build_scene(&ParseOptions::default())?;
export_glb(&scene, "my_model.glb", &GlbOptions::new().with_textures(true))?;
export_obj(&scene, "my_model.obj", true)?;
```

**Escritura:**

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

Más, incluido `create_vff()` para archivos de SketchUp 2021+ y el visor en el navegador: [la guía de Rust](packages/rust/README.md).

---

## 🤖 Hecho con IA, también

El escritor de arriba es, a propósito, una API genérica y bien documentada: sin `add_chair()` ni `add_staircase()`, solo materiales, caras, componentes e instancias. Eso lo vuelve un objetivo especialmente bueno para los agentes de programación con IA. Se han generado cinco modelos de muestra a partir de prompts en lenguaje natural (o de fotos de referencia) con dos agentes, usando solo la API tal como está documentada arriba. Tres de ellos, hechos por Antigravity:

<table>
<tr>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/chair-table-armchair.png" alt="Sillón y mesa lateral generados por IA" width="100%"><br>
<sub>Sillón y mesa lateral: patas cónicas, respaldo curvo teselado</sub>
</td>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/executive-desk.png" alt="Escritorio ejecutivo con cajones generado por IA" width="100%"><br>
<sub>Escritorio ejecutivo: 8 definiciones de componentes anidadas</sub>
</td>
<td width="33%" align="center">
<img src="docs/assets/ai-modeling/phone-front-back.png" alt="Teléfono generado por IA, modelado a partir de una foto de referencia" width="100%"><br>
<sub>Teléfono: modelado directo a partir de una foto de referencia del producto</sub>
</td>
</tr>
</table>

**Un edificio completo, a través de un servidor MCP.** [SAIE](https://github.com/iamahsanmehmood/saie) da a los agentes de IA 97 herramientas para modelos de SketchUp y usa OpenSKP para leer y escribir archivos `.skp` sin conexión. Un agente lo usó para construir esta casa de dos plantas, con 1201 piezas colocadas en un solo archivo `.skp`, sin SketchUp. [Mira la película de dos minutos (en inglés)](https://github.com/iamahsanmehmood/saie#built-with-saie).

<div align="center">
<img src="docs/assets/ai-modeling/saie-villa-parts.gif" width="720" alt="La casa separada en techo, planta alta y planta baja, con sus habitaciones, escalera y muebles"/>
</div>

**Una casa completa, a partir de 25 planos escaneados.** Otro agente construyó la Robie House a partir de los planos del levantamiento de 1963 y midió el resultado contra las láminas. Aparece [al principio de esta página](#openskp); la [película, la historia, el modelo y los planos (en inglés)](https://openskp.com/blog/robie-house-from-25-drawings.html) están en openskp.com.

Consulta [Modelos generados por IA](docs/AI_MODELING.md) para el texto completo: por qué funciona, más ejemplos (con fragmentos de código reales y los conteos exactos de componentes y materiales), cómo apuntar hoy tu propio agente de programación con IA a OpenSKP, y líneas abiertas para quien quiera contribuir (un ciclo de render y validación, más modelos de muestra).

---

## 🏛️ Arquitectura

Dos flujos independientes, ambos nativos en los seis lenguajes: **leer y convertir** un archivo `.skp` existente, y **escribir** uno nuevo (o editar uno existente) a partir de la misma API pública.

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

**La lectura** recorre el árbol TLV de un registro a la vez, en lugar de materializar todo el archivo en memoria, y los seis lenguajes también dividen la lista de definiciones de componentes. Así pueden manejar archivos reales de producción con más de 100,000 definiciones: el recorrido necesita memoria para la definición más grande, no para todo el archivo. El `SkpModel` terminado de TypeScript aún puede llegar al límite de heap de V8 en archivos de unos 300 MB; consulta [Rendimiento](docs/DEVELOPER_GUIDE.md#performance). `parse()` (ligero, por definición) y `buildScene()` (opcional, el grafo completo de la escena colocada) están separados a propósito para que el caso común no pague la resolución del grafo de escena que no necesita.

**La escritura** tiene la forma contraria: en lugar de recorrer una entrada grande, construye en código un documento vacío de SketchUp, campo por campo, y le agrega entidades nuevas de class-ref y back-ref. Es el mismo protocolo que [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) documenta para la lectura, invertido. Ningún paquete incluye un archivo hecho por SketchUp o por su SDK. `open_existing()` lo reutiliza: primero lee por completo el archivo de origen y luego reproduce todo lo que entendió por la misma API de escritura, antes de agregar geometría nueva.

> 📖 Para el desglose completo de la arquitectura, incluido el modelo de memoria, el diseño del escritor, por qué .NET necesitó una corrección de memoria distinta de verdad, y dónde se corresponden los internos de los seis lenguajes, consulta [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## 📁 Estructura del proyecto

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

## 🔬 Cómo funciona

Los archivos `.skp` de SketchUp usan un formato binario propietario llamado **VFF** (introducido en SketchUp 2021). Así los lee OpenSKP:

### 1. Validación de la cabecera
Todo archivo SKP empieza con una marca mágica (`FF FE FF 0E`) seguida de una cadena de versión en UTF-16LE. OpenSKP valida esa cabecera para confirmar que el formato es compatible.

### 2. Extracción del ZIP
El archivo SKP es un archivo ZIP (después de la cabecera). Adentro están:
- **`model.dat`**: la carga binaria de la geometría (codificada en TLV)
- **`materials/*/material.xml`**: definiciones de materiales y texturas
- **`meta/*.png`**: miniaturas e imágenes de vista previa

### 3. Lectura TLV
El binario `model.dat` usa codificación **Tag-Length-Value (TLV)**:
- **Tag**: identificador de 2 bytes (little-endian)
- **Length**: tamaño de la carga, de 4 bytes (little-endian)
- **Value**: los bytes crudos de esa longitud

Algunos tags son *contenedores*: su carga es una secuencia de elementos TLV anidados, y forman un árbol.

### 4. Construcción del modelo
OpenSKP asocia los tags conocidos con primitivas de geometría, jerarquías de componentes, capas y materiales, y construye un objeto de modelo estructurado que se puede consultar.

### 5. Conversión de coordenadas
SketchUp usa un sistema de coordenadas con **Z hacia arriba, en pulgadas**. El mismo intercambio de ejes a Y hacia arriba se aplica en toda la salida de OpenSKP; solo cambia la escala de unidades según el contexto. Para las posiciones de vértice en GLB (Y hacia arriba, **metros**, según la especificación glTF):

```
x_m =  x_inches × 0.0254
y_m =  z_inches × 0.0254
z_m = -y_inches × 0.0254
```

Los campos `position_mm` del grafo de escena (`InstanceNode`/`MeshMetadata`) usan el mismo intercambio de ejes, pero en **milímetros** (`× 25.4`), porque son metadatos para colocar e inspeccionar, no datos de vértices destinados al renderizador.

> 📖 Lo de arriba cubre el contenedor VFF moderno (2021+). Los archivos anteriores a 2021 usan un contenedor completamente distinto (un stream de grafo de objetos `CArchive` de MFC clásico, sin ZIP). OpenSKP detecta y maneja SketchUp 3–2020 de forma transparente, detrás de la misma llamada a `parse()`. Consulta [docs/LANGUAGE_PARITY.md § 4](docs/LANGUAGE_PARITY.md#4-real-sketchup-file-version-support) para el soporte por versión, [la sección de formato clásico de la guía del desarrollador](docs/DEVELOPER_GUIDE.md#legacy-format-support-sketchup-32020) para el detalle, y [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) para la especificación completa de VFF/TLV.

### Escritura

`create()` y `open_existing()` producen un contenedor **MFC clásico de SketchUp 2017 (`{17.0.1}`)** en todos los lenguajes. SketchUp 2017 y posteriores lo abren de forma nativa, y es el formato contra el que se hizo la ingeniería inversa del escritor y del editor clásicos de este proyecto. El escritor clásico de cada lenguaje [construye en código el documento vacío de SketchUp 2017](packages/python/src/openskp/_blank_document.py), campo por campo, y le agrega entidades nuevas del grafo de objetos, con class-ref y back-ref: la misma codificación que [docs/BINARY_FORMAT.md](docs/BINARY_FORMAT.md) documenta para la lectura, solo que invertida. Ningún paquete incluye un archivo hecho por SketchUp o por su SDK. [`create_vff()`](packages/python/src/openskp/create_vff.py) de Python, `createVff()` de TypeScript, `SkpCreate.NewVffFile()` de .NET y `create_vff()` de Rust escriben archivos **VFF de SketchUp 2021+** de la misma manera, a partir de un documento vacío de SketchUp 2025 construido en código; `createVff()` de Dart lo hace con caras, materiales de color sólido, etiquetas, componentes y grupos. Consulta [Capacidades de escritura](docs/DEVELOPER_GUIDE.md#write-capabilities) en la guía del desarrollador para la API y el comportamiento completos.

### Conversión

`parse()` y `buildScene()` también son la primera mitad de un convertidor, no solo de un lector: la salida de `buildScene()` (triangulada, en espacio de mundo, agrupada por material) es justo la forma que necesita el exportador de cada formato. Convertir `.skp` a GLB, OBJ, STL, PLY, DXF, IFC4, COLLADA, KMZ o JSON es un serializador hecho desde cero para cada formato, encima de esos mismos datos, en todos los lenguajes: sin un SDK intermedio de CAD o BIM y sin invocar otra herramienta. OpenSKP no incluye convertidores en el sentido contrario (glTF/IFC/OBJ → `.skp`), pero el escritor de arriba hace que construir uno sea directo: llena un `SkpBuilder` con la geometría del otro formato, en lugar de partir de un boceto nuevo. Consulta [Capacidades de exportación](docs/DEVELOPER_GUIDE.md#export-capabilities) en la guía del desarrollador para la API completa de cada lenguaje.

### Procedencia del archivo (Python)

Los archivos `.skp` suelen traer las rutas completas de disco de texturas, componentes cargados, imágenes importadas, estilos, esquemas de clasificación cargados y guardados anteriores, junto con GUID de archivo y de definición, marcas de tiempo de guardado, geolocalización, diccionarios de 3D Warehouse y de plugins, y cadenas de contacto. Python expone `openskp.provenance_report(path)` y `openskp info --provenance [--json] file.skp` para listar cada elemento guardado con el registro binario exacto, la ruta de tags o la entrada ZIP de donde salió, más los nombres de carpetas de usuario que se derivan de las rutas, las letras de unidad, los recursos compartidos de red, los sistemas operativos que se infieren y los diccionarios de atributos que se conservan cuando contienen rutas de carpetas:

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

`openskp.scrub(src, dst, *, remove=..., keep=..., dry_run=False)` escribe una copia en `dst` (sin modificar nunca `src`) parcheando solo los registros elegidos, sin reconstruir el modelo con `create()` ni `open_existing()`, y **no quita** los nombres escritos por la persona, las descripciones, el texto de directrices y cotas, los valores de atributos que se conservan (aunque contengan rutas de carpetas, correos o direcciones web), el nombre de archivo, sin la ruta, de texturas o componentes, ni los píxeles de las miniaturas incrustadas. Eso sigue listado en `result.kept` (con una pista de `--remove plugin-dictionaries` cuando un diccionario conservado tiene rutas de carpetas) para que la persona decida.

El informe dice solo lo que está guardado en el archivo y nunca supone: no dice «creado en 3 computadoras» ni «escrito por X»; dice «en las rutas guardadas aparecen 3 carpetas de usuario distintas» y lista dónde. El nombre de una carpeta de usuario en la ruta de una textura o un componente no prueba la autoría. Consulta **[docs/PROVENANCE.md](docs/PROVENANCE.md)** para todos los tipos de elemento, las fuentes y las garantías de limpieza.

### Constructor de conjuntos de datos (Python)

Python incluye `openskp.dataset.build(folder, out_dir, ...)` y `openskp dataset build <folder> <out>` para convertir una carpeta de modelos `.skp` en JSONL determinista (`models.jsonl`), arreglos NumPy `.npz` por modelo (`arrays/<model_id>.npz`), Parquet opcional (`models.parquet` cuando está instalado `openskp[parquet]` / `pyarrow`) y un manifiesto de la construcción sin marcas de tiempo (`summary.json`). Extrae la malla de triángulos en espacio de mundo, etiquetas por cara (`tag`, `material`, `definition`, `instance_path`), el grafo de escena (`definitions`, `nodes` colocados, transformaciones locales y de mundo de 4×4), los campos de texto, cota, nombre y descripción, y las cámaras del modelo y de las escenas, en un proceso hijo aislado por archivo, con un tiempo límite:

```bash
openskp dataset build ./skp_models ./out_dataset
```

OpenSKP distribuye herramientas, no modelos recopilados: si un conjunto de modelos `.skp` se puede usar para entrenar depende de su origen y de sus condiciones. Consulta **[docs/DATASET.md](docs/DATASET.md)** para el registro completo y el esquema de los `.npz`.

### Informe de salud del modelo (Python)

Python incluye `openskp.health_report(path_or_model)` y `openskp info --health [--json] file.skp` para inspeccionar, por definición y en todo el modelo, la geometría, las definiciones, los materiales, las etiquetas, el tamaño, el daño del contenedor y las referencias: sólidos (cada arista usada por dos caras, más el estado manifold, sin colocaciones anidadas), aristas abiertas, sueltas, no manifold o de longitud cero, definiciones sin uso, inalcanzables o vacías, materiales duplicados, sin uso o sin textura, etiquetas sin uso, a dónde se va el tamaño del archivo (las definiciones más pesadas y las que no se usan, las texturas, los diccionarios de atributos y el ahorro estimado de un purge), comprobaciones de daño (`model.dat` de más de 4 GiB, palabras de tamaño TLV o ZIP incorrectas, la palabra de integridad VFF, CRC de ZIP malos, truncamiento clásico y lecturas parciales), referencias rotas a definiciones, materiales y estilos, y un veredicto en claro (`fine` / `purge would save ...` / `needs repair`). Cada dato va junto al registro binario exacto, la ruta de tags TLV o la entrada ZIP donde se encontró:

```bash
openskp info --health my_model.skp
openskp info --health --json my_model.skp
```

Consulta **[docs/HEALTH.md](docs/HEALTH.md)** para cada campo del informe, su fuente y su equivalente en el SDK de C de SketchUp.

### Eliminar datos sin uso (Python y TypeScript)

Python (`openskp.purge`, `openskp purge`) y TypeScript (`purge`, `purgeFile`, `npx openskp purge`, en el navegador y en Node.js) escriben una copia más pequeña de un archivo `.skp` de SketchUp 2021+ (VFF) sin definiciones de componentes o grupos que no se usan (incluidas las definiciones anidadas que solo están colocadas dentro de otras definiciones sin uso), sin materiales de pintura sin uso ni sus imágenes incrustadas, sin etiquetas (capas) sin uso, sin carpetas de etiquetas vacías, sin estilos sin uso ni sus carpetas de archivo, y sin miniaturas a las que solo hacían referencia definiciones eliminadas. Leen `model.dat` de una definición a la vez, para que los archivos de más de 4 GiB se puedan depurar con memoria acotada, copian cada registro conservado tal cual y nunca modifican el archivo de entrada:

```bash
openskp purge my_model.skp --dry-run
openskp purge my_model.skp my_model_purged.skp
openskp purge my_model.skp my_model_purged.skp --json
```

Consulta **[docs/PURGE.md](docs/PURGE.md)** para saber qué se quita y qué se conserva (incluido el manejo del material seleccionado `30D6`, el reinicio de la etiqueta activa, la conservación de etiquetas, carpetas y estilos de las escenas, y la protección de recursos compartidos), los campos de la API de Python y las limitaciones actuales.

### Reparar archivos dañados (Python y TypeScript)

Python (`openskp.repair`, `openskp repair`) y TypeScript (`repair`, `repairFile`, `npx openskp repair`, en el navegador y en Node.js) escriben una copia reparada de un archivo `.skp` dañado de SketchUp 2021+ (VFF), sin modificar la entrada: reconstruyen un directorio de archivo ZIP faltante o cortado a partir de las entradas locales intactas, recalculan los tamaños incorrectos de los contenedores `F401` / `F901` / `7017` / `7117` y las palabras opcionales `0063` de los 32 bits altos del tamaño en `model.dat`, y recalculan la palabra de integridad de la cabecera VFF. Informan de forma explícita cualquier daño que no se pueda reparar con seguridad, en lugar de adivinar:

```bash
openskp repair broken.skp --dry-run
openskp repair broken.skp fixed.skp
openskp repair broken.skp fixed.skp --json
```

Consulta **[docs/REPAIR.md](docs/REPAIR.md)** para las reparaciones soportadas, el informe de daño que no se puede reparar y las garantías de seguridad.

### Comparar dos archivos y cuantificar (Python)

`openskp diff` lista lo que cambió entre dos modelos, y empareja definiciones, colocaciones, materiales y etiquetas por contenido y no por IDs internos, así dos guardados del mismo modelo se comparan bien aunque se haya vuelto a guardar en otra versión de SketchUp. `openskp quantities` da las áreas de cara en espacio de mundo (iguales a las del propio SketchUp), los volúmenes de sólidos cerrados, los conteos de instancias y las longitudes de arista por etiqueta, componente o material, en CSV o JSON, y lista cada colocación que no pudo tratar como sólido, con el motivo.

```bash
openskp diff before.skp after.skp
openskp quantities model.skp --by tag --output quantities.csv
openskp quantities model.skp --by material --json
```

Consulta **[docs/DIFF.md](docs/DIFF.md)** y **[docs/QUANTITIES.md](docs/QUANTITIES.md)**.

---

## 📖 Documentación

### 🌐 [iamahsanmehmood.github.io/openskp/docs/](https://iamahsanmehmood.github.io/openskp/docs/)

Un sitio de documentación para consultar en el navegador: instalación e inicio rápido por lenguaje, el modelo de datos, cifras de memoria y rendimiento, observabilidad, manejo de errores y las diferencias conocidas entre los seis lenguajes, todo en un solo lugar. Se publica junto al [visor web](https://iamahsanmehmood.github.io/openskp/) desde [`examples/web-viewer/docs/`](examples/web-viewer/docs/).

El texto completo de cada tema también está aquí, en Markdown:

| Documento | Descripción |
|:---------|:------------|
| [Guía del desarrollador](docs/DEVELOPER_GUIDE.md) | **Empieza aquí.** La guía detallada y comprobada, común a los lenguajes: API, memoria y rendimiento, formato clásico, manejo de errores y diferencias conocidas entre los seis lenguajes |
| [Paridad entre lenguajes](docs/LANGUAGE_PARITY.md) | Qué funciones están en cada lenguaje y cuáles siguen solo en Python, al día a medida que llegan los portes |
| [Hoja de ruta](ROADMAP.md) | Qué sigue, qué se sabe que está roto y por dónde empezar si quieres contribuir |
| [Modelos generados por IA](docs/AI_MODELING.md) | Por qué el escritor de OpenSKP funciona bien como objetivo de un agente de programación con IA, ejemplos reales y líneas abiertas para contribuir |
| [Guía de observabilidad](docs/OBSERVABILITY.md) | Informe de progreso y errores estructurados, en detalle |
| [Procedencia del archivo](docs/PROVENANCE.md) | Inspecciona los rastros de procedencia de un `.skp` y escribe una copia sin ellos (`provenance_report`, `scrub`, `openskp info --provenance`, `openskp scrub`) |
| [Constructor de conjuntos de datos](docs/DATASET.md) | Convierte carpetas de archivos `.skp` en JSONL determinista, arreglos NumPy `.npz` y Parquet opcional para flujos de aprendizaje automático (`openskp.dataset.build`, `openskp dataset build`) |
| [Salud del modelo](docs/HEALTH.md) | Sólidos por definición y de todo el modelo, aristas abiertas, sueltas o no manifold, definiciones sin uso, materiales duplicados o sin uso, etiquetas sin uso, desglose del tamaño y estimación del purge, comprobaciones de daño del contenedor y del TLV, referencias rotas y veredicto (`health_report`, `openskp info --health`) |
| [Eliminar datos sin uso](docs/PURGE.md) | Quita en streaming definiciones, materiales, etiquetas, carpetas de etiquetas vacías, estilos y miniaturas sin uso de archivos `.skp` 2021+, sin reconstruir el modelo (`purge`, `PurgeResult`, `openskp purge`) |
| [Reparar archivos dañados](docs/REPAIR.md) | Reconstruye directorios de archivo ZIP cortados, recalcula los tamaños de contenedor de `model.dat` y las palabras altas `0063`, y recalcula la palabra de integridad de la cabecera VFF en archivos `.skp` 2021+ dañados, sin modificar la entrada (`repair`, `RepairResult`, `openskp repair`) |
| [Diferencia semántica](docs/DIFF.md) | Qué cambió entre dos archivos `.skp`, emparejado por contenido y no por IDs internos (`diff`, `DiffReport`, `openskp diff`) |
| [Cuantificación](docs/QUANTITIES.md) | Áreas de cara, volúmenes de sólidos, conteos de instancias y longitudes de arista por etiqueta, componente o material, en CSV o JSON (`quantities`, `QuantitiesReport`, `openskp quantities`) |
| [Exportación a OpenUSD](docs/USD.md) | Escribe archivos `.usda` con prototipos de componentes compartidos, sin `pxr` (`openskp.export.usd`, `openskp convert model.skp out.usda`) |
| [Grafos de caras y nubes de puntos](docs/FACE_GRAPH_AND_POINT_CLOUDS.md) | Grafos de adyacencia de caras y nubes de puntos etiquetadas y reproducibles para aprendizaje automático (`build_face_graph`, `sample_point_cloud`) |
| [Evaluar modelos generados](docs/EVALUATION.md) | Comprueba un modelo generado por sí solo o contra una referencia (`evaluate_model`, `openskp evaluate`) |
| [Especificación del formato binario](docs/BINARY_FORMAT.md) | Documentación del formato VFF / TLV obtenida por ingeniería inversa |
| [Arquitectura](docs/ARCHITECTURE.md) | Diseño de la biblioteca, modelo de memoria y estructura de módulos |
| [Diseño de la API](docs/API_DESIGN.md) | Referencia rápida de la API común a las plataformas |
| [Metodología de investigación](research/METHODOLOGY.md) | Cómo se hizo la ingeniería inversa del formato |
| [Changelog](CHANGELOG.md) | Historial de versiones y notas de publicación |
| [Contribuir](CONTRIBUTING.md) | Cómo contribuir a OpenSKP |

---

## 🤝 Cómo contribuir

Las contribuciones son bienvenidas. Corregir un error, agregar una función, mejorar la documentación o implementar una plataforma nueva: cada contribución cuenta.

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

Lee la [guía de contribución](CONTRIBUTING.md) y el [código de conducta](CODE_OF_CONDUCT.md) antes de enviar un pull request.

---

## 📄 Licencia

OpenSKP se publica bajo la [licencia MIT](LICENSE). Puedes usar, modificar y distribuir este software en proyectos comerciales y no comerciales.

---

## 🙏 Créditos y agradecimientos

**Creado y mantenido por [Ahsan Mehmood](https://github.com/iamahsanmehmood)**

Más de 40 personas han aportado código, documentación y ejemplos. Estas personas construyeron partes importantes de OpenSKP:

| Quién | Qué construyó |
|:------------|:----------------|
| [Noor Ali Qureshi](https://github.com/nooraliqureshi) | Los grupos de componentes de SketchUp 2025, correcciones de versiones antiguas y el render de materiales; el primer exportador de Fragments; la compilación de C++ a WebAssembly y su lector en streaming; el [plugin de Unreal Engine](https://github.com/iamahsanmehmood/unreal-openskp) |
| [Marco Sumari](https://github.com/tuxiasumari) | El primer lector de archivos clásicos (anteriores a 2021); texturas, materiales coloreados, de instancia y de la cara posterior, y mapeo UV por cara; entidades Image, estilos e indicadores de aristas; escenas y cotas |
| [Thomas Loockx](https://github.com/thomasloockx) | El paquete de C++17 con su compilación en CMake, su CI multiplataforma y sus pruebas; estilos, escenas, textos y unidades de los archivos clásicos |
| [Francis Rebouças](https://github.com/francisreboucas) | El paquete de Rust: lectura, escritura, edición, generación de código, los convertidores y el visor en el navegador |
| [modraup](https://github.com/modraup) | Lectura y escritura en C++ sin perder detalles: tipos de atributos, identificadores de entidades, geometría de construcción, cotas, arcos y tiradores de escala; archivos con contenedores de más de 4 GiB |
| [Thomaz Yuji Baba](https://github.com/thomazyujibaba) | TypeScript: archivos de SketchUp 2020, escenas y GLB con instancias, texturas incrustadas, miniaturas, y grandes ahorros de memoria y de tamaño de archivo |
| [Đặng Văn Trường](https://github.com/vantruong-dang) | Rust: la base del escritor de archivos de SketchUp 2021+ |
| [Jason Kraus](https://github.com/zbyte64) | Python: el escritor de archivos de SketchUp 2021+, con texturas, curvas, atributos, anotaciones y escenas |
| [OneDev-004](https://github.com/OneDev-004) | TypeScript: la lectura de archivos muy grandes, una definición a la vez |
| [ultracat](https://github.com/ultracat) | Los planos de sección que cortan, en Python y Rust; qué guarda cada escena; los identificadores de capa en Rust |
| [Ni-zav](https://github.com/Ni-zav) | Colores y nombres de materiales en las exportaciones PLY, OBJ y MTL; líneas y puntos de construcción en TypeScript, .NET y Dart |
| [Richard Song](https://github.com/richard-epsilla) | Python: las exportaciones a COLLADA y a KMZ de Google Earth, y las texturas en los dos lados de una cara |

Gracias también a:

- **Funciones y correcciones:** [gsuiaoll](https://github.com/gsuiaoll) (aristas sueltas, arcos verdaderos y conformidad con IFC4), [telcopro](https://github.com/telcopro) (escenas en archivos clásicos), [sunwards-art](https://github.com/sunwards-art) (cámaras y escenas en el escritor de C++), [moominot](https://github.com/moominot) (diccionarios de atributos de definiciones y modelos), [Sebastián Papanicolau](https://github.com/sebipap) (normales suaves y colores de capa en TypeScript) y [Akshat Bhaskar](https://github.com/aksbhaskar) (correcciones del escritor y de los colores).
- **Línea de comandos, ejemplos y traducciones:** [Muhammad Isyan Maulana](https://github.com/isyanpcr) (la línea de comandos de Python), [Andre Devay](https://github.com/andretorresdg) (`npx openskp`, el README en portugués y ejemplos), [John Sides](https://github.com/jseiden12) y [Ray W.](https://github.com/rayw-lab) (ejemplos), [浅沼 琉音](https://github.com/Ryuto-dev) (el README en japonés) y [Carlos Diosdado](https://github.com/Cdddo) (el README en español).
- **Logotipo:** [Aaqib Saleem](https://github.com/aaqibsaleem).
- **Todas las demás personas** [de la página de colaboradores](https://github.com/iamahsanmehmood/openskp/graphs/contributors), y quienes enviaron archivos de prueba, reportes de errores e ideas.
- [Kaitai Struct](https://kaitai.io/), por sus patrones de análisis de formatos binarios, y el Khronos Group, por la especificación [glTF](https://www.khronos.org/gltf/).

---

<div align="center">

**⭐ Si OpenSKP te sirve, considera darle una estrella en [GitHub](https://github.com/iamahsanmehmood/openskp).**

Hecho con ❤️ por [Ahsan Mehmood](https://github.com/iamahsanmehmood)

</div>
