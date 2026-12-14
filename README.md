# Indonesian Railway Visualizer

A 3D map of every train on Java, animated from the published timetables —
inspired by [Mini Tokyo 3D](https://minitokyo3d.com/), built on a stack that needs
no API keys and costs nothing to run.

The source is **GAPEKA 2026**, the national train-path timetable for Java (decree
KP-DJKA 116/2026 of the Directorate General of Railways), **valid from 1 December
2026**. It prints every train station by station, and the map draws all of it:
**2,089 timetabled runs**, covering 1,811 of the register's 1,815 trains —
commuter, intercity, local, airport and freight — through **466 stations**, over
real OpenStreetMap track. Every printed time is hit exactly.

The app opens on **All Java**, titled *Every Train on Java*. The three KAI
Commuter networks it started with are still one click away, each looking as it
always did:

| View | Lines | Runs |
| --- | --- | --- |
| **All Java** (default) | 144 routes: Commuter 18, Intercity 89, Local 5, Airport 3, Freight 29 | 2,089 (135 FAKULTATIF) |
| **Surabaya** (Wilayah 8) | Dhoho, Penataran, Supas, Arjonegoro, Jenggala, Blorasura | 70 |
| **Bandung** (Wilayah 2) | Bandung Raya, Garut, Walahar, Jatiluhur | 58 |
| **Yogyakarta** (Wilayah 6) | Yogyakarta, Prameks | 44 (7 FAKULTATIF) |

> **Scheduled positions, not live GPS.** No public realtime feed exists for these
> networks, so trains are placed from the published timetable. Where a train is drawn
> is where it is *booked* to be.

## Running it

```bash
npm install
npm run dev
```

Then open the URL Vite prints. Other scripts:

```bash
npm run build            # typecheck + production build into dist/
npm run preview          # serve the production build
npm run check            # typecheck only
npm test                 # the TypeScript tests (vitest)
npm run test:py          # the pipeline's tests (python -m pytest -q)
npm run verify:geometry  # the bundle's structure: segments, trips, keyframes
npm run verify:gapeka    # GAPEKA 2026 against itself, and the bundle against it
```

`npm run dev` and `npm run build` both copy `data/bundle.json` into `public/data/`
first, so the Python pipeline's output stays the single source of truth. The
bundle is 2.55 MB raw and about 0.55 MB gzipped, as GitHub Pages serves it.

## What you see

- **All Java** is the default view. The view picker beside the title, and the
  region buttons at the top of the Lines panel, switch to Surabaya, Bandung or
  Yogyakarta, each listing only its published lines.
- **The Lines panel groups routes by family**: Commuter, Intercity, Local,
  Airport and Freight, each foldable, with a colour dot, name and run count per
  line. The Commuter Line routes are listed under Commuter by the name they ride
  under, although the register files most of the regional ones (and Merak) as
  *Ekonomi Lokal*; their track still takes the Local colour on the island.
  Commuter always starts open, any other group with more than twelve lines
  starts folded, and a fold you make is remembered per view.
- **FAKULTATIF runs are hidden by default.** They are paths GAPEKA reserves so a
  train may run on days the document does not name. A switch at the foot of the Lines panel
  shows them; a line you switched off stays off when they come on.
- **A pass is never a call.** An express runs through the stations it passes
  without braking, and they appear neither on the station's departures board nor
  in the train's route diagram, which lists stops only.
- **`≈` marks an estimated time**, drawn in the muted style: the timetable
  prints no time for that row, so one is placed by distance between the printed
  times either side (see *Known gaps*). The train card and the departures board
  each say once what the mark means.
- **Track is coloured by category.** On the island, each piece of track takes
  the colour of the highest-priority category among the visible runs on it —
  commuter, then intercity, local and airport — and freight-only track is a
  neutral grey (`#73787f`). With a region or a single line selected, every
  segment takes its own line's colour, and the twelve published regional lines
  keep the colours they have always had. Every colour the build makes holds 3:1
  (WCAG 2.1, 1.4.11) against the map's land and the panels' ink. Four published
  lines do not — Jenggala, Garut, Penataran and Supas — and keep their colours
  over a casing in a darker shade of themselves, at 3.5:1.
- **Stations are ranked** junction (three or more lines leave it), terminus
  (runs begin or end there, or the track does) or other. In the island view,
  below zoom 9, only termini and junctions are drawn, so the lines keep their
  colour rather than turning into dashed chains of dots. Where a station's
  trains stop at more than one routing point (Brumbung, Solo Balapan, Cirebon
  Prujakan), it has a dot at each, under one name, so every dwelling train
  stands on a dot. The eleven halts no source places are labelled with the
  estimate mark, `≈ Karet`, and so are their departures boards.

## How it works

| Piece | What it does |
| --- | --- |
| `src/data/bundle.ts` | Loads `bundle.json`, assembles each trip's line from the shared segments, and indexes trips by route and stops (never passes) by station |
| `src/sim/clock.ts` | Time-of-day cursor in Asia/Jakarta: play/pause, 1x–300x, scrub, back to live |
| `src/sim/trains.ts` | Which trains are running and where; the motion model below |
| `src/map/basemap.ts` | MapLibre GL JS on OpenFreeMap's keyless vector tiles, flattened to greys so the railway is the only colour |
| `src/map/trackLayer.ts` | The segment library as coloured lines, by category or by line, below the building extrusions |
| `src/map/stationLayer.ts` | Station dots and labels, ranked junction, terminus or other |
| `src/map/trainLayer.ts` | A three.js custom layer: the whole fleet as one `InstancedMesh`, one draw call |
| `src/map/daylight.ts` | Time of day as a single wash over the view: blue at night, warm at either end of the day |
| `src/ui/shell.ts` | Which panels show, folding the lines panel, focus and dark mode, the phone's bottom sheet, the map controls |
| `src/ui/view.ts` | What the viewer has chosen: region, lines, FAKULTATIF; every layer asks it |
| `src/ui/linePanel.ts` | The Lines panel: region switcher, filter, the line families and the FAKULTATIF switch |
| `src/ui/tooltip.ts` | The hover card over a train: line, service, last stop and next |
| `src/ui/` | Clock and time controls (`hud.ts`), the train panel, the station's departures board, icons |

### The layout: panels floating over the map

The layout is version 1 of the design prototype, in both themes. The map fills
the window. A top bar carries the title and view picker on the left, and on the
right the caveat that positions are scheduled, not live GPS, and a mono clock
with the train count and a red live dot. The **Lines** panel floats on the left
(region, a filter field, the line families with an eye toggle per line, and the
FAKULTATIF switch pinned at its foot) and folds to a chip. Choosing a train or a
station opens its panel on the right: the train's next stop, progress and route
diagram, or the station's departures board. The time controls (play/pause,
1x-300x, Now, and a 24-hour scrubber) float at the foot of the map between the
panels, with zoom, reset, dark mode and focus mode in the map's corner.

