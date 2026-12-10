"""Historical team strength, form and expected-goals modelling."""

import math
from collections import defaultdict


def _validate_match(match, index):
    if not isinstance(match, dict):
        raise ValueError(f"Match {index} must be an object.")

    home = match.get("home_team")
    away = match.get("away_team")
    hg = match.get("home_goals")
    ag = match.get("away_goals")

    if not isinstance(home, str) or not home.strip():
        raise ValueError(f"Match {index}: invalid home team.")
    if not isinstance(away, str) or not away.strip():
        raise ValueError(f"Match {index}: invalid away team.")
    if home.strip().casefold() == away.strip().casefold():
        raise ValueError(f"Match {index}: teams must be different.")

    for name, value in (("home_goals", hg), ("away_goals", ag)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"Match {index}: {name} must be a non-negative integer.")

    return home.strip(), away.strip(), hg, ag


def validate_matches(matches, minimum=1):
    if not isinstance(matches, (list, tuple)) or len(matches) < minimum:
        raise ValueError(f"At least {minimum} historical matches are required.")

    return [_validate_match(match, i) for i, match in enumerate(matches)]


def team_form(matches, team, window=5):
    """Summarize a team's most recent matches in chronological input order."""
    if not isinstance(team, str) or not team.strip():
        raise ValueError("team is required.")
    if isinstance(window, bool) or not isinstance(window, int) or not 1 <= window <= 30:
        raise ValueError("window must be between 1 and 30.")

    validated = validate_matches(matches)
    name = team.strip().casefold()
    recent = []

    for match, (home, away, hg, ag) in zip(matches, validated):
        if home.casefold() == name:
            scored, conceded = hg, ag
        elif away.casefold() == name:
            scored, conceded = ag, hg
        else:
            continue

        points = 3 if scored > conceded else 1 if scored == conceded else 0
        recent.append({
            "goals_for": scored,
            "goals_against": conceded,
            "points": points,
            "result": "W" if points == 3 else "D" if points == 1 else "L",
        })

    recent = recent[-window:]
    count = len(recent)

    return {
        "team": team.strip(),
        "matches": count,
        "wins": sum(item["result"] == "W" for item in recent),
        "draws": sum(item["result"] == "D" for item in recent),
        "losses": sum(item["result"] == "L" for item in recent),
        "points": sum(item["points"] for item in recent),
        "goals_for": sum(item["goals_for"] for item in recent),
        "goals_against": sum(item["goals_against"] for item in recent),
        "points_per_match": (
            sum(item["points"] for item in recent) / count if count else 0.0
        ),
        "recent_results": [item["result"] for item in recent],
    }


def calculate_elo_ratings(
    matches,
    *,
    initial_rating=1500.0,
    k_factor=20.0,
    home_advantage=60.0,
):
    """Replay matches in supplied chronological order using Elo updates."""
    validated = validate_matches(matches)

    for name, value in (
        ("initial_rating", initial_rating),
        ("k_factor", k_factor),
        ("home_advantage", home_advantage),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be numeric.")
        if not math.isfinite(value):
            raise ValueError(f"{name} must be finite.")

    if initial_rating <= 0 or k_factor <= 0 or home_advantage < 0:
        raise ValueError("Invalid Elo configuration.")

    ratings = defaultdict(lambda: float(initial_rating))
    history = []

    for index, (home, away, hg, ag) in enumerate(validated):
        home_before = ratings[home]
        away_before = ratings[away]

        expected_home = 1 / (
            1 + 10 ** ((away_before - home_before - home_advantage) / 400)
        )

        actual_home = 1.0 if hg > ag else 0.5 if hg == ag else 0.0
        change = k_factor * (actual_home - expected_home)

        ratings[home] = home_before + change
        ratings[away] = away_before - change

        history.append({
            "match_index": index,
            "home_team": home,
            "away_team": away,
            "home_rating_before": home_before,
            "away_rating_before": away_before,
            "home_rating_after": ratings[home],
            "away_rating_after": ratings[away],
        })

    return {
        "ratings": dict(ratings),
        "history": history,
        "matches_processed": len(validated),
    }


def estimate_expected_goals(
    historical_matches,
    home_team,
    away_team,
    *,
    smoothing=5.0,
):
    """
    Estimate scoring rates using historical home/away attack and defence.

    Smoothing shrinks teams with limited observations towards league averages.
    The caller must supply historical matches only, never future fixtures.
    """
    validated = validate_matches(historical_matches, minimum=3)

    if not isinstance(home_team, str) or not home_team.strip():
        raise ValueError("home_team is required.")
    if not isinstance(away_team, str) or not away_team.strip():
        raise ValueError("away_team is required.")
    if home_team.strip().casefold() == away_team.strip().casefold():
        raise ValueError("Teams must be different.")
    if isinstance(smoothing, bool) or not isinstance(smoothing, (int, float)):
        raise ValueError("smoothing must be numeric.")
    if not math.isfinite(smoothing) or smoothing <= 0:
        raise ValueError("smoothing must be positive and finite.")

    home_goals = away_goals = 0
    home_count = away_count = 0
    stats = defaultdict(lambda: {
        "home_scored": 0, "home_conceded": 0, "home_games": 0,
        "away_scored": 0, "away_conceded": 0, "away_games": 0,
    })

    for home, away, hg, ag in validated:
        home_goals += hg
        away_goals += ag
        home_count += 1
        away_count += 1

        stats[home]["home_scored"] += hg
        stats[home]["home_conceded"] += ag
        stats[home]["home_games"] += 1

        stats[away]["away_scored"] += ag
        stats[away]["away_conceded"] += hg
        stats[away]["away_games"] += 1

    league_home = home_goals / home_count
    league_away = away_goals / away_count

    if league_home <= 0 or league_away <= 0:
        raise ValueError("Historical data has insufficient scoring variation.")

    def smoothed_ratio(goals, games, baseline):
        rate = (goals + smoothing * baseline) / (games + smoothing)
        return rate / baseline

    h = stats[home_team.strip()]
    a = stats[away_team.strip()]

    home_attack = smoothed_ratio(
        h["home_scored"], h["home_games"], league_home
    )
    home_defence = smoothed_ratio(
        h["home_conceded"], h["home_games"], league_away
    )
    away_attack = smoothed_ratio(
        a["away_scored"], a["away_games"], league_away
    )
    away_defence = smoothed_ratio(
        a["away_conceded"], a["away_games"], league_home
    )

    expected_home = league_home * home_attack * away_defence
    expected_away = league_away * away_attack * home_defence

    return {
        "home_team": home_team.strip(),
        "away_team": away_team.strip(),
        "expected_home_goals": expected_home,
        "expected_away_goals": expected_away,
        "league_home_average": league_home,
        "league_away_average": league_away,
        "team_strength": {
            "home_attack": home_attack,
            "home_defence": home_defence,
            "away_attack": away_attack,
            "away_defence": away_defence,
        },
        "historical_matches_used": len(validated),
        "smoothing": float(smoothing),
        "execution": False,
    }
