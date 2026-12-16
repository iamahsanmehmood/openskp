import 'dart:io';
import 'dart:math' as math;
import 'scene.dart';

// 1 metre = 39.37007874015748 inches (SketchUp native unit)
const double metresToInches = 39.37007874015748;

final Set<int> _illegalLayerUnits =
    '<>/\\"~:;?*=`|'.codeUnits.toSet();
const int _maxLayerNameLen = 255;

bool _isTrimUnit(int c) =>
    c == 0x20 || c == 0x09 || c == 0x0D || c == 0x0A;

List<int> _nameToRawBytes(String? name) {
  if (name == null || name.isEmpty) return const <int>[];
  final units = name.codeUnits;
  final out = <int>[];
  for (int i = 0; i < units.length; i++) {
    final u = units[i];
    if (u >= 0xD800 && u <= 0xDBFF && i + 1 < units.length) {
      final low = units[i + 1];
      if (low >= 0xDC00 && low <= 0xDFFF) {
        final cp = 0x10000 + ((u - 0xD800) << 10) + (low - 0xDC00);
        out.add(0xF0 | (cp >> 18));
        out.add(0x80 | ((cp >> 12) & 0x3F));
        out.add(0x80 | ((cp >> 6) & 0x3F));
        out.add(0x80 | (cp & 0x3F));
        i++;
        continue;
      }
    }
    if (u >= 0xDC80 && u <= 0xDCFF) {
      out.add(u & 0xFF);
    } else if (u < 0x80) {
      out.add(u);
    } else if (u < 0x800) {
      out.add(0xC0 | (u >> 6));
      out.add(0x80 | (u & 0x3F));
    } else {
      out.add(0xE0 | (u >> 12));
      out.add(0x80 | ((u >> 6) & 0x3F));
      out.add(0x80 | (u & 0x3F));
    }
  }
  return out;
}

List<int> _layerNameUtf16(List<int> raw) {
  final result = <int>[];
  for (int i = 0; i < raw.length;) {
    final lead = raw[i++];
    int cp = lead;
    int extra = 0;
    int minimum = 0;
    if (lead >= 0xC2 && lead <= 0xDF) {
      cp = lead & 0x1F;
      extra = 1;
      minimum = 0x80;
    } else if (lead >= 0xe0 && lead <= 0xef) {
      cp = lead & 0x0F;
      extra = 2;
      minimum = 0x800;
    } else if (lead >= 0xf0 && lead <= 0xf4) {
      cp = lead & 0x07;
      extra = 3;
      minimum = 0x10000;
    } else if (lead >= 0x80) {
      result.add(0x5F);
      continue;
    }
    bool valid = true;
    for (int j = 0; j < extra; j++) {
      if (i == raw.length || (raw[i] & 0xC0) != 0x80) {
        valid = false;
        break;
      }
      cp = (cp << 6) | (raw[i++] & 0x3F);
    }
    if (!valid || cp < minimum || cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF)) {
      result.add(0x5F);
      continue;
    }
    if (cp > 0xFFFF) {
      cp -= 0x10000;
      result.add(0xD800 + (cp >> 10));
      result.add(0xDC00 + (cp & 0x3FF));
    } else {
      result.add(cp);
    }
  }
  return result;
}

String _layerNameHash(List<int> raw) {
  int hash = 2166136261;
  for (final b in raw) {
    final x = (hash ^ b) & 0xFFFFFFFF;
    hash = (((x << 24) & 0xFFFFFFFF) + x * 0x193) & 0xFFFFFFFF;
  }
  return hash.toRadixString(16).toUpperCase().padLeft(8, '0');
}

String sanitizeLayerName(String? name, [String suffix = '']) {
  final raw = _nameToRawBytes(name);
  return _sanitizeLayerNameBytes(raw, suffix);
}

String _sanitizeLayerNameBytes(List<int> raw, [String suffix = '']) {
  final units = _layerNameUtf16(raw);
  int first = -1;
  int last = -1;
  for (int i = 0; i < units.length; i++) {
    if (!_isTrimUnit(units[i])) {
      if (first == -1) first = i;
      last = i;
    }
  }
  final clean = first == -1 ? <int>[0x30] : units.sublist(first, last + 1);
  for (int i = 0; i < clean.length; i++) {
    final c = clean[i];
    if (c < 32 || (c >= 127 && c <= 159) || _illegalLayerUnits.contains(c)) {
      clean[i] = 0x5F;
    }
  }
  var effSuffix = suffix;
  if (clean.length > _maxLayerNameLen && effSuffix.isEmpty) {
    effSuffix = '_${_layerNameHash(raw)}';
  }
  if (clean.length + effSuffix.length > _maxLayerNameLen) {
    int end = _maxLayerNameLen - effSuffix.length;
    if (end > 0 && clean[end - 1] >= 0xD800 && clean[end - 1] <= 0xDBFF) {
      end--;
    }
    clean.removeRange(end, clean.length);
  }
  clean.addAll(effSuffix.codeUnits);
  final sb = StringBuffer();
  for (final c in clean) {
    if (c < 128) {
      sb.writeCharCode(c);
    } else {
      sb.write('\\U+${c.toRadixString(16).toUpperCase().padLeft(4, '0')}');
    }
  }
  return sb.toString();
}

String _layerNameKey(String name) {
  final sb = StringBuffer();
  for (final c in name.codeUnits) {
    sb.writeCharCode(c >= 65 && c <= 90 ? c + 32 : c);
  }
  return sb.toString();
}

int rgbToAci(int r, int g, int b) {
  const standardAci = [
    [255, 0, 0, 1],
    [255, 255, 0, 2],
    [0, 255, 0, 3],
    [0, 255, 255, 4],
    [0, 0, 255, 5],
    [255, 0, 255, 6],
    [255, 255, 255, 7],
    [128, 128, 128, 8],
    [192, 192, 192, 9],
  ];
  int bestAci = 7;
  double minDist = double.infinity;
  for (final entry in standardAci) {
    final sr = entry[0];
    final sg = entry[1];
    final sb = entry[2];
    final aci = entry[3];
    final dist = (r - sr) * (r - sr) + (g - sg) * (g - sg) + (b - sb) * (b - sb);
    if (dist < minDist) {
      minDist = dist.toDouble();
      bestAci = aci;
    }
  }
  return bestAci;
}

List<int> getPrimRgb(Scene scene, GlbPrimitive prim) {
  int r = 200;
  int g = 200;
  int b = 200;
  final matIdx = prim.materialIndex;
  if (matIdx < scene.gltfMaterials.length) {
    final mat = scene.gltfMaterials[matIdx];
    final pbr = mat['pbrMetallicRoughness'];
    if (pbr is Map && pbr['baseColorFactor'] is List) {
      final colorVec = pbr['baseColorFactor'] as List;
      if (colorVec.length >= 3) {
        r = ((colorVec[0] as num).toDouble() * 255.0).round().clamp(0, 255);
        g = ((colorVec[1] as num).toDouble() * 255.0).round().clamp(0, 255);
        b = ((colorVec[2] as num).toDouble() * 255.0).round().clamp(0, 255);
      }
    }
  }
  return [math.max(0, math.min(255, r)), math.max(0, math.min(255, g)), math.max(0, math.min(255, b))];
}

