# Shared-tile play on 5,000 fresh racks

| Seed | Greedy tiles/rack | Pair-search tiles/rack | Beam ceiling | Lexicon ceiling | Gain | Wins / ties / losses |
|---|---:|---:|---:|---:|---:|---:|
| 11 | 10.222 | 11.630 | 13.486 | 15.003 | +1.408 | 2,569 / 2,198 / 233 |
| 22 | 10.048 | 11.498 | 13.500 | 15.003 | +1.450 | 2,476 / 2,260 / 264 |
| 33 | 10.196 | 11.598 | 13.508 | 15.003 | +1.403 | 2,497 / 2,220 / 283 |
| **Equal-seed average** | **10.155** | **11.575** | **13.498** | **15.003** | **+1.420** | **7,542 / 6,678 / 780** |

The 95% paired interval for tiles gained was **+1.343 to +1.497**. Each of 10,000 resamples drew 5,000 whole racks with replacement, keeping all three model pairs together. The selection gap fell from 3.343 tiles for greedy to 1.923 for pair search. The original-rack beam missed another 1.505 attainable tiles per rack. On the 3,761 racks of exactly 21 tiles, greedy scored 11.874, search 13.049, the beam ceiling was 15.254 and the lexicon ceiling was 17.155. Two words can use at most 18 tiles.

| Whole-play outcome across 15,000 evaluations | Greedy | Pair search |
|---|---:|---:|
| Invalid | 2,753 (18.35%) | 1,656 (11.04%) |
| Empty / single / two words | 0 / 2,168 / 12,832 | 0 / 574 / 14,426 |
| Same spelling twice | 1 | 9 |
| Cleared among 497 lexically clearable racks x 3 seeds | 286/1,491 (19.18%) | 1,061/1,491 (71.16%) |

## Why planning helped and where it failed

- On CCDEEGGHLNOOQRRRSTTUV, seed 22's greedy play DONG + OVERTURES scored 13. Joint search found CONVERTED + GROUTS for 15.
- On AACDEEEFFHHIKKNORWXYZ, seed 33's HEARKENED + WOK scored 12. Search chose CHANKY + FOREHEAD and scored zero.
- On the first rack, seed 11's beam could reach at most 15 against the full lexicon's 18. Both strategies scored 14. Examples use the first original rack and then first seed satisfying each outcome.

The calibrated product tended to overstate validity among chosen pairs. In the 90–100% bin, 13,810 distinct-word search plays averaged 97.17% predicted whole-play validity and 90.12% observed. Eight repeated-word search plays in that bin averaged 98.01% predicted and all eight were valid. The ninth repeated-word play lies in another bin. The small repeat count limits interpretation. See pair-validity.csv for all bins, both strategies and counts.

## Method and checks

The 500 original development racks supplied 188,646 distinct-within-list word occurrences per seed across mechanically possible lengths. Every occurrence had equal weight, including spellings seen on multiple racks. Each seed had a logistic fit with a standardized logit slope and eight length intercepts, penalizing all nine coefficients with ridge strength 0.0001 on mean NLL. Frozen coefficients and beam input hashes are in calibration.json. Both selectors used the same archived beam-50 candidates and no lexical information. Expected tiles for distinct words use a product approximation. Repeating a word uses its probability once. Both selectors break ties by fewer words then sorted spellings.

All selections were written and hashed before offline grading. All 15,000 predicted search scores equaled or exceeded greedy. Every observed score respected its beam ceiling, full-lexicon ceiling and rack/18-tile limit. Oracle search includes repeated spellings and exactly checks letter multiplicities. Independent exhaustive comparisons on 150 randomized small fixtures and targeted overdraw, invalidity, empty and tie fixtures passed.

Greedy selection took 1.74 seconds in total and pair search took 4.34 seconds for the same 15,000 evaluations. Timings exclude shared cache reads and candidate preparation. Offline, full-lexicon index construction and ceilings took 1.63 seconds for 5,000 racks. Beam-ceiling computation took 1.88 seconds for 15,000 lists after membership labeling. Counts by exact rack size, both strategies and all fixed calibration bins are in the accompanying CSVs. Bulk development beams, frozen selections and per-rack scores live in build/shared-tile-pair-search-v1.
