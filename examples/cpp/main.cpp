#include <exception>
#include <filesystem>
#include <iostream>

#include <openskp/openskp.hpp>

int main(int argc, char* argv[]) {
  if (argc != 2) {
    std::cerr << "Usage: skp_to_glb <model.skp>\n";
    return 2;
  }

  try {
    const std::filesystem::path input(argv[1]);
    auto output = input;
    output.replace_extension(".glb");
    if (std::filesystem::exists(std::filesystem::symlink_status(output))) {
      std::cerr << "Output already exists: " << output << '\n';
      return 1;
    }

    const auto file = openskp::SkpFile::open(input);
    const auto model = file.parse();
    std::cout << "SketchUp version: " << model.version << '\n'
              << "Definitions: " << model.definitions.size() << '\n'
              << "Tags: " << model.layers.size() << '\n'
              << "Materials: " << model.materials.size() << '\n'
              << "Top-level instances:\n";
    for (const auto& instance : model.root().instances) {
      std::cout << "  " << instance.name << '\n';
    }

    openskp::export_glb(file.build_scene(), output);
    std::cout << "Wrote " << output.filename().string() << '\n';
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
