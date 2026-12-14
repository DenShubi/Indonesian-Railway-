# Public cameras that can see the railway (survey, 14 December 2026)

Mini Tokyo 3D's live cameras come from a separate plugin
([`mt3d-plugin-livecam`](https://www.npmjs.com/package/mt3d-plugin-livecam)).
It does not run cameras; it shows existing livestreams pointed at the tracks,
placed on the map at the camera's position. This survey asks whether Java has
public camera feeds that this app could show the same way.

**Method.** Each city's public CCTV portal was opened in a browser as an ordinary
visitor. The camera positions the portal itself loads were measured against
this app's own track (`data/bundle.json` segments), and every camera within
about 65 m was opened to see whether the rails are in frame. One frame of each
candidate was taken at night, around 21:15 WIB. The track in the bundle is
simplified, so distances are good to about 20 m.

## Results by city

| City | Portal | Cameras | Nearest to the track | Sees the rails | Could this app play it |
| --- | --- | --- | --- | --- | --- |
| Yogyakarta | [cctv.jogjakota.go.id](https://cctv.jogjakota.go.id/), and the city's [YouTube channel](https://www.youtube.com/@CCTVPemkotYogyakarta/streams) | 155 | Utara Teteg 8 m; Simpang Jlagran 42 m; Malioboro Selatan Teteg 43 m; Malioboro Utara Inna 63 m | Not confirmed. Utara Teteg (the Malioboro level crossing, by Tugu station) was showing colour bars on both the portal and YouTube. Selatan Teteg looks along Malioboro street, rails not clearly in frame. Jlagran and Inna not yet opened. | **Yes.** The YouTube streams allow embedding (oEmbed answers 200), and the portal's own HLS server sends `Access-Control-Allow-Origin: *`. |
| Bandung | [pelindung.bandung.go.id](https://pelindung.bandung.go.id/) (Diskominfo) | 436 | Cimindi-Sukaraja 01, 13 m; Simpang Kereta Kiara Condong - Fly Over 01 and 02, 37 m; Gedebage 01, 55 m; Jl. Ahmad Yani - Malabar, 57 m | **Yes, Cimindi-Sukaraja 01**: captioned "Arah Rel Cimindi", it looks along the track at Cimindi with the flyover behind. **Possibly Kiara Condong 02**, which looks under the flyover across the level crossing (too dark to be sure). Gedebage, Cimindi-Jembatan and Viaduct look at roads. | **No.** The streams send `Access-Control-Allow-Origin: https://pelindung.bandung.go.id` and `X-Frame-Options: DENY`, so only the city's portal can play them. |
| Bandung | [atcs-dishub.bandung.go.id](https://atcs-dishub.bandung.go.id/) (Dishub) | 10 | Soekarno Hatta - Gedebage, 506 m | No | - |
| Semarang | [pantausemar.semarangkota.go.id](https://pantausemar.semarangkota.go.id/) | 68 | Jembatan Mberok, 219 m; Titik Nol, 228 m (Kota Lama, near Tawang) | No | - |
| Jakarta | Bali Tower CCTV, Jakarta Smart City map, the Dishub CCTV dataset on data.jakarta.go.id | 4,000+ reported | Not surveyed | - | Not reachable from here: Bali Tower and data.jakarta.go.id did not answer, and the Smart City map page is gone (404). Worth retrying from an Indonesian connection. |
| Surabaya | SITS CCTV Surabaya (phone app) | 40 public points reported | Not surveyed | - | App only; no web map was found. |
| Solo, Bogor, Bekasi, Depok, Tangerang | - | - | - | - | No city CCTV portal was found. Toll-road cameras (Bina Marga) exist but look at toll roads. |

No official KAI or KAI Commuter public stream of the line was found, and no
railfan channel streaming a track around the clock could be confirmed.

## What it means for this app

- **The feature is easy; the sources are the hard part.** Showing a stream at a
  camera's map position and turning the 3D view to its angle is what
  Mini Tokyo 3D's plugin does, and this app could do the same.
- **The best camera found can't be shown.** Bandung's Cimindi-Sukaraja 01 is a
  genuine view along the track, but the city locks its streams to its own
  portal. Showing it would need Diskominfo Kota Bandung's permission, or the
  city publishing it on YouTube as Yogyakarta does.
- **Yogyakarta is the only city whose cameras can be embedded today**, through
  its official YouTube channel, but none of its cameras was confirmed to show
  the rails. Utara Teteg, 8 m from the track at the Malioboro crossing, is the
  one to check again once it is back on air.
- **Embedding is not the same as permission.** Even where a stream can be
  embedded, the city's terms for reuse were not checked.

## Not checked

- Daytime views; every frame here was taken at night.
- Yogyakarta's Simpang Jlagran and Malioboro Utara Inna views.
- Jakarta, which has by far the most cameras, and Surabaya.
- Smaller cities' portals beyond the ones above.
