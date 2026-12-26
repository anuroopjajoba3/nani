"""How likely is the held-out test to prove a real improvement? Prints the numbers quoted in PROTOCOL.md.

    python -m experiment.power

Assumptions: the list fixes a share of the sentences and breaks a few (2% of those already heard). With "shared" at
0 every sentence behaves independently. With "shared" at 1, all sentences about one word behave the same.
"""
from math import comb


def two_sided(better, worse):
    """Exact McNemar test, which is also the exact sign test: only the pairs that changed carry information."""
    n, k = better + worse, min(better, worse)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0


def chance_of_proof(n, better, worse):
    """The chance of p < 0.05 in the right direction, for n pairs that each improve or get worse with these odds."""
    same = max(0.0, 1 - better - worse)
    return sum(comb(n, b) * comb(n - b, c) * better ** b * worse ** c * same ** (n - b - c)
               for b in range(n + 1) for c in range(n - b + 1) if b > c and two_sided(b, c) < 0.05)


def changes(before, after, broken=0.02):
    """The odds that one sentence is fixed, and that one is broken, for recall going from before to after."""
    worse = broken * before
    return after - before + worse, worse


def word_changes(better, worse, shared, sentences=2):
    """The same odds for a word tested in several sentences. It improves if more of them are heard than before."""
    apart = [0.0, 0.0]
    for b in range(sentences + 1):
        for w in range(sentences - b + 1):
            if b != w:
                apart[b < w] += (comb(sentences, b) * comb(sentences - b, w) * better ** b * worse ** w
                                 * (1 - better - worse) ** (sentences - b - w))
    return tuple(shared * together + (1 - shared) * a for together, a in zip((better, worse), apart))


if __name__ == "__main__":
    print("Chance of proving a real rise in recall, sentence by sentence (independent sentences)")
    rises = ((.5, .6), (.5, .7), (.5, .8), (.7, .85), (.8, .9))
    print("sentences  " + "  ".join(f"{a:.0%} to {b:.0%}" for a, b in rises))
    for n in (20, 40, 60, 80):
        print(f"{n:9d}  " + "  ".join(f"{chance_of_proof(n, *changes(*r)):10.0%}" for r in rises))
    print("\nThe same rise from 50% to 70%, word by word, with 20 words")
    print("shared  2 sentences each  3 sentences each")
    for shared in (0, .25, .5, 1):
        print(f"{shared:6}  " + "  ".join(f"{chance_of_proof(20, *word_changes(*changes(.5, .7), shared, m)):16.0%}" for m in (2, 3)))
    print("\nWords that must improve for p < 0.05:", {w: next(b for b in range(21) if b > w and two_sided(b, w) < .05) for w in (0, 1, 2)}, "(by number that got worse)")
