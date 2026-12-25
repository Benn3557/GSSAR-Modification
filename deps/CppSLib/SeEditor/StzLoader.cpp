#include "StzLoader.hpp"

#include <cstring>
#include <fstream>
#include <iterator>
#include <limits>
#include <string>
#include <iostream>
#include <iomanip>
#include <zlib.h>

namespace SeEditor::Stz {
namespace {

constexpr std::size_t kEntryCount = 6;

std::size_t Align(std::size_t value, std::size_t alignment)
{
    if (alignment == 0)
        return value;
    std::size_t mask = alignment - 1;
    return (value + mask) & ~mask;
}

bool DecompressEntry(const StzEntry& entry,
                     const std::vector<std::uint8_t>& fileBytes,
                     std::vector<std::uint8_t>& out,
                     std::string& error,
                     int index)
{
    if (entry.CompressedSize == 0 || entry.UncompressedSize == 0)
    {
        out.clear();
        return true;
    }

    std::size_t end = static_cast<std::size_t>(entry.Offset) + static_cast<std::size_t>(entry.CompressedSize);
    if (end > fileBytes.size())
    {
        error = "STZ entry " + std::to_string(index) + " range exceeds file size.";
        return false;
    }

    out.resize(entry.UncompressedSize);
    uLongf destLen = entry.UncompressedSize;
    int res = uncompress(reinterpret_cast<Bytef*>(out.data()), &destLen,
                         reinterpret_cast<Bytef const*>(fileBytes.data() + entry.Offset),
                         entry.CompressedSize);
    if (res != Z_OK)
    {
        error = "STZ entry " + std::to_string(index) + " decompression failed (" + std::to_string(res) + ").";
        return false;
    }

    if (destLen != entry.UncompressedSize)
        out.resize(destLen);

    return true;
}

} // namespace

bool LoadStzFile(std::filesystem::path const& path, StzPayload& outPayload, std::string& error)
{
    error.clear();
    std::ifstream file(path, std::ios::binary);
    if (!file)
    {
        error = "Failed to open STZ: " + path.string();
        return false;
    }

    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(file)), {});
    return LoadStzBytes(std::move(bytes), outPayload, error);
}

bool LoadStzBytes(std::vector<std::uint8_t> bytes, StzPayload& outPayload, std::string& error)
{
    error.clear();
    const std::size_t headerSize = sizeof(StzEntry) * kEntryCount;
    if (bytes.size() < headerSize)
    {
        error = "STZ is too small to contain a header.";
        return false;
    }

    StzPayload payload{};
    payload.HeaderSize = static_cast<std::uint32_t>(headerSize);
    payload.OriginalHeaderSize = payload.HeaderSize;
    std::memcpy(payload.Entries.data(), bytes.data(), headerSize);
    payload.OriginalEntries = payload.Entries;
    payload.OriginalBytes = bytes;

    // Detect which entries actually hold data. Use first non-zero as StreamA, second as StreamB.
    int streamAIdx = -1;
    int streamBIdx = -1;
    for (int i = 0; i < static_cast<int>(kEntryCount); ++i)
    {
        if (payload.Entries[static_cast<std::size_t>(i)].CompressedSize == 0 ||
            payload.Entries[static_cast<std::size_t>(i)].UncompressedSize == 0)
            continue;
        if (streamAIdx < 0)
            streamAIdx = i;
        else if (streamBIdx < 0)
        {
            streamBIdx = i;
            break;
        }
    }

    if (streamAIdx < 0)
    {
        error = "STZ: no non-empty entries found.";
        return false;
    }

    payload.StreamAIndex = static_cast<std::uint32_t>(streamAIdx);
    payload.StreamBIndex = (streamBIdx >= 0) ? static_cast<std::uint32_t>(streamBIdx) : payload.StreamBIndex;

    if (!DecompressEntry(payload.Entries[payload.StreamAIndex], bytes, payload.StreamA, error, streamAIdx))
        return false;
    payload.OriginalStreamA = payload.StreamA;
    if (streamBIdx >= 0)
    {
        if (!DecompressEntry(payload.Entries[payload.StreamBIndex], bytes, payload.StreamB, error, streamBIdx))
            return false;
        payload.OriginalStreamB = payload.StreamB;
    }
    else
    {
        payload.StreamB.clear();
        payload.StreamBOffset = 0;
        payload.StreamBCompressedSize = 0;
        payload.StreamBDecompressedSize = 0;
        payload.OriginalStreamB.clear();
    }

    auto const& a = payload.Entries[payload.StreamAIndex];
    payload.StreamAOffset = a.Offset;
    payload.StreamACompressedSize = a.CompressedSize;
    payload.StreamADecompressedSize = payload.StreamA.empty() ? 0 : a.UncompressedSize;

    if (streamBIdx >= 0)
    {
        auto const& b = payload.Entries[payload.StreamBIndex];
        payload.StreamBOffset = b.Offset;
        payload.StreamBCompressedSize = b.CompressedSize;
        payload.StreamBDecompressedSize = payload.StreamB.empty() ? 0 : b.UncompressedSize;
    }

    // Preserve original layout gaps to rebuild without hardcoded alignment.
    std::size_t streamAEnd = static_cast<std::size_t>(payload.StreamAOffset) + payload.StreamACompressedSize;
    std::size_t streamBEnd = static_cast<std::size_t>(payload.StreamBOffset) + payload.StreamBCompressedSize;
    payload.GapAB = (payload.StreamBOffset > streamAEnd)
        ? static_cast<std::uint32_t>(payload.StreamBOffset - streamAEnd)
        : 0;
    payload.TrailerPad = (bytes.size() > streamBEnd)
        ? static_cast<std::uint32_t>(bytes.size() - streamBEnd)
        : 0;

    outPayload = std::move(payload);
    return true;
}