// Static AutoCAD R2000 (AC1015) boilerplate, extracted byte-for-byte from a
// real ezdxf-generated file independently confirmed to open cleanly in
// desktop AutoCAD - not just lenient third-party readers. Desktop AutoCAD
// validates far more strictly than ezdxf.readfile() (or ezdxf's own
// .audit(), which also reports zero errors on incorrect output) or web
// viewers do: it needs the full CLASSES table, a real *Active VPORT
// record, and a complete OBJECTS dictionary tree (root dictionary plus
// LAYOUT records for Model/Layout1), or it silently refuses to open the
// file. Split into three header pieces so the LAYER table's per-scene
// entries can be spliced between the built-in "0"/"Defpoints" records
// (_headerStaticB) and the rest of TABLES/BLOCKS (_headerStaticC);
// _objectsStatic needs no splicing - it carries no per-scene data at all.
// Every handle in this scaffold is a small hex literal well below 0x691,
// where dynamic (layer/entity) handles start - matching the exact starting
// handle the reference file itself uses for its own first entity, so every
// handle in an exported file stays globally unique ("monomorphic").

final List<String> _headerStaticA = [
    '  0', 'SECTION', '  2', 'HEADER', '  9', '\$ACADVER', '  1', 'AC1015', '  9', '\$ACADMAINTVER',
    ' 70', '6', '  9', '\$DWGCODEPAGE', '  3', 'ANSI_1252', '  9', '\$INSBASE', ' 10', '0.0',
    ' 20', '0.0', ' 30', '0.0', '  9', '\$EXTMIN', ' 10', '1e+20', ' 20', '1e+20',
    ' 30', '1e+20', '  9', '\$EXTMAX', ' 10', '-1e+20', ' 20', '-1e+20', ' 30', '-1e+20',
    '  9', '\$LIMMIN', ' 10', '0.0', ' 20', '0.0', '  9', '\$LIMMAX', ' 10', '420.0',
    ' 20', '297.0', '  9', '\$ORTHOMODE', ' 70', '0', '  9', '\$REGENMODE', ' 70', '1',
    '  9', '\$FILLMODE', ' 70', '1', '  9', '\$QTEXTMODE', ' 70', '0', '  9', '\$MIRRTEXT',
    ' 70', '1', '  9', '\$LTSCALE', ' 40', '1.0', '  9', '\$ATTMODE', ' 70', '1',
    '  9', '\$TEXTSIZE', ' 40', '2.5', '  9', '\$TRACEWID', ' 40', '1.0', '  9', '\$TEXTSTYLE',
    '  7', 'Standard', '  9', '\$CLAYER', '  8', '0', '  9', '\$CELTYPE', '  6', 'ByLayer',
    '  9', '\$CECOLOR', ' 62', '256', '  9', '\$CELTSCALE', ' 40', '1.0', '  9', '\$DISPSILH',
    ' 70', '0', '  9', '\$DIMSCALE', ' 40', '1.0', '  9', '\$DIMASZ', ' 40', '2.5',
    '  9', '\$DIMEXO', ' 40', '0.625', '  9', '\$DIMDLI', ' 40', '3.75', '  9', '\$DIMRND',
    ' 40', '0.0', '  9', '\$DIMDLE', ' 40', '0.0', '  9', '\$DIMEXE', ' 40', '1.25',
    '  9', '\$DIMTP', ' 40', '0.0', '  9', '\$DIMTM', ' 40', '0.0', '  9', '\$DIMTXT',
    ' 40', '2.5', '  9', '\$DIMCEN', ' 40', '2.5', '  9', '\$DIMTSZ', ' 40', '0.0',
    '  9', '\$DIMTOL', ' 70', '0', '  9', '\$DIMLIM', ' 70', '0', '  9', '\$DIMTIH',
    ' 70', '0', '  9', '\$DIMTOH', ' 70', '0', '  9', '\$DIMSE1', ' 70', '0',
    '  9', '\$DIMSE2', ' 70', '0', '  9', '\$DIMTAD', ' 70', '1', '  9', '\$DIMZIN',
    ' 70', '8', '  9', '\$DIMBLK', '  1', '', '  9', '\$DIMASO', ' 70', '1',
    '  9', '\$DIMSHO', ' 70', '1', '  9', '\$DIMPOST', '  1', '', '  9', '\$DIMAPOST',
    '  1', '', '  9', '\$DIMALT', ' 70', '0', '  9', '\$DIMALTD', ' 70', '3',
    '  9', '\$DIMALTF', ' 40', '0.03937007874', '  9', '\$DIMLFAC', ' 40', '1.0', '  9', '\$DIMTOFL',
    ' 70', '1', '  9', '\$DIMTVP', ' 40', '0.0', '  9', '\$DIMTIX', ' 70', '0',
    '  9', '\$DIMSOXD', ' 70', '0', '  9', '\$DIMSAH', ' 70', '0', '  9', '\$DIMBLK1',
    '  1', '', '  9', '\$DIMBLK2', '  1', '', '  9', '\$DIMSTYLE', '  2', 'ISO-25',
    '  9', '\$DIMCLRD', ' 70', '0', '  9', '\$DIMCLRE', ' 70', '0', '  9', '\$DIMCLRT',
    ' 70', '0', '  9', '\$DIMTFAC', ' 40', '1.0', '  9', '\$DIMGAP', ' 40', '0.625',
    '  9', '\$DIMJUST', ' 70', '0', '  9', '\$DIMSD1', ' 70', '0', '  9', '\$DIMSD2',
    ' 70', '0', '  9', '\$DIMTOLJ', ' 70', '0', '  9', '\$DIMTZIN', ' 70', '8',
    '  9', '\$DIMALTZ', ' 70', '0', '  9', '\$DIMALTTZ', ' 70', '0', '  9', '\$DIMUPT',
    ' 70', '0', '  9', '\$DIMDEC', ' 70', '2', '  9', '\$DIMTDEC', ' 70', '2',
    '  9', '\$DIMALTU', ' 70', '2', '  9', '\$DIMALTTD', ' 70', '3', '  9', '\$DIMTXSTY',
    '  7', 'Standard', '  9', '\$DIMAUNIT', ' 70', '0', '  9', '\$DIMADEC', ' 70', '0',
    '  9', '\$DIMALTRND', ' 40', '0.0', '  9', '\$DIMAZIN', ' 70', '0', '  9', '\$DIMDSEP',
    ' 70', '44', '  9', '\$DIMATFIT', ' 70', '3', '  9', '\$DIMFRAC', ' 70', '0',
    '  9', '\$DIMLDRBLK', '  1', '', '  9', '\$DIMLUNIT', ' 70', '2', '  9', '\$DIMLWD',
    ' 70', '-2', '  9', '\$DIMLWE', ' 70', '-2', '  9', '\$DIMTMOVE', ' 70', '0',
    '  9', '\$LUNITS', ' 70', '2', '  9', '\$LUPREC', ' 70', '4', '  9', '\$SKETCHINC',
    ' 40', '1.0', '  9', '\$FILLETRAD', ' 40', '10.0', '  9', '\$AUNITS', ' 70', '0',
    '  9', '\$AUPREC', ' 70', '2', '  9', '\$MENU', '  1', '.', '  9', '\$ELEVATION',
    ' 40', '0.0', '  9', '\$PELEVATION', ' 40', '0.0', '  9', '\$THICKNESS', ' 40', '0.0',
    '  9', '\$LIMCHECK', ' 70', '0', '  9', '\$CHAMFERA', ' 40', '0.0', '  9', '\$CHAMFERB',
    ' 40', '0.0', '  9', '\$CHAMFERC', ' 40', '0.0', '  9', '\$CHAMFERD', ' 40', '0.0',
    '  9', '\$SKPOLY', ' 70', '0', '  9', '\$TDCREATE', ' 40', '2461265.626689815', '  9', '\$TDUCREATE',
    ' 40', '2458532.153996898', '  9', '\$TDUPDATE', ' 40', '2461265.626689815', '  9', '\$TDUUPDATE', ' 40', '2458532.1544311',
    '  9', '\$TDINDWG', ' 40', '0.0', '  9', '\$TDUSRTIMER', ' 40', '0.0', '  9', '\$USRTIMER',
    ' 70', '1', '  9', '\$ANGBASE', ' 50', '0.0', '  9', '\$ANGDIR', ' 70', '0',
    '  9', '\$PDMODE', ' 70', '0', '  9', '\$PDSIZE', ' 40', '0.0', '  9', '\$PLINEWID',
    ' 40', '0.0', '  9', '\$SPLFRAME', ' 70', '0', '  9', '\$SPLINETYPE', ' 70', '6',
    '  9', '\$SPLINESEGS', ' 70', '8', '  9', '\$HANDSEED', '  5', '__HANDSEED__', '  9', '\$SURFTAB1',
    ' 70', '6', '  9', '\$SURFTAB2', ' 70', '6', '  9', '\$SURFTYPE', ' 70', '6',
    '  9', '\$SURFU', ' 70', '6', '  9', '\$SURFV', ' 70', '6', '  9', '\$UCSBASE',
    '  2', '', '  9', '\$UCSNAME', '  2', '', '  9', '\$UCSORG', ' 10', '0.0',
    ' 20', '0.0', ' 30', '0.0', '  9', '\$UCSXDIR', ' 10', '1.0', ' 20', '0.0',
    ' 30', '0.0', '  9', '\$UCSYDIR', ' 10', '0.0', ' 20', '1.0', ' 30', '0.0',
    '  9', '\$UCSORTHOREF', '  2', '', '  9', '\$UCSORTHOVIEW', ' 70', '0', '  9', '\$UCSORGTOP',
    ' 10', '0.0', ' 20', '0.0', ' 30', '0.0', '  9', '\$UCSORGBOTTOM', ' 10', '0.0',
    ' 20', '0.0', ' 30', '0.0', '  9', '\$UCSORGLEFT', ' 10', '0.0', ' 20', '0.0',
    ' 30', '0.0', '  9', '\$UCSORGRIGHT', ' 10', '0.0', ' 20', '0.0', ' 30', '0.0',
    '  9', '\$UCSORGFRONT', ' 10', '0.0', ' 20', '0.0', ' 30', '0.0', '  9', '\$UCSORGBACK',
    ' 10', '0.0', ' 20', '0.0', ' 30', '0.0', '  9', '\$PUCSBASE', '  2', '',
    '  9', '\$PUCSNAME', '  2', '', '  9', '\$PUCSORG', ' 10', '0.0', ' 20', '0.0',
    ' 30', '0.0', '  9', '\$PUCSXDIR', ' 10', '1.0', ' 20', '0.0', ' 30', '0.0',
    '  9', '\$PUCSYDIR', ' 10', '0.0', ' 20', '1.0', ' 30', '0.0', '  9', '\$PUCSORTHOREF',
    '  2', '', '  9', '\$PUCSORTHOVIEW', ' 70', '0', '  9', '\$PUCSORGTOP', ' 10', '0.0',
    ' 20', '0.0', ' 30', '0.0', '  9', '\$PUCSORGBOTTOM', ' 10', '0.0', ' 20', '0.0',
    ' 30', '0.0', '  9', '\$PUCSORGLEFT', ' 10', '0.0', ' 20', '0.0', ' 30', '0.0',
    '  9', '\$PUCSORGRIGHT', ' 10', '0.0', ' 20', '0.0', ' 30', '0.0', '  9', '\$PUCSORGFRONT',
    ' 10', '0.0', ' 20', '0.0', ' 30', '0.0', '  9', '\$PUCSORGBACK', ' 10', '0.0',
    ' 20', '0.0', ' 30', '0.0', '  9', '\$USERI1', ' 70', '0', '  9', '\$USERI2',
    ' 70', '0', '  9', '\$USERI3', ' 70', '0', '  9', '\$USERI4', ' 70', '0',
    '  9', '\$USERI5', ' 70', '0', '  9', '\$USERR1', ' 40', '0.0', '  9', '\$USERR2',
    ' 40', '0.0', '  9', '\$USERR3', ' 40', '0.0', '  9', '\$USERR4', ' 40', '0.0',
    '  9', '\$USERR5', ' 40', '0.0', '  9', '\$WORLDVIEW', ' 70', '1', '  9', '\$SHADEDGE',
    ' 70', '3', '  9', '\$SHADEDIF', ' 70', '70', '  9', '\$TILEMODE', ' 70', '1',
    '  9', '\$MAXACTVP', ' 70', '64', '  9', '\$PINSBASE', ' 10', '0.0', ' 20', '0.0',
    ' 30', '0.0', '  9', '\$PLIMCHECK', ' 70', '0', '  9', '\$PEXTMIN', ' 10', '1e+20',
    ' 20', '1e+20', ' 30', '1e+20', '  9', '\$PEXTMAX', ' 10', '-1e+20', ' 20', '-1e+20',
    ' 30', '-1e+20', '  9', '\$PLIMMIN', ' 10', '0.0', ' 20', '0.0', '  9', '\$PLIMMAX',
    ' 10', '420.0', ' 20', '297.0', '  9', '\$UNITMODE', ' 70', '0', '  9', '\$VISRETAIN',
    ' 70', '1', '  9', '\$PLINEGEN', ' 70', '0', '  9', '\$PSLTSCALE', ' 70', '1',
    '  9', '\$TREEDEPTH', ' 70', '3020', '  9', '\$CMLSTYLE', '  2', 'Standard', '  9', '\$CMLJUST',
    ' 70', '0', '  9', '\$CMLSCALE', ' 40', '20.0', '  9', '\$PROXYGRAPHICS', ' 70', '1',
    '  9', '\$MEASUREMENT', ' 70', '1', '  9', '\$CELWEIGHT', '370', '-1', '  9', '\$ENDCAPS',
    '280', '0', '  9', '\$JOINSTYLE', '280', '0', '  9', '\$LWDISPLAY', '290', '0',
    '  9', '\$INSUNITS', ' 70', '1', '  9', '\$HYPERLINKBASE', '  1', '', '  9', '\$STYLESHEET',
    '  1', '', '  9', '\$XEDIT', '290', '1', '  9', '\$CEPSNTYPE', '380', '0',
    '  9', '\$PSTYLEMODE', '290', '1', '  9', '\$FINGERPRINTGUID', '  2', '{901E6446-C8CA-4381-B5FE-8494D931A798}', '  9', '\$VERSIONGUID',
    '  2', '{4B5A3BC4-57FB-4960-955B-D909E47DC28A}', '  9', '\$EXTNAMES', '290', '1', '  9', '\$PSVPSCALE', ' 40', '0.0',
    '  9', '\$OLESTARTUP', '290', '0', '  0', 'ENDSEC', '  0', 'SECTION', '  2', 'CLASSES',
    '  0', 'CLASS', '  1', 'ACDBDICTIONARYWDFLT', '  2', 'AcDbDictionaryWithDefault', '  3', 'ObjectDBX Classes', ' 90', '0',
    '280', '0', '281', '0', '  0', 'CLASS', '  1', 'SUN', '  2', 'AcDbSun',
    '  3', 'SCENEOE', ' 90', '1153', '280', '0', '281', '0', '  0', 'CLASS',
    '  1', 'VISUALSTYLE', '  2', 'AcDbVisualStyle', '  3', 'ObjectDBX Classes', ' 90', '4095', '280', '0',
    '281', '0', '  0', 'CLASS', '  1', 'MATERIAL', '  2', 'AcDbMaterial', '  3', 'ObjectDBX Classes',
    ' 90', '1153', '280', '0', '281', '0', '  0', 'CLASS', '  1', 'SCALE',
    '  2', 'AcDbScale', '  3', 'ObjectDBX Classes', ' 90', '1153', '280', '0', '281', '0',
    '  0', 'CLASS', '  1', 'TABLESTYLE', '  2', 'AcDbTableStyle', '  3', 'ObjectDBX Classes', ' 90', '4095',
    '280', '0', '281', '0', '  0', 'CLASS', '  1', 'MLEADERSTYLE', '  2', 'AcDbMLeaderStyle',
    '  3', 'ACDB_MLEADERSTYLE_CLASS', ' 90', '4095', '280', '0', '281', '0', '  0', 'CLASS',
    '  1', 'DICTIONARYVAR', '  2', 'AcDbDictionaryVar', '  3', 'ObjectDBX Classes', ' 90', '0', '280', '0',
    '281', '0', '  0', 'CLASS', '  1', 'CELLSTYLEMAP', '  2', 'AcDbCellStyleMap', '  3', 'ObjectDBX Classes',
    ' 90', '1152', '280', '0', '281', '0', '  0', 'CLASS', '  1', 'MENTALRAYRENDERSETTINGS',
    '  2', 'AcDbMentalRayRenderSettings', '  3', 'SCENEOE', ' 90', '1024', '280', '0', '281', '0',
    '  0', 'CLASS', '  1', 'ACDBDETAILVIEWSTYLE', '  2', 'AcDbDetailViewStyle', '  3', 'ObjectDBX Classes', ' 90', '1025',
    '280', '0', '281', '0', '  0', 'CLASS', '  1', 'ACDBSECTIONVIEWSTYLE', '  2', 'AcDbSectionViewStyle',
    '  3', 'ObjectDBX Classes', ' 90', '1025', '280', '0', '281', '0', '  0', 'CLASS',
    '  1', 'RASTERVARIABLES', '  2', 'AcDbRasterVariables', '  3', 'ISM', ' 90', '0', '280', '0',
    '281', '0', '  0', 'CLASS', '  1', 'ACDBPLACEHOLDER', '  2', 'AcDbPlaceHolder', '  3', 'ObjectDBX Classes',
    ' 90', '0', '280', '0', '281', '0', '  0', 'CLASS', '  1', 'LAYOUT',
    '  2', 'AcDbLayout', '  3', 'ObjectDBX Classes', ' 90', '0', '280', '0', '281', '0',
    '  0', 'ENDSEC', '  0', 'SECTION', '  2', 'TABLES', '  0', 'TABLE', '  2', 'VPORT',
    '  5', '8', '330', '0', '100', 'AcDbSymbolTable', ' 70', '1', '  0', 'VPORT',
    '  5', '23', '330', '8', '100', 'AcDbSymbolTableRecord', '100', 'AcDbViewportTableRecord', '  2', '*Active',
    ' 70', '0', ' 10', '0.0', ' 20', '0.0', ' 11', '1.0', ' 21', '1.0',
    ' 12', '0.0', ' 22', '0.0', ' 13', '0.0', ' 23', '0.0', ' 14', '0.5',
    ' 24', '0.5', ' 15', '0.5', ' 25', '0.5', ' 16', '0.0', ' 26', '0.0',
    ' 36', '1.0', ' 17', '0.0', ' 27', '0.0', ' 37', '0.0', ' 40', '1000.0',
    ' 41', '1.34', ' 42', '50.0', ' 43', '0.0', ' 44', '0.0', ' 50', '0.0',
    ' 51', '0.0', ' 71', '0', ' 72', '1000', ' 73', '1', ' 74', '3',
    ' 75', '0', ' 76', '0', ' 77', '0', ' 78', '0', '281', '0',
    ' 65', '0', '146', '0.0', '  0', 'ENDTAB', '  0', 'TABLE', '  2', 'LTYPE',
    '  5', '2', '330', '0', '100', 'AcDbSymbolTable', ' 70', '3', '  0', 'LTYPE',
    '  5', '24', '330', '2', '100', 'AcDbSymbolTableRecord', '100', 'AcDbLinetypeTableRecord', '  2', 'ByBlock',
    ' 70', '0', '  3', '', ' 72', '65', ' 73', '0', ' 40', '0.0',
    '  0', 'LTYPE', '  5', '25', '330', '2', '100', 'AcDbSymbolTableRecord', '100', 'AcDbLinetypeTableRecord',
    '  2', 'ByLayer', ' 70', '0', '  3', '', ' 72', '65', ' 73', '0',
    ' 40', '0.0', '  0', 'LTYPE', '  5', '26', '330', '2', '100', 'AcDbSymbolTableRecord',
    '100', 'AcDbLinetypeTableRecord', '  2', 'Continuous', ' 70', '0', '  3', '', ' 72', '65',
    ' 73', '0', ' 40', '0.0', '  0', 'ENDTAB', '  0', 'TABLE', '  2', 'LAYER',
    '  5', '1', '330', '0', '100', 'AcDbSymbolTable', ' 70',
  ];

