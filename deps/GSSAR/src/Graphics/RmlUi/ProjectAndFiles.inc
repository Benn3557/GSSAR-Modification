// ------------------------------------------------------------------------------------------ project page

void ShellEventListener::RefreshHome()
{
    if (!_document)
        return;
    auto const& cfg = Ws().Config();
    auto const& settings = _app.Settings;
    SetText("crumb-project", _app.HasProject() ? cfg.Name : Rml::String("No project"));
    SetText("project-title", _app.HasProject() ? cfg.Name : Rml::String("No project open"));
    SetText("project-sub", _app.HasProject() ? "Open a track to work on its scene, its game registration and its packaging. One track is open at a time."
                                             : "Create a project (right) or open one from the list.");
    SetText("proj-tracks", FileInfo(cfg.TracksPack));
    SetText("proj-base", FileInfo(cfg.StockBase));
    SetText("proj-installed", FileInfo(cfg.GameDir.empty() ? cfg.InstalledBase : cfg.GameDir / "Resource" / "Base.xpac"));
    SetText("proj-out", cfg.OutDir.string());
    SetText("proj-game", settings.GameDir.empty() ? Rml::String("not set - see Settings") : settings.GameDir.string());

    // ---- tracks of the project ----
    Rml::String html;
    for (Backend::TrackDef& t : Ws().Tracks())
    {
        Backend::TrackStatus st = Ws().Status(t);
        auto chip = [](Rml::String const& text, int state) {
            return Rml::String("<span class=\"chip") + (state == 1 ? " chip-ok" : state == 2 ? " chip-warn" : "") + "\">" + EscapeRml(text) + "</span>";
        };
        Rml::String info = t.ReadOnly ? "Original game " + t.Kind + " - read only reference" + (t.Pack.empty() ? Rml::String() : " · " + t.Pack.filename().string())
                                      : "Level " + t.Settings.Level + " · " + t.Settings.Sheet + " sheet · code " + t.Settings.Code + " · copies " + t.Settings.Template;
        Rml::String chips = chip(st.SceneInPack ? "Scene in " + Ws().PackOf(t).filename().string() : Rml::String("Scene missing"), st.SceneInPack ? 1 : 2);
        if (t.ReadOnly)
            chips += chip("Read only", 0);
        else
        {
            chips += chip(st.Registered ? "Registered in game Base.xpac" : "Not registered", st.Registered ? 1 : 0);
            chips += chip(st.Built ? "Scene built" : "Not built", st.Built ? 1 : 0);
        }
        html += Rml::String("<div class=\"track-row") + (t.ReadOnly ? " track-row-ref" : "") + "\"><div class=\"track-info\"><div class=\"track-name\">" +
                EscapeRml(t.Label) + "</div><div class=\"muted\">" + EscapeRml(info) + "</div><div class=\"chips\">" + chips +
                "</div></div><button class=\"btn\" data-action=\"open-track:" + EscapeRml(t.Id) + "\">" + (t.ReadOnly ? "Inspect" : "Open") + "</button></div>";
    }
    if (html.empty())
        html = _app.HasProject() ? "<div class=\"empty-list\">No tracks in this project yet. Use <b>Add a track from the game…</b> to start from an original track.</div>"
                                 : "<div class=\"empty-list\">No project is open.</div>";
    SetHtml("track-list", html);

    // ---- projects ----
    Rml::String plist;
    for (std::size_t i = 0; i < settings.Projects.size(); ++i)
    {
        auto const& p = settings.Projects[i];
        bool current = _app.HasProject() && p == cfg.Folder;
        std::error_code ec;
        bool exists = std::filesystem::exists(p / "project.ini", ec);
        plist += Rml::String("<div class=\"project-row") + (current ? " active" : "") + "\" data-action=\"project-open:" + std::to_string(i) +
                 "\"><span class=\"ol-label\">" + EscapeRml(p.filename().string()) + (exists ? "" : " (missing)") + "</span>" +
                 (current ? Rml::String("<span class=\"count\">open</span>")
                          : "<span class=\"project-x\" data-action=\"project-remove:" + std::to_string(i) + "\">remove</span>") +
                 "</div>";
    }
    if (plist.empty())
        plist = "<div class=\"muted small-note\">No projects yet.</div>";
    SetHtml("project-list", plist);
    if (Rml::Element* path = _document->GetElementById("path-project"); path && _newProjectFolder.empty())
        SetText("path-project", (Backend::AppSettings::DefaultProjectsDir() / "My track project").string());

    // ---- next step ----
    Rml::String nextText, nextSub, nextLabel, nextAction;
    Backend::GameCheck check = Backend::CheckGameDir(settings.GameDir);
    if (!check.Ok())
    {
        nextText = settings.GameDir.empty() ? "Tell GSSAR where the game is." : "The game folder needs attention: " + check.Summary();
        nextSub = "Everything else builds on the original game files.";
        nextLabel = "Open settings";
        nextAction = "mode:setup";
    }
    else if (!_app.HasProject())
    {
        nextText = "Create a project for your tracks.";
        nextSub = "A project is a folder that keeps your tracks, their settings and the build output.";
        nextLabel = "New project…";
        nextAction = "project-new-toggle";
    }
    else if (Ws().Tracks().empty())
    {
        nextText = "Add a track to the project.";
        nextSub = "Start from an original track of the game - its scene, registration and shop entry are the template.";
        nextLabel = "Browse game tracks…";
        nextAction = "goto-files:tracks";
    }
    else
    {
        Backend::TrackDef* next = nullptr;
        for (Backend::TrackDef& t : Ws().Tracks())
        {
            if (t.ReadOnly) continue;
            Backend::TrackStatus st = Ws().Status(t);
            if (st.SceneInPack && (!st.Built || !st.Registered)) { next = &t; nextText = t.Label + (!st.Built ? " is not built yet." : " is built but not registered in the game."); break; }
        }
        if (next)
        {
            nextSub = "Open it, check the scene and the track settings, then run Build & Install.";
            nextLabel = "Continue with " + next->Label;
            nextAction = "open-track:" + next->Id;
        }
        else
        {
            nextText = "Everything that can be built here is built and registered.";
            nextSub = "Open a track to review it, or add another one from the game files.";
            nextLabel = "Browse game files…";
            nextAction = "mode:files";
        }
    }
    SetText("next-text", nextText);
    SetText("next-sub", nextSub);
    if (Rml::Element* btn = _document->GetElementById("next-btn"))
    {
        btn->SetAttribute("data-action", nextAction);
        btn->SetInnerRML(EscapeRml(nextLabel));
    }
}

