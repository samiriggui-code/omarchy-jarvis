"use client";

/**
 * L'orbe JARVIS en shader — portage WebGL exact de omarchy/plugin/shaders/orb.frag
 * (lui-même portage GPU de JarvisOrb.jsx) : la même orbe que l'orbe flottante
 * d'Omarchy, dense et opaque, une seule passe de fragment (léger).
 * Ne pas modifier ici : régénérer depuis orb.frag.
 */
import { useEffect, useRef, useState } from "react";

const VERT = `attribute vec2 pos; varying vec2 vUv;
void main(){ vUv = pos * 0.5 + 0.5; gl_Position = vec4(pos, 0.0, 1.0); }`;

const FRAG = `precision highp float;
varying vec2 vUv;
uniform float time;     // secondes
uniform float energy;   // 0..1
uniform float mode;     // 0 repos · 1 écoute · 2 réflexion · 3 parole
uniform float detail;   // densité de la trame
// Simplex noise 3D — Ashima Arts / Stefan Gustavson (MIT), comme l'original.
vec3 mod289(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 mod289(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 permute(vec4 x){return mod289(((x*34.0)+1.0)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1.0/6.0,1.0/3.0);const vec4 D=vec4(0.0,0.5,1.0,2.0);
  vec3 i=floor(v+dot(v,C.yyy));vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz);vec3 l=1.0-g;
  vec3 i1=min(g.xyz,l.zxy);vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx;vec3 x2=x0-i2+C.yyy;vec3 x3=x0-D.yyy;
  i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.0,i1.z,i2.z,1.0))+i.y+vec4(0.0,i1.y,i2.y,1.0))+i.x+vec4(0.0,i1.x,i2.x,1.0));
  float n_=0.142857142857;vec3 ns=n_*D.wyz-D.xzx;
  vec4 j=p-49.0*floor(p*ns.z*ns.z);
  vec4 x_=floor(j*ns.z);vec4 y_=floor(j-7.0*x_);
  vec4 x=x_*ns.x+ns.yyyy;vec4 y=y_*ns.x+ns.yyyy;
  vec4 h=1.0-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy);vec4 b1=vec4(x.zw,y.zw);
  vec4 s0=floor(b0)*2.0+1.0;vec4 s1=floor(b1)*2.0+1.0;
  vec4 sh=-step(h,vec4(0.0));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x);vec3 p1=vec3(a0.zw,h.y);vec3 p2=vec3(a1.xy,h.z);vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
  p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
  vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0);m=m*m;
  return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}

vec3 stopMix(float d){
  vec3 c0=vec3(0.35,0.92,1.00);
  vec3 c1=vec3(0.22,0.38,0.95);
  vec3 c2=vec3(0.48,0.18,0.92);
  vec3 c3=vec3(0.72,0.12,0.62);
  vec3 c4=vec3(0.95,0.14,0.42);
  vec3 c5=vec3(1.00,0.28,0.22);
  vec3 c6=vec3(1.00,0.58,0.12);
  float s=clamp(d,0.0,1.0)*6.0;
  if(s<1.0)return mix(c0,c1,s);
  if(s<2.0)return mix(c1,c2,s-1.0);
  if(s<3.0)return mix(c2,c3,s-2.0);
  if(s<4.0)return mix(c3,c4,s-3.0);
  if(s<5.0)return mix(c4,c5,s-4.0);
  return mix(c5,c6,s-5.0);
}

float hash12(vec2 p){
  vec3 p3=fract(vec3(p.xyx)*0.1031);
  p3+=dot(p3,p3.yzx+33.33);
  return fract((p3.x+p3.y)*p3.z);
}

mat3 rotY(float a){float c=cos(a),s=sin(a);return mat3(c,0.0,-s, 0.0,1.0,0.0, s,0.0,c);}
mat3 rotX(float a){float c=cos(a),s=sin(a);return mat3(1.0,0.0,0.0, 0.0,c,s, 0.0,-s,c);}

void main(){
  vec2 p=vUv*2.0-1.0;
  // (pas d'inversion en Y : en WebGL vUv.y monte déjà, contrairement à Qt)

  bool listening=mode>0.5&&mode<1.5;
  bool thinking=mode>1.5&&mode<2.5;
  float e=clamp(energy,0.0,1.0);
  float speed=thinking?1.6:(listening?0.9:0.45);
  float t=time*speed;

  // Rayon : respiration lente au repos, poussée par la voix.
  float breathe=0.012*sin(time*1.3);
  float R=0.60+breathe+e*0.06;
  float r=length(p);

  vec3 col=vec3(0.0);
  float alpha=0.0;

  // ── Corps sphérique ────────────────────────────────────────────────
  if(r<R){
    vec2 q=p/R;
    float z=sqrt(max(0.0,1.0-dot(q,q)));
    vec3 n=rotX(0.32)*rotY(t*0.35)*vec3(q,z);

    float n1=snoise(n*2.1+vec3(t*0.6));
    float n2=snoise(n*4.6-vec3(t*0.42))*0.55;
    float n3=snoise(n*9.0+vec3(t*0.84))*0.30;
    float nz=n1+n2*(0.6+e*0.8)+n3*(0.4+e*1.6);
    float crease=smoothstep(-1.0,0.55,nz);

    // Trame de particules : grille lat/lon tournante, un point par cellule.
    float lat=asin(clamp(n.y,-1.0,1.0));
    float lon=atan(n.z,n.x);
    float rows=mix(28.0,90.0,detail);
    vec2 cell=vec2(lon*rows/3.14159*max(0.25,cos(lat)), lat*rows/3.14159);
    vec2 id=floor(cell);
    vec2 f=fract(cell)-0.5;
    float rnd=hash12(id);
    f+=(vec2(hash12(id+7.1),hash12(id+3.7))-0.5)*0.5;
    float dotSz=mix(0.30,0.46,crease)*(0.75+rnd*0.5);
    float dots=1.0-smoothstep(dotSz*0.45,dotSz,length(f));

    float edge=pow(1.0-z,2.05);
    float e2=smoothstep(0.08,0.68,edge);
    float dTop=clamp(0.5-q.y*0.42*R/0.6,0.0,1.0);
    vec3 grad=stopMix(dTop+(rnd-0.5)*0.05);

    vec3 bodyCol=grad*mix(0.78,1.05,crease);
    vec3 rimCol=grad*(1.18+nz*0.18);
    col=mix(bodyCol,rimCol,e2*0.9);

    float lum=mix(0.78+0.42*crease, 1.22+nz*0.25+e*0.3, e2);
    lum*=0.85+e*0.35;
    if(listening) col=mix(col,vec3(0.45,0.9,1.0),0.18);
    if(thinking) col=mix(col,vec3(0.6,0.35,1.0),0.12+0.08*sin(time*4.0));

    // Fond rempli (nuage dense) + points nets par-dessus.
    float fill=0.42+crease*0.22;
    float a=mix(fill,1.0,dots*mix(0.55,0.9,detail));
    a*=mix(1.0,0.85,e2);
    if(rnd>0.995&&dots>0.5){col=mix(col,vec3(0.95,0.97,1.0),0.5);lum=1.4;}
    col*=lum;
    alpha=clamp(a,0.0,1.0)*smoothstep(R,R-0.012,r);
  }

  // ── Halo + éjections solaires au limbe ─────────────────────────────
  float out_=r-R;
  if(out_>-0.02){
    float ang=atan(p.y,p.x);
    float dTop=clamp(0.5-p.y*0.42,0.0,1.0);
    vec3 g=stopMix(dTop);
    float glow=exp(-max(out_,0.0)*(9.0-e*4.0))*(0.35+e*0.5);
    float rays=snoise(vec3(cos(ang)*2.6,sin(ang)*2.6,t*0.9));
    float reach=0.04+max(rays,0.0)*(0.05+e*0.22);
    float spray=smoothstep(reach,0.0,out_)*smoothstep(-0.02,0.01,out_);
    vec2 sc=vec2(ang*38.0,out_*60.0-t*6.0);
    float sp=hash12(floor(sc));
    float sparks=step(0.86-e*0.1,sp)*spray;
    float ha=max(glow*0.55,sparks*0.8);
    col=mix(col,g*1.25,(1.0-alpha)*clamp(ha*2.0,0.0,1.0));
    alpha=max(alpha,ha);
  }

    gl_FragColor=vec4(col*alpha,alpha);
}
`;

