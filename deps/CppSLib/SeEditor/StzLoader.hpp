#pragma once

#include <array>
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace SeEditor::Stz {

struct StzEntry
{
    std::uint32_t Offset = 0;
    std::uint32_t UncompressedSize = 0;
    std::uint32_t CompressedSize = 0;
    bool operator==(StzEntry const&) const = default;
};

struct StzPayload
{
    std::uint32_t HeaderSize = 0;
    std::uint32_t OriginalHeaderSize = 0;

    // Preserve original layout gaps to rebuild without hardcoded alignment.
    std::uint32_t GapAB = 0;         // bytes between end of compressed A and start of compressed B
    std::uint32_t TrailerPad = 0;    // bytes after compressed B to end of file

    // Which entry indexes correspond to stream A/B in this file.
    std::uint32_t StreamAIndex = 0;
    std::uint32_t StreamBIndex = 1;

    std::uint32_t StreamAOffset = 0;
    std::uint32_t StreamADecompressedSize = 0;
    std::uint32_t StreamACompressedSize = 0;

    std::uint32_t StreamBOffset = 0;
    std::uint32_t StreamBDecompressedSize = 0;
    std::uint32_t StreamBCompressedSize = 0;

    std::array<StzEntry, 6> Entries{};
    std::array<StzEntry, 6> OriginalEntries{};
    std::vector<std::uint8_t> OriginalBytes;
    std::vector<std::uint8_t> OriginalStreamA;
    std::vector<std::uint8_t> OriginalStreamB;
    std::vector<std::uint8_t> StreamA;
    std::vector<std::uint8_t> StreamB;
};

// Load an STZ container, decompressing the first two streams (SIF + relocations).
// On failure, returns false and fills |error|.
bool LoadStzFile(std::filesystem::path const& path, StzPayload& outPayload, std::string& error);

// Same as LoadStzFile for a file that is already in memory.
bool LoadStzBytes(std::vector<std::uint8_t> bytes, StzPayload& outPayload, std::string& error);

// Build a new STZ file from the provided payload. Streams are recompressed with zlib.
// Returns an empty vector on failure and fills |error|.
std::vector<std::uint8_t> BuildStzBytes(StzPayload const& payload, std::string& error);

} // namespace SeEditor::Stz