void ShellEventListener::OpenProjectAt(std::filesystem::path const& folder)
{
    std::string err;
    if (_dirty && _current && !_current->ReadOnly)
        Save();
    CloseTrack();
    if (!_app.OpenProject(folder, err))
    {
        Log("[Project] " + err);
        return;
    }
    RefreshHome();
    RefreshBuildSide();
}

void ShellEventListener::CloseTrack()
{
    _current = nullptr;
    _sceneReady = false;
    Ws().CloseScene();
    _viewport.SetScene(nullptr);
    _anim = -1;
    SetClass("timeline", "show", false);
    SetClass("ws-empty", "active", true);
    SetClass("ws-main", "active", false);
    SetText("crumb-track", "No track open");
    SetText("status-track", "No track open");
    SetDirty(false);
}

// ------------------------------------------------------------------------------------------ settings / setup page

void ShellEventListener::RefreshSetup()
{
    auto const& s = _app.Settings;
    SetText("path-game", s.GameDir.empty() ? Rml::String("Click to choose the game folder…") : s.GameDir.string());
    Backend::GameCheck check = Backend::CheckGameDir(s.GameDir);
    SetText("game-check", s.GameDir.empty() ? Rml::String("No folder chosen yet") : (check.Ok() ? "✓ " : "✗ ") + check.Summary());
    SetClass("game-check", "check-ok", check.Ok());
    SetClass("game-check", "check-bad", !s.GameDir.empty() && !check.Ok());
    Rml::String chips;
    for (auto const& f : check.Found)
        chips += "<span class=\"chip\">" + EscapeRml(f) + "</span>";
    SetHtml("game-archives", chips);

    SetClass("t-backup", "on", s.BackupEnabled);
    SetClass("backup-fields", "hidden", !s.BackupEnabled);
    SetText("path-backup", s.BackupDir.string());
    if (!_app.BackupRunning())
        SetText("backup-status", s.BackupDone ? Rml::String("✓ Backed up") : Rml::String("Not backed up yet"));
    SetClass("backup-status", "check-ok", s.BackupDone);
    SetText("settings-file", Backend::AppSettings::SettingsFile().string());
    if (Rml::Element* b = _document->GetElementById("setup-continue"))
        b->SetInnerRML(check.Ok() ? (s.BackupEnabled && !s.BackupDone ? "Back up and continue" : "Continue") : "Continue without game folder");
}

