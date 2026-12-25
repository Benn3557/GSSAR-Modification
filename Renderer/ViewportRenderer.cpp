#include "ViewportRenderer.hpp"
#include "BridgeCapture.hpp"

#include "Backend/Surfaces.hpp"
#include "Logger.hpp"

#include <glad/glad.h>

#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <set>
#include <unordered_map>

namespace GSSAR::Graphics {

namespace {

// Material variants shared by static geometry and posed animation meshes.
int PreviewMaterial(Backend::PrimRange const& p)
{
    if(p.Texture=="ITEMBOXGLASS.TGA" && p.Blend==2)return 9;
    if(p.Texture.starts_with("SSH_FALLS_NIAG_"))return 8;
    if(p.Texture=="BG_SCROLL3B2_PURPLE.TGA")return 7;
    if(p.Texture.starts_with("SKY_"))return 6;
    if(p.Texture2Index>=0){
        if(p.Texture2=="SEA_SPARKLES_MASK.TGA")return 5;
        if(p.Texture.ends_with("SSH_REEF_SEA.TGA") && p.MaskIndex>=0)return 4;
        if(p.Texture2=="AIAI_EYE_ALL.TGA")return 3;
    }
    if(p.Material=="Pool" && p.Texture.starts_with("WATER_NORMAL"))return 2;
    return 0;
}
constexpr char const* kVertexSource = R"(#version 330 core
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec3 aNormal;
layout(location = 2) in vec3 aColor;
layout(location = 3) in vec4 aUv;
layout(location = 4) in vec3 aTintLoss;
uniform mat4 uMvp;
uniform int uMode;
uniform float uPointSize;
out vec3 vPosition;
out vec3 vNormal;
out vec3 vColor;
out vec2 vUv;
out vec2 vUv2;
void main()
{
    vPosition = aPos;
    vNormal = aNormal;
    vColor = uMode == 3 ? vec3(1.) - aTintLoss : aColor;
    vUv = vec2(aUv.x, 1.0 - aUv.y);
    vUv2 = vec2(aUv.z,1.0-aUv.w);
    gl_Position = uMvp * vec4(aPos, 1.0);
    gl_PointSize = uPointSize;
}
)";

// mode 0: lit, per-vertex colour; 1: flat uColor; 2: lit, uColor; 3: lit, texture tinted by uColor (alpha-tested)
constexpr char const* kFragmentSource = R"(#version 330 core
in vec3 vPosition;
uniform vec3 uEye;
uniform float uTime;
uniform mat4 uLight;
uniform sampler2DShadow uShadow;
uniform int uLighting;
uniform int uClimate;
float sunVisibility(vec3 normal) {
    vec3 q = (uLight*vec4(vPosition,1.0)).xyz*0.5+0.5;
    float border=max(abs(q.x-0.5),abs(q.y-0.5));
    if(border>=0.5 || q.z<=0.0 || q.z>=1.0)return 1.0;
    float slope=1.0-abs(dot(normal,normalize(vec3(0.45,0.85,0.30))));
    q.z-=0.00027+0.00065*slope;
    float sum=0.0;
    for(int y=-1;y<=1;++y) for(int x=-1;x<=1;++x)
        sum+=texture(uShadow,q+vec3(vec2(x,y)/2048.0,0));
    return mix(sum/9.0,1.0,smoothstep(0.38,0.5,border));
}
in vec3 vNormal;
in vec3 vColor;
in vec2 vUv;
in vec2 vUv2;
uniform int uMode;
uniform vec3 uColor;
uniform sampler2D uTex;
uniform sampler2D uTex2;
uniform sampler2D uMask;
uniform int uLayered;
uniform int uAlphaMode;
out vec4 oColor;
void main()
{
    if (uMode == 9) { if(uAlphaMode==1 && texture(uTex,vUv).a<0.5)discard;return; }
    if (uMode == 1) { oColor = vec4(uColor, 1.0); return; }
    vec4 tex = vec4(1.0);
    if (uMode == 3)
    {
        tex = texture(uTex, vUv);
        if (uLayered == 9) {
            // Both sides of the shell blend over the opaque question mark.
            vec3 eye = normalize(uEye-vPosition);
            float rim = pow(1.0-clamp(abs(dot(normalize(vNormal),eye)),0.0,1.0),2.0);
            vec3 glass = mix(vec3(0.28,0.64,1.0),vec3(1.0),0.50*tex.b+0.45*rim);
            oColor = vec4(glass*uColor,tex.a*(0.10+0.46*rim));
            return;
        }
        if (uLayered == 6 && uClimate!=0) {
            float altitude=normalize(vPosition-uEye).y;
            float gradient=smoothstep(-0.06,0.36,altitude);
            vec3 horizon=uClimate==1?vec3(0.85,0.89,1.0):vec3(0.79,0.94,1.0);
            vec3 zenith=uClimate==1?vec3(0.37,0.56,0.92):vec3(0.018,0.27,0.58);
            float cloud=smoothstep(0.32,0.86,tex.r);
            oColor=vec4(mix(mix(horizon,zenith,gradient),vec3(1),cloud*0.9)*uColor,1);
            return;
        }
        if (uLayered == 8) {
            vec4 foam = texture(uTex,vUv + vec2(0.,-uTime*0.52));
            vec4 veil = texture(uTex,vUv*vec2(1.63,1.14) - vec2(0.,uTime*0.38));
            float alpha = clamp(foam.a*0.94 + veil.a*0.36,0.,0.9);
            oColor = vec4(mix(vec3(0.52,0.82,1.),vec3(1.),smoothstep(0.03,0.74,alpha))*uColor,alpha);
            return;
        }
        if (uLayered == 7) {
            tex.a*=0.13;
            tex.rgb=mix(tex.rgb,vec3(0.86,0.52,1.0),0.45);
        }
        if (uLayered == 3) {
            vec4 eyes = texture(uTex2,vUv);
            tex = vec4(mix(texture(uTex,vUv2).rgb,eyes.rgb,eyes.a),1.0);
        }
        if (uLayered == 4 || uLayered == 2) {
            // PC water preview. Distort reef colour with two scrolling normal fields.
            bool pool = uLayered == 2;
            vec2 uv = vPosition.xz * (pool ? 0.035 : 0.012);
            vec2 flow = uTime * vec2(0.013, -0.009);
            vec2 n0 = pool ? texture(uTex,uv+flow).ag : texture(uTex2,uv+flow).ag;
            vec2 n1 = pool ? texture(uTex,uv.yx*1.7-flow).ag : texture(uMask,uv.yx*1.7-flow).ag;
            vec2 waves = n0+n1-1.0;
            vec3 normal = normalize(vec3(waves.x*0.42,1.0,waves.y*0.42));
            vec3 eye = normalize(uEye-vPosition);
            float fresnel = pow(1.0-clamp(abs(dot(normal,eye)),0.0,1.0),3.0);
            float depth = pool ? 0.18 : smoothstep(0.1,0.82,texture(uTex,vUv+waves*0.012).g);
            vec3 water = pool ? vec3(0.06,0.68,0.83) : mix(vec3(0.015,0.34,0.62),vec3(0.02,0.81,0.85),depth);
            vec3 sky = vec3(0.49,0.82,1.0);
            float sun = pow(max(dot(reflect(-eye,normal),normalize(vec3(-0.45,0.8,0.25))),0.0),100.0);
            oColor = vec4((mix(water,sky,0.12+0.65*fresnel)+0.085*waves.y+0.48*sun)*uColor,pool?1.0:0.92);
            return;
        }
        if (uLayered == 5) {
            vec4 mask = texture(uTex2,vUv2);
            tex.a *= min(0.26,mask.a*mask.r) * (0.65+0.35*sin(uTime*2.0+vPosition.x));
        }
        if (uLayered == 1) { vec4 b = texture(uTex2, vUv); float m = texture(uMask, vUv).a; tex = vec4(mix(tex.rgb, b.rgb, m), 1.0); }
        if (uAlphaMode == 1 && tex.a < 0.5) discard;
        if (uAlphaMode >= 2 && tex.a < 0.01) discard;
    }
    vec3 n = normalize(vNormal);
    vec3 key = normalize(vec3(0.45, 0.85, 0.30));
    vec3 fill = normalize(vec3(-0.6, 0.25, -0.5));
    float diff = abs(dot(n, key)) * 0.62 + abs(dot(n, fill)) * 0.18;
    float light = 0.30 + diff;
    vec3 base = (uMode == 0) ? vColor : (uMode == 3 ? tex.rgb * uColor * vColor : uColor);
    vec3 lit=base*light;
    if(uMode==3 && uLighting!=0 && uAlphaMode<2 && uLayered!=6) {
        float visibility=sunVisibility(n);
        vec3 ambient=uClimate==1?vec3(0.51,0.60,0.72):vec3(0.41,0.46,0.54);
        float diffuse=abs(dot(n,key));
        vec3 direct=uClimate==1?vec3(0.52,0.47,0.38):vec3(0.78,0.73,0.62);
        lit=base*(ambient+direct*diffuse*visibility);
        if(uClimate!=0) {
            float d=distance(vPosition,uEye);
            float mist=(uClimate==1?0.34:0.21)*smoothstep(24.,280.,d);
            lit=mix(lit,vec3(0.74,0.85,0.99),mist);
        }
    }
    oColor = vec4(lit, (uMode == 3 && uAlphaMode >= 2) ? tex.a : 1.0);
}
)";

