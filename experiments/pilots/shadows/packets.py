"""Model request packing and correction variance. No network or GPU is timed."""

import csv
import math

import numpy as np

P, WIDTH, GROUPS, BATCHES, SEED = 0.1, 64, 64, 32768, 20261219
SHAPE = (BATCHES, GROUPS)


def expected_packed(n):
    """E[ceil(K/WIDTH)] for K ~ Binomial(n,P), summing the finite PMF."""
    logp, logq = math.log(P), math.log1p(-P)

    def term(k):
        log_mass = (
            math.lgamma(n + 1)
            - math.lgamma(k + 1)
            - math.lgamma(n - k + 1)
            + k * logp
            + (n - k) * logq
        )
        return ((k + WIDTH - 1) // WIDTH) * math.exp(log_mass)

    return math.fsum(term(k) for k in range(1, n + 1))


def main():
    rng = np.random.default_rng(SEED)
    half = WIDTH // 2
    # In each group, count selected even and odd slots. These counts suffice
    # for the fixed correction vectors (+1,+1,...) and (+1,-1,+1,-1,...).
    even, odd = rng.binomial(half, P, size=(2, *SHAPE)).astype(np.int16)
    block = rng.binomial(1, P, size=SHAPE).astype(np.int16) * half
    rows = []
    for mode, a, b in [("independent", even, odd), ("block", block, block)]:

        def add(metric, theory, observed, mode=mode):
            rows.append((mode, metric, float(theory), float(observed)))

        independent = mode == "independent"
        count = a + b
        prob = 1 - (1 - P) ** WIDTH if independent else P
        add("nonempty_probability_per_group", prob, (count > 0).mean())
        # Batch contains GROUPS groups for one destination. Without packing,
        # send one packet per nonempty group. With packing, fill to WIDTH first.
        add("requests_per_batch", GROUPS * WIDTH * P, count.sum(axis=1).mean())
        add("packets_before_per_batch", GROUPS * prob, (count > 0).sum(axis=1).mean())
        packed = (count.sum(axis=1) + WIDTH - 1) // WIDTH
        theory = expected_packed(GROUPS * WIDTH) if independent else GROUPS * P
        add("packets_after_per_batch", theory, packed.mean())
        # One group = one pixel's WIDTH corrections. Horvitz-Thompson mean.
        # Var for independent thinning = (1-P)/P * sum(c_i^2) / WIDTH^2.
        # A shared Bernoulli gate instead gives (1-P)/P * mean(c_i)^2.
        for case, sign in [("aligned", 1), ("opposing_pairs", -1)]:
            true_mean = (1 + sign) / 2
            estimate = (a + sign * b) / (P * WIDTH)
            variance = (1 - P) / P * (1 / WIDTH if independent else true_mean**2)
            add(case + "_mean", true_mean, estimate.mean())
            add(case + "_variance", variance, estimate.var(ddof=1))
    with open("packets.csv", "w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(["selection", "metric", "theoretical", "empirical"])
        writer.writerows(rows)
    print(
        f"{BATCHES:,} batches, {GROUPS} groups per batch, {WIDTH} slots, p={P}, seed={SEED}"
    )
    print(f"{'selection':13} {'metric':34} {'theoretical':>15} {'empirical':>15}")
    for mode, metric, theory, observed in rows:
        print(f"{mode:13} {metric:34} {theory:15.9f} {observed:15.9f}")


if __name__ == "__main__":
    main()
