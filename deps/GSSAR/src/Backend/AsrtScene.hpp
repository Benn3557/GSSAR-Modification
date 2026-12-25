#pragma once
// Converts an ASRT level (levels/<name>/<name>.cpu.spc + .gpu.spc + .navpc from GameAssets.toc) into a TrackScene in
// memory, so it can be opened in the workspace like any SASR track. Geometry, placed instances, collision and the
// navigation are converted; materials / textures are matched by their samplers for now.
#include "Backend/AsrtToc.hpp"
#include "Backend/TrackScene.hpp"

#include <memory>
#include <string>

namespace GSSAR::Backend {

struct AsrtOptions
{
    float Scale = 2.8f;            // ASRT -> SASR world scale (the Seasonal Shrines port ran at 2.8)
    bool Seasons = false;          // false: leave out the autumn / summer variants (they overlay the spring set)
    bool Collision = true;
    bool Navigation = true;
    bool Shadows = false;          // se_entityshadow_* models (only drawn as shadow volumes in the game)
};

std::unique_ptr<TrackScene> LoadAsrtScene(AsrtToc const& toc, std::string const& level, AsrtOptions const& options,
                                          LogFn const& log, std::string& error);

// A racer of the ASRT toc (localcharacters/<name>): skeleton trees with rigid / skinned models, for the Unity export.
std::unique_ptr<TrackScene> LoadAsrtCharacterScene(AsrtToc const& toc, std::string const& character, AsrtOptions const& options, LogFn const& log,
                                                   std::string& error);

// Research helper for the probe tool: models / materials / samplers of a level.
void DumpAsrtLevel(AsrtToc const& toc, std::string const& level, std::string const& what, LogFn const& log);

} // namespace GSSAR::Backend