std::uint32_t Compile(GLenum type, char const* source)
{
    std::uint32_t shader = glCreateShader(type);
    glShaderSource(shader, 1, &source, nullptr);
    glCompileShader(shader);
    { GLint ok = 0; glGetShaderiv(shader, GL_COMPILE_STATUS, &ok); if (!ok) { char buf[1024]; glGetShaderInfoLog(shader, 1024, nullptr, buf); GSSAR::Logger::Instance().Log(std::string("[Viewport] shader compile failed: ") + buf); } }
    return shader;
}

// ---- tiny column-major matrix helpers ----
void Identity(float* m)
{
    std::memset(m, 0, 16 * sizeof(float));
    m[0] = m[5] = m[10] = m[15] = 1.0f;
}

void Multiply(float const* a, float const* b, float* out)
{
    float r[16];
    for (int c = 0; c < 4; ++c)
        for (int rr = 0; rr < 4; ++rr)
            r[c * 4 + rr] = a[0 * 4 + rr] * b[c * 4 + 0] + a[1 * 4 + rr] * b[c * 4 + 1] + a[2 * 4 + rr] * b[c * 4 + 2] +
                            a[3 * 4 + rr] * b[c * 4 + 3];
    std::memcpy(out, r, sizeof(r));
}

void Perspective(float fovY, float aspect, float zNear, float zFar, float* m)
{
    float f = 1.0f / std::tan(fovY * 0.5f);
    std::memset(m, 0, 16 * sizeof(float));
    m[0] = f / aspect;
    m[5] = f;
    m[10] = (zFar + zNear) / (zNear - zFar);
    m[11] = -1.0f;
    m[14] = 2.0f * zFar * zNear / (zNear - zFar);
}

void LookAt(float const* eye, float const* target, float* m)
{
    float f[3] = {target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]};
    float fl = std::sqrt(f[0] * f[0] + f[1] * f[1] + f[2] * f[2]);
    if (fl < 1e-6f) fl = 1.0f;
    for (float& v : f) v /= fl;
    float up[3] = {0, 1, 0};
    float s[3] = {f[1] * up[2] - f[2] * up[1], f[2] * up[0] - f[0] * up[2], f[0] * up[1] - f[1] * up[0]};
    float sl = std::sqrt(s[0] * s[0] + s[1] * s[1] + s[2] * s[2]);
    if (sl < 1e-6f) { s[0] = 1; s[1] = s[2] = 0; sl = 1; }
    for (float& v : s) v /= sl;
    float u[3] = {s[1] * f[2] - s[2] * f[1], s[2] * f[0] - s[0] * f[2], s[0] * f[1] - s[1] * f[0]};
    Identity(m);
    m[0] = s[0]; m[4] = s[1]; m[8] = s[2];
    m[1] = u[0]; m[5] = u[1]; m[9] = u[2];
    m[2] = -f[0]; m[6] = -f[1]; m[10] = -f[2];
    m[12] = -(s[0] * eye[0] + s[1] * eye[1] + s[2] * eye[2]);
    m[13] = -(u[0] * eye[0] + u[1] * eye[1] + u[2] * eye[2]);
    m[14] = f[0] * eye[0] + f[1] * eye[1] + f[2] * eye[2];
}

constexpr float kPi = 3.14159265f;

} // namespace

ViewportRenderer::ViewportRenderer()
{
    EnsureTarget(16, 16); // gives the UI a texture id to bind to before the first real frame
}

ViewportRenderer::~ViewportRenderer()
{
    Release();
    if (_program)
        glDeleteProgram(_program);
}

bool ViewportRenderer::DefaultForestVisible(std::string const& name)
{
    return name == "track.Forest" || name == "item.Forest";
}

void ViewportRenderer::EnsureProgram()
{
    if (_program)
        return;
    std::uint32_t vs = Compile(GL_VERTEX_SHADER, kVertexSource);
    std::uint32_t fs = Compile(GL_FRAGMENT_SHADER, kFragmentSource);
    _program = glCreateProgram();
    glAttachShader(_program, vs);
    glAttachShader(_program, fs);
    glLinkProgram(_program);
    { GLint ok = 0; glGetProgramiv(_program, GL_LINK_STATUS, &ok); char buf[1024]; glGetProgramInfoLog(_program, 1024, nullptr, buf); GSSAR::Logger::Instance().Log(std::string("[Viewport] shader link ") + (ok ? "ok" : "FAILED") + " " + buf); }
    glDeleteShader(vs);
    glDeleteShader(fs);
    _uMvp = glGetUniformLocation(_program, "uMvp");
    _uMode = glGetUniformLocation(_program, "uMode");
    _uColor = glGetUniformLocation(_program, "uColor");
    _uPointSize = glGetUniformLocation(_program, "uPointSize");
}

ViewportRenderer::GpuMesh ViewportRenderer::MakeMesh(std::vector<float> const& vertices, int floatsPerVertex,
                                                     std::vector<std::uint32_t> const* indices)
{
    GpuMesh mesh;
    mesh.Floats = floatsPerVertex;
    mesh.VertexCount = static_cast<int>(vertices.size() / static_cast<std::size_t>(floatsPerVertex));
    if (mesh.VertexCount == 0)
        return mesh;

    for (int i = 0; i < 3; ++i) { mesh.BoundsMin[i] = 1e30f; mesh.BoundsMax[i] = -1e30f; }
    for (int v = 0; v < mesh.VertexCount; ++v)
        for (int i = 0; i < 3; ++i)
        {
            float x = vertices[static_cast<std::size_t>(v) * floatsPerVertex + i];
            if (!std::isfinite(x)) continue;
            mesh.BoundsMin[i] = std::min(mesh.BoundsMin[i], x);
            mesh.BoundsMax[i] = std::max(mesh.BoundsMax[i], x);
        }

    glGenVertexArrays(1, &mesh.Vao);
    glGenBuffers(1, &mesh.Vbo);
    glBindVertexArray(mesh.Vao);
    glBindBuffer(GL_ARRAY_BUFFER, mesh.Vbo);
    glBufferData(GL_ARRAY_BUFFER, static_cast<GLsizeiptr>(vertices.size() * sizeof(float)), vertices.data(), GL_STATIC_DRAW);
    GLsizei stride = static_cast<GLsizei>(floatsPerVertex * sizeof(float));
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, stride, nullptr);
    if (floatsPerVertex >= 6)
    {
        glEnableVertexAttribArray(1);
        glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, stride, reinterpret_cast<void*>(3 * sizeof(float)));
    }
    if (floatsPerVertex == 10 || floatsPerVertex == 13)
    {
        glEnableVertexAttribArray(3);
        glVertexAttribPointer(3, 4, GL_FLOAT, GL_FALSE, stride, reinterpret_cast<void*>(6 * sizeof(float)));
    }
    if (floatsPerVertex == 13)
    {
        glEnableVertexAttribArray(4);
        glVertexAttribPointer(4,3,GL_FLOAT,GL_FALSE,stride,reinterpret_cast<void*>(10*sizeof(float)));
    }
    else if (floatsPerVertex >= 9 && floatsPerVertex != 10)
    {
        glEnableVertexAttribArray(2);
        glVertexAttribPointer(2, 3, GL_FLOAT, GL_FALSE, stride, reinterpret_cast<void*>(6 * sizeof(float)));
    }
    if (indices && !indices->empty())
    {
        glGenBuffers(1, &mesh.Ebo);
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, mesh.Ebo);
        glBufferData(GL_ELEMENT_ARRAY_BUFFER, static_cast<GLsizeiptr>(indices->size() * sizeof(std::uint32_t)), indices->data(),
                     GL_STATIC_DRAW);
        mesh.IndexCount = static_cast<int>(indices->size());
        mesh.Indexed = true;
    }
    else
        mesh.Indexed = false;
    glBindVertexArray(0);
    return mesh;
}

void ViewportRenderer::DestroyMesh(GpuMesh& mesh)
{
    if (mesh.Vao) glDeleteVertexArrays(1, &mesh.Vao);
    if (mesh.Vbo) glDeleteBuffers(1, &mesh.Vbo);
    if (mesh.Ebo) glDeleteBuffers(1, &mesh.Ebo);
    mesh = GpuMesh{};
}

void ViewportRenderer::Release()
{
    if(shadowMap)glDeleteTextures(1,&shadowMap);
    if(shadowFbo)glDeleteFramebuffers(1,&shadowFbo);
    shadowMap=shadowFbo=0;shadowReady=false;
    DestroyMesh(_collision);
    for (auto& m : _forests) DestroyMesh(m);
    _forests.clear();
    for (auto& m : _lines) DestroyMesh(m);
    _lines.clear();
    DestroyMesh(_waypoints);
    DestroyMesh(_triggers);
    DestroyMesh(_locators);
    for (auto& l : _live) DestroyAnimLive(l);
    _live.clear();
}

