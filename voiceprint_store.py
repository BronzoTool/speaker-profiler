"""
Voiceprint store — vendored from Scriba for speaker-profiler standalone.

ECAPA-TDNN (SpeechBrain) for embedding extraction + cosine similarity for matching.
Voiceprints stored in ~/.speaker_profiler/config/scriba_voiceprints.json.
SHA256 anti-duplicate hashes in ~/.speaker_profiler/config/enrolled_audio_hashes.json.
"""

import json
import os
import sys
import time
import wave
import numpy as np
from datetime import datetime
from pathlib import Path

CONFIG_DIR = Path.home() / ".speaker_profiler" / "config"
VOICEPRINT_PATH = CONFIG_DIR / "scriba_voiceprints.json"


def log(msg, level="INFO"):
    print(f"[speaker-profiler][{level}] {msg}", file=sys.stderr)


# ── Voiceprint store ─────────────────────────────────────────────────

class VoiceprintStore:
    """CRUD for stored voiceprints."""

    def __init__(self, path=None):
        self.path = Path(path or VOICEPRINT_PATH)
        self._data = None

    def _load(self):
        if self._data is not None:
            return self._data
        if not self.path.exists():
            self._data = {"version": "2.0", "speakers": {}}
            return self._data
        with open(self.path) as f:
            self._data = json.load(f)
        if self._data.get("version") == "1.0":
            self._migrate_v1_to_v2()
        return self._data

    def _migrate_v1_to_v2(self):
        """Migrate v1.0 (single embedding) → v2.0 (samples list)."""
        log("Migrating voiceprint v1.0 → v2.0...")
        for sid, info in self._data.get("speakers", {}).items():
            if "embedding" in info:
                info["samples"] = [{
                    "embedding": info.pop("embedding"),
                    "conditions": [],
                    "source_file": info.pop("source_file", "unknown"),
                    "created_at": info.pop("created_at", datetime.now().isoformat()),
                }]
        self._data["version"] = "2.0"
        self._save()
        log(f"Migration complete: {len(self._data['speakers'])} speakers migrated.")

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(self.path) + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self._data, f, indent=2, ensure_ascii=False)
        os.rename(tmp, self.path)

    def list_speakers(self):
        return list(self._load()["speakers"].keys())

    def get(self, speaker_id):
        return self._load()["speakers"].get(speaker_id)

    def add(self, speaker_id, name, embedding, source_file, conditions=None):
        emb_list = embedding.tolist() if hasattr(embedding, "tolist") else embedding
        conditions = conditions or []
        data = self._load()
        if speaker_id not in data["speakers"]:
            data["speakers"][speaker_id] = {"name": name, "samples": []}
        else:
            data["speakers"][speaker_id]["name"] = name
        sample = {
            "embedding": emb_list,
            "conditions": [c.strip().lower() for c in conditions if c.strip()],
            "source_file": source_file,
            "created_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        }
        data["speakers"][speaker_id]["samples"].append(sample)
        self._save()
        n = len(data["speakers"][speaker_id]["samples"])
        cond_str = f" [{', '.join(sample['conditions'])}]" if sample['conditions'] else ""
        log(f"Voiceprint saved: {speaker_id} → {name} (sample #{n}{cond_str})")

    def remove(self, speaker_id):
        if speaker_id not in self._load()["speakers"]:
            raise KeyError(f"Speaker not found: {speaker_id}")
        del self._data["speakers"][speaker_id]
        self._save()

    def all_embeddings(self):
        """Returns (speaker_ids, embeddings_tensor) — simple average of all samples."""
        import torch
        speakers = self._load()["speakers"]
        if not speakers:
            return [], None
        ids = []
        embs = []
        for sid, info in speakers.items():
            samples = info.get("samples", [])
            if not samples:
                continue
            ids.append(sid)
            sample_embs = torch.tensor([s["embedding"] for s in samples]).float()
            embs.append(sample_embs.mean(dim=0))
        if not embs:
            return [], None
        return ids, torch.stack(embs)

    def get_weighted_embedding(self, speaker_id, condition_str=None):
        """Weighted average embedding by condition. +0.2 boost for matching condition."""
        import torch
        speaker = self._load()["speakers"].get(speaker_id)
        if not speaker or not speaker.get("samples"):
            return None

        query_conditions = set()
        if condition_str:
            query_conditions = set(c.strip().lower() for c in condition_str.split(",") if c.strip())

        weights = []
        embeddings = []
        for sample in speaker["samples"]:
            w = 1.0
            if query_conditions:
                sample_conds = set(sample.get("conditions", []))
                matches = query_conditions & sample_conds
                w += 0.2 * len(matches)
            weights.append(w)
            embeddings.append(sample["embedding"])

        emb_tensor = torch.tensor(embeddings).float()
        w_tensor = torch.tensor(weights).float().unsqueeze(1)
        weighted = (emb_tensor * w_tensor).sum(dim=0) / w_tensor.sum()
        return weighted

    def sample_count(self, speaker_id):
        """Number of samples for a speaker."""
        speaker = self._load()["speakers"].get(speaker_id)
        if not speaker:
            return 0
        return len(speaker.get("samples", []))


# ── Enrolled audio hash store ────────────────────────────────────────

ENROLLED_HASH_PATH = CONFIG_DIR / "enrolled_audio_hashes.json"


class EnrolledHashStore:
    """SHA256 hash registry for enrolled audio files.
    Prevents auto-matching: if a file was enrolled,
    it must not be matched against itself during speaker ID."""

    def __init__(self, path=None):
        self.path = Path(path or ENROLLED_HASH_PATH)
        self._data = None

    def _load(self):
        if self._data is not None:
            return self._data
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._data = {"version": "1.0", "hashes": {}}
            self._save()
            return self._data
        with open(self.path) as f:
            self._data = json.load(f)
        return self._data

    def _save(self):
        tmp = str(self.path) + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self._data, f, indent=2, ensure_ascii=False)
        os.rename(tmp, self.path)

    def register(self, filepath, speaker_id, source="unknown"):
        """Register SHA256 hash of an enrolled audio file. Returns the hash string."""
        import hashlib
        sha = hashlib.sha256()
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                sha.update(chunk)
        h = sha.hexdigest()
        data = self._load()
        data["hashes"][h] = {
            "speaker_id": speaker_id,
            "source": source,
            "filepath": str(filepath),
            "enrolled_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        }
        self._save()
        log(f"Hash registered: {h[:12]}... → {speaker_id} ({source})")
        return h

    def lookup(self, filepath):
        """Look up hash of a file. Returns the record or None."""
        import hashlib
        try:
            sha = hashlib.sha256()
            with open(filepath, "rb") as f:
                for chunk in iter(lambda: f.read(8192), b""):
                    sha.update(chunk)
            h = sha.hexdigest()
        except (FileNotFoundError, PermissionError, OSError):
            return None
        data = self._load()
        return data["hashes"].get(h)

    def is_enrolled(self, filepath):
        """True if the file was already used for enrollment."""
        return self.lookup(filepath) is not None

    def get_enrolled_speakers(self, filepath):
        """Returns set of speaker_ids enrolled with this audio file."""
        record = self.lookup(filepath)
        if record:
            return {record["speaker_id"]}
        return set()


# ── Embedding extraction ─────────────────────────────────────────────

class SpeakerIdentifier:
    """Load ECAPA-TDNN once, extract audio embeddings."""

    def __init__(self):
        self._classifier = None

    @property
    def classifier(self):
        if self._classifier is None:
            from speechbrain.inference.speaker import EncoderClassifier
            import torch
            log("Loading ECAPA-TDNN (speechbrain/spkrec-ecapa-voxceleb)...")
            t0 = time.time()
            self._classifier = EncoderClassifier.from_hparams(
                source="speechbrain/spkrec-ecapa-voxceleb",
                savedir=str(Path.home() / ".speaker_profiler" / "models"),
                run_opts={"device": "cpu"},
            )
            log(f"Model loaded in {time.time() - t0:.1f}s")
        return self._classifier

    def extract(self, waveform_16k):
        """Extract embedding from 16kHz mono waveform tensor [1, samples]."""
        import torch
        with torch.no_grad():
            emb = self.classifier.encode_batch(waveform_16k)
        return emb.squeeze(0).squeeze(0)

    def extract_from_wav(self, wav_path, start_s=0.0, end_s=None):
        """Extract embedding from a WAV file segment."""
        import torch
        import numpy as np
        import wave

        with wave.open(wav_path, 'r') as wf:
            sr = wf.getframerate()
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            num_frames_total = wf.getnframes()

            start_frame = int(start_s * sr)
            end_frame = int(end_s * sr) if end_s is not None else num_frames_total
            end_frame = min(end_frame, num_frames_total)
            if end_frame - start_frame < int(0.5 * sr):
                end_frame = min(start_frame + int(0.5 * sr), num_frames_total)
            num_frames = end_frame - start_frame

            wf.setpos(start_frame)
            raw = wf.readframes(num_frames)

        if sampwidth == 2:
            dtype = np.int16
        elif sampwidth == 4:
            dtype = np.int32
        else:
            dtype = np.uint8
        audio_np = np.frombuffer(raw, dtype=dtype).astype(np.float32)
        if dtype != np.uint8:
            audio_np /= np.iinfo(dtype).max
        else:
            audio_np = (audio_np - 128) / 128.0

        audio_np = audio_np.reshape(-1, nchannels).T
        waveform = torch.from_numpy(audio_np[0:1].copy())

        import torchaudio.functional as F
        if sr != 16000:
            waveform = F.resample(waveform, sr, 16000)

        return self.extract(waveform)

    def extract_speaker_embedding(self, wav_path, segments_for_speaker, max_segments=5, total_dur_target=15.0):
        """Extract average embedding across multiple segments for a speaker."""
        import torch
        import torchaudio

        if not segments_for_speaker:
            return None

        sorted_segs = sorted(segments_for_speaker, key=lambda s: s["end"] - s["start"], reverse=True)
        selected = sorted_segs[:max_segments]

        embeddings = []
        total_dur = 0.0
        for seg in selected:
            dur = seg["end"] - seg["start"]
            try:
                emb = self.extract_from_wav(wav_path, seg["start"], seg["end"])
                embeddings.append(emb)
                total_dur += dur
            except Exception as e:
                log(f"  Extraction failed for segment [{seg['start']:.1f}-{seg['end']:.1f}]: {e}", "WARN")
            if total_dur >= total_dur_target:
                break

        if not embeddings:
            return None

        if len(embeddings) == 1:
            return embeddings[0]

        stacked = torch.stack(embeddings)
        return stacked.mean(dim=0)


# ── Speaker matching ─────────────────────────────────────────────────

def cosine_similarity(a, b):
    """Cosine similarity between two 1D tensors."""
    import torch
    return torch.dot(a, b) / (torch.norm(a) * torch.norm(b))


MATCH_THRESHOLD = 0.75


def match_speakers(speaker_embeddings, voiceprint_store, threshold=MATCH_THRESHOLD, condition=None, active_speakers=None):
    """Compare extracted embeddings against stored voiceprints."""
    import torch

    vp_ids = []
    vp_embs = []
    for sid in voiceprint_store.list_speakers():
        if active_speakers is not None and sid not in active_speakers:
            continue
        emb = voiceprint_store.get_weighted_embedding(sid, condition)
        if emb is not None:
            vp_ids.append(sid)
            vp_embs.append(emb)

    if not vp_embs:
        return {}

    vp_embs_tensor = torch.stack(vp_embs)
    vp_embs_norm = torch.nn.functional.normalize(vp_embs_tensor.float(), dim=1)

    matches = {}
    for label, emb in speaker_embeddings.items():
        emb_norm = torch.nn.functional.normalize(emb.float().unsqueeze(0), dim=1)
        scores = torch.mm(emb_norm, vp_embs_norm.T).squeeze(0)
        best_idx = torch.argmax(scores).item()
        best_score = scores[best_idx].item()

        if best_score >= threshold:
            sid = vp_ids[best_idx]
            name = voiceprint_store.get(sid)["name"]
            matches[label] = (sid, name, best_score)
            log(f"  {label} → {name} (score: {best_score:.3f})")
        else:
            log(f"  {label}: no match (best score: {best_score:.3f}, threshold: {threshold})")

    return matches


def identify_speakers(segments, wav_path, voiceprint_store, identifier=None, threshold=MATCH_THRESHOLD, condition=None, active_speakers=None):
    """Identify anonymous speakers in segments using voiceprints."""
    if identifier is None:
        identifier = SpeakerIdentifier()

    from collections import defaultdict
    speaker_segments = defaultdict(list)
    for seg in segments:
        sp = seg.get("speaker")
        if sp:
            speaker_segments[sp].append(seg)

    anonymous_labels = [l for l in speaker_segments if l.startswith("SPEAKER_")]

    if not anonymous_labels:
        log("No anonymous speakers to identify.")
        return segments, {}

    log(f"Speaker identification for: {anonymous_labels}")

    speaker_embs = {}
    for label in anonymous_labels:
        emb = identifier.extract_speaker_embedding(wav_path, speaker_segments[label])
        if emb is not None:
            speaker_embs[label] = emb
            log(f"  {label}: embedding extracted ({len(speaker_segments[label])} segments)")
        else:
            log(f"  {label}: extraction failed — skipping.", "WARN")

    if not speaker_embs:
        log("No embeddings extracted.", "WARN")
        return segments, {}

    matches = match_speakers(speaker_embs, voiceprint_store, threshold=threshold,
                             condition=condition, active_speakers=active_speakers)

    if not matches:
        log("No matches above threshold.")
        return segments, {}

    mapping = {}
    for seg in segments:
        sp = seg.get("speaker")
        if sp and sp in matches:
            _, name, _ = matches[sp]
            seg["speaker"] = name
            mapping[sp] = name

    log(f"Speakers renamed: {mapping}")
    return segments, mapping
