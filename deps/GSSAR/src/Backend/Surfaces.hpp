#pragma once
// Collision surface classification (same name table and category colours the CppSLib editor used).
#include <array>
#include <cstdint>
#include <string>

namespace GSSAR::Backend {

enum class SurfaceCategory : std::uint8_t { Track = 0, Offtrack = 1, Barrier = 2, Other = 3 };

SurfaceCategory CategoryOf(std::uint32_t surfaceHash);
std::array<float, 3> ColorOf(std::uint32_t surfaceHash);
// Name of a known surface hash, or "0x........" when unknown.
std::string NameOf(std::uint32_t surfaceHash);

} // namespace GSSAR::Backend