void ViewportRenderer::SetScene(std::shared_ptr<Backend::TrackScene const> scene)
{
    EnsureProgram();
    Release();
    SetAnimation(-1);
    _layers.HiddenTrees.clear();
    _scene = std::move(scene);
    _previews.SetScene(_scene);
    ClearHighlight();
    if (!_scene)
        return;

    // collision: per-triangle flat normal + surface colour
    {
        std::size_t tris = _scene->CollisionTriangles();
        std::vector<float> v;
        v.reserve(tris * 27);
        for (std::size_t t = 0; t < tris; ++t)
        {
            float const* p = &_scene->Collision[t * 9];
            float ux = p[3] - p[0], uy = p[4] - p[1], uz = p[5] - p[2];
            float vx = p[6] - p[0], vy = p[7] - p[1], vz = p[8] - p[2];
            float nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
            float nl = std::sqrt(nx * nx + ny * ny + nz * nz);
            if (nl > 1e-9f) { nx /= nl; ny /= nl; nz /= nl; } else { nx = 0; ny = 1; nz = 0; }
            auto color = Backend::ColorOf(_scene->CollisionSurface[t]);
            for (int k = 0; k < 3; ++k)
                v.insert(v.end(), {p[k * 3], p[k * 3 + 1], p[k * 3 + 2], nx, ny, nz, color[0], color[1], color[2]});
        }
        _collision = MakeMesh(v, 9, nullptr);
        _collision.Name = "Collision";
    }

    // track scenes: only the visual track + items by default (the rest are cameras, lens flares, shadows); other scenes
    // (racers) show everything
    bool trackScene = false;
    for (auto const& f : _scene->Forests)
        if (f.Name == "track.Forest") trackScene = true;
    for (auto const& f : _scene->Forests)
    {
        std::vector<float> interleaved;
        std::size_t nv = f.Mesh.Vertices.size() / 6;
        auto* capture=Bridge::TintCapture::current;
        auto* colors=capture && capture->forests.contains(int(_forests.size())) ? &capture->forests.at(int(_forests.size())) : nullptr;
        interleaved.reserve(nv * (colors?13:10));
        for (std::size_t v = 0; v < nv; ++v)
        {
            interleaved.insert(interleaved.end(), f.Mesh.Vertices.begin() + static_cast<std::ptrdiff_t>(v * 6), f.Mesh.Vertices.begin() + static_cast<std::ptrdiff_t>(v * 6 + 6));
            for(int j=0;j<4;++j)interleaved.push_back(4*v+j<f.Mesh.Uvs.size()?f.Mesh.Uvs[4*v+j]:0.f);
            if(colors)for(int j=0;j<3;++j)interleaved.push_back(v<colors->size()?1.f-(*colors)[v][j]/255.f:0.f);
        }
        GpuMesh m = MakeMesh(interleaved, colors?13:10, &f.Mesh.Indices);
        m.Name = f.Name;
        _forests.push_back(m);
        if (_layers.ForestVisible.find(f.Name) == _layers.ForestVisible.end())
            _layers.ForestVisible[f.Name] = trackScene ? DefaultForestVisible(f.Name) : f.Name.find("Effect") == std::string::npos;
    }

    // GL textures of the scene (decoded once, shared with the UI previews)
    _texGl.assign(_scene->Textures.size(), 0u);
    _texCutout.assign(_scene->Textures.size(), 0);
    for (std::size_t i = 0; i < _scene->Textures.size(); ++i)
    for (std::size_t i = 0; i < _scene->Textures.size(); ++i)
    {
        int w = 0, h = 0;
        std::uint32_t gl = 0;
        if (_previews.Provide("scenetex_" + std::to_string(i), gl, w, h))
            _texGl[i] = _previews.Straight(static_cast<int>(i));

    }

    for (auto const& line : _scene->RacingLines)
    {
        std::vector<float> v;
        for (auto const& p : line.Points)
            v.insert(v.end(), {p[0], p[1], p[2]});
        if (line.Looping && !line.Points.empty())
            v.insert(v.end(), {line.Points[0][0], line.Points[0][1], line.Points[0][2]});
        _lines.push_back(MakeMesh(v, 3, nullptr));
    }
    auto points = [&](std::vector<Backend::Vec3> const& src) {
        std::vector<float> v;
        for (auto const& p : src)
            v.insert(v.end(), {p[0], p[1], p[2]});
        return MakeMesh(v, 3, nullptr);
    };
    _waypoints = points(_scene->Waypoints);
    _triggers = points(_scene->Triggers);
    _locators = points(_scene->LooseLocators); // locators that place a model are drawn as that model (Items)
    BuildSceneAnimations();

    FrameScene();
}

float ViewportRenderer::SceneRadius() const
{
    if (!_scene || !_scene->HasBounds)
        return 1000.0f;
    float dx = _scene->BoundsMax[0] - _scene->BoundsMin[0];
    float dy = _scene->BoundsMax[1] - _scene->BoundsMin[1];
    float dz = _scene->BoundsMax[2] - _scene->BoundsMin[2];
    return std::max(1.0f, 0.5f * std::sqrt(dx * dx + dy * dy + dz * dz));
}

void ViewportRenderer::FrameScene()
{
    if (_scene && _scene->HasBounds)
        for (int i = 0; i < 3; ++i)
            _target[i] = 0.5f * (_scene->BoundsMin[i] + _scene->BoundsMax[i]);
    else
        _target[0] = _target[1] = _target[2] = 0.0f;
    _framedDist = SceneRadius() * 1.7f;
    _dist = _framedDist;
    _yaw = 0.8f;
    _pitch = 0.65f;
    GSSAR::Logger::Instance().Log("[Viewport] frame: target " + std::to_string(_target[0]) + "," + std::to_string(_target[1]) + "," + std::to_string(_target[2]) + " dist " + std::to_string(_dist) + " radius " + std::to_string(SceneRadius()));
    _fly = false;
}

void ViewportRenderer::FrameBounds(float const* bmin, float const* bmax)
{
    float radius = 0.0f;
    for (int i = 0; i < 3; ++i)
    {
        _target[i] = 0.5f * (bmin[i] + bmax[i]);
        float d = bmax[i] - bmin[i];
        radius += d * d;
    }
    _dist = std::max(4.0f, 0.5f * std::sqrt(radius) * 1.8f);
    _fly = false;
}

void ViewportRenderer::FrameForest(std::string const& name)
{
    for (auto const& m : _forests)
    {
        if (m.Name != name || m.VertexCount == 0)
            continue;
        float radius = 0.0f;
        for (int i = 0; i < 3; ++i)
        {
            _target[i] = 0.5f * (m.BoundsMin[i] + m.BoundsMax[i]);
            float d = m.BoundsMax[i] - m.BoundsMin[i];
            radius += d * d;
        }
        _dist = std::max(5.0f, 0.5f * std::sqrt(radius) * 1.7f);
        _fly = false;
        return;
    }
    FrameScene();
}

void ViewportRenderer::SetCamera(float yawDeg, float pitchDeg, float distanceFactor)
{
    _yaw = yawDeg * kPi / 180.0f;
    _pitch = std::max(-1.5f, std::min(1.5f, pitchDeg * kPi / 180.0f));
    _dist = std::max(1.0f, _framedDist * distanceFactor);
    _fly = false;
}

void ViewportRenderer::SetFly(bool fly)
{
    if (fly == _fly)
        return;
    if (fly)
    {
        float aspect = 1.0f, v[16], p[16], eye[3];
        ComputeCamera(aspect, v, p, eye);
        std::memcpy(_eye, eye, sizeof(eye));
        _fly = true;
    }
    else
    {
        // leave the head where it looks: the orbit target goes back in front of the eye
        float cp = std::cos(_pitch);
        float fwd[3] = {-cp * std::sin(_yaw), -std::sin(_pitch), -cp * std::cos(_yaw)};
        for (int i = 0; i < 3; ++i)
            _target[i] = _eye[i] + fwd[i] * _dist;
        _fly = false;
    }
}

bool ViewportRenderer::Pick(float px, float py, int width, int height, int& forestOut, int& treeOut, int& branchOut) const
{
    if (!_scene || width <= 0 || height <= 0)
        return false;
    // inverse of the model-view-projection used for drawing (column-major, the Y flip of the projection included)
    double a[4][8];
    for (int r = 0; r < 4; ++r)
        for (int c = 0; c < 4; ++c)
        {
            a[r][c] = _mvp[c * 4 + r];
            a[r][c + 4] = r == c ? 1.0 : 0.0;
        }
    for (int i = 0; i < 4; ++i)
    {
        int p = i;
        for (int r = i + 1; r < 4; ++r) if (std::fabs(a[r][i]) > std::fabs(a[p][i])) p = r;
        if (std::fabs(a[p][i]) < 1e-18) return false;
        if (p != i) for (int c = 0; c < 8; ++c) std::swap(a[p][c], a[i][c]);
        double d = a[i][i];
        for (int c = 0; c < 8; ++c) a[i][c] /= d;
        for (int r = 0; r < 4; ++r)
            if (r != i) { double f = a[r][i]; for (int c = 0; c < 8; ++c) a[r][c] -= f * a[i][c]; }
    }
    auto unproject = [&](double nx, double ny, double nz, double* out) {
        double v[4] = {nx, ny, nz, 1.0}, r[4];
        for (int i = 0; i < 4; ++i) r[i] = a[i][4] * v[0] + a[i][5] * v[1] + a[i][6] * v[2] + a[i][7] * v[3];
        for (int i = 0; i < 3; ++i) out[i] = r[i] / r[3];
    };
    // the picture is shown top-down and rendered with a flipped projection: NDC y = 2 * (pixel row / height) - 1
    double nx = 2.0 * px / width - 1.0, ny = 2.0 * py / height - 1.0;
    double p0[3], p1[3];
    unproject(nx, ny, -1.0, p0);
    unproject(nx, ny, 1.0, p1);
    double dir[3] = {p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]};
    double len = std::sqrt(dir[0] * dir[0] + dir[1] * dir[1] + dir[2] * dir[2]);
    if (len < 1e-12) return false;
    for (double& d : dir) d /= len;

    std::set<int> placed;
    for (auto const& in : _scene->Instances)
        if (in.Forest >= 0) placed.insert(in.Forest);
    double best = 1e300;
    bool hit = false;
    for (std::size_t fi = 0; fi < _scene->Forests.size(); ++fi)
    {
        auto const& f = _scene->Forests[fi];
        if (!_layers.Forest || placed.count(static_cast<int>(fi)))
            continue;
        auto vis = _layers.ForestVisible.find(f.Name);
        if (!(vis != _layers.ForestVisible.end() ? vis->second : DefaultForestVisible(f.Name)))
            continue;
        auto hiddenIt = _layers.HiddenTrees.find(f.Name);
        auto const& V = f.Mesh.Vertices;
        auto const& I = f.Mesh.Indices;
        for (auto const& pr : f.Prims)
        {
            if (hiddenIt != _layers.HiddenTrees.end() && hiddenIt->second.count(pr.Tree))
                continue;
            for (std::uint32_t t = pr.IndexStart; t + 2 < pr.IndexStart + pr.IndexCount; t += 3)
            {
                float const* A = &V[static_cast<std::size_t>(I[t]) * 6];
                float const* B = &V[static_cast<std::size_t>(I[t + 1]) * 6];
                float const* C = &V[static_cast<std::size_t>(I[t + 2]) * 6];
                double e1[3] = {B[0] - A[0], B[1] - A[1], B[2] - A[2]}, e2[3] = {C[0] - A[0], C[1] - A[1], C[2] - A[2]};
                double h[3] = {dir[1] * e2[2] - dir[2] * e2[1], dir[2] * e2[0] - dir[0] * e2[2], dir[0] * e2[1] - dir[1] * e2[0]};
                double det = e1[0] * h[0] + e1[1] * h[1] + e1[2] * h[2];
                if (std::fabs(det) < 1e-14) continue;
                double s[3] = {p0[0] - A[0], p0[1] - A[1], p0[2] - A[2]};
                double u = (s[0] * h[0] + s[1] * h[1] + s[2] * h[2]) / det;
                if (u < 0 || u > 1) continue;
                double q[3] = {s[1] * e1[2] - s[2] * e1[1], s[2] * e1[0] - s[0] * e1[2], s[0] * e1[1] - s[1] * e1[0]};
                double v = (dir[0] * q[0] + dir[1] * q[1] + dir[2] * q[2]) / det;
                if (v < 0 || u + v > 1) continue;
                double dist = (e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2]) / det;
                if (dist > 0 && dist < best)
                {
                    best = dist; hit = true;
                    forestOut = static_cast<int>(fi); treeOut = pr.Tree; branchOut = pr.Branch;
                }
            }
        }
    }
    return hit;
}

