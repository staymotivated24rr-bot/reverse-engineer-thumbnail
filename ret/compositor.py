"""Editable, local layer recipes for bespoke thumbnail compositions.

This intentionally executes no expressions, plugins, network requests, or scripts.
A visual agent designs the layer stack; this module renders that stack faithfully.
"""
from __future__ import annotations
import hashlib
import io
import json
import math
import os
import re
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageFilter, ImageOps
from .text_rules import validate_english_caption
from .cinematic import (grade_image, normal_grade, normal_shape_effect, composite_shape_effect,
                        render_scene, light_ray, grain_layer)
from .evidence import _validate_local_path_syntax, _assert_local_drive
import numpy as np

MAX_ASSET_BYTES = 30 * 1024 * 1024
MAX_ASSET_PIXELS = 40_000_000
RESAMPLE = Image.Resampling.LANCZOS
COLOR = re.compile(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?")


def color(value):
    if not isinstance(value, str) or not COLOR.fullmatch(value):
        raise ValueError("Expected #RRGGBB or #RRGGBBAA color")
    data = tuple(bytes.fromhex(value[1:]))
    return data if len(data) == 4 else (*data, 255)


def number(value, low, high, label):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}")
    return float(value)


def rect(l, wh):
    b = l.get("bbox", [0, 0, 1, 1])
    if not isinstance(b, list) or len(b) != 4:
        raise ValueError("bbox must be [x,y,width,height]")
    x, y, w, h = (number(v, 0, 1, "bbox") for v in b)
    if not w or not h or x+w > 1.000001 or y+h > 1.000001:
        raise ValueError("bbox is empty or outside the canvas")
    W,H=wh
    box = (round(x*W),round(y*H),round((x+w)*W),round((y+h)*H))
    if box[0] >= box[2] or box[1] >= box[3]:
        raise ValueError("bbox rounds to zero area")
    return box


def file_under(root, value):
    if not isinstance(value,str) or not value or value.startswith(("//","\\\\","http:","https:")):
        raise ValueError("Asset path must be local and relative to the recipe asset root")
    path = Path(value)
    if path.is_absolute() or path.drive or ".." in path.parts or any(":" in part for part in path.parts):
        raise ValueError("Absolute and traversing asset paths are not allowed")
    candidate=root/path
    _assert_local_drive(candidate)
    if os.name=="nt" and any(x.is_symlink() or x.is_junction() for x in (candidate,*candidate.parents) if x==root or root in x.parents):
        raise ValueError("Do not use linked asset files or directories")
    real = candidate.resolve()
    _assert_local_drive(real)
    if root not in real.parents or not real.is_file():
        raise ValueError("Asset missing or outside asset root")
    if real.stat().st_size > MAX_ASSET_BYTES:
        raise ValueError("Asset exceeds 30 MiB")
    return real


def read_asset(root, value, excluded, rights):
    if not isinstance(rights,dict) or not all(isinstance(rights.get(k),str) and rights[k].strip() for k in ("source","license")):
        raise ValueError("Every image layer requires source and license declarations")
    path = file_under(root,value)
    with path.open("rb") as f:
        raw=f.read(MAX_ASSET_BYTES+1)
    if len(raw)>MAX_ASSET_BYTES:
        raise ValueError("Asset exceeds 30 MiB")
    digest=hashlib.sha256(raw).hexdigest()
    if digest in excluded:
        raise ValueError("Reference image cannot be reused as a production layer")
    with Image.open(io.BytesIO(raw)) as original:
        if original.width*original.height>MAX_ASSET_PIXELS or original.format not in ("PNG","JPEG","WEBP") or getattr(original,"n_frames",1)!=1:
            raise ValueError("Unsupported or oversized source image")
        im=ImageOps.exif_transpose(original).convert("RGBA")
    return im, {"sha256":digest,"filename":path.name,"source":rights["source"],"license":rights["license"],
                "source_width":im.width,"source_height":im.height,"rights_verified_by_renderer":False}


