"""Bounded, deterministic original nonhuman art and compositing utilities.

Scenes use numerical geometry, material texture and analytic lighting at the
requested raster dimensions. They are illustrative art, not photorealistic
photographs or a learned model. No network access, no humans or identity
generation, no arbitrary code evaluation, and no reference asset reuse.
"""
from __future__ import annotations

import math
import re

import numpy as np
from PIL import Image, ImageChops, ImageEnhance, ImageFilter

_HEX = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?")
SCENES = ("cavern", "prism", "hourglass")
MAX_PIXELS = 12_000_000


def numeric(value, low, high, name):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return float(value)


def rgba(value):
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise ValueError("Expected #RRGGBB or #RRGGBBAA color")
    result = tuple(bytes.fromhex(value[1:]))
    return result if len(result) == 4 else (*result, 255)


def _seed(value):
    if type(value) is not int or not 0 <= value <= 2**31-1:
        raise ValueError("Scene/effect seed must be a nonnegative 31-bit integer")
    return value


def _dimensions(size):
    if (not isinstance(size, tuple) or len(size) != 2
            or any(type(v) is not int or v <= 0 for v in size)
            or size[0]*size[1] > MAX_PIXELS):
        raise ValueError("Unsupported effect/scene dimensions")
    return size


def _pair(value, name, lo=0, hi=1):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{name} must contain two numbers")
    return [numeric(v, lo, hi, name) for v in value]


def normal_grade(spec):
    """Normalize explicit conventional tonal grading; no spatial retouching."""
    if spec is None:
        return {}
    if not isinstance(spec, dict):
        raise ValueError("image grade must be an object")
    bounds = {"exposure":(-1.5,1.5,0), "contrast":(.65,1.45,1),
              "saturation":(0,1.6,1), "warmth":(-1,1,0), "detail":(0,.8,0)}
    if set(spec)-set(bounds):
        raise ValueError("Unknown image grade field")
    return {name: numeric(spec.get(name,default),lo,hi,name)
            for name,(lo,hi,default) in bounds.items()}


def grade_image(image, spec):
    """Grade RGB conventionally while preserving every alpha sample exactly.

    This deliberately does not reconstruct pixels or alter face geometry.
    Detail is modest sharpening of existing pixels, not invented resolution.
    """
    grade=normal_grade(spec)
    if not grade:
        return image.copy()
    im=image.convert("RGBA")
    alpha=im.getchannel("A")
    rgb=im.convert("RGB")
    if grade["exposure"]:
        rgb=ImageEnhance.Brightness(rgb).enhance(2**grade["exposure"])
    if grade["contrast"]!=1:
        rgb=ImageEnhance.Contrast(rgb).enhance(grade["contrast"])
    if grade["saturation"]!=1:
        rgb=ImageEnhance.Color(rgb).enhance(grade["saturation"])
    if grade["warmth"]:
        red,green,blue=rgb.split()
        delta=grade["warmth"]
        red=red.point(lambda p:max(0,min(255,round(p*(1+.12*delta)))))
        blue=blue.point(lambda p:max(0,min(255,round(p*(1-.14*delta)))))
        rgb=Image.merge("RGB",(red,green,blue))
    if grade["detail"]:
        rgb=rgb.filter(ImageFilter.UnsharpMask(radius=1.4,percent=round(95*grade["detail"]),threshold=4))
    rgb.putalpha(alpha)
    return rgb


def normal_shape_effect(spec, kind):
    if spec is None:
        return None
    if not isinstance(spec,dict) or set(spec)-{"color","opacity","blur","spread","offset"}:
        raise ValueError(f"Invalid image {kind} effect")
    defaults={"rim":("#F4BF70",.60,.015,.012,[0,0]),
              "shadow":("#090611",.45,.028,0,[.012,.022])}
    if kind not in defaults:
        raise ValueError("Unknown shape effect")
    color,opacity,blur,spread,offset=defaults[kind]
    chosen=spec.get("color",color)
    rgba(chosen)
    return {"color":chosen,"opacity":numeric(spec.get("opacity",opacity),0,1,f"{kind} opacity"),
            "blur":numeric(spec.get("blur",blur),0,.10,f"{kind} blur"),
            "spread":numeric(spec.get("spread",spread),0,.04,f"{kind} spread"),
            "offset":_pair(spec.get("offset",offset),f"{kind} offset",-.15,.15)}


