// An original procedural street and parking sign. No source footage or 3D assets.
#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <map>
#include <omp.h>
#include <string>
#include <vector>
#include <random>
using namespace std;
constexpr int W=720,H=1280, horizon=799, fps=24;
constexpr int frames=16*fps, batchSize=8, townCount=10;
constexpr float pi=3.14159265f;
float sat(float f){return clamp(f,0.f,1.f);}
float ease(float t){t=sat(t);return t*t*(3-2*t);}
float ramp(float t,float a,float b){return ease((t-a)/(b-a));}
struct C{
 float r,g,b;
 C(float r=0,float g=0,float b=0):r(r),g(g),b(b){}
 C operator+(C a)const{return {r+a.r,g+a.g,b+a.b};}
 C operator-(C a)const{return {r-a.r,g-a.g,b-a.b};}
 C operator*(float v)const{return {r*v,g*v,b*v};}
 C operator*(C o)const{return {r*o.r,g*o.g,b*o.b};}
 C &operator+=(C o){return *this=*this+o;}
};
C mix(C a,C b,float t){return a+(b-a)*t;}
const C teal(78,243,211),gold(255,187,80),white(245,250,251),red(255,109,74),blue(43,150,212),steel(174,207,220),black(4,14,25);
uint32_t hash32(uint32_t n){n^=n>>16;n*=0x7feb352d;n^=n>>15;n*=0x846ca68b;n^=n>>16;return n;}
float rnd(int x,int y=0){return (hash32(uint32_t(x)*12713u+uint32_t(y)*29863u)&65535)/65535.f;}
struct Glyph {int w,h;vector<unsigned char> a;};
map<string,Glyph> font;
bool fonts(){
 ifstream f("glyphs.bin",ios::binary);
 while(f.peek()!=EOF){
  char key[24];
  if(!f.read(key,sizeof key)||!key[0]||!memchr(key,0,sizeof key)||font.count(key))return false;
  auto &m=font[key];
  if(!f.read(reinterpret_cast<char*>(&m.w),4)||!f.read(reinterpret_cast<char*>(&m.h),4))return false;
  if(m.w<=0||m.h<=0||m.w>4096||m.h>4096)return false;
  m.a.resize(m.w*m.h);
  if(!f.read(reinterpret_cast<char*>(m.a.data()),m.a.size()))return false;
 }
 return f.eof()&&!font.empty();
}
struct Pic{
 int w,h;vector<C> px;
 Pic(int w=W,int h=H):w(w),h(h),px(w*h){}
 C& at(int x,int y){return px[y*w+x];}
 C sample(float x,float y)const{
  x=clamp(x,0.f,w-1.01f);y=clamp(y,0.f,h-1.01f);
  int i=int(x)+int(y)*w; float u=x-int(x),v=y-int(y);
  return mix(mix(px[i],px[i+1],u),mix(px[i+w],px[i+w+1],u),v);
 }
 void dot(int x,int y,C a,float op=1){if(x>=0&&x<w&&y>=0&&y<h)at(x,y)=mix(at(x,y),a,op);}
 void rect(int l,int t,int r,int b,C a,float op=1){
  for(int y=max(t,0);y<min(h,b);y++)for(int x=max(0,l);x<min(w,r);x++)at(x,y)=mix(at(x,y),a,op);
 }
 void circle(float u,float v,float radius,C c,float op=1){
  for(int y=max(0,int(v-radius-1));y<min(h,int(v+radius+2));y++)for(int x=max(0,int(u-radius-1));x<min(w,int(u+radius+2));x++)
  dot(x,y,c,op*sat(radius+.5f-hypotf(x-u,y-v)));
 }
 void light(float u,float v,float rx,float ry,C c){
  for(int y=max(0,int(v-ry));y<min(h,int(v+ry+1));y++)for(int x=max(0,int(u-rx));x<min(w,int(u+rx+1));x++){
   float dx=(x-u)/rx,dy=(y-v)/ry,q=max(0.f,1-dx*dx-dy*dy);
   at(x,y)+=c*(q*q*q);
  }
 }
 void wire(float u,float v,float x,float y,float d,C c,float op=1){
  int n=ceil(max(fabs(x-u),fabs(y-v)));
  for(int i=0;i<=n;i++){float f=float(i)/max(n,1);circle(u+f*(x-u),v+f*(y-v),d*.5,c,op);}
 }
 void text(string name,float x,float y,C c,float op=1,float align=.5){
  auto &m=font.at(name);int l=round(x-align*m.w),t=round(y-m.h*.5);
  for(int b=0;b<m.h;b++)for(int a=0;a<m.w;a++){int f=m.a[b*m.w+a];if(f)dot(l+a,t+b,c,op*(f/255.f));}
 }
 void soften(int r){
  vector<C> a(px.size());
  for(int y=0;y<h;y++){
   C c;for(int k=-r;k<=r;k++)c+=at(max(0,k),y);
   for(int x=0;x<w;x++){a[y*w+x]=c*(1.f/(2*r+1)); c+=at(min(x+r+1,w-1),y)-at(max(0,x-r),y);}
  }
  for(int x=0;x<w;x++){
   C c;for(int k=-r;k<=r;k++)c+=a[max(0,k)*w+x];
   for(int y=0;y<h;y++){at(x,y)=c*(1.f/(2*r+1));c+=a[min(y+r+1,h-1)*w+x]-a[max(0,y-r)*w+x];}
  }
 }
};
// A second drawing target lets the planner follow the actual caption timing.
// It records glyph keys without allocating a screen or drawing any pixels.
struct GlyphPlan{
 vector<string> keys;
 void text(const string &name,float,float,C,float=1,float=.5){
  if(find(keys.begin(),keys.end(),name)==keys.end())keys.push_back(name);
 }
 void rect(int,int,int,int,C,float=1){}
 void circle(float,float,float,C,float=1){}
 void wire(float,float,float,float,float,C,float=1){}
};
string town(int i){return "town"+to_string(i%townCount);}
template<class Surface>
void panelText(Surface &z,int i){
 C colour=i?gold:teal;
 z.text("P",147,104,white*1.25);
 z.text("sign",147,209,black);
 auto n="fee"+to_string(i);int width=font.at(n).w+46;
 z.text(n,147-width/2,286,colour*1.14,1,0);
 z.text("yen",147+width/2,299,colour,1,1);
}
Pic city(0,0),panels[2]={Pic(0,0),Pic(0,0)};
void init(){
 mt19937 rng(418);auto R=[&](int n){return int(rng()%n);};
 city=Pic(920,924);
 auto &b=city;
 for(int y=0;y<b.h;y++)b.rect(0,y,b.w,y+1,mix(C(6,15,35),C(60,117,150),ramp(y,200,797)));
 for(int layer=0;layer<3;layer++){
  for(int x=-7;x<b.w;){
   int w=42+R(55)+layer*35, y=340+R(254)-layer*40;
   if(layer==1&&x>295&&x<610)y+=125;
   if(layer==2&&x>155&&x<720){x+=w;continue;}
   C base=C(11,29,46)+C(11,25,30)*(2-layer)+C(3,6,9)*R(3);
   b.rect(x,y,x+w,850,base);b.rect(x+8,y-19,x+w/2,y,base);
   b.rect(x+w/3,y-53,x+w/3+2,y,base);
   if(R(3)==0){b.light(x+w/3,y-53,13,13,red*.5);b.circle(x+w/3,y-53,2,red*2);}
   b.rect(x,y,x+w,y+4,steel,.14);
   int dx=11+layer*8,dy=18+layer*11;
   for(int j=y+13;j<824;j+=dy){
    b.rect(x,j+dy-6,x+w,j+dy-4,C(9,23,36),.6);
    for(int k=x+6;k<=x+w-dx;k+=dx){
     float q=R(100)/100.f;
     C c=(R(3)==0?gold:((R(2)==0)?C(137,213,242):C(255,217,166)))*(.28+q*.96);
     b.rect(k,j,k+dx-5,j+dy/2, q>.64?c:base*.7);
     b.rect(k+dx/2-2,j,k+dx/2,j+dy/2,base,.85);
     if(q>.63)b.light(k+dx*.5,j+dy*.25,dx*1.1,dy*.9,c*.11);
    }
   }
   b.rect(x+w*3/4,y,x+w,850,black,.6);
   x+=w+R(7);
  }
 }
 // Storefronts, lamps and hanging power cables.
 for(int x=0;x<b.w;){int w=50+R(141),y=678+R(70); C c=R(2)?C(141,205,219):C(218,142,86);
  b.rect(x,y-5,x+w,845,black); b.rect(x+5,y,x+w-5,y+8,c);
  for(int j=x+7;j<x+w-13;j+=16){
   b.rect(j,y+26,j+13,817,c*(.17+R(10)*.07));
   b.rect(j+2,y+42+R(16),j+11,814,C(22,39,52),.6);
  }
  b.rect(x,y+7,x+w,y+16,C(9,27,43));
  b.light(x+w*.5,y,w,103,c*.16);x+=w;
 }
 for(int i=0;i<11;i++){
  int x=R(912),y=510+R(215); C c=i%3==0?red:(i%2?teal:gold);
  b.rect(x-6,y-15,x+53,y+18,black);b.rect(x-4,y-13,x+51,y+16,c,.27);
  b.text(town(i),x+23,y+1,c*1.8);
  b.light(x+23,y,82,65,c*.25);
 }
 for(int i=0;i<4;i++){
  float u=140+i*218,v=391+R(214);
  b.rect(u,v-60,u+7,864,C(5,19,34));
  for(int j=0;j<3;j++)b.rect(u-28,v+j*15,u+31,v+j*15+3,black);
  for(int j=0;j<4;j++)for(int k=-1;k<330;k++){
   int sy=v+15*j+int(75*sin(pi*k/333.)-k*.41);
   b.rect(u+k,sy,u+k+2,sy+2,black,.85);
  }
 }
 for(int i=0;i<6;i++){
  float x=100+R(763),y=587+R(162); C c=i%2?C(255,171,89):C(123,220,255);
  b.rect(x,y,x+5,854,C(6,24,38)); b.wire(x,y,x+22,y-11,4,black);
  b.rect(x+19,y-13,x+48,y-8,c*2);b.light(x+31,y-7,67,55,c*.5);b.light(x+31,y-7,27,21,c);
 }
 b.rect(0,835,920,924,C(12,25,36));
 for(int i=0;i<135;i++){
  int x=R(920),y=769+R(74),r=1+R(5);
  C c=(R(3)==1?red:(R(2)?C(255,180,105):C(121,218,255)));
  b.light(x,y,r*6,r*6,c*.25);b.circle(x,y,r,c*(.7+R(3)*.4),.84);
 }
 b.soften(2);b.soften(2);
 for(int i=0;i<2;i++){
  panels[i]=Pic(294,365);
  auto &z=panels[i];C colour=i?gold:teal;
  for(int j=0;j<365;j++)for(int k=0;k<294;k++){
   float u=k-147,v=j-182.5;
   float d=hypotf(max(0.f,fabsf(u)-122),max(0.f,fabsf(v)-157.5f))-24;
   C a=d>-3?C(89,112,124):(d>-10?C(8,27,41):(d>-16?colour*1.35:C(8,29,42)));
   if(d<-20&&j<185)a=mix(C(14,89,107),C(8,43,66),j/182.f);
   if(d<-20&&j>=185&&j<233)a=colour;
   a+=C(1,1,1)*(rnd(k,j)*4+11*expf(-abs(k+j*.27f-48)/42.f));
   if(j>232&&j<338&&k>21&&k<273&&j%3==0)a=a*.77;
   z.at(k,j)=a;
  }
  panelText(z,i);
  for(int x:{25,269})for(int y:{24,341}){z.circle(x,y,3,C(84,125,129));z.wire(x-1,y-1,x+1,y+1,1,black);}
  for(int j=0;j<160;j++){int x=R(275)+10,y=R(345)+10;z.circle(x,y,1.15,black,.34);z.dot(x,y-1,white,.55);}
 }
}
float flip(float t){return ramp(t,4.44,4.78)-ramp(t,11.53,11.96);}
// A short dolly move. The sign face is a pinhole projection of a yawed plane.
// The mirrored view below ground is sampled through a rain-disturbed water surface.
void street(Pic &im,float t){
 float k=1+.058f*sinf(.33*t-.7), cx=360+37*sinf(.49f*t-.86),yaw=.27f*cosf(.42f*t-.1f)+.11f;
 float a=flip(t);
 C light=mix(teal,gold,a);
 for(int y=0;y<922;y++)for(int x=0;x<W;x++){
  float sx=460+(x-360)/(.74+.26*k)+(360-cx)*.46,sy=horizon+(y-horizon)/(.74+.26*k);
  im.at(x,y)=city.sample(sx,sy);
 }
 for(int i=0;i<3;i++){
  float u=fmod(t*.22f+.332f*i+.04f,1.f), x=-190+1090*(i==1?1-u:u), y=850+i*7;
  C c=i==1?red:C(255,226,177);
  im.rect(x-56,y-17,x+56,y+8,black);im.rect(x-30,y-30,x+36,y-6,black);
  im.rect(x-25,y-27,x+30,y-18,C(33,60,76));
  for(int s:{-1,1}){
   float xp=x+s*44; im.circle(xp,y,5,c*1.65);im.light(xp,y,54,42,c*.42);im.light(xp,y,21,15,c*.8);
   im.light(xp,y,106,2,c*.52);
  }
 }
 for(int i=0;i<3;i++){
  int x=67+i*289-(i==0?0:-32);
  im.rect(x-5,797,x+4,885,C(6,21,34));
  im.rect(x-5,811,x+4,819,gold,.77);im.rect(x-5,824,x+4,831,gold,.65);
 }
 im.rect(0,880,W,888,C(71,103,128),.7);
 im.rect(0,888,W,925,C(11,24,37));
 for(int i=0;i<13;i++)im.rect(i*69,880,i*69+3,888,black,.85);
 int sole=round(horizon+122*k);
 for(int x=cx-23;x<cx+24;x++){
  float dx=(x-cx)/22;C c=C(25,41,57)+C(105,121,134)*expf(-abs(dx+.6f)*6)+light*(.18*expf(-abs(dx-.35f)*3));
  im.rect(x,737,x+1,sole,c);
 }
 im.rect(cx-37,sole-14,cx+37,sole+1,black);im.rect(cx-37,sole-15,cx+37,sole-11,C(53,72,83));
 im.light(cx,625,395,420,light*.16);
 im.light(cx,760,263,96,light*.135);
 float co=cosf(yaw), si=sinf(yaw);
 for(int y=360;y<827;y++)for(int x=max(0,int(cx-217));x<min(W,int(cx+219));x++){
  float dx=(x-cx)/k;
  float u=dx/(co-dx*si/943.f),v=(y-horizon)*(1+si*u/943.f)/k+188;
  float q=hypotf(max(0.f,abs(u)-122),max(0.f,abs(v)-157.5f))-24.f;
  if(q>1){
   if(hypotf(max(0.f,abs(u-42*si)-122),max(0.f,abs(v-7)-157.5f))<24)
    im.at(x,y)=C(17,32,45)+steel*(.25f*expf(-abs(q-6)*.48f));
   continue;
  }
  float yy=v+182.5,xx=u+147;
  float m=ramp(a-.21f*(yy/365),0,.79);
  C col=mix(panels[0].sample(xx,yy),panels[1].sample(xx,yy),m);
  col+=steel*(.19f*expf(-abs(xx+.27f*yy-151-84*sinf(t*.68f))/24));
  if(yy>233&&yy<336&&abs(u)<124&&a>0&&a<1)col+=light*(1.4f*expf(-abs(yy-229-121*a)*.09f));
  im.dot(x,y,col,sat(.5f-q));
 }
 // Noisy specular streaks, dry aggregate, lane paint and circular wave fronts.
 int first=882; vector<float> waves(W*(H-first));
 for(int j=0;j<101;j++){
  float ft=t*(1.25+.74*rnd(j,4))+rnd(j,31),age=ft-int(ft);
  float x0=W*rnd(j,33+int(ft)), y0=first+397*rnd(j,17+int(ft));
  float rad=1+age*(8+(.24f*(y0-first)));
  for(int y=max(first,int(y0-rad*.23-2));y<min(H,int(y0+rad*.23+2));y++)
   for(int x=max(0,int(x0-rad-3));x<min(W,int(x0+rad+4));x++){
    float dx=x-x0,dy=(y-y0)*4.8f;
    float d=sqrtf(dx*dx+dy*dy)-rad;
    if(abs(d)<4)waves[(y-first)*W+x]+=d*(1-abs(d)*.25f)*(1-age)*12;
   }
 }
 for(int y=H-1;y>=first;y--){
  float d=float(y-horizon),f=(y-first)/398.f;
  for(int x=0;x<W;x++){
   float grain=rnd(x,y),rough=rnd(x/4,y),r=waves[(y-first)*W+x];
   float nw=4*sinf(y*.62f+t*3.7f+x*.05f)+5*sinf(.13f*y-.04f*x-t*2.5f);
   float fx=x+(grain-.5f)*(8+f*21)+nw*.29+r*.27;
   float fy=horizon-d+(rough-.5f)*(45+150*f)+nw*(1+1.45f*f)+r*3;
   C refl=im.sample(fx,fy)*.49f+im.sample(fx+3,fy+25+grain*95)*.32f+im.sample(fx-3,fy-27-rough*55)*.19f;
   float lane=abs(abs(x-347)/d-1.27f);
   float paint=sat((.069f-lane)*d)*ramp(d,102,107)*(rough*.35+.65);
   C asphalt=C(9,22,35)+steel*(.29f*paint+.036f*grain);
   C patch=light*(.21f*expf(-abs(x-cx)/112.f)*f);
   C road=asphalt+refl*((.4f+.39f*grain-.16f*f)*(1-.54f*paint))+patch;
   float shadow=expf(-abs(x-cx)/33.f-abs(y-sole)/14.f);
   if(y<sole&&abs(x-cx)<(y>sole-15?38:24))continue;
   im.at(x,y)=road*(1-.85f*shadow);
  }
 }
 for(int i=0;i<1450;i++){
  float depth=.15f+.85f*rnd(i,83),q=depth*depth;
  float yy=fmodf(rnd(i,1)*1420+t*(354+1020*q),1420)-54;
  float xx=fmodf(rnd(i,2)*1024-yy*.123f+94,1024);
  float h=5+22*q;
  float op=(.052f+.2f*rnd(i,15))*(.23f+q*.77f);
  if(abs(xx-cx)<170&&yy<808)op*=.45f;
  for(int j=0;j<h;j++){
   float x=xx-.123f*j,alpha=op*(.45+.55*j/h);
   im.dot(x,yy+j,steel,alpha*(1-(x-int(x))));im.dot(x+1,yy+j,steel,alpha*(x-int(x)));
  }
 }
}
void shade(Pic&im,float t){
 float end=ramp(t,10.04,10.62);
 for(int y=0;y<H;y++){
  float grad=.96f-.96f*ramp(y,240,496)+.73f*ramp(y,902,1090);
  for(int x=0;x<W;x++){
   float dx=(x-360)*.00255f;
   C c=mix(im.at(x,y),C(4,15,29),grad);
   im.at(x,y)=mix(c*(1-.19f*dx*dx),C(3,17,30),end*.958f);
  }
 }
}
template<class Surface>
void captions(Surface &im,float t){
 for(int j=0;j<3;j++){
  int x=51+10*j;int w[]={10,25,17};
  im.wire(x,99-w[j]*.5,x,99+w[j]*.5,5,teal);
 }
 im.text("brand",88,99,white,1,0);
 im.text("label",672,99,steel,1,1);
 auto line=[&](string name,float y,C c,float start,float stop,float lag=0.f){
  float alpha=(start==0?1:ramp(t,start+lag,start+lag+.31f))*(1-ramp(t,stop-.24f,stop));
  if(alpha>0)im.text(name,360,y+(start==0?0:1-ramp(t,start+lag,start+lag+.39f))*31-14*ramp(t,stop-.24f,stop),c,alpha);
 };
 line("headline",197,white,0,3.47);
 line("cap",275,steel,0,3.47);line("caps",338,teal,0,3.47);
 line("condition",1034,white,0,3.47);
 line("fixed",205,white,3.37,6.96);line("gross",313,white,3.37,6.96,.13f);
 line("change",1034,gold,4.41,6.96);
 line("net",205,white,6.86,10.32);line("takehome",313,gold,6.86,10.32,.12f);
 line("out",1034,white,6.98,10.32,.11f);
 line("summary",239,white,10.22,18);line("detail",336,steel,10.29,18);
 if(t>10.28){
  C colors[]={teal,gold,steel,teal};
  for(int j=0;j<4;j++){
   float u=ramp(t,10.44f+j*.42f,10.85f+j*.42f);
   if(u<=0)continue;
   int y=468+j*119+int((1-u)*19);
   im.rect(52,y-59,668,y-57,steel,.23*u);
   im.circle(64,y,8,colors[j],u);im.text("d"+to_string(j),94,y,steel,u,0);
   im.text("f"+to_string(j),329,y,white,u);
   im.text("s"+to_string(j),666,y,colors[j],u,1);
  }
  line("tagline",990,teal,12.13,18);
  line("name",1080,white,12.42,18);
 }
 im.rect(53,1165,667,1168,steel,.22);
 im.rect(53,1165,53+int(614*t/15.95),1168,teal);
}
void frame(int i,vector<uint8_t>&rgb){
 Pic im;float t=i/float(fps);
 street(im,t);shade(im,t);captions(im,t);
 rgb.resize(W*H*3);
 for(int j=0;j<W*H;j++){
  C c=im.px[j];float grain=(rnd(j,i)-.5f)*3;
  int o=j*3;for(float q:{c.r,c.g,c.b})rgb[o++]=uint8_t(clamp(q+grain+.5f,0.f,255.f));
 }
}
bool inspectFrames(bool print){
 if(!font.count("fee0")||!font.count("fee1"))return false;
 for(int i=0;i<frames;i++){
  float t=i/float(fps);
  GlyphPlan p;
  captions(p,t);
  // Reflections and the translucent end card still sample the street.
  for(int j=0;j<townCount;j++)p.keys.push_back(town(j));
  // mix(a,b,1) evaluates a + (b-a), so rounding can retain a contribution
  // from the first panel. The second panel contributes only during the flip.
  panelText(p,0);
  if(flip(t)>0)panelText(p,1);
  for(const auto &key:p.keys)if(!font.count(key))return false;
  if(print){
   printf("%d",i);
   for(const auto &key:p.keys)printf(" %s",key.c_str());
   putchar('\n');
  }
 }
 return !print||(fflush(stdout)==0&&!ferror(stdout));
}

