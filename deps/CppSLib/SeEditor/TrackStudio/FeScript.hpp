#pragma once
// FrontEndScripts.sbn ('smospkg2' package of 'smosbin' scripts): reading and relocation-aware editing.
// Used to add a real, additional card to the track carousel of fe_trackselect.smos.
#include <cstdint>
#include <map>
#include <optional>
#include <string>
#include <vector>

namespace SeEditor::TrackStudio {

struct SmosArg
{
    std::string Kind;              // u8 i8 u16 i16 u32 jmp16 ptr16 call32 str
    std::int64_t Val = 0;
    std::string Str;
    std::size_t At = 0, End = 0;
    std::optional<std::size_t> Target;
};
struct SmosInstr
{
    std::size_t Off = 0, Len = 0;
    int Op = 0;
    std::vector<SmosArg> Args;
};

/// headers ('smosbin') of all scripts of a package
std::vector<std::size_t> SmosHeaders(std::vector<std::uint8_t> const& buf);
/// disassembles the code of the script whose header is at H; throws when the parse does not end exactly at the code end
std::vector<SmosInstr> SmosDisasm(std::vector<std::uint8_t> const& buf, std::size_t H);
/// inserts `bytes` at absolute offset `at` (an instruction boundary) of script H and fixes everything that points behind it
std::vector<std::uint8_t> SmosInsertCode(std::vector<std::uint8_t> const& buf, std::size_t H, std::size_t at, std::vector<std::uint8_t> const& bytes);

struct NewCard
{
    std::string Name;                                // e.g. seasonalshrines_easy (carousel key = hash of it)
    std::string Template = "billyhatcher_easy";      // existing card that is cloned
    std::map<int, std::uint32_t> Overrides;          // record element index -> hash: 0 = art key, 1 = logo key, 5 = title text key
};
/// adds a new track card to fe_trackselect.smos (carousel list + name->record dictionary); returns the new package bytes
std::vector<std::uint8_t> AddTrackCard(std::vector<std::uint8_t> const& sbn, NewCard const& card);

} // namespace SeEditor::TrackStudio
