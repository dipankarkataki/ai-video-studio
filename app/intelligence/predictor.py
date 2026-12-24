"""Small, channel-local ridge models; only 7-day outcomes are training labels."""
import math
import statistics
from datetime import datetime, timezone

from app.db.autonomy import AutonomyStore

MIN_SAMPLES = 10
MAX_SAMPLES = 80
PRIORS = {"ctr": 0.05, "avg_pct": 35., "views_7d": 100.}
MIN_WIDTH = {"ctr": 0.015, "avg_pct": 8., "views_7d": 0.5}
UPPER = {"ctr": 1., "avg_pct": 100., "views_7d": math.inf}
HOOKS = ("cold_open", "question", "promise", "mystery")


def _number(value, default=0.):
    return float(value) if not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) else default


def _clip(value, lo, hi):
    return max(lo, min(hi, value))


def _encode(metric, value):
    return math.log1p(value) if metric == "views_7d" else value


def _features(raw, baseline):
    title = str(raw.get("title") or "")
    hour = int(_number(raw.get("publish_hour"), -1)) // 6
    return [float(raw.get("format") == "short"), _clip(_number(raw.get("trend_velocity"), 1.) - 1., -1., 3.),
            _clip(_number(raw.get("freshness_score")), 0., 1.), *[float(raw.get("hook_type") == h) for h in HOOKS],
            _clip((_number(raw.get("target_wpm"), 150.) - 150.) / 60., -2., 2.),
            *[float(hour == h) for h in range(4)], min(len(title), 100) / 100., float("?" in title or "？" in title),
            float(any(c.isdigit() for c in title)), baseline["ctr"] * 5., baseline["avg_pct"] / 100.,
            math.log1p(baseline["views_7d"]) / 10.]


def video_features(video, project, published_at):
    from app.studio import genres

    d = project or {}
    brief = d.get("brief") or {}
    settings = d.get("settings") or {}
    hooks = brief.get("hooks") or []
    choice = brief.get("best_hook")
    hook = hooks[choice] if isinstance(choice, int) and 0 <= choice < len(hooks) else {}
    return {**(brief.get("forecast_features") or {}), "title": video["title"],
            "format": "short" if video.get("short") else "long",
            "hook_type": hook.get("type"), "target_wpm": genres.get(settings.get("genre"))["wpm"] if d else None,
            "publish_hour": datetime.fromtimestamp(published_at, timezone.utc).hour if published_at else None}


def idea_features(detail, demand):
    from app.media import frame
    from app.studio import channels, genres, prefs

    idea, plan = detail.get("idea") or {}, detail.get("video") or {}
    profile = channels.get(detail.get("profile")) or {}
    short = (profile.get("orientation") or prefs.value("VIDEO_ORIENTATION")) == frame.VERTICAL and (plan.get("minutes") or 0) <= 3
    niche = (demand.get("genres") or {}).get(genres.main(idea.get("genre") or genres.DEFAULT_GENRE)) or {}
    titles = plan.get("titles_hi") or [idea.get("title_hi", "")]
    age = max(0., datetime.now(timezone.utc).timestamp() - _number(demand.get("at")))
    return {"title": titles[0], "format": "short" if short else "long", "hook_type": "cold_open",
            "trend_velocity": niche.get("momentum"), "freshness_score": 2 ** (-age / 604800) if niche else 0.,
            "target_wpm": genres.get(idea.get("genre"))["wpm"]}


def _ridge(rows, penalty=1.):
    n = len(rows[0][0]) + 1
    matrix = [[0.] * (n + 1) for _ in range(n)]
    for i in range(1, n):
        matrix[i][i] = penalty
    for features, target in rows:
        x = [1., *features]
        for i in range(n):
            for j, value in enumerate(x):
                matrix[i][j] += x[i] * value
            matrix[i][-1] += x[i] * target
    for i in range(n):
        pivot = matrix[i][i]
        matrix[i] = [v / pivot for v in matrix[i]]
        for j in range(i + 1, n):
            scale = matrix[j][i]
            matrix[j] = [a - scale * b for a, b in zip(matrix[j], matrix[i], strict=True)]
    weights = [0.] * n
    for i in reversed(range(n)):
        weights[i] = matrix[i][-1] - sum(matrix[i][j] * weights[j] for j in range(i + 1, n))
    return weights