Below 1200 px wide there is no room for both panels, so a train's or station's
panel takes the lines panel's place until it is closed; below 1180 px the caveat
drops beneath the clock. Focus mode (`F`, or the corner button; `Esc` leaves it)
hides everything but the map. It does not ask the browser for fullscreen: a real
fullscreen request can be refused, can hang behind a prompt, or - inside an
embedded frame - never settle at all. On a phone the panels take turns in a
bottom sheet (peek, half, full: tap or drag its handle) over a time bar pinned
to the foot of the screen. In every state, focus mode included, the screen says
that positions are scheduled, not live GPS.

In light mode the basemap is a "paper timetable": warm off-white land
(`#f4f3ef`) on a grey-blue sea (`#d7dee6`), with flat white panels edged by 1 px
hairlines and a light shadow. KAI red
(`#b52323`) is kept for the app mark, the primary action (Follow this train), a
selected train's service class and the live dot beside the train count. Type
is Rubik throughout, with JetBrains Mono for times and distances, where columns
have to line up. Four radii (6, 10, 18, pill) cover every corner.

The map follows Mini Tokyo 3D: a near-monochrome basemap so the only saturated
colour on screen belongs to the railway, line colours carried from the track to the
trains to the panels, a hover card over each train, and a selected train's
whole run drawn as a route diagram rather than a table. Time of day washes over the
whole view - deep blue through the night, a little warmth at dawn and dusk, nothing
at midday - so a 03:00 run reads differently from a midday one. Following a train
eases the camera onto it and then circles it at about one turn every four minutes.
Under `prefers-reduced-motion` (on Windows, *Animation effects* off) the camera
cuts instead of easing and does not circle; the trains still glide, since their
movement is the timetable itself rather than decoration.