void ShellEventListener::SetPath(Rml::String const& field, std::filesystem::path const& value)
{
    auto& s = _app.Settings;
    if (field == "game")
    {
        s.GameDir = value;
        s.BackupDone = false; // a different game folder has not been backed up
        _app.SaveSettings();
        _filesScanned = false;
        _app.ReloadProject();
        CloseTrack();
        Log("[Settings] Game folder: " + value.string() + " - " + Backend::CheckGameDir(value).Summary());
        RefreshSetup();
        RefreshHome();
    }
    else if (field == "backup")
    {
        s.BackupDir = value;
        s.BackupDone = false;
        _app.SaveSettings();
        RefreshSetup();
    }
    else if (field == "project")
    {
        _newProjectFolder = value;
        SetText("path-project", value.string());
    }
}

void ShellEventListener::PickFolder(Rml::String const& field)
{
    std::filesystem::path initial = field == "game" ? _app.Settings.GameDir
                                  : field == "backup" ? _app.Settings.BackupDir
                                  : (_newProjectFolder.empty() ? Backend::AppSettings::DefaultProjectsDir() : _newProjectFolder);
    std::wstring title = field == "game" ? L"Choose the game folder (with Sonic & SEGA All-Stars Racing.exe)"
                       : field == "backup" ? L"Choose where the original game files are backed up"
                                           : L"Choose the folder for the new project";
    std::filesystem::path chosen;
    if (Platform::PickFolder(_owner, title, initial, chosen))
        SetPath(field, chosen);
}

// ------------------------------------------------------------------------------------------ game files page