void ViewportRenderer::Orbit(float dx, float dy)
{
    if (_fly) { Look(dx, dy); return; }
    _yaw -= dx * 0.008f;
    _pitch = std::max(-1.5f, std::min(1.5f, _pitch + dy * 0.008f));
}

void ViewportRenderer::Look(float dx, float dy)
{
    // In fly mode the eye stays put and the view direction turns (mouse up looks up: forward.y = -sin(pitch)).
    _yaw -= dx * 0.005f;
    _pitch = std::max(-1.5f, std::min(1.5f, _pitch + dy * 0.005f));
}

void ViewportRenderer::Pan(float dx, float dy)
{
    float cy = std::cos(_yaw), sy = std::sin(_yaw);
    float cp = std::cos(_pitch), sp = std::sin(_pitch);
    float right[3] = {cy, 0, -sy};
    float up[3] = {-sy * sp, cp, -cy * sp};
    float k = _dist * 0.0016f;
    float* pos = _fly ? _eye : _target;
    for (int i = 0; i < 3; ++i)
        pos[i] += (-dx * right[i] + dy * up[i]) * k;
}

void ViewportRenderer::Zoom(float steps)
{
    if (_fly) { Move(steps * 3.0f, 0, 0, 0.1f); return; }
    _dist = std::max(1.0f, std::min(SceneRadius() * 12.0f, _dist * std::pow(0.88f, steps)));
}

void ViewportRenderer::Move(float forward, float right, float up, float seconds)
{
    if (!_fly)
        SetFly(true);
    float cp = std::cos(_pitch);
    float fwd[3] = {-cp * std::sin(_yaw), -std::sin(_pitch), -cp * std::cos(_yaw)};
    float r[3] = {std::cos(_yaw), 0, -std::sin(_yaw)};
    float speed = SceneRadius() * 0.12f * _flySpeed * seconds;
    for (int i = 0; i < 3; ++i)
        _eye[i] += (fwd[i] * forward + r[i] * right) * speed;
    _eye[1] += up * speed;
}

void ViewportRenderer::ComputeCamera(float aspect, float* view, float* proj, float* eyeOut)
{
    if(_scene && size_t(CameraClip)<_scene->Animations.size()){
        auto& a=_scene->Animations[CameraClip];
        auto& lenses=_scene->Forests[a.Forest].Cameras[a.Tree];
        auto world=Backend::AnimationWorld(a,_animFrame);
        if(size_t(Lens)<lenses.size() && size_t(lenses[Lens].Branch)<world.size()){
            auto& lens=lenses[Lens];
            auto& m=world[lens.Branch];
            // Invert the rigid camera transform, preserving authored roll.
            for(int i=0;i<3;i++)eyeOut[i]=m[4*i+3];
            for(int i=0;i<3;i++){
                float len=std::max(1e-6f,std::hypot(m[i],m[i+4],m[i+8]));
                view[12+i]=0;
                for(int j=0;j<3;j++){
                    view[4*j+i]=m[4*j+i]/len;
                    view[12+i]-=view[4*j+i]*eyeOut[j];
                }
            }
            view[3]=view[7]=view[11]=0;view[15]=1;
            float hfov=lens.Fov>1 && lens.Fov<175?lens.Fov:65;
            Perspective(2*std::atan(std::tan(hfov*kPi/360)/aspect),aspect,0.1f,std::max(10000.f,SceneRadius()*20+100),proj);
            return;
        }
    }
    float cp = std::cos(_pitch);
    float dir[3] = {cp * std::sin(_yaw), std::sin(_pitch), cp * std::cos(_yaw)}; // from target towards the eye
    float eye[3], target[3];
    if (_fly)
    {
        std::memcpy(eye, _eye, sizeof(eye));
        for (int i = 0; i < 3; ++i)
            target[i] = eye[i] - dir[i];
    }
    else
    {
        std::memcpy(target, _target, sizeof(target));
        for (int i = 0; i < 3; ++i)
            eye[i] = target[i] + dir[i] * _dist;
        std::memcpy(_eye, eye, sizeof(eye));
    }
    LookAt(eye, target, view);
    float radius = SceneRadius();
    float zNear = std::max(0.2f, std::min(_fly ? radius * 0.002f : _dist * 0.02f, radius * 0.05f));
    // Imported PC domes keep their original radius even on very small courses.
    Perspective(55.0f * kPi / 180.0f, aspect, zNear, std::max(10000.f,radius * 20.0f + _dist), proj);
    std::memcpy(eyeOut, eye, sizeof(eye));
}

void ViewportRenderer::Draw(GpuMesh const& mesh, std::uint32_t mode, int shadeMode, float const* color, float pointSize)
{
    if (!mesh.Vao || mesh.VertexCount == 0)
        return;
    glUniform1i(_uMode, shadeMode);
    glUniform3fv(_uColor, 1, color);
    glUniform1f(_uPointSize, pointSize);
    if (mesh.Floats < 6) glVertexAttrib3f(1, 0.0f, 1.0f, 0.0f);
    if (mesh.Floats < 9 || mesh.Floats == 8) glVertexAttrib3f(2, 1.0f, 1.0f, 1.0f);
    if (mesh.Floats != 8) glVertexAttrib2f(3, 0.0f, 0.0f);
    glBindVertexArray(mesh.Vao);
    int count = mesh.Indexed ? mesh.IndexCount : mesh.VertexCount;
    if (mesh.Indexed)
        glDrawElements(mode, count, GL_UNSIGNED_INT, nullptr);
    else
        glDrawArrays(mode, 0, count);
    ++_stats.DrawCalls;
    if (mode == GL_TRIANGLES)
        _stats.TrianglesDrawn += count / 3;
}

void ViewportRenderer::EnsureTarget(int width, int height)
{
    if (!_fbo)
    {
        glGenFramebuffers(1, &_fbo);
        glGenTextures(1, &_fboTex);
        glGenRenderbuffers(1, &_fboDepth);
    }
    if (width == _fboW && height == _fboH)
        return;
    _fboW = width;
    _fboH = height;
    glBindTexture(GL_TEXTURE_2D, _fboTex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, width, height, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glBindTexture(GL_TEXTURE_2D, 0);
    glBindRenderbuffer(GL_RENDERBUFFER, _fboDepth);
    glRenderbufferStorage(GL_RENDERBUFFER, GL_DEPTH_COMPONENT24, width, height);
    glBindRenderbuffer(GL_RENDERBUFFER, 0);
    GLint prev = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prev);
    glBindFramebuffer(GL_FRAMEBUFFER, _fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, _fboTex, 0);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, _fboDepth);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE)
        GSSAR::Logger::Instance().Log("[Viewport] render target incomplete");
    glBindFramebuffer(GL_FRAMEBUFFER, static_cast<GLuint>(prev));
}

