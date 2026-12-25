#pragma once
#include <vector>
#include <map>
#include <array>
namespace Bridge {
using Bytes=std::vector<unsigned char>;
struct Layout {
    int primitiveAddress=-1;
    Bytes stream,extra;
    Bytes indices;
    std::vector<int> palette;
    int primitive=0,normal=-1,nfmt=0,weights=-1,wfmt=0,bones=-1,bfmt=0;
    int stride=0,position=-1,step=0,uv=-1,uvType=0;
    std::array<float,16> inverse{};
};
struct Capture {
    std::map<std::pair<int,int>,Layout> meshes;
    std::map<int,std::pair<int,Bytes>> curves;
};
inline thread_local Capture* active=nullptr;
// Only retain generated per-vertex tints while the editor uploads the scene.
struct TintCapture {
    inline static thread_local TintCapture* current=nullptr;
    TintCapture* previous=current;
    std::map<int,std::vector<std::array<unsigned char,3>>> forests;
    TintCapture(){current=this;}
    ~TintCapture(){current=previous;}
};
}
