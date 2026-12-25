#pragma once
#include "Renderer/BridgeCapture.hpp"
namespace Bridge {
struct Writer {
    std::ofstream out;
    void raw(const void* ptr,size_t n){if(n)out.write(static_cast<const char*>(ptr),n);}
    void num(int n){raw(&n,4);}
    template<class V> void blob(const V& v){
        size_t bytes=v.size()*sizeof(*v.data());
        if(bytes>INT_MAX)throw std::runtime_error("Bridge block exceeds 2 GB");
        num(int(bytes));raw(v.data(),bytes);
    }
};
inline void prepare(fs::path source,fs::path root){
    if(_wcsicmp(source.extension().c_str(),L".zif"))throw std::runtime_error("Open the original PC ZIF pair for Blender export");
    if(!fs::create_directory(root))throw std::runtime_error("Export folder exists. Choose a new location.");
    fs::create_directory(root/"Source");
    auto gpu=source;gpu.replace_extension(".zig");
    fs::copy_file(source,root/"Source"/source.filename());
    fs::copy_file(gpu,root/"Source"/gpu.filename());
    for(auto ext:{L".zif",L".zig"}){
        auto file=source.parent_path()/(source.stem().wstring()+L"_PCRT_SH_Data"+ext);
        if(fs::is_regular_file(file)){
            auto folder=root/"Source"/"PCRT";
            fs::create_directory(folder);
            fs::copy_file(file,folder/file.filename());
        }
    }
    Capture capture;
    struct Reset {~Reset(){active=nullptr;}} reset;
    active=&capture;
    std::string err;
    auto s=Backend::LoadTrackSceneFromFiles(source,[](auto const&){},err);
    active=nullptr;
    if(!s || s->Ps3)throw std::runtime_error("PC scene required. "+err);
    Writer w{std::ofstream(root/"scene.bin",std::ios::binary)};
    w.out.exceptions(std::ios::badbit|std::ios::failbit);
    w.num(0x47534234);
    w.num(int(s->Textures.size()));
    for(auto& t:s->Textures){w.blob(t.Name);w.blob(t.Dds);}
    w.num(int(s->Forests.size()));
    for(int fi=0;fi<int(s->Forests.size());++fi){
        auto& g=s->Forests[fi];auto& m=g.Mesh;
        w.blob(g.Name);w.num(int(g.Skeletons.size()));
        for(auto& sk:g.Skeletons){
            w.blob(sk.Parent);w.blob(sk.Trs);
            w.num(int(sk.Name.size()));for(auto& n:sk.Name)w.blob(n);
        }
        w.blob(m.Vertices);w.blob(m.Uvs);w.blob(m.Indices);
        w.num(int(g.Prims.size()));
        for(int pi=0;pi<int(g.Prims.size());++pi){
            auto& p=g.Prims[pi];auto& l=capture.meshes[{fi,pi}];
            w.num(p.Tree);w.num(p.Branch);w.num(p.VertexStart);w.num(p.VertexCount);
            w.num(p.IndexStart);w.num(p.IndexCount);w.num(p.TextureIndex);w.blob(p.Material);
            w.num(p.SkinOffset>=0);
            if(p.SkinOffset>=0)for(size_t j=0;j<p.VertexCount;++j){
                auto& v=g.Skin.at(p.SkinOffset+j);w.raw(v.Branch.data(),8);w.raw(v.Weight.data(),16);
            }
            w.num(l.stride);w.num(l.position);w.num(l.step);w.num(l.uv);w.num(l.uvType);
            w.raw(l.inverse.data(),64);w.blob(l.stream);w.blob(l.extra);
            w.num(l.primitive);w.blob(l.indices);w.blob(l.palette);
            w.num(l.normal);w.num(l.nfmt);w.num(l.weights);w.num(l.wfmt);w.num(l.bones);w.num(l.bfmt);
            w.num(l.primitiveAddress);w.num(p.Blend);
        }
    }
    w.num(int(s->Animations.size()));
    for(int i=0;i<int(s->Animations.size());++i){
        auto& a=s->Animations[i];auto& enc=capture.curves[i];
        w.blob(a.Name);w.num(a.Forest);w.num(a.Tree);w.num(a.Type);w.num(a.Frames);w.num(a.Bones);
        w.raw(&a.Fps,4);w.num(enc.first?enc.first:4);
        w.blob(a.Masks);w.blob(a.Streams);w.blob(a.Type==1?a.Vectors:a.Floats);w.blob(enc.second);
        if(a.Decoded)w.blob(a.Samples);else w.num(0);
    }
    w.out.close();
}
}
