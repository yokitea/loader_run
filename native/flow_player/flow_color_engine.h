/*
 * flow_color_engine.h — Unified Native Flow Color Pipeline
 * =========================================================
 * Shared color grading core for LoaderFlow Studio & SpeedFlow.
 * Include by: flow_player_engine.cpp AND decklink_output_engine.cpp
 *
 * Pipeline:
 *   BGRA → WB → Exposure → CDL → HL/SH → Curves → 3D LUT → ViewAssist → BGRA
 */

#pragma once

#include <iostream>
#include <vector>
#include <string>
#include <sstream>
#include <fstream>
#include <cstring>
#include <cmath>
#include <algorithm>
#include <functional>
#include <thread>
#include <mutex>
#include <atomic>
#include <condition_variable>

struct CurvePoint { float x=0.0f; float y=0.0f; };

struct ColorParams {
    std::string view_mode="lut1";
    bool bypass=false;
    std::string zebra_mode="highlights";
    std::string log_format="sony_slog3";
    int log_format_idx=3;
    float exposure=0.0f, contrast=1.0f, pivot=0.18f;
    float temperature=0.0f, tint=0.0f;
    float highlights=0.0f, shadows=0.0f;
    float slope[3]={1.0f,1.0f,1.0f};
    float offset[3]={0.0f,0.0f,0.0f};
    float power[3]={1.0f,1.0f,1.0f};
    float saturation=1.0f;
    std::string lut_path="";
    float lut_mix=1.0f;
    std::vector<CurvePoint> curve_master,curve_r,curve_g,curve_b;
};

struct LUTCube {
    int size=0; std::vector<float> table; std::string loaded_path="";
    void clear(){size=0;table.clear();loaded_path="";}
    bool load(const std::string& path){
        if(path.empty()){clear();return true;}
        if(path==loaded_path&&size>0)return true;
        clear(); std::ifstream f(path); if(!f.is_open())return false;
        std::string line; int ps=0; std::vector<float> pt;
        while(std::getline(f,line)){
            size_t a=line.find_first_not_of(" \t\r\n"); if(a==std::string::npos)continue;
            std::string s=line.substr(a,line.find_last_not_of(" \t\r\n")-a+1);
            if(s.empty()||s[0]=='#')continue;
            if(s.find("LUT_3D_SIZE")==0){std::istringstream ss(s.substr(11));ss>>ps;if(ps>0&&ps<=129)pt.reserve(ps*ps*ps*3);continue;}
            if(s.find("TITLE")==0||s.find("DOMAIN_")==0||s.find("LUT_1D_SIZE")==0)continue;
            float r=0,g=0,b=0; std::istringstream ss(s); if(ss>>r>>g>>b){pt.push_back(r);pt.push_back(g);pt.push_back(b);}
        }
        if(ps>0&&(int)pt.size()==ps*ps*ps*3){size=ps;table=std::move(pt);loaded_path=path;return true;}
        return false;
    }
    inline void sample(float r,float g,float b,float& or_,float& og,float& ob)const{
        if(size<=1||table.empty()){or_=r;og=g;ob=b;return;}
        float mi=(float)(size-1);
        float rf=std::max(0.0f,std::min(1.0f,r))*mi, gf=std::max(0.0f,std::min(1.0f,g))*mi, bf=std::max(0.0f,std::min(1.0f,b))*mi;
        int r0=(int)rf,g0=(int)gf,b0=(int)bf;
        int r1=std::min(r0+1,size-1),g1=std::min(g0+1,size-1),b1=std::min(b0+1,size-1);
        float dr=rf-r0,dg=gf-g0,db=bf-b0;
        int sg=size,sb=size*size;
        auto get=[&](int ri,int gi,int bi,float& cr,float& cg,float& cb){int i=(ri+gi*sg+bi*sb)*3;cr=table[i];cg=table[i+1];cb=table[i+2];};
        float c000r,c000g,c000b,c100r,c100g,c100b,c010r,c010g,c010b,c110r,c110g,c110b;
        float c001r,c001g,c001b,c101r,c101g,c101b,c011r,c011g,c011b,c111r,c111g,c111b;
        get(r0,g0,b0,c000r,c000g,c000b);get(r1,g0,b0,c100r,c100g,c100b);
        get(r0,g1,b0,c010r,c010g,c010b);get(r1,g1,b0,c110r,c110g,c110b);
        get(r0,g0,b1,c001r,c001g,c001b);get(r1,g0,b1,c101r,c101g,c101b);
        get(r0,g1,b1,c011r,c011g,c011b);get(r1,g1,b1,c111r,c111g,c111b);
        auto L3=[](float a0r,float a0g,float a0b,float a1r,float a1g,float a1b,float t,float& or2,float& og2,float& ob2){or2=a0r*(1-t)+a1r*t;og2=a0g*(1-t)+a1g*t;ob2=a0b*(1-t)+a1b*t;};
        float c00r,c00g,c00b,c01r,c01g,c01b,c10r,c10g,c10b,c11r,c11g,c11b;
        L3(c000r,c000g,c000b,c100r,c100g,c100b,dr,c00r,c00g,c00b);
        L3(c001r,c001g,c001b,c101r,c101g,c101b,dr,c01r,c01g,c01b);
        L3(c010r,c010g,c010b,c110r,c110g,c110b,dr,c10r,c10g,c10b);
        L3(c011r,c011g,c011b,c111r,c111g,c111b,dr,c11r,c11g,c11b);
        float c0r,c0g,c0b,c1r,c1g,c1b;
        L3(c00r,c00g,c00b,c10r,c10g,c10b,dg,c0r,c0g,c0b);
        L3(c01r,c01g,c01b,c11r,c11g,c11b,dg,c1r,c1g,c1b);
        or_=c0r*(1-db)+c1r*db;og=c0g*(1-db)+c1g*db;ob=c0b*(1-db)+c1b*db;
    }
};

