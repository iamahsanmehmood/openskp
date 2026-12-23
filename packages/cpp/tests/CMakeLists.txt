include(GoogleTest)

set(
  OPENSKP_TEST_SOURCES
  annotation_materials_test.cpp
  blank_document_test.cpp
  classic_instance_attrs_test.cpp
  classic_instance_paint_test.cpp
  codegen_test.cpp
  create_non_finite_test.cpp
  create_test.cpp
  dae_kmz_export_test.cpp
  io_fidelity_test.cpp
  native_compatibility_test.cpp
  damaged_file_errors_test.cpp
  dxf_export_test.cpp
  dxf_unicode_safety_test.cpp
  edit_test.cpp
  face_attribute_dictionaries_test.cpp
  face_instance_hidden_test.cpp
  geometry_test.cpp
  hard_edge_normals_test.cpp
  ifc_conformance_and_curves_test.cpp
  ifc_export_test.cpp
  arc_curves_test.cpp
  attribute_string_whitespace_test.cpp
  definition_and_model_attribute_dictionaries_test.cpp
  definition_is_group_test.cpp
  instance_scale_term_test.cpp
  legacy_scenes_test.cpp
  legacy_styles_test.cpp
  legacy_text_arrows_test.cpp
  legacy_textured_colorize_test.cpp
  legacy_empty_model_test.cpp
  legacy_def_backref_test.cpp
  legacy_image_guid_and_def_count_test.cpp
  scene_without_camera_test.cpp
  scene_capture_flags_test.cpp
  shadow_info_test.cpp
  scene_hidden_entities_test.cpp
  scene_pages_test.cpp
  scene_hidden_and_back_uv_test.cpp
  instanced_scene_test.cpp
  json_export_test.cpp
  edge_casts_shadows_test.cpp
  edge_layer_test.cpp
  layer_hidden_test.cpp
  legacy_anchored_texts_test.cpp
  legacy_dimension_paths_test.cpp
  legacy_layer_anchor_def_count_test.cpp
  legacy_leaderless_text_and_edge_refs_test.cpp
  legacy_recursion_limit_test.cpp
  legacy_unread_root_entities_test.cpp
  legacy_dimension_geometry_test.cpp
  legacy_single_material_test.cpp
  legacy_tag_line_styles_test.cpp
  legacy_zero_material_custom_layer_test.cpp
  legacy_v20_filler_test.cpp
  legacy_v20_test.cpp
  legacy_v345_def_thumbnail_test.cpp
  legacy_v3_format_test.cpp
  legacy_v4_v5_v2019_test.cpp
  legacy_v6_attribute_trailer_test.cpp
  loose_edge_curves_test.cpp
  lowlevel_test.cpp
  material_color_alpha_test.cpp
  meta_units_test.cpp
  model_face_colors_test.cpp
  obj_export_test.cpp
  obj_material_names_test.cpp
  observability_test.cpp
  same_size_textures_test.cpp
  pages_dimensions_test.cpp
  parser_limits_test.cpp
  parser_test.cpp
  per_mesh_origin_test.cpp
  ply_export_test.cpp
  polyline_speed_test.cpp
  scene_test.cpp
  stl_export_test.cpp
  text_label_leaders_test.cpp
  texture_test.cpp
  triangulator_test.cpp
  unpainted_face_colors_test.cpp
  units_options_test.cpp
  vff_layer_hidden_test.cpp
  vff_layer_materials_test.cpp
  xml_entities_test.cpp
  wrapped_tlv_test.cpp
  zip_entry_size_cap_test.cpp
)

if(OPENSKP_ENABLE_GLTF)
  list(
    APPEND OPENSKP_TEST_SOURCES
    colorized_textures_glb_test.cpp
    glb_test.cpp
    glb_textures_test.cpp
    inherited_texture_test.cpp
    instanced_glb_test.cpp
    original_textures_test.cpp
  )
endif()

if(OPENSKP_ENABLE_FRAGMENTS)
  list(
    APPEND OPENSKP_TEST_SOURCES
    fragments_export_test.cpp
    no_stderr_output_test.cpp
  )
endif()

add_executable(openskp_tests ${OPENSKP_TEST_SOURCES})
set_target_properties(openskp_tests PROPERTIES UNITY_BUILD OFF)

target_link_libraries(openskp_tests PRIVATE OpenSkp::OpenSkp GTest::gtest_main)

target_include_directories(
  openskp_tests
  PRIVATE
    ${PROJECT_SOURCE_DIR}/src
    ${PROJECT_SOURCE_DIR}/third_party/stb
    ${OPENSKP_MINIZ_INCLUDE_DIR}
    ${miniz_SOURCE_DIR}
)
if(OPENSKP_ENABLE_GLTF)
  target_include_directories(openskp_tests SYSTEM PRIVATE ${tinygltf_SOURCE_DIR})
endif()
if(OPENSKP_ENABLE_FRAGMENTS)
  target_include_directories(openskp_tests SYSTEM PRIVATE ${flatbuffers_SOURCE_DIR}/include)
endif()

target_compile_definitions(
  openskp_tests
  PRIVATE
    OPENSKP_FIXTURES="${CMAKE_CURRENT_SOURCE_DIR}/fixtures"
    OPENSKP_PKG_ROOT="${PROJECT_SOURCE_DIR}"
)

gtest_discover_tests(openskp_tests)
