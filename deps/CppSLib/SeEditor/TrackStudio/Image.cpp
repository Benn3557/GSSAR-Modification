#include "Image.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <fstream>
#include <iterator>
#include <stdexcept>
#include <zlib.h>

namespace SeEditor::TrackStudio {

namespace {

std::uint32_t be32(std::uint8_t const* p) { return (std::uint32_t(p[0]) << 24) | (std::uint32_t(p[1]) << 16) | (std::uint32_t(p[2]) << 8) | p[3]; }

int paeth(int a, int b, int c)
{
    const int p = a + b - c, pa = std::abs(p - a), pb = std::abs(p - b), pc = std::abs(p - c);
    return (pa <= pb && pa <= pc) ? a : (pb <= pc ? b : c);
}

std::uint32_t crc32Of(std::uint8_t const* d, std::size_t n) { return static_cast<std::uint32_t>(::crc32(0, d, static_cast<uInt>(n))); }

} // namespace

Rgba DecodePng(std::vector<std::uint8_t> const& buf)
{
    static const std::array<std::uint8_t, 8> sig = { 0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a };
    if (buf.size() < 8 || !std::equal(sig.begin(), sig.end(), buf.begin())) throw std::runtime_error("not a PNG file");
    std::size_t p = 8;
    int w = 0, h = 0, depth = 0, ctype = 0, inter = 0;
    std::vector<std::uint8_t> plte, trns, idat;
    while (p + 12 <= buf.size()) {
        const std::uint32_t len = be32(&buf[p]);
        const std::string type(reinterpret_cast<char const*>(&buf[p + 4]), 4);
        if (p + 12 + len > buf.size()) throw std::runtime_error("truncated PNG");
        std::uint8_t const* d = &buf[p + 8];
        if (type == "IHDR") { w = static_cast<int>(be32(d)); h = static_cast<int>(be32(d + 4)); depth = d[8]; ctype = d[9]; inter = d[12]; }
        else if (type == "PLTE") plte.assign(d, d + len);
        else if (type == "tRNS") trns.assign(d, d + len);
        else if (type == "IDAT") idat.insert(idat.end(), d, d + len);
        else if (type == "IEND") break;
        p += 12 + len;
    }
    if (w <= 0 || h <= 0) throw std::runtime_error("PNG has no IHDR");
    if (inter) throw std::runtime_error("interlaced PNG is not supported");
    if (depth != 8) throw std::runtime_error("only 8-bit PNG is supported (got " + std::to_string(depth) + " bit)");
    int ch = 0;
    switch (ctype) { case 0: ch = 1; break; case 2: ch = 3; break; case 3: ch = 1; break; case 4: ch = 2; break; case 6: ch = 4; break; default: throw std::runtime_error("bad PNG colour type"); }
    const std::size_t stride = static_cast<std::size_t>(w) * ch;
    std::vector<std::uint8_t> raw((stride + 1) * h);
    uLongf rawLen = static_cast<uLongf>(raw.size());
    if (uncompress(raw.data(), &rawLen, idat.data(), static_cast<uLong>(idat.size())) != Z_OK || rawLen != raw.size()) throw std::runtime_error("PNG data is corrupt");

    Rgba out(w, h);
    std::vector<std::uint8_t> prev(stride, 0), line(stride);
    for (int y = 0; y < h; ++y) {
        const int f = raw[y * (stride + 1)];
        std::memcpy(line.data(), &raw[y * (stride + 1) + 1], stride);
        for (std::size_t i = 0; i < stride; ++i) {
            const int a = i >= static_cast<std::size_t>(ch) ? line[i - ch] : 0, b = prev[i], c = i >= static_cast<std::size_t>(ch) ? prev[i - ch] : 0;
            int add = 0;
            switch (f) { case 0: add = 0; break; case 1: add = a; break; case 2: add = b; break; case 3: add = (a + b) >> 1; break; case 4: add = paeth(a, b, c); break; default: throw std::runtime_error("bad PNG filter"); }
            line[i] = static_cast<std::uint8_t>(line[i] + add);
        }
        for (int x = 0; x < w; ++x) {
            std::uint8_t* o = out.Px(x, y);
            if (ctype == 6) { o[0] = line[x * 4]; o[1] = line[x * 4 + 1]; o[2] = line[x * 4 + 2]; o[3] = line[x * 4 + 3]; }
            else if (ctype == 2) { o[0] = line[x * 3]; o[1] = line[x * 3 + 1]; o[2] = line[x * 3 + 2]; o[3] = 255; }
            else if (ctype == 0) { o[0] = o[1] = o[2] = line[x]; o[3] = 255; }
            else if (ctype == 4) { o[0] = o[1] = o[2] = line[x * 2]; o[3] = line[x * 2 + 1]; }
            else { const int i = line[x]; if (static_cast<std::size_t>(i) * 3 + 2 >= plte.size()) throw std::runtime_error("bad PNG palette index"); o[0] = plte[i * 3]; o[1] = plte[i * 3 + 1]; o[2] = plte[i * 3 + 2]; o[3] = static_cast<std::size_t>(i) < trns.size() ? trns[i] : 255; }
        }
        prev = line;
    }
    return out;
}

std::vector<std::uint8_t> EncodePng(Rgba const& img)
{
    std::vector<std::uint8_t> raw(static_cast<std::size_t>(img.W * 4 + 1) * img.H);
    for (int y = 0; y < img.H; ++y) {
        raw[static_cast<std::size_t>(y) * (img.W * 4 + 1)] = 0;
        std::memcpy(&raw[static_cast<std::size_t>(y) * (img.W * 4 + 1) + 1], img.Px(0, y), static_cast<std::size_t>(img.W) * 4);
    }
    uLongf zl = compressBound(static_cast<uLong>(raw.size()));
    std::vector<std::uint8_t> z(zl);
    if (compress2(z.data(), &zl, raw.data(), static_cast<uLong>(raw.size()), 6) != Z_OK) throw std::runtime_error("PNG compression failed");
    z.resize(zl);

    std::vector<std::uint8_t> out = { 0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a };
    auto chunk = [&](char const* type, std::vector<std::uint8_t> const& d) {
        std::vector<std::uint8_t> c(12 + d.size());
        const std::uint32_t n = static_cast<std::uint32_t>(d.size());
        c[0] = n >> 24; c[1] = n >> 16; c[2] = n >> 8; c[3] = n;
        std::memcpy(&c[4], type, 4);
        if (!d.empty()) std::memcpy(&c[8], d.data(), d.size());
        const std::uint32_t crc = crc32Of(&c[4], 4 + d.size());
        c[8 + d.size()] = crc >> 24; c[9 + d.size()] = crc >> 16; c[10 + d.size()] = crc >> 8; c[11 + d.size()] = crc;
        out.insert(out.end(), c.begin(), c.end());
    };
    std::vector<std::uint8_t> ihdr(13, 0);
    ihdr[0] = img.W >> 24; ihdr[1] = img.W >> 16; ihdr[2] = img.W >> 8; ihdr[3] = img.W;
    ihdr[4] = img.H >> 24; ihdr[5] = img.H >> 16; ihdr[6] = img.H >> 8; ihdr[7] = img.H;
    ihdr[8] = 8; ihdr[9] = 6;
    chunk("IHDR", ihdr); chunk("IDAT", z); chunk("IEND", {});
    return out;
}

Rgba LoadImageFile(std::filesystem::path const& path)
{
    std::ifstream f(path, std::ios::binary);
    if (!f) throw std::runtime_error("cannot read image " + path.string());
    std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
    return DecodePng(bytes);
}

void SavePng(std::filesystem::path const& path, Rgba const& img)
{
    auto bytes = EncodePng(img);
    std::ofstream f(path, std::ios::binary | std::ios::trunc);
    if (!f) throw std::runtime_error("cannot write " + path.string());
    f.write(reinterpret_cast<char const*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
}

Rgba Resize(Rgba const& src, int dw, int dh, std::optional<RectF> rect)
{
    const RectF r = rect ? *rect : RectF{ 0, 0, static_cast<double>(src.W), static_cast<double>(src.H) };
    Rgba out(dw, dh);
    const double sx = r.W / dw, sy = r.H / dh;
    for (int y = 0; y < dh; ++y) for (int x = 0; x < dw; ++x) {
        const double x0 = r.X + x * sx, x1 = r.X + (x + 1) * sx, y0 = r.Y + y * sy, y1 = r.Y + (y + 1) * sy;
        double R = 0, G = 0, B = 0, A = 0, W = 0;
        if (sx <= 1 && sy <= 1) {   // growing: bilinear at the pixel centre
            const double fx = std::min<double>(src.W - 1, std::max(0.0, (x0 + x1) / 2 - 0.5)), fy = std::min<double>(src.H - 1, std::max(0.0, (y0 + y1) / 2 - 0.5));
            const int xa = static_cast<int>(std::floor(fx)), ya = static_cast<int>(std::floor(fy)), xb = std::min(src.W - 1, xa + 1), yb = std::min(src.H - 1, ya + 1);
            const double ax = fx - xa, ay = fy - ya;
            const struct { int px, py; double wt; } taps[4] = { { xa, ya, (1 - ax) * (1 - ay) }, { xb, ya, ax * (1 - ay) }, { xa, yb, (1 - ax) * ay }, { xb, yb, ax * ay } };
            for (auto const& t : taps) { std::uint8_t const* o = src.Px(t.px, t.py); const double a = o[3] / 255.0 * t.wt; R += o[0] * a; G += o[1] * a; B += o[2] * a; A += a; W += t.wt; }
        } else {                    // shrinking: exact area average
            for (int py = static_cast<int>(std::floor(y0)); py < static_cast<int>(std::ceil(y1)); ++py) for (int px = static_cast<int>(std::floor(x0)); px < static_cast<int>(std::ceil(x1)); ++px) {
                if (px < 0 || py < 0 || px >= src.W || py >= src.H) continue;
                const double wt = (std::min<double>(px + 1, x1) - std::max<double>(px, x0)) * (std::min<double>(py + 1, y1) - std::max<double>(py, y0));
                if (wt <= 0) continue;
                std::uint8_t const* o = src.Px(px, py); const double a = o[3] / 255.0 * wt; R += o[0] * a; G += o[1] * a; B += o[2] * a; A += a; W += wt;
            }
        }
        std::uint8_t* q = out.Px(x, y);
        if (A > 0) { q[0] = static_cast<std::uint8_t>(std::lround(R / A)); q[1] = static_cast<std::uint8_t>(std::lround(G / A)); q[2] = static_cast<std::uint8_t>(std::lround(B / A)); }
        q[3] = W > 0 ? static_cast<std::uint8_t>(std::lround(255.0 * A / W)) : 0;
    }
    return out;
}

Rgba Fit(Rgba const& src, int dw, int dh)
{
    const double s = std::min(static_cast<double>(dw) / src.W, static_cast<double>(dh) / src.H);
    const int tw = std::max(1, static_cast<int>(std::lround(src.W * s))), th = std::max(1, static_cast<int>(std::lround(src.H * s)));
    Rgba scaled = Resize(src, tw, th), out(dw, dh);
    const int ox = (dw - tw) / 2, oy = (dh - th) / 2;
    for (int y = 0; y < th; ++y) std::memcpy(out.Px(ox, y + oy), scaled.Px(0, y), static_cast<std::size_t>(tw) * 4);
    return out;
}

Rgba Cover(Rgba const& src, int dw, int dh)
{
    const double s = std::max(static_cast<double>(dw) / src.W, static_cast<double>(dh) / src.H), cw = dw / s, ch = dh / s;
    return Resize(src, dw, dh, RectF{ (src.W - cw) / 2, (src.H - ch) / 2, cw, ch });
}

std::optional<RectI> BoundingBox(Rgba const& img, int alphaMin)
{
    int x0 = img.W, y0 = img.H, x1 = -1, y1 = -1;
    for (int y = 0; y < img.H; ++y) for (int x = 0; x < img.W; ++x) if (img.Px(x, y)[3] > alphaMin) { x0 = std::min(x0, x); x1 = std::max(x1, x); y0 = std::min(y0, y); y1 = std::max(y1, y); }
    if (x1 < 0) return std::nullopt;
    return RectI{ x0, y0, x1 - x0 + 1, y1 - y0 + 1 };
}

Rgba Crop(Rgba const& src, RectI r)
{
    Rgba out(r.W, r.H);
    for (int y = 0; y < r.H; ++y) std::memcpy(out.Px(0, y), src.Px(r.X, r.Y + y), static_cast<std::size_t>(r.W) * 4);
    return out;
}

} // namespace SeEditor::TrackStudio