void ViewportRenderer::ShadowPass(float const* eye,int width,int height)
{
    auto uniform=[&](const char* n){return glGetUniformLocation(_program,n);};
    glUniform1i(uniform("uShadow"),3);
    glUniform1i(uniform("uLighting"),0);
    int climate=_scene->Name.starts_with("BillyHatcher")?1:_scene->Name.starts_with("SeasideHill")?2:0;
    glUniform1i(uniform("uClimate"),_layers.Sunlight?climate:0);
    if(!_layers.Sunlight || _shading!=ShadingMode::Solid || !_viewTextures)return;
    for(size_t i=0;i<_forests.size();++i){
        auto& m=_forests[i];
        if(m.Name!="track_shadow.Forest" || !m.Vao || !m.IndexCount)continue;
        if(!shadowMap){
            glGenTextures(1,&shadowMap);
            glBindTexture(GL_TEXTURE_2D,shadowMap);
            glTexImage2D(GL_TEXTURE_2D,0,GL_DEPTH_COMPONENT24,2048,2048,0,GL_DEPTH_COMPONENT,GL_UNSIGNED_INT,nullptr);
            glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_COMPARE_MODE,GL_COMPARE_REF_TO_TEXTURE);
            glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_COMPARE_FUNC,GL_LEQUAL);
            glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
            glGenFramebuffers(1,&shadowFbo);
        }
        if(!shadowReady || std::abs(eye[0]-shadowCenter[0])>24 || std::abs(eye[1]-shadowCenter[1])>24 || std::abs(eye[2]-shadowCenter[2])>24){
            shadowReady=false;
            glBindFramebuffer(GL_FRAMEBUFFER,shadowFbo);
            glFramebufferTexture2D(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,GL_TEXTURE_2D,shadowMap,0);
            glDrawBuffer(GL_NONE);glReadBuffer(GL_NONE);
            if(glCheckFramebufferStatus(GL_FRAMEBUFFER)!=GL_FRAMEBUFFER_COMPLETE){
                glBindFramebuffer(GL_FRAMEBUFFER,_fbo);return;
            }
            float sun[3]={eye[0]+180,eye[1]+340,eye[2]+120};
            float v[16],p[16]{};
            LookAt(sun,eye,v);
            p[0]=p[5]=1.f/158.f;p[10]=-2.f/800.f;p[14]=-1.f;p[15]=1;
            Multiply(p,v,lightMatrix);
            glViewport(0,0,2048,2048);
            glEnable(GL_DEPTH_TEST);glDepthFunc(GL_LEQUAL);glDisable(GL_CULL_FACE);
            glClear(GL_DEPTH_BUFFER_BIT);
            glUniformMatrix4fv(_uMvp,1,GL_FALSE,lightMatrix);
            glUniform1i(_uMode,9);
            glActiveTexture(GL_TEXTURE3);glBindTexture(GL_TEXTURE_2D,0);
            glActiveTexture(GL_TEXTURE0);glBindVertexArray(m.Vao);
            for(auto& pr:_scene->Forests[i].Prims){
                bool cutout=pr.Blend!=0 && pr.TextureIndex>=0 && size_t(pr.TextureIndex)<_texGl.size() && _texGl[pr.TextureIndex];
                glUniform1i(uniform("uAlphaMode"),cutout?1:0);
                glBindTexture(GL_TEXTURE_2D,cutout?_texGl[pr.TextureIndex]:0);
                glDrawElements(GL_TRIANGLES,pr.IndexCount,GL_UNSIGNED_INT,reinterpret_cast<void*>(uintptr_t(pr.IndexStart)*4));
            }
            glBindVertexArray(0);glBindFramebuffer(GL_FRAMEBUFFER,_fbo);glViewport(0,0,width,height);
            std::copy_n(eye,3,shadowCenter);shadowReady=true;
        }
        glActiveTexture(GL_TEXTURE3);glBindTexture(GL_TEXTURE_2D,shadowMap);glActiveTexture(GL_TEXTURE0);
        glUniformMatrix4fv(uniform("uLight"),1,GL_FALSE,lightMatrix);
        glUniform1i(uniform("uLighting"),1);
        break;
    }
}

