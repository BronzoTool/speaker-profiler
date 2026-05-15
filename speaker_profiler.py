#!/usr/bin/env python3
"""
speaker-profiler -- Stylistic profiling from Scriba transcripts for Avatar.

Reads Scriba voiceprints + transcript JSONs, computes spoken-interaction
metrics (turn length, speech rate, question ratio, dominance, pauses,
lexical diversity), builds a living speaker profile, and suggests
enrichment conditions for `scriba enroll`.

Methodology informed by the `corpus-stylistic-analysis` skill and the
output structure modelled on `06_profilo_stilistico.md` (ZBronzo project).

Commands:
  speaker-profiler list-speakers              List enrolled speakers
  speaker-profiler build-profile <id>         Build profile from a transcript
           [--transcript <path.json>]
           [--label <label>]
  speaker-profiler suggest-conditions <id>    Suggest enroll conditions
  speaker-profiler status [<id>]             Show profiling status
  speaker-profiler unify <old_id> <new_id>    Merge one speaker into another
           [--yes]
"""

__version__ = "0.1.1"

import argparse
import os
import re
import sys
from pathlib import Path

from shared import (
    json_output, json_error, read_json, write_json_safe, load_env,
)
from voiceprint_store import VoiceprintStore

# --- GOP integration ---
_GOP_DIR = str(Path(__file__).resolve().parent)
try:
    from gop.engine import wrap_safe
    _gop_cluster = None
    def _gop_out(data):
        global _gop_cluster
        if _gop_cluster:
            data = wrap_safe(data, _gop_cluster, _GOP_DIR)
        json_output(data)
except ImportError:
    wrap_safe = None
    _gop_cluster = None
    def _gop_out(data):
        json_output(data)

SPEAKER_PROFILER_DIR = Path.home() / ".speaker_profiler"
CONFIG_DIR = SPEAKER_PROFILER_DIR / "config"
VOICEPRINT_PATH = CONFIG_DIR / "scriba_voiceprints.json"
PROFILES_PATH = CONFIG_DIR / "speaker_profiles.json"


# ── helpers ─────────────────────────────────────────────────────────

def _load_voiceprints():
    """Return {speaker_id: {...}} or empty dict."""
    return read_json(VOICEPRINT_PATH, default={"speakers": {}})["speakers"]


def _load_profiles():
    """Return full profiles dict or fresh skeleton."""
    return read_json(PROFILES_PATH, default={"profiles": {}, "unified": {}})


def _save_profiles(data):
    write_json_safe(PROFILES_PATH, data)


def _lexical_diversity(words):
    """Type-token ratio."""
    if not words:
        return 0.0
    return len(set(words)) / len(words)


# ── metric computation ──────────────────────────────────────────────

def _compute_metrics(segments, speaker_id, total_duration_s):
    """Derive spoken-interaction metrics for a speaker from segments."""
    own = [s for s in segments if s.get("speaker") == speaker_id]
    if not own:
        return None

    total_words = 0
    question_count = 0
    own_duration_s = 0.0
    all_words = []

    for s in own:
        text = s.get("text", "")
        words = text.split()
        total_words += len(words)
        own_duration_s += s.get("end", 0) - s.get("start", 0)
        all_words.extend(words)
        if text.strip().endswith("?"):
            question_count += 1

    n = len(own)

    # pauses between this speaker's consecutive turns
    own_sorted = sorted(own, key=lambda x: x["start"])
    pauses = []
    for i in range(1, len(own_sorted)):
        gap = own_sorted[i]["start"] - own_sorted[i - 1]["end"]
        if gap > 0:
            pauses.append(gap)

    # interaction: turn changes within 2s of silence
    interaction_count = 0
    s_sorted = sorted(segments, key=lambda x: x["start"])
    for i in range(1, len(s_sorted)):
        gap = s_sorted[i]["start"] - s_sorted[i - 1]["end"]
        if 0 < gap <= 2.0:
            prev_sp = s_sorted[i - 1].get("speaker")
            curr_sp = s_sorted[i].get("speaker")
            if prev_sp != curr_sp and speaker_id in (prev_sp, curr_sp):
                interaction_count += 1

    speech_rate = (total_words / (own_duration_s / 60)) if own_duration_s > 0 else 0.0
    dominance = (own_duration_s / total_duration_s * 100) if total_duration_s > 0 else 0.0

    return {
        "n_turns": n,
        "total_words": total_words,
        "avg_turn_words": round(total_words / n, 1),
        "speech_rate_wpm": round(speech_rate, 1),
        "question_ratio": round(question_count / n, 3) if n else 0.0,
        "avg_pause_s": round(sum(pauses) / len(pauses), 1) if pauses else None,
        "dominance_pct": round(dominance, 1),
        "interaction_count": interaction_count,
        "lexical_diversity": round(_lexical_diversity([w.lower() for w in all_words]), 3),
    }


# ── condition suggestion ────────────────────────────────────────────

