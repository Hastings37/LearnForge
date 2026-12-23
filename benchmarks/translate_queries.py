"""Generate a fixed zh→en benchmark snapshot using local Marian inference."""

import argparse
import hashlib
import json
import re
import time
from pathlib import Path

import torch
from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

MODEL = "Helsinki-NLP/opus-mt-zh-en"
REVISION = "cf109095479db38d6df799875e34039d4938aaa6"
LITERALS = re.compile(r"`([^`]+)`|\$([^$]+)\$")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raw = args.dataset.read_bytes()
    cases = json.loads(raw)["cases"]
    torch.set_num_threads(4)
    tokenizer = AutoTokenizer.from_pretrained(MODEL, revision=REVISION)
    translator = AutoModelForSeq2SeqLM.from_pretrained(MODEL, revision=REVISION).eval()
    translations = {}
    for case in cases:
        if case["language"] == "en":
            continue
        source = case["query"]
        literals = [a or b for a, b in LITERALS.findall(source)]
        start = time.perf_counter()
        tokens = tokenizer(source, return_tensors="pt")
        with torch.inference_mode():
            output = translator.generate(**tokens, num_beams=4, max_new_tokens=128)
        translated = tokenizer.decode(output[0], skip_special_tokens=True).strip()
        missing = [
            value
            for value in dict.fromkeys(literals)
            if not re.search(rf"(?<!\w){re.escape(value)}(?!\w)", translated)
        ]
        translations[case["id"]] = {
            "text": " ".join([translated, *missing]).strip(),
            "restored_literals": missing,
            "translation_ms": round((time.perf_counter() - start) * 1000, 3),
        }
    snapshot = {
        "model": MODEL,
        "revision": REVISION,
        "dataset_sha256": hashlib.sha256(raw).hexdigest(),
        "queries": translations,
    }
    args.output.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