void ViewportRenderer::RenderToTarget(int width, int height)
{
    _stats = {};
    if (width < 8 || height < 8)
        return;
    EnsureProgram();
    EnsureTarget(width, height);
    GLint prevFbo = 0;
    glGetIntegerv(GL_FRAMEBUFFER_BINDING, &prevFbo);
    glBindFramebuffer(GL_FRAMEBUFFER, _fbo);
    glViewport(0, 0, width, height);
    glDisable(GL_SCISSOR_TEST);
    glClearColor(0.035f, 0.055f, 0.048f, 1.0f);
    glClearDepth(1.0);
    glDepthMask(GL_TRUE);
    glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
    if (!_scene)
    {
        glBindFramebuffer(GL_FRAMEBUFFER, static_cast<GLuint>(prevFbo));
        return;
    }

    float view[16], proj[16], eye[3];
    ComputeCamera(static_cast<float>(width) / static_cast<float>(height), view, proj, eye);
    // The texture is shown top-down by the UI, GL renders bottom-up: flip Y in the projection.
    for (int i : {1, 5, 9, 13})
        proj[i] = -proj[i];
    Multiply(proj, view, _mvp);

    glUseProgram(_program);
    ShadowPass(eye,width,height);
    glUniformMatrix4fv(_uMvp, 1, GL_FALSE, _mvp);
    glUniform3fv(glGetUniformLocation(_program,"uEye"),1,eye);
    glUniform1f(glGetUniformLocation(_program,"uTime"), std::chrono::duration<float>(std::chrono::steady_clock::now()-_liveStart).count());
    glUniform1i(glGetUniformLocation(_program, "uTex"), 0);
    glUniform1i(glGetUniformLocation(_program, "uTex2"), 1);
    glUniform1i(glGetUniformLocation(_program, "uMask"), 2);
    glUniform1i(glGetUniformLocation(_program, "uLayered"), 0);
    glUniform1i(glGetUniformLocation(_program, "uAlphaMode"), 0);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LEQUAL);
    glDisable(GL_CULL_FACE);
    glDisable(GL_BLEND);
    glEnable(GL_PROGRAM_POINT_SIZE);

    bool wire = _shading == ShadingMode::Wireframe;
    bool surfaces = _shading == ShadingMode::SurfaceTypes;

    // ---- forests ----
    UpdateAnimationMesh();
    // autoplay: every animated tree posed at the current time (30 fps)
    if (_autoplay && !_live.empty())
    {
        double secs = std::chrono::duration<double>(std::chrono::steady_clock::now() - _liveStart).count();
        int frame = static_cast<int>(secs * 30.0);
        for (auto& l : _live)
            UpdateAnimLive(l, frame);
    }
    // Index ranges of the forest meshes that are drawn posed instead (preview tree, autoplayed trees), sorted per forest.
    std::vector<std::vector<std::pair<std::uint32_t, std::uint32_t>>> posedRanges(_forests.size());
    auto addPosed = [&](AnimLive const& l) {
        auto const& c = _scene->Animations[static_cast<std::size_t>(l.Clip)];
        if (c.Forest >= 0 && static_cast<std::size_t>(c.Forest) < posedRanges.size() && l.TreeCount > 0)
            posedRanges[static_cast<std::size_t>(c.Forest)].push_back({l.TreeStart, l.TreeStart + l.TreeCount});
    };
    if (_animClip >= 0)
        addPosed(_prev);
    if (_autoplay)
        for (auto const& l : _live)
            addPosed(l);
    // trees hidden in the object list are left out the same way (and not drawn posed / as instances)
    auto treeHidden = [&](int forest, int tree) {
        if (forest < 0 || static_cast<std::size_t>(forest) >= _forests.size())
            return false;
        auto it = _layers.HiddenTrees.find(_forests[static_cast<std::size_t>(forest)].Name);
        return it != _layers.HiddenTrees.end() && it->second.count(tree) > 0;
    };
    for (std::size_t fi = 0; fi < _forests.size() && fi < _scene->Forests.size(); ++fi)
    {
        auto it = _layers.HiddenTrees.find(_forests[fi].Name);
        if (it == _layers.HiddenTrees.end() || it->second.empty())
            continue;
        for (auto const& t : _scene->Forests[fi].TreeObjects)
            if (it->second.count(t.Tree) && t.IndexCount > 0)
                posedRanges[fi].push_back({t.IndexStart, t.IndexStart + t.IndexCount});
    }
    for (auto& r : posedRanges)
        std::sort(r.begin(), r.end());
    // Draws a forest; trees that are posed (preview / autoplay) are left out here and drawn from their own meshes.
    // clipLo/clipHi: draw only that index range of the forest (one tree, for the locator-placed instances)
    std::uint32_t clipLo = 0, clipHi = 0xFFFFFFFFu;
    auto drawForest = [&](GpuMesh const& m, int mode, float const* color) {
        bool clipped = clipHi != 0xFFFFFFFFu;
        std::size_t fi = static_cast<std::size_t>(&m - _forests.data());
        bool animForest = _animClip >= 0 && m.Name == _animForest;
        // item forests keep all their models stacked at the origin - show only the previewed one
        if (animForest && !clipped && m.Name.rfind("item", 0) == 0)
            return;
        auto const& posed = posedRanges[fi];
        bool skipTree = !clipped && !posed.empty();
        auto isPosed = [&](std::uint32_t index) {
            for (auto const& [lo, hi] : posed)
                if (index >= lo && index < hi)
                    return true;
            return false;
        };
        bool textured = mode == 2 && _viewTextures && _shading == ShadingMode::Solid && fi < _scene->Forests.size() && !_texGl.empty();
        if (!textured && !skipTree && !clipped)
        {
            Draw(m, GL_TRIANGLES, mode, color);
            return;
        }
        glUniform1f(_uPointSize, 1.0f);
        glBindVertexArray(m.Vao);
        auto drawRange = [&](std::uint32_t start, std::uint32_t count) {
            if (count == 0)
                return;
            glDrawElements(GL_TRIANGLES, static_cast<GLsizei>(count), GL_UNSIGNED_INT, reinterpret_cast<void*>(static_cast<std::uintptr_t>(start) * 4));
            ++_stats.DrawCalls;
            _stats.TrianglesDrawn += static_cast<int>(count / 3);
        };
        if (!textured)
        {
            glUniform1i(_uMode, mode);
            glUniform3fv(_uColor, 1, color);
            if (clipped)
            {
                drawRange(clipLo, clipHi - clipLo);
                return;
            }
            std::uint32_t at = 0;
            for (auto const& [lo, hi] : posed)
            {
                if (lo > at)
                    drawRange(at, lo - at);
                at = std::max(at, hi);
            }
            if (at < static_cast<std::uint32_t>(m.IndexCount))
                drawRange(at, static_cast<std::uint32_t>(m.IndexCount) - at);
            return;
        }
        float white[3] = {1.0f, 1.0f, 1.0f};
        float accent[3] = {0.55f, 1.0f, 0.8f};
        float const* tint = m.Name == _highlightForest ? accent : white;
        glUniform3fv(_uColor, 1, tint);
        glActiveTexture(GL_TEXTURE0);
        GLint locAlpha = glGetUniformLocation(_program, "uAlphaMode");
        GLint locLayered = glGetUniformLocation(_program, "uLayered");
        auto glTex = [&](int index) -> std::uint32_t {
            return (index >= 0 && static_cast<std::size_t>(index) < _texGl.size()) ? _texGl[static_cast<std::size_t>(index)] : 0u;
        };
        // Frame all can put the camera outside the opaque Jet Set Radio dome.
        const bool exterior = !_fly && _dist > SceneRadius();
        for (auto const& p : _scene->Forests[fi].Prims)
        {
            if (exterior && p.Material == "JSRF_Skydome_Sky_Hill") continue;
            if (clipped && (p.IndexStart < clipLo || p.IndexStart >= clipHi))
                continue;
            if (skipTree && isPosed(p.IndexStart))
                continue;
            // material blend mode: 0 opaque, 1 alpha test, 2 alpha blend, 4 additive
            int alphaMode = p.Blend == 1 ? 1 : p.Blend == 2 ? 2 : p.Blend == 4 ? 3 : 0;
            bool blended = alphaMode >= 2;
            if (blended != _alphaPass)
                continue;
            if (blended)
                glBlendFunc(GL_SRC_ALPHA, alphaMode == 3 ? GL_ONE : GL_ONE_MINUS_SRC_ALPHA);
            std::uint32_t tex = glTex(p.TextureIndex);
            if (tex)
            {
                std::uint32_t tex2 = glTex(p.Texture2Index), mask = glTex(p.MaskIndex);
                bool layered = tex2 && mask;
                int special = PreviewMaterial(p);
                if((special==3 || special==5) && !tex2) special=0;
                glUniform1i(_uMode, 3);
                glUniform1i(locAlpha, alphaMode);
                glUniform1i(locLayered, special ? special : layered ? 1 : 0);
                glActiveTexture(GL_TEXTURE0);
                glBindTexture(GL_TEXTURE_2D, tex);
                if (layered || special==3 || special==5)
                {
                    glActiveTexture(GL_TEXTURE1);
                    glBindTexture(GL_TEXTURE_2D, tex2);
                    glActiveTexture(GL_TEXTURE2);
                    glBindTexture(GL_TEXTURE_2D, mask);
                    glActiveTexture(GL_TEXTURE0);
                }
                glUniform3fv(_uColor, 1, tint);
            }
            else
            {
                glUniform1i(_uMode, 2);
                glUniform1i(locAlpha, 0);
                glUniform3fv(_uColor, 1, p.BaseColor[0] >= 0.0f ? p.BaseColor.data() : color);
            }
            drawRange(p.IndexStart, p.IndexCount);
        }
        glUniform1i(locLayered, 0);
        glBindTexture(GL_TEXTURE_2D, 0);
    };
    // Draws a posed tree (preview / autoplay) from its own mesh, textured like the forests, in the current pass.
    auto drawLive = [&](AnimLive const& l, float const* color, bool wireLines) {
        if (!l.Mesh.Vao)
            return;
        float white[3] = {1.0f, 1.0f, 1.0f};
        bool texOn = _viewTextures && !wireLines && _shading == ShadingMode::Solid && !_texGl.empty();
        GLint locAlpha = glGetUniformLocation(_program, "uAlphaMode");
        GLint locLayered = glGetUniformLocation(_program, "uLayered");
        glBindVertexArray(l.Mesh.Vao);
        glActiveTexture(GL_TEXTURE0);
        for (auto const& p : l.Prims)
        {
            int blend = p.size() > 3 ? p[3] : 0;
            int alphaMode = blend == 1 ? 1 : blend == 2 ? 2 : blend == 4 ? 3 : 0;
            bool blended = texOn && alphaMode >= 2;
            if (blended != _alphaPass)
                continue;
            auto glTex = [&](int index) -> std::uint32_t {
                return (texOn && index >= 0 && static_cast<std::size_t>(index) < _texGl.size()) ? _texGl[static_cast<std::size_t>(index)] : 0u;
            };
            std::uint32_t tex = glTex(p[2]);
            // layered materials (faces, decals): second texture blended in by the mask, as in the static forest pass
            std::uint32_t tex2 = tex && p.size() > 5 ? glTex(p[4]) : 0u, mask = tex && p.size() > 5 ? glTex(p[5]) : 0u;
            bool layered = tex2 && mask;
            int special = p.size()>7 ? p[7] : 0;
            if (blended)
                glBlendFunc(GL_SRC_ALPHA, alphaMode == 3 ? GL_ONE : GL_ONE_MINUS_SRC_ALPHA);
            glUniform1i(_uMode, wireLines ? 1 : (tex ? 3 : 2));
            glUniform1i(locAlpha, tex ? alphaMode : 0);
            glUniform1i(locLayered, special ? special : layered ? 1 : 0);
            if (layered || special==3 || special==5)
            {
                glActiveTexture(GL_TEXTURE1);
                glBindTexture(GL_TEXTURE_2D, tex2);
                glActiveTexture(GL_TEXTURE2);
                glBindTexture(GL_TEXTURE_2D, mask);
                glActiveTexture(GL_TEXTURE0);
            }
            float base[3] = {0, 0, 0};
            bool hasBase = !tex && !wireLines && p.size() > 6 && p[6] >= 0;
            if (hasBase) { base[0] = static_cast<float>((p[6] >> 16) & 255) / 255.0f; base[1] = static_cast<float>((p[6] >> 8) & 255) / 255.0f; base[2] = static_cast<float>(p[6] & 255) / 255.0f; }
            glUniform3fv(_uColor, 1, tex ? white : hasBase ? base : color);
            glBindTexture(GL_TEXTURE_2D, tex);
            glDrawElements(GL_TRIANGLES, p[1], GL_UNSIGNED_INT, reinterpret_cast<void*>(static_cast<std::uintptr_t>(p[0]) * 4));
            ++_stats.DrawCalls;
            _stats.TrianglesDrawn += p[1] / 3;
        }
        glUniform1i(locAlpha, 0);
        glUniform1i(locLayered, 0);
        glBindTexture(GL_TEXTURE_2D, 0);
    };
    // the autoplayed trees of one forest (not the one the preview shows)
    auto drawLivesOf = [&](std::size_t fi, float const* color, bool wireLines) {
        if (!_autoplay)
            return;
        Backend::AnimClip const* shown = _animClip >= 0 ? &_scene->Animations[static_cast<std::size_t>(_animClip)] : nullptr;
        for (auto const& l : _live)
        {
            auto const& c = _scene->Animations[static_cast<std::size_t>(l.Clip)];
            if (static_cast<std::size_t>(c.Forest) != fi || (shown && shown->Forest == c.Forest && shown->Tree == c.Tree) || treeHidden(c.Forest, c.Tree))
                continue;
            drawLive(l, color, wireLines);
        }
    };
    // Forests whose trees are placed by logic locators (items, props): their own copy sits stacked at the origin,
    // so in a track only the placed instances are drawn (Items toggle).
    std::vector<char> placedForest(_forests.size(), 0);
    for (auto const& in : _scene->Instances)
        if (in.Forest >= 0 && static_cast<std::size_t>(in.Forest) < placedForest.size())
            placedForest[static_cast<std::size_t>(in.Forest)] = 1;
    auto drawInstances = [&](bool wireLines) {
        if (!_layers.Items)
            return;
        float itemColor[3] = {0.90f, 0.70f, 0.30f};
        for (auto const& in : _scene->Instances)
        {
            if (in.Forest < 0 || static_cast<std::size_t>(in.Forest) >= _forests.size() || treeHidden(in.Forest, in.Tree))
                continue;
            auto const& sf = _scene->Forests[static_cast<std::size_t>(in.Forest)];
            Backend::SceneObject const* tree = nullptr;
            for (auto const& t : sf.TreeObjects)
                if (t.Tree == in.Tree) { tree = &t; break; }
            if (!tree || tree->IndexCount == 0)
                continue;
            float x = in.Rotation[0], y = in.Rotation[1], z = in.Rotation[2], w = in.Rotation[3];
            float len = std::sqrt(x * x + y * y + z * z + w * w);
            if (len < 1e-6f) { x = y = z = 0.0f; w = 1.0f; } else { x /= len; y /= len; z /= len; w /= len; }
            float model[16] = {1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y), 0,
                               2 * (x * y - w * z), 1 - 2 * (x * x + z * z), 2 * (y * z + w * x), 0,
                               2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y), 0,
                               in.Position[0], in.Position[1], in.Position[2], 1};
            float mvp[16];
            Multiply(_mvp, model, mvp);
            glUniformMatrix4fv(_uMvp, 1, GL_FALSE, mvp);
            if (AnimLive const* l = _autoplay ? LiveFor(in.Forest, in.Tree) : nullptr)
            {
                drawLive(*l, itemColor, wireLines);
                continue;
            }
            clipLo = tree->IndexStart;
            clipHi = tree->IndexStart + tree->IndexCount;
            drawForest(_forests[static_cast<std::size_t>(in.Forest)], wireLines ? 1 : 2, itemColor);
        }
        clipLo = 0;
        clipHi = 0xFFFFFFFFu;
        glUniformMatrix4fv(_uMvp, 1, GL_FALSE, _mvp);
    };
    if (_layers.Forest)
    {
        for (auto const& m : _forests)
        {
            auto vis = _layers.ForestVisible.find(m.Name);
            bool show = vis != _layers.ForestVisible.end() ? vis->second : DefaultForestVisible(m.Name);
            if (m.Name == _objForest && _objCount > 0 && m.Indexed)
            {
                // the selected hierarchy object is always shown (even when its forest is hidden), in the accent colour
                float hl[3] = {0.45f, 1.0f, 0.75f};
                glEnable(GL_POLYGON_OFFSET_FILL);
                glPolygonOffset(-2.0f, -2.0f);
                glUniform1i(_uMode, 2);
                glUniform3fv(_uColor, 1, hl);
                glBindVertexArray(m.Vao);
                glDrawElements(GL_TRIANGLES, static_cast<GLsizei>(_objCount), GL_UNSIGNED_INT, reinterpret_cast<void*>(static_cast<std::uintptr_t>(_objStart) * 4));
                glDisable(GL_POLYGON_OFFSET_FILL);
                _stats.TrianglesDrawn += static_cast<int>(_objCount / 3);
            }
            if (!show || m.VertexCount == 0 || placedForest[static_cast<std::size_t>(&m - _forests.data())])
                continue;
            bool highlight = m.Name == _highlightForest;
            float color[3];
            if (m.Name == "track.Forest") { color[0] = 0.52f; color[1] = 0.60f; color[2] = 0.55f; }
            else if (m.Name == "item.Forest") { color[0] = 0.90f; color[1] = 0.70f; color[2] = 0.30f; }
            else { color[0] = 0.45f; color[1] = 0.62f; color[2] = 0.78f; }
            if (highlight) { color[0] = 0.45f; color[1] = 1.0f; color[2] = 0.75f; }
            if (surfaces) { color[0] *= 0.35f; color[1] *= 0.35f; color[2] *= 0.35f; }
            if (wire)
            {
                glPolygonMode(GL_FRONT_AND_BACK, GL_LINE);
                drawForest(m, 1, color);
                drawLivesOf(static_cast<std::size_t>(&m - _forests.data()), color, true);
                glPolygonMode(GL_FRONT_AND_BACK, GL_FILL);
            }
            else
            {
                glEnable(GL_POLYGON_OFFSET_FILL);
                glPolygonOffset(surfaces ? 2.0f : 1.0f, 1.0f);
                drawForest(m, 2, color);
                drawLivesOf(static_cast<std::size_t>(&m - _forests.data()), color, false);
                glDisable(GL_POLYGON_OFFSET_FILL);
            }
        }
    }
    if (wire)
    {
        glPolygonMode(GL_FRONT_AND_BACK, GL_LINE);
        drawInstances(true);
        glPolygonMode(GL_FRONT_AND_BACK, GL_FILL);
    }
    else
    {
        glEnable(GL_POLYGON_OFFSET_FILL);
        glPolygonOffset(1.0f, 1.0f);
        drawInstances(false);
        glDisable(GL_POLYGON_OFFSET_FILL);
    }

    // ---- blended pass: textures with alpha (decals, shadows, ice / snow layers, foliage), after all opaque geometry ----
    if (_layers.Forest && _viewTextures && _shading == ShadingMode::Solid)
    {
        _alphaPass = true;
        glEnable(GL_BLEND);
        glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA); // textures are premultiplied
        glDepthMask(GL_FALSE);
        glEnable(GL_POLYGON_OFFSET_FILL);
        glPolygonOffset(-1.0f, -1.0f);
        float grey[3] = {0.6f, 0.6f, 0.6f};
        for (auto const& m : _forests)
        {
            auto vis = _layers.ForestVisible.find(m.Name);
            bool show = vis != _layers.ForestVisible.end() ? vis->second : DefaultForestVisible(m.Name);
            if (show && m.VertexCount > 0 && !placedForest[static_cast<std::size_t>(&m - _forests.data())])
            {
                drawForest(m, 2, grey);
                drawLivesOf(static_cast<std::size_t>(&m - _forests.data()), grey, false);
            }
        }
        drawInstances(false);
        if (_animClip >= 0)
            drawLive(_prev, grey, false);
        glDisable(GL_POLYGON_OFFSET_FILL);
        glDepthMask(GL_TRUE);
        glDisable(GL_BLEND);
        _alphaPass = false;
    }

    // ---- animation preview: the posed tree, always visible, textured like the scene ----
    if (_animClip >= 0 && _prev.Mesh.Vao)
    {
        float orange[3] = {1.0f, 0.62f, 0.28f};
        if (wire)
            glPolygonMode(GL_FRONT_AND_BACK, GL_LINE);
        drawLive(_prev, orange, wire);
        if (wire)
            glPolygonMode(GL_FRONT_AND_BACK, GL_FILL);
    }
    // ---- collision ----
    if (_layers.Collision && _collision.VertexCount > 0)
    {
        if (surfaces)
        {
            static float const dummy[3] = {1, 1, 1};
            glEnable(GL_POLYGON_OFFSET_FILL);
            glPolygonOffset(-1.0f, -1.0f);
            Draw(_collision, GL_TRIANGLES, 0, dummy);
            glDisable(GL_POLYGON_OFFSET_FILL);
        }
        else if (_viewSurfWire)
        {
            // Solid/wireframe: outline only, so it doesn't fight with the visual meshes for the same pixels.
            float color[3] = {0.20f, 0.85f, 0.78f};
            glEnable(GL_POLYGON_OFFSET_LINE);
            glPolygonOffset(-2.0f, -2.0f);
            glPolygonMode(GL_FRONT_AND_BACK, GL_LINE);
            Draw(_collision, GL_TRIANGLES, 1, color);
            glPolygonMode(GL_FRONT_AND_BACK, GL_FILL);
            glDisable(GL_POLYGON_OFFSET_LINE);
        }
    }

    // ---- navigation / logic: drawn over everything ----
    glDisable(GL_DEPTH_TEST);
    if (_layers.Navigation)
    {
        for (std::size_t i = 0; _layers.Lines && i < _lines.size(); ++i)
        {
            bool hl = static_cast<int>(i) == _highlightLine;
            float color[3] = {hl ? 1.0f : 0.98f, hl ? 0.95f : 0.62f, hl ? 0.45f : 0.20f};
            Draw(_lines[i], GL_LINE_STRIP, 1, color);
            if (hl)
                Draw(_lines[i], GL_POINTS, 1, color, 6.0f);
        }
        if (_layers.Waypoints)
        {
            float color[3] = {0.35f, 0.85f, 1.0f};
            if (_highlightWaypoints) { color[0] = 1.0f; color[1] = 1.0f; color[2] = 1.0f; }
            Draw(_waypoints, GL_POINTS, 1, color, _highlightWaypoints ? 7.0f : 4.0f);
        }
    }
    if (_layers.Logic)
    {
        float trig[3] = {1.0f, 0.35f, 0.75f}, loc[3] = {0.75f, 0.55f, 1.0f};
        Draw(_triggers, GL_POINTS, 1, trig, 9.0f);
        Draw(_locators, GL_POINTS, 1, loc, 6.0f);
    }

    glBindVertexArray(0);
    glUseProgram(0);
    glDisable(GL_PROGRAM_POINT_SIZE);
    glDisable(GL_SCISSOR_TEST);
    { static int reported = 0; GLenum e = glGetError(); if (e != GL_NO_ERROR && reported++ < 5) GSSAR::Logger::Instance().Log("[Viewport] GL error " + std::to_string(e)); }
    glBindFramebuffer(GL_FRAMEBUFFER, static_cast<GLuint>(prevFbo));
}

} // namespace GSSAR::Graphics

