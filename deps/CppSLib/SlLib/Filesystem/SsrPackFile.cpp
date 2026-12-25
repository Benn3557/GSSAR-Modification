#include "SsrPackFile.hpp"

#include "SlLib/Extensions/ByteReaderExtensions.hpp"
#include "SlLib/Utilities/SlUtil.hpp"

#include <algorithm>
#include <algorithm>
#include <array>
#include <cctype>
#include <fstream>
#include <limits>
#include <sstream>
#include <span>
#include <stdexcept>
#include <string>
#include <vector>
#include <zlib.h>

namespace SlLib::Filesystem {

using namespace SlLib::Extensions;

namespace {

template <std::size_t N>
void writeInt32LE(std::array<std::uint8_t, N>& buffer, std::size_t offset, std::int32_t value)
{
    buffer[offset + 0] = static_cast<std::uint8_t>(value);
    buffer[offset + 1] = static_cast<std::uint8_t>(value >> 8);
    buffer[offset + 2] = static_cast<std::uint8_t>(value >> 16);
    buffer[offset + 3] = static_cast<std::uint8_t>(value >> 24);
}

std::vector<std::uint8_t> decompressZlib(std::span<const std::uint8_t> source, std::size_t destinationSize)
{
    std::vector<std::uint8_t> destination(destinationSize);

    z_stream stream{};
    stream.next_in = const_cast<std::uint8_t*>(source.data());
    stream.avail_in = static_cast<uInt>(source.size());
    stream.next_out = destination.data();
    stream.avail_out = static_cast<uInt>(destination.size());

    if (inflateInit(&stream) != Z_OK) {
        throw std::runtime_error("Failed to initialize zlib inflater.");
    }

    const int result = inflate(&stream, Z_FINISH);
    inflateEnd(&stream);
    if (result != Z_STREAM_END) {
        throw std::runtime_error("Failed to decompress SsrPackFile entry.");
    }

    return destination;
}

void writeEntry(std::fstream& stream, SsrPackFileEntry const& entry)
{
    std::array<std::uint8_t, 20> header{};
    writeInt32LE(header, 0, entry.FilenameHash);
    writeInt32LE(header, 4, static_cast<int>(entry.Offset));
    writeInt32LE(header, 8, entry.Size);
    writeInt32LE(header, 12, entry.CompressedSize);
    writeInt32LE(header, 16, entry.Flags);

    stream.seekp(entry.TempHackEntryFileOffset, std::ios::beg);
    stream.write(reinterpret_cast<char*>(header.data()), static_cast<std::streamsize>(header.size()));
    if (!stream) {
        throw std::runtime_error("Failed to update SSR pack entry header.");
    }
}

} // namespace

SsrPackFile::SsrPackFile(std::filesystem::path path)
    : _path(std::move(path))
{
    if (!std::filesystem::exists(_path)) {
        throw std::runtime_error("SSR pack file not found: " + _path.string());
    }

    std::ifstream file(_path, std::ios::binary);
    if (!file) {
        throw std::runtime_error("Failed to open SSR pack file: " + _path.string());
    }

    std::array<std::uint8_t, 24> header{};
    file.read(reinterpret_cast<char*>(header.data()), static_cast<std::streamsize>(header.size()));
    if (!file) {
        throw std::runtime_error("Failed to read SSR pack file header.");
    }

    std::vector<std::uint8_t> table;
    _header = header;
    const int entryCount = Extensions::readInt32(header, 12);
    if (entryCount < 0) {
        throw std::runtime_error("Invalid SSR pack entry count.");
    }

    table.resize(static_cast<std::size_t>(entryCount) * 20);
    file.read(reinterpret_cast<char*>(table.data()), static_cast<std::streamsize>(table.size()));
    if (!file) {
        throw std::runtime_error("Failed to read SSR pack entry table.");
    }

    const std::span<const std::uint8_t> tableSpan(table);
    for (int i = 0; i < entryCount; ++i) {
        std::size_t offset = static_cast<std::size_t>(i * 20);
        SsrPackFileEntry entry;
        entry.FilenameHash = Extensions::readInt32(tableSpan, static_cast<int>(offset + 0));
        entry.Offset = static_cast<std::uint32_t>(Extensions::readInt32(tableSpan, static_cast<int>(offset + 4)));
        entry.Size = Extensions::readInt32(tableSpan, static_cast<int>(offset + 8));
        entry.CompressedSize = Extensions::readInt32(tableSpan, static_cast<int>(offset + 12));
        entry.Flags = Extensions::readInt32(tableSpan, static_cast<int>(offset + 16));
        entry.TempHackEntryFileOffset = 24 + static_cast<int>(offset);
        _entries.push_back(std::move(entry));
    }
}

bool SsrPackFile::DoesFileExist(std::string const& path) const
{
    const int hash = GetFilenameHash(path);
    return std::any_of(_entries.begin(), _entries.end(), [&](SsrPackFileEntry const& entry) {
        return entry.FilenameHash == hash;
    });
}

std::vector<std::uint8_t> SsrPackFile::GetFile(std::string const& path)
{
    return GetFileByHash(static_cast<std::uint32_t>(GetFilenameHash(path)));
}

bool SsrPackFile::DoesFileExistByHash(std::uint32_t hash) const
{
    return std::any_of(_entries.begin(), _entries.end(), [&](SsrPackFileEntry const& e) { return static_cast<std::uint32_t>(e.FilenameHash) == hash; });
}

std::vector<std::uint32_t> SsrPackFile::ListHashes() const
{
    std::vector<std::uint32_t> r;
    r.reserve(_entries.size());
    for (auto const& e : _entries) r.push_back(static_cast<std::uint32_t>(e.FilenameHash));
    return r;
}

SsrPackFileEntry& SsrPackFile::GetFileEntryByHash(std::uint32_t hash)
{
    auto it = std::find_if(_entries.begin(), _entries.end(), [&](SsrPackFileEntry const& e) { return static_cast<std::uint32_t>(e.FilenameHash) == hash; });
    if (it == _entries.end()) throw std::runtime_error("SSR pack entry not found: hash " + std::to_string(hash));
    return *it;
}

std::vector<std::uint8_t> SsrPackFile::GetFileByHash(std::uint32_t hash)
{
    SsrPackFileEntry& entry = GetFileEntryByHash(hash);
    std::ifstream file(_path, std::ios::binary);
    if (!file) {
        throw std::runtime_error("Failed to open SSR pack file for reading.");
    }

    file.seekg(entry.Offset, std::ios::beg);
    const std::size_t bytesToRead = static_cast<std::size_t>(entry.CompressedSize);
    std::vector<std::uint8_t> buffer(bytesToRead);
    file.read(reinterpret_cast<char*>(buffer.data()), static_cast<std::streamsize>(bytesToRead));
    if (!file) {
        throw std::runtime_error("Failed to read SSR pack entry data.");
    }

    if (entry.CompressedSize != entry.Size) {
        return decompressZlib(buffer, static_cast<std::size_t>(entry.Size));
    }

    return buffer;
}

std::pair<std::unique_ptr<std::istream>, std::size_t> SsrPackFile::GetFileStream(std::string const& path)
{
    SsrPackFileEntry& entry = GetFileEntry(path);

    if (entry.CompressedSize != entry.Size) {
        std::vector<std::uint8_t> decompressed = GetFile(path);
        auto stream = std::make_unique<std::stringstream>(std::ios::binary);
        stream->write(reinterpret_cast<const char*>(decompressed.data()), static_cast<std::streamsize>(decompressed.size()));
        stream->seekg(0, std::ios::beg);
        return {std::move(stream), decompressed.size()};
    }

    auto stream = std::make_unique<std::ifstream>(_path, std::ios::binary);
    if (!stream || !*stream) {
        throw std::runtime_error("Failed to open SSR pack stream.");
    }

    stream->seekg(entry.Offset, std::ios::beg);
    return {std::move(stream), static_cast<std::size_t>(entry.Size)};
}

void SsrPackFile::AddFile(std::string path, std::vector<std::uint8_t> const& data)
{
    if (DoesFileExist(path)) {
        SetFile(path, data);
        return;
    }

    EnsureSlack(1);   // the table must never grow into the first data block

    const std::size_t aligned = Utilities::align(data.size(), 0x800);
    std::vector<std::uint8_t> buffer(aligned);
    std::fill(buffer.begin(), buffer.end(), 0);
    std::copy(data.begin(), data.end(), buffer.begin());

    std::uint32_t offset = 0;
    {
        std::fstream file(_path, std::ios::binary | std::ios::in | std::ios::out);
        if (!file) {
            throw std::runtime_error("Failed to open SSR pack file for writing.");
        }
        file.seekp(0, std::ios::end);
        offset = static_cast<std::uint32_t>(file.tellp());
        file.write(reinterpret_cast<const char*>(buffer.data()), static_cast<std::streamsize>(buffer.size()));
        if (!file) {
            throw std::runtime_error("Failed to append SSR pack entry.");
        }
    }

    SsrPackFileEntry entry{};
    entry.FilenameHash = GetFilenameHash(path);
    entry.Offset = offset;
    entry.Size = static_cast<int>(data.size());
    entry.CompressedSize = static_cast<int>(data.size());
    entry.Flags = 0;
    entry.Path = std::move(path);
    _entries.push_back(entry);
    WriteSortedTable();   // keeps the rows sorted by hash (the game binary-searches them)
}

void SsrPackFile::AddAlias(std::string const& existingPath, std::string path)
{
    if (DoesFileExist(path)) return;
    SsrPackFileEntry source = GetFileEntry(existingPath);
    EnsureSlack(1);
    source.FilenameHash = GetFilenameHash(path);
    source.Path = std::move(path);
    _entries.push_back(source);
    WriteSortedTable();
}

void SsrPackFile::SetFile(std::string path, std::vector<std::uint8_t> const& data)
{
    SetFileByHash(static_cast<std::uint32_t>(GetFilenameHash(path)), data);
}

void SsrPackFile::SetFileByHash(std::uint32_t hash, std::vector<std::uint8_t> const& data)
{
    SsrPackFileEntry& entry = GetFileEntryByHash(hash);
    std::fstream file(_path, std::ios::binary | std::ios::in | std::ios::out);
    if (!file) {
        throw std::runtime_error("Failed to open SSR pack file for updating.");
    }

    if (entry.CompressedSize >= static_cast<int>(data.size())) {
        file.seekp(entry.Offset, std::ios::beg);
        std::vector<std::uint8_t> buffer(entry.CompressedSize);
        std::fill(buffer.begin(), buffer.end(), 0);
        std::copy(data.begin(), data.end(), buffer.begin());
        file.write(reinterpret_cast<const char*>(buffer.data()), static_cast<std::streamsize>(buffer.size()));
        entry.Size = static_cast<int>(data.size());
        entry.CompressedSize = static_cast<int>(data.size());
    } else {
        const std::size_t aligned = Utilities::align(data.size(), 0x800);
        std::vector<std::uint8_t> buffer(aligned);
        std::fill(buffer.begin(), buffer.end(), 0);
        std::copy(data.begin(), data.end(), buffer.begin());

        file.seekp(0, std::ios::end);
        entry.Offset = static_cast<std::uint32_t>(file.tellp());
        file.write(reinterpret_cast<const char*>(buffer.data()), static_cast<std::streamsize>(buffer.size()));
        entry.Size = static_cast<int>(data.size());
        entry.CompressedSize = static_cast<int>(data.size());
    }

    writeEntry(file, entry);
}

int SsrPackFile::TableLimitBytes() const
{
    const int cap = Extensions::readInt32(_header, 8);
    if (cap != 0) return cap;
    std::uint32_t lo = std::numeric_limits<std::uint32_t>::max();
    for (auto const& e : _entries) if (e.Offset != 0 && e.Offset < lo) lo = e.Offset;
    return lo == std::numeric_limits<std::uint32_t>::max() ? 24 + static_cast<int>(_entries.size()) * 20 : static_cast<int>(lo);
}

SsrPackFile::TableInfo SsrPackFile::GetTableInfo() const
{
    TableInfo info;
    info.Count = static_cast<int>(_entries.size());
    info.CapacityBytes = TableLimitBytes();
    info.SlackEntries = (info.CapacityBytes - 24 - info.Count * 20) / 20;
    info.Sorted = true;
    for (std::size_t i = 1; i < _entries.size(); ++i)
        if (static_cast<std::uint32_t>(_entries[i].FilenameHash) < static_cast<std::uint32_t>(_entries[i - 1].FilenameHash)) { info.Sorted = false; break; }
    std::error_code ec;
    info.FileLength = std::filesystem::file_size(_path, ec);
    return info;
}

void SsrPackFile::WriteSortedTable()
{
    std::stable_sort(_entries.begin(), _entries.end(), [](SsrPackFileEntry const& a, SsrPackFileEntry const& b) {
        return static_cast<std::uint32_t>(a.FilenameHash) < static_cast<std::uint32_t>(b.FilenameHash);
    });
    std::fstream file(_path, std::ios::binary | std::ios::in | std::ios::out);
    if (!file) throw std::runtime_error("Failed to open SSR pack file for writing the table.");
    writeInt32LE(_header, 12, static_cast<int>(_entries.size()));
    file.seekp(0, std::ios::beg);
    file.write(reinterpret_cast<char*>(_header.data()), static_cast<std::streamsize>(_header.size()));
    for (std::size_t i = 0; i < _entries.size(); ++i) {
        _entries[i].TempHackEntryFileOffset = 24 + static_cast<int>(i) * 20;
        writeEntry(file, _entries[i]);
    }
    if (!file) throw std::runtime_error("Failed to write the SSR pack table.");
}

bool SsrPackFile::EnsureSlack(int minSlack)
{
    TableInfo info = GetTableInfo();
    if (info.SlackEntries >= minSlack) return false;
    const int oldCap = info.CapacityBytes;
    const int newCap = static_cast<int>(Utilities::align(24 + (info.Count + minSlack) * 20, 0x800));
    const int delta = newCap - oldCap;
    if (delta <= 0) return false;

    std::filesystem::path tmp = _path; tmp += ".grow";
    {
        std::ifstream src(_path, std::ios::binary);
        std::ofstream dst(tmp, std::ios::binary | std::ios::trunc);
        if (!src || !dst) throw std::runtime_error("Failed to open files for growing the SSR pack table.");
        std::array<std::uint8_t, 24> hdr = _header;
        if (Extensions::readInt32(hdr, 8) != 0) writeInt32LE(hdr, 8, newCap);
        dst.write(reinterpret_cast<char*>(hdr.data()), 24);
        std::array<std::uint8_t, 20> row{};
        for (auto const& e : _entries) {
            writeInt32LE(row, 0, e.FilenameHash);
            writeInt32LE(row, 4, e.Offset == 0 ? 0 : static_cast<int>(e.Offset) + delta);
            writeInt32LE(row, 8, e.Size);
            writeInt32LE(row, 12, e.CompressedSize);
            writeInt32LE(row, 16, e.Flags);
            dst.write(reinterpret_cast<char*>(row.data()), 20);
        }
        std::vector<char> buf(4u << 20);
        src.seekg(24 + static_cast<std::streamoff>(_entries.size()) * 20, std::ios::beg);
        std::streamoff left = oldCap - (24 + static_cast<std::streamoff>(_entries.size()) * 20);
        while (left > 0 && src) { src.read(buf.data(), std::min<std::streamoff>(left, buf.size())); auto n = src.gcount(); if (n <= 0) break; dst.write(buf.data(), n); left -= n; }
        std::vector<char> zeros(static_cast<std::size_t>(delta), 0);
        dst.write(zeros.data(), zeros.size());
        while (src.read(buf.data(), buf.size()) || src.gcount() > 0) dst.write(buf.data(), src.gcount());
        if (!dst) throw std::runtime_error("Failed to write the grown SSR pack file.");
    }
    std::filesystem::rename(tmp, _path);
    if (Extensions::readInt32(_header, 8) != 0) writeInt32LE(_header, 8, newCap);
    for (auto& e : _entries) if (e.Offset != 0) e.Offset += static_cast<std::uint32_t>(delta);
    return true;
}

void SsrPackFile::Rebuild()
{
    int size = Utilities::align(24 + static_cast<int>(_entries.size()) * 20, 0x800);
    for (auto& entry : _entries) {
        entry.Offset = static_cast<std::uint32_t>(size);
        size = Utilities::align(size + entry.CompressedSize, 0x800);
    }
}

void SsrPackFile::Dispose()
{
}

SsrPackFileEntry& SsrPackFile::GetFileEntry(std::string const& path)
{
    const int hash = GetFilenameHash(path);
    auto it = std::find_if(_entries.begin(), _entries.end(),
                           [&](SsrPackFileEntry const& entry) { return entry.FilenameHash == hash; });

    if (it == _entries.end()) {
        throw std::runtime_error("SSR pack entry not found: " + path);
    }

    return *it;
}

std::int32_t SsrPackFile::GetFilenameHash(std::string const& input)
{
    std::string normalized = ".\\";
    normalized.reserve(input.size() + 2);
    for (char c : input) {
        char converted = (c == '/') ? '\\' : c;
        converted = static_cast<char>(std::toupper(static_cast<unsigned char>(converted)));
        normalized.push_back(converted);
    }

    std::uint32_t hash = 0;
    for (int i = static_cast<int>(normalized.size()) - 1; i >= 0; --i) {
        hash = hash * 0x83u + static_cast<unsigned char>(normalized[i]);
    }

    return static_cast<std::int32_t>(hash);
}

} // namespace SlLib::Filesystem
