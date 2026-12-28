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