namespace GSSAR::Graphics {

void ViewportRenderer::DestroyAnimLive(AnimLive& live)
{
    DestroyMesh(live.Mesh);
    live = AnimLive{};
}

bool ViewportRenderer::BuildAnimLive(int clipIndex, AnimLive& live)
{
    DestroyAnimLive(live);
    if (!_scene || clipIndex < 0 || static_cast<std::size_t>(clipIndex) >= _scene->Animations.size())
        return false;
    auto const& clip = _scene->Animations[static_cast<std::size_t>(clipIndex)];
    if (clip.Forest < 0 || static_cast<std::size_t>(clip.Forest) >= _scene->Forests.size())
        return false;
    auto const& forest = _scene->Forests[static_cast<std::size_t>(clip.Forest)];
    for (auto const& t : forest.TreeObjects)
        if (t.Tree == clip.Tree)
        {
            live.TreeStart = t.IndexStart;
            live.TreeCount = t.IndexCount;
        }
    // posed vertices: every vertex the tree's primitives use. Bone holds the owning branch for rigid
    // primitives, or -2 - skinIndex for skinned ones (influences in forest.Skin).
    std::unordered_map<std::uint32_t, std::uint32_t> remap;
    std::vector<std::uint32_t> indices;
    for (auto const& p : forest.Prims)
    {
        if (p.Tree != clip.Tree)
            continue;
        std::uint32_t start = static_cast<std::uint32_t>(indices.size());
        for (std::uint32_t i = 0; i < p.IndexCount; ++i)
        {
            std::uint32_t orig = forest.Mesh.Indices[p.IndexStart + i];
            auto [it, fresh] = remap.emplace(orig, static_cast<std::uint32_t>(live.Verts.size()));
            if (fresh)
            {
                live.Verts.push_back(orig);
                if (p.SkinOffset >= 0 && orig >= p.VertexStart && orig < p.VertexStart + p.VertexCount)
                    live.Bone.push_back(-2 - static_cast<int>(p.SkinOffset + (orig - p.VertexStart)));
                else
                    live.Bone.push_back(p.Branch);
            }
            indices.push_back(it->second);
        }
        int packedBase = -1;
        if (p.BaseColor[0] >= 0.0f)
            packedBase = (static_cast<int>(p.BaseColor[0] * 255.0f + 0.5f) << 16) | (static_cast<int>(p.BaseColor[1] * 255.0f + 0.5f) << 8) | static_cast<int>(p.BaseColor[2] * 255.0f + 0.5f);
        live.Prims.push_back({static_cast<int>(start), static_cast<int>(p.IndexCount), p.TextureIndex, p.Blend, p.Texture2Index, p.MaskIndex, packedBase, PreviewMaterial(p)});
    }
    if (indices.empty())
        return false;
    live.Clip = clipIndex;
    std::vector<float> verts(live.Verts.size() * 10, 0.0f);
    live.Mesh = MakeMesh(verts, 10, &indices);
    return true;
}

void ViewportRenderer::UpdateAnimLive(AnimLive& live, int frameIn)
{
    if (live.Clip < 0 || !_scene || !live.Mesh.Vao)
        return;
    auto const& clip = _scene->Animations[static_cast<std::size_t>(live.Clip)];
    int frame = clip.Frames > 0 ? ((frameIn % clip.Frames) + clip.Frames) % clip.Frames : 0;
    if (frame == live.Built)
        return;
    live.Built = frame;
    auto palette = Backend::AnimationPalette(clip, frame);
    auto const& forest = _scene->Forests[static_cast<std::size_t>(clip.Forest)];
    auto const& mesh = forest.Mesh;
    std::size_t nb = static_cast<std::size_t>(std::max(1, clip.Bones));
    std::vector<float> verts(live.Verts.size() * 10);
    auto apply = [](std::array<float, 16> const& m, float const* src, float w, float* acc) {
        for (int r = 0; r < 3; ++r)
        {
            acc[r] += w * (m[r * 4] * src[0] + m[r * 4 + 1] * src[1] + m[r * 4 + 2] * src[2] + m[r * 4 + 3]);
            acc[3 + r] += w * (m[r * 4] * src[3] + m[r * 4 + 1] * src[4] + m[r * 4 + 2] * src[5]);
        }
    };
    for (std::size_t i = 0; i < live.Verts.size(); ++i)
    {
        std::uint32_t ov = live.Verts[i];
        float const* src = &mesh.Vertices[static_cast<std::size_t>(ov) * 6];
        float* dst = &verts[i * 10];
        float acc[6] = {0, 0, 0, 0, 0, 0};
        bool visible = true;
        int bone = live.Bone[i];
        if (bone <= -2)
        {
            auto const& s = forest.Skin[static_cast<std::size_t>(-2 - bone)];
            float used = 0.0f;
            for (std::size_t k = 0; k < 4; ++k)
            {
                int b = s.Branch[k];
                if (b < 0 || s.Weight[k] <= 0.0f || static_cast<std::size_t>(b) >= palette.size())
                    continue;
                apply(palette[static_cast<std::size_t>(b)], src, s.Weight[k], acc);
                used += s.Weight[k];
            }
            if (used <= 0.0f)
                std::memcpy(acc, src, sizeof(acc));
        }
        else if (bone >= 0 && static_cast<std::size_t>(bone) < palette.size())
        {
            apply(palette[static_cast<std::size_t>(bone)], src, 1.0f, acc);
            if (static_cast<std::size_t>(bone) < nb && !clip.Visible.empty())
                visible = clip.Visible[static_cast<std::size_t>(frame) * nb + static_cast<std::size_t>(bone)] != 0;
        }
        else
            std::memcpy(acc, src, sizeof(acc));
        if (!visible)
            acc[0] = acc[1] = acc[2] = std::numeric_limits<float>::quiet_NaN(); // hidden branch: degenerate, dropped by the GPU
        std::memcpy(dst, acc, sizeof(acc));
        for(int j=0;j<4;++j)dst[6+j]=4*size_t(ov)+j<mesh.Uvs.size()?mesh.Uvs[4*size_t(ov)+j]:0.f;
    }
    glBindBuffer(GL_ARRAY_BUFFER, live.Mesh.Vbo);
    glBufferSubData(GL_ARRAY_BUFFER, 0, static_cast<GLsizeiptr>(verts.size() * sizeof(float)), verts.data());
    glBindBuffer(GL_ARRAY_BUFFER, 0);
}

void ViewportRenderer::SetAnimation(int clipIndex)
{
    _animClip = -1;
    _animForest.clear();
    if (!BuildAnimLive(clipIndex, _prev))
        return;
    auto const& clip = _scene->Animations[static_cast<std::size_t>(clipIndex)];
    _animClip = clipIndex;
    _animForest = _scene->Forests[static_cast<std::size_t>(clip.Forest)].Name;
    int skinned = 0;
    for (int b : _prev.Bone) skinned += b <= -2 ? 1 : 0;
    GSSAR::Logger::Instance().Log("[Anim] preview mesh: " + std::to_string(_prev.Verts.size()) + " vertices, " +
                                  std::to_string(_prev.Prims.size()) + " primitives (" + std::to_string(skinned) + " skinned vertices)");
    UpdateAnimationMesh();
}

void ViewportRenderer::UpdateAnimationMesh()
{
    if (_animClip >= 0)
        UpdateAnimLive(_prev, _animFrame);
}

void ViewportRenderer::BuildSceneAnimations()
{
    for (auto& l : _live) DestroyAnimLive(l);
    _live.clear();
    _liveStart = std::chrono::steady_clock::now();
    if (!_scene)
        return;
    // one looping clip per tree: "Auto", else "Idle" / "Loop" - event clips (Start, Hit, Expire, Create, ...) are
    // one-shots the game plays on demand, looping them looks wrong
    auto rank = [](std::string const& name) {
        std::string n = name;
        for (auto& ch : n) ch = static_cast<char>(std::tolower(static_cast<unsigned char>(ch)));
        if (n == "speed1") return 4;
        if (n == "auto") return 3;
        if (n.rfind("idle", 0) == 0) return 2;
        if (n.find("loop") != std::string::npos) return 1;
        return 0;
    };
    std::map<std::pair<int, int>, int> pick;
    for (std::size_t i = 0; i < _scene->Animations.size(); ++i)
    {
        auto const& c = _scene->Animations[i];
        int r = rank(c.Name);
        if (!c.Decoded || c.MovingBones <= 0 || c.Frames <= 1 || r == 0)
            continue;
        auto key = std::make_pair(c.Forest, c.Tree);
        auto it = pick.find(key);
        if (it == pick.end() || r > rank(_scene->Animations[static_cast<std::size_t>(it->second)].Name))
            pick[key] = static_cast<int>(i);
    }
    for (auto const& [key, clip] : pick)
    {
        AnimLive live;
        if (BuildAnimLive(clip, live))
            _live.push_back(std::move(live));
    }
    GSSAR::Logger::Instance().Log("[Anim] autoplay: " + std::to_string(_live.size()) + " animated trees");
}

ViewportRenderer::AnimLive const* ViewportRenderer::LiveFor(int forest, int tree) const
{
    for (auto const& l : _live)
    {
        auto const& c = _scene->Animations[static_cast<std::size_t>(l.Clip)];
        if (c.Forest == forest && c.Tree == tree)
            return &l;
    }
    return nullptr;
}

void ViewportRenderer::FrameAnimation()
{
    if (_animClip < 0 || !_scene)
        return;
    auto const& clip = _scene->Animations[static_cast<std::size_t>(_animClip)];
    auto const& mesh = _scene->Forests[static_cast<std::size_t>(clip.Forest)].Mesh;
    float lo[3] = {1e30f, 1e30f, 1e30f}, hi[3] = {-1e30f, -1e30f, -1e30f};
    for (std::uint32_t v : _prev.Verts)
        for (int k = 0; k < 3; ++k)
        {
            float x = mesh.Vertices[static_cast<std::size_t>(v) * 6 + static_cast<std::size_t>(k)];
            lo[k] = std::min(lo[k], x);
            hi[k] = std::max(hi[k], x);
        }
    GSSAR::Logger::Instance().Log("[Anim] frame bounds " + std::to_string(lo[0]) + "," + std::to_string(lo[1]) + "," + std::to_string(lo[2]) + " .. " + std::to_string(hi[0]) + "," + std::to_string(hi[1]) + "," + std::to_string(hi[2]));
    if (!_prev.Verts.empty())
        FrameBounds(lo, hi);
}

} // namespace GSSAR::Graphics