def _apply(weights, features):
    return sum(w * x for w, x in zip(weights, [1., *features], strict=True))


class ImpactPredictor:
    def __init__(self, store=None):
        self.store = store or AutonomyStore()

    def train(self, channel_id):
        snapshots = self.store.list("horizon_snapshots", channel_id=channel_id, horizon_hours=168)
        snapshots = sorted(snapshots, key=lambda r: r["captured_at"])[-MAX_SAMPLES:]
        history = []
        for row in snapshots:
            m = row["metrics_json"]
            targets = {"ctr": m.get("ctr"), "avg_pct": m.get("avg_pct"), "views_7d": m.get("views")}
            targets = {k: float(v) for k, v in targets.items() if 0 <= _number(v, -1.) <= UPPER[k]}
            raw = m.get("features") or {"title": m.get("title"), "format": m.get("format")}
            published = row["captured_at"] - _number(m.get("observed_age_hours"), 168.) * 3600
            history.append((row["captured_at"], published, raw, targets))

        def priors(items, fmt):
            peers = [entry[-1] for entry in items if entry[2].get("format") == fmt]
            all_metrics = [entry[-1] for entry in items]
            return {k: statistics.median([m[k] for m in peers if k in m] or [m[k] for m in all_metrics if k in m] or [default])
                    for k, default in PRIORS.items()}

        models = {}
        for metric in PRIORS:
            def examples(held=None, metric=metric):
                available = [r for i, r in enumerate(history) if i != held]
                return [(_features(raw, priors([r for r in available if r[0] < published], raw.get("format"))),
                         _encode(metric, targets[metric]))
                        for _, published, raw, targets in available if metric in targets]

            rows = examples()
            if len(rows) < MIN_SAMPLES:
                models[metric] = (None, None, len(rows))
                continue
            errors = []
            for i, (_, published, raw, targets) in enumerate(history):
                if metric not in targets:
                    continue
                baseline = priors([r for j, r in enumerate(history) if j != i and r[0] < published], raw.get("format"))
                errors.append(_encode(metric, targets[metric]) - _apply(_ridge(examples(i)), _features(raw, baseline)))
            models[metric] = (_ridge(rows), max(MIN_WIDTH[metric], statistics.stdev(errors)), len(rows))
        return models, {f: priors(history, f) for f in ("short", "long")}

    def _forecast(self, raw, trained):
        models, baselines = trained
        baseline = baselines.get(raw.get("format"), baselines["long"])
        features = _features(raw, baseline)
        answer = {}
        for metric, (weights, residual, n) in models.items():
            value = _apply(weights, features) if weights else _encode(metric, baseline[metric])
            e = 1.645 * residual if weights else {"ctr": 0.15, "avg_pct": 45., "views_7d": 2.3}[metric]

            def decode(x, metric=metric):
                return _clip(math.expm1(_clip(x, -1., 700.)) if metric == "views_7d" else x, 0., UPPER[metric])

            answer[metric] = {"expected": decode(value), "interval_90": [decode(value - e), decode(value + e)],
                              "samples": n, "method": "ridge_loo" if weights else "channel_prior"}
        return answer

    def predict(self, channel_id, features):
        return self._forecast(features, self.train(channel_id))

    def rank_ideas(self, channel_id, candidates):
        trained = self.train(channel_id)
        rows = []
        for candidate in candidates:
            features = candidate.get("features") or candidate
            forecast = self._forecast(features, trained)
            score = lambda field: (math.log1p(field("views_7d")) + 5 * field("ctr") + field("avg_pct") / 100.)  # noqa: E731
            impact = score(lambda m: forecast[m]["expected"])
            upper = score(lambda m: forecast[m]["interval_90"][1])
            rows.append({**candidate, "forecast": forecast, "impact_score": impact, "ucb_score": impact + 0.25 * (upper - impact)})
        return sorted(rows, key=lambda r: r["ucb_score"], reverse=True)


def rank_ideas(channel_id, candidates):
    return ImpactPredictor().rank_ideas(channel_id, candidates)
