import os
import re
import json
import time
import shutil
import hashlib
import subprocess
from pathlib import Path
from PIL import Image, ImageOps
import pillow_heif

pillow_heif.register_heif_opener()

ROOT = Path('.')
ORIGINALS = ROOT / 'originals'
ORIGINALS.mkdir(exist_ok=True)

VALID_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.heic', '.heif'}
CITY_KEYS = ['minsk', 'brest', 'gomel', 'grodno', 'vitebsk', 'mogilev']
CATEGORY_ORDER = ['wet', 'rope', 'spray', 'lift', 'story', 'work']

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def git_commit_time(path: Path) -> int:
    try:
        out = subprocess.check_output(
            ['git', 'log', '-1', '--format=%ct', '--', str(path)],
            text=True
        ).strip()
        return int(out) if out else 0
    except Exception:
        return 0

def natural_score(name: str) -> int:
    m = re.search(r'-(\d+)\.(jpe?g|png|webp|avif)$', name, re.I)
    return int(m.group(1)) if m else 0

def is_uuid(name: str) -> bool:
    return bool(re.match(
        r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.',
        name.lower()
    ))

def is_img_raw(name: str) -> bool:
    return bool(re.match(r'^img[_\-\s]?\d+', name.lower()))

def choose_target_name(p: Path, work_counter: int):
    stem_lower = p.stem.lower()
    clean_stem = re.sub(r'\.(jpe?g|png|webp|heic|heif)$', '', stem_lower, flags=re.I)
    lower = p.name.lower()

    if '4599' in lower:
        return 'hero-1.jpg', work_counter

    for city in CITY_KEYS:
        if city in clean_stem:
            m = re.search(r'(\d+)$', clean_stem)
            num = m.group(1) if m else '1'
            return f'{city}-{num}.jpg', work_counter

    if re.match(r'^hero', clean_stem):
        m = re.search(r'(\d+)$', clean_stem)
        num = m.group(1) if m else '1'
        return f'hero-{num}.jpg', work_counter

    if re.match(r'^wet', clean_stem) or any(k in clean_stem for k in ['wet', 'mokr', 'fasad', 'utepl']):
        m = re.search(r'(\d+)$', clean_stem)
        return (f'wet-{m.group(1)}.jpg' if m else 'wet.jpg'), work_counter

    if re.match(r'^rope', clean_stem) or any(k in clean_stem for k in ['rope', 'verev', 'alpin']):
        m = re.search(r'(\d+)$', clean_stem)
        return (f'rope-{m.group(1)}.jpg' if m else 'rope.jpg'), work_counter

    if re.match(r'^spray', clean_stem) or any(k in clean_stem for k in ['spray', 'apparat', 'airless']):
        m = re.search(r'(\d+)$', clean_stem)
        return (f'spray-{m.group(1)}.jpg' if m else 'spray.jpg'), work_counter

    if re.match(r'^lift', clean_stem) or any(k in clean_stem for k in ['lift', 'avtovysh', 'genie', 'sinoboom']):
        m = re.search(r'(\d+)$', clean_stem)
        return (f'lift-{m.group(1)}.jpg' if m else 'lift.jpg'), work_counter

    if re.match(r'^story', clean_stem):
        m = re.search(r'(\d+)$', clean_stem)
        return (f'story-{m.group(1)}.jpg' if m else 'story.jpg'), work_counter

    if re.match(r'^work', clean_stem):
        m = re.search(r'(\d+)$', clean_stem)
        return (f'work-{m.group(1)}.jpg' if m else f'work-{work_counter}.jpg'), work_counter

    work_counter += 1
    while (ROOT / f'work-{work_counter}.jpg').exists():
        work_counter += 1
    return f'work-{work_counter}.jpg', work_counter

def optimize_image(src: Path, dst: Path, max_side: int):
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ('RGBA', 'LA') or (im.mode == 'P' and 'transparency' in im.info):
            bg = Image.new('RGB', im.size, (10, 10, 10))
            rgba = im.convert('RGBA')
            bg.paste(rgba, mask=rgba.split()[-1])
            im = bg
        else:
            im = im.convert('RGB')

        w, h = im.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)

        tmp = dst.with_suffix('.tmp')
        im.save(tmp, format='JPEG', quality=85, optimize=True, progressive=True)
        os.replace(tmp, dst)

