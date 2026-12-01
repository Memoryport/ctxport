# Pre-registration: large replication on H4

Written 2026-11-28, after the H3 result and before any H4 context or reader output exists. H4 = 100 fresh memsynth
personas (`benchmarks/memsynth/generate.py --personas 100 --conversations 80 --seed 5151`), never used for
development. Method, baseline, hypotheses, scorer and analysis are exactly those of `preregistration-H3.md`
(R1 primary: `chmd5@1400` > `summary@1400`, reader `spur:spur-gemma4`, Monte Carlo sign-flip over personas,
persona-cluster bootstrap), with one change: the second reader is `spur:spur-mistral-small` instead of Llama 3.3 70B,
because the Llama node was unavailable for hours on 2026-11-28. H3 and H4 will also be pooled (160 personas) as a
pre-specified secondary analysis.

Against the method: R1 not significant, or a point estimate below +2 points.

## Amendment (2026-11-28, before any H4 reader output exists)

The Mistral lane saturated (requests timing out), so the second reader is changed back to `spur:spur-chat-large`
(Llama 3.3 70B), as in H3. Nothing else changes.

## Amendment 2 (2026-11-28 22:30 EST, before any H4 second-reader output exists)

At 22:20 the Llama 3.3 70B lane stalled (single requests > 40 s, 46 calls in 20 min) and Mistral did not answer.
The second reader for H3 and H4 is therefore `spur:spur-phi4` (Microsoft Phi-4 14B, a third model family), which
answered all 16 of 16 concurrent test requests. The primary analysis (Gemma reader) is unchanged.

## Note (2026-11-28 23:25 EST)

The Phi-4 second reader is run only on the methods of the pre-registered comparisons (summary, chmd5 at 1400/4000,
chmd-write@1400, rolling@1400), because the Phi-4 lane is slow. The primary (Gemma) analysis is unaffected.