**Dark mode** is the same layout in the design's dark tokens, on a near-black
map (`#1a1d22` land, `#0b0d11` sea). On the dark map every line colour is lifted to
OKLCH lightness 0.74 in its own hue (`brighten()` in `src/map/color.ts`), at
least 5:1 on the land. The moon button switches it; the choice is remembered,
and until one is made the system's setting decides.

### How trains move

Trains are positioned by distance along their track, not by interpolating between
station coordinates, so they follow the real curve of the line. Every timetable row
is a keyframe — time, km, station, and whether it is a pass and whether its time
is estimated.

From one stop to the next, km over time is a **monotone cubic (Fritsch-Carlson,
the PCHIP of numerical libraries) through every keyframe**, standing still at
stops. Each stop has an ease knot `EASE_KM` (2 km) from it, or half the piece
where that is shorter, so a train pulls away
and brakes over the same uniform 2 km as a simple trapezoid would, and a
stop-to-stop stretch with no pass moves exactly as that trapezoid. At a pass the
speed is the weighted harmonic mean of the average speeds either side: never zero,
and shared by the pieces either side, so speed changes smoothly through a pass
instead of stepping there. Every printed and estimated time is hit exactly.

That replaced a model that ran each leg between keyframes at the leg's own speed.
A train never braked at a pass, but its speed stepped there: by more than 2x at
463 of the 21,686 passes and more than 3x at 35, the worst KA 113 at Lempuyangan,
103 to 25 km/h. Scanned over every trip every 10 s, the cubic model has nothing
going backwards and no pass stepping speed (the largest change across one, over
the second either side, is about 3%); no train slows below 1 km/h at a pass, and
the slowest point between two passes is 20 km/h. The averages the timetable sets
still change: over the minute either side of a pass, 61 passes see more than 2x
and none 3x, now as a smooth change.

**Its limit:** the cubic can overshoot the average speed of a short piece next to
an ease knot, so the peak speed on the map rose from 129 to 135 km/h (KA 33).

### Everything here is free

- **MapLibre GL JS** — BSD-3, no token
- **OpenFreeMap** (`tiles.openfreemap.org/styles/liberty`) — keyless, no registration, no request cap
- **three.js** — MIT
- **GitHub Pages** — free hosting, deployed by `.github/workflows/deploy.yml`

There is no account to create and no key to rotate anywhere in this project.

## Deploying

The site builds and publishes itself from `.github/workflows/deploy.yml` on every
push to `main`: install, run both data verifications (`verify:geometry` and
`verify:gapeka`), build, upload, deploy.

**One setting has to be made by hand, once** - GitHub will not let a workflow turn
Pages on for its own repository:

> **Settings → Pages → Build and deployment → Source → GitHub Actions**

Two symptoms say the source is wrong. If Pages is off entirely,
`actions/deploy-pages` fails with
`Failed to create deployment (status: 404) ... Ensure GitHub Pages has been enabled`.
If it is set to **Deploy from a branch** instead, something subtler happens: GitHub
also runs its own "pages build and deployment" workflow, which publishes the
*repository root* rather than `dist/`. The two deployments then race on every push,
and the branch one serves the repo's `index.html` - the Vite entry point, which asks
the browser for `/src/main.ts` and gets a 404. A site that works one minute and is
blank the next is this, not a bug in the app.

`actions/configure-pages` does have an `enablement` input that would set this from
CI, but it needs a personal access token rather than the workflow's own
`GITHUB_TOKEN`, and a long-lived admin token is a worse thing to keep in a
repository than one click. Once the source is right, re-run the latest workflow and
the site is live at `https://<user>.github.io/<repo>/`.

The build takes its base path from `actions/configure-pages`, falling back to the
value in [vite.config.ts](vite.config.ts), so renaming the repository does not
break the published asset URLs.

While you are in Settings, the repository has no description, website or topics.
Suggested: *"3D map of every train on Java, animated from the published
timetables"*, the Pages URL as the website, and topics `openstreetmap`, `maplibre`,
`threejs`, `gtfs`, `indonesia`, `transit`, `dataviz`.

