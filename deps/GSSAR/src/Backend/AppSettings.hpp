#pragma once
// Per-user settings of GSSAR, stored in %APPDATA%\GSSAR\settings.ini: where the game is, whether/where its original files
// were backed up, and the list of projects. Projects themselves are folders with a project.ini (see Project.hpp).
#include <filesystem>
#include <map>
#include <string>
#include <vector>

namespace GSSAR::Backend {

// UTF-8 text of a path (C++20 u8string is char8_t)
inline std::string U8(std::filesystem::path const& p)
{
    auto s = p.u8string();
    return std::string(s.begin(), s.end());
}

struct AppSettings
{
    std::filesystem::path GameDir;          // folder with "Sonic & SEGA All-Stars Racing.exe" and Resource/
    std::filesystem::path AsrtDir;          // Sonic & All-Stars Racing Transformed (source of the conversions): has Data/GameAssets.toc
    bool BackupEnabled = true;
    std::filesystem::path BackupDir;        // where the original game files are copied once
    bool BackupDone = false;
    std::vector<std::filesystem::path> Projects;   // project folders (each has a project.ini)
    std::filesystem::path LastProject;
    std::map<std::string, long long> ProjectTimes;   // project folder (UTF-8) -> last time it was opened (unix seconds)

    // Projects, most recently opened first.
    std::vector<std::filesystem::path> RecentProjects() const;
    void TouchProject(std::filesystem::path const& folder);

    static std::filesystem::path SettingsFile();          // %APPDATA%\GSSAR\settings.ini
    static std::filesystem::path DefaultBackupDir();      // Documents\GSSAR\Game backup
    static std::filesystem::path DefaultProjectsDir();    // Documents\GSSAR\Projects

    static AppSettings Load();
    bool Save(std::string& error) const;

    void AddProject(std::filesystem::path const& folder);
    void RemoveProject(std::filesystem::path const& folder);
};

} // namespace GSSAR::Backend