def composite_shape_effect(base, patch, xy, spec, kind):
    """Composite a silhouette-derived effect behind an asset without changing it."""
    effect=normal_shape_effect(spec,kind)
    if effect is None or not effect["opacity"]:
        return
    w,h=base.size
    mask=Image.new("L",(w,h))
    ax=patch.getchannel("A")
    # A rim around opaque rectangles is deceptive; use a genuinely masked cutout.
    if kind=="rim" and ax.getextrema()==(255,255):
        raise ValueError("Rim light requires an image with actual transparency or contained silhouette")
    x,y=xy
    dx,dy=effect["offset"]
    mask.paste(ax,(x+round(dx*w),y+round(dy*h)))
    silhouette=Image.new("L",(w,h))
    silhouette.paste(ax,(x,y))
    spread=round(effect["spread"]*h)
    if spread:
        # MaxFilter with huge kernels is very slow. A downsampled mask gives
        # comparable broad falloff; source pixels remain native and unchanged.
        small=mask.resize((max(1,w//4),max(1,h//4)),Image.Resampling.BILINEAR)
        small=small.filter(ImageFilter.MaxFilter(2*max(1,round(spread/4))+1))
        mask=small.resize((w,h),Image.Resampling.BILINEAR)
    blur=effect["blur"]*h
    if blur:
        mask=mask.filter(ImageFilter.GaussianBlur(blur))
    if kind=="rim":
        mask=ImageChops.subtract(mask,silhouette)
    c=rgba(effect["color"])
    alpha_factor=effect["opacity"]*(c[3]/255)
    mask=mask.point(lambda v:round(v*alpha_factor))
    halo=Image.new("RGBA",(w,h),(*c[:3],0)); halo.putalpha(mask)
    base.alpha_composite(halo)


def normal_scene(spec):
    if not isinstance(spec,dict) or set(spec)-{"preset","seed","palette","focal","detail"}:
        raise ValueError("Scene settings require preset, seed, palette, focal and/or detail")
    preset=spec.get("preset")
    if preset not in SCENES:
        raise ValueError("Unsupported original nonhuman scene; choose cavern, prism or hourglass")
    palette=spec.get("palette",{})
    if not isinstance(palette,dict) or set(palette)-{"shadow","light","accent"}:
        raise ValueError("Scene palette accepts shadow, light, accent only")
    defaults={"cavern":("#101B2F","#F8D691","#2D8594"),
              "prism":("#101525","#F7E8B4","#4187BC"),
              "hourglass":("#171A24","#F5C383","#467D88")}
    opts={k:palette.get(k,v) for k,v in zip(("shadow","light","accent"),defaults[preset])}
    for value in opts.values():
        rgba(value)
    return {"preset":preset,"seed":_seed(spec.get("seed",73)),"palette":opts,
            "focal":_pair(spec.get("focal",[.60,.48]),"scene focal",.10,.90),
            "detail":numeric(spec.get("detail",.75),0,1,"scene detail")}


def _texture(size, rng):
    """Multiscale material noise; low-frequency fields only are interpolated."""
    w,h=size
    result=np.zeros((h,w),np.float32)
    for density,weight in ((7,.30),(24,.26),(90,.21),(240,.16)):
        nh=max(2,round(density*h/w))
        source=Image.fromarray(rng.integers(0,256,(nh,density),dtype=np.uint8),"L")
        field=np.asarray(source.resize(size,Image.Resampling.BICUBIC),np.float32)/255-.5
        result+=field*weight
    return result


def _mix_channels(a,b,t):
    return a*(1-t[...,None])+b*t[...,None]


def _cavern(x,y,texture,palette,focal,detail,phase,grain):
    shadow,light,accent=palette
    cx,cy=focal
    dx=(x-cx)/.29;dy=(y-cy)/.45
    r=np.sqrt(dx**2+dy**2)
    angle=np.arctan2(dy,dx)
    # Irregular eroded wall boundary and fine strata.
    wall=1+.06*np.sin(angle*5+phase)+.025*np.sin(angle*13+phase*.6)+.016*np.sin(angle*29)
    sdf=r-wall+texture*.18
    aperture=np.clip(.5-sdf*85,0,1)
    rim=np.exp(-np.maximum(sdf,0)*13)
    fine_rim=np.exp(-(sdf/.022)**2)
    glow=np.exp(-(((x-cx)/.32)**2+((y-cy)/.45)**2)*2)
    sun=np.exp(-(((x-cx+.04)/.16)**2+((y-cy+.12)/.20)**2)*2)
    air=np.clip(.45*sun+.47*np.exp(-((y-(cy+.14))/.23)**2)+.15,0,1)
    outside=_mix_channels(light*.66,light,air)
    # Several receding ridge lines create depth through atmospheric perspective.
    for depth in range(3):
        ridge=cy+.13+depth*.075+.031*np.sin(x*(20+depth*8)+phase+depth)
        ridge+=.013*np.sin(x*(61+depth*13)+phase*.4)+.008*np.sin(x*(143+depth*4))
        mask=np.clip((y-ridge)*95,0,1)
        distant=shadow*(.8+.15*depth)+accent*(.12+.10*depth)+light*(.20-.055*depth)
        outside=_mix_channels(outside,distant,mask*(.60+.13*depth))
    strata=.65+.20*np.sin(r*31+angle*3+texture*25)+.13*np.sin(r*72-angle*7+texture*16)
    wall_color=shadow[None,None,:]+rim[...,None]*light*.30*strata[...,None]+fine_rim[...,None]*light*.11
    wall_color+=(texture[...,None]+.18)*accent[None,None,:]*.38
    wall_color*=np.clip(1+texture*.88*detail+np.sin(r*96+angle*5)*.045*detail,.45,1.45)[...,None]
    image=_mix_channels(wall_color,outside,aperture)
    floor_start=min(.82,cy+.30)
    floor=np.clip((y-floor_start)/.12,0,1)
    width=.13+.36*np.maximum(y-floor_start,0)
    beam=np.exp(-((x-cx)/width)**6)
    stone_floor=shadow[None,None,:]+beam[...,None]*light*.34+(texture[...,None]+grain[...,None]*.08)*accent*.43
    line=np.exp(-np.abs(np.sin(np.arctan2(x-cx,y-floor_start+.03)*11))*16)*beam
    stone_floor+=line[...,None]*light*.065
    image=_mix_channels(image,stone_floor,floor)
    # Beams originate in the portal but remain understated outside it.
    ray=np.maximum(0,np.cos(angle*7+r*.6+phase))**20*np.exp(-r*.85)
    image+=ray[...,None]*light*.13+glow[...,None]*accent*.035
    return image


def _prism(x,y,texture,palette,focal,detail,phase,grain):
    shadow,light,accent=palette
    cx,cy=focal
    dx=(x-cx)/.25;dy=(y-cy)/.35
    dist=np.sqrt(dx**2+dy**2)
    angle=np.arctan2(dy,dx)
    glow=np.exp(-dist**2*.8)
    env=shadow[None,None,:]+glow[...,None]*accent*.31+(texture[...,None]+.05)*accent*.18
    floor=np.clip((y-(cy+.23))/.16,0,1)
    reflection=np.exp(-((x-cx)/.22)**2)*np.exp(-np.maximum(y-cy-.24,0)*7)*floor
    env+=reflection[...,None]*light*.14
    # Convex, faceted nonhuman glass crystal, distinct polygon faces.
    diamond=np.abs(dx)+np.abs(dy)*.76
    body=np.clip((.91-diamond)*90,0,1)
    ridge=np.exp(-((diamond-.90)/.018)**2)
    center_split=dx+dy*.20
    hue=np.where((center_split>0)[...,None],light,accent)
    facets=np.clip(.38+.40*(1-np.abs(dx))+.16*np.sin(angle*5+phase)+texture*.4*detail,.12,1.2)
    internal=np.exp(-((dx+dy*.4+.08)/.10)**2)*body
    shine=np.exp(-((center_split-.02)/.022)**2)*body
    surface=hue*facets[...,None]+internal[...,None]*light*.28+shine[...,None]*light*.52
    image=_mix_channels(env,surface,body*.98)
    # Directional incoming and outgoing shafts, fading physically with distance.
    ray_a=np.exp(-((dy-.34*dx+.04)/.055)**2)*np.clip((-dx-.28)*2,0,1)*np.exp(-np.maximum(-dx-.3,0)*.48)
    ray_b=np.exp(-((dy+.48*dx-.03)/.046)**2)*np.clip((dx-.26)*2,0,1)*np.exp(-np.maximum(dx-.3,0)*.33)
    ray_c=np.exp(-((dy+.18*dx-.15)/.115)**2)*np.clip((dx-.28)*2,0,1)*.46
    image+=ridge[...,None]*light*.80+ray_a[...,None]*accent*.60+ray_b[...,None]*light*.75+ray_c[...,None]*accent*.35
    return image


def _hourglass(x,y,texture,palette,focal,detail,phase,grain):
    shadow,light,accent=palette
    cx,cy=focal
    dx=(x-cx)/.25;dy=(y-cy)/.37
    glow=np.exp(-(dx**2+dy**2)*.64)
    env=shadow[None,None,:]+glow[...,None]*accent*.30+(texture[...,None]+.12)*accent*.10
    floor=np.exp(-((dy-.98)/.24)**2)*np.exp(-dx**2*1.5)
    env+=floor[...,None]*light*.09
    # Hourglass: two physical glass chambers, narrow neck and metallic caps.
    abs_y=np.abs(dy)
    width=.13+.57*np.sin(np.clip(abs_y,0,.86)/.86*math.pi/2)**1.22
    inside=np.clip((width-np.abs(dx))*100,0,1)*np.clip((.85-abs_y)*100,0,1)
    glass_edge=np.exp(-((np.abs(dx)-width)/.024)**2)*np.clip((.86-abs_y)*90,0,1)
    internal_shine=np.exp(-((dx+width*.55)/.032)**2)*inside
    glass=(accent[None,None,:]*.11+light[None,None,:]*.075+texture[...,None]*accent*.05)
    # Upper chamber sand tapers toward center; lower chamber piles beneath neck.
    upper=np.clip((-.04-dy)*110,0,1)*np.clip((dy+.61-.30*np.abs(dx))*110,0,1)*inside
    lower=np.clip((dy-(.66-.48*(1-np.abs(dx)/.68)))*95,0,1)*inside
    sand=np.maximum(upper,lower)
    grains=np.clip(.72+texture*detail*.55+grain*.20,0,1.15)
    sand_color=light[None,None,:]*grains[...,None]+accent[None,None,:]*.06
    image=_mix_channels(env,env+glass,inside*.87)
    image=_mix_channels(image,sand_color,sand*.94)
    stream=np.exp(-(dx/.014)**2)*((dy>-.04)&(dy<.48))
    image+=glass_edge[...,None]*light*.61+internal_shine[...,None]*light*.24+stream[...,None]*light*.72
    # Elliptical metal rims at top and bottom create perspective volume.
    top=((dx/.79)**2+((dy+.88)/.11)**2)
    bottom=((dx/.79)**2+((dy-.88)/.11)**2)
    caps=np.maximum(np.clip((1-top)*60,0,1),np.clip((1-bottom)*60,0,1))
    cap_rim=np.maximum(np.exp(-((top-1)/.10)**2),np.exp(-((bottom-1)/.10)**2))
    cap_shade=np.clip(.40+.42*(1-np.abs(dx))+.15*np.sin(dx*35+texture*5)*detail,.25,1)
    cap_color=shadow[None,None,:]*.30+light[None,None,:]*cap_shade[...,None]*.8
    image=_mix_channels(image,cap_color,caps)
    image+=cap_rim[...,None]*light*.34
    return image


def render_scene(size,spec):
    """Render a validated original still scene using native geometry.

    Row blocks bound RAM on high-resolution output. No finished image is
    upscaled, and the scene is explicitly illustrative/nonhuman.
    """
    w,h=_dimensions(size)
    settings=normal_scene(spec)
    rng=np.random.default_rng(settings["seed"])
    palette=[np.array(rgba(settings["palette"][k])[:3],np.float32) for k in ("shadow","light","accent")]
    phase=float(rng.uniform(-math.pi,math.pi))
    texture=_texture(size,rng)
    result=np.empty((h,w,3),np.uint8)
    xx=np.linspace(0,1,w,dtype=np.float32)[None,:]
    func={"cavern":_cavern,"prism":_prism,"hourglass":_hourglass}[settings["preset"]]
    for y0 in range(0,h,160):
        y1=min(h,y0+160)
        yy=(np.arange(y0,y1,dtype=np.float32)/max(1,h-1))[:,None]
        grain=rng.normal(0,.035,(y1-y0,w)).astype(np.float32)
        pixels=func(xx,yy,texture[y0:y1],palette,settings["focal"],settings["detail"],phase,grain)
        # Fine grain is natively sampled; not a synthetic-detail upscaler.
        vignette=np.clip(1-.8*((xx-.5)**2+(yy-.5)**2),.45,1)
        pixels=pixels*vignette[...,None]+grain[...,None]*(10+settings["detail"]*28)
        result[y0:y1]=np.uint8(np.clip(pixels,0,255))
    return Image.fromarray(result,"RGB").convert("RGBA"),settings


def light_ray(size, spec):
    """A feathered directional light wedge; explicit position and angle."""
    w,h=_dimensions(size)
    if not isinstance(spec,dict) or set(spec)-{"color","angle","spread","strength","source"}:
        raise ValueError("Invalid light-ray settings")
    c=rgba(spec.get("color","#F8D399"))
    angle=math.radians(numeric(spec.get("angle",25),-180,180,"light-ray angle"))
    spread=numeric(spec.get("spread",.24),.015,1,"light-ray spread")
    strength=numeric(spec.get("strength",.55),0,1,"light-ray strength")
    sx,sy=_pair(spec.get("source",[.15,.15]),"light-ray source")
    # A ray is smooth optical geometry, so no invented high-frequency texture.
    nw,nh=min(w,640),min(h,640)
    yy,xx=np.mgrid[0:nh,0:nw]
    x=xx/max(1,nw-1)-sx; y=yy/max(1,nh-1)-sy
    along=x*math.cos(angle)+y*math.sin(angle)
    cross=-x*math.sin(angle)+y*math.cos(angle)
    beam=np.exp(-((cross/(.018+np.maximum(along,0)*spread))**2))*np.exp(-np.maximum(along,0)*1.6)
    beam*=np.clip(along/.06,0,1)
    alpha=np.uint8(np.clip(beam*strength*c[3],0,255))
    patch=Image.new("RGBA",(nw,nh),(*c[:3],255));patch.putalpha(Image.fromarray(alpha,"L"))
    return patch.resize(size,Image.Resampling.BICUBIC)


def grain_layer(size,spec):
    """Original subtle film/paper grain, alpha overlay; no input art."""
    w,h=_dimensions(size)
    if not isinstance(spec,dict) or set(spec)-{"seed","strength"}:
        raise ValueError("Invalid grain settings")
    strength=numeric(spec.get("strength",.12),0,.40,"grain strength")
    rng=np.random.default_rng(_seed(spec.get("seed",73)))
    data=np.empty((h,w,4),np.uint8)
    for y0 in range(0,h,240):
        y1=min(h,y0+240)
        n=np.clip(rng.normal(0,.32,(y1-y0,w)),-1,1)
        data[y0:y1,:,:3]=np.where(n[...,None]>=0,255,0)
        data[y0:y1,:,3]=np.uint8(np.clip(np.abs(n)*strength*255,0,255))
    return Image.fromarray(data,"RGBA")
