# Pilot results: "The Last Letter"

25 December 2026. RTX 4060 8GB, 32GB RAM, 32GB page file. Three shots, 10.75 seconds, 1080p.

## Measured times

| Stage | Pilot | Estimate for a 40 s episode (12 shots) |
|---|---|---|
| Voice, 2 takes per line | under 1 min | 2 min |
| Keyframes, 4 options per shot | about 8.5 min | 33 min |
| Video, 1 take per shot | 10.5 min (3.4 to 3.7 min each) | 43 min |
| Upscale to 1080p, 24 fps | 1.5 min | 6 min |
| Sound, 3 options per shot | 1.5 min | 5 min |
| Final assembly | under 1 min | 1 min |
| **Total** | **about 24 min** | **about 1.5 hours**, plus about 4 min per redone clip |

Estimates scale the pilot times and leave out the time spent choosing.

## Checks from the plan

| Check | Result |
|---|---|
| VRAM reading matches nvidia-smi | Pass |
| Cutoff: practice job, hung job, real render | Pass: 1.7 s, 6.7 s, 3.3 s |
| Automatic cutoff | Pass, tested with a lowered limit |
| Out-of-memory errors | None. Peaks: 7.5GB VRAM, 31.8GB RAM, 52.9GB RAM + page file |
| Hottest GPU reading | 61°C |
| Character consistency | Good in sampled frames; owner to confirm |
| Usable takes | 3 of 4. The first running shot was redone |
| Output format | 1920x1080, 24 fps, sound and picture the same length, -14 LUFS |
| Resume after a stop, on real shots | **Not tested.** Only tested on the practice job |

## What we learned

- The full-size Wan 14B Q4 model works on this PC. RAM is the tight spot, not VRAM.
- Short instructions lead to invented actions. Say how each shot ends.
- Ask for scenery to "keep its exact shape" in tracking shots.
- Small loose objects, such as flying letters, tend to blur or vanish.
- Faces are weaker when small and moving fast. Close-ups are the strongest shots.
- A character LoRA is not needed yet. The reference images held up across all three shots.

## Known flaws in the pilot

- Shot 1: some letters fade out.
- Shot 2: brief foot blur, blank-looking eyes in a few frames, bag on the other hip.
- Shot 3: a small gold speck near the zip, and she looks up from the envelope at the end.

## Not done

- SeedVR2 upscaling, the alternative Lightx2v settings and lip-sync were not compared.
- There is no single command for a whole episode yet. Each stage is run separately.
- No music.

## Licence

FLUX.2 Klein 9B and MMAudio are non-commercial. Replace both, and redo the images and sound, before earning money from any episode.
