#pragma once
#include <string>

namespace GSSAR::Graphics::RmlUiBackend {

// Minimal escaping for text inserted via SetInnerRML, so log lines / labels containing angle
// brackets or ampersands aren't parsed as markup.
inline std::string EscapeRml(std::string const& text)
{
    std::string out;
    out.reserve(text.size());
    for (char c : text)
    {
        if (c == '<') out += "&lt;";
        else if (c == '>') out += "&gt;";
        else if (c == '&') out += "&amp;";
        else out += c;
    }
    return out;
}

} // namespace GSSAR::Graphics::RmlUiBackend
