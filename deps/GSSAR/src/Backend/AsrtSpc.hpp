#pragma once
// ASRT ".cpu.spc" / ".gpu.spc" resource databases (Win32 layout, little endian): a sequence of resource chunks, each
// followed by its relocation chunk. The chunk payloads stay in the two big file buffers; ChunkView reads them the way
// the SlLib ResourceLoadContext does (pointers are chunk-relative; a relocation flag says whether they point into the
// gpu data).
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

namespace GSSAR::Backend {

// SlResourceType values (see SlLib/Resources/Database/SlResourceType)
namespace SpcType
{
constexpr int SlMaterial2 = 0x0109c979;
constexpr int SlModel = 0x031912ca;
constexpr int SlResourceCollision = 0x0bb762d5;
constexpr int SlTexture = 0x0c82d1d6;
}

struct SpcChunk
{
    int Type = 0;
    int Version = 0;
    bool IsResource = false;
    int Id = 0;                        // resource hash
    std::string Name;
    std::size_t CpuOff = 0, CpuSize = 0;
    std::size_t GpuOff = 0, GpuSize = 0;
    std::vector<std::pair<int, int>> Relocs; // (offset in chunk, value), sorted by offset
};

struct SpcFile
{
    std::vector<std::uint8_t> Cpu, Gpu;
    std::vector<SpcChunk> Chunks;

    bool Load(std::vector<std::uint8_t> cpu, std::vector<std::uint8_t> gpu, std::string& error);
    SpcChunk const* FindResource(int type, int id) const;
    SpcChunk const* FindByPartialName(int type, std::string const& part) const; // case-insensitive
};

// Read access to one chunk (Win32, 4 byte pointers).
struct ChunkView
{
    SpcFile const* File = nullptr;
    SpcChunk const* Chunk = nullptr;

    std::uint8_t const* Data() const { return File->Cpu.data() + Chunk->CpuOff; }
    std::size_t Size() const { return Chunk->CpuSize; }
    std::uint8_t const* Gpu() const { return File->Gpu.data() + Chunk->GpuOff; }
    std::size_t GpuSize() const { return Chunk->GpuSize; }
    int Version() const { return Chunk->Version; }

    bool Has(std::size_t off, std::size_t len) const { return off + len <= Size(); }
    std::int32_t I32(std::size_t off) const
    {
        std::int32_t v = 0;
        if (Has(off, 4)) std::memcpy(&v, Data() + off, 4);
        return v;
    }
    std::int16_t I16(std::size_t off) const
    {
        std::int16_t v = 0;
        if (Has(off, 2)) std::memcpy(&v, Data() + off, 2);
        return v;
    }
    std::uint8_t U8(std::size_t off) const { return Has(off, 1) ? Data()[off] : 0; }
    float F32(std::size_t off) const
    {
        float v = 0;
        if (Has(off, 4)) std::memcpy(&v, Data() + off, 4);
        return v;
    }

    // Pointer stored at `off`. 0 when the stored value is 0 and not relocated (NULL). `gpu` is set when it points into
    // the gpu data.
    int Ptr(std::size_t off, bool* gpu = nullptr) const;
    std::string Str(std::size_t ptrOff) const;   // string pointer stored at ptrOff
    std::string CStr(std::size_t addr) const;    // zero terminated string at addr
};

std::string ShortName(std::string const& name);  // "scene.mb:folder|model" -> "model"; strips a path / extension

} // namespace GSSAR::Backend
