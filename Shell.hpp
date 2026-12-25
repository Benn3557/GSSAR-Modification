#pragma once
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <commdlg.h>
#include <shellapi.h>
#include <shlobj.h>
#include <functional>
#include "SeEditor/TrackStudio/Image.hpp"
#include "BlenderJob.hpp"

struct Shell {
    Editor& e;
    HDC dc=CreateCompatibleDC(nullptr);
    HBITMAP bmp=nullptr;
    HGDIOBJ original=nullptr;
    HFONT font[3]{};
    void* bits=nullptr;
    int w=0,h=0, left=245,right=268,top=103,bottom=70;
    int focus=-1,offset=0,animOffset=0,mx=0,my=0;
    bool dirty=true,hover=false;
    GLuint tex=0,fbo=0;
    std::string last;
    struct Hit { RECT area; std::function<void()> run; };
    std::vector<Hit> actions;
    static constexpr int bg=0x0f1412,panel=0x121916,line=0x22302a,raised=0x1b2721,muted=0x93aa9e,
        text=0xe2ebe6,jade=0x62d0a6,tint=0x15342a,primary=0x1f7a5c;
    Shell(Editor& ed):e(ed){
        for(int i=0;i<3;i++) font[i]=CreateFontW(i==2?-19:i?-13:-15,0,0,0,i?600:400,0,0,0,DEFAULT_CHARSET,0,0,ANTIALIASED_QUALITY,0,L"Segoe UI");
        SetBkMode(dc,TRANSPARENT);
    }
    ~Shell(){
        if(bmp){SelectObject(dc,original);DeleteObject(bmp);}
        DeleteDC(dc);for(auto f:font)DeleteObject(f);
        if(tex)glDeleteTextures(1,&tex);
        if(fbo)glDeleteFramebuffers(1,&fbo);
    }
    void resize(int W,int H){
        if(w==W && h==H)return;
        if(bmp){SelectObject(dc,original);DeleteObject(bmp);}
        w=W;h=H;dirty=true;
        BITMAPINFO b{};b.bmiHeader.biSize=sizeof(BITMAPINFOHEADER);b.bmiHeader.biWidth=w;b.bmiHeader.biHeight=-h;
        b.bmiHeader.biPlanes=1;b.bmiHeader.biBitCount=32;
        bmp=CreateDIBSection(dc,&b,DIB_RGB_COLORS,&bits,nullptr,0);
        original=SelectObject(dc,bmp);
    }
    static COLORREF color(int c){return RGB(c>>16,c>>8,c);}
    void box(int x,int y,int a,int b,int c){
        RECT r{x,y,x+a,y+b};SetDCBrushColor(dc,color(c));FillRect(dc,&r,(HBRUSH)GetStockObject(DC_BRUSH));
    }
    void label(int x,int y,int a,std::string s,int c=text,int style=0){
        RECT r{x,y,x+a,y+24};SelectObject(dc,font[style]);SetTextColor(dc,color(c));
        DrawTextA(dc,s.c_str(),-1,&r,DT_SINGLELINE|DT_END_ELLIPSIS|DT_VCENTER|DT_NOPREFIX);
    }
    void button(int x,int y,int a,std::string s,bool on,std::function<void()> run,int fill=raised){
        RECT r{x,y,x+a,y+29};actions.push_back({r,run});
        bool hot=PtInRect(&r,POINT{mx,my});hover|=hot;
        box(x,y,a,29,hot?0x2f493c:on?tint:fill);
        if(on)box(x,y,3,29,jade);
        label(x+10,y+2,a-16,s,on?jade:text);
    }
    bool clean=false;
    bool sif=false,hierarchy=false;
    int item=0,scroll=0;
    void resetPanel(){
        focus=-1;offset=animOffset=item=scroll=0;sif=hierarchy=false;dirty=true;
    }
    BlenderJob job;
    void saveAs(){
        if(!e.scene || job.process)return;
        wchar_t file[32768]{};
        auto name=e.source.filename().replace_extension(".zif");
        wcscpy_s(file,name.c_str());
        OPENFILENAMEW dialog{};dialog.lStructSize=sizeof(dialog);dialog.hwndOwner=GetActiveWindow();
        dialog.lpstrTitle=L"Save PC pair as new files (.zif and .zig)";
        dialog.lpstrFilter=L"PC ZIF and ZIG pair\0*.zif\0\0";dialog.lpstrDefExt=L"zif";
        dialog.lpstrFile=file;dialog.nMaxFile=32768;dialog.Flags=OFN_NOCHANGEDIR|OFN_PATHMUSTEXIST;
        if(!GetSaveFileNameW(&dialog))return;
        try{
            e.savePair(file);e.error.clear();
            MessageBoxW(dialog.hwndOwner,file,L"Saved ZIF and companion ZIG",MB_OK);
        }catch(std::exception const& ex){MessageBoxA(dialog.hwndOwner,ex.what(),"Save failed",MB_ICONERROR);}
    }
    void pollBlender(){
        try{
            if(!job.done())return;
            dirty=true;
            if(job.importing){
                for(auto& file:fs::directory_iterator(job.output)){
                    if(_wcsicmp(file.path().extension().c_str(),L".zif") || file.path().stem().wstring().ends_with(L"_PCRT_SH_Data"))continue;
                    resetPanel();e.open(file.path());
                    if(!e.error.empty())throw std::runtime_error(e.error);
                    break;
                }
            }
            MessageBoxW(GetActiveWindow(),job.output.c_str(),job.importing?L"Rebuilt PC files - see Checks.txt for standalone courses":L"Blender project saved",MB_OK);
        }catch(std::exception const& ex){
            dirty=true;e.error=ex.what();
            MessageBoxA(GetActiveWindow(),ex.what(),"Blender conversion failed",MB_ICONERROR);
        }
    }
    void importBlend(){
        if(job.process)return;
        wchar_t file[32768]{};
        OPENFILENAMEW dialog{};dialog.lStructSize=sizeof(dialog);dialog.hwndOwner=GetActiveWindow();
        dialog.lpstrTitle=L"Import a standalone GSSAR course or an edited Blender project";
        dialog.lpstrFilter=L"GSSAR Blender project\0*.blend\0\0";
        dialog.lpstrFile=file;dialog.nMaxFile=32768;dialog.Flags=OFN_FILEMUSTEXIST|OFN_NOCHANGEDIR;
        if(!GetOpenFileNameW(&dialog))return;
        try{
            auto root=fs::path(file).parent_path();
            job.start(root,file);e.error.clear();
        }catch(std::exception const& ex){e.error=ex.what();}
    }
    void exportProject(bool blender){
        if(job.process)return;
        BROWSEINFOW dlg{};
        dlg.hwndOwner=GetActiveWindow();
        dlg.lpszTitle=L"Choose a destination for a new SIF export folder";
        dlg.ulFlags=BIF_RETURNONLYFSDIRS|BIF_NEWDIALOGSTYLE;
        auto pidl=SHBrowseForFolderW(&dlg);
        if(!pidl)return;
        wchar_t path[MAX_PATH]{};
        bool ok=SHGetPathFromIDListW(pidl,path);
        CoTaskMemFree(pidl);
        if(!ok)return;
        try{
            auto root=fs::path(path)/(e.source.stem().wstring()+(blender?L"_Blender":L"_Export"));
            if(blender){
                Bridge::prepare(e.source,root);
                job.start(root);e.error.clear();return;
            }
            if(!fs::create_directory(root))throw std::runtime_error("Export folder exists. Choose another destination.");
            auto result=SeEditor::UnityExport::ExportSifToUnity(e.source,root);
            if(!result.Success)throw std::runtime_error(result.Error);
            e.error.clear();
            MessageBoxW(dlg.hwndOwner,result.ExportJsonPath.c_str(),L"SIF export complete",MB_OK);
        }catch(std::exception const& ex){e.error=ex.what();}
    }
    void inspector(int r){
        using std::to_string;
        button(r+10,110,110,"Chunks",!hierarchy,[this]{hierarchy=false;scroll=0;});
        button(r+126,110,130,"Hierarchy",hierarchy,[this]{hierarchy=true;scroll=0;});
        button(r+10,146,right-22,"Export SIF to Unity",false,[this]{exportProject(false);});
        button(r+10,181,right-22,"Export to Blender",false,[this]{exportProject(true);},primary);
        int y=220;
        if(hierarchy){
            if(focus<0){label(r+14,y,right-24,"Select a forest on the left",jade);return;}
            auto& g=e.scene->Forests[focus];
            label(r+14,y,right-24,g.Name,jade);
            y+=32;
            for(int i=scroll;i<int(g.TreeObjects.size()) && y+29<h-26;++i,y+=31){
                auto& t=g.TreeObjects[i];
                button(r+10,y,right-20,to_string(t.Tree)+"  "+t.Name+"  ("+to_string(t.Triangles)+")",false,[this,i]{
                    auto& g=e.scene->Forests[focus];auto& t=g.TreeObjects[i];
                    if(!t.IndexCount){
                        for(int j=0;j<int(e.scene->Animations.size());++j){
                            auto& a=e.scene->Animations[j];
                            if(a.Forest==focus && a.Tree==t.Tree && e.camera(j)){e.select(j);break;}
                        }
                        return;
                    }
                    if(e.view.CameraClip>=0)e.select(-1);
                    e.view.Layers().ForestVisible[g.Name]=true;
                    e.view.HighlightObject(g.Name,t.IndexStart,t.IndexCount);
                    float lo[3]={1e30f,1e30f,1e30f},hi[3]={-1e30f,-1e30f,-1e30f};
                    for(size_t j=t.IndexStart;j<size_t(t.IndexStart)+t.IndexCount;++j){
                        auto p=&g.Mesh.Vertices[6ull*g.Mesh.Indices[j]];
                        for(int k=0;k<3;++k){lo[k]=std::min(lo[k],p[k]);hi[k]=std::max(hi[k],p[k]);}
                    }
                    e.view.FrameBounds(lo,hi);
                },panel);
            }
        }else if(!e.chunks.empty()){
            auto& c=e.chunks[item];
            char type[40];std::snprintf(type,sizeof(type),"Type  0x%08X",c.type);
            label(r+14,y,right-20,type,jade);
            label(r+14,y+26,right-20,"Data  "+to_string(c.data)+" / "+to_string(c.total)+" bytes");
            label(r+14,y+52,right-20,"Relocations  "+to_string(c.reloc));
            label(r+14,y+78,right-20,"GPU pair loaded   /   "+to_string(e.chunks.size())+" chunks",muted);
            y+=110;
            for(int i=scroll;i<int(e.chunks.size()) && y+29<h-26;++i,y+=31)
                button(r+10,y,right-20,to_string(i)+"  "+e.chunks[i].name,item==i,[this,i]{item=i;},panel);
        }
    }
    void togglePanels(){
        if(!e.scene)return;
        clean=!clean;dirty=true;hover=false;actions.clear();
        left=clean?0:245;right=clean?0:268;top=clean?0:103;bottom=clean?0:70;
    }
    bool inside(int x,int y)const{return e.scene && x>=left && x<w-right && y>=top && y<h-bottom;}
    void click(int x,int y){
        for(auto& hit:actions)if(PtInRect(&hit.area,POINT{x,y})){auto fn=hit.run;fn();dirty=true;return;}
    }
    void wheel(int x,int y,double dy){
        if(!e.scene)return;
        if(inside(x,y)){e.view.Zoom(float(dy));return;}
        int d=dy>0?-3:3;
        if(sif && x>=w-right){
            int n=hierarchy?(focus<0?0:int(e.scene->Forests[focus].TreeObjects.size())):int(e.chunks.size());
            scroll=std::clamp(scroll+d,0,std::max(0,n-(h-(hierarchy?279:357))/31));
            dirty=true;return;
        }
        if(x<left)offset=std::clamp(offset+d,0,std::max(0,int(e.scene->Forests.size())-(h-327)/31));
        if(x>=w-right)animOffset=std::clamp(animOffset+d,0,std::max(0,int(e.scene->Animations.size())-(h-331)/31));
        dirty=true;
    }
    void browse(){
        wchar_t file[32768]{},exe[32768]{};
        GetModuleFileNameW(nullptr,exe,32768);
        auto root=fs::path(exe).parent_path().parent_path().parent_path()/L"ASR Loose"/L"Resource";
        OPENFILENAMEW dialog{};dialog.lStructSize=sizeof(dialog);dialog.hwndOwner=GetActiveWindow();
        dialog.lpstrFilter=L"PC SIF / ZIF pairs\0*.zif;*.zig;*.sif;*.sig\0\0";dialog.lpstrInitialDir=root.c_str();
        dialog.lpstrFile=file;dialog.nMaxFile=32768;dialog.Flags=OFN_FILEMUSTEXIST|OFN_NOCHANGEDIR;
        if(GetOpenFileNameW(&dialog)){resetPanel();e.open(file);}
    }
    void draw(){
        using std::to_string;
        auto& v=e.view;auto& l=v.Layers();
        actions.clear();hover=false;
        int r=w-right,mid=r-left;
        box(0,0,w,h,bg);box(0,0,w,55,panel);box(0,54,w,1,line);
        box(16,13,30,30,primary);label(24,16,24,"G",text,2);
        label(57,15,155,"GSSAR",text,2);
        label(212,16,24,"/",muted);
        label(235,16,w-900,e.name.empty()?"No scene open":e.name,muted);
        wchar_t loaderPath[32768]{}; GetModuleFileNameW(nullptr,loaderPath,32768);
        if(fs::path(loaderPath).parent_path().filename()==L"build" && fs::is_regular_file(fs::path(loaderPath).parent_path().parent_path()/L"Custom Track Loader.cmd")) button(w-815,13,155,"Add Custom Track",false,[]{
            wchar_t path[32768];GetModuleFileNameW(nullptr,path,32768);
            auto app=fs::path(path).parent_path().parent_path()/L"Custom Track Loader.cmd";
            if((INT_PTR)ShellExecuteW(nullptr,L"open",app.c_str(),nullptr,app.parent_path().c_str(),SW_SHOW)<=32)
                MessageBoxA(nullptr,"Could not start Custom Track Loader.cmd.","GSSAR",MB_OK);
        });
        if(e.scene)button(w-653,13,96,"Save As...",false,[this]{saveAs();},primary);
        button(w-550,13,128,job.process?"Converting...":"Import .blend",false,[this]{importBlend();});
        if(e.scene)button(w-415,13,116,sif?"Workspace":"SIF Viewer",sif,[this]{sif=!sif;if(sif)e.inspect();});
        button(w-292,13,137,"Clip editor",false,[]{
            wchar_t path[32768];GetModuleFileNameW(nullptr,path,32768);
            auto folder=fs::path(path).parent_path();
            auto app=folder/L"GSSARClips.exe";
            if(!fs::is_regular_file(app) && folder.filename()==L"build")app=folder.parent_path()/L"GSSARClips.exe";
            if((INT_PTR)ShellExecuteW(nullptr,L"open",app.c_str(),nullptr,nullptr,SW_SHOW)<=32)
                MessageBoxA(nullptr,"GSSARClips.exe could not start.","GSSAR",MB_OK);
        });
        button(w-144,13,128,"Open SIF / ZIF",false,[this]{browse();},primary);
        box(0,55,left,h-81,panel);box(r,55,right,h-81,panel);
        box(left-1,55,1,h-81,line);box(r,55,1,h-81,line);
        label(16,67,180,"Scene outliner",text,2);label(r+16,67,190,"Inspector",text,2);
        box(0,102,w,1,line);
        if(!e.scene){
            label(16,116,205,"No objects loaded",muted);
            label(r+16,116,right-32,"Select a scene to inspect",muted);
            int x=left+(mid-360)/2,y=h/2-65;
            label(x,y,355,"Open a PC scene",text,2);
            label(x,y+34,355,"Drop a ZIF here with its ZIG alongside it.",muted);
            button(x,y+81,164,"Browse resources",false,[this]{browse();},primary);
        }else{
            int x=left+10;
            button(x,65,58,"Solid",!e.wire&&!e.surface,[this]{e.shade(0);});
            button(x+60,65,95,"Wireframe",e.wire,[this]{e.shade(1);});
            button(x+157,65,83,"Surfaces",e.surface,[this]{e.shade(2);});
            button(x+250,65,86,"Textures",e.textures,[this]{e.key(GLFW_KEY_T);});
            button(r-100,65,90,"Frame all",false,[this]{if(e.view.CameraClip>=0)e.select(-1);e.waypoint=-1;e.view.FrameScene();});
            label(16,112,96,"LAYERS",muted,1);
            if(!e.racer)button(125,108,108,"Sunlight",l.Sunlight,[this]{auto& l=e.view.Layers();l.Sunlight=!l.Sunlight;});
            auto layer=[&](int i,std::string s,bool& flag){
                button(12,141+i*31,left-24,(flag?"[x]   ":"[  ]   ")+s,flag,[p=&flag]{*p=!*p;},panel);
            };
            layer(0,"Visual meshes",l.Forest);layer(1,"Collision",l.Collision);layer(2,"Navigation",l.Navigation);if(e.racer)button(12,234,left-24,"Show extra objects",e.allObjects,[this]{e.racerObjects(!e.allObjects);},panel);
            else layer(3,"Logic",l.Logic);
            label(16,274,left-28,"FORESTS    "+to_string(e.scene->Forests.size()),muted,1);
            for(int i=offset,y=303;i<int(e.scene->Forests.size())&&y+29<h-26;i++,y+=31){
                auto name=e.scene->Forests[i].Name;
                bool visible=l.ForestVisible.count(name)?l.ForestVisible.at(name):v.DefaultForestVisible(name);
                button(10,y,33,visible?"o":"-",visible,[this,name,visible]{e.view.Layers().ForestVisible[name]=!visible;},panel);
                button(44,y,left-54,name,i==focus,[this,i,name]{if(e.view.CameraClip>=0)e.select(-1);focus=i;scroll=0;if(sif)hierarchy=true;e.view.ClearHighlight();e.view.HighlightForest(name);e.view.FrameForest(name);},panel);
            }
            if(sif)inspector(r);
            else{
            label(r+16,116,right-32,focus<0?e.name:e.scene->Forests[focus].Name,jade);
            auto info=[&](int y,std::string key,int n){label(r+16,y,140,key,muted);label(r+164,y,96,to_string(n));};
            if(focus<0){
                info(150,"Textures",int(e.scene->Textures.size()));info(177,"Waypoints",int(e.scene->Waypoints.size()));info(204,"Collision faces",int(e.scene->CollisionTriangles()));
            }else{
                auto& f=e.scene->Forests[focus];info(150,"Trees",f.Trees);info(177,"Triangles",f.Triangles);info(204,"Vertices",f.Vertices);
            }
            button(r+16,237,right-32,"Reset selection",false,[this]{focus=-1;e.view.ClearHighlight();e.select(-1);});
            label(r+16,278,right-32,"ANIMATIONS    "+to_string(e.scene->Animations.size()),muted,1);
            for(int i=animOffset,y=307;i<int(e.scene->Animations.size())&&y+29<h-26;i++,y+=31){
                auto& a=e.scene->Animations[i];
                if(a.Decoded&&a.Frames>0)button(r+10,y,right-20,e.camera(i)?a.TreeName:a.Name+"  /  "+a.TreeName,i==e.clip,[this,i]{e.select(i);},panel);
                else label(r+20,y,right-38,a.Name,muted);
            }
            }
            int y=h-bottom+7;
            if(e.clip>=0){
                button(x,y,80,e.paused?"Play":"Pause",false,[this]{e.key(GLFW_KEY_SPACE);});
                button(x+86,y,80,"Scene",false,[this]{bool cam=e.camera(e.clip);e.select(-1);if(cam)e.road();});
                auto& a=e.scene->Animations[e.clip];
                label(x+178,y+2,112,to_string(int(e.frame)+1)+" / "+to_string(a.Frames),jade);
                int width=mid-308;
                if(e.camera(e.clip)){
                    int n=int(e.scene->Forests[a.Forest].Cameras[a.Tree].size());
                    if(n>1){
                        width-=124;
                        button(r-130,y,120,"Lens "+to_string(v.Lens+1)+" / "+to_string(n)+"  >",false,[this,n]{e.view.Lens=(e.view.Lens+1)%n;});
                    }
                }
                box(x+285,y+12,width,5,line);box(x+285,y+12,int(width*(e.frame+1)/a.Frames),5,jade);
                actions.push_back({{x+285,y,x+285+width,y+28},[this,x,width]{e.paused=true;e.frame=(mx-x-285)*e.scene->Animations[e.clip].Frames/width;}});
            }else if(e.scene->Nav.Waypoints.size()>1){
                button(x,y,82,"Road",e.waypoint>=0,[this]{e.road();});
                button(x+88,y,42,"<",false,[this]{e.road(-1);});
                button(x+134,y,42,">",false,[this]{e.road(1);});
                label(x+190,y+1,mid-210,e.waypoint<0?"Browse waypoints":("Waypoint "+to_string(e.waypoint+1)+" / "+to_string(e.scene->Nav.Waypoints.size())+"     PgUp / PgDn"),muted);
            }else label(x,y+1,mid-22,"Orbit   Left drag       Pan   Right drag       Zoom   Wheel",muted);
        }
        box(0,h-26,w,26,line);
        label(w-308,h-25,110,"F11   Panels",jade,1);
        label(14,h-25,w-330,job.process?"Blender conversion in progress...":e.error.empty()?"PC   /   Sonic & SEGA All-Stars Racing":e.error,e.error.empty()?text:0xe0b04a,1);
        label(w-194,h-25,180,e.scene?to_string(e.view.Stats().TrianglesDrawn)+" triangles":"Ready",jade,1);
        GdiFlush();
    }
    void present(){
        if(!tex){glGenTextures(1,&tex);glGenFramebuffers(1,&fbo);}
        if(dirty||last!=e.name||e.clip>=0){
            draw();dirty=false;last=e.name;
            glBindTexture(GL_TEXTURE_2D,tex);
            glPixelStorei(GL_UNPACK_ALIGNMENT,4);
            glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,w,h,0,GL_BGRA,GL_UNSIGNED_BYTE,bits);
        }
        glBindFramebuffer(GL_READ_FRAMEBUFFER,fbo);
        glFramebufferTexture2D(GL_READ_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,tex,0);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER,0);glDisable(GL_SCISSOR_TEST);
        glBlitFramebuffer(0,0,w,h,0,h,w,0,GL_COLOR_BUFFER_BIT,GL_NEAREST);
        glBindFramebuffer(GL_FRAMEBUFFER,0);
    }
};







