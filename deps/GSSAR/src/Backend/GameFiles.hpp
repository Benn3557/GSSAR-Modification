#pragma once
// The game's data files: which archives a game folder has, what is inside them (entry names come from MAPPING.GC,
// the hash -> path list shipped with CppSLib), and the one-time backup of the original archives.
#include "Backend/TrackScene.hpp"

#include <atomic>
#include <cstdint>
#include <filesystem>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>

namespace GSSAR::Backend {

class NameMap
{
public:
    // Loads "hash:.\path;" lines. Missing file = no names (entries show as hashes).
    bool Load(std::filesystem::path const& file);
    std::string const* Find(std::uint32_t hash) const;
    std::size_t Size() const { return _names.size(); }

private:
    std::unordered_map<std::uint32_t, std::string> _names;
};

struct PackEntry
{
    std::uint32_t Hash = 0;
    std::string Path;          // "Resource/Racers/SonicCar.zif", or "#1A2B3C4D" when the name is unknown
    std::uint64_t Size = 0;
    bool Named = false;
};

struct PackInfo
{
    std::string Name;                     // "Tracks.xpac"
    std::filesystem::path File;
    std::uint64_t Bytes = 0;
    std::vector<PackEntry> Entries;       // sorted by path
    std::string Error;
};

struct GameCheck
{
    bool FolderExists = false;
    bool HasExe = false;
    bool HasResource = false;
    std::vector<std::string> Found;       // archives found in Resource/
    std::vector<std::string> Missing;     // required archives not found
    bool Ok() const { return FolderExists && HasResource && Missing.empty(); }
    std::string Summary() const;
};

GameCheck CheckGameDir(std::filesystem::path const& gameDir);

// Sonic & All-Stars Racing Transformed (PC): <root>/Data/*.toc + .Mxx data files. Ok() needs GameAssets.toc.
GameCheck CheckAsrtDir(std::filesystem::path const& asrtDir);

// Lists every archive in <game>/Resource with its entries (names resolved through `names`).
std::vector<PackInfo> ScanGameArchives(std::filesystem::path const& gameDir, NameMap const& names);

// Opens a scene (.zif/.zig pair) at "<pack>::<entry without extension>", e.g. Racers.xpac::Resource/Racers/SonicCar.
bool IsSceneEntry(std::string const& path);

// A named copy of the game files in <backup root>/<name>/ (Resource/*.xpac + the exe).
struct BackupInfo
{
    std::string Name;
    std::filesystem::path Folder;
    long long Time = 0;          // unix seconds (newest file)
    std::uint64_t Bytes = 0;
    int Files = 0;
};

// Backups under `root`, oldest first.
std::vector<BackupInfo> ListBackups(std::filesystem::path const& root);
// Base.xpac of the oldest backup (the untouched original), or empty.
std::filesystem::path OriginalBaseFromBackups(std::filesystem::path const& root);

// Copies <game>/Resource/*.xpac (and the exe) into backupDir, skipping files that are already there with the same size.
// Runs synchronously; `progress` (0..1) and `cancel` may be used from another thread.
bool BackupGameFiles(std::filesystem::path const& gameDir, std::filesystem::path const& backupDir, LogFn const& log,
                     std::atomic<float>* progress, std::string& error);

// Copies <backup>/Resource/*.xpac (and the exe when the backup has one) back into the game folder, replacing its files.
bool RestoreBackup(std::filesystem::path const& backupFolder, std::filesystem::path const& gameDir, LogFn const& log,
                   std::atomic<float>* progress, std::string& error);

} // namespace GSSAR::Backend
