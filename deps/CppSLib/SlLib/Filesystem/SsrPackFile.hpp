#pragma once

#include "IFileSystem.hpp"
#include "SsrPackFileEntry.hpp"

#include <array>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <string>
#include <vector>

namespace SlLib::Filesystem {

class SsrPackFile final : public IFileSystem
{
public:
    explicit SsrPackFile(std::filesystem::path path);

    bool DoesFileExist(std::string const& path) const override;
    std::vector<std::uint8_t> GetFile(std::string const& path) override;
    std::pair<std::unique_ptr<std::istream>, std::size_t> GetFileStream(std::string const& path) override;

    /// hash based access for entries whose path is unknown (the excel workbooks are addressed by hash only)
    bool DoesFileExistByHash(std::uint32_t hash) const;
    std::vector<std::uint8_t> GetFileByHash(std::uint32_t hash);
    void SetFileByHash(std::uint32_t hash, std::vector<std::uint8_t> const& data);
    static std::uint32_t HashPath(std::string const& path) { return static_cast<std::uint32_t>(GetFilenameHash(path)); }
    std::vector<std::uint32_t> ListHashes() const;

    void AddFile(std::string path, std::vector<std::uint8_t> const& data);
    /// adds a second table row for an existing entry (shares the data, costs no space)
    void AddAlias(std::string const& existingPath, std::string path);

    struct TableInfo
    {
        int Count = 0;
        int CapacityBytes = 0;   ///< bytes available for header + table (= offset of the first data block)
        int SlackEntries = 0;    ///< new entries that still fit without growing the table
        bool Sorted = false;
        std::uint64_t FileLength = 0;
    };
    TableInfo GetTableInfo() const;
    /// The game binary-searches the table, so it has to stay sorted by hash. Rewrites the whole table.
    void WriteSortedTable();
    /// Makes room for at least `minSlack` more entries by rebuilding the file with a bigger table (every data offset shifts by a multiple of 0x800).
    /// Returns true when the file had to be rewritten.
    bool EnsureSlack(int minSlack);
    void SetFile(std::string path, std::vector<std::uint8_t> const& data);
    void Rebuild();
    void Dispose();

private:
    SsrPackFileEntry& GetFileEntry(std::string const& path);
    SsrPackFileEntry& GetFileEntryByHash(std::uint32_t hash);
    static std::int32_t GetFilenameHash(std::string const& input);

    int TableLimitBytes() const;
    std::array<std::uint8_t, 24> _header{};
    std::vector<SsrPackFileEntry> _entries;
    std::filesystem::path _path;
};

} // namespace SlLib::Filesystem
