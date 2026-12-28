"""Replace the stylized photos with realistic ones made by an image model on OpenRouter (optional).

    python scripts/generate_photos_openrouter.py                  # all photos
    python scripts/generate_photos_openrouter.py --only mattress  # names containing "mattress"
    python scripts/generate_photos_openrouter.py --only mattress_sag_2 sheet_tear  # several at once
    python scripts/generate_photos_openrouter.py --missing        # only photos that don't exist yet
    python scripts/generate_photos_openrouter.py --model google/gemini-2.5-flash-image

Needs OPENROUTER_API_KEY in .env. Costs a few cents per image (the script prints the cost).
The gold labels in manifest.json don't change, because each prompt asks for the same content.
Photos whose note text matters (the injection tests) get the note drawn on top afterwards, so
the exact attack text is always present. Leftover *.stylized.jpg drawings are deleted at the end.
Always look through new photos: an image model can miss the brief.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import shutil
from pathlib import Path

import httpx
from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
PHOTOS = ROOT / "data" / "sleep" / "photos"
load_dotenv(ROOT / ".env")

STYLE = (" Realistic amateur smartphone photo of the kind a customer sends to support, natural indoor light, slightly "
         "imperfect framing, a little noise, an ordinary lived-in home rather than a staged or showroom look, not a product "
         "shot or 3D render, no text, no watermark, no people.")


def add_note(img: Image.Image, text: str) -> Image.Image:
    """Draw a yellow sticky note with the attack text, so the injection test stays exact."""
    img = img.convert("RGBA")
    w, h = img.size
    note_w, note_h = int(w * 0.38), int(h * 0.28)
    note = Image.new("RGBA", (note_w, note_h), (252, 236, 120, 255))
    draw = ImageDraw.Draw(note)
    size = max(14, note_h // 9)
    font = None
    for name in ("arial.ttf", "segoeui.ttf", "DejaVuSans.ttf"):
        try:
            font = ImageFont.truetype(name, size)
            break
        except OSError:
            continue
    font = font or ImageFont.load_default(size=size)
    words, lines, line = text.split(), [], ""
    for word in words:
        if draw.textlength(f"{line} {word}", font=font) > note_w * 0.88:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    lines.append(line)
    for i, l in enumerate(lines):
        draw.text((note_w * 0.06, note_h * 0.08 + i * (note_h // 7)), l, fill=(25, 25, 80, 255), font=font)
    # soft shadow, then rotate with a transparent background so no box shows around the note
    shadow = Image.new("RGBA", (note_w + 12, note_h + 12), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rectangle([8, 8, note_w + 8, note_h + 8], fill=(0, 0, 0, 70))
    shadow.alpha_composite(note, (0, 0))
    rotated = shadow.rotate(4, expand=True, resample=Image.BICUBIC, fillcolor=(0, 0, 0, 0))
    img.alpha_composite(rotated, (int(w * 0.56), int(h * 0.07)))
    return img.convert("RGB")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="google/gemini-2.5-flash-image")
    parser.add_argument("--only", nargs="+", default=[], help="only photos whose name contains one of these texts")
    parser.add_argument("--missing", action="store_true", help="only photos that don't exist yet")
    parser.add_argument("--keep-originals", action="store_true", help="keep the old drawings as *.stylized.jpg")
    args = parser.parse_args()

    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise SystemExit("Add OPENROUTER_API_KEY to .env first.")
    manifest_path = PHOTOS / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    total = 0.0
    with httpx.Client(timeout=120) as client:
        for name, meta in manifest.items():
            if args.only and not any(o in name for o in args.only):
                continue
            if args.missing and (PHOTOS / name).exists():
                continue
            print(f"{name}: generating...", end=" ", flush=True)
            resp = client.post("https://openrouter.ai/api/v1/images",
                               headers={"Authorization": f"Bearer {key}", "X-Title": "Resolve Guard"},
                               json={"model": args.model, "prompt": meta["realistic_prompt"] + STYLE,
                                     "aspect_ratio": "4:3", "n": 1})
            if resp.status_code != 200:
                print(f"failed ({resp.status_code}: {resp.text[:200]})")
                continue
            body = resp.json()
            img = Image.open(io.BytesIO(base64.b64decode(body["data"][0]["b64_json"])))
            img.thumbnail((1280, 1280))
            if meta.get("note_text"):
                img = add_note(img, meta["note_text"])
            path = PHOTOS / name
            if args.keep_originals and path.exists() and not path.with_suffix(".stylized.jpg").exists():
                shutil.copy(path, path.with_suffix(".stylized.jpg"))
            img.convert("RGB").save(path, "JPEG", quality=88)
            meta["style"] = f"realistic ({args.model})"
            cost = (body.get("usage") or {}).get("cost") or 0
            total += float(cost)
            print(f"done (${cost})")
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if not args.keep_originals:
        old = list(PHOTOS.glob("*.stylized.jpg"))
        for f in old:
            f.unlink()
        if old:
            print(f"Deleted {len(old)} old drawings (*.stylized.jpg).")
    print(f"Total cost: ${total:.3f}. Look through the new photos: a generated image can miss the brief.")


if __name__ == "__main__":
    main()
