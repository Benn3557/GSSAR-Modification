#pragma once
// Track scene data for the viewport, decoded from a track's .zif/.zig pair (SIF CPU data + GPU data) with the
// CppSLib backend: collision triangles (COLI), forest meshes (FORE), navigation (TRAK), logic (LOGC).
// Everything is world-space and ready to upload - no GL in here, so it can be loaded on a worker thread.
#include <array>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <memory>
#include <string>
#include <vector>

namespace GSSAR::Backend {

using LogFn = std::function<void(std::string const&)>;
using Vec3 = std::array<float, 3>;

struct SceneMesh
{
    std::string Name;
    std::vector<float> Vertices;        // pos3 + normal3 per vertex
    std::vector<float> Uvs;             // u,v per vertex (export only)
    std::vector<std::uint32_t> Indices; // triangle list
};

// One selectable piece of a forest's hierarchy (a tree, or a branch that carries geometry). Its triangles are the
// contiguous index range [IndexStart, IndexStart + IndexCount) of the forest's merged mesh.
struct SceneObject
{
    std::string Name;
    int Tree = -1;
    int Branch = -1;                     // -1 = the whole tree
    int Depth = 0;                       // nesting of the branch inside its tree (0 = root)
    std::uint32_t IndexStart = 0;
    std::uint32_t IndexCount = 0;
    int Triangles = 0;
    int Branches = 0;                    // trees only: number of branches with geometry
};

// A drawn primitive of the merged mesh with the material it uses (needed to export objects with their textures).
struct PrimRange
{
    int Tree = -1;
    int Branch = -1;
    std::uint32_t IndexStart = 0;
    std::uint32_t IndexCount = 0;
    std::string Material;
    std::string Texture;                 // name of the first texture of the material ("" = none)
    int TextureIndex = -1;               // index into TrackScene::Textures (-1 = untextured)
    std::string Texture2;                // two-layer materials: second colour texture, blended by Mask
    std::string Mask;
    int Texture2Index = -1;
    int MaskIndex = -1;
    int Blend = 0;                       // material blend mode (Unknown_0x64): 0 opaque, 1 alpha test, 2 alpha blend, 4 additive
    std::uint32_t VertexStart = 0;       // vertex range of the merged mesh this primitive owns
    std::uint32_t VertexCount = 0;
    std::int64_t SkinOffset = -1;        // skinned primitives: first entry in ForestGroup::Skin (one per vertex)
    // the material as stored in the data (kept so an export can be cooked back)
    int MaterialHash = 0, PixelShaderFlags = 0;
    std::vector<float> MaterialFloats;
    std::array<std::vector<int>, 6> MaterialLayers;
    std::vector<std::pair<std::string, int>> MaterialTextures;   // (texture name, flags) in the material's order
    std::array<float, 3> BaseColor{-1, -1, -1}; // untextured PS3 materials: diffuse colour from the material's parameter list (-1 = none)
};

struct SceneTexture
{
    std::string Forest;
    std::string Name;
    int Width = 0, Height = 0, Mips = 1;
    std::string Format;                  // "DXT1" / "DXT3" / "DXT5" / "RGBA8" / "unsupported"
    bool Cubemap = false;
    std::vector<std::uint8_t> Dds;       // the complete DDS file
};

// Skin influences of one vertex of a skinned primitive: tree branch indices (already mapped through the mesh bone table)
struct SkinVertex
{
    std::array<std::int16_t, 4> Branch{-1, -1, -1, -1};
    std::array<float, 4> Weight{0, 0, 0, 0};
};

// The branch hierarchy of a tree (bind pose local transforms), for every tree - not only animated ones.
struct TreeSkeleton
{
    std::vector<int> Parent;           // per branch, -1 = root
    std::vector<std::string> Name;
    std::vector<int> Flags;
    std::vector<float> Trs;            // Branches x 10: T(3) R(4, xyzw) S(3)
};

// The inverse bind matrix a mesh stores for a branch (row-major, row vector convention: translation in the last row).
struct SkinBind
{
    int Branch = 0;
    std::array<float, 16> Inverse{};
};

struct LightRecord
{
    int Branch = 0, Type = 0, Falloff = 0;
    float InnerCone = 0, OuterCone = 0;
    bool Shadow = false;
    std::array<float, 4> ShadowColor{};
};

struct CameraRecord
{
    int Branch = 0, Type = 0;
    float Fov = 0;
};

struct ForestGroup
{
    std::string Name;                    // e.g. "track.Forest"
    int Trees = 0;
    int Branches = 0;
    int Primitives = 0;
    int Triangles = 0;
    int Vertices = 0;
    int Textures = 0;
    int Animations = 0;
    SceneMesh Mesh;                      // all trees of this forest, merged
    std::vector<SceneObject> TreeObjects;
    std::vector<SceneObject> BranchObjects;
    std::vector<PrimRange> Prims;
    std::vector<SkinVertex> Skin;
    int Hash = 0;                        // forest name hash (as referenced by logic locators)
    std::vector<int> TreeHashes;         // per tree index
    std::vector<int> TreeNameHashes;     // sumoHash of the tree (root branch) name, per tree index
    int SkinnedPrims = 0;
    std::vector<TreeSkeleton> Skeletons;            // per tree index
    std::vector<std::vector<SkinBind>> SkinBinds;   // per tree index: inverse bind matrices of the branches meshes are skinned to
    std::vector<std::vector<LightRecord>> Lights;   // per tree index
    std::vector<std::vector<CameraRecord>> Cameras; // per tree index
};

// Navigation as stored in the TRAK chunk (waypoints with links, racing lines, track markers, starts), for the export to Unity.
struct NavWaypointRec
{
    Vec3 Pos{}, Dir{}, Up{};
    std::string Name;
    float TrackDist = 0, TargetSpeed = 1, SnowLevel = 0;
    int Flags = 0, Permissions = 0;
};
struct NavLinkRec
{
    int From = -1, To = -1;
    Vec3 Right{}, Left{}, FromToNormal{};
    float Length = 0, Width = 0;
};
struct NavSegRec
{
    Vec3 Line{}, SafeLine{};
    float Scalar = 0.5f, SafeScalar = 0.5f, Length = 0;
    int Link = -1, TurnType = 0;
    float SmoothLeft = 0, SmoothRight = 0;
};
struct NavRacingLineRec
{
    std::vector<NavSegRec> Segments;
    bool Looping = false;
    int Permissions = 0;
    float TotalLength = 0, TotalBaseTime = 0;
};
struct NavMarkerRec
{
    Vec3 Pos{}, Dir{}, Up{};
    int Type = 0, Value = 0, Flags = 0, Waypoint = -1, Linked = -1;
    float Radius = 0, TrackDist = 0, JumpSpeed = 0;
    std::string Text;
};
struct NavStartRec
{
    int DriveMode = 0, Marker = -1;
};
struct NavRecord
{
    std::vector<NavWaypointRec> Waypoints;
    std::vector<NavLinkRec> Links;
    std::vector<NavRacingLineRec> RacingLines;
    std::vector<NavMarkerRec> Markers;
    std::vector<NavStartRec> Starts;
    float TotalTrackDist = 0, LowestPoint = 0, HighestPoint = 0;
    bool Present = false;
};

struct NavLine
{
    std::vector<Vec3> Points;
    bool Looping = false;
    float Length = 0.0f;
};

// One animation of one tree, decoded at load time by the (experimental) CppSLib type-6..10 decoder.
// Samples: Frames x Bones entries of T(3) R(4, quaternion xyzw) S(3) = 10 floats. Bind pose + parents of the tree are kept
// so a frame can be turned into per-bone matrices (world_anim * inverse(world_bind)).
// A logic locator that places a forest tree (instance) in the world.
struct TreeInstance
{
    int Forest = -1;
    int Tree = -1;
    std::array<float, 3> Position{};
    std::array<float, 4> Rotation{0, 0, 0, 1};
};

struct AnimClip
{
    int Forest = -1;
    int Tree = -1;
    int Index = -1;                      // animation index within the tree
    std::string Name;
    std::string TreeName;
    int Type = 0;
    float Fps = 30.0f;
    int Frames = 0;
    int Bones = 0;
    int UvBones = 0;
    int FloatStreams = 0;
    bool Decoded = false;
    std::string Note;                    // why it could not be decoded
    int MovingBones = 0;                 // bones whose sampled pose changes over the clip
    std::vector<float> Samples;
    std::vector<std::uint8_t> Visible;   // Frames x Bones
    std::vector<float> BindTrs;          // Bones x 10
    std::vector<int> Parents;            // per branch
    // raw type 1 / 4 data as read by the CppSLib loader (the decoders for these live in GSSAR)
    std::vector<std::uint32_t> Masks;
    std::vector<std::int16_t> Streams;
    std::vector<float> Floats;           // type 4: packed floats
    std::vector<float> Vectors;          // type 1: packed float4s (4 per entry)
    std::vector<int> VectorOffsets;      // type 1: 2 per bone
};

// Per-bone 4x4 row-major matrices (column-vector convention) that move the bind-pose world geometry of each branch to
// its pose at `frame`. Empty when the clip is not decoded.
std::vector<std::array<float, 16>> AnimationPalette(AnimClip const& clip, int frame);

void DumpForestTree(std::filesystem::path const& pack, std::string const& track, std::string const& treeFilter, LogFn const& log);
void DumpChunks(std::filesystem::path const& pack, std::string const& track, LogFn const& log);
void DumpMaterials(std::filesystem::path const& pack, std::string const& track, LogFn const& log);

// The raw records of the logic chunk (LOGC), kept for the export to Unity and for the object catalog.
struct LocatorRecord
{
    int GroupHash = 0, LocatorHash = 0, ForestHash = 0, TreeHash = 0, SetupHash = 0, AnimInstanceHash = 0, SubDataHash = 0, Flags = 0, Health = 0;
    float SequenceStart = 0, SequenceInterSpawn = 0, PlaybackSpeed = 0;
    std::array<float, 4> Position{}, Rotation{};
};

struct TriggerRecord
{
    int NameHash = 0, Flags = 0;
    std::array<float, 4> Position{}, Normal{};
    std::array<std::array<float, 4>, 4> Vertices{};
    std::vector<std::pair<int, int>> Attributes;   // (name hash, packed value)
};

struct TrackScene
{
    std::string Name;
    std::string Source;                  // "<pack>::<entry>"