def _suggest_conditions(voiceprint_conditions, metrics):
    """Generate new condition tags from metrics + existing voiceprint conditions."""
    suggestions = set()

    if not metrics:
        return list(suggestions)

    # from voiceprints: deduplicate existing tags
    existing = set()
    for conds in voiceprint_conditions:
        existing.update(conds)

    # from metrics
    if metrics.get("speech_rate_wpm", 0) > 160:
        suggestions.add("veloce")
    elif metrics.get("speech_rate_wpm", 0) < 100:
        suggestions.add("lento")

    if metrics.get("dominance_pct", 0) > 60:
        suggestions.add("dominante")
    elif metrics.get("dominance_pct", 0) < 25:
        suggestions.add("ascolto")

    if metrics.get("question_ratio", 0) > 0.3:
        suggestions.add("domande_frequenti")

    if metrics.get("avg_turn_words", 0) > 60:
        suggestions.add("monologo")
    elif metrics.get("avg_turn_words", 0) < 12:
        suggestions.add("botta_e_risposta")

    if metrics.get("interaction_count", 0) > 10:
        suggestions.add("interattivo")

    # return only tags not already in voiceprint
    return sorted(suggestions - existing)


# ── commands ────────────────────────────────────────────────────────

def cmd_list_speakers(_args):
    """List enrolled speakers from voiceprints."""
    global _gop_cluster; _gop_cluster = "sp_speakers"
    vp = _load_voiceprints()
    result = []
    for sid, data in vp.items():
        result.append({
            "speaker_id": sid,
            "name": data.get("name", sid),
            "n_samples": len(data.get("samples", [])),
            "conditions": list(set(
                c for s in data.get("samples", [])
                for c in s.get("conditions", [])
            )),
        })
    _gop_out({"speakers": result})


def cmd_status(args):
    """Show profiling status for one or all speakers."""
    global _gop_cluster; _gop_cluster = "sp_speakers"
    vp = _load_voiceprints()
    profiles = _load_profiles()

    speakers = [args.speaker_id] if args.speaker_id else list(vp.keys())
    result = []

    for sid in speakers:
        vp_data = vp.get(sid)
        pf_data = profiles["profiles"].get(sid)
        result.append({
            "speaker_id": sid,
            "name": vp_data.get("name", sid) if vp_data else sid,
            "enrolled": vp_data is not None,
            "n_samples": len(vp_data.get("samples", [])) if vp_data else 0,
            "profiles_built": len(pf_data.get("entries", [])) if pf_data else 0,
            "has_metrics": bool(pf_data.get("metrics")) if pf_data else False,
            "suggested_conditions": pf_data.get("suggested_conditions", []) if pf_data else [],
        })

    _gop_out({"speakers": result})


def cmd_build_profile(args):
    """Build a speaker profile from a Scriba transcript JSON."""
    global _gop_cluster; _gop_cluster = "sp_analyze"
    vp = _load_voiceprints()
    if args.speaker_id not in vp:
        json_error(f"Speaker '{args.speaker_id}' not found in voiceprints")

    transcript_path = Path(args.transcript)
    if not transcript_path.exists():
        json_error(f"Transcript not found: {args.transcript}")

    transcript = read_json(transcript_path)
    if not transcript:
        json_error(f"Failed to read transcript: {args.transcript}")

    segments = transcript.get("segments", [])
    if not segments:
        json_error("Transcript has no segments")

    duration = transcript.get("duration_s", 0)
    label = args.label or transcript_path.stem

    match_label = args.speaker_label or args.speaker_id
    metrics = _compute_metrics(segments, match_label, duration)
    if metrics is None:
        json_error(f"No segments found for speaker '{match_label}' in this transcript")

    # suggest conditions from voiceprint + metrics
    vp_conditions = [s.get("conditions", []) for s in vp[args.speaker_id].get("samples", [])]
    suggested = _suggest_conditions(vp_conditions, metrics)

    profiles = _load_profiles()
    if args.speaker_id not in profiles["profiles"]:
        profiles["profiles"][args.speaker_id] = {
            "voiceprint_name": vp[args.speaker_id].get("name", args.speaker_id),
            "entries": [],
            "metrics": {},
            "suggested_conditions": [],
        }

    pf = profiles["profiles"][args.speaker_id]
    entry = {
        "source": str(transcript_path),
        "label": label,
        "duration_s": duration,
        "n_segments": len(segments),
        "metrics": metrics,
    }
    pf["entries"].append(entry)

    # aggregate metrics (latest wins for now; future: average across entries)
    pf["metrics"] = metrics
    pf["suggested_conditions"] = suggested

    _save_profiles(profiles)

    # Auto-enrich: write suggested conditions to Scriba voiceprint
    if getattr(args, 'auto_enrich', False) and suggested:
        vps = VoiceprintStore()
        vps.set_pending_conditions(args.speaker_id, suggested)

    _gop_out({
        "speaker_id": args.speaker_id,
        "label": label,
        "metrics": metrics,
        "suggested_conditions": suggested,
        "profiles_count": len(pf["entries"]),
    })


