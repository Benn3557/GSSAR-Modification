#pragma once
// Everything the shell works on: user settings, the file-name catalogue, the scanned game archives and the open project
// (Workspace). Switching project replaces the Workspace; the UI always goes through AppState::Ws().
#include "Backend/AppSettings.hpp"
#include "Backend/GameFiles.hpp"
#include "Backend/Workspace.hpp"

#include <atomic>
#include <future>
#include <memory>
#include <string>
#include <vector>

namespace GSSAR::Backend {

class AppState
{
public:
    explicit AppState(LogFn log);

    AppSettings Settings;
    NameMap Names;
    std::vector<PackInfo> Archives;       // filled by ScanArchives()

    Workspace& Ws() { return *_workspace; }
    bool HasProject() const { return _hasProject; }

    // Opens the project in `folder` (makes it the last project). On failure the previous project stays open.
    bool OpenProject(std::filesystem::path const& folder, std::string& error);
    bool CreateProject(std::filesystem::path const& folder, std::string const& name, std::string& error);
    // Reloads the current project (after the game folder changed).
    void ReloadProject();
    // Closes the open project (nothing open afterwards).
    void CloseProject();
    bool SaveSettings();

    void ScanArchives();

    // ---- backup (worker thread) ----
    // Copies the game files into <BackupDir>/<name>/ (a named version).
    void StartBackup(std::string const& name);
    // Copies the backup <BackupDir>/<name> back into the game folder (same worker / progress as a backup).
    void StartRestore(std::string const& name);
    bool LastJobWasRestore() const { return _jobIsRestore; }
    std::vector<BackupInfo> Backups() const { return ListBackups(Settings.BackupDir); }
    bool BackupRunning() const { return _backupRunning; }
    float BackupProgress() const { return _backupProgress.load(); }
    // true exactly once when a backup finished; `ok`/`error` describe the result
    bool PollBackup(bool& ok, std::string& error);

private:
    void OpenEmpty();

    LogFn _log;
    std::unique_ptr<Workspace> _workspace;
    bool _hasProject = false;

    std::future<std::pair<bool, std::string>> _backup;
    std::atomic<float> _backupProgress{0.0f};
    bool _backupRunning = false;
    bool _jobIsRestore = false;
};

} // namespace GSSAR::Backend