int render(const vector<int>& indices){
 init();
 const int n=indices.size();
 for(int i=0;i<n;i+=batchSize){
  int count=min(batchSize,n-i);
  vector<uint8_t> batch[batchSize];
  #pragma omp parallel for schedule(dynamic) num_threads(min(count,omp_get_max_threads()))
  for(int j=0;j<count;j++)frame(indices[i+j],batch[j]);
  for(int j=0;j<count;j++){
   const auto &buf=batch[j];
   if(fwrite(buf.data(),1,buf.size(),stdout)!=buf.size())return 1;
  }
 }
 return fflush(stdout)!=0||ferror(stdout);
}

int usage(){
 fprintf(stderr,"Usage: night --plan | --full | --render FRAME... (strictly increasing, 0..%d)\n",frames-1);
 return 2;
}

int main(int argc,char **argv){
 if(argc<2)return usage();
 const string mode=argv[1];
 vector<int> indices;
 if(mode=="--render"&&argc>=3){
  for(int j=2;j<argc;j++){
   const char *end=argv[j]+strlen(argv[j]);
   unsigned i;
   auto parsed=from_chars(argv[j],end,i);
   if(parsed.ec!=errc()||parsed.ptr!=end||i>=frames)return usage();
   if(!indices.empty()&&int(i)<=indices.back())return usage();
   indices.push_back(i);
  }
 }else if(mode=="--full"&&argc==2){
  for(int i=0;i<frames;i++)indices.push_back(i);
 }else if(mode!="--plan"||argc!=2){
  return usage();
 }
 if(!fonts()||!inspectFrames(mode=="--plan")){
  fprintf(stderr,"Invalid glyphs.bin or failed to write frame plan\n");
  return 1;
 }
 if(mode=="--plan")return 0;
 return render(indices);
}
