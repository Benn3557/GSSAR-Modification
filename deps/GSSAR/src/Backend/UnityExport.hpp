#pragma once
// "Export to Unity": writes a scene (track, racer, prop set) as a folder that the SASR Unity package imports - see
// Unity/Assets/SASR/Editor/SasrImporter.cs. Nothing is converted to Unity's conventions here (no axis flip, no winding change): the
// folder holds the game's data as it is, the importer does the conversion, and the exporter of the Unity package undoes it.
//
//   scene.json             everything that is not bulk data (hierarchies, materials, lights, cameras, animation headers, locators,
//                          triggers, navigation, surface list, texture list)
//   bin/f<F>_t<T>.mesh     one mesh per tree: vertices, sub meshes, optional skin        (see SasrBinary in the importer)
//   bin/f<F>_t<T>_a<I>.anim  one decoded animation: per frame and bone T(3) R(4) S(3) + visibility
//   bin/collision.bin      collision triangles with a surface hash each
//   textures/t<N>.png      every decodable texture
#include "Backend/TrackScene.hpp"

#include <filesystem>
#include <string>

namespace GSSAR::Backend {

struct UnityExportResult
{
    bool Ok = false;
    std::filesystem::path Folder;
    int Trees = 0, Animations = 0, Textures = 0, Locators = 0, Triggers = 0;
    std::string Error;
};

// `folder` is created (and reused when it exists); files in it are overwritten.
UnityExportResult ExportSceneToUnity(TrackScene const& scene, std::string const& kind, std::filesystem::path const& folder, LogFn const& log);

} // namespace GSSAR::Backend
