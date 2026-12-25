#pragma once
#include "Backend/TextureDecode.hpp"
#include "SlLib/Math/Vector.hpp"
#include <unordered_map>
#include <charconv>

// glTF 2.0 binary writer. Scene meshes already contain bind-world positions.
namespace Glb {
using namespace GSSAR::Backend;
using std::string;
using std::vector;
using std::to_string;
using List=vector<string>;
inline string quote(string s){
    string out="\"";
    for(unsigned char c:s){
        if(c=='"' || c=='\\')out+='\\';
        out+=c<32 || c>=127?'_':char(c);
    }
    return out+'"';
}
inline string array(const List& items){
    string s="[";
    for(auto& x:items){if(s.size()>1)s+=',';s+=x;}
    return s+"]";
}
inline string numbers(const float* p,int n){
    List seq;
    for(int i=0;i<n;++i){
        char b[48];
        auto r=std::to_chars(b,b+48,p[i]);
        seq.emplace_back(b,r.ptr);
    }
    return array(seq);
}
inline void normalize(float* p,int n){
    double sum=0;
    for(int i=0;i<n;i++)sum+=double(p[i])*p[i];
    if(!std::isfinite(sum) || sum<1e-14){
        std::fill_n(p,n,0.f);p[n-1]=1;
    }else for(int i=0;i<n;i++)p[i]=float(p[i]/std::sqrt(sum));
}
inline void clean(float* p){
    for(int i=0;i<10;i++)if(!std::isfinite(p[i]))p[i]=0;
    normalize(p+3,4);
    for(int i=7;i<10;++i)if(std::abs(p[i])<1e-4f)p[i]=1;
}

struct Writer {
    const TrackScene& scene;
    List roots,nodes,skins,meshes,materials,images,textures,animations,views,accessors;
    vector<uint8_t> bin;
    std::map<int,int> imageIds;
    std::map<string,int> materialIds;
    int skipped=0,missing=0;
    explicit Writer(const TrackScene& s):scene(s){}
    void align(){while(bin.size()%4)bin.push_back(0);}
    string block(const void* data,size_t bytes){
        align();
        if(!bytes || bytes+bin.size()>0xf0000000ull)throw std::runtime_error("Invalid or oversized GLB buffer");
        views.push_back("{\"buffer\":0,\"byteOffset\":"+to_string(bin.size())+",\"byteLength\":"+to_string(bytes)+"}");
        auto p=static_cast<const uint8_t*>(data);
        bin.insert(bin.end(),p,p+bytes);
        return to_string(views.size()-1);
    }
    template<class T> string accessor(const vector<T>& data,int dim,bool bounds=false){
        string type=dim==16?"MAT4":dim==1?"SCALAR":"VEC"+to_string(dim);
        int component=std::is_same_v<T,float>?5126:sizeof(T)==2?5123:5125;
        string s="{\"bufferView\":"+block(data.data(),data.size()*sizeof(T))+",\"componentType\":"+to_string(component)+
            ",\"count\":"+to_string(data.size()/dim)+",\"type\":"+quote(type);
        if(bounds){
            float lo[3],hi[3];
            for(int j=0;j<dim;j++)lo[j]=hi[j]=float(data[j]);
            for(size_t j=0;j<data.size();j++){
                int k=int(j%dim);lo[k]=std::min(lo[k],float(data[j]));hi[k]=std::max(hi[k],float(data[j]));
            }
            s+=",\"min\":"+numbers(lo,dim)+",\"max\":"+numbers(hi,dim);
        }
        accessors.push_back(s+"}");
        return to_string(accessors.size()-1);
    }
    int texture(int id){
        if(size_t(id)>=scene.Textures.size())return -1;
        if(imageIds.count(id))return imageIds[id];
        auto& t=scene.Textures[id];
        ImageRgba img;string error;
        if(t.Cubemap || !DecodeDds(t.Dds,img,error)){++missing;return imageIds[id]=-1;}
        auto png=EncodePng(img);
        int index=int(images.size());
        images.push_back("{\"name\":"+quote(t.Name)+",\"mimeType\":\"image/png\",\"bufferView\":"+block(png.data(),png.size())+"}");
        textures.push_back("{\"source\":"+to_string(index)+",\"name\":"+quote(t.Name)+"}");
        return imageIds[id]=index;
    }
    string material(const ForestGroup& g,const PrimRange& p){
        string s="{\"name\":"+quote(p.Material)+",\"doubleSided\":true,\"pbrMetallicRoughness\":{\"metallicFactor\":0,\"roughnessFactor\":0.75";
        int id=texture(p.TextureIndex);
        if(id>=0)s+=",\"baseColorTexture\":{\"index\":"+to_string(id)+"}";
        else if(p.BaseColor[0]>=0){
            float rgba[4]={0,0,0,1};
            for(int i=0;i<3;i++)rgba[i]=std::clamp(p.BaseColor[i],0.f,1.f);
            s+=",\"baseColorFactor\":"+numbers(rgba,4);
        }
        s+="}";
        if(p.Blend==1)s+=",\"alphaMode\":\"MASK\"";
        if(p.Blend==2 || p.Blend==4)s+=",\"alphaMode\":\"BLEND\"";
        List slots;
        for(auto& slot:p.MaterialTextures){
            for(int k=0;k<int(scene.Textures.size());k++){
                auto& t=scene.Textures[k];
                if(t.Forest!=g.Name || t.Name!=slot.first)continue;
                int index=texture(k);
                if(index>=0)slots.push_back("{\"name\":"+quote(t.Name)+",\"texture\":"+to_string(index)+"}");
                break;
            }
        }
        s+=",\"extras\":{\"sourceTextures\":"+array(slots)+"}}";
        auto [it,added]=materialIds.emplace(s,int(materials.size()));
        if(added)materials.push_back(s);
        return to_string(it->second);
    }
