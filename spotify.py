import argparse

import requests
from spotipy.oauth2 import SpotifyPKCE

API = "https://api.spotify.com/v1"
REDIRECT_URI = "http://127.0.0.1:8888/callback"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--client-id", required=True, help="Spotify app client ID")
    parser.add_argument("--preview", action="store_true", help="Print tracks without creating a playlist")
    args = parser.parse_args()

    scope = "user-top-read"
    if not args.preview:
        scope += " playlist-modify-private"

    auth = SpotifyPKCE(
        client_id=args.client_id,
        redirect_uri=REDIRECT_URI,
        scope=scope,
    )

    with requests.Session() as session:
        session.headers["Authorization"] = f"Bearer {auth.get_access_token()}"

        def api(method, path, **kwargs):
            response = session.request(method, API + path, timeout=30, **kwargs)
            if not response.ok:
                raise SystemExit(f"Spotify API error {response.status_code}: {response.text}")
            return response.json()

        tracks = {}
        for offset in (0, 50):
            page = api(
                "GET",
                "/me/top/tracks",
                params={"time_range": "long_term", "limit": 50, "offset": offset},
            )
            for track in page["items"]:
                uri = track.get("uri", "")
                if uri.startswith("spotify:track:"):
                    tracks.setdefault(uri, track)
            if not page.get("next"):
                break

        if not tracks:
            raise SystemExit("Spotify returned no top tracks. No playlist was created.")

        for rank, track in enumerate(tracks.values(), 1):
            artists = ", ".join(artist["name"] for artist in track.get("artists", []))
            print(f"{rank:3}. {track['name']} — {artists}")

        print(f"\nSpotify returned {len(tracks)} unique tracks.")
        if args.preview:
            return

        playlist = api(
            "POST",
            "/me/playlists",
            json={
                "name": f"My Spotify Top {len(tracks)} — Past Year",
                "description": "Spotify's long-term ranking, not calendar-year play counts.",
                "public": False,
            },
        )
        playlist_id = playlist["id"]
        print(f"Created: https://open.spotify.com/playlist/{playlist_id}", flush=True)

        api("POST", f"/playlists/{playlist_id}/items", json={"uris": list(tracks)})
        print(f"Added {len(tracks)} tracks in Spotify's ranked order.")


if __name__ == "__main__":
    main()