static inline float DecodeLogLuma(float v,int fmt){
    v=std::max(0.0f,std::min(1.0f,v));
    if(fmt==0){if(v<0.1496582f)return std::max(0.0f,(v-0.0928f)/5.555556f);return std::max(0.0f,(std::pow(10.0f,(v-0.385537f)/0.247190f)-0.052272f)/5.555556f);}
    if(fmt==1){float a=(262144.0f-16.0f)/117.45f,b=928.0f/1023.0f,c=95.0f/1023.0f;return std::max(0.0f,(std::pow(2.0f,(v-c)/b*14.0f)-0.015625f)/(a*0.015625f)*(0.18f/0.695612f));}
    if(fmt==2){if(v<0.0f)return std::max(0.0f,(v/15.1927f)-0.01f);return std::max(0.0f,(std::pow(10.0f,v/0.224282f)-1.0f)/155.975327f-0.01f);}
    if(fmt==3){if(v>=0.16736f)return std::max(0.0f,std::pow(10.0f,(v-0.410557f)/0.25562f)*0.18f-0.01f);return std::max(0.0f,(v-0.09286f)*0.01f/(0.16736f-0.09286f));}
    if(fmt==4){if(v<0.13388f)return std::max(0.0f,(v-0.005494f)/0.086928f);return std::max(0.0f,std::exp((v-0.6300586f)*8.2836059f));}
    if(fmt==5||fmt==6){if(v<0.09286f)return std::max(0.0f,-(std::pow(10.0f,(0.09286f-v)/0.24136f))*0.135529f+0.135529f);return std::max(0.0f,(std::pow(10.0f,(v-0.24136f))*0.135529f-0.135529f));}
    if(fmt==7){if(v<=0.14f)return std::max(0.0f,(v-0.0929f)/6.025f);return std::max(0.0f,(std::pow(10.0f,(v-0.398f)/0.261f)-0.0054f)/0.9946f);}
    if(fmt==8){if(v<0.08f)return std::max(0.0f,v/1.5f);return std::max(0.0f,std::pow(std::max(0.0f,(v-0.06f)/0.94f),2.4f));}
    if(fmt==9){if(v<0.181f)return std::max(0.0f,(v-0.125f)/5.6f);return std::max(0.0f,std::pow(10.0f,(v-0.423f)/0.2415f)-0.0087f);}
    if(fmt==10){if(v<0.100583f)return std::max(0.0f,(v-0.092864f)/8.799461f);return std::max(0.0f,(std::pow(10.0f,(v-0.384316f)/0.245281f)-0.006497f)/0.993503f);}
    return v;
}