void ShellEventListener::RefreshFiles()
{
    if (!_filesScanned)
    {
        _app.ScanArchives();
        _filesScanned = true;
        _filesSelPack = -1;
        _filesSelEntry = -1;
    }
    Rml::String packs;
    packs += Rml::String("<div class=\"ol-item") + (_filesPack < 0 ? " active" : "") + "\" data-action=\"files-pack:-1\"><span class=\"ol-label\">All archives</span></div>";
    for (std::size_t i = 0; i < _app.Archives.size(); ++i)
    {
        auto const& a = _app.Archives[i];
        packs += Rml::String("<div class=\"ol-item") + (static_cast<int>(i) == _filesPack ? " active" : "") + "\" data-action=\"files-pack:" +
                 std::to_string(i) + "\"><span class=\"ol-label\">" + EscapeRml(a.Name) + "</span><span class=\"count\">" +
                 (a.Error.empty() ? Fmt(static_cast<long long>(a.Entries.size())) : Rml::String("error")) + "</span></div>";
    }
    if (_app.Archives.empty())
        packs += "<div class=\"ol-message\">No archives - set the game folder in Settings.</div>";
    SetHtml("files-pack-list", packs);
    SetText("files-title", _filesPack >= 0 && static_cast<std::size_t>(_filesPack) < _app.Archives.size() ? _app.Archives[static_cast<std::size_t>(_filesPack)].Name
                                                                                                        : Rml::String("All game files"));

    if (Rml::Element* input = _document->GetElementById("files-filter"))
        if (auto* control = dynamic_cast<Rml::ElementFormControl*>(input))
            _filesFilter = control->GetValue();
    Rml::String filter = _filesFilter;
    std::transform(filter.begin(), filter.end(), filter.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

    Rml::String html, lastGroup;
    std::size_t shown = 0, matched = 0;
    constexpr std::size_t kMax = 600;
    for (std::size_t pi = 0; pi < _app.Archives.size(); ++pi)
    {
        if (_filesPack >= 0 && static_cast<int>(pi) != _filesPack)
            continue;
        auto const& a = _app.Archives[pi];
        for (std::size_t ei = 0; ei < a.Entries.size(); ++ei)
        {
            auto const& e = a.Entries[ei];
            if (!filter.empty())
            {
                Rml::String lower = e.Path;
                std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
                if (lower.find(filter) == Rml::String::npos)
                    continue;
            }
            ++matched;
            if (shown >= kMax)
                continue;
            ++shown;
            std::size_t slash = e.Path.rfind('/');
            Rml::String group = (_filesPack < 0 ? a.Name + "  ›  " : Rml::String()) + (slash == Rml::String::npos ? Rml::String("(unnamed entries)") : e.Path.substr(0, slash));
            Rml::String name = slash == Rml::String::npos ? e.Path : e.Path.substr(slash + 1);
            if (group != lastGroup)
            {
                html += "<div class=\"file-group\">" + EscapeRml(group) + "</div>";
                lastGroup = group;
            }
            bool active = static_cast<int>(pi) == _filesSelPack && static_cast<int>(ei) == _filesSelEntry;
            Rml::String kind = Backend::IsSceneEntry(e.Path) ? (e.Path.find("/Racers/") != Rml::String::npos ? "racer scene" : "scene") : Rml::String();
            html += Rml::String("<div class=\"file-row") + (active ? " active" : "") + "\" data-action=\"files-entry:" + std::to_string(pi) + ":" +
                    std::to_string(ei) + "\"><span class=\"ol-label\">" + EscapeRml(name) + "</span><span class=\"file-kind\">" + kind + "</span></div>";
        }
    }
    if (html.empty())
        html = "<div class=\"ol-message\">Nothing matches.</div>";
    SetHtml("files-list", html);
    SetText("files-count", Fmt(static_cast<long long>(matched)) + (matched == 1 ? " file" : " files") +
                               (matched > shown ? " - showing the first " + Fmt(static_cast<long long>(shown)) + ", type to narrow down" : Rml::String()));
    FillFileDetail();
}

void ShellEventListener::FillFileDetail()
{
    bool has = _filesSelPack >= 0 && static_cast<std::size_t>(_filesSelPack) < _app.Archives.size() &&
               _filesSelEntry >= 0 && static_cast<std::size_t>(_filesSelEntry) < _app.Archives[static_cast<std::size_t>(_filesSelPack)].Entries.size();
    SetClass("files-empty", "hidden", has);
    SetClass("files-info", "hidden", !has);
    if (!has)
        return;
    auto const& a = _app.Archives[static_cast<std::size_t>(_filesSelPack)];
    auto const& e = a.Entries[static_cast<std::size_t>(_filesSelEntry)];
    std::size_t slash = e.Path.rfind('/');
    SetText("fd-name", slash == Rml::String::npos ? e.Path : e.Path.substr(slash + 1));
    SetText("fd-pack", a.Name);
    SetText("fd-path", e.Named ? e.Path : Rml::String("unknown (not in MAPPING.GC)"));
    char hash[16];
    std::snprintf(hash, sizeof(hash), "%08X", e.Hash);
    SetText("fd-hash", hash);
    bool scene = Backend::IsSceneEntry(e.Path);
    bool racer = scene && e.Path.find("/Racers/") != Rml::String::npos;
    bool track = scene && e.Path.find("/Tracks/") != Rml::String::npos;
    Rml::String ext = slash == Rml::String::npos || e.Path.rfind('.') == Rml::String::npos ? Rml::String("-") : e.Path.substr(e.Path.rfind('.'));
    SetText("fd-kind", racer ? "Racer (car + character scene)" : track ? "Track scene" : scene ? "Scene" : ext);
    SetClass("fd-open", "hidden", !scene);
    SetText("fd-open", racer ? "Open racer (read only)" : "Open in Workspace (read only)");
    SetClass("fd-add", "hidden", !(track && _app.HasProject()));
    SetClass("fd-result", "hidden", true);
}

Backend::TrackDef ShellEventListener::DefFromEntry(int pack, int entry) const
{
    auto const& a = _app.Archives[static_cast<std::size_t>(pack)];
    auto const& e = a.Entries[static_cast<std::size_t>(entry)];
    std::string base = e.Path.substr(0, e.Path.size() - 4); // strip .zif
    std::string name = base.substr(base.rfind('/') + 1);
    bool racer = e.Path.find("/Racers/") != std::string::npos;
    Backend::TrackDef d;
    d.Id = std::string(racer ? "racer:" : "game:") + name;
    d.Label = name + (racer ? " (racer, read only)" : " (original, read only)");
    d.SceneFile = base.find("Resource/Tracks/") == 0 ? name : base;
    d.Pack = a.File;
    d.Kind = racer ? "racer" : "track";
    d.ReadOnly = true;
    std::string lower = name;
    std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    d.Settings.Level = lower;
    return d;
}

void ShellEventListener::FilesOpen()
{
    if (_filesSelPack < 0 || _filesSelEntry < 0)
        return;
    Backend::TrackDef def = DefFromEntry(_filesSelPack, _filesSelEntry);
    Backend::TrackDef* existing = Ws().FindTrack(def.Id);
    Rml::String id = existing ? existing->Id : Ws().AddTemporary(def).Id;
    RequestOpenTrack(id);
}

void ShellEventListener::FilesAdd()
{
    if (_filesSelPack < 0 || _filesSelEntry < 0 || !_app.HasProject())
        return;
    Backend::TrackDef def = DefFromEntry(_filesSelPack, _filesSelEntry);
    def.Id = "ref:" + def.Settings.Level;
    std::string err;
    Rml::String currentId = _current ? _current->Id : Rml::String();
    if (Ws().AddToProject(def, err))
    {
        SetHtml("fd-result", "Added to " + EscapeRml(Ws().Config().Name) + ". <span class=\"link\" data-action=\"mode:home\">Show project</span>");
        Log("[Project] Added " + def.Label);
    }
    else
        SetHtml("fd-result", EscapeRml(err));
    _current = currentId.empty() ? nullptr : Ws().FindTrack(currentId); // the track list may have moved
    SetClass("fd-result", "hidden", false);
}

void ShellEventListener::FilesExtract()
{
    if (_filesSelPack < 0 || _filesSelEntry < 0)
        return;
    auto const& a = _app.Archives[static_cast<std::size_t>(_filesSelPack)];
    auto const& e = a.Entries[static_cast<std::size_t>(_filesSelEntry)];
    try
    {
        SlLib::Filesystem::SsrPackFile pack(a.File);
        auto bytes = pack.GetFileByHash(e.Hash);
        std::filesystem::path dir = (_app.HasProject() ? Ws().Config().OutDir : Backend::AppSettings::DefaultProjectsDir()) / "export" / "files" / a.Name;
        std::string rel = e.Named ? e.Path : "unnamed/" + e.Path.substr(1) + ".bin";
        std::filesystem::path file = dir / std::filesystem::u8path(rel);
        std::error_code ec;
        std::filesystem::create_directories(file.parent_path(), ec);
        std::ofstream out(file, std::ios::binary | std::ios::trunc);
        out.write(reinterpret_cast<char const*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
        if (!out)
            throw std::runtime_error("cannot write " + file.string());
        Log("[Files] Extracted " + rel + " (" + HumanSize(bytes.size()) + ") to " + file.string());
        SetHtml("fd-result", "Extracted " + HumanSize(bytes.size()) + ". <span class=\"link\" data-action=\"reveal:" + EscapeRml(file.string()) + "\">Show in Explorer</span>");
    }
    catch (std::exception const& ex)
    {
        SetHtml("fd-result", "Extract failed: " + EscapeRml(ex.what()));
    }
    SetClass("fd-result", "hidden", false);
}

