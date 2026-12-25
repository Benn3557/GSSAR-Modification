#pragma once
// GL textures for the scene's textures, created on demand (decode DDS -> upload) when the UI first asks for
// "scenetex_<index>" - so opening the texture list costs only what is actually shown.
#include "Backend/TrackScene.hpp"

#include <cstdint>
#include <map>
#include <memory>
#include <string>

namespace GSSAR::Graphics {

class TexturePreviews
{
public:
    ~TexturePreviews() { Clear(); }
    void SetScene(std::shared_ptr<Backend::TrackScene const> scene);
    // source is the name the document used ("...scenetex_12"); false when it is not a scene texture or cannot be decoded.
    bool Provide(std::string const& source, std::uint32_t& glTexture, int& width, int& height);
    void Clear();
    // True when the texture's alpha looks like a cutout mask (many fully transparent pixels, few soft ones) rather than a
    // blend / specular mask - only those are alpha-tested in the 3D view. Valid after Provide() decoded it.
    bool Cutout(int index) const { auto it = _cache.find(index); return it != _cache.end() && it->second.Cutout; }
    bool HasAlpha(int index) const { auto it = _cache.find(index); return it != _cache.end() && it->second.HasAlpha; }
    // Straight-alpha copy for the 3D view (the UI copy is premultiplied as RmlUi expects). 0 until Provide() decoded it.
    std::uint32_t Straight(int index) const { auto it = _cache.find(index); return it != _cache.end() ? it->second.Straight : 0u; }

private:
    struct Entry { std::uint32_t Gl = 0; std::uint32_t Straight = 0; int W = 0, H = 0; bool Cutout = false; bool HasAlpha = false; };
    std::shared_ptr<Backend::TrackScene const> _scene;
    std::map<int, Entry> _cache;
};

} // namespace GSSAR::Graphics
