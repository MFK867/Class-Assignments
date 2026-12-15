"""Generate a synthetic, anonymised student-activity dataset.

No real student data is used. Each row is a pseudonymous student with
learning-activity features and an `at_risk` label drawn from a known
logistic relationship plus noise, so results are reproducible.
"""
import argparse
import numpy as np
import pandas as pd

FEATURES = [
    "logins_7d",
    "missed_submissions",
    "avg_quiz",
    "attendance_rate",
    "forum_posts_30d",
    "days_since_last_login",
]


def generate(n: int, seed: int, shift: float = 0.0, term: int = 1) -> pd.DataFrame:
    """`shift` > 0 simulates data drift (e.g. a new LMS logs fewer logins).

    `term=2` also simulates concept drift: after a move to blended teaching,
    online forum activity matters more and in-person attendance matters less.
    """
    rng = np.random.default_rng(seed)
    if term == 2:
        shift = max(shift, 1.0)
    logins = rng.poisson(lam=max(0.5, 9 - 4 * shift), size=n)
    missed = rng.poisson(lam=1.2 + shift, size=n)
    quiz = np.clip(rng.normal(0.68 - 0.05 * shift, 0.15, n), 0, 1)
    attendance = np.clip(rng.beta(8, 2, n) - 0.05 * shift, 0, 1)
    forum = rng.poisson(lam=4, size=n)
    since_login = np.clip(rng.exponential(3 + 2 * shift, n), 0, 60)

    # True (hidden) risk relationship, with an interaction term the
    # linear v1 model cannot capture but the tree-based v2 model can.
    w_att, w_forum, w_login = (-3.0, -0.05, -0.18) if term == 1 else (-0.5, -0.45, -0.02)
    intercept = -1.0 if term == 1 else -3.4
    z = 1.2 * (
        intercept
        + w_login * logins
        + 0.75 * missed
        - 4.0 * (quiz - 0.65)
        + w_att * (attendance - 0.8)
        + w_forum * (forum - 4)
        + 0.12 * since_login
        + 1.2 * ((missed >= 3) & (quiz < 0.55))
    )
    p = 1 / (1 + np.exp(-z))
    at_risk = rng.binomial(1, p)

    return pd.DataFrame(
        {
            "student_ref": [f"p-{i:05d}" for i in range(n)],
            "logins_7d": logins,
            "missed_submissions": missed,
            "avg_quiz": quiz.round(3),
            "attendance_rate": attendance.round(3),
            "forum_posts_30d": forum,
            "days_since_last_login": since_login.round(1),
            "at_risk": at_risk,
        }
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--shift", type=float, default=0.0)
    ap.add_argument("--term", type=int, default=1)
    ap.add_argument("--out", default="data/students.csv")
    a = ap.parse_args()
    df = generate(a.n, a.seed, a.shift, a.term)
    import os

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    df.to_csv(a.out, index=False)
    print(f"wrote {len(df)} rows to {a.out}; at-risk share = {df.at_risk.mean():.3f}")