def fade(image, factor):
    if factor != 1:
        image.putalpha(image.getchannel("A").point(lambda x:round(x*factor)))
    return image


def gradient(size, first, last, mode, center):
    # Generate analytical smooth optics at the target aspect ratio. Resampling a
    # continuous gradient is intentional; photos and type render at target pixels.
    gw,gh=320,max(1,round(320*size[1]/size[0]))
    yy,xx=np.mgrid[0:gh,0:gw]
    x=xx/max(gw-1,1); y=yy/max(gh-1,1)
    if mode=="radial":
        scale=max(math.hypot(a-center[0],b-center[1]) for a in (0,1) for b in (0,1))
        t=np.minimum(np.hypot(x-center[0],y-center[1])/max(scale,1e-9),1)
    elif mode=="horizontal":
        t=x
    elif mode=="vertical":
        t=y
    else:
        raise ValueError("Gradient mode must be radial, horizontal or vertical")
    t=np.expand_dims(t,-1)
    arr=np.round(np.asarray(first)[None,None,:]*(1-t)+np.asarray(last)[None,None,:]*t).astype("uint8")
    return Image.fromarray(arr,"RGBA").resize(size,Image.Resampling.BICUBIC)


def _tracked_width(draw,text,font,tracking,stroke):
    if not tracking:
        b=draw.textbbox((0,0),text,font=font,stroke_width=stroke)
        return b[2]-b[0]
    return max(0,draw.textlength(text,font=font)+tracking*max(0,len(text)-1)+2*stroke)


def wrap_text(text,font,width,draw,stroke,tracking=0):
    paragraphs=[]
    for line in text.splitlines():
        words=line.split()
        current=""
        for word in words:
            candidate=(current+" "+word).strip()
            if current and _tracked_width(draw,candidate,font,tracking,stroke)>width:
                paragraphs.append(current); current=word
            else:
                current=candidate
        paragraphs.append(current)
    return "\n".join(paragraphs)


def _tracked_text_image(wrapped,font,spacing,stroke,tracking,fill,stroke_fill,align):
    """Render spacing-adjusted Latin-script glyphs, preserving pair kerning.

    Padding and actual alpha crop avoid clipped overhangs. Existing recipes
    with no tracking retain Pillow multiline rendering unchanged.
    """
    lines=wrapped.splitlines() or [wrapped]
    measure=ImageDraw.Draw(Image.new("L",(1,1)))
    ascent,descent=font.getmetrics()
    line_step=ascent+descent+spacing
    widths=[_tracked_width(measure,t,font,tracking,stroke) for t in lines]
    maxw=max(widths)
    pad=max(8,stroke+4)
    patch=Image.new("RGBA",(max(1,math.ceil(maxw))+pad*2, max(1,line_step*len(lines))+pad*2))
    draw=ImageDraw.Draw(patch)
    for row,(text,width) in enumerate(zip(lines,widths)):
        x=pad+(maxw-width)/2 if align=="center" else pad+(maxw-width) if align=="right" else pad
        for i,ch in enumerate(text):
            # Prefix lengths include the font's kerning; include a pair's
            # adjustment with the next character via measured cumulative width.
            advance=measure.textlength(text[:i],font=font)
            draw.text((x+advance+i*tracking,pad+row*line_step+ascent),ch,font=font,anchor="ls",
                      fill=fill,stroke_width=stroke,stroke_fill=stroke_fill)
    bounds=patch.getchannel("A").getbbox()
    return patch.crop(bounds) if bounds else patch


