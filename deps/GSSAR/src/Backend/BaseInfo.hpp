#pragma once
// Read-only look into a Base.xpac: is a track registered there, and with which settings. Used to fill the
// Track settings form with what is really in the game data, and to tell "registered" from "not registered".
#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <vector>

namespace GSSAR::Backend {

struct RegisteredTrack
{
    std::string Name;          // level/column name
    std::string Sheet;         // Easy | Medium | Hard | Arenas
    std::string Display;
    std::string Folder;
    int NetworkId = 0;
    bool Unlocked = false;
    bool InSelectLists = false;
    std::string ShortCode;     // empty when the column has no short-code cell
    bool HasShop = false;
    std::string ShopItem;      // e.g. Item96
    int ShopPrice = 0;
    std::optional<std::uint32_t> ItemImage;   // art keys of the shop entry (kept when the track is registered again)
    std::optional<std::uint32_t> ItemIp;
    std::optional<std::uint32_t> NameKey;
};

// Returns nothing when the pack cannot be read or the track has no TrackParams column.
std::optional<RegisteredTrack> FindRegisteredTrack(std::filesystem::path const& basePack, std::string const& levelName,
                                                   std::string& error);

// Column names of a TrackParams sheet (used to validate the "copy settings from" template).
std::vector<std::string> TrackParamColumns(std::filesystem::path const& basePack, std::string const& sheet);

} // namespace GSSAR::Backend