## Data

| Source | Used for | Licence |
| --- | --- | --- |
| GAPEKA 2026 for Java, decree KP-DJKA 116/2026 (Directorate General of Railways), valid from 1 December 2026; read from the committed text cache in `data/gapeka/2026/` | Every run's stations, times and stop/pass kind; the register (category, service, operator, km, REGULER or FAKULTATIF); the distance tables, as a check | Official timetable data, republished for public information |
| OpenStreetMap, island-wide caches in `data/osm/java/` (plus the yard and siding track of two stations, in `sidings.geojson`) | Rail alignments and station positions | ODbL - (c) OpenStreetMap contributors |

**Superseded sources.** The three KAI Commuter timetable PDFs in `Train
Timetables/` (Surabaya, Bandung, Yogyakarta) and the GAPEKA 2025 register
(`Train Timetables/GAPEKA Jadwal Kereta.pdf`, decree KP-DJKA 224/2024) were this
project's sources until GAPEKA 2026, which covers the same networks under current
numbering and prints every train station by station. They are no longer read for
trains or times. The files stay in the repository, as do the scripts and outputs
that read them (`parse_timetable.py`, `build_java_network.py`,
`data/trips_parsed.json`, the regional OSM caches); nothing in the build reads
them. The one exception is the 2025 register's page cache,
`data/gapeka/2025/pages.json`, kept only for the distance-table corridor the 2026
edition does not print (see *Known gaps*).

This project is **not affiliated with KAI, KAI Commuter, DJKA or any operator**.
Do not use it to catch a train.

### The source document

