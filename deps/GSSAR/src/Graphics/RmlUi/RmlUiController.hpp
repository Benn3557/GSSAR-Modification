#pragma once
// Window-level glue: RmlUi (document, input, render backend), the backend Workspace (project data, scenes, build
// pipeline) and the 3D viewport. The document drives the workspace through ShellEventListener; this class routes
// the raw input (camera drags/keys inside the viewport rectangle) and draws the frame: 3D viewport first, RmlUi on top.
#include <memory>
#include <string>
#include <vector>

struct GLFWwindow;

namespace Rml { class Context; class ElementDocument; }
namespace GSSAR::Backend { class Workspace; class AppState; }
namespace GSSAR::Graphics { class ViewportRenderer; }

namespace GSSAR::Graphics::RmlUiBackend {

class RmlGLRenderInterface;
class RmlSystemInterface;
class ShellEventListener;

class RmlUiController
{
public:
    // startupActions: data-action strings replayed right after the document loads (--action args).
    RmlUiController(GLFWwindow* window, std::vector<std::string> const& startupActions);
    ~RmlUiController();

    RmlUiController(RmlUiController const&) = delete;
    RmlUiController& operator=(RmlUiController const&) = delete;

    void Resize(int width, int height);
    void Update();
    void Render();

    Rml::Context* Context() const { return _context; }

    // input routing (called from the GLFW callbacks in the .cpp)
    void OnCursor(double x, double y);
    void OnMouseButton(int button, int action);
    void OnScroll(double yoffset);
    void OnKey(int key, int action);

private:
    bool CursorInViewport() const;
    bool TextFieldFocused() const;

    GLFWwindow* _window = nullptr;
    std::unique_ptr<RmlGLRenderInterface> _renderInterface;
    std::unique_ptr<RmlSystemInterface> _systemInterface;
    std::unique_ptr<Backend::AppState> _app;
    std::unique_ptr<ViewportRenderer> _viewport;
    Rml::Context* _context = nullptr;
    Rml::ElementDocument* _document = nullptr;
    std::unique_ptr<ShellEventListener> _shellListener;
    bool _initialized = false;
    std::size_t _lastLogCount = 0;
    std::size_t _lastStatusCount = 0;

    enum class Drag { None, Orbit, Pan } _drag = Drag::None;
    double _cursorX = 0, _cursorY = 0;
    double _pressX = 0, _pressY = 0;
    bool _pressLeft = false;
    double _lastTime = 0;

    void RefreshConsole();
};

} // namespace GSSAR::Graphics::RmlUiBackend
