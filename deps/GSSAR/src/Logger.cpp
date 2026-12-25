#include "Logger.hpp"

#include <chrono>
#include <ctime>
#include <iomanip>
#include <sstream>

namespace GSSAR {

Logger& Logger::Instance()
{
    static Logger instance;
    return instance;
}

void Logger::Open(std::string const& path)
{
    std::lock_guard<std::mutex> lock(_mutex);
    _file.open(path, std::ios::out | std::ios::trunc);
}

void Logger::Log(std::string const& line)
{
    auto now = std::chrono::system_clock::now();
    std::time_t t = std::chrono::system_clock::to_time_t(now);
    std::tm tm{};
    localtime_s(&tm, &t);
    std::ostringstream stamped;
    stamped << std::put_time(&tm, "%H:%M:%S") << "  " << line;
    std::string full = stamped.str();

    std::lock_guard<std::mutex> lock(_mutex);
    if (_file.is_open())
    {
        _file << full << '\n';
        _file.flush();
    }
    _lines.push_back(full);
    ++_total;
    while (_lines.size() > kMaxKept)
        _lines.pop_front();
}

std::size_t Logger::TotalLogged() const
{
    std::lock_guard<std::mutex> lock(_mutex);
    return _total;
}

std::deque<std::string> Logger::Recent(std::size_t maxLines) const
{
    std::lock_guard<std::mutex> lock(_mutex);
    if (_lines.size() <= maxLines)
        return _lines;
    return std::deque<std::string>(_lines.end() - static_cast<std::ptrdiff_t>(maxLines), _lines.end());
}

} // namespace GSSAR
