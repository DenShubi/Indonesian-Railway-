"""Zip the GTFS feed in gtfs/ into data/gtfs_java.zip, the copy that is published.

Only the feed's own files go in, the ones build_gtfs.py writes. gtfs/ also
holds segments.txt, the segment library build_shapes.py writes, which is no
GTFS file and would add 12,000 rows no consumer reads; the shapes carry its
geometry already.

Usage:  python scripts/package.py
"""
import pathlib
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_gtfs import FEED   # noqa: E402

G = ROOT / 'gtfs'
ZIP = ROOT / 'data' / 'gtfs_java.zip'
STAMP = (2026, 12, 1, 0, 0, 0)    # the day GAPEKA 2026 takes effect


def main() -> None:
    missing = [name for name in FEED if not (G / name).exists()]
    if missing:
        raise SystemExit(f'gtfs/ lacks {", ".join(missing)}; run scripts/build_gtfs.py first')
    with zipfile.ZipFile(ZIP, 'w', zipfile.ZIP_DEFLATED) as z:
        for name in FEED:
            # A fixed timestamp and LF line ends, so an unchanged feed zips to
            # unchanged bytes, whether git checked it out with CRLF or not.
            info = zipfile.ZipInfo(name, date_time=STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, (G / name).read_bytes().replace(b'\r\n', b'\n'))
    print(f'packaged {ZIP.relative_to(ROOT)}: {ZIP.stat().st_size / 1e6:.2f} MB')
    for name in FEED:
        with open(G / name, encoding='utf-8') as fh:
            print(f'   {name:<16}{sum(1 for _ in fh) - 1:>7} rows')


if __name__ == '__main__':
    main()
