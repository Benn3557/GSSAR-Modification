#include "Column.hpp"

#include <cstring>
#include <stdexcept>
#include "SlLib/Utilities/SlUtil.hpp"
#include <variant>

namespace SlLib::Excel {

const Cell* Column::GetParamByName(int32_t hash) const
{
    for (auto& cell : Cells) {
        if (cell.Name == hash) {
            return &cell;
        }
    }
    return nullptr;
}

const Cell* Column::GetParamByName(std::string_view name) const
{
    return GetParamByName(SlLib::Utilities::sumoHash(name));
}

float Column::GetFloat(std::string_view name, float fallback) const
{
    const Cell* cell = GetParamByName(name);
    if (cell == nullptr || cell->Type != CellType::Float()) {
        return fallback;
    }
    if (auto value = std::get_if<float>(&cell->Value)) {
        return *value;
    }
    return fallback;
}

int32_t Column::GetInt(std::string_view name, int32_t fallback) const
{
    const Cell* cell = GetParamByName(name);
    if (cell == nullptr || cell->Type != CellType::Int()) {
        return fallback;
    }
    if (auto value = std::get_if<int32_t>(&cell->Value)) {
        return *value;
    }
    return fallback;
}

uint32_t Column::GetUint(std::string_view name, uint32_t fallback) const
{
    const Cell* cell = GetParamByName(name);
    if (cell == nullptr || cell->Type != CellType::Uint()) {
        return fallback;
    }
    if (auto value = std::get_if<uint32_t>(&cell->Value)) {
        return *value;
    }
    return fallback;
}

std::string Column::GetString(std::string_view name, std::string fallback) const
{
    const Cell* cell = GetParamByName(name);
    if (cell == nullptr || cell->Type != CellType::String()) {
        return fallback;
    }
    if (auto value = std::get_if<std::string>(&cell->Value)) {
        return *value;
    }
    return fallback;
}

Column Column::Load(std::span<const std::uint8_t> data, std::size_t offset)
{
    Column column;
    column.Name = SlLib::Extensions::readString(data, offset + 8);

    int32_t count = SlLib::Extensions::readInt32(data, offset);
    for (int32_t i = 0; i < count; ++i) {
        std::size_t entry = offset + 0x48 + i * 0xc;

        int32_t name = SlLib::Extensions::readInt32(data, entry);
        int32_t type = SlLib::Extensions::readInt32(data, entry + 4);
        CellValue value;

        if (type == CellType::String()) {
            int32_t stringOffset = SlLib::Extensions::readInt32(data, entry + 8);
            value = SlLib::Extensions::readString(data, static_cast<std::size_t>(stringOffset));
        } else if (type == CellType::Int()) {
            value = SlLib::Extensions::readInt32(data, entry + 8);
        } else if (type == CellType::Uint()) {
            value = static_cast<uint32_t>(SlLib::Extensions::readInt32(data, entry + 8));
        } else if (type == CellType::Float()) {
            value = SlLib::Extensions::readFloat(data, entry + 8);
        } else {
            throw std::runtime_error("Invalid data type found in column data!");
        }

        column.Cells.emplace_back(name, type, std::move(value));
    }

    return column;
}

namespace {
void putInt(std::vector<std::uint8_t>& b, std::size_t off, std::int32_t v)
{
    if (b.size() < off + 4) b.resize(off + 4, 0);
    for (int i = 0; i < 4; ++i) b[off + i] = static_cast<std::uint8_t>(static_cast<std::uint32_t>(v) >> (8 * i));
}
void putFixed(std::vector<std::uint8_t>& b, std::size_t off, const std::string& s, std::size_t width)
{
    if (s.size() >= width) throw std::runtime_error("string too long for fixed field: " + s);
    for (std::size_t i = 0; i < s.size(); ++i) b[off + i] = static_cast<std::uint8_t>(s[i]);
}
} // namespace

Cell* Column::FindCell(int32_t hash)
{
    for (auto& cell : Cells) if (cell.Name == hash) return &cell;
    return nullptr;
}

void Column::SetString(int32_t hash, std::string value)
{
    if (Cell* c = FindCell(hash)) { c->Type = CellType::String(); c->Value = std::move(value); }
    else Cells.emplace_back(hash, CellType::String(), std::move(value));
}
void Column::SetString(std::string_view name, std::string value) { SetString(SlLib::Utilities::sumoHash(name), std::move(value)); }

void Column::SetInt(std::string_view name, int32_t value)
{
    const int32_t hash = SlLib::Utilities::sumoHash(name);
    if (Cell* c = FindCell(hash)) { c->Type = CellType::Int(); c->Value = value; }
    else Cells.emplace_back(hash, CellType::Int(), value);
}

void Column::SetUint(int32_t hash, uint32_t value)
{
    if (Cell* c = FindCell(hash)) { c->Type = CellType::Uint(); c->Value = value; }
    else Cells.emplace_back(hash, CellType::Uint(), value);
}
void Column::SetUint(std::string_view name, uint32_t value) { SetUint(SlLib::Utilities::sumoHash(name), value); }

uint32_t Column::GetUintLoose(std::string_view name, uint32_t fallback) const
{
    const Cell* c = GetParamByName(name);
    if (!c) return fallback;
    if (auto u = std::get_if<uint32_t>(&c->Value)) return *u;
    if (auto i = std::get_if<int32_t>(&c->Value)) return static_cast<uint32_t>(*i);
    return fallback;
}

std::string Column::GetStringLoose(std::string_view name, std::string fallback) const
{
    const Cell* c = GetParamByName(name);
    if (c) if (auto s = std::get_if<std::string>(&c->Value)) return *s;
    return fallback;
}

void Column::Save(std::vector<std::uint8_t>& buffer) const
{
    const std::size_t offset = buffer.size();
    buffer.resize(offset + 0x48 + Cells.size() * 0xc, 0);
    putInt(buffer, offset, static_cast<std::int32_t>(Cells.size()));
    putInt(buffer, offset + 4, SlLib::Utilities::sumoHash(Name));
    putFixed(buffer, offset + 8, Name, 0x40);
    for (std::size_t i = 0; i < Cells.size(); ++i) {
        const Cell& cell = Cells[i];
        const std::size_t co = offset + 0x48 + i * 0xc;
        putInt(buffer, co, cell.Name);
        putInt(buffer, co + 4, cell.Type);
        if (cell.Type == CellType::String()) {
            const std::size_t so = buffer.size();
            const auto& s = std::get<std::string>(cell.Value);
            buffer.insert(buffer.end(), s.begin(), s.end());
            buffer.push_back(0);
            putInt(buffer, co + 8, static_cast<std::int32_t>(so));
        } else if (cell.Type == CellType::Float()) {
            float f = std::get<float>(cell.Value);
            std::int32_t bits; std::memcpy(&bits, &f, 4);
            putInt(buffer, co + 8, bits);
        } else if (cell.Type == CellType::Uint()) {
            putInt(buffer, co + 8, static_cast<std::int32_t>(std::get<uint32_t>(cell.Value)));
        } else {
            putInt(buffer, co + 8, std::get<int32_t>(cell.Value));
        }
    }
}

} // namespace SlLib::Excel