GAPEKA 2026 (*Grafik Perjalanan Kereta Api*, "KP DJKA 116 TAHUN 2026 GAPEKA
JAWA") is an official decree of the Directorate General of Railways (DJKA),
Indonesia's Ministry of Transportation: 1,887 pages and 61 MB. **The PDF is not
committed** — git keeps every version of a binary forever, and 61 MB is past
GitHub's warning threshold. What is committed, and what the build reads, is its
extracted text:

- `data/gapeka/2026/pages.json` — every page's text, about 3.5 MB
- `data/gapeka/2026/words.json` — word coordinates for the twelve distance-table
  pages, which the vertical-text recovery reads

Rebuilding that cache from the PDF is a manual step that the build never runs:
obtain the decree, then `python scripts/cache_gapeka_2026.py <path to the pdf>`.
A full extraction takes about eighteen minutes.

### Rebuilding the feed

```bash
pip install -r requirements.txt
python scripts/parse_gapeka.py     # the 2026 cache -> data/gapeka/timetables.json,
                                   #   trains.json (register), network.json (distance tables)
python scripts/build_stations.py   # all 466 codes placed -> data/stations.csv
python scripts/build_shapes.py     # the segment library -> gtfs/segments.txt,
                                   #   data/gapeka/run_segments.json
python scripts/build_gtfs.py       # -> gtfs/*.txt, every run a trip, every row a stop time
python scripts/package.py          # -> data/gtfs_java.zip, the published feed
python scripts/validate.py         # structural and speed checks on the zipped feed
python scripts/make_bundle.py      # -> data/bundle.json, what the app loads
npm run verify:geometry
npm run verify:gapeka
```

Every step reads only committed files and nothing touches the network, so a
rebuild reproduces the committed outputs byte for byte. What each step does:

- **`parse_gapeka.py`** reads the timetables (both header forms, `KA 1 (Anggrek)
  Relasi SBI - GMR` and `KA 2107 (Commuter Line Tangerang) Lintas Pelayanan TNG -
  DU`; a contents-list entry with no rows is not a run), rolling times past
  midnight where a run crosses it: 2,089 runs, 48,685 rows. Each row is an
  origin, destination, timed stop (`T T`), timed pass (`Ls T`), untimed pass
  (`Ls -`) or untimed stop (`Berh Sb`). It also parses the register (1,815
  trains in 19 sections, each tallied against its banner, with one banner
  erratum named) and the distance
  tables (37 corridors, one carried forward from 2025).
- **`build_stations.py`** places every code in four passes, none overriding an
  earlier one: OSM `railway:ref` (427), the printed name against OSM names (11,
  plus 16 from a second fetch of platforms, stop positions and station buildings),
  the km post on a distance-table corridor (1), and otherwise an estimated
  position on the routed track between placed neighbours (11). A ref OSM puts on
  two stations is resolved by proximity to the code's neighbours.
- **`build_shapes.py`** routes each consecutive printed station pair once over an
  island-wide OSM rail graph (A* with a haversine heuristic) and stores it as a
  segment keyed `A>B`, shared by every run that prints the pair: 975 segments,
  488 stretches of track and their reverses, 2,918 km one way. Stations whose
  trains take different track by line have named routing points. **Nothing is
  straightened silently**: a pair no track joins fails the build. It reports
  every segment more than 25% from the distance tables, and fails on any sharp
  turn but the named reversals: the Ketandan freight reversing in Sidotopo yard,
  and the Bandara SMO sets changing ends at Solo Balapan's platforms.
- **`build_gtfs.py`** writes a GTFS feed with every row as a stop time: a pass
  with `pickup_type=1` and `drop_off_type=1`, an estimated time with
  `timepoint=0`, times past midnight past `24:00`. FAKULTATIF runs are on a
  service active on no day. **`package.py`** zips it reproducibly into
  `data/gtfs_java.zip`.
- **`validate.py`** fails on a broken feed (missing files or columns, blank
  times, rows out of sequence, unknown references, coordinates off the island)
  and reports, without failing, every stretch between printed times that runs
  faster than its printed line speed.
- **`make_bundle.py`** writes the app's bundle: segments once, and per trip its
  segment keys and keyframes `[arr, dep, km, code, flags]` (flags: 1 pass,
  2 estimated), with the island palette.

`scripts/fetch_osm.py` built the OSM caches. They are committed and complete, and
it refetches only with `--force`: Overpass is a donated service. The rail cache
leaves out yard, siding and spur track, which would give every run a short cut
through every yard it passes; `sidings.geojson` adds it back only around Solo
Balapan (the crossovers the airport trains turn round on) and Karangtalun (the
line to the station), one small query.

### Verification

Both checks run in CI before every deploy, and fail it when they fail.

**`verify:gapeka`** (`scripts/verify_distances.py`) is the strongest check in the
repo. GAPEKA states each train's distance three ways that nothing in the build ties
together — the register's km, the distance tables, and the stations each timetable
prints — and this holds them to each other and the bundle to them:

- every register row with a timetable within 10% of its own km, measured through
  the distance tables along its runs' printed stations, with no exceptions list
  (1,399 agree to the metre, 411 within 1%, one at 3.6%), and within 5% of its
  km along the routed track;
- every row departing and arriving when its runs do, and the register and
  timetables covering each other: only R951–R954 have no run;
- every printed time in the bundle unchanged, and every row flagged as its kind;
- every segment within its bounds of the tables' km, where they print one;
- the only stretches the tables do not measure are the two known holes, each
  pinned to the km the register implies.

**`verify:geometry`** (`scripts/check-geometry.mjs`) checks the bundle's
structure: every segment's distances match its points, every reference resolves,
each trip's segments meet end to end without turning back (bar the named
reversals), and keyframe km and times never go backwards. It reports how far each
station's marker sits from where its trains are drawn.

The pipeline's own tests run with `python -m pytest -q`, the app's with
`npx vitest run`.

## Known gaps

1. **`Ls` and `Berh Sb` are read by inference.** The document has no legend for
   either. `Ls` is read as a pass because it carries one time where a stop
   carries two, which is what a train running straight through has. `Berh Sb`
   is read as a stop because it appears at every station on commuter lines,
   where every train stops, and `Berh` is almost certainly *berhenti*, "stops".
   Everything that treats a pass differently from a stop rests on these readings.
2. **13,150 times are estimated.** The untimed rows — 3,444 `Ls -` and 9,706
   `Berh Sb` — print no time. Each gets one, arrival and departure alike,
   interpolated by distance along the run's routed track between the nearest
   printed rows either side, so consecutive untimed rows stay in order. They are
   flagged in the bundle, written with `timepoint=0` in the GTFS feed, and marked
   `≈` in the app. The other 35,535 rows' times are printed and kept exactly.
