"""ComfyUI workflows, built in code so prompts, seeds and sizes come from the manifest."""

WAN_NEGATIVE = ("photorealistic, live action, blurry, low quality, jpeg artifacts, text, subtitles, watermark, "
                "deformed, extra limbs, fused fingers, extra fingers, morphing face, static, flicker")


def _n(class_type, **inputs):
    return {"class_type": class_type, "inputs": inputs}


def klein(prompt, seed, width=1024, height=1024, refs=(), steps=4, prefix="studio/image"):
    """FLUX.2 Klein. refs are image names already in ComfyUI's input folder."""
    g = {
        "unet": _n("UnetLoaderGGUF", unet_name="flux-2-klein-9b-Q4_K_M.gguf"),
        "clip": _n("CLIPLoaderGGUF", clip_name="Qwen3-8B-Q4_K_M.gguf", type="flux2"),
        "vae": _n("VAELoader", vae_name="flux2-vae.safetensors"),
        "pos": _n("CLIPTextEncode", clip=["clip", 0], text=prompt),
        "neg": _n("ConditioningZeroOut", conditioning=["pos", 0]),
        "latent": _n("EmptyFlux2LatentImage", width=width, height=height, batch_size=1),
        "sigmas": _n("Flux2Scheduler", steps=steps, width=width, height=height),
        "sampler": _n("KSamplerSelect", sampler_name="euler"),
        "noise": _n("RandomNoise", noise_seed=seed),
    }
    pos, neg = ["pos", 0], ["neg", 0]
    for i, ref in enumerate(refs):
        g[f"img{i}"] = _n("LoadImage", image=ref)
        g[f"scale{i}"] = _n("ImageScaleToTotalPixels", image=[f"img{i}", 0], upscale_method="lanczos",
                            megapixels=1.0, resolution_steps=16)
        g[f"enc{i}"] = _n("VAEEncode", pixels=[f"scale{i}", 0], vae=["vae", 0])
        g[f"rp{i}"] = _n("ReferenceLatent", conditioning=pos, latent=[f"enc{i}", 0])
        g[f"rn{i}"] = _n("ReferenceLatent", conditioning=neg, latent=[f"enc{i}", 0])
        pos, neg = [f"rp{i}", 0], [f"rn{i}", 0]
    g["guider"] = _n("CFGGuider", model=["unet", 0], positive=pos, negative=neg, cfg=1.0)
    g["sample"] = _n("SamplerCustomAdvanced", noise=["noise", 0], guider=["guider", 0], sampler=["sampler", 0],
                     sigmas=["sigmas", 0], latent_image=["latent", 0])
    g["decode"] = _n("VAEDecode", samples=["sample", 0], vae=["vae", 0])
    g["save"] = _n("SaveImage", images=["decode", 0], filename_prefix=prefix)
    return g



def cutout(graph, image=("decode", 0), prefix="studio/mask"):
    """Adds a second output to a picture workflow: a mask of the people in it and what they hold (BiRefNet)."""
    graph["cutter"] = _n("LoadBackgroundRemovalModel", bg_removal_name="birefnet.safetensors")
    graph["cut"] = _n("RemoveBackground", bg_removal_model=["cutter", 0], image=list(image), resolution=1024)
    graph["mask"] = _n("MaskToImage", mask=["cut", 0])
    graph["save_mask"] = _n("SaveImage", images=["mask", 0], filename_prefix=prefix)
    return graph


def shape(image, prefix="studio/shape"):
    """Measures the 3D shape of a picture (MoGe) and saves it as a mesh."""
    return {
        "model": _n("LoadMoGeModel", model_name="moge_3_vitl_fp16.safetensors"),
        "img": _n("LoadImage", image=image),
        "look": _n("MoGeInference", moge_model=["model", 0], image=["img", 0], resolution_level=9, fov_x_degrees=0.0,
                   batch_size=1, force_projection=True, apply_mask=False, refine_steps=3),
        "mesh": _n("MoGePointMapToMesh", moge_geometry=["look", 0], batch_index=0, decimation=1,
                   discontinuity_threshold=0.04, texture=False),
        "save": _n("SaveGLB", mesh=["mesh", 0], filename_prefix=prefix),
    }