def cmd_suggest_conditions(args):
    """Show/suggest enrichment conditions for scriba enroll."""
    global _gop_cluster; _gop_cluster = "sp_analyze"
    vp = _load_voiceprints()
    if args.speaker_id not in vp:
        json_error(f"Speaker '{args.speaker_id}' not found in voiceprints")

    profiles = _load_profiles()
    pf = profiles["profiles"].get(args.speaker_id, {})
    metrics = pf.get("metrics")

    vp_conditions = [s.get("conditions", []) for s in vp[args.speaker_id].get("samples", [])]
    suggested = _suggest_conditions(vp_conditions, metrics)

    # update stored suggestions
    if args.speaker_id not in profiles["profiles"]:
        profiles["profiles"][args.speaker_id] = {
            "voiceprint_name": vp[args.speaker_id].get("name", args.speaker_id),
            "entries": [],
            "metrics": {},
            "suggested_conditions": [],
        }
    profiles["profiles"][args.speaker_id]["suggested_conditions"] = suggested
    _save_profiles(profiles)

    existing = list(set(c for conds in vp_conditions for c in conds))
    _gop_out({
        "speaker_id": args.speaker_id,
        "existing_conditions": sorted(existing),
        "suggested_new": suggested,
        "command_hint": (
            f"scriba enroll --condition \"{','.join(suggested)}\""
            if suggested else None
        ),
    })


def cmd_unify(args):
    """Merge old speaker entry into new one (voiceprints + profiles)."""
    global _gop_cluster; _gop_cluster = "sp_manage"
    if not args.yes:
        json_error("Confirmation required: pass --yes to proceed")

    vp = _load_voiceprints()
    if args.old_id not in vp:
        json_error(f"Source speaker '{args.old_id}' not found in voiceprints")
    if args.new_id not in vp:
        json_error(f"Target speaker '{args.new_id}' not found in voiceprints")

    # merge voiceprints: move samples
    old_samples = vp[args.old_id].get("samples", [])
    vp[args.new_id]["samples"].extend(old_samples)
    del vp[args.old_id]

    # persist voiceprints
    full_vp = read_json(VOICEPRINT_PATH, default={})
    full_vp["speakers"] = vp
    write_json_safe(VOICEPRINT_PATH, full_vp)

    # merge profiles
    profiles = _load_profiles()
    if args.old_id in profiles["profiles"]:
        if args.new_id not in profiles["profiles"]:
            profiles["profiles"][args.new_id] = {
                "voiceprint_name": vp[args.new_id].get("name", args.new_id),
                "entries": [],
                "metrics": {},
                "suggested_conditions": [],
            }
        profiles["profiles"][args.new_id]["entries"].extend(
            profiles["profiles"][args.old_id].get("entries", [])
        )
        del profiles["profiles"][args.old_id]

    profiles["unified"][args.old_id] = args.new_id
    _save_profiles(profiles)

    _gop_out({
        "merged": args.old_id,
        "into": args.new_id,
        "samples_moved": len(old_samples),
    })


# ── main ────────────────────────────────────────────────────────────

def main():
    load_env()
    parser = argparse.ArgumentParser(
        prog="speaker-profiler",
        description="Stylistic speaker profiling from Scriba transcripts",
    )
    parser.add_argument(
        "--version", action="version",
        version=f"%(prog)s {__version__}",
    )
    sub = parser.add_subparsers(dest="command")

    # list-speakers
    sub.add_parser("list-speakers", help="List enrolled speakers from Scriba voiceprints")

    # build-profile
    p_build = sub.add_parser("build-profile", help="Build profile from a transcript")
    p_build.add_argument("speaker_id", help="Speaker ID (as in voiceprints)")
    p_build.add_argument("--transcript", required=True, help="Path to Scriba transcript JSON")
    p_build.add_argument("--label", default=None, help="Label for this profile entry")
    p_build.add_argument("--speaker-label", default=None, help="Speaker label in transcript (default: speaker_id)")
    p_build.add_argument("--auto-enrich", action="store_true", help="Write suggested conditions to Scriba voiceprint for auto-enrollment")

    # suggest-conditions
    p_suggest = sub.add_parser("suggest-conditions", help="Suggest new enroll conditions")
    p_suggest.add_argument("speaker_id", help="Speaker ID")

    # status
    p_status = sub.add_parser("status", help="Show profiling status")
    p_status.add_argument("speaker_id", nargs="?", default=None, help="Speaker ID (omit for all)")

    # unify
    p_unify = sub.add_parser("unify", help="Merge one speaker into another")
    p_unify.add_argument("old_id", help="Source speaker to merge")
    p_unify.add_argument("new_id", help="Target speaker to merge into")
    p_unify.add_argument("--yes", action="store_true", help="Confirm merge")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    handlers = {
        "list-speakers": cmd_list_speakers,
        "build-profile": cmd_build_profile,
        "suggest-conditions": cmd_suggest_conditions,
        "status": cmd_status,
        "unify": cmd_unify,
    }
    handlers[args.command](args)


if __name__ == "__main__":
    main()
