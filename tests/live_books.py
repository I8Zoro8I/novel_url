"""Sample public books without writing to a user library."""
import argparse
from contextlib import closing

from backend.crawler.engine import discover, pages
from backend.crawler.network import Network, normal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urls", nargs="+", help="Public book URLs you have permission to access")
    args = parser.parse_args()
    failures = 0
    with closing(Network()) as net:
        for url in args.urls:
            try:
                site, book, chapters = discover(net, normal(url))
                samples = []
                for i in sorted({0, len(chapters) // 2, len(chapters) - 1}):
                    first = site.page(net, chapters[i]["url"])
                    parts = pages(site, net, first, site.next_body, lambda: None, 80)
                    samples.append(sum(len(site.parse_chapter(soup)) for _, soup in parts))
                print(f"OK {book['title']}: {len(chapters)} chapters; sample characters {samples}; {book['url']}",
                      flush=True)
            except Exception as exc:
                failures += 1
                print(f"FAIL {url}: {exc}", flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
