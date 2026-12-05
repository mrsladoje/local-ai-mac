"""Merge the vLLM-named pi-adapted LoRA into a clone of the official Inkling-2-Mini checkpoint.
Usage: python -I merge_lora_inplace.py BASE_DIR LORA_SAFETENSORS LORA_CONFIG OUT_DIR
OUT_DIR/model.safetensors is an APFS clone (cp -c) of the base; only the LoRA target tensors are
overwritten in place (same dtype, shape and offsets), so the header never changes."""
import json, os, shutil, struct, subprocess, sys
import numpy as np
from safetensors.numpy import load_file

base_dir, lora_path, lora_cfg, out_dir = sys.argv[1:5]
cfg = json.load(open(lora_cfg))
scale = cfg["lora_alpha"] / cfg["r"]
os.makedirs(out_dir, exist_ok=True)
for name in os.listdir(base_dir):
    src, dst = os.path.join(base_dir, name), os.path.join(out_dir, name)
    if name.startswith(".") or os.path.exists(dst):
        continue
    if name.endswith(".safetensors") and os.path.getsize(src) > 1 << 30:
        subprocess.run(["cp", "-c", src, dst], check=True)  # APFS clone: no data copied
    elif os.path.isdir(src):
        shutil.copytree(src, dst)
    else:
        shutil.copy2(src, dst)

path = max((os.path.join(out_dir, n) for n in os.listdir(out_dir) if n.endswith(".safetensors") and n != "mtp.safetensors"), key=os.path.getsize)
with open(path, "rb") as f:
    n = struct.unpack("<Q", f.read(8))[0]
    header = json.loads(f.read(n))
data_start = 8 + n
lora = load_file(lora_path)
pairs = {}
for k, v in lora.items():
    base_name = k.removeprefix("base_model.model.")
    stem, part = base_name.rsplit(".lora_", 1)
    pairs.setdefault(stem + ".weight", {})[part.split(".")[0]] = v.astype(np.float32)

def bf16_to_f32(u16):
    return (u16.astype(np.uint32) << 16).view(np.float32)

def f32_to_bf16(x):
    u = x.view(np.uint32)
    rounding = ((u >> 16) & 1) + 0x7FFF  # round to nearest even
    return ((u + rounding) >> 16).astype(np.uint16)

done, max_rel = 0, 0.0
with open(path, "r+b") as f:
    for name, ab in sorted(pairs.items()):
        t = header.get(name)
        if t is None:
            sys.exit(f"missing tensor in base: {name}")
        if t["dtype"] != "BF16":
            sys.exit(f"{name}: dtype {t['dtype']}, expected BF16")
        delta = scale * (ab["B"] @ ab["A"])  # [out, in]
        shape = list(t["shape"])
        if shape == list(delta.shape):
            pass
        elif shape == list(delta.T.shape):
            delta = delta.T
        else:
            sys.exit(f"{name}: shape {shape} vs delta {delta.shape}")
        b, e = t["data_offsets"]
        f.seek(data_start + b)
        w = bf16_to_f32(np.frombuffer(f.read(e - b), dtype=np.uint16).reshape(shape))
        merged = np.ascontiguousarray(w + delta.astype(np.float32))
        max_rel = max(max_rel, float(np.abs(delta).max() / (np.abs(w).max() + 1e-12)))
        f.seek(data_start + b)
        f.write(f32_to_bf16(merged).tobytes())
        done += 1
import hashlib
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 24), b""):
            h.update(chunk)
    return h.hexdigest()
pack_meta = os.path.join(out_dir, "mtplx-pack.json")
if os.path.exists(pack_meta):
    meta = json.load(open(pack_meta))
    meta["display_name"] = meta.get("display_name", "Inkling 2 Mini") + " pi-adapted"
    meta["lora_merged"] = {"adapter": "harness-hub/Inkling-2-Mini-pi-adapted", "adapter_sha256": sha(lora_path), "scale": scale}
    meta.setdefault("source_weights_sha256", {})["model-00001-of-00001.safetensors"] = sha(path)
    json.dump(meta, open(pack_meta, "w"), indent=2)
sums = os.path.join(out_dir, "SHA256SUMS")
if os.path.exists(sums):
    names = sorted(n for n in os.listdir(out_dir) if os.path.isfile(os.path.join(out_dir, n)) and n != "SHA256SUMS" and not n.startswith("."))
    open(sums, "w").write("".join(f"{sha(os.path.join(out_dir, n))}  {n}\n" for n in names))
print(json.dumps({"merged_tensors": done, "scale": scale, "max_delta_over_max_weight": round(max_rel, 5)}))
