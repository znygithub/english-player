#!/usr/bin/env python3
"""
Align existing proofread .ass + .ass.segments.json subtitle timestamps to true
spoken audio using mlx-whisper word-level timestamps.

Preserves 100% of text_en, text_zh, auto_show, and ASS styling — only snaps
start/end timestamps to exact spoken word boundaries to eliminate CEA-608 lag.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

WORD_RE = re.compile(r"[a-z0-9]+")


def norm_words(text: str) -> list[str]:
    # Normalize contractions cleanly ("don't" -> "dont", "4-doors" -> "4", "doors")
    s = text.lower().replace("'", "").replace("\u2019", "")
    return WORD_RE.findall(s)


def fmt_ass_ts(sec: float) -> str:
    cs = int(round(max(0.0, sec) * 100))
    h = cs // 360000
    m = (cs % 360000) // 6000
    s = (cs % 6000) // 100
    c = cs % 100
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def word_sim(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if len(a) >= 4 and len(b) >= 4 and (a.startswith(b[:4]) or b.startswith(a[:4])):
        return 0.65
    return 0.0


def match_cue_to_words(
    cue_words: list[str],
    orig_start: float,
    orig_end: float,
    whisper_words: list[dict],
    w_norms: list[str],
    cursor: int,
) -> tuple[float, float, int, float] | None:
    """Find best monotonic span in whisper_words matching cue_words near [orig_start, orig_end]."""
    m = len(cue_words)
    if m == 0 or not whisper_words:
        return None

    # Local time search window: CEA-608 can lag up to ~4.5s behind speech or lead by ~1.5s
    t_lo = orig_start - 4.8
    t_hi = orig_end + 2.2

    # Find index bounds around cursor & time window
    n = len(whisper_words)
    lo = max(0, cursor - 4)
    while lo < n and whisper_words[lo]["e"] < t_lo:
        lo += 1
    # Also allow backtracking a bit if cursor jumped ahead slightly
    while lo > 0 and whisper_words[lo - 1]["s"] >= t_lo and lo > cursor - 18:
        lo -= 1

    hi = lo
    while hi < n and whisper_words[hi]["s"] <= t_hi:
        hi += 1
    if lo >= hi:
        return None

    best = None  # (score, span_start, span_end, next_cursor, ratio)
    max_span = min(hi - lo, max(m + 4, int(m * 1.7) + 2))

    for i in range(lo, hi):
        # Quick anchor check: first or second cue word should match near i
        if m >= 2:
            if word_sim(cue_words[0], w_norms[i]) < 0.6 and (
                i + 1 >= hi or word_sim(cue_words[0], w_norms[i + 1]) < 0.6
            ) and word_sim(cue_words[1], w_norms[i]) < 0.6:
                continue
        else:
            if word_sim(cue_words[0], w_norms[i]) < 0.9:
                continue

        # Greedy order-preserving alignment starting at i
        wi = i
        matched_w = 0.0
        first_hit = -1
        last_hit = -1
        span_limit = min(hi, i + max_span)
        for cw in cue_words:
            # Look ahead up to 3 whisper words for cw
            found = -1
            found_sc = 0.0
            for k in range(wi, min(span_limit, wi + 4)):
                sc = word_sim(cw, w_norms[k])
                if sc > found_sc:
                    found_sc = sc
                    found = k
                    if sc >= 1.0:
                        break
            if found >= 0 and found_sc >= 0.6:
                matched_w += found_sc
                if first_hit < 0:
                    first_hit = found
                last_hit = found
                wi = found + 1

        if first_hit < 0 or last_hit < 0:
            continue

        ratio = matched_w / m
        min_req = 0.95 if m == 1 else (0.72 if m == 2 else 0.55)
        if ratio < min_req:
            continue

        sp_s = whisper_words[first_hit]["s"]
        sp_e = whisper_words[last_hit]["e"]
        # Sanity: matched span duration shouldn't be absurdly long for short cue
        if (sp_e - sp_s) > max(7.0, (orig_end - orig_start) * 2.2 + 3.0):
            continue

        # Prefer higher word match ratio, slight preference for expected CEA-608 lag (-0.5s) and proximity
        delta = sp_s - orig_start
        # Penalize positive shift (speech AFTER subtitle) more than negative shift (speech BEFORE laggy subtitle)
        dist_pen = abs(delta + 0.45) * 0.035 + (max(0.0, delta - 0.5) * 0.08)
        # Penalize extra skipped words inside span
        span_len = last_hit - first_hit + 1
        compact_pen = max(0, span_len - m) * 0.025
        score = ratio - dist_pen - compact_pen

        if best is None or score > best[0]:
            best = (score, sp_s, sp_e, last_hit + 1, ratio)

    if best is None:
        return None
    return (best[1], best[2], best[3], best[4])


def align_sentences(sentences: list[dict], whisper_words: list[dict]) -> tuple[list[dict], dict]:
    w_norms = [norm_words(w["w"])[0] if norm_words(w["w"]) else "" for w in whisper_words]
    # Filter empty norm tokens while keeping parallel arrays aligned
    clean_w = []
    clean_n = []
    for w, nw in zip(whisper_words, w_norms):
        if nw:
            clean_w.append(w)
            clean_n.append(nw)
    whisper_words = clean_w
    w_norms = clean_n

    n = len(sentences)
    raw_aligned: list[tuple[float, float] | None] = [None] * n
    offsets: list[float | None] = [None] * n

    cursor = 0
    matched_count = 0
    for idx, s in enumerate(sentences):
        cwords = norm_words(s.get("text_en", ""))
        m = match_cue_to_words(cwords, s["start"], s["end"], whisper_words, w_norms, cursor)
        if m is not None:
            sp_s, sp_e, next_cur, _ = m
            raw_aligned[idx] = (sp_s, sp_e)
            offsets[idx] = sp_s - s["start"]
            cursor = next_cur
            matched_count += 1

    # Build final monotonic timestamps with tiny lead-in (0.08s) and tail (0.14s)
    out = []
    deltas = []
    for idx, s in enumerate(sentences):
        ns = dict(s)
        if raw_aligned[idx] is not None:
            sp_s, sp_e = raw_aligned[idx]
            new_s = max(0.0, sp_s - 0.08)
            new_e = max(new_s + 0.35, sp_e + 0.14)
        else:
            # Interpolate local offset from nearby matched cues (clamped to [-2.5, +0.6])
            near = [offsets[j] for j in range(max(0, idx - 4), min(n, idx + 5)) if offsets[j] is not None]
            med_off = statistics.median(near) if near else 0.0
            med_off = max(-2.5, min(0.6, med_off))
            new_s = max(0.0, s["start"] + med_off)
            new_e = max(new_s + 0.35, s["end"] + med_off)

        deltas.append(new_s - s["start"])
        ns["start"] = round(new_s, 3)
        ns["end"] = round(new_e, 3)
        out.append(ns)

    # Enforce strict non-overlapping monotonicity
    for i in range(1, len(out)):
        if out[i]["start"] < out[i - 1]["end"]:
            mid = round((out[i - 1]["end"] + out[i]["start"]) / 2.0, 3)
            # Only trim previous end if previous still has >= 0.30s
            if mid - out[i - 1]["start"] >= 0.30 and out[i]["end"] - mid >= 0.30:
                out[i - 1]["end"] = mid
                out[i]["start"] = mid
            else:
                out[i - 1]["end"] = min(out[i - 1]["end"], max(out[i - 1]["start"] + 0.25, out[i]["start"]))
                if out[i]["start"] < out[i - 1]["end"]:
                    out[i]["start"] = out[i - 1]["end"]
                if out[i]["end"] <= out[i]["start"] + 0.25:
                    out[i]["end"] = round(out[i]["start"] + 0.35, 3)

    abs_d = [abs(d) for d in deltas]
    stats = {
        "total": n,
        "matched": matched_count,
        "match_pct": round(100.0 * matched_count / max(1, n), 1),
        "median_shift": round(statistics.median(deltas), 3) if deltas else 0.0,
        "gt_05s": sum(1 for d in abs_d if d >= 0.5),
        "gt_10s": sum(1 for d in abs_d if d >= 1.0),
        "gt_20s": sum(1 for d in abs_d if d >= 2.0),
        "max_shift": round(max(abs_d), 3) if abs_d else 0.0,
    }
    return out, stats


def rewrite_ass(ass_path: Path, sentences: list[dict]) -> None:
    lines = ass_path.read_text(encoding="utf-8").splitlines()
    header = []
    for ln in lines:
        if ln.startswith("Dialogue:"):
            break
        header.append(ln)
    out_lines = list(header)
    for s in sentences:
        en = s.get("text_en", "")
        zh = s.get("text_zh", "")
        text = f"{en}\\N{{\\fnHiragino Sans GB\\fs34\\c&H009CE4FF&}}{zh}" if zh else en
        out_lines.append(f"Dialogue: 0,{fmt_ass_ts(s['start'])},{fmt_ass_ts(s['end'])},Default,,0,0,0,,{text}")
    ass_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


def transcribe_video(video_path: Path, model_repo: str) -> list[dict]:
    import sys
    # Avoid local tools/coverage.py shadowing third-party `coverage` imported by numba
    script_dir = str(Path(__file__).resolve().parent)
    sys.path = [p for p in sys.path if Path(p).resolve() != Path(script_dir)]
    import mlx_whisper

    with tempfile.TemporaryDirectory() as td:
        wav_path = Path(td) / "audio.wav"
        subprocess.check_call([
            "ffmpeg", "-v", "error", "-y", "-i", str(video_path),
            "-vn", "-ac", "1", "-ar", "16000", str(wav_path),
        ])
        res = mlx_whisper.transcribe(
            str(wav_path),
            path_or_hf_repo=model_repo,
            word_timestamps=True,
            condition_on_previous_text=False,
        )
    words = []
    for seg in res.get("segments", []):
        for w in seg.get("words", []):
            words.append({
                "w": w["word"].strip(),
                "s": round(float(w["start"]), 3),
                "e": round(float(w["end"]), 3),
            })
    return words


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--library", required=True, help="Path to library JSON")
    ap.add_argument("--episodes", default="", help="Comma-separated episode numbers, e.g. 1 or 2,3,4 (empty=all)")
    ap.add_argument("--model", default="mlx-community/whisper-small.en-mlx")
    ap.add_argument("--words-json", default="", help="Optional precomputed words JSON (for single episode)")
    args = ap.parse_args()

    lib_path = Path(args.library)
    lib = json.loads(lib_path.read_text(encoding="utf-8"))
    vdir = Path(lib["video_dir"])
    adir = Path(lib["ass_dir"])
    want = {int(x.strip()) for x in args.episodes.split(",") if x.strip()} if args.episodes else None

    for ep in lib["episodes"]:
        num = int(ep["num"])
        if want is not None and num not in want:
            continue
        t0 = time.time()
        video_path = vdir / ep["video"]
        ass_path = adir / ep["ass"]
        seg_path = Path(str(ass_path) + ".segments.json")
        data = json.loads(seg_path.read_text(encoding="utf-8"))
        sents = data["sentences"]

        if args.words_json and want and len(want) == 1:
            words = json.loads(Path(args.words_json).read_text(encoding="utf-8"))
        else:
            words = transcribe_video(video_path, args.model)

        aligned, st = align_sentences(sents, words)
        data["sentences"] = aligned
        seg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        rewrite_ass(ass_path, aligned)
        dt = time.time() - t0
        print(
            f"E{num:02d}: matched={st['matched']}/{st['total']} ({st['match_pct']}%) | "
            f"med={st['median_shift']:+.2f}s | >0.5s:{st['gt_05s']} >1s:{st['gt_10s']} >2s:{st['gt_20s']} "
            f"max={st['max_shift']:.2f}s ({dt:.1f}s)",
            flush=True,
        )

    lib_path.touch()


if __name__ == "__main__":
    main()
