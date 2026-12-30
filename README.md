# Specials Planner

A website for planning Woolworths shopping around specials. It covers about 24,600 products.

- **Deals:** search every product and filter by department, on special or half price.
- **Product history:** each product shows its price-history chart, how often it goes on special, and when the next special is likely.
- **Carts:** save preset carts. A **savings-maximiser** cart tells you how many of each item to buy while it's on special so you're covered until the next special.

Carts are saved in each visitor's own browser.

## How it updates

A GitHub Actions workflow (`.github/workflows/pages.yml`) runs every day at 01:30 UTC, which is 12:30pm AEDT. It:

1. downloads the latest Woolworths price history from [hotprices.org](https://hotprices.org)
2. runs `scripts/build_data.py` to work out each product's special pattern
3. publishes `site/` with the fresh data to GitHub Pages

To refresh straight away, go to **Actions → Refresh prices and publish site → Run workflow**.

GitHub pauses scheduled workflows in a repository after 60 days with no activity. If that happens, GitHub emails you, and you re-enable the workflow from the Actions tab.

## Run it locally

```bash
python scripts/build_data.py --out site
python -m http.server 8000 --directory site
```

Then open <http://localhost:8000>. To run the tests: `node tests/planner.test.js`.

## Notes

- **Online prices:** these are Woolworths online prices for one region. In-store prices can differ.
- **Multi-buy deals** like "2 for $5" aren't shown.
- **Data source:** hotprices.org is an open-source volunteer project. This site downloads its data once a day.
- **Not affiliated with Woolworths.**
