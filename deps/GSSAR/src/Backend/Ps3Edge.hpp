#pragma once
// PS3 (big endian) forest primitives. A primitive's "packed" block (pointer at primitive +0x90, chunk relative) starts with a
// table of (size, pointer) slots, 8 bytes each:
//   slot 08 (+0x40): the triangle indices, Sony EDGE compressed
//   slot 14 (+0x70): positions, big endian float3
//   slot 15 (+0x78): morph / extra positions (not used yet)
// slot08 header (big endian): u16 out-of-sequence delta count, u16 delta offset, u16 control bytes, u8 bits per delta, u8 pad.
// The number of triangles is not stored: the coded stream has to consume exactly vertexCount + deltaCount sequence entries.
#include <cstdint>
#include <span>
#include <vector>

namespace GSSAR::Backend {

struct Ps3Segment
{
    std::uint32_t Table = 0;   // chunk offset of the segment's slot table
    std::uint32_t FirstVertex = 0;
    std::uint32_t Vertices = 0;
};

struct Ps3Primitive
{
    std::vector<Ps3Segment> Segments;
    std::vector<float> Positions;          // xyz per vertex
    std::vector<std::uint32_t> Indices;    // triangle list
    std::vector<std::uint32_t> PackedNormals; // slot 17: one X11Y11Z10 word per vertex (first word of a 12 byte record); empty when absent
    std::vector<std::uint8_t> Skin;        // 8 bytes per vertex: 4 x (weight u8, palette index u8); empty when unskinned
};

// Sony EDGE compressed index stream -> triangle list. Fails (false) when the stream does not describe exactly
// `vertexCount` vertices. `raw` must start at the slot08 header.
bool DecodeEdgeIndices(std::span<const std::uint8_t> raw, std::uint32_t vertexCount, std::vector<std::uint32_t>& out);

// Why primitives were not decoded (debug)
struct Ps3FailStats
{
    int TableOutOfRange = 0, EmptySlots = 0, BadSizes = 0, PointerOutOfRange = 0, EdgeMismatch = 0;
};
Ps3FailStats& Ps3Stats();

// Reads slot 14 / slot 08 of the packed block at `packedRel` inside `chunk` (the whole forest chunk data).
// `base`: chunk offset that all stream pointers are relative to (the GPU part of the forest resource starts there). Pass 0xFFFFFFFF
// and it is searched for (a slot table and its EDGE stream have to agree exactly); the found value is returned in `base`.
// `vcHint` (0 = unknown): the vertex count from the primitive's vertex stream, which pins the count exactly.
bool DecodePs3Primitive(std::span<const std::uint8_t> chunk, std::uint32_t packedRel, std::uint32_t& base, Ps3Primitive& out, std::uint32_t vcHint = 0);

} // namespace GSSAR::Backend
