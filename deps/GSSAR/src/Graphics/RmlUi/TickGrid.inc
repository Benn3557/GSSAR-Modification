    // texture thumbnails: a few per frame while the Textures panel is open
    if (_texGridActive && HasClass("insp-textures", "active"))
    {
        if (Backend::TrackScene const* scene = Scene())
        {
            Rml::Element* grid = _document ? _document->GetElementById("tex-grid") : nullptr;
            size_t end = std::min(_texGridNext + 10, scene->Textures.size());
            for (; grid && _texGridNext < end; ++_texGridNext)
            {
                auto const& t = scene->Textures[_texGridNext];
                float w = static_cast<float>(std::max(1, t.Width)), h = static_cast<float>(std::max(1, t.Height));
                float scale = std::min(84.0f / w, 84.0f / h);
                Rml::ElementPtr el = _document->CreateElement("div");
                el->SetClass("tex-thumb", true);
                el->SetClass("active", static_cast<int>(_texGridNext) == _texture);
                el->SetAttribute("data-action", "texture:" + std::to_string(_texGridNext));
                el->SetInnerRML("<img src=\"scenetex_" + std::to_string(_texGridNext) + "\" style=\"width: " + std::to_string(static_cast<int>(w * scale)) +
                                "px; height: " + std::to_string(static_cast<int>(h * scale)) + "px\"/><span class=\"tex-label\">" + EscapeRml(t.Name) + "</span>");
                grid->AppendChild(std::move(el));
            }
        }
    }
