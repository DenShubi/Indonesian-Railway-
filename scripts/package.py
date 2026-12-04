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
UNIX = 3                          # ZipInfo.create_system: the made-on-Unix mark
FILE_644 = 0o100644 << 16         # ZipInfo.external_attr: a regular file, rw-r--r--


def zip_feed(src: pathlib.Path, dest: pathlib.Path, names=FEED) -> None:
    """Zip `names` from `src` into `dest`, the same bytes on any platform
    whose Python links the same deflate library.

    Each entry is stamped STAMP, not the time it was zipped; its line ends
    are LF, whether git checked the file out with CRLF or not; and it says it
    was made on Unix, as a regular rw-r--r-- file. Left to itself, ZipInfo
    marks an entry made on MS-DOS (0) on Windows and on Unix (3) elsewhere, so
    one feed zipped to different bytes by platform.

    What this cannot fix is the compressed data itself. Deflate fixes the
    format, not the encoder's choices: zlib and zlib-ng can compress the same
    bytes differently and both decompress correctly, and some Python builds
    link zlib-ng. So the zip is byte-identical between builds using the same
    zlib, and holds the same files, byte for byte once unzipped, everywhere.
    """
    with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as z:
        for name in names:
            info = zipfile.ZipInfo(name, date_time=STAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = UNIX
            info.external_attr = FILE_644
            z.writestr(info, (src / name).read_bytes().replace(b'\r\n', b'\n'))


def main() -> None:
    missing = [name for name in FEED if not (G / name).exists()]
    if missing:
        raise SystemExit(f'gtfs/ lacks {", ".join(missing)}; run scripts/build_gtfs.py first')
    zip_feed(G, ZIP)
    print(f'packaged {ZIP.relative_to(ROOT)}: {ZIP.stat().st_size / 1e6:.2f} MB')
    for name in FEED:
        with open(G / name, encoding='utf-8') as fh:
            print(f'   {name:<16}{sum(1 for _ in fh) - 1:>7} rows')


if __name__ == '__main__':
    main()