static inline void GetFalseColorRGB(float ev,float& r,float& g,float& b){
    if(ev>=5.0f){r=1;g=1;b=1;}else if(ev>=3.0f){r=0.902f;g=0;b=0;}else if(ev>=1.5f){r=1;g=0.647f;b=0;}
    else if(ev>=0.5f){r=0.95f;g=0.55f;b=0.65f;}else if(ev>=-0.5f){r=0.2f;g=0.8f;b=0.2f;}
    else if(ev>=-1.5f){r=0.2f;g=0.7f;b=0.9f;}else if(ev>=-3.0f){r=0.1f;g=0.3f;b=0.8f;}
    else{r=0;g=0;b=0;}
}

static inline uint8_t ClampToByte(float v){float s=v*255.0f+0.5f;if(s<=0.0f)return 0;if(s>=255.0f)return 255;return(uint8_t)s;}

static inline float EvaluateCurve1D(float val,const std::vector<CurvePoint>& pts){
    if(pts.size()<2)return std::max(0.0f,std::min(1.0f,val));
    if(val<=pts.front().x)return std::max(0.0f,std::min(1.0f,pts.front().y));
    if(val>=pts.back().x)return std::max(0.0f,std::min(1.0f,pts.back().y));
    size_t n=pts.size(),idx=0;
    for(size_t i=0;i<n-1;++i)if(pts[i].x<=val&&val<=pts[i+1].x){idx=i;break;}
    float x0=pts[idx].x,y0=pts[idx].y,x1=pts[idx+1].x,y1=pts[idx+1].y,dx=x1-x0;
    if(dx<=1e-6f)return std::max(0.0f,std::min(1.0f,y0));
    std::vector<float> sec(n-1),tan(n);
    for(size_t i=0;i<n-1;++i){float d=pts[i+1].x-pts[i].x;sec[i]=(d>1e-6f)?(pts[i+1].y-pts[i].y)/d:0.0f;}
    tan[0]=sec[0];for(size_t i=1;i<n-1;++i)tan[i]=(sec[i-1]*sec[i]<=0.0f)?0.0f:(sec[i-1]+sec[i])*0.5f;tan[n-1]=sec[n-2];
    float t=(val-x0)/dx,t2=t*t,t3=t2*t;
    return std::max(0.0f,std::min(1.0f,(2*t3-3*t2+1)*y0+(t3-2*t2+t)*dx*tan[idx]+(-2*t3+3*t2)*y1+(t3-t2)*dx*tan[idx+1]));
}

struct PrimaryLookupTables{float r[256];float g[256];float b[256];};

static inline void BuildPrimaryTables(const ColorParams& p,PrimaryLookupTables& luts){
    float em=std::pow(2.0f,p.exposure);
    float gr=std::max(0.0f,1.0f+p.temperature*0.4f+p.tint*0.2f);
    float gg=std::max(0.0f,1.0f-p.tint*0.4f);
    float gb=std::max(0.0f,1.0f-p.temperature*0.4f+p.tint*0.2f);
    float sr=p.slope[0]*gr*em*p.contrast,sg=p.slope[1]*gg*em*p.contrast,sbv=p.slope[2]*gb*em*p.contrast;
    float po=p.pivot*(1.0f-p.contrast);
    float or_=p.offset[0]*p.contrast+po,og=p.offset[1]*p.contrast+po,ob=p.offset[2]*p.contrast+po;
    for(int i=0;i<256;++i){
        float v=(float)i*(1.0f/255.0f);
        float r=std::max(0.0f,v*sr+or_);if(p.power[0]!=1.0f&&r>0.0f)r=std::pow(r,p.power[0]);
        if(!p.curve_r.empty())r=EvaluateCurve1D(r,p.curve_r);if(!p.curve_master.empty())r=EvaluateCurve1D(r,p.curve_master);luts.r[i]=r;
        float g_=std::max(0.0f,v*sg+og);if(p.power[1]!=1.0f&&g_>0.0f)g_=std::pow(g_,p.power[1]);
        if(!p.curve_g.empty())g_=EvaluateCurve1D(g_,p.curve_g);if(!p.curve_master.empty())g_=EvaluateCurve1D(g_,p.curve_master);luts.g[i]=g_;
        float b_=std::max(0.0f,v*sbv+ob);if(p.power[2]!=1.0f&&b_>0.0f)b_=std::pow(b_,p.power[2]);
        if(!p.curve_b.empty())b_=EvaluateCurve1D(b_,p.curve_b);if(!p.curve_master.empty())b_=EvaluateCurve1D(b_,p.curve_master);luts.b[i]=b_;
    }
}

