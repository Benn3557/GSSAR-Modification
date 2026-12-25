#pragma once
// Central logging: every log line goes to (1) a log file on disk and (2) an in-memory ring buffer
// the UI's Console page reads from - replaces the separate OS console window entirely (that window
// is hidden at startup once this is in place; see main.cpp).
#include <deque>
#include <fstream>
#include <mutex>
#include <string>

namespace GSSAR {

class Logger
{
public:
    static Logger& Instance();

    // Opens the log file (call once at startup). Path is relative to the process's working directory,
    // same convention as RmlUi's document loading.
    void Open(std::string const& path);

    void Log(std::string const& line);

    // Snapshot of the most recent lines, oldest first - safe to call every frame from the UI.
    std::deque<std::string> Recent(std::size_t maxLines) const;

    // Monotonic count of every line ever logged - lets the UI detect new lines even once the
    // buffer is full and its size stops changing.
    std::size_t TotalLogged() const;

private:
    mutable std::mutex _mutex;
    std::ofstream _file;
    std::deque<std::string> _lines;
    std::size_t _total = 0;
    static constexpr std::size_t kMaxKept = 500;
};

} // namespace GSSAR