def main():
    existing_manifest = {}
    manifest_path = ROOT / 'photos.json'
    if manifest_path.exists():
        try:
            existing_manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        except Exception:
            existing_manifest = {}

    known_hashes = existing_manifest.get('hashes', {})
    known_hash_values = set(known_hashes.values())

    root_images = [
        p for p in ROOT.iterdir()
        if p.is_file() and p.suffix.lower() in VALID_EXTS and not p.name.startswith('.')
    ]

    max_work = 0
    for p in root_images:
        m = re.match(r'^work-(\d+)\.jpe?g$', p.name, re.I)
        if m:
            max_work = max(max_work, int(m.group(1)))

    work_counter = max_work
    new_hashes = {}

    for p in root_images:
        orig_name = p.name
        h = sha256(p)

        already_optimized = (
            p.suffix.lower() in {'.jpg', '.jpeg'}
            and h in known_hash_values
            and p.stat().st_size <= 950_000
            and not is_uuid(orig_name)
            and not is_img_raw(orig_name)
            and '.' not in p.stem
        )
        if already_optimized:
            new_hashes[orig_name] = h
            continue

        target_name, work_counter = choose_target_name(p, work_counter)
        target_path = ROOT / target_name

        max_side = 1920 if (
            target_name.startswith(('hero', 'story'))
            or any(target_name.startswith(c) for c in CITY_KEYS)
        ) else 1600

        if orig_name == target_name:
            optimize_image(p, target_path, max_side)
        else:
            if target_path.exists() and sha256(target_path) != h:
                if target_name.startswith('work-'):
                    work_counter += 1
                    target_name = f'work-{work_counter}.jpg'
                    target_path = ROOT / target_name
                else:
                    stem, ext = os.path.splitext(target_name)
                    target_name = f'{stem}-{int(time.time())}{ext}'
                    target_path = ROOT / target_name

            optimize_image(p, target_path, max_side)

            dest_orig = ORIGINALS / orig_name
            if dest_orig.exists():
                dest_orig = ORIGINALS / f'{p.stem}-{int(time.time())}{p.suffix}'
            shutil.move(str(p), str(dest_orig))

        new_hashes[target_name] = sha256(target_path)

    final_images = [
        p for p in ROOT.iterdir()
        if p.is_file() and p.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp'}
        and not p.name.startswith('.')
    ]

    groups = {k: [] for k in ['hero', *CATEGORY_ORDER]}
    cities = {c: [] for c in CITY_KEYS}
    other = []

    for p in final_images:
        name = p.name
        lower = name.lower()
        meta = (git_commit_time(p), natural_score(name), name)

        city_match = False
        for c in CITY_KEYS:
            if lower.startswith(c + '-') or lower.startswith(c + '.'):
                cities[c].append(meta)
                city_match = True
                break
        if city_match:
            continue

        if lower.startswith('hero') or '4599' in lower:
            groups['hero'].append(meta)
        elif lower.startswith('wet') or any(k in lower for k in ['wet', 'mokr', 'fasad', 'utepl']):
            groups['wet'].append(meta)
        elif lower.startswith('rope') or any(k in lower for k in ['rope', 'verev', 'alpin']):
            groups['rope'].append(meta)
        elif lower.startswith('spray') or any(k in lower for k in ['spray', 'apparat', 'airless']):
            groups['spray'].append(meta)
        elif lower.startswith('lift') or any(k in lower for k in ['lift', 'avtovysh', 'genie', 'sinoboom']):
            groups['lift'].append(meta)
        elif lower.startswith('story'):
            groups['story'].append(meta)
        elif lower.startswith('work'):
            groups['work'].append(meta)
        else:
            other.append(meta)

    def sorted_names(metas):
        metas.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
        return [t[2] for t in metas]

    assigned = {}
    for role in ['hero', 'wet', 'rope', 'spray', 'lift', 'story']:
        names = sorted_names(groups[role])
        if names:
            assigned[role] = names[0]

    cities_out = {}
    for c in CITY_KEYS:
        names = sorted_names(cities[c])
        if names:
            cities_out[c] = names

    works = []
    for cat in ['wet', 'rope', 'spray', 'lift', 'story', 'work']:
        works.extend(sorted_names(groups[cat]))
    works.extend(sorted_names(other))

    hero_slides = []
    if assigned.get('hero'):
        hero_slides.append(assigned['hero'])
    for role in ['wet', 'rope', 'spray', 'lift', 'story']:
        if assigned.get(role) and assigned[role] not in hero_slides:
            hero_slides.append(assigned[role])
    for c in CITY_KEYS:
        if cities_out.get(c):
            for f in cities_out[c][:1]:
                if f not in hero_slides:
                    hero_slides.append(f)
    for f in works:
        if f not in hero_slides:
            hero_slides.append(f)
    hero_slides = hero_slides[:8]

    manifest = {
        'generatedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'assigned': assigned,
        'cities': cities_out,
        'works': works,
        'heroSlides': hero_slides,
        'allImages': [p.name for p in final_images],
        'hashes': new_hashes
    }

    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Processed. Total images: {len(final_images)}, works: {len(works)}')

if __name__ == '__main__':
    main()