final List<String> _headerStaticB = [
    '  0', 'LAYER', '  5', '27', '330', '1', '100', 'AcDbSymbolTableRecord', '100', 'AcDbLayerTableRecord',
    '  2', '0', ' 70', '0', ' 62', '7', '  6', 'Continuous', '370', '-3',
    '390', '13', '  0', 'LAYER', '  5', '28', '330', '1', '100', 'AcDbSymbolTableRecord',
    '100', 'AcDbLayerTableRecord', '  2', 'Defpoints', ' 70', '0', ' 62', '7', '  6', 'Continuous',
    '290', '0', '370', '-3', '390', '13',
  ];

final List<String> _headerStaticC = [
    '  0', 'ENDTAB', '  0', 'TABLE', '  2', 'STYLE', '  5', '5', '330', '0',
    '100', 'AcDbSymbolTable', ' 70', '1', '  0', 'STYLE', '  5', '29', '330', '5',
    '100', 'AcDbSymbolTableRecord', '100', 'AcDbTextStyleTableRecord', '  2', 'Standard', ' 70', '0', ' 40', '0.0',
    ' 41', '1.0', ' 50', '0.0', ' 71', '0', ' 42', '2.5', '  3', 'txt',
    '  4', '', '  0', 'ENDTAB', '  0', 'TABLE', '  2', 'VIEW', '  5', '7',
    '330', '0', '100', 'AcDbSymbolTable', ' 70', '0', '  0', 'ENDTAB', '  0', 'TABLE',
    '  2', 'UCS', '  5', '6', '330', '0', '100', 'AcDbSymbolTable', ' 70', '0',
    '  0', 'ENDTAB', '  0', 'TABLE', '  2', 'APPID', '  5', '3', '330', '0',
    '100', 'AcDbSymbolTable', ' 70', '3', '  0', 'APPID', '  5', '2A', '330', '3',
    '100', 'AcDbSymbolTableRecord', '100', 'AcDbRegAppTableRecord', '  2', 'ACAD', ' 70', '0', '  0', 'APPID',
    '  5', '2F', '330', '3', '100', 'AcDbSymbolTableRecord', '100', 'AcDbRegAppTableRecord', '  2', 'HATCHBACKGROUNDCOLOR',
    ' 70', '0', '  0', 'APPID', '  5', '30', '330', '3', '100', 'AcDbSymbolTableRecord',
    '100', 'AcDbRegAppTableRecord', '  2', 'EZDXF', ' 70', '0', '  0', 'ENDTAB', '  0', 'TABLE',
    '  2', 'DIMSTYLE', '  5', '4', '330', '0', '100', 'AcDbSymbolTable', ' 70', '1',
    '100', 'AcDbDimStyleTable', '  0', 'DIMSTYLE', '105', '2B', '330', '4', '100', 'AcDbSymbolTableRecord',
    '100', 'AcDbDimStyleTableRecord', '  2', 'Standard', ' 70', '0', '  3', '', '  4', '',
    ' 40', '1.0', ' 41', '2.5', ' 42', '0.625', ' 43', '3.75', ' 44', '1.25',
    ' 45', '0.0', ' 46', '0.0', ' 47', '0.0', ' 48', '0.0', '140', '2.5',
    '141', '2.5', '142', '0.0', '143', '0.03937007874', '144', '1.0', '145', '0.0',
    '146', '1.0', '147', '0.625', '148', '0.0', ' 71', '0', ' 72', '0',
    ' 73', '0', ' 74', '0', ' 75', '0', ' 76', '0', ' 77', '1',
    ' 78', '8', ' 79', '3', '170', '0', '171', '3', '172', '1',
    '173', '0', '174', '0', '175', '0', '176', '0', '177', '0',
    '178', '0', '179', '2', '271', '2', '272', '2', '273', '2',
    '274', '3', '275', '0', '276', '0', '277', '2', '278', '44',
    '279', '0', '280', '0', '281', '0', '282', '0', '283', '0',
    '284', '8', '285', '0', '286', '0', '288', '0', '289', '3',
    '371', '-2', '372', '-2', '  0', 'ENDTAB', '  0', 'TABLE', '  2', 'BLOCK_RECORD',
    '  5', '9', '330', '0', '100', 'AcDbSymbolTable', ' 70', '2', '  0', 'BLOCK_RECORD',
    '  5', '17', '330', '9', '100', 'AcDbSymbolTableRecord', '100', 'AcDbBlockTableRecord', '  2', '*Model_Space',
    '340', '1A', '  0', 'BLOCK_RECORD', '  5', '1B', '330', '9', '100', 'AcDbSymbolTableRecord',
    '100', 'AcDbBlockTableRecord', '  2', '*Paper_Space', '340', '1E', '  0', 'ENDTAB', '  0', 'ENDSEC',
    '  0', 'SECTION', '  2', 'BLOCKS', '  0', 'BLOCK', '  5', '18', '330', '17',
    '100', 'AcDbEntity', '  8', '0', '100', 'AcDbBlockBegin', '  2', '*Model_Space', ' 70', '0',
    ' 10', '0.0', ' 20', '0.0', ' 30', '0.0', '  3', '*Model_Space', '  1', '',
    '  0', 'ENDBLK', '  5', '19', '330', '17', '100', 'AcDbEntity', '  8', '0',
    '100', 'AcDbBlockEnd', '  0', 'BLOCK', '  5', '1C', '330', '1B', '100', 'AcDbEntity',
    '  8', '0', '100', 'AcDbBlockBegin', '  2', '*Paper_Space', ' 70', '0', ' 10', '0.0',
    ' 20', '0.0', ' 30', '0.0', '  3', '*Paper_Space', '  1', '', '  0', 'ENDBLK',
    '  5', '1D', '330', '1B', '100', 'AcDbEntity', '  8', '0', '100', 'AcDbBlockEnd',
    '  0', 'ENDSEC',
  ];

