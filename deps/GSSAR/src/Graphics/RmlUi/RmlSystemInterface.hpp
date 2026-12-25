#pragma once
#include <RmlUi/Core/SystemInterface.h>

struct GLFWwindow;

namespace GSSAR::Graphics::RmlUiBackend {

class RmlSystemInterface : public Rml::SystemInterface
{
public:
    double GetElapsedTime() override;
    bool LogMessage(Rml::Log::Type type, const Rml::String& message) override;
};

} // namespace GSSAR::Graphics::RmlUiBackend