def fill(image, gap, prompt, seed, width, height, prefix="studio/fill"):
    """Klein paints only where the gap mask is white. Every other pixel is copied from the given picture."""
    g = klein(prompt, seed, width, height, refs=[image], prefix=prefix)
    g["gap"] = _n("LoadImageMask", image=gap, channel="red")
    g["start"] = _n("VAEEncode", pixels=["img0", 0], vae=["vae", 0])
    g["hold"] = _n("SetLatentNoiseMask", samples=["start", 0], mask=["gap", 0])
    g["sample"]["inputs"]["latent_image"] = ["hold", 0]
    g["soft"] = _n("GrowMaskWithBlur", mask=["gap", 0], expand=2, incremental_expandrate=0.0, tapered_corners=True,
                   flip_input=False, blur_radius=2.0, lerp_alpha=1.0, decay_factor=1.0, fill_holes=False)
    g["join"] = _n("ImageCompositeMasked", destination=["img0", 0], source=["decode", 0], x=0, y=0, resize_source=False,
                   mask=["soft", 0])
    g["save"]["inputs"]["images"] = ["join", 0]
    return g


def wan_i2v(image, prompt, seed, frames=81, width=832, height=480, steps=4, shift=5.0, prefix="studio/clip"):
    """Wan 2.2 image-to-video: the high-noise model does the first half, the low-noise model the rest."""
    if (frames - 1) % 4:
        raise ValueError("Wan needs 4n+1 frames")
    g = {
        "clip": _n("CLIPLoaderGGUF", clip_name="umt5-xxl-encoder-Q5_K_M.gguf", type="wan"),
        "pos": _n("CLIPTextEncode", clip=["clip", 0], text=prompt),
        "neg": _n("CLIPTextEncode", clip=["clip", 0], text=WAN_NEGATIVE),
        "vae": _n("VAELoader", vae_name="Wan2.1_VAE.safetensors"),
        "img": _n("LoadImage", image=image),
        "i2v": _n("WanImageToVideo", positive=["pos", 0], negative=["neg", 0], vae=["vae", 0], width=width,
                  height=height, length=frames, batch_size=1, start_image=["img", 0]),
    }
    latent, half = ["i2v", 2], steps // 2
    for name, first in (("High", True), ("Low", False)):
        k = name.lower()
        g[f"{k}_unet"] = _n("UnetLoaderGGUF", unet_name=f"Wan2.2-I2V-A14B-{name}Noise-Q4_K_S.gguf")
        g[f"{k}_lora"] = _n("LoraLoaderModelOnly", model=[f"{k}_unet", 0], strength_model=1.0,
                            lora_name=f"wan2.2_i2v_A14b_{k}_noise_lora_rank64_lightx2v_4step_1022.safetensors")
        g[f"{k}_shift"] = _n("ModelSamplingSD3", model=[f"{k}_lora", 0], shift=shift)
        g[f"{k}_sample"] = _n("KSamplerAdvanced", model=[f"{k}_shift", 0], positive=["i2v", 0], negative=["i2v", 1],
                              latent_image=latent, add_noise="enable" if first else "disable", noise_seed=seed,
                              steps=steps, cfg=1.0, sampler_name="euler", scheduler="simple",
                              start_at_step=0 if first else half, end_at_step=half if first else steps,
                              return_with_leftover_noise="enable" if first else "disable")
        latent = [f"{k}_sample", 0]
    g["decode"] = _n("VAEDecode", samples=latent, vae=["vae", 0])
    g["save"] = _n("VHS_VideoCombine", images=["decode", 0], frame_rate=16, loop_count=0, filename_prefix=prefix,
                   format="video/h264-mp4", pix_fmt="yuv420p", crf=14, save_metadata=False, trim_to_audio=False,
                   pingpong=False, save_output=True)
    return g


