#include "Graphics/Viewport/TexturePreviews.hpp"

#include "Backend/TextureDecode.hpp"
#include "Logger.hpp"

#include <glad/glad.h>

#include <cstdlib>

namespace GSSAR::Graphics {

void TexturePreviews::SetScene(std::shared_ptr<Backend::TrackScene const> scene)
{
    Clear();
    _scene = std::move(scene);
}

void TexturePreviews::Clear()
{
    for (auto& [index, e] : _cache)
    {
        if (e.Gl)
            glDeleteTextures(1, &e.Gl);
        if (e.Straight)
            glDeleteTextures(1, &e.Straight);
    }
    _cache.clear();
}

bool TexturePreviews::Provide(std::string const& source, std::uint32_t& glTexture, int& width, int& height)
{
    std::size_t at = source.rfind("scenetex_");
    if (at == std::string::npos || !_scene)
        return false;
    int index = std::atoi(source.c_str() + at + 9);
    if (index < 0 || static_cast<std::size_t>(index) >= _scene->Textures.size())
        return false;

    auto it = _cache.find(index);
    if (it == _cache.end())
    {
        Entry e;
        Backend::ImageRgba img;
        std::string error;
        auto const& tex = _scene->Textures[static_cast<std::size_t>(index)];
        if (Backend::DecodeDds(tex.Dds, img, error))
        {
            if (tex.Format == "DXT1")
                for (std::size_t i = 3; i < img.Pixels.size(); i += 4)
                    img.Pixels[i] = 255; // DXT1 is treated as opaque (the game data uses no punch-through cutouts we could detect)
            {
                std::size_t n = img.Pixels.size() / 4, clear = 0, soft = 0;
                for (std::size_t i = 3; i < img.Pixels.size(); i += 4)
                {
                    unsigned a = img.Pixels[i];
                    if (a < 16) ++clear;
                    else if (a < 240) ++soft;
                }
                e.Cutout = n > 0 && clear * 20 > n && soft * 3 < clear;
                e.HasAlpha = n > 0 && (clear + soft) * 100 > n;
            }
            auto upload = [&](std::vector<std::uint8_t> const& px) {
                std::uint32_t id = 0;
                glGenTextures(1, &id);
                glBindTexture(GL_TEXTURE_2D, id);
                glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, img.Width, img.Height, 0, GL_RGBA, GL_UNSIGNED_BYTE, px.data());
                glGenerateMipmap(GL_TEXTURE_2D);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT);
                glBindTexture(GL_TEXTURE_2D, 0);
                return id;
            };
            e.Straight = upload(img.Pixels);
            // RmlUi expects premultiplied alpha
            for (std::size_t i = 0; i + 3 < img.Pixels.size(); i += 4)
            {
                unsigned a = img.Pixels[i + 3];
                img.Pixels[i] = static_cast<std::uint8_t>(img.Pixels[i] * a / 255);
                img.Pixels[i + 1] = static_cast<std::uint8_t>(img.Pixels[i + 1] * a / 255);
                img.Pixels[i + 2] = static_cast<std::uint8_t>(img.Pixels[i + 2] * a / 255);
            }
            glGenTextures(1, &e.Gl);
            glBindTexture(GL_TEXTURE_2D, e.Gl);
            glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, img.Width, img.Height, 0, GL_RGBA, GL_UNSIGNED_BYTE, img.Pixels.data());
            glGenerateMipmap(GL_TEXTURE_2D);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT);
            glBindTexture(GL_TEXTURE_2D, 0);
            e.W = img.Width;
            e.H = img.Height;
        }
        else
            GSSAR::Logger::Instance().Log("[Textures] " + tex.Name + ": " + error);
        it = _cache.emplace(index, e).first;
    }
    if (!it->second.Gl)
        return false;
    glTexture = it->second.Gl;
    width = it->second.W;
    height = it->second.H;
    return true;
}

} // namespace GSSAR::Graphics