class FrameThreadPool{
public:
    explicit FrameThreadPool(size_t n=0){
        if(n==0){n=std::thread::hardware_concurrency();if(n<4)n=4;if(n>16)n=16;}
        num_threads_=n;stop_=false;generation_=0;completed_=0;
        for(size_t i=0;i<n;++i){workers_.emplace_back([this,i](){
            uint64_t mg=0;
            while(true){
                {std::unique_lock<std::mutex> lk(mutex_);cv_start_.wait(lk,[this,mg](){return stop_||(generation_>mg);});if(stop_)return;mg=generation_;}
                if(task_fn_)task_fn_(i,num_threads_);
                if(++completed_==num_threads_){std::lock_guard<std::mutex> lk(mutex_);cv_done_.notify_one();}
            }
        });}
    }
    ~FrameThreadPool(){
        {std::lock_guard<std::mutex> lk(mutex_);stop_=true;}cv_start_.notify_all();
        for(auto& w:workers_)if(w.joinable())w.join();
    }
    void RunParallel(std::function<void(size_t,size_t)> fn){
        {std::lock_guard<std::mutex> lk(mutex_);task_fn_=fn;completed_=0;generation_++;}
        cv_start_.notify_all();
        std::unique_lock<std::mutex> lk(mutex_);cv_done_.wait(lk,[this](){return completed_==num_threads_;});
    }
    size_t GetNumThreads()const{return num_threads_;}
private:
    size_t num_threads_;
    std::vector<std::thread> workers_;
    std::mutex mutex_;
    std::condition_variable cv_start_,cv_done_;
    std::function<void(size_t,size_t)> task_fn_;
    std::atomic<size_t> completed_{0};
    uint64_t generation_{0};
    bool stop_{false};
};

