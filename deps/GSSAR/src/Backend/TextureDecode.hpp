#pragma once
// DDS -> RGBA8 (top mip only) for the texture previews and PNG export. Supports the formats the game data uses:
// DXT1 / DXT3 / DXT5 and uncompressed 32-bit.
#include <cstdint>
#include <string>
#include <vector>

namespace GSSAR::Backend {

struct ImageRgba
{
    int Width = 0;
    int Height = 0;
    std::vector<std::uint8_t> Pixels;   // Width * Height * 4, R G B A, straight alpha, top row first
};

bool DecodeDds(std::vector<std::uint8_t> const& dds, ImageRgba& out, std::string& error);
std::vector<std::uint8_t> EncodePng(ImageRgba const& image);

} // namespace GSSAR::Backend
