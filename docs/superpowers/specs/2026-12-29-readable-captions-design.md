# Readable captions

Approved 2026-12-29 ("A: soft shade"), from mockups on real frames of the test videos.

**Why.** The look judge asked for a fix on all ten test videos of 2026-12-24 and 2026-12-29, most often for captions:
small, pale, or low in the frame where the apps cover them. The cause is in the type library, not in the storyboards.

**What changes, for every style:**

- **Place.** On a 9:16 video every caption and held line is clear of the top 14% and the bottom 35%: they start 15%
  down and end 63% down. Name and product cards sit above two lines of captions, 49% up a reel and 33% up a square.
- **Size.** A least size, in 1080ths of the frame's short side: scene captions 72 (56 on a wide frame), word captions
  84 (64). A style made bigger shows fewer words a line. `small` is 70%, not half.
- **Lines.** Frameflow breaks titles, captions and cards itself, into as few lines as fit and those as alike as they
  come. PicTex's own wrapping leaves out the space between letters, so widely spaced text ran too wide.
- **Shade.** Letters with no plate get a soft shade of their own shape behind them, black behind light letters and
  white behind dark ones. The thinnest outlines (3 or less) go from ten styles' scene captions.

**Approaches considered.** A box behind every caption reads best, but makes 22 styles look alike. The shade was picked:
each style keeps its character.

**Not in this change:** titles and name cards with no plate get no shade; captions don't move away from faces.