def finish(clip, prefix="studio/finish", between=True):
    """832x480 to 1920x1080, trimmed to 16:9. Clips at 16 fps also get in-between frames, which makes them 24 fps."""
    g = {
        "load": _n("VHS_LoadVideo", video=clip, force_rate=0, custom_width=0, custom_height=0, frame_load_cap=0,
                   skip_first_frames=0, select_every_nth=1),
        "rife": _n("FrameInterpolationModelLoader", model_name="rife_v4.26.safetensors"),
        "between": _n("FrameInterpolate", interp_model=["rife", 0], images=["load", 0], multiplier=3),  # 48 fps
        "fps24": _n("VHS_SelectEveryNthImage", images=["between", 0], select_every_nth=2, skip_first_images=0),
        "esr": _n("UpscaleModelLoader", model_name="realesr-animevideov3.pth"),
        "up": _n("ImageUpscaleWithModel", upscale_model=["esr", 0], image=["fps24", 0]),
        "size": _n("ImageScale", image=["up", 0], upscale_method="lanczos", width=1920, height=1108, crop="disabled"),
        "crop": _n("ImageCrop", image=["size", 0], width=1920, height=1080, x=0, y=14),
        "save": _n("VHS_VideoCombine", images=["crop", 0], frame_rate=24, loop_count=0, filename_prefix=prefix,
                   format="video/h264-mp4", pix_fmt="yuv420p", crf=10, save_metadata=False, trim_to_audio=False,
                   pingpong=False, save_output=True),
    }
    if not between:  # a lip-sync clip keeps its own 25 fps, so mouth and voice stay together
        for step in ("rife", "between", "fps24"):
            del g[step]
        g["up"]["inputs"]["image"] = ["load", 0]
        g["save"]["inputs"]["frame_rate"] = TALK_FPS
    return g


def foley(clip, prompt, seed, duration, prefix="studio/sfx"):
    """MMAudio sound effects, matched to a clip, or from the description alone when clip is None.

    The clip must be 25 fps: the node counts frames instead of reading the frame rate.
    """
    g = {
        "model": _n("MMAudioModelLoader", mmaudio_model="mmaudio_large_44k_v2_fp16.safetensors", base_precision="fp16"),
        "features": _n("MMAudioFeatureUtilsLoader", vae_model="mmaudio_vae_44k_fp16.safetensors",
                       synchformer_model="mmaudio_synchformer_fp16.safetensors",
                       clip_model="apple_DFN5B-CLIP-ViT-H-14-384_fp16.safetensors", mode="44k", precision="fp16"),
        "sample": _n("MMAudioSampler", mmaudio_model=["model", 0], feature_utils=["features", 0],
                     duration=duration, steps=25, cfg=4.5, seed=seed, prompt=prompt,
                     negative_prompt="speech, voice, singing, music, melody, distortion", mask_away_clip=False,
                     force_offload=True),
        "save": _n("SaveAudio", audio=["sample", 0], filename_prefix=prefix),
    }
    if clip:
        g["load"] = _n("VHS_LoadVideo", video=clip, force_rate=0, custom_width=0, custom_height=0, frame_load_cap=0,
                       skip_first_frames=0, select_every_nth=1)
        g["sample"]["inputs"]["images"] = ["load", 0]
    return g


TALK_FPS, TALK_WINDOW, TALK_OVERLAP = 25, 81, 9


