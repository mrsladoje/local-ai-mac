#!/usr/bin/env python3
"""Measure decode speed of an MLX model, the way the numbers in the README were measured.

  python scripts/bench.py ~/models/Qwen4-35B-A3B-MLX-34GB
Run it with the Python that has mlx-lm installed (for Qwen4: ~/llm/qwen4-venv/bin/python).
Thinking is off; sampling is Qwen's non-thinking default (temp 0.7, top-p 0.8, top-k 20).
"""
import os
import sys
import time

from mlx_lm import load, stream_generate
from mlx_lm.sample_utils import make_sampler

path = os.path.expanduser(sys.argv[1])
t = time.time()
model, tok = load(path)
print(f"load: {time.time() - t:.1f}s", flush=True)
sampler = make_sampler(temp=0.7, top_p=0.8, top_k=20)
filler = "The history of the city is long and varied. " * 1100  # about 10k tokens
cases = [("short chat", "Tell me a short story about a lighthouse keeper.", 400),
         ("short chat (repeat)", "Explain how a refrigerator works, in plain words.", 400),
         ("~10k-token context", filler + "\nSummarize the text above in three sentences, then tell a story.", 300)]
for name, question, n in cases:
    prompt = tok.apply_chat_template([{"role": "user", "content": question}], add_generation_prompt=True,
                                     tokenize=False, enable_thinking=False)
    last = None
    for r in stream_generate(model, tok, prompt, max_tokens=n, sampler=sampler):
        last = r
    print(f"{name}: prompt {last.prompt_tokens} tok @ {last.prompt_tps:.0f} tok/s | "
          f"output {last.generation_tokens} tok @ {last.generation_tps:.1f} tok/s | peak {last.peak_memory:.1f} GB")
