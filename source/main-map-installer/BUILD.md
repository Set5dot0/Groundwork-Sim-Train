# Main Map railway installer

The local installer verifies the installed stock MAIN MAP v2 archive and
applies a dry-track terrain delta to a separate map. The modified runtime
and base heights are derived from the installed archive, and the track,
train and bridge anchors use the new terrain datum. The installer leaves
stock and earlier railway map files in place.

On Windows, close Groundwork, extract Railway Shuttle v0.2.8 and run
`Install_Railway_Shuttle.cmd` first. Run `Install_Main_Railway_Map.cmd`
to add **MAIN MAP v2 - Perimeter Railway (Loading Stops)**, then select it in a
new save slot. Earlier railway saves still use their original map entries.

To add an earlier map to a fresh installation, append `-Route Circle`,
`-Route Mountain`, `-Route Perimeter`, or `-Route Graded` to `Install_Main_Railway_Map.cmd`.

The installer discovers Steam library folders and accepts `-GameExe <path>`
or `-AssetMaps <path>` overrides. Keep the PowerShell script, map helper,
`Rail_Patch_Data.json` and map delta JSON files together. Go and Python
are only used to build the package.

## Source build

Compile with Go 1.22 or newer:

```sh
CGO_ENABLED=0 GOOS=windows GOARCH=amd64 go build -buildvcs=false -trimpath -ldflags='-s -w' -o Main_Railway_Map.exe .
go build -buildvcs=false -trimpath -o /tmp/main-railway-map-v024-test .
```

Regenerate the pad terrain via `../main-perimeter-stops/BUILD.txt`.
From the extracted package root, use the original stock map:

```sh
stock=/path/to/main-map.groundwork-simulator-map
src=source/main-map-installer
stops=source/main-perimeter-stops
rail=source/main-perimeter
python3 "$src/make_route_entities.py" "$stock" "$stops/stops_route.json" "$rail/perimeter_poses.json" build/stops/stops_entities.json --route-variant stops --track-tiles "$rail/track_tiles.json" --bridge-tiles "$rail/bridge_tiles.json" --runtime-height build/stops/runtime-height.f32 --extra-props "$stops/extra_props.json"
python3 "$src/build_map_delta.py" "$stock" build/stops/stops_entities.json Main_Perimeter_Loading_Stops_Map_Delta.json --runtime-height build/stops/runtime-height.f32
```

The package keeps one set of deltas for each verified stock map revision.
The Windows wrapper selects the new revisions from Map_Deltas/7b6952967f08
when that exact source archive is installed. Both revisions use the same
surveyed track, bridges, loading pads and route coordinates. The revised
deltas preserve the updated mission, vehicle spawns and dealer pickup pads.
