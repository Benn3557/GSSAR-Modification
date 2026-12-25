#include "Backend/Surfaces.hpp"

#include "SlLib/Utilities/SlUtil.hpp"

#include <algorithm>
#include <cstdio>
#include <string_view>
#include <unordered_map>

namespace GSSAR::Backend {

namespace {

constexpr char const* kNames[] = {
#include "Backend/SurfaceNames.inc"
};

struct Entry
{
    SurfaceCategory Category;
    std::string_view Name;
};

std::unordered_map<std::uint32_t, Entry> const& Table()
{
    static const auto table = [] {
        std::unordered_map<std::uint32_t, Entry> out;
        for (char const* raw : kNames)
        {
            std::string_view name{raw};
            SurfaceCategory c = SurfaceCategory::Other;
            if (name.rfind("track_", 0) == 0) c = SurfaceCategory::Track;
            else if (name.rfind("offtrack_", 0) == 0) c = SurfaceCategory::Offtrack;
            else if (name.rfind("barrier", 0) == 0) c = SurfaceCategory::Barrier;
            out.emplace(static_cast<std::uint32_t>(SlLib::Utilities::sumoHash(name)), Entry{c, name});
        }
        return out;
    }();
    return table;
}

std::uint32_t Scramble(std::uint32_t v)
{
    v ^= v >> 16;
    v *= 0x7feb352dU;
    v ^= v >> 15;
    v *= 0x846ca68bU;
    v ^= v >> 16;
    return v;
}

} // namespace

SurfaceCategory CategoryOf(std::uint32_t h)
{
    auto it = Table().find(h);
    return it == Table().end() ? SurfaceCategory::Other : it->second.Category;
}

std::array<float, 3> ColorOf(std::uint32_t h)
{
    switch (CategoryOf(h))
    {
    case SurfaceCategory::Track: return {0.25f, 0.45f, 1.0f};
    case SurfaceCategory::Offtrack: return {1.0f, 0.22f, 0.22f};
    case SurfaceCategory::Barrier: return {1.0f, 0.90f, 0.15f};
    default: break;
    }
    std::uint32_t mixed = Scramble(h ^ 0xA53C9E1FU);
    float blend = static_cast<float>((mixed >> 8) & 0xFF) / 255.0f;
    float brightness = 0.65f + 0.35f * (static_cast<float>((mixed >> 24) & 0xFF) / 255.0f);
    std::array<float, 3> g{0.20f, 0.85f, 0.35f}, p{0.78f, 0.30f, 0.90f}, c{};
    for (int i = 0; i < 3; ++i)
        c[i] = std::clamp((g[i] + (p[i] - g[i]) * blend) * brightness, 0.0f, 1.0f);
    return c;
}

std::string NameOf(std::uint32_t h)
{
    auto it = Table().find(h);
    if (it != Table().end())
        return std::string(it->second.Name);
    char buf[16];
    std::snprintf(buf, sizeof(buf), "0x%08X", h);
    return buf;
}

} // namespace GSSAR::Backend