export type OrbMode = "idle" | "listening" | "thinking" | "speaking";
const MODE: Record<OrbMode, number> = { idle: 0, listening: 1, thinking: 2, speaking: 3 };

export default function ShaderOrb({ state, energy }: { state: OrbMode; energy: () => number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const stateRef = useRef(state);
  stateRef.current = state;
  const energyRef = useRef(energy);
  energyRef.current = energy;
  // Contexte WebGL perdu (processus GPU tué ou relancé par Chromium) : le canvas resterait blanc.
  // On le remplace 500 ms plus tard par un canvas neuf (clé changée), avec un contexte neuf.
  const [generation, setGeneration] = useState(0);

  useEffect(() => {
    const cv = ref.current!;
    let raf = 0, rebuild = 0;
    const onContextLost = (event: Event) => {
      event.preventDefault();
      cancelAnimationFrame(raf);
      clearTimeout(rebuild);
      rebuild = window.setTimeout(() => setGeneration((g) => g + 1), 500);
    };
    cv.addEventListener("webglcontextlost", onContextLost);
    const fin = () => {
      clearTimeout(rebuild);
      cv.removeEventListener("webglcontextlost", onContextLost);
      cancelAnimationFrame(raf);
    };
    const gl = cv.getContext("webgl", { premultipliedAlpha: true, alpha: true, antialias: true });
    if (!gl) return fin;
    const sh = (type: number, code: string) => {
      const s = gl.createShader(type)!; gl.shaderSource(s, code); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) console.warn("[orb]", gl.getShaderInfoLog(s));
      return s;
    };
    const prog = gl.createProgram()!;
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, VERT));
    gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(prog); gl.useProgram(prog);
    const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, "pos");
    gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const u = (n: string) => gl.getUniformLocation(prog, n);
    const uTime = u("time"), uEnergy = u("energy"), uMode = u("mode"), uDetail = u("detail");
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    let smooth = 0;
    const t0 = performance.now();
    const frame = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = Math.round(cv.clientWidth * dpr), h = Math.round(cv.clientHeight * dpr);
      if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; gl.viewport(0, 0, w, h); }
      const target = Math.max(0, Math.min(1, energyRef.current()));
      smooth += (target - smooth) * (target > smooth ? 0.45 : 0.08);   // attaque rapide, retombée lente
      gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform1f(uTime, (performance.now() - t0) / 1000);
      gl.uniform1f(uEnergy, smooth);
      gl.uniform1f(uMode, MODE[stateRef.current]);
      gl.uniform1f(uDetail, 1.0);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return fin;
  }, [generation]);

  return <canvas key={generation} ref={ref} style={{ width: "100%", height: "100%", display: "block" }} />;
}
