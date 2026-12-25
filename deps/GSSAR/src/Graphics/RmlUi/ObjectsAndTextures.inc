// ------------------------------------------------------------------------------------------ forest objects / textures / export

int ShellEventListener::ForestIndexByName(Rml::String const& name) const
{
    Backend::TrackScene const* scene = Scene();
    if (!scene)
        return -1;
    for (size_t i = 0; i < scene->Forests.size(); ++i)
        if (scene->Forests[i].Name == name)
            return static_cast<int>(i);
    return -1;
}

std::filesystem::path ShellEventListener::ExportDir(char const* sub) const
{
    return _workspace.Config().OutDir / "export" / (_current ? _current->Id : Rml::String("scene")) / sub;
}

void ShellEventListener::RebuildObjectList()
{
    Backend::TrackScene const* scene = Scene();
    if (!scene || _forestIdx < 0 || static_cast<size_t>(_forestIdx) >= scene->Forests.size())
        return;
    auto const& forest = scene->Forests[static_cast<size_t>(_forestIdx)];

    if (Rml::Element* input = _document ? _document->GetElementById("obj-filter") : nullptr)
        if (auto* control = dynamic_cast<Rml::ElementFormControl*>(input))
            _objFilter = control->GetValue();
    Rml::String filter = _objFilter;
    std::transform(filter.begin(), filter.end(), filter.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });

    Rml::String html;
    int shown = 0;
    for (auto const& t : forest.TreeObjects)
    {
        if (!filter.empty())
        {
            Rml::String lower = t.Name;
            std::transform(lower.begin(), lower.end(), lower.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            if (lower.find(filter) == Rml::String::npos)
                continue;
        }
        ++shown;
        bool active = _objSelected && _objTree == t.Tree && _objBranch < 0;
        Rml::String action = "object:" + std::to_string(_forestIdx) + ":" + std::to_string(t.Tree) + ":-1";
        html += Rml::String("<div class=\"obj-row") + (active ? " active" : "") + (t.Triangles == 0 ? " empty" : "") + "\" data-action=\"" + action +
                "\"><span class=\"ol-label\">" + EscapeRml(t.Name) + "</span><span class=\"count\">" +
                (t.Triangles ? Fmt(t.Triangles) + " tris" : Rml::String("no geometry")) + "</span></div>";
        if (_objSelected && _objTree == t.Tree)
        {
            for (auto const& b : forest.BranchObjects)
            {
                if (b.Tree != t.Tree)
                    continue;
                bool bactive = _objBranch == b.Branch;
                Rml::String baction = "object:" + std::to_string(_forestIdx) + ":" + std::to_string(b.Tree) + ":" + std::to_string(b.Branch);
                html += Rml::String("<div class=\"obj-row branch") + (bactive ? " active" : "") + "\" style=\"padding-left: " +
                        std::to_string(24 + b.Depth * 14) + "px\" data-action=\"" + baction + "\"><span class=\"ol-label\">" + EscapeRml(b.Name) +
                        "</span><span class=\"count\">" + Fmt(b.Triangles) + " tris</span></div>";
            }
        }
    }
    if (shown == 0)
        html = "<div class=\"ol-message\">No object matches.</div>";
    SetHtml("obj-list", html);
}

void ShellEventListener::SelectObject(int forest, int tree, int branch)
{
    Backend::TrackScene const* scene = Scene();
    if (!scene || forest < 0 || static_cast<size_t>(forest) >= scene->Forests.size())
    {
        Log("[UI] No such object");
        return;
    }
    // keep the forest panel on this object's forest
    auto const& f = scene->Forests[static_cast<size_t>(forest)];
    if (_selection.Kind != Selection::Kind::Forest || ForestIndexByName(_selection.Name) != forest)
    {
        Select(nullptr, "forest-" + std::to_string(forest), f.Name);
        _selection.Kind = Selection::Kind::Forest;
        _selection.Name = f.Name;
        _forestIdx = forest;
    }
    _objSelected = true;
    _objTree = tree;
    _objBranch = branch;
    auto const& list = branch >= 0 ? f.BranchObjects : f.TreeObjects;
    for (auto const& o : list)
    {
        if (o.Tree != tree || (branch >= 0 && o.Branch != branch))
            continue;
        _viewport.ClearHighlight();
        _viewport.HighlightObject(f.Name, o.IndexStart, o.IndexCount);
        break;
    }
    RebuildObjectList();
    FillObjectDetail();
}

