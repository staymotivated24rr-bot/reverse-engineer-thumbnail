# Editable layer recipes

The default three-layout renderer is a fast starting point. For a more distinctive thumbnail, a visual agent should create a bespoke, editable JSON recipe based on validated reference observations and the video's promise. It can independently source a rights-cleared photograph or authentic historical artwork, create original nonhuman graphics, then compose those layers. No image provider or model is required for these compositing operations.

Example (replace `topic` and `title` with the exact saved brief values and supply the actual rights-cleared file):

```json
{
  "topic": "Plato and the Ring of Gyges",
  "title": "WHO ARE YOU REALLY?",
  "width": 1280,
  "base": "#09101E",
  "layers": [
    {"type":"gradient","mode":"radial","start":"#224967","end":"#080A15","center":[0.72,0.48]},
    {"type":"glow","bbox":[0.40,0.04,0.57,0.90],"color":"#B46D2790","opacity":0.8,"blur":0.08},
    {"type":"image","role":"subject","path":"cleared-portrait.png","fit":"contain","bbox":[0.55,0.05,0.42,0.90],
     "rights":{"source":"actual verified source URL","license":"actual verified license"}},
    {"type":"rectangle","bbox":[0.06,0.28,0.10,0.006],"color":"#DBB176"},
    {"type":"text","text":"WHO ARE YOU","bbox":[0.06,0.32,0.46,0.18],"size":0.08,"min_size":0.04,"color":"#F5F0DF"},
    {"type":"text","text":"REALLY?","bbox":[0.06,0.50,0.47,0.27],"size":0.16,"min_size":0.08,"color":"#E5BC79"},
    {"type":"vignette","opacity":0.18}
  ]
}
```

## Contract

- All layers are bottom-to-top; width 1280 or 3840, with native 16:9 composition. Maximum 24 layers.
- `bbox` is normalized `[x,y,width,height]`, entirely within the canvas; optional default full canvas.
- Colors are `#RRGGBB` or `#RRGGBBAA`; opacity in [0,1].
- `gradient`: radial, horizontal or vertical, start/end colors, optional normalized center.
- `glow`: blurred elliptical light with normalized blur radius (relative to canvas height).
- `image`: relative path beneath the explicit `--asset-root`, role subject/background/foreground, contain/cover fit, optional blur on backgrounds or foregrounds, source and license declaration. The renderer does not verify license truth. Do not generate humans or reuse reference pixels. A real, transparent cutout usually produces better portrait lighting than an opaque rectangular image. Crop only where rights permit, do not alter the person's identity.
- `text`: English-only visible text, color, align (left/center/right), optional licensed local font relative to asset root, size/minimum size and spacing/stroke as fractions of canvas height. Fails rather than overflow the provided region.
- `rectangle`, `ellipse`: original graphic shapes. `vignette`: transparent center to edge darkness.
- A recipe is data, not executable code. No external URLs are fetched, no expressions or arbitrary scripts are evaluated. Reference byte hashes are excluded as direct assets; visual/editorial review must also detect crops, re-encodes, traces and overly similar compositions.

Run `ret compose` with the saved brief and unique output path, then `ret quality` with the original reference and render evidence. Actually inspect full-resolution, 320, and 160 pixel previews. Update only the specific failing element and rerender a new candidate. The file should never be called an artistic match merely because metrics pass.

## Version 2 composition extensions

Use these to integrate detailed artwork and motivated lighting, not to add indiscriminate decoration. All coordinates are normalized. All operations are local CPU composition; no GPU claim or external service is implicit. Render records retain actual source width/height, fit, crop anchor, scale ratio and whether source enlargement was required. Native output canvas and native source detail are different. Rights statements are declarations, not legal verification.

|Feature|JSON fields and permitted values|
|---|---|
|Crop/position|image.anchor: [x,y] in [0,1], default [0.5,0.5], used for cover crop or contain placement.|
|Conventional color grade|image.grade object: exposure -1.5..1.5 stops, contrast .65..1.45, saturation 0..1.6, warmth -1..1, detail 0...8. Preserves alpha and does not reconstruct pixels/alter identities.|
|Contact shadows and rim|image.shadow/image.rim or text.shadow: color #RRGGBB(A), opacity 0..1, blur 0..0.10, spread 0..0.04, offset [x,y] in -.15..+.15. Rim light requires a genuinely transparent image, never an opaque rectangle.|
|Local optical blend|Every layer's optional blend: normal (default), screen or multiply. Use subtle and justified.|
|Directional light|type light-ray with ray object: color, angle -180..180 degrees, spread .015..1, strength 0..1, source [x,y] in [0,1].|
|Grain|type grain with grain object: seed (0..2^31-1), strength 0..0.40. Only when material/story warrants it. Never add high-frequency noise to game a quality proxy.|
|Typography|text.tracking -0.025..0.12 (fraction of font size), text.stroke 0..0.025 (fraction of canvas height), optional aligned shadow. Use stroke 0 for clean solid type where contrast already sufficient.|
|Original illustrative scene|type scene with scene.preset cavern/prism/hourglass, seed 0..2^31-1, palette {shadow,light,accent}, focal [x,y] within .10.. .90, detail 0..1. Native deterministic materials and lighting, **illustrative**, not a trained semantic or photoreal generation system.|

Example of an original nonhuman study layer stack (detail proof, not a substitute for an evidence-led professional concept or a real named person's image):

```json
{
  "topic":"A question about the use of time",
  "title":"CHOOSE FOCUS",
  "width":1280,
  "layers":[
    {"type":"scene","scene":{"preset":"hourglass","seed":79,"focal":[0.72,0.48],"detail":0.85,"palette":{"shadow":"#12283B","light":"#E7D2A0","accent":"#5C8C9D"}}},
    {"type":"light-ray","ray":{"source":[0.85,0.1],"angle":120,"strength":0.25},"blend":"screen"},
    {"type":"text","text":"CHOOSE","bbox":[0.05,0.14,0.47,0.22],"size":0.12,"min_size":0.06,"stroke":0,"tracking":0.03,"color":"#F4F1E9"},
    {"type":"text","text":"FOCUS","bbox":[0.07,0.42,0.45,0.3],"size":0.18,"min_size":0.09,"stroke":0,"color":"#E8AF69"},
    {"type":"grain","grain":{"seed":8,"strength":0.06}}
  ]
}
```

Choose the actual direction from the studio plan, adapt its visual mechanism without copying original assets, and bind the render with compose's --studio-plan, --direction and --art-direction-note arguments. Generate fresh preview files from revised output bytes, re-audit the sources and use independent editorial review. The 3D-like scene layers can provide actual native 4K raster illustrations; use independently sourced imagery or a capable authorized host image tool for a higher-detail photo-real artwork when warranted.
