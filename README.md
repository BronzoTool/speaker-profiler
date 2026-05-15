# Speaker Profiler — Stylistic Speaker Profiling

## What is Speaker Profiler

A CLI tool that analyzes conversation transcripts and builds a **stylistic profile** for each speaker: tone, vocabulary, linguistic patterns, register (written vs spoken), recurring metaphors.

The output is a structured JSON profile that can be used for:
- Cloning writing/speaking style
- Generating text in a specific person's voice
- Feeding a profile-aware TTS (intonation, pauses, rhythm)

Part of the **Avatar** project — digital twin of voice and style.

## Who it's for

- **AI ghost writers**: write in an author's style
- **Personal brand content creators**: maintain stylistic consistency
- **Podcast teams**: automatic guest profiling
- **AI developers**: feed prompts and system prompts with authentic profiles

## What it does

- ✅ Extracts linguistic patterns from Scriba transcripts
- ✅ Lexical analysis: most frequent words, characterizing terms
- ✅ Written vs spoken register distinction
- ✅ Identifies metaphors, rhetorical structures, speech quirks
- ✅ Exportable structured JSON profile
- ✅ Automatic voiceprint enrollment condition suggestions

## Quick setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure OpenRouter API key

Speaker Profiler uses advanced AI models via OpenRouter for stylistic analysis.

```bash
export OPENROUTER_API_KEY=sk-or-...
```

### 3. Generate the first profile

```bash
python speaker_profiler.py build-profile eugenio projects/recording/transcription.json
```

## Subcommands

| Command | Description |
|---------|-------------|
| `list-speakers` | List speakers in existing profiles |
| `build-profile <name> <transcript>` | Build a profile from a Scriba transcript |
| `suggest-conditions <name>` | Suggest optimal conditions for voiceprint |
| `status <name>` | Show profile status |
| `unify <name1> <name2>` | Merge two profiles of the same speaker |

## Output

The JSON profile includes:
- **voice**: tone, register, typical speed
- **vocabulary**: characterizing words and phrases with frequency
- **structures**: rhetorical patterns, preferred syntactic constructions
- **meta**: metadata (creation date, sample count, confidence)

## Integration with Scriba

Speaker Profiler is designed to work with Scriba transcripts:

1. Scriba transcribes a call with diarization
2. Speaker Profiler analyzes the transcript and generates profiles
3. Profiles feed voiceprint enrollment suggestions back to Scriba

Bidirectional loop: Scriba → Profiler → Scriba.

## Integration with bronzo-tts (future)

On the Avatar roadmap: Speaker Profiler profiles will guide TTS synthesis — rhythm, pauses, intonation, speaking style.

---

**Version**: 0.1.1 | **Created by**: Officina Bronzo | **Skill**: `bronzo-speaker-profiler`
