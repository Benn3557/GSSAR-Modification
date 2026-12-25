#pragma once
// All shell interaction goes through `data-action="verb:arg"` attributes in shell.rml, handled by one delegated
// listener on the document - adding a button in the RML doesn't need new C++ unless it needs a new verb.
//
// The listener is the glue between the document and the backend: it fills the UI from the Workspace (real track
// data, scene statistics, build results) and forwards what the user does (layer visibility, shading, camera,
// track settings, build steps) to the Workspace / ViewportRenderer.
//
// Verbs: mode:<home|workspace|build>, open-track:<id>, save, modal:<save|discard|cancel>, select:<id> (+data-label,
// data-insp, data-forest), toggle-layer, toggle-forest, layer:waypoints, shading / camera (segmented groups),
// frame[:all], isolate, sheet:<name>, setting:<select|unlocked|shop>, console:toggle, build:<step|all>, goto-settings,
// collapse, set:<input id>=<value>, cam:<yaw>,<pitch>,<distance factor>, log:<message>.
#include <RmlUi/Core/EventListener.h>
#include <RmlUi/Core/Types.h>

#include <deque>
#include <filesystem>
#include <set>

namespace Rml { class Element; class ElementDocument; }
namespace GSSAR::Backend { class Workspace; class AppState; struct TrackDef; struct TrackScene; }
namespace GSSAR::Graphics { class ViewportRenderer; }

namespace GSSAR::Graphics::RmlUiBackend {

class ShellEventListener : public Rml::EventListener
{
public:
    ShellEventListener(Rml::ElementDocument* document, Backend::AppState& app, ViewportRenderer& viewport);
    void SetOwnerWindow(void* hwnd) { _owner = hwnd; }

    // Registers for click/change/keydown on the whole document and sets the initial UI state.
    void Attach();

    // Queues an action to run exactly as if the element declaring it had been clicked (--action startup args).
    // Queued actions wait while a scene is loading, so "open-track:x" followed by "select:forest-0" works.
    void Enqueue(Rml::String const& action);

    // Once per frame: finishes scene loading, runs queued actions, keeps the HUD text current.
    void Tick();

    // Rectangle (window pixels, top-left origin) the 3D viewport occupies; false when it is not on screen.
    bool ViewportRect(int& x, int& y, int& w, int& h) const;
    // a left click in the viewport (pixel relative to the viewport's top left): selects the object under the cursor
    void PickAt(float px, float py, int width, int height);

    void ProcessEvent(Rml::Event& event) override;

private:
    struct Selection
    {
        enum class Kind { None, Track, ForestAll, Forest, Collision, NavAll, NavLine, Waypoints, Logic, Textures, Anim } Kind = Kind::None;
        Rml::String Name;   // forest name
        int Index = -1;     // racing line
    };

    void RunNow(Rml::String const& action);
    void Dispatch(Rml::Element* source, Rml::String const& action);

    void SwitchMode(Rml::String const& mode);
    void RequestOpenTrack(Rml::String const& id);
    void OpenTrack(Rml::String const& id);
    void HandleModal(Rml::String const& choice);
    void Save();
    void Select(Rml::Element* source, Rml::String const& id, Rml::String const& label);
    void ToggleLayer(Rml::Element* eye);
    void ToggleForest(Rml::Element* eye);
    void SetShading(Rml::String const& label);
    void ToggleView(Rml::String const& what);
    void Frame(Rml::String const& what);
    void Isolate();

    void SelectObject(int forest, int tree, int branch);
    void RebuildObjectList();
    void FillObjectDetail();
    void SelectTexture(int index);
    void FillTextureGrid();
    void ExportObjectNow();
    void ExportTextureNow(bool png);
    void ExportAllTextures();
    void SelectAnimation(int index);
    void SetAnimFrame(int frame, bool fromSlider = false);
    void StopAnimation();

    void RefreshSetup();
    void RefreshHub();
    Rml::String DefaultBackupName() const;
    void SetPath(Rml::String const& field, std::filesystem::path const& value);
    void PickFolder(Rml::String const& field);
    void RefreshFiles();
    void FillFileDetail();
    Backend::TrackDef DefFromEntry(int pack, int entry) const;
    void FilesOpen();
    void DebugOpenSif(std::filesystem::path chosen = {});
    // Writes the open scene as a folder for the SASR Unity package (<chosen>/<scene name>); asks for the folder when none is given.
    void ExportUnity(std::filesystem::path chosen = {});
    void ShowAsrtLevels();
    void OpenAsrtLevel(Rml::String const& level);
    void FilesAdd();
    void FilesExtract();
    void OpenProjectAt(std::filesystem::path const& folder);
    void CloseTrack();
    void Reveal(Rml::String const& path);
    int ForestIndexByName(Rml::String const& name) const;
    std::filesystem::path ExportDir(char const* sub) const;

    void OnSceneLoaded();
    void BuildOutliner();
    void ClearOutliner(Rml::String const& message);
    void FillInspector();
    void FillTrackSettings();
    void ReadSettingFromField(Rml::Element* input, Rml::String const& value);
    void RefreshHome();
    void RefreshBuildSide();
    void RefreshHud();

    enum class ChipState { Plain, Ok, Warn };
    void RunBuild(Rml::String const& step);
    void MarkBuildStale();
    void SetChip(Rml::String const& id, Rml::String const& text, ChipState state);
    void ValidateField(Rml::Element* input, Rml::String const& value);
    void UpdateProblemBadge();

    void SetDirty(bool dirty);
    void ShowModal(bool show);

    static void ActivateInGroup(Rml::Element* source);
    void SetText(Rml::String const& id, Rml::String const& text);
    void SetHtml(Rml::String const& id, Rml::String const& rml);
    void SetClass(Rml::String const& id, Rml::String const& cls, bool on);
    bool HasClass(Rml::String const& id, Rml::String const& cls) const;
    Backend::TrackScene const* Scene() const;
    bool ForestVisible(Rml::String const& name) const;

    Rml::ElementDocument* _document = nullptr;
    Backend::AppState& _app;
    Backend::Workspace& Ws() const;
    void* _owner = nullptr;
    ViewportRenderer& _viewport;
    std::deque<Rml::String> _queue;

    Backend::TrackDef* _current = nullptr;
    Rml::String _pendingTrack;
    Selection _selection;
    bool _dirty = false;
    bool _modalOpen = false;
    bool _sceneReady = false;
    std::set<Rml::String> _invalidFields;
    std::set<Rml::String> _ranSteps;
    Rml::String _shading = "Solid";
    bool _viewTextures = true, _viewSurfWire = true;
    Rml::String _camera = "Orbit";
    Rml::String _lastHud;

    int _forestIdx = -1;
    int _objTree = -1;
    int _objBranch = -1;
    bool _objSelected = false;
    int _texture = -1;
    std::size_t _texGridNext = 0;
    bool _texGridActive = false;
    Rml::String _objFilter;
    std::set<int> _objExpanded;              // trees of the current forest whose branches are listed
    void TreeVisibility(Rml::String const& what);
    Rml::String _restoreSel;

    int _anim = -1;
    int _animFrame = 0;
    bool _animPlaying = true;
    double _animClock = 0.0;
    double _animLastTime = -1.0;

    std::filesystem::path _newProjectFolder;
    bool _filesScanned = false;    int _filesPack = -1;
    Rml::String _filesFilter;
    int _filesSelPack = -1;
    int _filesSelEntry = -1;
};

} // namespace GSSAR::Graphics::RmlUiBackend
