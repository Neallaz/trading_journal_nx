class TradingViewPaperTradingAdapter:
    """Placeholder: live DOM scraping is intentionally not enabled or claimed as supported."""
    def __init__(self, page): self.page = page
    async def collect(self):
        raise NotImplementedError(
            'Automatic TradingView panel scraping is not enabled. Export the desired Paper Trading or broker tab as CSV and use tools/import_csv.py.'
        )
