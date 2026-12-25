#pragma once
// Minimal OpenGL 3 RenderInterface for RmlUi - vcpkg's rmlui port ships no bundled GL/GLFW backend
// (only Core/Debugger/Lottie/Lua/SVG), so this implements just the interface RmlUi actually calls:
// compiled-geometry VAO/VBO/EBO, a single flat-shaded/textured shader, and scissor-based clipping.
// Layers/filters/shaders (backdrop blur, CSS filters, custom shaders) are left as RmlUi's own no-op
// defaults - not needed for the plain panels this is proving out.
#include <RmlUi/Core/RenderInterface.h>

#include <cstdint>
#include <functional>
#include <set>
#include <string>
#include <unordered_map>

namespace GSSAR::Graphics::RmlUiBackend {

class RmlGLRenderInterface : public Rml::RenderInterface
{
public:
    RmlGLRenderInterface();
    ~RmlGLRenderInterface() override;

    void SetViewport(int width, int height);
    // A GL texture owned elsewhere (the 3D viewport target) that documents can show via the source name "viewport_fbo".
    void SetExternalTexture(std::uint32_t glTexture) { _externalGl = glTexture; }
    // Optional source of GL textures for other names (scene texture previews). Returns false for names it does not know.
    using TextureProvider = std::function<bool(std::string const&, std::uint32_t&, int&, int&)>;
    void SetTextureProvider(TextureProvider provider) { _provider = std::move(provider); }
    void BeginFrame();
    void EndFrame();

    Rml::CompiledGeometryHandle CompileGeometry(Rml::Span<const Rml::Vertex> vertices, Rml::Span<const int> indices) override;
    void RenderGeometry(Rml::CompiledGeometryHandle geometry, Rml::Vector2f translation, Rml::TextureHandle texture) override;
    void ReleaseGeometry(Rml::CompiledGeometryHandle geometry) override;

    Rml::TextureHandle LoadTexture(Rml::Vector2i& texture_dimensions, const Rml::String& source) override;
    Rml::TextureHandle GenerateTexture(Rml::Span<const Rml::byte> source, Rml::Vector2i source_dimensions) override;
    void ReleaseTexture(Rml::TextureHandle texture) override;

    void EnableScissorRegion(bool enable) override;
    void SetScissorRegion(Rml::Rectanglei region) override;

    void SetTransform(const Rml::Matrix4f* transform) override;

private:
    struct CompiledGeometry
    {
        std::uint32_t Vao = 0;
        std::uint32_t Vbo = 0;
        std::uint32_t Ebo = 0;
        int IndexCount = 0;
    };

    Rml::Matrix4f _projection = Rml::Matrix4f::Identity();
    std::uint32_t _shaderProgram = 0;
    int _uniformTransform = -1;
    int _uniformTranslation = -1;
    int _uniformTexture = -1;
    int _uniformHasTexture = -1;
    int _viewportWidth = 0;
    int _viewportHeight = 0;
    std::uint32_t _nextGeometryId = 1;
    std::uint32_t _nextTextureId = 1;
    std::uint32_t _externalGl = 0;
    std::uint32_t _externalHandle = 0;
    TextureProvider _provider;
    std::set<std::uint32_t> _providerHandles;   // handles whose GL texture is owned by the provider
    std::unordered_map<std::uint32_t, CompiledGeometry> _geometry;
    std::unordered_map<std::uint32_t, std::uint32_t> _textures; // handle -> GL texture id
};

} // namespace GSSAR::Graphics::RmlUiBackend