def text_layer(l,size,box,root):
    W,H=size; x0,y0,x1,y1=box
    text_value=l.get("text")
    if not isinstance(text_value,str) or not text_value.strip() or len(text_value)>140:
        raise ValueError("Text must be 1–140 characters")
    custom=l.get("font")
    font_path=file_under(root,custom) if custom else None
    validate_english_caption(text_value)
    align=l.get("align","left")
    if align not in ("left","center","right"):
        raise ValueError("Invalid text alignment")
    high=round(number(l.get("size",0.12),0.025,0.3,"font size")*H)
    low=round(number(l.get("min_size",0.04),0.02,0.3,"minimum font size")*H)
    if low>high:
        raise ValueError("Minimum font size exceeds requested size")
    stroke=round(number(l.get("stroke",0.005),0,0.025,"text stroke")*H)
    space=round(number(l.get("spacing",0.01),0,0.05,"line spacing")*H)
    tracking_ratio=number(l.get("tracking",0),-.025,.12,"text tracking")
    patch=Image.new("RGBA",(x1-x0,y1-y0)); d=ImageDraw.Draw(patch)
    for fs in range(high,low-1,-max(1,H//360)):
        font=ImageFont.truetype(str(font_path),fs) if font_path else ImageFont.load_default(size=fs)
        tracking=tracking_ratio*fs
        wrapped=wrap_text(text_value,font,patch.width,d,stroke,tracking)
        if tracking:
            ink=_tracked_text_image(wrapped,font,space,stroke,tracking,color(l.get("color","#FFFFFF")),
                                    color(l.get("stroke_color","#111111")),align)
            ww,hh=ink.size
            if ww<=patch.width and hh<=patch.height:
                xx=(patch.width-ww)//2 if align=="center" else (patch.width-ww if align=="right" else 0)
                yy=(patch.height-hh)//2
                patch.alpha_composite(ink,(xx,yy))
                return patch,{"text":text_value,"wrapped_text":wrapped,"font_size":fs,"bounds":[x0+xx,y0+yy,x0+xx+ww,y0+yy+hh],
                              "font":font_path.name if font_path else "Pillow default","tracking":tracking_ratio}
            continue
        b=d.multiline_textbbox((0,0),wrapped,font=font,spacing=space,align=align,stroke_width=stroke)
        ww,hh=b[2]-b[0],b[3]-b[1]
        if ww<=patch.width and hh<=patch.height:
            xx=(patch.width-ww)//2 if align=="center" else (patch.width-ww if align=="right" else 0)
            yy=(patch.height-hh)//2
            d.multiline_text((xx-b[0],yy-b[1]),wrapped,font=font,fill=color(l.get("color","#FFFFFF")),stroke_width=stroke,stroke_fill=color(l.get("stroke_color","#111111")),spacing=space,align=align)
            return patch,{"text":text_value,"wrapped_text":wrapped,"font_size":fs,"bounds":[x0+xx,y0+yy,x0+xx+ww,y0+yy+hh],"font":font_path.name if font_path else "Pillow default"}
    raise ValueError("Text does not fit its specified bounds at minimum readable size")


def _layer_blend(base, patch, xy, mode):
    if mode not in ("normal","screen","multiply"):
        raise ValueError("Layer blend must be normal, screen or multiply")
    if mode=="normal":
        base.alpha_composite(patch,xy); return
    x,y=xy
    under=base.crop((x,y,x+patch.width,y+patch.height)).convert("RGB")
    over=patch.convert("RGB")
    blended=ImageChops.screen(under,over) if mode=="screen" else ImageChops.multiply(under,over)
    blended.putalpha(patch.getchannel("A"))
    base.alpha_composite(blended,xy)


def render_recipe(recipe,asset_root,output,brief):
    """Render an explicitly defined 16:9 layer recipe and return provenance.

    A verified brief's observations supply input SHA exclusions;
    no source, license, or visual judgement is independently verified here.
    """
    if not isinstance(recipe,dict) or not isinstance(brief,dict):
        raise ValueError("Recipe and brief must be objects")
    if str(asset_root).startswith(("\\","//")) or str(output).startswith(("\\","//")):
        raise ValueError("Network paths are not supported")
    for supplied in (asset_root,output):
        path=Path(supplied)
        _validate_local_path_syntax(str(path))
        _assert_local_drive(path)
        if os.name=="nt" and any(x.is_symlink() or x.is_junction() for x in (path.absolute(),*path.absolute().parents)):
            raise ValueError("Use actual local asset and output paths, not links")
    root=Path(asset_root).resolve()
    if not root.is_dir() or str(root).startswith(("\\\\","//")):
        raise ValueError("Asset root must be a local directory")
    out=Path(output)
    if not out.parent.is_dir():
        raise FileNotFoundError("Output parent directory does not exist")
    if out.suffix.lower() not in (".jpg",".jpeg") or out.exists():
        raise ValueError("Use a new .jpg/.jpeg output")
    topic,title=recipe.get("topic"),recipe.get("title")
    if not isinstance(topic,str) or not topic.strip() or not isinstance(title,str) or not title.strip():
        raise ValueError("Recipe requires topic and title")
    validate_english_caption(title)
    width=recipe.get("width",1280)
    if type(width) is not int or width not in (1280,3840):
        raise ValueError("Width must be 1280 or 3840")
    size=(width,width*9//16); W,H=size
    layers=recipe.get("layers")
    if not isinstance(layers,list) or not 1<=len(layers)<=24:
        raise ValueError("Provide between 1 and 24 layers in bottom-to-top order")
    excluded={s.get("source",{}).get("sha256") for s in brief.get("sources",[]) if isinstance(s,dict)}
    base=Image.new("RGBA",size,color(recipe.get("base","#0A0A12")))
    assets={}; text_layouts=[]; rendered=[]
    for i,l in enumerate(layers):
        if not isinstance(l,dict):
            raise ValueError("Layer must be object")
        kind=l.get("type"); box=rect(l,size); x,y,x1,y1=box; pw,ph=x1-x,y1-y
        opacity=number(l.get("opacity",1),0,1,"opacity")
        blend=l.get("blend","normal")
        if blend not in ("normal","screen","multiply"):
            raise ValueError("Layer blend must be normal, screen or multiply")
        layer_info={}
        shape_shadow=shape_rim=None
        if kind=="gradient":
            center=l.get("center",[.5,.5])
            if not isinstance(center,list) or len(center)!=2:
                raise ValueError("Gradient center must have two coordinates")
            center=[number(c,0,1,"gradient center") for c in center]
            patch=gradient((pw,ph),color(l.get("start","#493C71")),color(l.get("end","#0B0913")),l.get("mode","radial"),center)
        elif kind=="scene":
            patch,scene_info=render_scene((pw,ph),l.get("scene",{}))
            layer_info["scene"]=scene_info
            layer_info["source"]="original deterministic nonhuman procedural scene"
        elif kind=="light-ray":
            patch=light_ray((pw,ph),l.get("ray",{}))
            layer_info["ray"]=l.get("ray",{})
        elif kind=="grain":
            patch=grain_layer((pw,ph),l.get("grain",{}))
            layer_info["grain"]=l.get("grain",{})
        elif kind=="image":
            im,record=read_asset(root,l.get("path"),excluded,l.get("rights"))
            role=l.get("role","background")
            if role not in ("background","subject","foreground"):
                raise ValueError("Invalid image role")
            fit=l.get("fit","contain")
            anchor=l.get("anchor",[.5,.5])
            if not isinstance(anchor,list) or len(anchor)!=2:
                raise ValueError("Image anchor requires x/y in [0,1]")
            anchor=[number(v,0,1,"image anchor") for v in anchor]
            grade=normal_grade(l.get("grade"))
            if grade:
                im=grade_image(im,grade)
            if fit=="cover":
                patch=ImageOps.fit(im,(pw,ph),method=RESAMPLE,centering=tuple(anchor))
                scale_ratio=max(pw/im.width,ph/im.height)
                footprint=[x,y,x1,y1]
            elif fit=="contain":
                fitted=ImageOps.contain(im,(pw,ph),RESAMPLE)
                patch=Image.new("RGBA",(pw,ph))
                ix=round((pw-fitted.width)*anchor[0]); iy=round((ph-fitted.height)*anchor[1])
                patch.alpha_composite(fitted,(ix,iy))
                scale_ratio=min(pw/im.width,ph/im.height)
                footprint=[x+ix,y+iy,x+ix+fitted.width,y+iy+fitted.height]
            else: raise ValueError("Image fit must be contain or cover")
            blur=number(l.get("blur",0),0,.05,"image blur")
            if blur:
                if role=="subject": raise ValueError("Blur of subject is not supported; use separate optical glow")
                patch=patch.filter(ImageFilter.GaussianBlur(blur*H))
            shape_shadow=normal_shape_effect(l.get("shadow"),"shadow")
            shape_rim=normal_shape_effect(l.get("rim"),"rim")
            # A padded opaque photograph isn't a true transparent subject.
            if shape_rim and im.getchannel("A").getextrema()==(255,255):
                raise ValueError("Rim light requires a genuinely transparent asset, not an opaque photograph")
            record.update({"rendered_bounds":footprint,"fit":fit,"anchor":anchor,
                           "scale_ratio":round(scale_ratio,4),"upscaled_source":scale_ratio>1.000001,
                           "grade":grade,"shadow":shape_shadow,"rim":shape_rim})
            layer_info["image_fit"]=fit
            layer_info["image_anchor"]=anchor
            assets[f"{role}-{i}"]=record
        elif kind=="text":
            patch,layout=text_layer(l,size,box,root)
            shape_shadow=normal_shape_effect(l.get("shadow"),"shadow")
            if shape_shadow:
                layout["shadow"]=shape_shadow
            text_layouts.append(layout)
        elif kind in ("ellipse","rectangle","glow"):
            patch=Image.new("RGBA",(pw,ph)); d=ImageDraw.Draw(patch)
            shape=(0,0,pw-1,ph-1); fill=color(l.get("color","#FFFFFF"))
            if kind=="rectangle":
                d.rectangle(shape,fill=fill)
            elif kind=="ellipse":
                d.ellipse(shape,fill=fill)
            else:
                # Intentional alpha falloff, not a rectangular card.
                pad=.18
                d.ellipse((pw*pad,ph*pad,pw*(1-pad),ph*(1-pad)),fill=fill)
                patch=patch.filter(ImageFilter.GaussianBlur(number(l.get("blur",.06),0,.2,"glow blur")*H))
        elif kind=="vignette":
            patch=gradient((pw,ph),(0,0,0,0),color(l.get("color","#000000CC")),"radial",[.5,.5])
        else:
            raise ValueError(f"Unsupported layer type {kind!r}")
        patch=fade(patch,opacity)
        if shape_shadow:
            composite_shape_effect(base,patch,(x,y),shape_shadow,"shadow")
        if shape_rim:
            composite_shape_effect(base,patch,(x,y),shape_rim,"rim")
        _layer_blend(base,patch,(x,y),blend)
        rendered.append({"index":i,"type":kind,"bbox_pixels":list(box),"opacity":opacity,"blend":blend,**layer_info})
    rgb=base.convert("RGB")
    with out.open("xb") as stream:
        rgb.save(stream,format="JPEG",quality=94,optimize=True,subsampling=0)
    main=text_layouts[0] if text_layouts else None
    mobile=[{"width":w,"height":round(H*w/W),"text_bounds":[round(v*w/W) for v in main["bounds"]],
             "all_text_bounds":[[round(v*w/W) for v in layout["bounds"]] for layout in text_layouts]}
            for w in (320,160)] if main else []
    return {"topic":topic,"title":title,"width":W,"height":H,"format":"JPEG","output_name":out.name,
            "asset_records":assets,"layers":rendered,"text":main,"mobile_previews":mobile,"text_layout":main,
            "all_text_layouts":text_layouts,"preview_dimensions":[[320,180],[160,90]],
            "limitations":["Layer specification is an original design hypothesis; verify actual visual fit, license, and legibility.",
                           "No semantic image understanding or reference copying is performed during compositing."]}
