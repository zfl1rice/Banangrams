# Clearing a starting rack over multiple rounds

| Starting racks | Strategy | Bonus | Valid clear | Empty with nonword | Tiles remaining | Mean rounds | Single-round valid clear |
|---|---|---:|---:|---:|---:|---:|---:|
| all | A | +0 | 18.69% | 8.80% | 72.51% | 1.519 | 14.68% |
| all | A | +3 | 19.17% | 9.22% | 71.61% | 1.518 | 15.19% |
| all | B | +0 | 21.27% | 39.85% | 38.88% | 1.903 | 14.68% |
| all | B | +3 | 21.74% | 41.38% | 36.88% | 1.898 | 15.19% |
| 21 | A | +0 | 5.62% | 8.15% | 86.23% | 1.646 | 0.35% |
| 21 | A | +3 | 6.04% | 8.20% | 85.77% | 1.645 | 0.81% |
| 21 | B | +0 | 9.04% | 48.39% | 42.57% | 2.148 | 0.35% |
| 21 | B | +3 | 9.46% | 49.90% | 40.65% | 2.142 | 0.81% |

A filters the original beams each round. B also generates on the remaining inventory and retains prior candidates that still fit. Each starting rack and seed has equal weight. A round counts one committed play. A stalled trajectory can contain an earlier invalid word.

| Starting racks | Bonus | B minus A, percentage points [95% interval] | B gains / losses | B valid clears using a new spelling / B valid clears |
|---|---:|---:|---:|---:|
| all | +0 | +2.573 [+2.300, +2.840] | 386 / 0 | 395 / 3,190 |
| all | +3 | +2.573 [+2.300, +2.840] | 386 / 0 | 395 / 3,261 |
| 21 | +0 | +3.421 [+3.075, +3.784] | 386 / 0 | 395 / 1,020 |
| 21 | +3 | +3.421 [+3.075, +3.784] | 386 / 0 | 395 / 1,067 |

There are 15,000 rack-seed evaluations per condition overall and 11,283 on 21-tile racks. Intervals use 10,000 paired whole-rack bootstrap resamples in each population, keeping seeds and both bonus comparisons together. The single-round reference uses the identical initial decision and the frozen lexicon.

## Leftovers on stalled runs

| Starting racks | Mode | Remaining tiles : number of stalls |
|---|---|---|
| all | A0 | 1: 4,305, 2: 3,145, 3: 2,140, 4: 931, 5: 271, 6: 69, 7: 14, 8: 1 |
| all | A3 | 1: 4,185, 2: 3,131, 3: 2,140, 4: 931, 5: 271, 6: 69, 7: 14, 8: 1 |
| all | B0 | 1: 5,832 |
| all | B3 | 1: 5,532 |
| 21 | A0 | 1: 3,280, 2: 3,043, 3: 2,120, 4: 931, 5: 271, 6: 69, 7: 14, 8: 1 |
| 21 | A3 | 1: 3,240, 2: 3,031, 3: 2,120, 4: 931, 5: 271, 6: 69, 7: 14, 8: 1 |
| 21 | B0 | 1: 4,803 |
| 21 | B3 | 1: 4,586 |

## Paired traces at +0

**B empties with a nonword.** Starting rack CCDEEGGHLNOOQRRRSTTUV, seed 11.

- A: GROUT + LEVERS + THRONG → CCDQ ; QD (nonword: QD) → CC
- B: GROUT + LEVERS + THRONG → CCDQ ; CC (nonword: CC) → DQ ; DQ (nonword: DQ) → empty

**Both stop with one tile.** Starting rack AADEEHHIIMQXY, seed 11.

- A: HIED + MAXI + YEAH → Q
- B: HIED + MAXI + YEAH → Q

**B gains a valid clear.** Starting rack AAABEEEEFGGHIILLMOUWX, seed 11.

- A: BEAUX + IMAGO + WHEELIE → AFGL ; FAG → L
- B: BEAUX + IMAGO + WHEELIE → AFGL ; FLAG → empty

## Inference cost

| Seed | Unique remaining racks generated | Rack-length beams generated | Additional generation + CNN seconds |
|---:|---:|---:|---:|
| 11 | 2,645 | 7,245 | 15.45 |
| 22 | 2,714 | 7,482 | 15.38 |
| 33 | 2,610 | 7,103 | 14.51 |

Identical remaining inventories share a deterministic beam cache within each seed, including across bonuses. Times cover batched, CUDA-synchronized local generation and CNN scoring. Strategy A used zero additional generator calls. Original logits were retained on duplicate spellings. Each trajectory was saved and hashed before offline grading, which independently replayed inventories and candidate provenance. Per-seed results and full leftover distributions are in the CSV files.