def talk_windows(frames):
    """Split a talking shot into windows of up to 81 frames. Each later window repeats 9 frames of the one before."""
    windows, done = [TALK_WINDOW if frames > TALK_WINDOW else max(5, -(-(frames - 1) // 4) * 4 + 1)], 0
    done = windows[0]
    while done < frames:
        need = min(TALK_WINDOW, -(-(frames - done + TALK_OVERLAP - 1) // 4) * 4 + 1)
        windows.append(need)
        done += need - TALK_OVERLAP
    return windows


def lipsync(image, audio, prompt, seed, frames, width=832, height=480, steps=4, shift=8.0, prefix="studio/talk", action=None, change=0.8):
    """InfiniteTalk on Wan 2.1: the picture speaks the audio file. 25 fps, which the audio timing depends on.

    With action, a finished clip is the starting point and is changed only partly, so its movement stays and the mouth follows.
    """
    g = {
        "clip": _n("CLIPLoaderGGUF", clip_name="umt5-xxl-encoder-Q5_K_M.gguf", type="wan"),
        "pos": _n("CLIPTextEncode", clip=["clip", 0], text=prompt),
        "neg": _n("CLIPTextEncode", clip=["clip", 0], text=WAN_NEGATIVE),
        "vae": _n("VAELoader", vae_name="Wan2.1_VAE.safetensors"),
        "img": _n("LoadImage", image=image),
        "cv": _n("CLIPVisionLoader", clip_name="clip_vision_h.safetensors"),
        "see": _n("CLIPVisionEncode", clip_vision=["cv", 0], image=["img", 0], crop="none"),
        "voice": _n("LoadAudio", audio=audio),
        "ears": _n("AudioEncoderLoader", audio_encoder_name="wav2vec2-chinese-base_fp16.safetensors"),
        "hear": _n("AudioEncoderEncode", audio_encoder=["ears", 0], audio=["voice", 0]),
        "unet": _n("UnetLoaderGGUF", unet_name="wan2.1-i2v-14b-480p-Q4_K_S.gguf"),
        "lora": _n("LoraLoaderModelOnly", model=["unet", 0], strength_model=1.0,
                   lora_name="lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"),
        "shift": _n("ModelSamplingSD3", model=["lora", 0], shift=shift),
        "patch": _n("ModelPatchLoader", name="wan2.1_infiniteTalk_single_fp16.safetensors"),
    }
    if action:
        g["moves"] = _n("VHS_LoadVideo", video=action, force_rate=TALK_FPS, custom_width=width, custom_height=height, frame_load_cap=0,
                        skip_first_frames=0, select_every_nth=1)
    film, at = None, 0
    for i, length in enumerate(talk_windows(frames)):
        more = {"previous_frames": film} if film else {}
        g[f"talk{i}"] = _n("WanInfiniteTalkToVideo", mode="single_speaker", model=["shift", 0], model_patch=["patch", 0],
                           positive=["pos", 0], negative=["neg", 0], vae=["vae", 0], width=width, height=height,
                           length=length, clip_vision_output=["see", 0], start_image=["img", 0],
                           audio_encoder_output_1=["hear", 0], motion_frame_count=TALK_OVERLAP, audio_scale=1.0, **more)
        g[f"sample{i}"] = _n("KSampler", model=[f"talk{i}", 0], positive=[f"talk{i}", 1], negative=[f"talk{i}", 2],
                             latent_image=[f"talk{i}", 3], seed=seed + i, steps=steps, cfg=1.0, sampler_name="euler",
                             scheduler="simple", denoise=1.0)
        if action:
            g[f"part{i}"] = _n("ImageFromBatch", image=["moves", 0], batch_index=at, length=length)
            g[f"known{i}"] = _n("VAEEncode", pixels=[f"part{i}", 0], vae=["vae", 0])
            g[f"sample{i}"]["inputs"].update(latent_image=[f"known{i}", 0], denoise=change)
        at += length - TALK_OVERLAP
        g[f"decode{i}"] = _n("VAEDecode", samples=[f"sample{i}", 0], vae=["vae", 0])
        if film:
            g[f"new{i}"] = _n("ImageFromBatch", image=[f"decode{i}", 0], batch_index=TALK_OVERLAP, length=4096)
            g[f"film{i}"] = _n("ImageBatch", image1=film, image2=[f"new{i}", 0])
            film = [f"film{i}", 0]
        else:
            film = [f"decode{i}", 0]
    g["save"] = _n("VHS_VideoCombine", images=film, frame_rate=TALK_FPS, loop_count=0, filename_prefix=prefix,
                   format="video/h264-mp4", pix_fmt="yuv420p", crf=14, save_metadata=False, trim_to_audio=False,
                   pingpong=False, save_output=True)
    return g