void ShellEventListener::FillObjectDetail()
{
    Backend::TrackScene const* scene = Scene();
    if (!scene || !_objSelected || _forestIdx < 0)
    {
        SetClass("obj-detail", "hidden", true);
        return;
    }
    auto const& f = scene->Forests[static_cast<size_t>(_forestIdx)];
    auto const& list = _objBranch >= 0 ? f.BranchObjects : f.TreeObjects;
    for (auto const& o : list)
    {
        if (o.Tree != _objTree || (_objBranch >= 0 && o.Branch != _objBranch))
            continue;
        SetText("obj-name", o.Name + (_objBranch >= 0 ? "   (branch " + std::to_string(o.Branch) + ")" : Rml::String()));
        SetText("obj-stats", "Tree " + std::to_string(o.Tree) + " · " + Fmt(o.Triangles) + " triangles" +
                                 (_objBranch < 0 ? " · " + std::to_string(o.Branches) + " branches with geometry" : Rml::String()));
        // materials and the textures they use
        Rml::String html;
        std::set<Rml::String> seen;
        for (auto const& p : f.Prims)
        {
            if (p.Tree != _objTree || (_objBranch >= 0 && p.Branch != _objBranch))
                continue;
            Rml::String key = p.Material + "|" + p.Texture;
            if (!seen.insert(key).second)
                continue;
            Rml::String line = EscapeRml(p.Material.empty() ? Rml::String("(no material)") : p.Material);
            if (!p.Texture.empty())
            {
                int texIndex = -1;
                for (size_t i = 0; i < scene->Textures.size(); ++i)
                    if (scene->Textures[i].Forest == f.Name && scene->Textures[i].Name == p.Texture)
                        texIndex = static_cast<int>(i);
                line += "  →  ";
                if (texIndex >= 0)
                    line += "<span class=\"link\" data-action=\"goto-texture:" + std::to_string(texIndex) + "\">" + EscapeRml(p.Texture) + "</span>";
                else
                    line += EscapeRml(p.Texture);
            }
            html += "<p>" + line + "</p>";
        }
        SetHtml("obj-materials", html);
        SetClass("obj-detail", "hidden", false);
        SetClass("obj-export", "hidden", true);
        return;
    }
    SetClass("obj-detail", "hidden", true);
}

void ShellEventListener::ExportObjectNow()
{
    Backend::TrackScene const* scene = Scene();
    if (!scene || !_objSelected || _forestIdx < 0)
    {
        Log("[Export] Select an object in the forest list first");
        return;
    }
    Backend::ExportResult r = Backend::ExportObject(*scene, _forestIdx, _objTree, _objBranch, ExportDir("objects"), [](std::string const& l) { Log(l); });
    Rml::String html;
    if (r.Ok)
        html = "Exported " + Fmt(r.Triangles) + " triangles" + (r.Textures ? " and " + std::to_string(r.Textures) + " textures" : Rml::String()) +
               ". <span class=\"link\" data-action=\"reveal:" + EscapeRml(r.Path.string()) + "\">Show in Explorer</span>";
    else
    {
        html = "Export failed: " + EscapeRml(r.Error);
        Log("[Export] Failed: " + r.Error);
    }
    SetHtml("obj-export", html);
    SetClass("obj-export", "hidden", false);
}