final List<String> _objectsStatic = [
    '  0', 'SECTION', '  2', 'OBJECTS', '  0', 'DICTIONARY', '  5', 'A', '330', '0',
    '100', 'AcDbDictionary', '281', '1', '  3', 'ACAD_COLOR', '350', 'B', '  3', 'ACAD_GROUP',
    '350', 'C', '  3', 'ACAD_LAYOUT', '350', 'D', '  3', 'ACAD_MATERIAL', '350', 'E',
    '  3', 'ACAD_MLEADERSTYLE', '350', 'F', '  3', 'ACAD_MLINESTYLE', '350', '10', '  3', 'ACAD_PLOTSETTINGS',
    '350', '11', '  3', 'ACAD_PLOTSTYLENAME', '350', '12', '  3', 'ACAD_SCALELIST', '350', '14',
    '  3', 'ACAD_TABLESTYLE', '350', '15', '  3', 'ACAD_VISUALSTYLE', '350', '16', '  3', 'EZDXF_META',
    '350', '2D', '  0', 'DICTIONARY', '  5', 'B', '330', 'A', '100', 'AcDbDictionary',
    '281', '1', '  0', 'DICTIONARY', '  5', 'C', '330', 'A', '100', 'AcDbDictionary',
    '281', '1', '  0', 'DICTIONARY', '  5', 'D', '330', 'A', '100', 'AcDbDictionary',
    '281', '1', '  3', 'Model', '350', '1A', '  3', 'Layout1', '350', '1E',
    '  0', 'DICTIONARY', '  5', 'E', '330', 'A', '100', 'AcDbDictionary', '281', '1',
    '  3', 'ByBlock', '350', '1F', '  3', 'ByLayer', '350', '20', '  3', 'Global',
    '350', '21', '  0', 'DICTIONARY', '  5', 'F', '330', 'A', '100', 'AcDbDictionary',
    '281', '1', '  3', 'Standard', '350', '2C', '  0', 'DICTIONARY', '  5', '10',
    '330', 'A', '100', 'AcDbDictionary', '281', '1', '  3', 'Standard', '350', '22',
    '  0', 'DICTIONARY', '  5', '11', '330', 'A', '100', 'AcDbDictionary', '281', '1',
    '  0', 'ACDBDICTIONARYWDFLT', '  5', '12', '330', 'A', '100', 'AcDbDictionary', '281', '1',
    '  3', 'Normal', '350', '13', '100', 'AcDbDictionaryWithDefault', '340', '13', '  0', 'ACDBPLACEHOLDER',
    '  5', '13', '330', '12', '  0', 'DICTIONARY', '  5', '14', '330', 'A',
    '100', 'AcDbDictionary', '281', '1', '  0', 'DICTIONARY', '  5', '15', '330', 'A',
    '100', 'AcDbDictionary', '281', '1', '  0', 'DICTIONARY', '  5', '16', '330', 'A',
    '100', 'AcDbDictionary', '281', '1', '  0', 'LAYOUT', '  5', '1A', '330', 'D',
    '100', 'AcDbPlotSettings', '  1', '', '  4', 'A3', '  6', '', ' 40', '7.5',
    ' 41', '20.0', ' 42', '7.5', ' 43', '20.0', ' 44', '420.0', ' 45', '297.0',
    ' 46', '0.0', ' 47', '0.0', ' 48', '0.0', ' 49', '0.0', '140', '0.0',
    '141', '0.0', '142', '1.0', '143', '1.0', ' 70', '1024', ' 72', '1',
    ' 73', '0', ' 74', '5', '  7', '', ' 75', '16', ' 76', '0',
    ' 77', '2', ' 78', '300', '147', '1.0', '148', '0.0', '149', '0.0',
    '100', 'AcDbLayout', '  1', 'Model', ' 70', '1', ' 71', '0', ' 10', '0.0',
    ' 20', '0.0', ' 11', '420.0', ' 21', '297.0', ' 12', '0.0', ' 22', '0.0',
    ' 32', '0.0', ' 14', '1e+20', ' 24', '1e+20', ' 34', '1e+20', ' 15', '-1e+20',
    ' 25', '-1e+20', ' 35', '-1e+20', '146', '0.0', ' 13', '0.0', ' 23', '0.0',
    ' 33', '0.0', ' 16', '1.0', ' 26', '0.0', ' 36', '0.0', ' 17', '0.0',
    ' 27', '1.0', ' 37', '0.0', ' 76', '1', '330', '17', '  0', 'LAYOUT',
    '  5', '1E', '330', 'D', '100', 'AcDbPlotSettings', '  1', '', '  4', 'A3',
    '  6', '', ' 40', '7.5', ' 41', '20.0', ' 42', '7.5', ' 43', '20.0',
    ' 44', '420.0', ' 45', '297.0', ' 46', '0.0', ' 47', '0.0', ' 48', '0.0',
    ' 49', '0.0', '140', '0.0', '141', '0.0', '142', '1.0', '143', '1.0',
    ' 70', '0', ' 72', '1', ' 73', '0', ' 74', '5', '  7', '',
    ' 75', '16', ' 76', '0', ' 77', '2', ' 78', '300', '147', '1.0',
    '148', '0.0', '149', '0.0', '100', 'AcDbLayout', '  1', 'Layout1', ' 70', '1',
    ' 71', '1', ' 10', '0.0', ' 20', '0.0', ' 11', '420.0', ' 21', '297.0',
    ' 12', '0.0', ' 22', '0.0', ' 32', '0.0', ' 14', '1e+20', ' 24', '1e+20',
    ' 34', '1e+20', ' 15', '-1e+20', ' 25', '-1e+20', ' 35', '-1e+20', '146', '0.0',
    ' 13', '0.0', ' 23', '0.0', ' 33', '0.0', ' 16', '1.0', ' 26', '0.0',
    ' 36', '0.0', ' 17', '0.0', ' 27', '1.0', ' 37', '0.0', ' 76', '1',
    '330', '1B', '  0', 'MATERIAL', '  5', '1F', '102', '{ACAD_REACTORS', '330', 'E',
    '102', '}', '330', 'E', '100', 'AcDbMaterial', '  1', 'ByBlock', '  2', '',
    ' 70', '0', ' 40', '1.0', ' 71', '1', ' 41', '1.0', ' 91', '-1023410177',
    ' 42', '1.0', ' 72', '1', '  3', '', ' 73', '1', ' 74', '1',
    ' 75', '1', ' 44', '0.5', ' 73', '0', ' 45', '1.0', ' 46', '1.0',
    ' 77', '1', '  4', '', ' 78', '1', ' 79', '1', '170', '1',
    ' 48', '1.0', '171', '1', '  6', '', '172', '1', '173', '1',
    '174', '1', '140', '1.0', '141', '1.0', '175', '1', '  7', '',
    '176', '1', '177', '1', '178', '1', '143', '1.0', '179', '1',
    '  8', '', '270', '1', '271', '1', '272', '1', '145', '1.0',
    '146', '1.0', '273', '1', '  9', '', '274', '1', '275', '1',
    '276', '1', ' 42', '1.0', ' 72', '1', '  3', '', ' 73', '1',
    ' 74', '1', ' 75', '1', ' 94', '63', '  0', 'MATERIAL', '  5', '20',
    '102', '{ACAD_REACTORS', '330', 'E', '102', '}', '330', 'E', '100', 'AcDbMaterial',
    '  1', 'ByLayer', '  2', '', ' 70', '0', ' 40', '1.0', ' 71', '1',
    ' 41', '1.0', ' 91', '-1023410177', ' 42', '1.0', ' 72', '1', '  3', '',
    ' 73', '1', ' 74', '1', ' 75', '1', ' 44', '0.5', ' 73', '0',
    ' 45', '1.0', ' 46', '1.0', ' 77', '1', '  4', '', ' 78', '1',
    ' 79', '1', '170', '1', ' 48', '1.0', '171', '1', '  6', '',
    '172', '1', '173', '1', '174', '1', '140', '1.0', '141', '1.0',
    '175', '1', '  7', '', '176', '1', '177', '1', '178', '1',
    '143', '1.0', '179', '1', '  8', '', '270', '1', '271', '1',
    '272', '1', '145', '1.0', '146', '1.0', '273', '1', '  9', '',
    '274', '1', '275', '1', '276', '1', ' 42', '1.0', ' 72', '1',
    '  3', '', ' 73', '1', ' 74', '1', ' 75', '1', ' 94', '63',
    '  0', 'MATERIAL', '  5', '21', '102', '{ACAD_REACTORS', '330', 'E', '102', '}',
    '330', 'E', '100', 'AcDbMaterial', '  1', 'Global', '  2', '', ' 70', '0',
    ' 40', '1.0', ' 71', '1', ' 41', '1.0', ' 91', '-1023410177', ' 42', '1.0',
    ' 72', '1', '  3', '', ' 73', '1', ' 74', '1', ' 75', '1',
    ' 44', '0.5', ' 73', '0', ' 45', '1.0', ' 46', '1.0', ' 77', '1',
    '  4', '', ' 78', '1', ' 79', '1', '170', '1', ' 48', '1.0',
    '171', '1', '  6', '', '172', '1', '173', '1', '174', '1',
    '140', '1.0', '141', '1.0', '175', '1', '  7', '', '176', '1',
    '177', '1', '178', '1', '143', '1.0', '179', '1', '  8', '',
    '270', '1', '271', '1', '272', '1', '145', '1.0', '146', '1.0',
    '273', '1', '  9', '', '274', '1', '275', '1', '276', '1',
    ' 42', '1.0', ' 72', '1', '  3', '', ' 73', '1', ' 74', '1',
    ' 75', '1', ' 94', '63', '  0', 'MLINESTYLE', '  5', '22', '102', '{ACAD_REACTORS',
    '330', '10', '102', '}', '330', '10', '100', 'AcDbMlineStyle', '  2', 'Standard',
    ' 70', '0', '  3', '', ' 62', '256', ' 51', '90.0', ' 52', '90.0',
    ' 71', '2', ' 49', '0.5', ' 62', '256', '  6', 'BYLAYER', ' 49', '-0.5',
    ' 62', '256', '  6', 'BYLAYER', '  0', 'MLEADERSTYLE', '  5', '2C', '102', '{ACAD_REACTORS',
    '330', 'F', '102', '}', '330', 'F', '100', 'AcDbMLeaderStyle', '179', '2',
    '170', '2', '171', '1', '172', '0', ' 90', '2', ' 40', '0.0',
    ' 41', '0.0', '173', '1', ' 91', '-1056964608', ' 92', '-2', '290', '1',
    ' 42', '2.0', '291', '1', ' 43', '8.0', '  3', 'Standard', ' 44', '4.0',
    '300', '', '342', '29', '174', '1', '175', '1', '176', '0',
    '178', '1', ' 93', '-1056964608', ' 45', '4.0', '292', '0', '297', '0',
    ' 46', '4.0', ' 94', '-1056964608', ' 47', '1.0', ' 49', '1.0', '140', '1.0',
    '294', '1', '141', '0.0', '177', '0', '142', '1.0', '295', '0',
    '296', '0', '143', '3.75', '271', '0', '272', '9', '273', '9',
    '  0', 'DICTIONARY', '  5', '2D', '330', 'A', '100', 'AcDbDictionary', '280', '1',
    '281', '1', '  3', 'CREATED_BY_EZDXF', '350', '2E', '  3', 'WRITTEN_BY_EZDXF', '350', '31',
    '  0', 'DICTIONARYVAR', '  5', '2E', '330', '2D', '100', 'DictionaryVariables', '280', '0',
    '  1', '1.4.3 @ 2026-08-12T10:02:26.972595+00:00', '  0', 'DICTIONARYVAR', '  5', '31', '330', '2D', '100', 'DictionaryVariables',
    '280', '0', '  1', '1.4.3 @ 2026-08-12T10:02:26.973142+00:00', '  0', 'ENDSEC', '  0', 'EOF',
  ];

