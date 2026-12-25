#pragma once
// PTEX: the texture pack at the start of the frontend STZ resources (fe_track_select_*.stz, fe_shopping_*.stz, Loading/*.stz ...).
//   header words [0]'PTEX' [1]size [2]size2 [3]endian [4]entryCount [5]textureCount [6]offset
//   entries from 0x1c, 40 bytes each: key hash + 8 floats (UV corners) + texture index, then the (offset,size) table of the embedded DDS chunks.
#include "Image.hpp"

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

namespace SeEditor::TrackStudio {

struct PtexTexture
{
    std::size_t Magic = 0;   // offset of "DDS "
    std::size_t Data = 0;    // first block (Magic + 128)
    int W = 0, H = 0;
    std::string FourCC;      // DXT1 / DXT3 / DXT5
};

struct PtexEntry
{
    std::size_t Offset = 0;
    std::uint32_t Key = 0;
    float Uv[8] = {};
    std::uint32_t Tex = 0;
};

struct PtexInfo
{
    std::vector<PtexTexture> Textures;
    std::vector<PtexEntry> Entries;
    std::size_t EntriesEnd = 0;
    std::size_t FirstChunk = 0;
};

using Bytes = std::vector<std::uint8_t>;

std::vector<PtexTexture> ListTextures(Bytes const& data);
PtexInfo ParsePtex(Bytes const& data);

/// pixel region of texture `tex` as RGBA (DXT1/3/5)
Rgba DecodeRect(Bytes const& data, int tex, RectI r);
/// writes `img` at (x,y) of DXT1/DXT3 texture `tex` (origin must be 4-aligned; size is rounded up to whole blocks). `clear` blanks a rectangle first.
void EncodeRect(Bytes& data, int tex, int x, int y, Rgba const& img, std::optional<RectI> clear = std::nullopt);

struct NewPtexEntry
{
    std::uint32_t Key = 0;
    int Tex = 0;
    RectI Rect;   // pixels inside the texture
};
/// Inserts entries behind the existing entry table. Returns the number of bytes the resource grew by (40 per entry); `data` is updated in place
/// (header sizes, texture table offsets). The caller shifts the relocation list with ShiftPtexRelocations().
std::size_t AddEntries(Bytes& data, std::vector<NewPtexEntry> const& list);
/// PTEX relocation entries (stream B, first OLER block) at or behind `threshold` move by `delta`
void ShiftPtexRelocations(Bytes& oler, std::size_t delta, std::uint32_t threshold);

/// largest empty (block aligned) rectangles of a texture, biggest first. Empty = alpha 0 (DXT3) / black (DXT1).
std::vector<RectI> FindFreeRects(Bytes const& data, int tex, int maxCount = 6);

} // namespace SeEditor::TrackStudio
