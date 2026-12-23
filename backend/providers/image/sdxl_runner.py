"""Child process that runs SDXL-Lightning for a batch of images.

Run by SDXLLightningProvider as `python -m backend.providers.image.sdxl_runner <batch.json>`.
Loading the model takes ~7 GB of memory; doing it in a separate process means all of it is
returned to the system the moment the batch is done, and a crash (for example running out of
memory) fails the batch instead of killing the job worker.

Protocol: one JSON object per line on stdout:
  {"event": "loaded", "device": "mps", "seconds": 21.3}
  {"event": "image", "key": "...", "path": "...", "seconds": 14.2}
  {"event": "error", "key": "...", "message": "..."}
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path


def emit(**kw) -> None:
    print(json.dumps(kw), flush=True)


def load_pipeline(models: Path, device: str):
    import torch
    from diffusers import AutoencoderKL, EulerDiscreteScheduler, StableDiffusionXLPipeline, UNet2DConditionModel
    from safetensors.torch import load_file

    dtype = torch.float16 if device == "mps" else torch.float32
    base = models / "base"
    unet = UNet2DConditionModel.from_config(UNet2DConditionModel.load_config(str(base / "unet")))
    unet.load_state_dict(load_file(str(models / "lightning" / "sdxl_lightning_4step_unet.safetensors"), device="cpu"))
    unet = unet.to(dtype)
    vae = AutoencoderKL.from_pretrained(str(models / "vae"), torch_dtype=dtype)
    pipe = StableDiffusionXLPipeline.from_pretrained(str(base), unet=unet, vae=vae, torch_dtype=dtype,
                                                     variant="fp16", use_safetensors=True)
    # SDXL-Lightning is distilled for "trailing" timesteps and no classifier-free guidance
    pipe.scheduler = EulerDiscreteScheduler.from_config(pipe.scheduler.config, timestep_spacing="trailing")
    pipe = pipe.to(device)
    pipe.set_progress_bar_config(disable=True)
    return pipe


def main() -> int:
    batch = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    models = Path(batch["models_dir"])
    device = batch.get("device", "auto")
    import torch
    if device == "auto":
        device = "mps" if torch.backends.mps.is_available() else "cpu"
    t0 = time.time()
    try:
        pipe = load_pipeline(models, device)
    except Exception as exc:  # report and exit; the provider turns this into a readable error
        emit(event="fatal", message=f"Could not load the image model: {exc}")
        return 2
    emit(event="loaded", device=device, seconds=round(time.time() - t0, 1))
    steps = int(batch.get("steps", 4))
    for req in batch["requests"]:
        t1 = time.time()
        try:
            gen = torch.Generator("cpu").manual_seed(int(req["seed"]))
            image = pipe(prompt=req["prompt"], negative_prompt=req.get("negative") or None,
                         width=int(req["width"]), height=int(req["height"]), num_inference_steps=steps,
                         guidance_scale=0.0, generator=gen).images[0]
            out = Path(req["out_path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_name(out.stem + ".part.png")
            image.save(tmp)
            tmp.replace(out)
            emit(event="image", key=req["key"], path=str(out), seconds=round(time.time() - t1, 1))
        except Exception as exc:
            emit(event="error", key=req["key"], message=str(exc)[:400])
        if device == "mps":
            torch.mps.empty_cache()
    return 0


if __name__ == "__main__":
    sys.exit(main())
