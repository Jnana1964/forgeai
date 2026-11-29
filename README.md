"""Usage (from repo root):  python patch_readme.py <YOUTUBE_URL>
Makes exactly three edits to README.md and touches nothing else."""
import sys, pathlib

if len(sys.argv) != 2 or not sys.argv[1].startswith("http"):
    sys.exit("Give the YouTube link:  python patch_readme.py https://youtu.be/XXXXXXXXXXX")
video = sys.argv[1].strip()

p = pathlib.Path("README.md")
t = p.read_text(encoding="utf-8")

# 1) top link row: add Live app, fill the video link
old = "🌐 [Live run reports](https://forgeai-omega-one.vercel.app) · 🎬 [Demo video](VIDEO_LINK_HERE)"
new = ("🚀 [Live app](https://forgeai-jnana.streamlit.app) · "
       "🌐 [Live run reports](https://forgeai-omega-one.vercel.app) · "
       f"🎬 [Demo video]({video})")
assert t.count(old) == 1, "top link row not found (already patched?)"
t = t.replace(old, new)

# 2) Hosted app section, right before 'What it is'
anchor = "## 🏭 What it is"
assert t.count(anchor) == 1, "'What it is' heading not found"
hosted = ("## 🌐 Hosted app\n\n"
          "* Live app: https://forgeai-jnana.streamlit.app\n"
          "* Run reports: https://forgeai-omega-one.vercel.app\n\n")
t = t.replace(anchor, hosted + anchor)

# 3) author footer (no licence section)
footer = ("\n---\n\n<div align=\"center\">\n\n"
          "**Bollu Jnana Keerthana** · [jnanabollu@gmail.com](mailto:jnanabollu@gmail.com) · "
          "[github.com/Jnana1964](https://github.com/Jnana1964)\n\n</div>\n")
t = t.rstrip("\n") + "\n" + footer

p.write_text(t, encoding="utf-8")
print("README.md patched. Check:  git diff README.md")
