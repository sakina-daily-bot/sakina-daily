#!/usr/bin/env python3
"""Sakina daily Short generator.

Picks the next passage from passages.json (rotating), fetches the uthmani
text and per-ayah recitation audio from the free AlQuran Cloud API, builds a
1080x1920 Short with ffmpeg (ASS subtitles, Amiri font), and writes
out/short.mp4 + out/meta.json (title/description/tags).

Rules baked in (Sakina channel):
- Only approved, Content-ID-clean reciters: Abu Bakr al-Shatri (ar.shaatree)
  and Ayman Swaid (ar.aymanswoaid). Never al-Minshawi, never the I-Media
  "Akram" recording.
- Verse text verbatim (uthmani) with the source (surah + ayah numbers).
- No AI mention anywhere in title/description.
- Lots of hashtags.
"""
import json
import os
import pathlib
import random
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
OUT = ROOT / "out"
WORK = ROOT / "work"

RECITERS = ["ar.shaatree", "ar.aymanswoaid"]
RECITER_NAMES = {
    "ar.shaatree": "أبو بكر الشاطري",
    "ar.aymanswoaid": "أيمن سويد",
}
FONTS = ROOT / "fonts"
AMIRI_URLS = {
    "Amiri-Regular.ttf":
        "https://raw.githubusercontent.com/google/fonts/main/ofl/amiri/Amiri-Regular.ttf",
    "Amiri-Bold.ttf":
        "https://raw.githubusercontent.com/google/fonts/main/ofl/amiri/Amiri-Bold.ttf",
}


def ensure_fonts():
    """Keep Amiri next to the script and hand it to libass via fontsdir.

    The runner's fontconfig does not always pick up the downloaded font, and
    when it does not, libass draws empty boxes: the video ends up as a silent
    green screen. Passing fontsdir to the ass filter removes that dependency.
    """
    FONTS.mkdir(exist_ok=True)
    for name, url in AMIRI_URLS.items():
        f = FONTS / name
        if f.exists() and f.stat().st_size > 20000:
            continue
        try:
            download(url, f)
            print("font ok:", name, f.stat().st_size)
        except Exception as e:
            print("font download failed:", name, e)
    if not (FONTS / "Amiri-Regular.ttf").exists():
        raise SystemExit("Amiri font missing - refusing to render an empty video")

BISMILLAH = "بِسْمِ ٱللَّهِ ٱلرَّحْمَٰنِ ٱلرَّحِيمِ"
GAP = 0.35          # silence between ayahs, seconds
INTRO = 0.8         # silence before the first ayah
TAIL = 4.2          # silence after the last ayah (room for the subscribe line)
SUBSCRIBE = "اشترك في القناة ليصلك كل يوم"   # explicit ask, one short sentence

AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


def ar_num(n):
    return str(n).translate(AR_DIGITS)


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "sakina-pipeline/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "sakina-pipeline/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        f.write(r.read())


def run(cmd):
    print("+", " ".join(str(c) for c in cmd[:6]), "...")
    subprocess.run([str(c) for c in cmd], check=True)


def duration_of(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True)
    return float(out.stdout.strip())


def fetch_passage(p):
    """Return (surah_name, [(numberInSurah, text)], [(numberInSurah, audio_path)])."""
    data = get_json(
        f"https://api.alquran.cloud/v1/surah/{p['surah']}/quran-uthmani")["data"]
    # The API name carries a "سُورَةُ " prefix; strip it so "سورة X" never doubles.
    name = data["name"].removeprefix("سُورَةُ ").strip()
    ayahs = [a for a in data["ayahs"]
             if p["from"] <= a["numberInSurah"] <= p["to"]]
    if not ayahs:
        raise RuntimeError(f"no ayahs for {p}")
    # Strip the bismillah prefix the uthmani edition bakes into ayah 1
    # (except al-Fatiha, where it IS ayah 1, and at-Tawbah, which has none).
    if p["surah"] not in (1, 9) and ayahs[0]["numberInSurah"] == 1 \
            and ayahs[0]["text"].startswith(BISMILLAH):
        ayahs[0]["text"] = ayahs[0]["text"][len(BISMILLAH):].strip()
    return name, ayahs


