#pragma once
// Track Studio: everything needed to turn a converted track into a real, additional track of the PC game
// (Base.xpac sheets, Tracks.xpac data, frontend art/text, shop entry, save records) - one manifest, one call.
// The pieces reuse what the suite already has (SsrPackFile, Excel, STZ/SIF loader, DdsUtil) and extend it where needed.

#include <cstdint>
#include <filesystem>
#include <functional>
#include <optional>
#include <string>
#include <vector>

namespace SeEditor::TrackStudio {

using LogFn = std::function<void(std::string const&)>;

// ---------------------------------------------------------------------------------------------- Base.xpac
struct ShopEntry
{
    std::string CloneFrom = "Item26";        // stock shop column used as template
    std::string InsertAfter = "Item46";      // where the new column goes (ordered by price in the shop UI)
    std::string ItemName;                    // empty = next free ItemNN
    int Price = 13000;
    std::string Preview;                     // PreviewItem (shopping/<preview>_EN.stz)
    std::optional<std::uint32_t> ItemImage;  // hash of the art key
    std::optional<std::uint32_t> ItemIp;     // hash of the logo key
    std::optional<std::uint32_t> NameKey;    // hash of the shop title text key
};

struct BaseTrack
{
    std::string Name;              // lower case track name = file/level name (e.g. seasonalshrines_easy)
    std::string Sheet = "Easy";    // Easy | Medium | Hard | Arenas
    std::string TemplateColumn;    // column of that sheet that is cloned (e.g. BillyHatcher)
    std::string Display;
    std::string Folder;
    std::string ShortCode = "SSE";
    int NetworkId = 9;
    bool Unlocked = false;
    std::string LevelTemplate;     // Levels column to clone (default <template>_<sheet> lower case)
    std::string SetupTemplate;     // track setup sheet to clone
    bool SelectList = true;        // append to the race-mode track select lists
    std::optional<ShopEntry> Shop;
};

// copies `baseIn` to `baseOut` and adds the tracks (TrackParams, Levels, track setup, select lists, shop). Idempotent per track name.
void AddTracksToBase(std::filesystem::path const& baseIn, std::filesystem::path const& baseOut,
                     std::vector<BaseTrack> const& tracks, LogFn const& log);

// ---------------------------------------------------------------------------------------------- generic xpac batch edits
struct PackOp
{
    enum class Kind { Put, Copy, Alias } Type = Kind::Put;
    std::string Entry;                 // destination entry path
    std::filesystem::path File;        // Put: file to store
    std::filesystem::path FromPack;    // Copy: other pack ...
    std::string FromEntry;             //       ... and the entry read from it
    std::string AliasOf;               // Alias: existing entry that shares the data
};
// copies `in` to `out` (growing the table when needed) and applies the ops. The table stays sorted.
void ApplyPackOps(std::filesystem::path const& in, std::filesystem::path const& out, std::vector<PackOp> const& ops, LogFn const& log);

// JSON manifests (the same files the CLI takes)
std::vector<BaseTrack> LoadBaseTracksJson(std::filesystem::path const& path);
std::vector<PackOp> LoadPackOpsJson(std::filesystem::path const& path);

} // namespace SeEditor::TrackStudio