void ShellEventListener::SelectTexture(int index)
{
    Backend::TrackScene const* scene = Scene();
    if (!scene || index < 0 || static_cast<size_t>(index) >= scene->Textures.size())
    {
        Log("[UI] No such texture");
        return;
    }
    _texture = index;
    auto const& t = scene->Textures[static_cast<size_t>(index)];
    SetClass("tex-preview", "hidden", false);
    SetClass("tex-export", "hidden", true);
    SetText("tex-name", t.Name);
    SetText("tex-meta", t.Forest + " · " + std::to_string(t.Width) + "×" + std::to_string(t.Height) + " · " + t.Format + " · " +
                            std::to_string(t.Mips) + (t.Mips == 1 ? " mip level" : " mip levels") + " · " + HumanSize(t.Dds.size()));
    if (Rml::Element* img = _document ? _document->GetElementById("tex-big") : nullptr)
    {
        // fit into 330 x 260 keeping the aspect ratio
        float w = static_cast<float>(std::max(1, t.Width)), h = static_cast<float>(std::max(1, t.Height));
        float scale = std::min(std::min(330.0f / w, 260.0f / h), 4.0f);
        img->SetProperty("width", std::to_string(static_cast<int>(w * scale)) + "px");
        img->SetProperty("height", std::to_string(static_cast<int>(h * scale)) + "px");
        img->SetAttribute("src", "scenetex_" + std::to_string(index));
    }
    Rml::ElementList thumbs;
    _document->QuerySelectorAll(thumbs, ".tex-thumb");
    for (Rml::Element* th : thumbs)
        th->SetClass("active", AttrOf(th, "data-action") == "texture:" + std::to_string(index));
}

void ShellEventListener::FillTextureGrid()
{
    // the thumbnails are appended a few per frame by Tick(), so opening the list never stalls the UI
    _texGridActive = true;
    _texGridNext = 0;
    SetHtml("tex-grid", "");
}

void ShellEventListener::ExportTextureNow(bool png)
{
    Backend::TrackScene const* scene = Scene();
    if (!scene || _texture < 0)
    {
        Log("[Export] Select a texture first");
        return;
    }
    Backend::ExportResult r = Backend::ExportTexture(*scene, _texture, ExportDir("textures"), png);
    if (r.Ok)
    {
        Log("[Export] " + r.Path.string());
        SetHtml("tex-export", "Exported. <span class=\"link\" data-action=\"reveal:" + EscapeRml(r.Path.string()) + "\">Show in Explorer</span>");
    }
    else
    {
        Log("[Export] Failed: " + r.Error);
        SetHtml("tex-export", "Export failed: " + EscapeRml(r.Error));
    }
    SetClass("tex-export", "hidden", false);
}

void ShellEventListener::ExportAllTextures()
{
    Backend::TrackScene const* scene = Scene();
    if (!scene)
        return;
    Backend::ExportResult r = Backend::ExportAllTexturesPng(*scene, ExportDir("textures"), [](std::string const& l) { Log(l); });
    SetHtml("tex-all-export", r.Ok ? Fmt(r.Textures) + " textures exported. <span class=\"link\" data-action=\"reveal:" + EscapeRml(r.Path.string()) +
                                         "\">Show in Explorer</span>"
                                   : "Export failed: " + EscapeRml(r.Error));
    SetClass("tex-all-export", "hidden", false);
}

void ShellEventListener::Reveal(Rml::String const& path)
{
#ifdef _WIN32
    if (path.empty())
        return;
    std::error_code ec;
    std::filesystem::path p = std::filesystem::u8path(path);
    if (!std::filesystem::exists(p, ec))
    {
        Log("[Export] Nothing to show: " + path);
        return;
    }
    std::wstring args = std::filesystem::is_directory(p, ec) ? L"\"" + p.wstring() + L"\"" : L"/select,\"" + p.wstring() + L"\"";
    ShellExecuteW(nullptr, L"open", L"explorer.exe", args.c_str(), nullptr, SW_SHOWNORMAL);
#else
    (void)path;
#endif
}

