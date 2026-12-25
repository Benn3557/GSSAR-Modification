#pragma once
// ASRT characters (localcharacters/<name>): skeletons, skinned / rigid models and animations, converted for the Unity export.
#include "Backend/AsrtSpc.hpp"
#include "Backend/AsrtToc.hpp"

#include <array>
#include <functional>
#include <string>
#include <vector>

namespace GSSAR::Backend {

using LogFn2 = std::function<void(std::string const&)>;

namespace SpcType2
{
constexpr int SlSkeleton = 0x00b85a11;
constexpr int SlAnim = 0x0a8f3129;
}

struct AsrtJoint
{
    std::string Name;
    int Parent = -1;
    float Rot[4]{0, 0, 0, 1};   // xyzw
    float Trans[3]{};
    float Scale[3]{1, 1, 1};
    std::array<float, 16> BindPose{};   // world, row-major row-vector convention
};

struct AsrtSkeleton
{
    std::string Name;
    int Id = 0;
    std::vector<AsrtJoint> Joints;
    std::vector<std::string> Attributes;
};

struct AsrtAnim
{
    std::string Name;
    int SkeletonId = 0;
    float FrameRate = 30, Time = 0;
    int Frames = 0, Bones = 0;
    std::vector<float> Samples;          // Frames x Bones x (T(3) R(xyzw) S(3)), local, unscaled game units
};

bool DecodeAsrtAnim(SpcFile const& spc, SpcChunk const& chunk, AsrtSkeleton const& sk, AsrtAnim& out, std::string& error);

bool ParseAsrtSkeleton(SpcFile const& spc, SpcChunk const& chunk, AsrtSkeleton& out, std::string& error);

// Research helper for the probe tool (what: skeletons | models | anims).
void DumpAsrtCharacter(AsrtToc const& toc, std::string const& character, std::string const& what, LogFn2 const& log);

} // namespace GSSAR::Backend
