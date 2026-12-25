#pragma once
// 3D viewport of the track workspace: draws the loaded TrackScene (collision, forests, navigation, logic) straight
// into a pixel rectangle of the window's framebuffer - the RmlUi document is drawn on top afterwards, so the UI
// around/above the viewport is plain RmlUi. Owns the camera (orbit + fly).
#include "Backend/TrackScene.hpp"
#include "Graphics/Viewport/TexturePreviews.hpp"

#include <algorithm>
#include <cstdint>
#include <map>
#include <set>
#include <memory>
#include <string>
#include <vector>

namespace GSSAR::Backend {
std::vector<std::array<float,16>> AnimationWorld(AnimClip const&, int);
}
namespace GSSAR::Graphics {

enum class ShadingMode { Solid, Wireframe, SurfaceTypes };

struct ViewportLayers
{
    bool Sunlight = true;
    bool Forest = true;
    bool Collision = true;
    bool Navigation = true;
    bool Logic = true;
    bool Waypoints = true;
    bool Lines = true;                           // racing lines (Navigation)
    bool Items = true;                           // models placed by logic locators (item boxes, props)
    std::map<std::string, bool> ForestVisible;   // per forest group; missing = default (track/item on, the rest off)
    std::map<std::string, std::set<int>> HiddenTrees; // per forest group: tree indices hidden in the viewport
};

class ViewportRenderer
{
public:
    ViewportRenderer();
    ~ViewportRenderer();
    ViewportRenderer(ViewportRenderer const&) = delete;
    ViewportRenderer& operator=(ViewportRenderer const&) = delete;

    // Replaces the drawn scene (GL upload, main thread). Null clears it.
    void SetScene(std::shared_ptr<Backend::TrackScene const> scene);
    bool HasScene() const { return _scene != nullptr; }
    static bool DefaultForestVisible(std::string const& forestName);

    ViewportLayers& Layers() { return _layers; }
    bool ProvideTexture(std::string const& source, std::uint32_t& gl, int& w, int& h) { return _previews.Provide(source, gl, w, h); }
    void SetShading(ShadingMode mode) { _shading = mode; }
    // view toggles next to the shading mode: textured forests (Solid) and the collision surface outline (Solid / Wireframe)
    void SetView(bool textures, bool surfaceWire) { _viewTextures = textures; _viewSurfWire = surfaceWire; }
    void SetFly(bool fly);
    bool Fly() const { return _fly; }

    // What the selection highlights: a forest group by name, a racing line by index (-1 = none), or all waypoints.
    void HighlightForest(std::string const& name) { _highlightForest = name; _highlightLine = -1; _highlightWaypoints = false; }
    void HighlightLine(int index) { _highlightForest.clear(); _highlightLine = index; _highlightWaypoints = false; }
    void HighlightWaypoints() { _highlightForest.clear(); _highlightLine = -1; _highlightWaypoints = true; }
    // Highlights one hierarchy object: a triangle range (indices) of a forest mesh.
    void HighlightObject(std::string const& forest, std::uint32_t indexStart, std::uint32_t indexCount)
    {
        _highlightForest.clear(); _highlightLine = -1; _highlightWaypoints = false;
        _objForest = forest; _objStart = indexStart; _objCount = indexCount;
    }
    void ClearHighlight() { _highlightForest.clear(); _highlightLine = -1; _highlightWaypoints = false; _objForest.clear(); _objCount = 0; }
    void FrameBounds(float const* boundsMin, float const* boundsMax);
    // Screen to world: casts a ray through the pixel (px, py measured from the viewport's top left, viewport of width x height) and returns the
    // nearest visible forest triangle it hits (forest index, tree, branch). False when nothing is hit. Uses the matrices of the last Render().
    bool Pick(float px, float py, int width, int height, int& forest, int& tree, int& branch) const;

    // Animation preview: the clip's tree is drawn posed at `frame` (CPU skinning per branch, rigid) instead of its bind pose.
    // index < 0 stops the preview.
    void SetAnimation(int clipIndex);
    void SetAnimationFrame(int frame) { _animFrame = frame; }
    int CameraClip = -1, Lens = 0;
    int AnimationClip() const { return _animClip; }
    void FrameAnimation();
    // scene animation: every animated tree plays its clip (on by default)
    void SetAutoplay(bool on) { _autoplay = on; }
    bool Autoplay() const { return _autoplay; }

    // ---- camera ----
    void FrameScene();
    void FrameForest(std::string const& name);
    void SetCamera(float yawDeg, float pitchDeg, float distanceFactor); // distanceFactor relative to the framed distance
    void Orbit(float dxPixels, float dyPixels);
    void Pan(float dxPixels, float dyPixels);
    void Zoom(float wheelSteps);
    void Look(float dxPixels, float dyPixels);              // fly mode: turn the head
    void Move(float forward, float right, float up, float seconds); // fly mode: WASD
    void ScaleSpeed(float factor) { _flySpeed = std::max(0.05f, std::min(40.0f, _flySpeed * factor)); }


