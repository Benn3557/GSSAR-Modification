#pragma once
// Straight (non premultiplied) RGBA images for the frontend art: PNG in/out, resampling, fitting.
#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <vector>

namespace SeEditor::TrackStudio {

struct Rgba
{
    int W = 0, H = 0;
    std::vector<std::uint8_t> Data;   // W*H*4, R G B A
    Rgba() = default;
    Rgba(int w, int h) : W(w), H(h), Data(static_cast<std::size_t>(w) * h * 4, 0) {}
    std::uint8_t* Px(int x, int y) { return &Data[(static_cast<std::size_t>(y) * W + x) * 4]; }
    std::uint8_t const* Px(int x, int y) const { return &Data[(static_cast<std::size_t>(y) * W + x) * 4]; }
};
struct RectI { int X = 0, Y = 0, W = 0, H = 0; };
struct RectF { double X = 0, Y = 0, W = 0, H = 0; };

/// 8-bit grey / RGB / RGBA / palette PNG, not interlaced. Throws std::runtime_error.
Rgba DecodePng(std::vector<std::uint8_t> const& bytes);
std::vector<std::uint8_t> EncodePng(Rgba const& img);
Rgba LoadImageFile(std::filesystem::path const& path);   // .png (or a raw .rgba with a .WxH.rgba name is not supported)
void SavePng(std::filesystem::path const& path, Rgba const& img);

/// resample a rectangle of `src` to dw x dh (area average when shrinking, bilinear when growing; alpha-weighted so transparent edges do not bleed)
Rgba Resize(Rgba const& src, int dw, int dh, std::optional<RectF> rect = std::nullopt);
/// scale to fit into dw x dh keeping the aspect ratio, centered on a transparent canvas
Rgba Fit(Rgba const& src, int dw, int dh);
/// scale to cover dw x dh, center-cropped
Rgba Cover(Rgba const& src, int dw, int dh);
/// bounding box of the pixels with alpha > alphaMin
std::optional<RectI> BoundingBox(Rgba const& img, int alphaMin = 24);
Rgba Crop(Rgba const& src, RectI r);

} // namespace SeEditor::TrackStudio
