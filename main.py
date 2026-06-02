import argparse
from sbs.api import Config
from sbs.tui import SBSApp


def main() -> None:
    parser = argparse.ArgumentParser(description="SkyBlock bazaar flip scanner")
    parser.add_argument("--min-price", type=int, default=10000,
                        help="Minimum buy price (default: 10000)")
    parser.add_argument("--min-vol", type=int, default=1000,
                        help="Minimum weekly volume (default: 1000)")
    parser.add_argument("--min-margin", type=float, default=0.25,
                        help="Minimum margin percentage (default: 0.25)")
    parser.add_argument("--min-rebound", type=float, default=0.15,
                        help="Minimum rebound percentage (default: 0.15)")
    parser.add_argument("--cache-duration", type=int, default=300,
                        help="Bazaar cache TTL in seconds (default: 300)")
    parser.add_argument("--rebound-cache-duration", type=int, default=86400,
                        help="Rebound cache TTL in seconds (default: 86400)")
    parser.add_argument("--request-delay", type=float, default=0.2,
                        help="Delay between API requests (default: 0.2)")
    parser.add_argument("--max-retries", type=int, default=3,
                        help="Max API retries (default: 3)")
    parser.add_argument("--workers", type=int, default=5,
                        help="Thread pool workers (default: 5)")
    args = parser.parse_args()

    config = Config(
        min_price=args.min_price,
        min_vol=args.min_vol,
        min_margin=args.min_margin,
        min_rebound=args.min_rebound,
        cache_duration=args.cache_duration,
        rebound_cache_duration=args.rebound_cache_duration,
        request_delay=args.request_delay,
        max_retries=args.max_retries,
        workers=args.workers,
    )

    app = SBSApp(config=config)
    app.run()


if __name__ == "__main__":
    main()
