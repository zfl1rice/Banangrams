# Frozen single-rack anagram baseline

The checkpoint manifest pairs the final 12-decoder-block, 60,000-update generator with its final refreshed R2 recognizer by seed. The six weights and supporting datasets/caches are local artifacts under the ignored build directory. No published weight download is known. Obtain the original build archive from the experiment owner and restore paths relative to the repository root. A source-only checkout cannot replay model inference until those files are restored.

Verify all six weight files in PowerShell from the repository root:

```powershell
foreach ($item in (Get-Content -Raw configs/frozen-anagram/checkpoints.json | ConvertFrom-Json)) {
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $item.path).Hash.ToLowerInvariant() -ne $item.sha256) {
        throw "Checkpoint mismatch: $($item.path)"
    }
}
```

Install the native Python package and the pinned CUDA dependencies in configs/stage2a/requirements-cu130.txt. The plans, input hashes, rack provenance, local-model settings and commands alongside this document identify the archived runs. Restore the recorded inputs at their original paths and run each reproduce.txt from the repository root with an unused output directory. The fresh-rack command uses the archived exclusion manifest. The all-words command independently evaluates widths 10, 25 and 50. The 100-rack command reuses archived solver lists and requires the two recorded Ollama models. It includes the frozen grader, draw and paired report. Bulk generations, local credentials and checkpoints are outside Git.
## Published inference replay

The original archived commands are retained as provenance. The compact inference entry point in this checkout loads the original state dictionaries strictly and reproduces the beam strings, generator scores and CNN logits. Run from the repository root with the original local build archive restored. A fresh output file is required.

```powershell
python -m pip install -r configs/stage2a/requirements-cu130.txt
python tools/verify_frozen_anagram.py
python tools/frozen_anagram.py --seed 11 --width 50 --racks build/stage2a-fresh-5000/benchmark/racks.jsonl --output build/beam50-seed11.jsonl
python tools/anagram_grader.py response.json --rack CCDEEGGHLNOOQRRRSTTUV --audit grade.json
```

Repeat inference with seeds 22 and 33 for the other two pairs. The verification command checks the original 32-rack batch at each length for every seed against the archived beam-50 output, including both ranking scores. For the local LLM benchmark install openai==3.60.0 and python-dotenv==1.2.4 for its adapter imports and use the local-100 reproduction command. The specialized solver uses PyTorch and NumPy only.