/// Serialize a baked Scene into AutoCAD R2000 (AC1015) 3D ASCII DXF format,
/// verified structurally correct against a real ezdxf-generated reference
/// file confirmed to open cleanly in desktop AutoCAD.
String toDxf(
  Scene scene, {
  double scale = metresToInches,
  String mode = 'polyface',
}) {
  if (!scale.isFinite) {
    throw ArgumentError('DXF scale must be finite');
  }
  final surfacePrimitives = scene.surfacePrimitives;
  final layerColors = <String, List<int>>{};
  final layerNames = <String, String>{};
  final usedNames = <String>{'0', 'defpoints'};
  for (final prim in surfacePrimitives) {
    if (prim.indices.isEmpty) continue;
    if (prim.positions.length % 3 != 0 || prim.indices.length % 3 != 0) {
      throw ArgumentError('DXF mesh has incomplete coordinates or triangles');
    }
    final vertCount = prim.positions.length ~/ 3;
    for (int i = 0; i < prim.indices.length; i++) {
      final idx = prim.indices[i];
      if (idx < 0 || idx >= vertCount) {
        throw ArgumentError('DXF mesh index is outside the vertex array');
      }
    }
    final worldPos = worldPositions(prim);
    for (int i = 0; i < worldPos.length; i++) {
      if (!(worldPos[i] * scale).isFinite) {
        throw ArgumentError('DXF mesh coordinates must be finite');
      }
    }
    final rawName = prim.geomName;
    if (layerNames.containsKey(rawName)) continue;
    final rawBytes = _nameToRawBytes(rawName);
    var layerName = _sanitizeLayerNameBytes(rawBytes);
    for (int attempt = 0; !usedNames.add(_layerNameKey(layerName)); attempt++) {
      final suffix =
          '_${_layerNameHash(rawBytes)}${attempt == 0 ? '' : '_$attempt'}';
      layerName = _sanitizeLayerNameBytes(rawBytes, suffix);
    }
    layerNames[rawName] = layerName;
    layerColors.putIfAbsent(layerName, () => getPrimRgb(scene, prim));
  }

  final sortedLayers = layerColors.keys.toList()..sort();

  // Every static handle in _headerStatic*/_objectsStatic is well below
  // 0x691 - starting dynamic handles there (matching the reference file's
  // own first entity handle) keeps every handle in the file globally
  // unique.
  int handleId = 0x691;
  String nextHandle() {
    final h = handleId.toRadixString(16).toUpperCase();
    handleId++;
    return h;
  }

  final lines = <String>[..._headerStaticA];
  // LAYER table record count: built-in "0" + "Defpoints" + this scene's layers.
  lines.add((sortedLayers.length + 2).toString());
  lines.addAll(_headerStaticB);

  for (final lName in sortedLayers) {
    final rgb = layerColors[lName]!;
    final lr = rgb[0];
    final lg = rgb[1];
    final lb = rgb[2];
    final aci = rgbToAci(lr, lg, lb);
    // Group 420 (24-bit true color) is an R2004+ addition - real ezdxf
    // never emits it for an R2000/AC1015 document, so it's dropped here
    // too; ACI (62) is the only color mechanism R2000 actually supports.
    // 370/390 (lineweight, plot style handle) are required on every LAYER
    // record once the drawing uses a Named plot style table - AutoCAD
    // desktop rejects the whole TABLES section ("Did not receive
    // PlotStyleName") if any layer omits them.
    lines.addAll([
      '  0', 'LAYER', '  5', nextHandle(), '330', '1', '100', 'AcDbSymbolTableRecord', '100', 'AcDbLayerTableRecord',
      '  2', lName, ' 70', '0', ' 62', aci.toString(), '  6', 'Continuous', '370', '-3', '390', '13'
    ]);
  }

  lines.addAll(_headerStaticC);
  lines.addAll(['  0', 'SECTION', '  2', 'ENTITIES']);

  for (final prim in surfacePrimitives) {
    final triCount = prim.indices.length ~/ 3;
    if (triCount == 0) continue;
    final layerName = layerNames[prim.geomName]!;

    final rgb = getPrimRgb(scene, prim);
    final aci = rgbToAci(rgb[0], rgb[1], rgb[2]);

    // Polyface counts (71/72) and vertex indices (71-74) are signed
    // 16-bit fields. Larger meshes use independent 3DFACE triangles.
    final positions = worldPositions(prim);
    final vCount = positions.length ~/ 3;
    if (mode == 'polyface' && vCount <= 32767 && triCount <= 32767) {
      // Structure verified against real ezdxf's own render_polyface()
      // output byte-for-byte, not guessed: face-record VERTEX entries
      // carry a color (62) and dummy 0/0/0 coordinates but NOT the
      // AcDbVertex subclass marker that point-vertex entries have, and
      // SEQEND's owner (330) is the POLYLINE's own handle, not
      // Model_Space's - both were wrong here before and are exactly why
      // AutoCAD desktop rejected polyface-mode output while accepting
      // 3dface-mode output using the same scaffold.
      final polylineHandle = nextHandle();
      lines.addAll([
        '  0', 'POLYLINE', '  5', polylineHandle, '330', '17', '100', 'AcDbEntity', '  8', layerName,
        ' 62', aci.toString(), '100', 'AcDbPolyFaceMesh', ' 66', '1',
        ' 10', '0.0', ' 20', '0.0', ' 30', '0.0',
        ' 70', '64', ' 71', vCount.toString(), ' 72', triCount.toString()
      ]);
      for (int i = 0; i < vCount; i++) {
        final vx = (positions[i * 3] * scale).toStringAsFixed(6);
        final vy = (positions[i * 3 + 1] * scale).toStringAsFixed(6);
        final vz = (positions[i * 3 + 2] * scale).toStringAsFixed(6);
        lines.addAll([
          '  0', 'VERTEX', '  5', nextHandle(), '330', '17', '100', 'AcDbEntity', '  8', layerName,
          '100', 'AcDbVertex', '100', 'AcDbPolyFaceMeshVertex',
          ' 10', vx, ' 20', vy, ' 30', vz, ' 70', '192'
        ]);
      }
      for (int i = 0; i < triCount; i++) {
        final idx0 = prim.indices[i * 3] + 1;
        final idx1 = prim.indices[i * 3 + 1] + 1;
        final idx2 = prim.indices[i * 3 + 2] + 1;
        lines.addAll([
          '  0', 'VERTEX', '  5', nextHandle(), '330', '17', '100', 'AcDbEntity', '  8', layerName,
          ' 62', aci.toString(), '100', 'AcDbFaceRecord',
          ' 10', '0.0', ' 20', '0.0', ' 30', '0.0', ' 70', '128',
          ' 71', idx0.toString(), ' 72', idx1.toString(), ' 73', idx2.toString()
        ]);
      }
      lines.addAll(['  0', 'SEQEND', '  5', nextHandle(), '330', polylineHandle, '100', 'AcDbEntity', '  8', layerName]);
    } else {
      for (int i = 0; i < triCount; i++) {
        final i0 = prim.indices[i * 3];
        final i1 = prim.indices[i * 3 + 1];
        final i2 = prim.indices[i * 3 + 2];

        final v0x = (positions[i0 * 3] * scale).toStringAsFixed(6);
        final v0y = (positions[i0 * 3 + 1] * scale).toStringAsFixed(6);
        final v0z = (positions[i0 * 3 + 2] * scale).toStringAsFixed(6);

        final v1x = (positions[i1 * 3] * scale).toStringAsFixed(6);
        final v1y = (positions[i1 * 3 + 1] * scale).toStringAsFixed(6);
        final v1z = (positions[i1 * 3 + 2] * scale).toStringAsFixed(6);

        final v2x = (positions[i2 * 3] * scale).toStringAsFixed(6);
        final v2y = (positions[i2 * 3 + 1] * scale).toStringAsFixed(6);
        final v2z = (positions[i2 * 3 + 2] * scale).toStringAsFixed(6);

        lines.addAll([
          '  0', '3DFACE', '  5', nextHandle(), '330', '17', '100', 'AcDbEntity', '  8', layerName,
          ' 62', aci.toString(), '100', 'AcDbFace',
          ' 10', v0x, ' 20', v0y, ' 30', v0z,
          ' 11', v1x, ' 21', v1y, ' 31', v1z,
          ' 12', v2x, ' 22', v2y, ' 32', v2z,
          ' 13', v2x, ' 23', v2y, ' 33', v2z
        ]);
      }
    }
  }

  lines.addAll(['  0', 'ENDSEC']);
  lines.addAll(_objectsStatic);

  // Enforce Windows CRLF (\r\n) line endings!
  final text = lines.join('\r\n') + '\r\n';
  return text.replaceAll('__HANDSEED__', (handleId + 0x10).toRadixString(16).toUpperCase());
}

void exportDxf(
  Scene scene,
  String outputPath, {
  double scale = metresToInches,
  String mode = 'polyface',
}) {
  final text = toDxf(scene, scale: scale, mode: mode);
  final file = File(outputPath);
  file.parent.createSync(recursive: true);
  file.writeAsStringSync(text);
}
