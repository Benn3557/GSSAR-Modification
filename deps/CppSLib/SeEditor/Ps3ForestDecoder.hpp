#pragma once

#include "Forest/ForestTypes.hpp"

#include <SlLib/Math/Vector.hpp>

#include <cstdint>
#include <memory>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace SeEditor::Ps3ForestDecoder {

struct Vertex
{
    SlLib::Math::Vector3 Pos{};
    SlLib::Math::Vector3 Normal{};
    SlLib::Math::Vector2 Uv{};
};

struct Mesh
{
    std::string Name;
    std::string ForestName;
    int TreeIndex = -1;
    int BranchIndex = -1;
    int MeshIndex = -1;
    int PrimitiveIndex = -1;
    std::uint32_t MaterialHintRaw = 0;
    std::uint32_t MaterialRaw = 0;
    std::uint32_t MaterialAltRaw = 0;
    std::shared_ptr<SeEditor::Forest::SuRenderMaterial> Material;
    std::vector<Vertex> Vertices;
    std::vector<std::uint32_t> Indices;
};

bool DecodeTrackMeshes(std::span<const std::uint8_t> cpuData,
                       std::span<const std::uint8_t> gpuData,
                       std::vector<Mesh>& outputs,
                       std::string_view preferredForestName = "track.forest",
                       bool decodeAllForests = false,
                       std::span<const std::uint32_t> relocationOffsets = {});

} // namespace SeEditor::Ps3ForestDecoder