    std::vector<float> Collision;        // 9 floats per triangle
    std::vector<std::uint32_t> CollisionSurface; // surface-type hash per triangle
    std::array<int, 4> SurfaceCategoryCounts{}; // triangles per SurfaceCategory (Track/Offtrack/Barrier/Other)
    std::vector<ForestGroup> Forests;
    std::vector<Vec3> Waypoints;
    std::vector<NavLine> RacingLines;
    int NavLinks = 0;
    int NavStarts = 0;
    std::vector<Vec3> Triggers;
    std::vector<Vec3> Locators;
    std::vector<Vec3> LooseLocators;       // locators that place no model (shown as points)
    std::vector<SceneTexture> Textures;
    std::vector<AnimClip> Animations;
    std::vector<TreeInstance> Instances;   // trees placed by logic locators (items, props)
    NavRecord Nav;
    std::vector<LocatorRecord> LocatorRecords;
    std::vector<TriggerRecord> TriggerRecords;

    bool Ps3 = false;                      // decoded from big endian (PS3) data

    Vec3 BoundsMin{0, 0, 0};
    Vec3 BoundsMax{0, 0, 0};
    bool HasBounds = false;

    std::size_t CollisionTriangles() const { return Collision.size() / 9; }
    void IncludeBounds(Vec3 const& p);
};

// Loads Resource/Tracks/<trackFile>.zif/.zig from a Tracks.xpac. Returns null and fills `error` on failure.
std::unique_ptr<TrackScene> LoadTrackScene(std::filesystem::path const& tracksPack, std::string const& trackFile,
                                           LogFn const& log, std::string& error);


// The scene of an already decoded sif chunk container + gpu data pair (what LoadTrackScene builds after reading the pack).
std::unique_ptr<TrackScene> LoadTrackSceneFromBuffers(std::vector<std::uint8_t> const& sif, std::vector<std::uint8_t> const& gpu,
                                                      std::string const& trackFile, std::string const& source, LogFn const& log,
                                                      std::string& error);

// A scene straight from disk: <name>.sif with <name>.sig next to it (raw), or <name>.zif with <name>.zig (packed).
// `referencePack`: a PC Tracks.xpac. PS3 textures whose pixel data does not decode to an image (the .sig of some DLC tracks stores
// them elsewhere) are replaced by the same-named texture of the PC track with the same file name; without one they become flat colours.
std::unique_ptr<TrackScene> LoadTrackSceneFromFiles(std::filesystem::path const& sifFile, LogFn const& log, std::string& error,
                                                    std::filesystem::path const& referencePack = {});

// True when the pack contains the track's .zif (cheap - no decoding).
bool TrackExistsInPack(std::filesystem::path const& tracksPack, std::string const& trackFile);

} // namespace GSSAR::Backend
