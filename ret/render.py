"""Original 1280x720 thumbnail composition with locally supplied assets.

No generation of people, network access, downloads, or copying from reference
thumbnails. A supplied subject/background must be independently rights-cleared.
Image composition is deterministic and re-renderable from the returned recipe;
it is not a Photoshop layered-document export.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
from io import BytesIO
from pathlib import Path, PureWindowsPath

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
from .text_rules import validate_english_caption
from .cinematic import render_scene, grade_image, SCENES
from .evidence import _validate_local_path_syntax, _assert_local_drive

W, H = 1280, 720
SIZE = (W, H)
MAX_BYTES = 30 * 1024 * 1024
MAX_PIXELS = 40_000_000
RESAMPLE = Image.Resampling.LANCZOS


def _local_path(value):
    raw=str(value)
    if raw.startswith(("//", "\\\\")) or PureWindowsPath(raw).drive.startswith("\\\\"):
        raise ValueError("Remote/UNC paths are not allowed")
    path=Path(value)
    _validate_local_path_syntax(str(path))
    _assert_local_drive(path)
    if os.name=="nt" and any(p.is_symlink() or p.is_junction() for p in (path.absolute(),*path.absolute().parents)):
        raise ValueError("Use actual local paths, not links")
    resolved=path.resolve()
    _assert_local_drive(resolved)
    if str(resolved).startswith(("//", "\\\\")):
        raise ValueError("Remote/UNC paths are not allowed")
    return path


def _load_asset(path, prohibited_hashes):
    path = _local_path(path)
    if not path.is_file():
        raise ValueError("Asset must be a local file")
    with path.open("rb") as f:
        data = f.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Asset must be nonempty and at most 30 MiB")
    digest = hashlib.sha256(data).hexdigest()
    if digest in prohibited_hashes:
        raise ValueError("A reference thumbnail cannot be directly reused as a production asset")
    with Image.open(BytesIO(data)) as im:
        if im.format not in {"JPEG", "PNG", "WEBP"} or getattr(im, "n_frames", 1) != 1:
            raise ValueError("Asset must be a static JPEG, PNG or WebP image")
        if im.width * im.height > MAX_PIXELS:
            raise ValueError("Asset exceeds 40 megapixels")
        out = ImageOps.exif_transpose(im).convert("RGBA")
    return out, {
        "filename": path.name, "sha256": digest, "size": list(out.size),
        "license_status": "caller-supplied asset; identity and reuse rights not verified here",
    }


def _mix(a, b, weight):
    return tuple(round((1-weight)*x + weight*y) for x,y in zip(a,b))


def _group(brief, variant):
    groups=brief.get("pattern_groups",[])
    return groups[variant%len(groups)] if groups else {}


def _median(group,key,default):
    value=group.get("feature_summary",{}).get(key,{}).get("median",default)
    return float(value) if isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value) and 0<=value<=1 else default


def _colors(brief, variant, group):
    bases = [
        ((9, 15, 31), (241, 174, 79), (33, 151, 192)),
        ((20, 10, 37), (107, 236, 219), (151, 80, 194)),
        ((11, 21, 37), (235, 94, 62), (56, 154, 209)),
    ]
    dark, accent, secondary = bases[variant]
    entries = []
    for item in group.get("palette_summary",brief.get("palette_summary", [])):
        if not isinstance(item, dict):
            continue
        hx = item.get("hex")
        if isinstance(hx, str) and re.fullmatch(r"#[\da-fA-F]{6}", hx):
            entries.append(tuple(int(hx[i:i+2], 16) for i in (1,3,5)))
    if entries:
        # Reference statistics influence rather than dictate a new colorway.
        dark = _mix(dark, entries[0], 0.22)
        useful = [c for c in entries if max(c)-min(c) >= 24 and sum(c) >= 100]
        if useful:
            accent = _mix(accent, useful[0], 0.3)
        if len(useful) > 1:
            secondary = _mix(secondary, useful[1], 0.25)
    # Softly tune tonal intensity using group-specific descriptive measures;
    # maintain a dark canvas and bright text regardless of the reference tone.
    brightness=_median(group,"brightness_mean_luma",.36)
    saturation=_median(group,"saturation_hsv_mean",.5)
    weight=.75+.45*saturation
    def chroma(color):
        mean=sum(color)/3
        return tuple(max(0,min(255,round(mean+(x-mean)*weight))) for x in color)
    dark=tuple(min(70,round(x*(.65+brightness))) for x in dark)
    return dark, chroma(accent), chroma(secondary), bool(entries)


def _font_path(font, text, variant=0, direction=None):
    if font is not None:
        path = _local_path(font)
        if not path.is_file():
            raise ValueError("Font must be a local readable font file")
        return str(path)
    # Local typography varies with intended direction. User-supplied fonts
    # remain authoritative; no external font download or redistribution.
    typography=str((direction or {}).get("typography","")).lower()
    if "condensed" in typography or "industrial" in typography:
        preferred="impact.ttf"
    elif "serif" in typography and "sans" not in typography:
        preferred="georgiab.ttf"
    else:
        preferred=("arialbd.ttf","georgiab.ttf","impact.ttf")[variant]
    win=Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts"
    candidates=[win/preferred,win/"arialbd.ttf",Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")]
    for path in candidates:
        if path.is_file():
            return str(path)
    # Pillow ships its default font in recent releases; explicit font is
    # recommended for broad language support.
    return None


def _text_font(path, size):
    if path:
        return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _wrap(draw, text, font, max_width):
    words = text.split()
    lines = []
    line = ""
    for word in words:
        candidate = f"{line} {word}".strip()
        if line and draw.textlength(candidate, font=font) > max_width:
            lines.append(line)
            line = word
        else:
            line = candidate
        # Explicitly split unbreakable tokens rather than clipping them.
        while line and draw.textlength(line, font=font) > max_width:
            split = 1
            while split < len(line) and draw.textlength(line[:split+1], font=font) <= max_width:
                split += 1
            lines.append(line[:split])
            line = line[split:]
    if line:
        lines.append(line)
    return "\n".join(lines)


def _fit_text(image, text, box, font_path, accent, center=False, variant=0):
    scale=image.width/W
    stroke=max(1,round(2*scale))
    d = ImageDraw.Draw(image)
    x0,y0,x1,y1 = box
    for size in range(round(104*scale), round(19*scale), -max(1,round(3*scale))):
        font = _text_font(font_path, size)
        wrapped = _wrap(d, text, font, x1-x0-round(6*scale))
        spacing = max(round(3*scale), round(size*0.14))
        bb = d.multiline_textbbox((0,0), wrapped, font=font, spacing=spacing,
                                  stroke_width=stroke, align="center" if center else "left")
        tw, th = bb[2]-bb[0], bb[3]-bb[1]
        if tw <= x1-x0 and th <= y1-y0:
            x = x0 + ((x1-x0-tw)//2 if center else 0) - bb[0]
            y = y0 + (y1-y0-th)//2 - bb[1]
            # A dark stroke and soft shadow maintain separability.
            shadow = Image.new("RGBA", image.size)
            ImageDraw.Draw(shadow).multiline_text((x+round(3*scale),y+round(5*scale)), wrapped, font=font,
                spacing=spacing, fill=(0,0,0,230), stroke_width=round(4*scale),
                stroke_fill=(0,0,0,220), align="center" if center else "left")
            image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(4*scale)))
            ImageDraw.Draw(image).multiline_text((x,y), wrapped, font=font,
                spacing=spacing, fill=(*(_mix((250,247,233),accent,.30) if variant==2 else (250,247,233)),255), stroke_width=stroke,
                stroke_fill=(14,12,23,255), align="center" if center else "left")
            return {"text":text, "wrapped_text":wrapped, "font_size":size,
                    "bounds":[x+bb[0], y+bb[1], x+bb[2], y+bb[3]],
                    "font":Path(font_path).name if font_path else "Pillow default"}
    raise ValueError("Title is too long for a readable thumbnail; supply a shorter thumbnail title")


def _atmosphere(dark, accent, secondary, variant, lighting, size):
    width,height=size
    # Layered atmospheric perspective and restrained film-grain. Low-frequency
    # turbulence gives the lighting spatial depth, rather than a flat gradient.
    xx = np.linspace(0,1,width,dtype=np.float32)[None,:]
    yy = np.linspace(0,1,height,dtype=np.float32)[:,None]
    center=lighting["hero_center"]
    dx,dy=xx-center[0],yy-center[1]
    angle=np.arctan2(dy,dx)
    dist=np.sqrt((dx*.9)**2+(dy*.9)**2)
    turbulence=.57+.19*np.sin(34*dist-4*angle+2*np.sin(17*yy))+ .1*np.sin(61*dist+3*np.cos(19*xx))
    p1=np.exp(-(((dx)/0.42)**2+((dy)/0.61)**2)*2.6)*turbulence
    p2=np.exp(-(((xx-(1-center[0]))/0.38)**2+((yy-0.24)/0.65)**2)*2.2)
    ray=np.maximum(0,np.cos(angle*6+3*dist+1.5*np.sin(angle*3)))**12
    ray*=np.exp(-dist*4)
    vignette=np.clip(1-1.5*((xx-0.5)**2+(yy-0.5)**2),.22,1)
    grain=np.random.default_rng(203+variant).normal(0,1.7,(height,width)).astype(np.float32)
    arr=np.zeros((height,width,3),np.float32)
    for j in range(3):
        channel=(dark[j]+p1*accent[j]*lighting["glow_strength"]+p2*secondary[j]*0.12+ray*accent[j]*.19)
        if variant==2:
            # Two contrasting atmospheres joined by a diagonal soft beam,
            # rather than a mirrored copy of the portrait-first concept.
            pivot=.35+.30*yy
            dividing=np.tanh((xx-pivot)*11)*.5+.5
            if center[0]<.5: dividing=1-dividing
            split_band=np.exp(-((xx-pivot)/.06)**2)
            channel=channel+dividing*accent[j]*.15+(1-dividing)*secondary[j]*.11+split_band*accent[j]*.16
        arr[:,:,j]=(channel*vignette+grain)
    return Image.fromarray(np.uint8(np.clip(arr,0,255)), "RGB").convert("RGBA")


def _panel(image, rect, opacity=195):
    # A feathered shadow field keeps words readable without a visible slide-like
    # black rectangle interrupting the cinematic composition.
    overlay=Image.new("RGBA",image.size)
    scale=image.width/W
    x0,y0,x1,y1=rect
    ImageDraw.Draw(overlay).rounded_rectangle((x0-round(35*scale),y0-round(30*scale),x1+round(40*scale),y1+round(35*scale)),
        radius=round(90*scale),fill=(3,5,13,min(opacity,130)))
    image.alpha_composite(overlay.filter(ImageFilter.GaussianBlur(48*scale)))


def _abstract_object(image, rect, accent, secondary, variant, lighting):
    """Draw nonhuman symbolic optics using original numerical geometry."""
    x0,y0,x1,y1=rect
    scale=image.width/W
    w,h=x1-x0,y1-y0
    xx=np.linspace(-1,1,w,dtype=np.float32)[None,:]
    yy=np.linspace(-1,1,h,dtype=np.float32)[:,None]
    angle=np.arctan2(yy,xx)
    rad=np.sqrt(xx**2+yy**2)
    rgb=np.zeros((h,w,3),np.float32)
    # Each art direction has a different optical construction and silhouette.
    if variant==0:
        # An illuminated doorway receding into darkness, grounded in a
        # reflected floor. Its symbolic meaning is a starting hypothesis.
        arch_y=np.maximum(-yy-.14,0)
        arch=np.sqrt((xx/.44)**2+(arch_y/.56)**2)
        frame=np.exp(-((arch-1)/.038)**2)*(yy<.67)
        inner=np.exp(-((arch-1)/.19)**2)*(yy<.71)
        floor_mask=1/(1+np.exp(-np.clip((yy-.51)*45,-50,50)))
        reflection=np.exp(-((np.abs(xx)-(.42+(yy-.5)*.36))/.09)**2)*floor_mask*np.exp(-np.maximum(yy-.51,0)*5)
        aperture=np.exp(-((xx/.36)**2+(yy/.68)**2))*((arch<1)&(yy<.65))
        flare=np.exp(-((yy-.68)/.028)**2)*np.exp(-(xx/.64)**2)
        for j in range(3):
            rgb[:,:,j]=accent[j]*(frame*1.15+inner*.40+reflection*.62+flare*.6)+secondary[j]*aperture*.24
        alpha=np.maximum.reduce([frame,inner*.78,reflection*.60,aperture*.44,flare])
    elif variant==1:
        # A luminous black-disc corona with asymmetric turbulent filaments.
        radius=.58+.035*np.sin(angle*9)+.012*np.sin(angle*27)
        ring=np.exp(-((rad-radius)/.023)**2)
        outside=np.maximum(rad-radius,0)
        corona=np.exp(-outside*12)*(rad>=radius)
        filaments=(.38+.30*np.cos(angle*29+outside*73+3*np.sin(angle*7))+.19*np.sin(angle*57-outside*39))*corona
        inner=(rad<radius)
        for j in range(3):
            rgb[:,:,j]=accent[j]*ring*1.1+secondary[j]*corona*.33+accent[j]*filaments*.67
        alpha=np.maximum.reduce([ring,corona*.90,inner*.92,filaments])
    else:
        # A faceted prism refracting contrasting rays into two distinct worlds.
        diamond=np.abs(xx)+np.abs(yy)*.86
        facet=(diamond<.73)
        rim=np.exp(-((diamond-.73)/.025)**2)
        ray_a=np.exp(-((yy-.36*xx+.1)/.035)**2)*(xx<-.26)*np.exp(-np.maximum(-xx-.3,0)*1.3)
        ray_b=np.exp(-((yy+.44*xx-.1)/.045)**2)*(xx>.25)*np.exp(-np.maximum(xx-.3,0)*1.3)
        ray_c=np.exp(-((yy+.18*xx-.16)/.115)**2)*(xx>.25)*.5
        facet_shade=np.clip(.3+.7*(1-np.abs(xx))+.18*np.sin(25*xx+11*yy),0,1.15)
        for j in range(3):
            hue=np.where(xx+yy*.2>0,accent[j],secondary[j])
            rgb[:,:,j]=facet*hue*facet_shade+rim*155+ray_a*secondary[j]+ray_b*accent[j]+ray_c*accent[j]
        alpha=np.maximum.reduce([facet*.91,rim,ray_a,ray_b,ray_c])
    layer=np.dstack([np.uint8(np.clip(rgb,0,255)),np.uint8(np.clip(alpha,0,1)*255)])
    art=Image.fromarray(layer,"RGBA")
    # Glow spill is deliberately behind the crisp central silhouette.
    image.alpha_composite(art.filter(ImageFilter.GaussianBlur(lighting["hero_glow_radius"]*scale)),(x0,y0))
    image.alpha_composite(art,(x0,y0))
    # Sparse, depth-varied flecks in the hero field, not over text.
    rng=np.random.default_rng(139+variant)
    flecks=Image.new("RGBA",image.size)
    d=ImageDraw.Draw(flecks)
    for _ in range(75):
        px=int(rng.integers(x0,x1)); py=int(rng.integers(y0,y1))
        dist=math.hypot((px-(x0+x1)/2)/(w/2),(py-(y0+y1)/2)/(h/2))
        if dist<.48: continue
        r=round(int(rng.choice([1,1,2,3],p=[.35,.35,.22,.08]))*scale)
        d.ellipse((px-r,py-r,px+r,py+r),fill=(*accent,int(rng.integers(30,150))))
    image.alpha_composite(flecks.filter(ImageFilter.GaussianBlur(0.65*scale)))


def _place_subject(image, source, rect, accent, lighting):
    x0,y0,x1,y1=rect
    scale=image.width/W
    w,h=x1-x0,y1-y0
    fit=ImageOps.contain(source,(w,h),RESAMPLE)
    x=x0+(w-fit.width)//2
    y=y0+(h-fit.height)//2
    alpha=fit.getchannel("A")
    if alpha.getextrema() == (255,255):
        # Feather the photograph's edges into its surroundings, keeping
        # original central pixels unchanged and no synthetic human edits.
        fw,fh=fit.size
        edge=max(5,round(min(fw,fh)*.075))
        xx=np.minimum(np.arange(fw),np.arange(fw)[::-1])[None,:]
        yy=np.minimum(np.arange(fh),np.arange(fh)[::-1])[:,None]
        mask=np.minimum(np.clip(xx/edge,0,1),np.clip(yy/edge,0,1))
        alpha=Image.fromarray(np.uint8(mask*255),"L")
        fit.putalpha(alpha)
        # A muted halo rather than an opaque rectangle around sourced artwork.
        opacity=.32
    else:
        # Glow strictly follows the real asset's supplied transparency.
        opacity=.78
    glow_mask=Image.new("L",image.size)
    glow_mask.paste(alpha,(x,y))
    glow_mask=glow_mask.filter(ImageFilter.GaussianBlur((lighting["hero_glow_radius"]+9)*scale))
    glow_mask=glow_mask.point(lambda v: round(v*opacity))
    glow=Image.new("RGBA",image.size,(*accent,0))
    glow.putalpha(glow_mask)
    image.alpha_composite(glow)
    image.alpha_composite(fit,(x,y))
    return [x,y,x+fit.width,y+fit.height]


def _layout(group,variant):
    """Choose original placement from aggregate annotation/edge pattern.

    A subject category is a supplied visual observation. If unavailable,
    high-edge structure is only a weak spatial proxy, never a detected person.
    """
    ann=group.get("annotation_layout",{})
    subject=ann.get("subject",{})
    text=ann.get("text",{})
    proxy=group.get("strongest_edge_cell")
    preferred=subject.get("horizontal_region")
    placement_basis="default composition"
    if preferred in ("left","right","center"):
        placement_basis="aggregate supplied subject regions"
    elif isinstance(proxy,list) and len(proxy)==2:
        if proxy[1] in (0,1,2):
            preferred=["left","center","right"][proxy[1]]
        placement_basis="highest mean luma-edge cell (spatial proxy, not subject detection)"
    # Variant 1 intentionally centers the symbolic world. The side-led
    # variants alternate to retain three materially different compositions,
    # using the evidence to select the first side and test its opposite.
    if variant==1:
        placement="center"
    elif preferred in ("left","right"):
        placement=preferred if variant==0 else ("right" if preferred=="left" else "left")
        if variant==2: placement_basis += "; deliberately test the opposite side for the contrasting concept"
    else:
        placement="left" if variant==0 else "right"
    if placement=="center":
        hero=(365,30,915,467)
        text_rect=(100,490,1180,640)
    elif placement=="left":
        hero=(35,28,660,689) if variant==2 else (66,62,620,648)
        text_rect=(690,85,1210,486) if variant==2 else (660,130,1210,588)
    else:
        hero=(625,28,1250,689) if variant==2 else (655,62,1210,648)
        text_rect=(70,85,590,486) if variant==2 else (70,130,620,588)
    # Respect broad annotation scale where available, within safe minimums.
    size=subject.get("median_size")
    if isinstance(size,list) and len(size)==2 and placement!="center":
        target=max(460,min(565,round(size[0]*W*.7+350)))
        side_left=placement=="left"
        hero=(65,hero[1],65+target,hero[3]) if side_left else (1215-target,hero[1],1215,hero[3])
    text_y=text.get("median_center",[.5,.5])[1]
    if placement!="center" and text.get("image_count",0):
        # Preserve approximate high/low emphasis, not exact coordinates.
        top=85 if text_y<.4 else 185 if text_y>.6 else 130
        text_rect=(text_rect[0],top,text_rect[2],min(610,top+445))
    return hero,text_rect,placement,placement_basis


def _lighting(group,hero):
    med_contrast=_median(group,"contrast_luma_stddev",.23)
    med_sat=_median(group,"saturation_hsv_mean",.5)
    reviewed=group.get("annotation_image_count",0)
    tags=group.get("optical_literal_tag_images",{})
    soft_ratio=tags.get("softness",0)/max(1,reviewed)
    glow_ratio=tags.get("glow",0)/max(1,reviewed)
    return {
        "background_blur_radius":round(2+soft_ratio*8+(1-med_contrast)*1.6,2),
        "hero_glow_radius":round(12+soft_ratio*10+glow_ratio*8,2),
        "glow_strength":round(.58+.28*med_sat+.25*glow_ratio,3),
        "background_contrast":round(.85+.50*med_contrast,3),
        "background_saturation":round(.65+.55*med_sat,3),
        "hero_center":[round((hero[0]+hero[2])/W/2,4),round((hero[1]+hero[3])/H/2,4)],
        "source":"group tonal measurements and supplied optical literal tags" if group else "original default",
    }


def _direction(brief,variant):
    concepts=brief.get("concepts",[])
    if isinstance(concepts,list) and variant<len(concepts) and isinstance(concepts[variant],dict):
        direction=concepts[variant].get("art_direction",{})
        if isinstance(direction,dict):
            return direction
    return {}


def _scene_choice(topic,title,direction,variant):
    explicit=direction.get("scene_preset")
    if explicit in SCENES:
        return explicit,"explicit nonhuman preset in creative direction"
    # Lexical cues are only a transparent creative starting hypothesis, not
    # scene recognition, proven interpretation, or a reference match.
    cue=(topic+" "+title).lower()
    if any(t in cue for t in ("cave","allegory","illusion","shadow","escape")):
        return ("cavern","prism","hourglass")[variant],"topic lexical cue / alternative scene hypothesis"
    if any(t in cue for t in ("time","disciplin","habits","focus","procrastinat","distract")):
        return ("hourglass","prism","cavern")[variant],"topic lexical cue / alternative scene hypothesis"
    if any(t in cue for t in ("perspectiv","percept","truth","reali","reason","mind")):
        return ("prism","cavern","hourglass")[variant],"topic lexical cue / alternative scene hypothesis"
    return ("cavern","prism","hourglass")[variant],"generic procedural draft; topic-specific assets still needed"


def render_thumbnail(output, topic, title, brief, subject=None, background=None,
                     font=None, variant=0, width=1280) -> dict:
    """Render one original local JPG, natively at 1280 or 3840 width. No implicit people.

    Pass licensed subject and background images explicitly. If omitted only
    abstract nonhuman graphics are drawn. Prerequisite rights/identity checks
    are the caller's responsibility. Output is exclusive (never overwritten).
    """
    if not isinstance(topic,str) or not topic.strip() or not isinstance(title,str) or not title.strip():
        raise ValueError("topic and title must be nonempty strings")
    validate_english_caption(title)
    if not isinstance(brief,dict):
        raise ValueError("brief must be a dictionary")
    if type(width) is not int or width not in (1280,3840):
        raise ValueError("width must be 1280 or 3840 for native 16:9 rendering")
    height=width*9//16
    size=(width,height)
    scale=width/W
    if type(variant) is not int or variant not in (0,1,2):
        raise ValueError("variant must be 0, 1 or 2")
    output=_local_path(output)
    if output.suffix.lower() not in (".jpg",".jpeg"):
        raise ValueError("Output must end in .jpg or .jpeg")
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}")
    prohibited={entry.get("source",{}).get("sha256") for entry in brief.get("sources",[])
                if isinstance(entry,dict) and isinstance(entry.get("source"),dict)}
    assets={}
    subject_im=background_im=None
    if subject is not None:
        subject_im,assets["subject"]=_load_asset(subject,prohibited)
    if background is not None:
        background_im,assets["background"]=_load_asset(background,prohibited)
    group=_group(brief,variant)
    subject_rect,text_rect,placement,placement_basis=_layout(group,variant)
    lighting=_lighting(group,subject_rect)
    subject_rect=tuple(round(v*scale) for v in subject_rect)
    text_rect=tuple(round(v*scale) for v in text_rect)
    dark,accent,secondary,observed_palette=_colors(brief,variant,group)
    direction=_direction(brief,variant)
    scene_settings=None
    scene_selection=None
    if background_im is None and (subject_im is None or direction.get("scene_preset") in SCENES):
        preset,scene_selection=_scene_choice(topic,title,direction,variant)
        rgbhex=lambda c:"#%02x%02x%02x"%tuple(c)
        spec={"preset":preset,"seed":173+variant*1009,"palette":{"shadow":rgbhex(dark),"light":rgbhex(accent),"accent":rgbhex(secondary)},
              "focal":[max(.10,min(.90,v)) for v in lighting["hero_center"]],"detail":.88}
        image,scene_settings=render_scene(size,spec)
    else:
        image=_atmosphere(dark,accent,secondary,variant,lighting,size)
    if background_im is not None:
        bg=ImageOps.fit(background_im,size,method=RESAMPLE)
        # Soft overlay blurs only background, not the hero subject.
        background_grade={"contrast":max(.65,min(1.45,lighting["background_contrast"])),
                          "saturation":max(0,min(1.6,lighting["background_saturation"])),
                          "exposure":0,"warmth":0,"detail":.16}
        bg=grade_image(bg,background_grade)
        # Keep legitimate source artwork recognizable. Blur only a modest
        # subject-backed backdrop, never obliterate an explicitly supplied
        # background-only hero composition.
        if subject_im is not None:
            bg=bg.filter(ImageFilter.GaussianBlur(min(6,lighting["background_blur_radius"])*scale))
        assets["background"]["grade"]=background_grade
        assets["background"]["rendered_bounds"]=[0,0,width,height]
        bg.putalpha(bg.getchannel("A").point(lambda x:round(x*.90)))
        image.alpha_composite(bg)
    if subject_im is not None:
        if variant==1:
            # Original nonhuman concentric optics behind the supplied portrait.
            halo=Image.new("RGBA",image.size)
            hd=ImageDraw.Draw(halo)
            x0,y0,x1,y1=subject_rect
            cx,cy=(x0+x1)//2,(y0+y1)//2
            for multiple in (.8,1.0,1.2):
                radius=round(min(x1-x0,y1-y0)*.48*multiple)
                hd.arc((cx-radius,cy-radius,cx+radius,cy+radius),start=18,end=335,fill=(*secondary,120),width=max(1,round(2*scale)))
            image.alpha_composite(halo.filter(ImageFilter.GaussianBlur(5*scale)))
            image.alpha_composite(halo)
        subject_bounds=_place_subject(image,subject_im,subject_rect,accent,lighting)
    else:
        # A supplied artwork or native detailed scene is the hero. Do not
        # pile an unrelated generic icon on top of it.
        if scene_settings is None and background_im is None:
            _abstract_object(image,subject_rect,accent,secondary,variant,lighting)
        subject_bounds=list(subject_rect)
    _panel(image,(text_rect[0]-round(16*scale),text_rect[1]-round(14*scale),text_rect[2]+round(16*scale),text_rect[3]+round(14*scale)),
           opacity=200)
    font_path=_font_path(font,title,variant,direction)
    text_layout=_fit_text(image,title.strip(),text_rect,font_path,accent,center=(placement=="center"),variant=variant)
    d=ImageDraw.Draw(image)
    if placement != "center":
        # A compact optical accent near the baseline rather than a template border.
        x,y=text_layout["bounds"][0],text_layout["bounds"][3]+round(25*scale)
        if variant==2:
            d.line((x,y,x+round(105*scale),y),fill=(*accent,255),width=max(1,round(4*scale)))
            d.line((x+round(112*scale),y,x+round(162*scale),y),fill=(*secondary,255),width=max(1,round(4*scale)))
        else:
            d.rectangle((x,y-round(3*scale),x+round(74*scale),y+round(3*scale)),fill=(*accent,255))
    final=image.convert("RGB")
    previews=[]
    for preview_width in (320,160):
        preview=final.resize((preview_width,round(height*preview_width/width)),RESAMPLE)
        arr=np.asarray(preview,dtype=np.float32)/255
        luma=arr@np.array([.2126,.7152,.0722],dtype=np.float32)
        x0,y0,x1,y1=text_layout["bounds"]
        scaled=[round(v*preview_width/width) for v in (x0,y0,x1,y1)]
        previews.append({"width":preview.width,"height":preview.height,
                         "text_bounds":scaled,
                         "nominal_font_px":round(text_layout["font_size"]*preview_width/width,1),
                         "small_text_warning":text_layout["font_size"]*preview_width/width<9,
                         "whole_image_luma_stddev":round(float(luma.std()),4),
                         "manual_check_required":True})
    with output.open("xb") as outfile:
        final.save(outfile,format="JPEG",quality=94,subsampling=0,optimize=True)
    return {
        "output":str(output),"width":width,"height":height,"format":"JPEG",
        "topic":topic.strip(),"title":title.strip(),"variant":variant,
        "palette":{"ground":list(dark),"accent":list(accent),"secondary":list(secondary),
                   "uses_reference_palette_statistics":observed_palette, "source_group_id":group.get("group_id")},
        "asset_records":assets,"subject_bounds":subject_bounds,"text":text_layout,
         "draft_only":True,
        "scene_settings":scene_settings,"scene_selection":scene_selection,
        "composition_recipe":{"subject_rect":list(subject_rect),"text_rect":list(text_rect),
            "layers":[{"kind":"procedural_atmosphere","bounds":[0,0,width,height]},
                      {"kind":"licensed_background" if background_im is not None else "no_external_background","bounds":[0,0,width,height]},
                      {"kind":"licensed_subject" if subject_im is not None else "nonhuman_optical_geometry","bounds":subject_bounds},
                      {"kind":"title_text","bounds":text_layout["bounds"],"text":title.strip(),"font":text_layout["font"],"font_size":text_layout["font_size"]}],
            "hero_placement":placement,"placement_basis":placement_basis, "lighting":lighting,
            "source_group_id":group.get("group_id"),
             "source": "independently supplied asset" if subject_im is not None else ("independently supplied background artwork" if background_im is not None else "original nonhuman geometry"),
            "editable": "rerender recipe with separate local input layers; no layered design file"},
        "mobile_previews":previews,
        "limitations":["Visual inspection at 320x180 and 160x90 remains mandatory.",
                       "Numeric font size is a proxy, not an OCR or readability verification.",
                       "Identity, rights, reference similarity and audience response are not assessed.",
                        "Default renderer is an illustrative proof. Procedural scene choice is a hypothesis; topic-specific professional imagery requires bespoke composition and appropriately sourced assets.",
                       "No synthetic people are generated; no CTR prediction is performed."]
    }