std::vector<std::uint8_t> BuildStzBytes(StzPayload const& payload, std::string& error)
{
    error.clear();

    // If nothing changed, return the original bytes verbatim for bit-identical output.
    if (!payload.OriginalBytes.empty() &&
        payload.StreamA == payload.OriginalStreamA &&
        payload.StreamB == payload.OriginalStreamB &&
        payload.Entries == payload.OriginalEntries)
    {
        std::cout << "[STZ] No payload changes; returning original bytes (" << payload.OriginalBytes.size()
                  << " bytes)." << std::endl;
        return payload.OriginalBytes;
    }
    std::array<StzEntry, kEntryCount> entries = payload.Entries;

    // Build header + two streams, preserving original inter-stream gap and trailer padding.
    std::vector<std::uint8_t> out(sizeof(StzEntry) * kEntryCount, 0);
    std::size_t cursor = out.size();

    int level = Z_BEST_COMPRESSION;   // smaller files (level 9); the stock resources are compressed at least that hard
    auto compressStream = [&](std::size_t index,
                              std::vector<std::uint8_t> const& data,
                              std::uint32_t compressedSizeHint,
                              std::uint32_t decompressedSizeHint) -> bool {
        if (data.empty())
        {
            entries[index].CompressedSize = compressedSizeHint;
            entries[index].UncompressedSize = decompressedSizeHint;
            // Keep existing offset if present.
            return true;
        }

        uLongf bound = compressBound(static_cast<uLong>(data.size()));
        std::vector<std::uint8_t> compressed(bound);
        uLongf compLen = bound;
        int res = compress2(reinterpret_cast<Bytef*>(compressed.data()), &compLen,
                            reinterpret_cast<Bytef const*>(data.data()),
                            static_cast<uLong>(data.size()), level);
        if (res != Z_OK)
        {
            error = "Failed to compress STZ stream " + std::to_string(index) +
                    " (zlib code " + std::to_string(res) + ").";
            return false;
        }

        entries[index].Offset = static_cast<std::uint32_t>(cursor);
        entries[index].UncompressedSize = static_cast<std::uint32_t>(data.size());
        entries[index].CompressedSize = static_cast<std::uint32_t>(compLen);

        if (out.size() < cursor)
            out.resize(cursor, 0);
        out.insert(out.end(), compressed.begin(), compressed.begin() + compLen);
        cursor = out.size();
        return true;
    };

    if (!compressStream(payload.StreamAIndex, payload.StreamA, payload.StreamACompressedSize, payload.StreamADecompressedSize))
        return {};
    // Stream B (relocations) follows stream A. Keep the alignment class of its original offset (mod 16) like the stock files have it;
    // the gap itself is whatever that takes (the old fixed gap length only fit the old stream A).
    if (payload.StreamBOffset != 0)
    {
        std::size_t bStart = out.size();
        const std::size_t wantMod = static_cast<std::size_t>(payload.StreamBOffset) % 16;
        while (bStart % 16 != wantMod)
            ++bStart;
        out.resize(bStart, 0);
    }
    cursor = out.size();

    if (!compressStream(payload.StreamBIndex, payload.StreamB, payload.StreamBCompressedSize, payload.StreamBDecompressedSize))
        return {};

    for (std::size_t i = 0; i < kEntryCount; ++i)
    {
        // Skip recompressed streams; keep original offsets/sizes for untouched entries only if they still fit.
        if (i == payload.StreamAIndex || i == payload.StreamBIndex)
            continue;

        if (entries[i].CompressedSize &&
            static_cast<std::size_t>(entries[i].Offset) + entries[i].CompressedSize > out.size())
        {
            entries[i].Offset = 0;
            entries[i].CompressedSize = 0;
            entries[i].UncompressedSize = 0;
        }
    }

    // Preserve original trailer padding length (if any).
    if (payload.TrailerPad && out.size() < (out.size() + payload.TrailerPad))
        out.resize(out.size() + payload.TrailerPad, 0);

    std::memcpy(out.data(), entries.data(), sizeof(entries));
    auto logEntry = [&](char name, StzEntry const& after) {
        StzEntry before{};
        if (name == 'A' && payload.StreamAIndex < kEntryCount)
            before = payload.OriginalEntries[payload.StreamAIndex];
        else if (name == 'B' && payload.StreamBIndex < kEntryCount)
            before = payload.OriginalEntries[payload.StreamBIndex];
        std::cout << "[STZ] Stream " << name
                  << " comp " << before.CompressedSize << " -> " << after.CompressedSize
                  << " | decomp " << before.UncompressedSize << " -> " << after.UncompressedSize
                  << " | off 0x" << std::hex << before.Offset << " -> 0x" << after.Offset
                  << std::dec << std::endl;
    };
    logEntry('A', entries[payload.StreamAIndex]);
    if (payload.StreamBIndex < kEntryCount)
        logEntry('B', entries[payload.StreamBIndex]);
    std::cout << "[STZ] GapAB " << payload.GapAB
              << " | trailer " << payload.TrailerPad
              << " | final size " << out.size() << std::endl;

    return out;
}

} // namespace SeEditor::Stz
