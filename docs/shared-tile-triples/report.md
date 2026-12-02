# Shared-tile planning and the rack-clear bonus

| Selector | Clear bonus | Valid tiles/rack | Successful clears | Attempted clears | Invalid plays | Realized points/rack |
|---|---:|---:|---:|---:|---:|---:|
| Joint, up to two | +0 | 11.575 | 7.07% | 7.87% | 11.04% | 11.575 |
| Joint, up to three | +0 | 14.585 | 14.68% | 15.31% | 6.27% | 14.585 |
| Joint, up to two | +3 | 11.531 | 7.33% | 8.79% | 11.65% | 11.750 |
| Joint, up to three | +3 | 14.555 | 15.19% | 16.28% | 6.67% | 15.011 |
| Append to best up-to-two play | +0 | 13.180 | 7.73% | 8.67% | 11.05% | 13.180 |
| Append to best up-to-two play | +3 | 13.135 | 7.98% | 9.58% | 11.65% | 13.374 |

Each of the 5,000 racks and each of the three seeds receives equal weight. The six selectors share the original-rack beam and frozen calibrator within each rack and seed. The two-word, zero-bonus selector reproduced all 15,000 archived plays, expected scores and actual tile scores.

| Paired comparison | Tiles gained [95% interval] | Extra clears / 100 [95% interval] | Extra invalid plays / 100 [95% interval] | Selections changed |
|---|---:|---:|---:|---:|
| three0 minus two0 | +3.010 [+2.937, +3.081] | +7.607 [+6.933, +8.293] | -4.773 [-5.240, -4.313] | 91.48% |
| three3 minus two3 | +3.024 [+2.951, +3.097] | +7.867 [+7.180, +8.553] | -4.973 [-5.460, -4.493] | 91.43% |
| two3 minus two0 | -0.045 [-0.056, -0.034] | +0.253 [+0.167, +0.353] | +0.607 [+0.473, +0.753] | 0.92% |
| three3 minus three0 | -0.030 [-0.042, -0.019] | +0.513 [+0.387, +0.647] | +0.407 [+0.293, +0.527] | 0.97% |
| three0 minus append0 | +1.405 [+1.332, +1.477] | +6.947 [+6.313, +7.600] | -4.780 [-5.247, -4.327] | 76.53% |
| three3 minus append3 | +1.420 [+1.345, +1.494] | +7.213 [+6.566, +7.860] | -4.980 [-5.467, -4.500] | 76.51% |

The suffix denotes the bonus. Intervals use 10,000 paired resamples of whole racks, holding all seeds and conditions together. Score differences at a fixed bonus are in paired-contrasts.csv. Across bonuses, tiles and successful clears give a common scale.

## 21-tile racks

| Selector | Lexicon permits clear | Beam permits clear | Achieved clear | Achieved given beam clear |
|---|---:|---:|---:|---:|
| two0 | 0/11,283 (0.00%) | 0/11,283 (0.00%) | 0/11,283 (0.00%) | undefined |
| three0 | 6,408/11,283 (56.79%) | 255/11,283 (2.26%) | 39/11,283 (0.35%) | 15.29% |
| two3 | 0/11,283 (0.00%) | 0/11,283 (0.00%) | 0/11,283 (0.00%) | undefined |
| three3 | 6,408/11,283 (56.79%) | 255/11,283 (2.26%) | 91/11,283 (0.81%) | 35.69% |
| append0 | 6,408/11,283 (56.79%) | 255/11,283 (2.26%) | 14/11,283 (0.12%) | 5.49% |
| append3 | 6,408/11,283 (56.79%) | 255/11,283 (2.26%) | 14/11,283 (0.12%) | 5.49% |

These are rack-seed counts across the same 3,761 racks. The full-lexicon count is shared across seeds. See clearance-21.csv for each seed individually.

| Selector | Beam ceiling | Full ceiling | Selection gap | Generation gap | Empty / single / pair / triple |
|---|---:|---:|---:|---:|---:|
| two0 | 13.498 | 15.003 | 1.923 | 1.505 | 0 / 574 / 14,426 / 0 |
| three0 | 15.919 | 17.543 | 1.334 | 1.625 | 0 / 565 / 713 / 13,722 |
| two3 | 13.498 | 15.003 | 1.967 | 1.505 | 0 / 587 / 14,413 / 0 |
| three3 | 15.919 | 17.543 | 1.364 | 1.625 | 0 / 575 / 711 / 13,714 |
| append0 | 15.919 | 17.543 | 2.739 | 1.625 | 0 / 574 / 4,615 / 9,811 |
| append3 | 15.919 | 17.543 | 2.783 | 1.625 | 0 / 587 / 4,603 / 9,810 |

## Examples

- CCDEEGGHLNOOQRRRSTTUV, seed 11. append0 chose GROUNDS THERETO (14 valid tiles, 14 points). three0 chose GROUT LEVERS THRONG (17 valid tiles, 17 points).
- ACDEEEEFHIMOOORRRSSTW, seed 11. three0 chose MEDICATES SHORE WOOFER (20 valid tiles, 20 points). three3 chose FORCES MODERATE SHOWIER (21 valid tiles, 24 points).

## Verification and interpretation

Joint search enumerated distinct-spelling multiplicity patterns with probability upper bounds and exact inventory checks. The append selector held the earlier play fixed. The scorer used one probability factor per spelling and exact consumption for each copy. No lexicon labels or ceilings entered selection. All six plays were frozen and hashed before grading. Predicted joint scores equaled or exceeded append and two-word scores in every paired comparison.

The ceiling search kept one representative per anagram inventory and considered each feasible word consuming a chosen remaining letter, plus skipping that letter when unused tiles were allowed. Every maximum has a graded witness. The two-word maxima came from the archived experiment. The fixtures compare exact search and oracle feasibility with exhaustive enumeration.

triple-validity.csv reports counts and mean predicted versus observed validity in ten fixed bins, separately for repeated spellings. summary.csv, paired-contrasts.csv and clearance-21.csv include per-seed values and equal-seed summaries. Archived beams supply local frozen-model inference; selection and oracle timings are in selection-complete.json and oracle-timing.json.

## Did the bonus pay off?

When both sets of plays are graded with the same +3 payoff, switching from two0 to two3 changed realized points per rack by -0.037 (95% interval -0.049 to -0.025).
When both sets of plays are graded with the same +3 payoff, switching from three0 to three3 changed realized points per rack by -0.015 (95% interval -0.027 to -0.003).

The bonus induced more successful clears and more invalid plays. It changed fewer than one in 100 decisions under either word limit.

## Triple validity

| Selector | Spellings | Triples | Mean predicted validity | Observed validity |
|---|---|---:|---:|---:|
| three0 | all distinct | 13,663 | 97.80% | 94.40% |
| three0 | includes copies | 59 | 98.86% | 88.14% |
| three3 | all distinct | 13,657 | 97.70% | 94.20% |
| three3 | includes copies | 57 | 98.67% | 85.96% |
| append0 | all distinct | 9,802 | 96.39% | 89.97% |
| append0 | includes copies | 9 | 95.60% | 66.67% |
| append3 | all distinct | 9,801 | 96.39% | 89.97% |
| append3 | includes copies | 9 | 95.60% | 66.67% |

Selection took 313.2 seconds for all six methods across 15,000 rack-seed evaluations. Exact ceilings and witnesses took 14.7 seconds for the shared lexicon and 18.4 seconds for the three sets of beams. These timers exclude archive reads and report generation.
