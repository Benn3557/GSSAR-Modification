#include "Worksheet.hpp"

#include <algorithm>
#include <stdexcept>
#include "SlLib/Utilities/SlUtil.hpp"

namespace SlLib::Excel {

Column* Worksheet::GetColumnByName(std::string_view name)
{
    auto it = std::find_if(Columns.begin(), Columns.end(), [&](const Column& column) {
        return column.Name == name;
    });
    return it == Columns.end() ? nullptr : &*it;
}

const Column* Worksheet::GetColumnByName(std::string_view name) const
{
    auto it = std::find_if(Columns.begin(), Columns.end(), [&](const Column& column) {
        return column.Name == name;
    });
    return it == Columns.end() ? nullptr : &*it;
}

Worksheet Worksheet::Load(std::span<const std::uint8_t> data, std::size_t offset)
{
    Worksheet worksheet;
    worksheet.Name = SlLib::Extensions::readString(data, offset + 4);

    int32_t count = SlLib::Extensions::readInt32(data, offset + 0x44);
    for (int32_t i = 0; i < count; ++i) {
        std::size_t entry = offset + 0x48 + i * 4;
        std::size_t columnOffset =
            static_cast<std::size_t>(SlLib::Extensions::readInt32(data, entry));
        worksheet.Columns.emplace_back(Column::Load(data, columnOffset));
    }

    return worksheet;
}

void Worksheet::Save(std::vector<std::uint8_t>& buffer) const
{
    const std::size_t offset = buffer.size();
    buffer.resize(offset + 0x48 + Columns.size() * 4, 0);
    auto put = [&](std::size_t off, std::int32_t v) { for (int i = 0; i < 4; ++i) buffer[off + i] = static_cast<std::uint8_t>(static_cast<std::uint32_t>(v) >> (8 * i)); };
    put(offset, SlLib::Utilities::sumoHash(Name));
    if (Name.size() >= 0x40) throw std::runtime_error("worksheet name too long: " + Name);
    for (std::size_t i = 0; i < Name.size(); ++i) buffer[offset + 4 + i] = static_cast<std::uint8_t>(Name[i]);
    put(offset + 0x44, static_cast<std::int32_t>(Columns.size()));
    for (std::size_t i = 0; i < Columns.size(); ++i) {
        while (buffer.size() % 0x10) buffer.push_back(0);
        put(offset + 0x48 + i * 4, static_cast<std::int32_t>(buffer.size()));
        Columns[i].Save(buffer);
    }
}

} // namespace SlLib::Excel
