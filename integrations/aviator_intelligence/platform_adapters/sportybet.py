"""SportyBet Aviator historical-data import adapter.

This adapter deliberately supports local, user-provided files only.
It does not access accounts, place bets, or call undocumented endpoints.
"""

from ..data_sources import load_history


class SportyBetAviatorAdapter:
    platform = "sportybet"
    game_id = "aviator"

    def import_file(self, path, *, provider="unspecified"):
        return load_history(
            path,
            platform=self.platform,
            provider=provider,
            game_id=self.game_id,
        )
