import 'dart:io';

import 'package:openskp/openskp.dart';

// Pass a different .skp path as the first argument to inspect another model.
void main(List<String> args) {
  // Default: the sample next to the web viewer, relative to examples/dart.
  final input = args.isNotEmpty
      ? args.first
      : '../web-viewer/samples/chair_and_table.skp';
  final output = input.replaceFirst(RegExp(r'\.skp$'), '.glb');

  final file = SkpFile.fromBuffer(File(input).readAsBytesSync());
  final model = file.parse();

  print('SketchUp version: ${model.version}');
  print('Component definitions: ${model.definitions.length}');
  print('Tags (layers): ${model.layers.length}');
  print('Materials: ${model.materials.length}');

  // model.root.instances holds what is placed directly in the model.
  print('Top-level components:');
  for (final instance in model.root.instances) {
    final definition = model.definitions[instance.refIdx];
    final name = instance.name.isNotEmpty
        ? instance.name
        : definition?.name ?? '';
    print(' - ${name.isNotEmpty ? name : '(unnamed)'}');
  }

  exportGlb(file.buildScene(), output);
  print('Wrote ${output.split(Platform.pathSeparator).last}');
}
