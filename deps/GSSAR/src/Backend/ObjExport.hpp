#pragma once
// Exports single objects of the forest hierarchy (one tree, or one branch of a tree) as Wavefront OBJ + MTL with the
// textures they use as PNG, and single textures as DDS / PNG. Everything lands in a folder per export, so nothing
// needs a file dialog and nothing is written outside GSSAR's own export folder.
#include "Backend/TrackScene.hpp"

#include <filesystem>

namespace GSSAR::Backend {

struct ExportResult
{
    bool Ok = false;
    std::filesystem::path Path;      // the exported file (obj / dds / png) or the folder for batch exports
    int Triangles = 0;
    int Textures = 0;
    std::string Error;
};

// branch < 0 exports the whole tree.
ExportResult ExportObject(TrackScene const& scene, int forestIndex, int tree, int branch, std::filesystem::path const& baseDir,
                          LogFn const& log);
// Whole tree as a binary glTF: skinned mesh, skeleton, textures and every decoded animation of the tree (30 fps).
ExportResult ExportObjectGlb(TrackScene const& scene, int forestIndex, int tree, std::filesystem::path const& file, LogFn const& log);
ExportResult ExportTexture(TrackScene const& scene, int textureIndex, std::filesystem::path const& dir, bool png);
ExportResult ExportAllTexturesPng(TrackScene const& scene, std::filesystem::path const& dir, LogFn const& log);

// Bounding box of an object's triangles (world space); false when it has none.
bool ObjectBounds(TrackScene const& scene, int forestIndex, std::uint32_t indexStart, std::uint32_t indexCount, Vec3& outMin,
                  Vec3& outMax);

} // namespace GSSAR::Backend