def fetch_audio(surah, ayah_num, reciter, dest):
    data = get_json(
        f"https://api.alquran.cloud/v1/ayah/{surah}:{ayah_num}/{reciter}")["data"]
    url = data.get("audio") or (data.get("audioSecondary") or [None])[0]
    if not url:
        raise RuntimeError(f"no audio for {surah}:{ayah_num} {reciter}")
    download(url, dest)


def make_audio(ayah_audio_paths):
    """Concat ayahs with gaps into one m4a; return (path, [start,end] per ayah)."""
    segs = []
    wavs = []
    for i, mp3 in enumerate(ayah_audio_paths):
        wav = WORK / f"ayah_{i}.wav"
        run(["ffmpeg", "-y", "-v", "error", "-i", mp3,
             "-ar", "48000", "-ac", "1", wav])
        wavs.append(wav)
        segs.append(duration_of(wav))

    silence = WORK / "silence.wav"
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "anullsrc=r=48000:cl=mono", "-t", str(GAP), silence])

    lst = WORK / "concat.txt"
    times = []
    t = INTRO
    with open(lst, "w") as f:
        for i, wav in enumerate(wavs):
            f.write(f"file '{wav}'\n")
            times.append((t, t + segs[i]))
            t += segs[i]
            if i < len(wavs) - 1:
                f.write(f"file '{silence}'\n")
                t += GAP
    total = t + TAIL

    intro = WORK / "intro.wav"
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "anullsrc=r=48000:cl=mono", "-t", str(INTRO), intro])
    with open(lst, "w") as f:
        f.write(f"file '{intro}'\n")
        for i, wav in enumerate(wavs):
            f.write(f"file '{wav}'\n")
            if i < len(wavs) - 1:
                f.write(f"file '{silence}'\n")

    audio = WORK / "audio.m4a"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", lst, "-c:a", "aac", "-b:a", "128k", audio])
    return audio, times, total


def ass_escape(text):
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def ts(t):
    h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def make_ass(surah_name, passage, ayahs, times, total, path):
    header = f"سورة {surah_name} ﴿ {ar_num(passage['from'])}"
    if passage["to"] != passage["from"]:
        header += f" - {ar_num(passage['to'])}"
    header += " ﴾"
    ref = f"سورة {surah_name}، الآية {ar_num(passage['from'])}"
    if passage["to"] != passage["from"]:
        ref = f"سورة {surah_name}، الآيات {ar_num(passage['from'])} - {ar_num(passage['to'])}"
    events = [
        f"Dialogue: 0,0:00:00.00,{ts(total)},Head,,0,0,0,,{ass_escape(header)}",
        f"Dialogue: 0,0:00:00.00,{ts(max(0.0, total - 3.6))},Ref,,0,0,0,,{{\\an5\\pos(540,1450)}}{ass_escape(ref)}",
        f"Dialogue: 0,0:00:00.00,{ts(total)},Foot,,0,0,0,,سكينة",
        # Explicit subscribe ask on the last screen, after the recitation ends.
        f"Dialogue: 0,{ts(max(0.0, total - 3.6))},{ts(total)},Sub,,0,0,0,,{ass_escape(SUBSCRIBE)}",
    ]
    for ayah, (start, end) in zip(ayahs, times):
        txt = f"{ayah['text']} ﴿{ar_num(ayah['numberInSurah'])}﴾"
        events.append(
            f"Dialogue: 0,{ts(start)},{ts(end + 0.1)},Main,,0,0,0,,{ass_escape(txt)}")
    path.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,Amiri,112,&H00FFFFFF,&H00FFFFFF,&H80000000,&H80000000,0,0,0,0,100,100,0,0,1,5,1,5,64,64,0,1
