#pragma once
// Sonic & All-Stars Racing Transformed (ASRT) archives: Data/<name>.toc (XOR-encrypted table of contents) plus the
// container files <name>.M00, <name>.M01, ... that hold the file data. Read-only.
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace GSSAR::Backend {

struct AsrtFileEntry
{
    std::string Path;                 // virtual path, forward slashes, e.g. "levels/shinobi/shinobi.cpu.spc"
    std::uint32_t Container = 0;      // Mxx container number
    std::uint32_t Offset = 0;
    std::uint32_t Length = 0;
};

struct AsrtToc
{
    std::filesystem::path Dir;        // folder that holds the toc and its containers
    std::string Name;                 // "GameAssets"
    std::vector<AsrtFileEntry> Files;

    static bool Open(std::filesystem::path const& tocFile, AsrtToc& out, std::string& error);

    AsrtFileEntry const* Find(std::string const& path) const;                       // case-insensitive
    bool Read(AsrtFileEntry const& entry, std::vector<std::uint8_t>& out, std::string& error) const;

    // Level names that have a <name>/<name>.cpu.spc + .gpu.spc pair under levels/ (sorted).
    std::vector<std::string> Levels() const;
};

} // namespace GSSAR::Backend
