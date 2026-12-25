#pragma once
// ssr_save.bin (727040 bytes): 4 profile blocks (stride 0x3af0), each with track records (0xb4 bytes: [flag][name hash][stats...]).
// The game looks records up by name hash but only within the first slots of the array, and the purchase / unlock flag lives in the record,
// so a new track needs a record inside the first slots of every profile (and valid checksums).
#include <cstdint>
#include <string>
#include <vector>

namespace SeEditor::TrackStudio {

/// header checksums: word 2 (offset 8) = sum of all u32 from offset 16, word 0 = sum of all u32 from offset 4 (computed after word 2)
bool SaveChecksumsValid(std::vector<std::uint8_t> const& save);
void FixSaveChecksums(std::vector<std::uint8_t>& save);

struct SaveRecordInfo { int Profile = 0; int Used = 0; int Slot = -1; std::uint32_t Flag = 0; };
/// where (if at all) the record of `track` is in each profile
std::vector<SaveRecordInfo> FindTrackRecords(std::vector<std::uint8_t> const& save, std::string const& track);

/// inserts a fresh record for `track` at `slot` of every profile (later records shift down by one), flag 0 = locked / purchasable, 0xC = unlocked.
/// Existing records of that track are removed first. Checksums are fixed.
void InsertTrackRecord(std::vector<std::uint8_t>& save, std::string const& track, int slot, std::uint32_t flag);

} // namespace SeEditor::TrackStudio