Style: Head,Amiri,58,&H00C8D8E6,&H00FFFFFF,&H80000000,&H80000000,0,0,0,0,100,100,0,0,1,3,0,8,60,60,150,1
Style: Ref,Amiri,46,&H00A8D0E0,&H00FFFFFF,&H80000000,&H80000000,0,0,0,0,100,100,0,0,1,3,0,2,60,60,250,1
Style: Foot,Amiri,40,&H00B4B4B4,&H00FFFFFF,&H80000000,&H80000000,0,0,0,0,100,100,0,0,1,3,0,2,60,60,140,1
Style: Sub,Amiri,72,&H00FFFFFF,&H00FFFFFF,&H00241407,&H80241407,1,0,0,0,100,100,0,0,1,4,2,2,60,60,330,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(events) + "\n", encoding="utf-8")


def get_background(total):
    """Return ffmpeg input args for the background video."""
    key = os.environ.get("PIXABAY_API_KEY")
    if key:
        try:
            q = random.choice(["nature", "ocean", "clouds", "forest", "night sky"])
            d = get_json("https://pixabay.com/api/videos/"
                         f"?key={key}&q={q}&orientation=vertical"
                         "&safesearch=true&per_page=20")
            hits = d.get("hits") or []
            if hits:
                hit = random.choice(hits)
                vids = hit["videos"]
                pick = vids.get("large") or vids.get("medium") or vids.get("small")
                bg = WORK / "bg.mp4"
                download(pick["url"], bg)
                return ["-stream_loop", "-1", "-i", bg], True
        except Exception as e:
            print("pixabay failed, using generated background:", e)
    return ["-f", "lavfi", "-i",
            f"gradients=s=1080x1920:c0=0x0B3D2E:c1=0x071A24:speed=0.015:duration={total + 1}"], False


def compose(bg_args, ass_path, audio, total, out_mp4):
    run(["ffmpeg", "-y", "-v", "error", *bg_args, "-i", audio,
         "-filter_complex",
         "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
         "crop=1080:1920,fps=30,format=yuv420p,"
         "drawbox=x=36:y=36:w=1008:h=1848:color=0xC8A86B@0.45:t=3,"
         f"ass={ass_path}:fontsdir={FONTS}[v]",
         "-map", "[v]", "-map", "1:a",
         "-t", f"{total:.2f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
         "-c:a", "copy", "-movflags", "+faststart", out_mp4])


def gemini_meta(surah_name, passage, text_block):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    import requests
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    prompt = (
        "اكتب عنواناً ووصفاً قصيراً لفيديو يوتيوب شورتس لتلاوة قرآنية.\n"
        f"المقطع: سورة {surah_name}، الآيات {passage['from']}-{passage['to']}.\n"
        f"النص: {text_block[:600]}\n"
        "القواعد: عنوان مؤثر قصير بالعربية مع إيموجي واحد، وصف من سطرين، "
        "بدون ذكر الذكاء الاصطناعي نهائياً، وبدون هاشتاجات (نضيفها نحن).\n"
        "أعطِ الناتج بصيغة JSON: {\"title\": \"...\", \"description\": \"...\"}")
    try:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            params={"key": key},
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=60)
        txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        txt = txt.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        d = json.loads(txt)
        if d.get("title") and d.get("description"):
            return d
    except Exception as e:
        print("gemini failed, using template:", e)
    return None


