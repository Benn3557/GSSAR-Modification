#pragma once
// FE text table: the TEXT block at the end of the frontend resources (fe_track_select_*.stz, Loading/*.stz, TrackIntro/*.stz ...).
//   +0x00 'TEXT'  +0x04 total size (64 aligned)  +0x08 used bytes (from +0x10)  +0x0c 0x44332211  +0x18 count
//   +0x1c count x (key hash, string offset) sorted by hash; offsets are relative to +0x10; the string pool follows the table.
// This is NOT the SIF "TextPack" (index based string list) the SIF viewer edits - it is keyed by hash, like TRACK_SEASIDEHILL_EASY.
#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace SeEditor::TrackStudio {

struct FeTextTable
{
    std::size_t At = 0;
    std::uint32_t Total = 0, Used = 0;
    std::map<std::uint32_t, std::string> Strings;   // key hash -> text
    std::size_t PoolFirstOffset = 0;
};

/// offset of the TEXT block (it ends exactly at the end of the buffer) or npos
std::size_t FindFeText(std::vector<std::uint8_t> const& data);
FeTextTable ParseFeText(std::vector<std::uint8_t> const& data, std::size_t at);
/// hash of a text key name as the game computes it (sumo hash of the upper case name, e.g. "TRACK_SEASIDEHILL_EASY")
std::uint32_t FeKey(std::string const& name);

/// Sets / adds strings (existing keys are replaced, new ones inserted in sorted position) and rebuilds the block; it grows when it has to.
/// Keys: either a name (hashed) or "0x1234ABCD".
void SetFeTexts(std::vector<std::uint8_t>& data, std::map<std::string, std::string> const& changes);
void SetFeTextsByHash(std::vector<std::uint8_t>& data, std::map<std::uint32_t, std::string> const& changes);

} // namespace SeEditor::TrackStudio