// noFlip=true: BGRA input (from native LibAV/FFmpeg decoder)
// noFlip=false: RGBA input (from WebGL readPixels)
// Output always: BGRA (DeckLink hardware format)
static void ProcessFrameSlice(const uint8_t* __restrict src,uint8_t* __restrict dst,
                              int width,int start_y,int end_y,int height,bool noFlip,
                              const ColorParams& params,const PrimaryLookupTables& luts,
                              const float* __restrict lut_data,int lut_size){
    const size_t rb=width*4;
    bool hs=(std::abs(params.saturation-1.0f)>0.001f);
    bool hl=(lut_data&&lut_size>1&&params.lut_mix>0.0f);
    float lmi=(float)(lut_size-1);
    bool hhs=(params.shadows!=0.0f||params.highlights!=0.0f);
    float sg=params.shadows*0.2f,hg=params.highlights*0.2f;
    bool is_log=(params.view_mode=="log"),is_bp=params.bypass;
    bool is_fc=(params.view_mode=="false_color"),is_zb=(params.view_mode=="zebra");
    bool is_bo=(params.view_mode=="blue_only"),is_mn=(params.view_mode=="mono");

    for(int y=start_y;y<end_y;++y){
        int sy=noFlip?y:(height-1-y);
        const uint8_t* __restrict sR=src+sy*rb;
        uint8_t* __restrict dR=dst+y*rb;
        for(int x=0;x<width;++x){
            int o=x*4;
            uint8_t r_raw,g_raw,b_raw;
            if(noFlip){b_raw=sR[o+0];g_raw=sR[o+1];r_raw=sR[o+2];}
            else      {r_raw=sR[o+0];g_raw=sR[o+1];b_raw=sR[o+2];}
            if(is_log){dR[o+0]=b_raw;dR[o+1]=g_raw;dR[o+2]=r_raw;dR[o+3]=255;continue;}
            float r,g,b;
            if(is_bp){r=(float)r_raw*(1.0f/255.0f);g=(float)g_raw*(1.0f/255.0f);b=(float)b_raw*(1.0f/255.0f);}
            else{
                r=luts.r[r_raw];g=luts.g[g_raw];b=luts.b[b_raw];
                if(hhs){float av=(r+g+b)*0.3333f;
                    if(params.shadows!=0.0f&&av<0.4f){float m=(1.0f-av*2.5f)*sg;r+=m;g+=m;b+=m;}
                    if(params.highlights!=0.0f&&av>0.6f){float m=(av-0.6f)*2.5f*hg;r+=m;g+=m;b+=m;}
                    r=std::max(0.0f,std::min(1.0f,r));g=std::max(0.0f,std::min(1.0f,g));b=std::max(0.0f,std::min(1.0f,b));}
                if(hs){float l=0.2126f*r+0.7152f*g+0.0722f*b;
                    r=std::max(0.0f,std::min(1.0f,l+(r-l)*params.saturation));
                    g=std::max(0.0f,std::min(1.0f,l+(g-l)*params.saturation));
                    b=std::max(0.0f,std::min(1.0f,l+(b-l)*params.saturation));}
                if(hl){
                    float ri=r*lmi,gi=g*lmi,bi=b*lmi;
                    int r0=(int)ri,g0=(int)gi,b0=(int)bi;
                    int r1=std::min(r0+1,lut_size-1),g1=std::min(g0+1,lut_size-1),b1=std::min(b0+1,lut_size-1);
                    float dr=ri-r0,dg=gi-g0,db=bi-b0;
                    auto gl=[&](int ri2,int gi2,int bi2,float& cr,float& cg2,float& cb){
                        int idx=(ri2+gi2*lut_size+bi2*lut_size*lut_size)*3;cr=lut_data[idx];cg2=lut_data[idx+1];cb=lut_data[idx+2];};
                    float c000r,c000g,c000b,c100r,c100g,c100b,c010r,c010g,c010b,c110r,c110g,c110b;
                    float c001r,c001g,c001b,c101r,c101g,c101b,c011r,c011g,c011b,c111r,c111g,c111b;
                    gl(r0,g0,b0,c000r,c000g,c000b);gl(r1,g0,b0,c100r,c100g,c100b);
                    gl(r0,g1,b0,c010r,c010g,c010b);gl(r1,g1,b0,c110r,c110g,c110b);
                    gl(r0,g0,b1,c001r,c001g,c001b);gl(r1,g0,b1,c101r,c101g,c101b);
                    gl(r0,g1,b1,c011r,c011g,c011b);gl(r1,g1,b1,c111r,c111g,c111b);
                    float c00r=c000r*(1-dr)+c100r*dr,c00g=c000g*(1-dr)+c100g*dr,c00b=c000b*(1-dr)+c100b*dr;
                    float c01r=c001r*(1-dr)+c101r*dr,c01g=c001g*(1-dr)+c101g*dr,c01b=c001b*(1-dr)+c101b*dr;
                    float c10r=c010r*(1-dr)+c110r*dr,c10g=c010g*(1-dr)+c110g*dr,c10b=c010b*(1-dr)+c110b*dr;
                    float c11r=c011r*(1-dr)+c111r*dr,c11g=c011g*(1-dr)+c111g*dr,c11b=c011b*(1-dr)+c111b*dr;
                    float c0r=c00r*(1-dg)+c10r*dg,c0g=c00g*(1-dg)+c10g*dg,c0b=c00b*(1-dg)+c10b*dg;
                    float c1r=c01r*(1-dg)+c11r*dg,c1g=c01g*(1-dg)+c11g*dg,c1b=c01b*(1-dg)+c11b*dg;
                    float lr=c0r*(1-db)+c1r*db,lg=c0g*(1-db)+c1g*db,lb=c0b*(1-db)+c1b*db;
                    float mx=std::max(0.0f,std::min(1.0f,params.lut_mix));
                    r=r*(1-mx)+lr*mx;g=g*(1-mx)+lg*mx;b=b*(1-mx)+lb*mx;
                }
            }
            if(is_mn){float l=0.2126f*r+0.7152f*g+0.0722f*b;r=g=b=l;}
            else if(is_bo){r=b;g=b;}
            else if(is_fc){float l=0.2126f*r+0.7152f*g+0.0722f*b;float lin=DecodeLogLuma(l,params.log_format_idx);float ev=(lin>1e-6f)?std::log2(lin/0.18f):-99.0f;GetFalseColorRGB(ev,r,g,b);}
            else if(is_zb){float l=0.2126f*r+0.7152f*g+0.0722f*b;bool tr=false;
                if(params.zebra_mode=="highlights")tr=(l>0.9f);else if(params.zebra_mode=="skin")tr=(l>0.45f&&l<0.55f);else if(params.zebra_mode=="gray")tr=(l>0.17f&&l<0.19f);
                if(tr&&((x+y)%8)<4){r=1;g=1;b=0;}}
            dR[o+0]=ClampToByte(b);dR[o+1]=ClampToByte(g);dR[o+2]=ClampToByte(r);dR[o+3]=255;
        }
    }
}