    // Draws the scene into the render target (an offscreen texture shown by the UI via the source "viewport_fbo").
    // The texture id is stable for the lifetime of the renderer; its storage is re-specified when the size changes.
    void RenderToTarget(int width, int height);
    std::uint32_t TextureId() const { return _fboTex; }

    struct FrameStats
    {
        int TrianglesDrawn = 0;
        int DrawCalls = 0;
    };
    FrameStats const& Stats() const { return _stats; }

private:
    struct GpuMesh
    {
        std::uint32_t Vao = 0, Vbo = 0, Ebo = 0;
        int IndexCount = 0;
        int VertexCount = 0;
        std::string Name;
        bool Indexed = true;
        int Floats = 6;                  // floats per vertex: 3 = pos, 6 = pos+normal, 9 = pos+normal+colour
        float BoundsMin[3]{0, 0, 0};
        float BoundsMax[3]{0, 0, 0};
    };

    void Release();
    void ShadowPass(float const* eye,int width,int height);
    unsigned shadowMap=0,shadowFbo=0;
    float lightMatrix[16]{},shadowCenter[3]{};
    bool shadowReady=false;
    void EnsureProgram();
    GpuMesh MakeMesh(std::vector<float> const& vertices, int floatsPerVertex, std::vector<std::uint32_t> const* indices);
    void DestroyMesh(GpuMesh& mesh);
    void Draw(GpuMesh const& mesh, std::uint32_t mode, int shadeMode, float const* color, float pointSize = 1.0f);
    void ComputeCamera(float aspect, float* view, float* proj, float* eyeOut);
    float SceneRadius() const;

    std::shared_ptr<Backend::TrackScene const> _scene;
    ViewportLayers _layers;
    ShadingMode _shading = ShadingMode::Solid;
    bool _viewTextures = true, _viewSurfWire = true;
    std::string _highlightForest;
    int _highlightLine = -1;
    bool _highlightWaypoints = false;
    std::string _objForest;
    std::uint32_t _objStart = 0, _objCount = 0;

    std::uint32_t _program = 0;
    int _uMvp = -1, _uMode = -1, _uColor = -1, _uPointSize = -1;
    GpuMesh _collision;                      // pos + normal + colour
    std::vector<GpuMesh> _forests;           // pos + normal
    std::vector<GpuMesh> _lines;             // one per racing line
    GpuMesh _waypoints, _triggers, _locators;
    float _mvp[16]{};
    std::uint32_t _fbo = 0, _fboTex = 0, _fboDepth = 0;
    int _fboW = 0, _fboH = 0;
    void EnsureTarget(int width, int height);

    // camera
    float _target[3]{0, 0, 0};
    float _eye[3]{0, 0, 0};
    float _yaw = 0.8f, _pitch = 0.6f, _dist = 100.0f;
    float _framedDist = 100.0f;
    bool _fly = false;
    float _flySpeed = 1.0f;

    FrameStats _stats;
    TexturePreviews _previews;
    std::vector<std::uint32_t> _texGl;       // per scene texture (0 = not decodable)
    std::vector<char> _texCutout;            // per scene texture: has alpha -> drawn in the blended pass
    bool _alphaPass = false;
    // One tree drawn posed by a clip: the tree's vertices are copied into their own mesh and re-skinned per frame.
    struct AnimLive
    {
        int Clip = -1;
        std::uint32_t TreeStart = 0, TreeCount = 0; // index range of the tree in the forest mesh (left out of the static draw)
        std::vector<std::vector<int>> Prims;        // [index start, count, texture, blend, texture 2, mask] per primitive
        std::vector<std::uint32_t> Verts;           // forest-mesh vertex per posed vertex
        std::vector<int> Bone;                      // owning branch, or -2 - skin index for skinned vertices
        GpuMesh Mesh;
        int Built = -1;                             // frame the mesh holds
    };
    bool BuildAnimLive(int clipIndex, AnimLive& live);
    void UpdateAnimLive(AnimLive& live, int frame);
    void DestroyAnimLive(AnimLive& live);

    int _animClip = -1;
    int _animFrame = 0;
    std::string _animForest;
    AnimLive _prev;                                 // the animation preview
    void UpdateAnimationMesh();

    // autoplay: every tree of the scene with a moving clip plays it (placed item instances too)
    bool _autoplay = true;
    std::vector<AnimLive> _live;
    std::chrono::steady_clock::time_point _liveStart = std::chrono::steady_clock::now();
    void BuildSceneAnimations();
    AnimLive const* LiveFor(int forest, int tree) const;
};

} // namespace GSSAR::Graphics

