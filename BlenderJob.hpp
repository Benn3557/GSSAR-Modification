#pragma once
// Owned by Shell. Keep the viewport responsive while Blender reads or writes a project.
struct BlenderJob {
    HANDLE process=nullptr;
    fs::path root,output;
    bool importing=false;
    ~BlenderJob(){if(process)CloseHandle(process);}
    static fs::path executable(){
        if(auto path=_wgetenv(L"GSSAR_BLENDER");path && fs::is_regular_file(path))return path;
        if(auto path=_wgetenv(L"GASSAR_BLENDER");path && fs::is_regular_file(path))return path;
        for(wchar_t drive=L'C';drive<=L'Z';++drive){
            auto p=fs::path(std::wstring(1,drive)+L":/SteamLibrary/steamapps/common/Blender/blender.exe");
            if(fs::is_regular_file(p))return p;
        }
        throw std::runtime_error("Set GSSAR_BLENDER to the path of blender.exe");
    }
    void start(fs::path project,fs::path blend={}){
        if(process)throw std::runtime_error("Blender is already processing a project");
        auto app=executable();
        wchar_t module[32768]{};
        GetModuleFileNameW(nullptr,module,32768);
        auto script=fs::path(module).parent_path()/L"BlenderBridge.py";
        if(!fs::is_regular_file(script))throw std::runtime_error("Missing BlenderBridge.py beside GSSAR.exe");
        root=project;
        importing=!blend.empty();
        auto quote=[](fs::path p){return L"\""+p.wstring()+L"\"";};
        std::wstring cmd=quote(app)+L" --background --factory-startup --disable-autoexec --python-exit-code 1 --python "+quote(script)+L" -- ";
        cmd+=(importing?L"import ":L"export ")+quote(root);
        output=root/L"Scene.blend";
        if(importing){
            output=root/L"Rebuilt";
            for(int i=2;fs::exists(output);++i)output=root/(L"Rebuilt_"+std::to_wstring(i));
            cmd+=L" "+quote(blend)+L" "+quote(output);
        }
        STARTUPINFOW si{};si.cb=sizeof(si);si.dwFlags=STARTF_USESHOWWINDOW;si.wShowWindow=SW_HIDE;
        PROCESS_INFORMATION pi{};
        if(!CreateProcessW(app.c_str(),cmd.data(),nullptr,nullptr,FALSE,CREATE_NO_WINDOW,nullptr,root.c_str(),&si,&pi))
            throw std::runtime_error("Could not start Blender");
        CloseHandle(pi.hThread);process=pi.hProcess;
    }
    bool done(){
        if(!process || WaitForSingleObject(process,0)!=WAIT_OBJECT_0)return false;
        DWORD status=1;GetExitCodeProcess(process,&status);
        CloseHandle(process);process=nullptr;
        if(status!=0 || !fs::exists(output)){
            std::ifstream log(root/"bridge-error.txt");
            std::string last,line;
            while(std::getline(log,line))if(!line.empty())last=line;
            throw std::runtime_error(last.empty()?"Blender did not complete the conversion":last);
        }
        return true;
    }
};
