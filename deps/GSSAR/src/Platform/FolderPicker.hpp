#pragma once
// Native "choose folder" dialog (Windows IFileOpenDialog with FOS_PICKFOLDERS). Blocks until closed.
#include <filesystem>
#include <string>
#include <utility>
#include <vector>

namespace GSSAR::Platform {

// Returns false when the user cancelled. `owner` is the HWND of the main window (may be null).
bool PickFolder(void* owner, std::wstring const& title, std::filesystem::path const& initial, std::filesystem::path& chosen);

// Native "open file" dialog. `filter` is a list of (label, pattern) pairs, e.g. {{L"SIF files", L"*.sif;*.zif"}}. Returns false on cancel.
bool PickFile(void* owner, std::wstring const& title, std::vector<std::pair<std::wstring, std::wstring>> const& filter,
              std::filesystem::path const& initial, std::filesystem::path& chosen);

} // namespace GSSAR::Platform