HOOKS = {
    1: "نقرأها في كل صلاة… فهل وقفنا مرة عند معناها؟",
    112: "أربع آيات تلخّص التوحيد كله… اسمعها بقلب حاضر.",
    113: "قبل ما تنام… اقرأها بيقين، فهي حصنك.",
    114: "كل ما تلجأ إلى الله، تلجأ إليه وحده… اسمعها بهدوء.",
    103: "الوقت رأس مالك… ثلاث آيات تكفي لتغيّر نظرتك.",
    108: "عطاء بلا حدود… اسمع الآيات واتركها تطمئن قلبك.",
    97: "ليلة واحدة تغيّر كل شيء… اسمعها بهدوء.",
    17: "متى آخر مرة قلت لوالديك كلمة طيبة؟",
    31: "وصية أب لابنه… اسمعها كأنها لك.",
}
DEFAULT_HOOK = "اقرأ الآية بهدوء مرة واحدة… واتركها تعمل في قلبك."


def build_meta(surah_name, passage, ayahs, reciter, pixabay_used):
    """Title/description.

    The title is always the plain template: on this channel the familiar-surah
    title is what earns views, and a model-written title drifted away from it.
    The description opens with a hook question, the pattern of the channel's
    best video (بِرُّ الوالدين, 62 likes / 1,190 views).
    """
    rng = f"{ar_num(passage['from'])}" if passage["to"] == passage["from"] \
        else f"{ar_num(passage['from'])}-{ar_num(passage['to'])}"
    title = f"تلاوة هادئة من سورة {surah_name} 🌙"
    hook = HOOKS.get(passage["surah"], DEFAULT_HOOK)
    desc = f"{hook}\n\nتلاوة خاشعة من سورة {surah_name}، الآيات {rng}."
    # Surah/ayah citation only: the verse source stays, the reciter's name and
    # the audio API are not written into the description.
    source = f"📖 سورة {surah_name} — الآيات {rng}"
    bg_line = "🎬 الخلفية: Pixabay" if pixabay_used else ""
    tags = ["قرآن", "تلاوة", "سكينة", "قرآن كريم", "اذكار", "استغفار",
            "quran", "recitation", "islam", "shorts", f"سورة {surah_name}"]
    hashtags = " ".join("#" + t.replace(" ", "_") for t in tags)
    description = "\n".join(x for x in [desc, "", source, bg_line, "", hashtags] if x != "")
    return {"title": title, "description": description, "tags": tags,
            "categoryId": "27"}


def main():
    ensure_fonts()
    OUT.mkdir(exist_ok=True)
    WORK.mkdir(exist_ok=True)
    passages = json.loads((ROOT / "passages.json").read_text())
    state = json.loads((ROOT / "state.json").read_text())
    passage = passages[state["passage_index"] % len(passages)]
    reciter = RECITERS[state.get("reciter_toggle", 0) % len(RECITERS)]
    print("passage:", passage, "reciter:", reciter)

    surah_name, ayahs = fetch_passage(passage)
    for i, a in enumerate(ayahs):
        mp3 = WORK / f"ayah_{i}.mp3"
        try:
            fetch_audio(passage["surah"], a["numberInSurah"], reciter, mp3)
        except Exception as e:
            alt = [r for r in RECITERS if r != reciter][0]
            print(f"audio failed for {reciter} ({e}); trying {alt}")
            fetch_audio(passage["surah"], a["numberInSurah"], alt, mp3)
            reciter = alt

    audio, times, total = make_audio([WORK / f"ayah_{i}.mp3" for i in range(len(ayahs))])
    ass_path = WORK / "subs.ass"
    make_ass(surah_name, passage, ayahs, times, total, ass_path)
    bg_args, pixabay_used = get_background(total)
    out_mp4 = OUT / "short.mp4"
    compose(bg_args, ass_path, audio, total, out_mp4)

    meta = build_meta(surah_name, passage, ayahs, reciter, pixabay_used)
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    print("duration:", total, "title:", meta["title"])

    state["passage_index"] = state["passage_index"] + 1
    state["reciter_toggle"] = state.get("reciter_toggle", 0) + 1
    (ROOT / "state.json").write_text(json.dumps(state, indent=2))
    print("done:", out_mp4)


if __name__ == "__main__":
    sys.exit(main())
