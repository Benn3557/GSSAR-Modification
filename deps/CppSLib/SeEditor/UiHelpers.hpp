#pragma once
// Small shared ImGui widgets so every window in the suite builds its UI out of the same vocabulary
// (colored section labels, truncated paths with a tooltip, hoverable help text) instead of each panel
// inventing its own one-off pattern.
#include <imgui.h>
#include <string>

namespace SeEditor::Ui {

// Shared semantic status colors - legitimately different from the neutral theme (unlike widget colors,
// which always come from CharmyBee::OnLoad's ApplyCppSLibTheme and are never overridden per window).
// Every success/warning/error message in the suite should use one of these three instead of a one-off
// literal, so e.g. a warning in the SIF viewer looks the same shade as a warning in Track Studio.
inline const ImVec4 kSuccessColor(0.45f, 0.85f, 0.55f, 1.00f);
inline const ImVec4 kWarningColor(1.00f, 0.60f, 0.40f, 1.00f);
inline const ImVec4 kErrorColor(0.95f, 0.45f, 0.42f, 1.00f);

// A short, colored, all-caps-style label that introduces a group of controls (e.g. "SOURCE / OUTPUT").
// Uses the theme's accent color (CharmyBee::OnLoad sets ImGuiCol_CheckMark to it) so it always matches
// whatever the current theme's accent is, instead of a color hardcoded per window.
void SectionHeader(char const* label);

// Muted, secondary text (descriptions, hints) - same tone everywhere instead of every window picking its own grey.
void MutedText(char const* text);
void MutedTextWrapped(char const* text);

// A one-line, middle-truncated rendering of a (often long) filesystem path, with the full path shown as a
// tooltip on hover. Long raw paths wrapped across 2-3 lines (the previous behavior in a couple of windows)
// eat vertical space and are harder to scan than a single truncated line.
void TruncatedPath(std::string const& fullPath, float maxWidth = 0.0f);

// A small "(?)" marker that shows `text` as a tooltip on hover - for explaining a control without
// permanently taking up layout space next to it.
void HelpMarker(char const* text);

} // namespace SeEditor::Ui
