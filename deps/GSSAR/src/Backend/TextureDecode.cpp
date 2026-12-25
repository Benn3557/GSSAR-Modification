#include "Backend/TextureDecode.hpp"

#include "SeEditor/TrackStudio/Image.hpp"
#include "SlLib/Utilities/DdsUtil.hpp"

#include <algorithm>
#include <cstring>
#include <span>

namespace GSSAR::Backend {

namespace {

using SlLib::Utilities::DdsFormat;

std::uint32_t Rd32(std::vector<std::uint8_t> const& d, std::size_t o)
{
    std::uint32_t v = 0;
    if (o + 4 <= d.size()) std::memcpy(&v, d.data() + o, 4);
    return v;
}

void Rgb565(std::uint16_t c, std::uint8_t* out)
{
    out[0] = static_cast<std::uint8_t>(((c >> 11) & 31) * 255 / 31);
    out[1] = static_cast<std::uint8_t>(((c >> 5) & 63) * 255 / 63);
    out[2] = static_cast<std::uint8_t>((c & 31) * 255 / 31);
}

// Decodes one 8-byte colour block into 16 RGBA pixels; `allowAlpha` = DXT1 punch-through mode.
void ColorBlock(std::uint8_t const* b, std::uint8_t (*px)[4], bool allowAlpha)
{
    std::uint16_t c0 = static_cast<std::uint16_t>(b[0] | (b[1] << 8));
    std::uint16_t c1 = static_cast<std::uint16_t>(b[2] | (b[3] << 8));
    std::uint8_t pal[4][4];
    Rgb565(c0, pal[0]);
    Rgb565(c1, pal[1]);
    pal[0][3] = pal[1][3] = 255;
    if (c0 > c1 || !allowAlpha)
    {
        for (int i = 0; i < 3; ++i)
        {
            pal[2][i] = static_cast<std::uint8_t>((2 * pal[0][i] + pal[1][i]) / 3);
            pal[3][i] = static_cast<std::uint8_t>((pal[0][i] + 2 * pal[1][i]) / 3);
        }
        pal[2][3] = pal[3][3] = 255;
    }
    else
    {
        for (int i = 0; i < 3; ++i)
        {
            pal[2][i] = static_cast<std::uint8_t>((pal[0][i] + pal[1][i]) / 2);
            pal[3][i] = 0;
        }
        pal[2][3] = 255;
        pal[3][3] = 0;
    }
    std::uint32_t bits = b[4] | (b[5] << 8) | (b[6] << 16) | (static_cast<std::uint32_t>(b[7]) << 24);
    for (int i = 0; i < 16; ++i)
        std::memcpy(px[i], pal[(bits >> (2 * i)) & 3], 4);
}

} // namespace

bool DecodeDds(std::vector<std::uint8_t> const& dds, ImageRgba& out, std::string& error)
{
    SlLib::Utilities::DdsInfo info;
    if (!SlLib::Utilities::DdsUtil::Parse(std::span<const std::uint8_t>(dds.data(), dds.size()), info, error))
        return false;
    int w = static_cast<int>(info.Width), h = static_cast<int>(info.Height);
    if (w <= 0 || h <= 0 || w > 8192 || h > 8192)
    {
        error = "unreasonable texture size";
        return false;
    }
    out.Width = w;
    out.Height = h;
    out.Pixels.assign(static_cast<std::size_t>(w) * h * 4, 255);
    std::size_t off = 0x80;

    if (info.Format == DdsFormat::RGBA8)
    {
        std::uint32_t masks[4] = {Rd32(dds, 0x5C), Rd32(dds, 0x60), Rd32(dds, 0x64), Rd32(dds, 0x68)};
        if (off + static_cast<std::size_t>(w) * h * 4 > dds.size())
        {
            error = "truncated texture data";
            return false;
        }
        for (std::size_t i = 0; i < static_cast<std::size_t>(w) * h; ++i)
        {
            std::uint32_t v = Rd32(dds, off + i * 4);
            for (int c = 0; c < 4; ++c)
            {
                std::uint32_t m = masks[c];
                if (!m) { out.Pixels[i * 4 + c] = 255; continue; }
                int shift = 0;
                while (!((m >> shift) & 1)) ++shift;
                std::uint32_t maxv = m >> shift;
                out.Pixels[i * 4 + c] = static_cast<std::uint8_t>(((v & m) >> shift) * 255u / maxv);
            }
        }
        return true;
    }

    bool bc1 = info.Format == DdsFormat::BC1;
    std::size_t blockSize = bc1 ? 8 : 16;
    int bw = (w + 3) / 4, bh = (h + 3) / 4;
    if (off + static_cast<std::size_t>(bw) * bh * blockSize > dds.size())
    {
        error = "truncated texture data";
        return false;
    }
    for (int by = 0; by < bh; ++by)
        for (int bx = 0; bx < bw; ++bx)
        {
            std::uint8_t const* blk = dds.data() + off + (static_cast<std::size_t>(by) * bw + bx) * blockSize;
            std::uint8_t px[16][4];
            ColorBlock(bc1 ? blk : blk + 8, px, bc1);
            if (info.Format == DdsFormat::BC2)
            {
                for (int i = 0; i < 16; ++i)
                {
                    int nib = (blk[i / 2] >> ((i & 1) * 4)) & 15;
                    px[i][3] = static_cast<std::uint8_t>(nib * 17);
                }
            }
            else if (info.Format == DdsFormat::BC3)
            {
                std::uint8_t a0 = blk[0], a1 = blk[1], al[8];
                al[0] = a0;
                al[1] = a1;
                if (a0 > a1)
                    for (int i = 1; i < 7; ++i) al[i + 1] = static_cast<std::uint8_t>(((7 - i) * a0 + i * a1) / 7);
                else
                {
                    for (int i = 1; i < 5; ++i) al[i + 1] = static_cast<std::uint8_t>(((5 - i) * a0 + i * a1) / 5);
                    al[6] = 0;
                    al[7] = 255;
                }
                std::uint64_t bits = 0;
                for (int i = 0; i < 6; ++i) bits |= static_cast<std::uint64_t>(blk[2 + i]) << (8 * i);
                for (int i = 0; i < 16; ++i) px[i][3] = al[(bits >> (3 * i)) & 7];
            }
            for (int i = 0; i < 16; ++i)
            {
                int x = bx * 4 + (i & 3), y = by * 4 + (i >> 2);
                if (x < w && y < h)
                    std::memcpy(&out.Pixels[(static_cast<std::size_t>(y) * w + x) * 4], px[i], 4);
            }
        }
    return true;
}

std::vector<std::uint8_t> EncodePng(ImageRgba const& image)
{
    SeEditor::TrackStudio::Rgba rgba(image.Width, image.Height);
    rgba.Data = image.Pixels;
    return SeEditor::TrackStudio::EncodePng(rgba);
}

} // namespace GSSAR::Backend