3. **Four register trains are not drawn.** R951–R954 are empty-stock moves round
   Sidotopo (*Barang Dinas*): the register lists them, no timetable prints them,
   and no passenger rides them.
4. **The distance tables transpose Wates and Kedundang**, in 2025 (page 59) and
   again in 2026 (page 1882): they print Kutoarjo, Jenar, Wojo, Wates, Kedundang,
   Sentolo, putting Wates at km 28.871 and Kedundang at 35.637. A named erratum
   swaps them back, on four pieces of evidence: OSM puts Kedundang west of Wates
   on a line running east out of Kutoarjo; as printed, Wates would be closer by
   track than in a straight line (0.92 times); swapped, Yogyakarta–Kedundang plus
   the airport branch's Kedundang–YIA is 40.237 km, to the metre what the
   register prints for YIA–Yogyakarta (as printed it is 16.8% short); and 24 of
   the 2026 timetables run Wojo, Kedundang, Wates, Sentolo, in that order.
5. **One corridor is carried forward from 2025.** The 2026 tables print the
   title *Tegal – Semarang Tawang – Brumbung – Gambringan – Cepu* on page 1880
   but no matrix, as text or image. It is taken from the GAPEKA 2025 tables
   (page 57), with its provenance recorded. Of the 36 corridors 2026 does print,
   all exist in 2025 and 35 are identical to the metre; the one difference is
   Tanah Abang–Merak at Serpong, revised from km 24.278 to 23.201. A test fails
   if that ever stops being true. The corridor feeds only the distance check and
   the Brumbung junction model, never a time or the geometry, and could be up to
   about a kilometre stale, as Serpong shows. The tables also print Benteng as
   `BET` where the timetables and OSM use `SBE`; it is aliased.
6. **Two stretches no table measures** are measured along the routed track
   instead, each pinned to the km the register implies: Tanah Abang–Manggarai
   (6.026 km; page 1877's matrix is titled KPB-DU-THB-MRI but stops at Tanah
   Abang) and Batutulis–Bogor Paledang (3.928 km; Pangrango now ends at Bogor
   Paledang, which no table prints).
7. **Sidotopo–Benteng runs short, unexplained.** The track routes 2.37 km where
   the tables print 5.740, and the runs over it (7 each way) take 10-11
   minutes, which fits
   the tables better. Sidotopo agrees with the tables, Benteng's OSM point is
   sound, and the cache has continuous track to within 13 m of it; more track
   could only shorten the route. It is allowed, and reported on every build.
8. **Eleven halts' positions are estimated**, Karet in Jakarta among them: no OSM
   feature, name or km post places them, so each is put on the routed track
   between its nearest placed neighbours, spaced evenly where several are
   consecutive. Karet sits on 2.6 km of track between Sudirman Baru and Tanah
   Abang. Each is marked the way an estimated time is: its label reads
   `≈ Karet`, and its departures board says once what the mark means.
9. **The register contradicts itself on 5505-5506** (Commuter Line Cikarang). It
   prints 88.231 km for the Cikarang–Kampungbandan–Cikarang loop that 5517-5518,
   on the same stations (5505 also calls at Rawabebek), prints at 91.328. So it
   is the one row over 3% through the tables (+3.6%) and the worst along the
   routed track (about +4.2%), inside both gates; it is reported, not excused.
10. **The timetable is one edition.** The GTFS calendar runs daily from 1 December
    2026 for one year, since GAPEKA never says when an edition ends; real
    operations add engineering works and holiday extras.

### What about Tumapel and Sindro?

They do not exist under GAPEKA 2025 or 2026. News coverage and older summaries
describe Wilayah 8 as having eight Commuter Line services, but the register lists
exactly six - Dhoho, Penataran, Supas, Arjonegoro, Jenggala and Blorasura - and
neither Tumapel nor Sindro appears anywhere in it. The Surabaya view is complete,
not partial.

## Roadmap

- A live adapter behind `activeTrains()` if a realtime feed ever becomes available

`viz/index.html` is the earlier 2D canvas prototype, kept for reference.

## Licence

MIT for the code. Map data © OpenStreetMap contributors (ODbL). Basemap tiles from
OpenFreeMap, built on OpenMapTiles.
