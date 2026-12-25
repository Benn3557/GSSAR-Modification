#include <glad/glad.h>
#define GLFW_INCLUDE_NONE
#include <GLFW/glfw3.h>
#include "Renderer/ViewportRenderer.hpp"
#include "SeEditor/SifParser.hpp"
#include "SeEditor/XpacUnpacker.hpp"
#include "SeEditor/UnityExport.hpp"
#include <iostream>
#include <fstream>
#include <cctype>
#include <cmath>
#include <stdexcept>
namespace fs = std::filesystem;
using namespace GSSAR;
#include "Bridge.hpp"
struct Editor {
    fs::path source;
    void savePair(fs::path dest) const {
        if(!scene || _wcsicmp(dest.extension().c_str(),L".zif"))throw std::runtime_error("Choose a .zif filename");
        fs::path targetGpu=dest;targetGpu.replace_extension(".zig");
        if(fs::exists(dest) || fs::exists(targetGpu))throw std::runtime_error("A ZIF or ZIG already exists here. Choose a new name or folder.");
        const bool packed=!_wcsicmp(source.extension().c_str(),L".zif");
        fs::path gpu=source;gpu.replace_extension(packed?".zig":".sig");
        auto stage=dest;stage+=L".saving";
        if(!fs::create_directory(stage))throw std::runtime_error("Save staging folder already exists.");
        auto write=[&](fs::path src,fs::path tmp){
            if(packed){fs::copy_file(src,tmp);return;}
            std::ifstream in(src,std::ios::binary);
            std::vector<uint8_t> raw((std::istreambuf_iterator<char>(in)),{}),out;
            std::string err;
            if(!in || !SeEditor::Xpac::EncodeZifZig(raw,out,err))throw std::runtime_error("Cannot encode scene. "+err);
            std::ofstream file(tmp,std::ios::binary);
            file.exceptions(std::ios::badbit|std::ios::failbit);
            file.write(reinterpret_cast<const char*>(out.data()),out.size());
            file.close();
        };
        auto a=stage/dest.filename(),b=stage/targetGpu.filename();
        bool moved=false;
        try{
            write(source,a);write(gpu,b);
            fs::rename(b,targetGpu);moved=true;
            fs::rename(a,dest);
        }catch(...){
            std::error_code ec;
            if(moved)fs::remove(targetGpu,ec);
            fs::remove(a,ec);fs::remove(b,ec);fs::remove(stage,ec);
            throw;
        }
        fs::remove(stage);
    }
    struct Chunk {std::string name; unsigned type,data,total; size_t reloc;};
    std::vector<Chunk> chunks;
    void inspect(){
        if(!chunks.empty())return;
        std::ifstream in(source,std::ios::binary);
        std::vector<uint8_t> bytes((std::istreambuf_iterator<char>(in)),{});
        std::string err;
        auto sif=SeEditor::ParseSifFile(bytes,err);
        if(!sif){error=err;return;}
        for(auto& c:sif->Chunks)
            chunks.push_back({c.Name,c.TypeValue,c.DataSize,c.ChunkSize,c.Relocations.size()});
    }
    Graphics::ViewportRenderer view;
    std::shared_ptr<const Backend::TrackScene> scene;
    std::string name,error;
    bool surface=false;
    void shade(int mode){
        wire=mode==1;surface=mode==2;
        view.SetShading(surface?Graphics::ShadingMode::SurfaceTypes:wire?Graphics::ShadingMode::Wireframe:Graphics::ShadingMode::Solid);
    }
    int clip = -1;
    double frame = 0;
    bool paused = false, textures = true, wire = false;
    bool racer=false, allObjects=false;
    void racerObjects(bool all) {
        allObjects=all;
        auto& hidden=view.Layers().HiddenTrees;
        hidden.clear();
        if(all || !racer)return;
        for(int i=0;i<int(scene->Forests.size());++i){
            auto& f=scene->Forests[i];
            std::set<int> driving;
            for(auto& a:scene->Animations)if(a.Forest==i && a.Name=="Speed1")driving.insert(a.Tree);
            if(driving.size()>=2)for(auto& t:f.TreeObjects)if(!driving.count(t.Tree))hidden[f.Name].insert(t.Tree);
        }
    }
    int waypoint=-1;
    void road(int step=0){
        if(!scene||scene->Nav.Waypoints.size()<2)return;
        if(view.CameraClip>=0)select(-1);
        const auto& route=scene->Nav.Waypoints;
        int n=int(route.size());
        waypoint=step==0 ? 0 : (std::max(0,waypoint)+step+n)%n;
        auto& wp=route[waypoint];
        float dx=wp.Dir[0],dz=wp.Dir[2];
        if(std::hypot(dx,dz)<0.001f){
            auto& next=route[(waypoint+1)%n].Pos;
            dx=next[0]-wp.Pos[0];dz=next[2]-wp.Pos[2];
        }
        float len=std::max(0.001f,std::hypot(dx,dz));
        float incline=std::clamp(std::atan2(wp.Dir[1],len)*57.29578f,-24.f,24.f);
        view.SetCamera(std::atan2(-dx,-dz)*57.29578f,6.f-incline,1);
        float lo[3]={wp.Pos[0]+dx/len*9-5,wp.Pos[1]+1.6f+9.f*std::tan(incline*0.017453293f),wp.Pos[2]+dz/len*9-5};
        float hi[3]={lo[0]+10,lo[1]+3,lo[2]+10};
        view.FrameBounds(lo,hi);
    }
    void open(fs::path file) {
        try {
            auto ext = file.extension().string();
            if(!_stricmp(ext.c_str(),".zig"))file.replace_extension(".zif");
            if(!_stricmp(ext.c_str(),".sig"))file.replace_extension(".sif");
            bool packed=!_wcsicmp(file.extension().c_str(),L".zif");
            if(!packed && _wcsicmp(file.extension().c_str(),L".sif"))throw std::runtime_error("Choose a PC SIF or ZIF pair");
            auto stem = file.stem().string();
            for (char& c : stem) c = char(std::tolower(static_cast<unsigned char>(c)));
            if (stem == "seasidehill_hardwii")
                throw std::runtime_error("Known unsafe scene in the supplied GSSAR loader");
            auto gpu = file;
            gpu.replace_extension(packed?".zig":".sig");
            if (!fs::is_regular_file(gpu)) throw std::runtime_error("Missing companion "+gpu.extension().string());
            std::string error;
            Bridge::TintCapture tints;
            auto next = Backend::LoadTrackSceneFromFiles(file, [](auto const& line){std::cout << line << '\n';}, error);
            if (!next) throw std::runtime_error(error);
            this->error.clear();scene = std::move(next);
            source=fs::absolute(file);chunks.clear();
            view.ClearHighlight();view.CameraClip=-1;
            name = file.filename().string();
            view.Layers().ForestVisible.clear();
            view.SetScene(scene);
            view.Layers().Collision = view.Layers().Navigation = view.Layers().Logic = false;
            select(-1);
            racer=_wcsicmp(file.parent_path().filename().c_str(),L"Racers")==0 ||
                std::any_of(scene->Animations.begin(),scene->Animations.end(),[](auto& a){return a.Name=="Speed1";});
            racerObjects(false);
            waypoint=-1;
            if(!racer)road();
            if(racer){
                view.SetCamera(35,18,1);
                for(auto const& f:scene->Forests)if(view.Layers().ForestVisible[f.Name]&&!f.Mesh.Vertices.empty()){
                    // Avoid distant effect geometry pulling the initial camera off the vehicle.
                    auto const& verts=f.Mesh.Vertices;
                    if(verts.size()<6)continue;
                    float lo[3],hi[3];
                    for(int axis=0;axis<3;++axis){
                        std::vector<float> samples;
                        for(auto& p:f.Prims)if(!view.Layers().HiddenTrees[f.Name].count(p.Tree))
                            for(size_t j=6ull*p.VertexStart+axis;j<verts.size() && j<6ull*(p.VertexStart+p.VertexCount);j+=6)
                                if(std::isfinite(verts[j]))samples.push_back(verts[j]);
                        if(samples.empty()){lo[axis]=hi[axis]=0;continue;}
                        std::sort(samples.begin(),samples.end());
                        auto trim=samples.size()/500;
                        lo[axis]=samples[trim];hi[axis]=samples[samples.size()-trim-1];
                    }
                    view.FrameBounds(lo,hi);view.Zoom(-2);break;
                }
            }
        } catch (std::exception const& e) { error=e.what();std::cerr << file << " " << e.what() << '\n'; }
    }
    bool camera(int i) const {
        if(!scene || size_t(i)>=scene->Animations.size())return false;
        auto& a=scene->Animations[i];
        auto& cams=scene->Forests[a.Forest].Cameras;
        return a.Decoded && a.Frames>0 && size_t(a.Tree)<cams.size() && !cams[a.Tree].empty()
            && (a.TreeName.starts_with("CameraAnim") || a.TreeName.starts_with("StartCam"));
    }
    void select(int i) {
        clip = i; frame = 0; paused = false;
        bool cam=camera(i);
        view.CameraClip=cam?i:-1;view.Lens=0;
        view.SetAutoplay(i < 0 || cam);
        view.SetAnimationFrame(0);
        view.SetAnimation(cam?-1:i);
        if(cam)return;
        if (i >= 0) view.FrameAnimation();
        else view.FrameScene();
    }
    void key(int k) {
        if (!scene) return;
        auto& layers = view.Layers();
        if (k == GLFW_KEY_PAGE_UP) road(-1);
        if (k == GLFW_KEY_PAGE_DOWN) road(1);
        if (k == GLFW_KEY_C) layers.Collision = !layers.Collision;
        if (k == GLFW_KEY_N) layers.Navigation = !layers.Navigation;
        if (k == GLFW_KEY_L) layers.Logic = !layers.Logic;
        if (k == GLFW_KEY_T) view.SetView(textures = !textures, false);
        if (k == GLFW_KEY_W) shade(wire?0:1);
        if (k == GLFW_KEY_HOME) select(-1);
        if (k == GLFW_KEY_RIGHT_BRACKET || k == GLFW_KEY_LEFT_BRACKET) {
            int n = int(scene->Animations.size()), dir = k == GLFW_KEY_RIGHT_BRACKET ? 1 : -1;
            int i = clip < 0 && dir < 0 ? 0 : clip;
            for (int j=0; j<n; ++j) {
                i = (i + dir + n) % n;
                auto const& a = scene->Animations[i];
                if (a.Decoded && a.Frames > 0) { select(i); break; }
            }
        }
        if (clip < 0) return;
        if (k == GLFW_KEY_SPACE) paused = !paused;
        if (k == GLFW_KEY_LEFT || k == GLFW_KEY_RIGHT) {
            paused = true;
            frame = std::floor(frame) + (k == GLFW_KEY_LEFT ? -1 : 1);
        }
    }
    void tick(GLFWwindow* win, double dt) {
        std::string title = "GSSAR | " + name;
        if (clip >= 0) {
            auto const& a = scene->Animations[clip];
            if (!paused) frame += dt * (a.Fps > 0 ? a.Fps : 30);
            frame = std::fmod(frame + a.Frames, a.Frames);
            view.SetAnimationFrame(int(frame));
            title += " | " + a.TreeName + " / " + a.Name + " | " + std::to_string(int(frame)+1) + "/" + std::to_string(a.Frames);
        }
        glfwSetWindowTitle(win,title.c_str());
    }
};
#include "Shell.hpp"
Shell& shell(GLFWwindow* w){return *static_cast<Shell*>(glfwGetWindowUserPointer(w));}
int main(int argc,char** argv){
    bool test=argc>1 && std::string(argv[1])=="--smoke";
    glfwSetErrorCallback([](int,const char* s){std::cerr<<s<<'\n';});
    if(!glfwInit())return 1;
    if(test)glfwWindowHint(GLFW_VISIBLE,GLFW_FALSE);
    glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR,3);
    glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR,3);
    glfwWindowHint(GLFW_OPENGL_PROFILE,GLFW_OPENGL_CORE_PROFILE);
    auto win=glfwCreateWindow(1280,800,"GSSAR",nullptr,nullptr);
    if(!win){glfwTerminate();return 2;}
    glfwSetWindowSizeLimits(win,1024,600,GLFW_DONT_CARE,GLFW_DONT_CARE);
    glfwMakeContextCurrent(win);
    if(!gladLoadGLLoader(reinterpret_cast<GLADloadproc>(glfwGetProcAddress))){glfwTerminate();return 3;}
    glfwSwapInterval(1);
    int status=0;
    auto com=CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED);
    {
        Editor ed;Shell ui(ed);
        glfwSetWindowUserPointer(win,&ui);
        glfwSetDropCallback(win,[](GLFWwindow* w,int n,const char** paths){
            if(n){auto& a=shell(w);a.resetPanel();a.e.open(fs::u8path(paths[0]));}
        });
        glfwSetKeyCallback(win,[](GLFWwindow* w,int k,int,int action,int mods){
            if(action==GLFW_PRESS || (action==GLFW_REPEAT && (k==GLFW_KEY_LEFT||k==GLFW_KEY_RIGHT))){
                auto& a=shell(w);a.dirty=true;
                if(k==GLFW_KEY_S && (mods&GLFW_MOD_CONTROL)){a.saveAs();return;}
                if(k==GLFW_KEY_F11 || (k==GLFW_KEY_ESCAPE && a.clean)){a.togglePanels();return;}
                if(k==GLFW_KEY_O && (mods&GLFW_MOD_CONTROL))a.browse();else a.e.key(k);
            }
        });
        glfwSetScrollCallback(win,[](GLFWwindow* w,double,double y){auto& a=shell(w);a.wheel(a.mx,a.my,y);});
        glfwSetCursorPosCallback(win,[](GLFWwindow* w,double x,double y){
            auto& a=shell(w);if(!a.inside(int(x),int(y))||a.hover)a.dirty=true;
            a.mx=int(x);a.my=int(y);
        });
        glfwSetMouseButtonCallback(win,[](GLFWwindow* w,int b,int action,int){
            if(action==GLFW_PRESS&&b==GLFW_MOUSE_BUTTON_LEFT){auto& a=shell(w);a.click(a.mx,a.my);}
        });
        if(argc>(test?2:1))ed.open(argv[test?2:1]);
        if(test && argc>4 && std::string(argv[3])=="save" && ed.scene){
            try{ed.savePair(argv[4]);ed.open(argv[4]);if(!ed.error.empty())return 11;}
            catch(std::exception const&){return 11;}
        }
        if(test && argc>4 && std::string(argv[3])=="bridge" && ed.scene){
            try{
                auto root=fs::absolute(argv[4]);
                Bridge::prepare(ed.source,root);
                if(argc>5 && std::string(argv[5])=="roundtrip"){
                    for(int i=0;i<2;++i){
                        ui.job.start(root,i?root/"Scene.blend":fs::path{});
                        while(!ui.job.done())Sleep(100);
                    }
                    ed.open(ui.job.output/ed.source.filename());
                    if(!ed.error.empty())throw std::runtime_error(ed.error);
                    ed.inspect();ui.sif=true;
                }
            }
            catch(std::exception const& ex){std::ofstream("bridge-error.txt")<<ex.what();return 10;}
        }
        if(test && argc>3 && std::string(argv[3])=="sif" && ed.scene){
            ui.sif=true;ed.inspect();
            if(ed.chunks.empty())return 8;
            if(argc>4 && std::string(argv[4])=="export"){
                auto result=SeEditor::UnityExport::ExportSifToUnity(ed.source,fs::current_path());
                if(!result.Success){std::ofstream("export-error.txt")<<result.Error;return 9;}
            }
        }
        if(test && argc>3 && std::string(argv[3])=="camera" && ed.scene){
            for(int i=0;i<int(ed.scene->Animations.size());++i)
                if(ed.camera(i) && ed.scene->Animations[i].TreeName.starts_with(argc>4?argv[4]:"CameraAnim")){
                    ed.select(i);ed.paused=true;ed.frame=argc>5?std::atoi(argv[5]):0;break;
                }
            if(ed.clip<0)return 6;
        }
        if(test && argc>3 && std::string(argv[3])=="overview" && ed.scene){
            ed.waypoint=-1;
            ed.view.FrameScene();
        }
        const bool routeTest=test && argc>3 && std::string(argv[3])=="route" && ed.scene && ed.scene->Nav.Waypoints.size()>=2;
        if(test && argc>3 && std::string(argv[3])=="wide"){ui.togglePanels();glfwSetWindowSize(win,1280,720);}
        int shot=0;
        GLuint read;glGenFramebuffers(1,&read);
        auto hand=glfwCreateStandardCursor(GLFW_HAND_CURSOR);
        double x,y,t=glfwGetTime();glfwGetCursorPos(win,&x,&y);
        while(!glfwWindowShouldClose(win)){
            glfwPollEvents();
            ui.pollBlender();
            int w,h;glfwGetFramebufferSize(win,&w,&h);
            if(w<980||h<500){if(test){status=5;break;}glfwWaitEvents();continue;}
            ui.resize(w,h);
            double u,v,now=glfwGetTime();glfwGetCursorPos(win,&u,&v);
            if(ui.inside(int(x),int(y))&&ui.inside(int(u),int(v))){
                if(glfwGetMouseButton(win,GLFW_MOUSE_BUTTON_LEFT))ed.view.Orbit(float(u-x),float(v-y));
                if(glfwGetMouseButton(win,GLFW_MOUSE_BUTTON_RIGHT))ed.view.Pan(float(u-x),float(v-y));
            }
            x=u;y=v;ed.tick(win,std::min(now-t,0.1));t=now;
            int vw=w-ui.left-ui.right,vh=h-ui.top-ui.bottom;
            if(routeTest){ed.waypoint=int(shot*ed.scene->Nav.Waypoints.size()/20);ed.road(int(ed.scene->Nav.Waypoints.size()));ui.dirty=true;}
            if(ed.scene)ed.view.RenderToTarget(vw,vh);
            if(!ui.clean)ui.present();
            glfwSetCursor(win,ui.hover?hand:nullptr);
            if(ed.scene){
                glBindFramebuffer(GL_READ_FRAMEBUFFER,read);
                glFramebufferTexture2D(GL_READ_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,ed.view.TextureId(),0);
                glBindFramebuffer(GL_DRAW_FRAMEBUFFER,0);
                glBlitFramebuffer(0,0,vw,vh,ui.left,h-ui.top,w-ui.right,ui.bottom,GL_COLOR_BUFFER_BIT,GL_NEAREST);
                glBindFramebuffer(GL_FRAMEBUFFER,0);
            }
            if(test){
                if(ed.scene && !routeTest){
                    std::ofstream dump(ed.name+".txt");
                    for(auto& a:ed.scene->Animations){
                        auto& cams=ed.scene->Forests.at(a.Forest).Cameras;
                        if(size_t(a.Tree)>=cams.size())continue;
                        if(cams[a.Tree].empty())continue;
                        dump<<"CAM "<<a.TreeName<<" "<<a.Name<<" "<<a.Decoded<<" "<<a.Frames<<" "<<a.Bones<<" "<<a.Note<<"\n";
                        for(auto& c:cams[a.Tree])dump<<"LENS "<<c.Branch<<" "<<c.Fov<<" "<<c.Type<<"\n";
                    }
                    for(auto const& f:ed.scene->Forests){
                        dump<<"FOREST "<<f.Name<<"\n";
                        for(auto const& t:f.TreeObjects)dump<<"TREE "<<t.Tree<<" "<<t.Name<<" "<<t.Triangles<<"\n";
                        std::set<std::string> seen;
                        for(auto const& p:f.Prims)if(seen.insert(p.Material).second){
                            dump<<p.Tree<<" "<<p.Material<<" "<<p.Blend<<" "<<p.Texture<<" |";
                            for(auto const& t:p.MaterialTextures) dump<<" "<<t.first;
                            dump<<"\n";
                        }
                    }
                    for(auto const& a:ed.scene->Animations)if(a.Name=="Speed1")dump<<"DRIVE "<<a.TreeName<<"\n";
                }
                SeEditor::TrackStudio::Rgba img(w,h);
                glReadPixels(0,0,w,h,GL_RGBA,GL_UNSIGNED_BYTE,img.Data.data());
                for(int j=0;j<h/2;j++)std::swap_ranges(img.Px(0,j),img.Px(0,j)+w*4,img.Px(0,h-1-j));
                for(size_t i=3;i<img.Data.size();i+=4)img.Data[i]=255;
                auto bytes=SeEditor::TrackStudio::EncodePng(img);
                std::ofstream(routeTest ? "build/"+ed.name+std::to_string(shot)+".png" : "smoke.png",std::ios::binary).write((char*)bytes.data(),bytes.size());
                std::cout<<"Triangles "<<ed.view.Stats().TrianglesDrawn<<std::endl;
                if(glGetError()!=GL_NO_ERROR || (argc>2&&(!ed.scene||!ed.view.Stats().TrianglesDrawn)))status=4;
                if(routeTest && ++shot<20)continue;
                break;
            }
            glfwSwapBuffers(win);
            if(!ed.scene)glfwWaitEventsTimeout(0.1);
        }
        glfwDestroyCursor(hand);glDeleteFramebuffers(1,&read);
    }
    if(SUCCEEDED(com))CoUninitialize();
    glfwDestroyWindow(win);glfwTerminate();return status;
}











