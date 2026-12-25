#pragma once
// The application model behind the UI: which project files are used, the tracks of the project, the scene of the
// open track (loaded on a worker thread), and the real build pipeline (validate / package / register / install /
// launch). No UI or GL in here - the RmlUi shell drives it and shows the results.
#include "Backend/BaseInfo.hpp"
#include "Backend/TrackScene.hpp"

#include <filesystem>
#include <future>
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <vector>

namespace GSSAR::Backend {

struct AppSettings;
struct TrackDef;

struct ProjectConfig
{
    std::string Name;                      // display name of the project
    std::filesystem::path Folder;          // project folder (holds project.ini)
    std::filesystem::path WorkDir;         // scratch/output root
    std::filesystem::path TracksPack;      // Tracks.xpac holding the converted scenes
    std::filesystem::path StockBase;       // untouched Base.xpac the registration starts from
    std::filesystem::path InstalledBase;   // Base.xpac the game currently uses (registration status is read from it)
    std::filesystem::path OutDir;          // build output
    std::filesystem::path GameDir;         // game folder ("" = install/launch disabled)
    std::filesystem::path GameExe;         // executable started by Launch ("" = disabled)

    // Reads <folder>/project.ini. Paths not set there default to the game folder of the app settings (Tracks.xpac and
    // Base.xpac of the game) and <folder>/build.
    static bool Load(std::filesystem::path const& folder, AppSettings const& app, ProjectConfig& out, std::vector<TrackDef>& tracks,
                     std::string& error);
    // Writes project.ini for this config and the given tracks.
    bool Save(std::vector<TrackDef> const& tracks, std::string& error) const;
    // A new, empty project.
    static bool Create(std::filesystem::path const& folder, std::string const& name, std::string& error);
    // The Seasonal Shrines port this tool started with (created once, on first run, when its work folder exists).
    static bool CreateSeasonalShrines(std::filesystem::path const& folder, std::string& error);
};

struct TrackSettings
{
    std::string Display;
    std::string Level;       // lower case level name = column/file name
    std::string Code;
    std::string Template;    // TrackParams column that is cloned
    std::string Sheet = "Easy";
    std::string After = "Item46";
    std::string Preview;
    int Price = 13000;
    int NetworkId = 9;
    bool SelectList = true;
    bool Unlocked = false;
    bool Shop = true;
};

struct TrackDef
{
    std::string Id;            // "ss_easy"
    std::string Label;         // "Seasonal Shrines (Easy)"
    std::string SceneFile;     // entry name under Resource/Tracks/ ("SeasonalShrines_Easy"), or a full entry path without
                               // extension ("Resource/Racers/SonicCar")
    std::filesystem::path Pack; // archive holding the scene ("" = the project's tracks pack)
    std::string Kind = "track"; // "track", "racer" (always read only), "asrt" (an ASRT level converted in memory) or "sif" (debug: a .sif/.sig pair from disk, Pack = the sif file)
    bool ReadOnly = false;     // stock reference track
    float AsrtScale = 2.8f;    // Kind "asrt": world scale of the conversion (SceneFile = ASRT level name, Pack = GameAssets.toc)
    TrackSettings Settings;    // what Register writes (initially from the game data when registered)
};

struct TrackStatus
{
    bool SceneInPack = false;
    std::optional<RegisteredTrack> Registered;   // as found in the game's Base.xpac
    bool Built = false;                          // staged files exist in the output dir
};

enum class StepId { Validate, Package, Register, Install, Launch };

struct StepResult
{
    bool Ok = false;
    bool Warn = false;
    std::string Chip;                  // short text for the status chip
    std::vector<std::string> Lines;    // detail lines (also logged)
};

class Workspace
{
public:
    Workspace(ProjectConfig config, std::vector<TrackDef> tracks, LogFn log);

    // Opens something that is not part of the project (a stock track or a racer from the game files) read only.
    TrackDef& AddTemporary(TrackDef def);
    std::filesystem::path PackOf(TrackDef const& track) const { return track.Pack.empty() ? _config.TracksPack : track.Pack; }
    // Adds a track to the project (saved to project.ini).
    bool AddToProject(TrackDef def, std::string& error);

    ProjectConfig const& Config() const { return _config; }
    std::vector<TrackDef>& Tracks() { return _tracks; }
    TrackDef* FindTrack(std::string const& id);

    TrackStatus Status(TrackDef const& track) const;

    // ---- scene loading (worker thread) ----
    void BeginLoad(TrackDef const& track);
    // Call every frame; true exactly once when a load finished (successfully or not).
    bool Poll();
    bool Loading() const { return _loading; }
    std::shared_ptr<TrackScene const> Scene() const { return _scene; }
    std::string const& LastError() const { return _loadError; }
    std::string const& SceneTrackId() const { return _sceneTrackId; }
    void CloseScene();

    // ---- track settings persistence (OutDir/settings/<id>.ini) ----
    bool SaveSettings(TrackDef const& track, std::string& error);
    std::filesystem::path SettingsFile(TrackDef const& track) const;

    // ---- build ----
    StepResult Run(StepId step, TrackDef const& track);
    // Layer counts etc. used by validation and by the UI.
    static std::string StepName(StepId step);

private:
    StepResult Validate(TrackDef const& track);
    StepResult Package(TrackDef const& track);
    StepResult Register(TrackDef const& track);
    StepResult Install(TrackDef const& track);
    StepResult Launch(TrackDef const& track);
    std::filesystem::path StagedDir(TrackDef const& track) const;
    void LoadSavedSettings();

    ProjectConfig _config;
    LogFn _log;
    std::vector<TrackDef> _tracks;
    std::vector<std::unique_ptr<TrackDef>> _temporary;

    std::future<std::unique_ptr<TrackScene>> _future;
    std::shared_ptr<TrackScene const> _scene;
    std::string _loadError;
    std::string _sceneTrackId;
    std::string _pendingTrackId;
    bool _loading = false;
    std::shared_ptr<std::string> _errorSlot;
};

} // namespace GSSAR::Backend
