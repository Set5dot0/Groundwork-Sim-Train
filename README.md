# Groundwork Railway Shuttle

Groundwork Railway Shuttle is a work-in-progress Windows mod for Groundwork Simulator by SetAName. It adds the drivable Quarry No. 17 steam train and four cars, plus a 2.34 km railway loop on MAIN MAP v2 with nine bridges and two loading stops.

![The C-22 caboose with its revised door and clear windows](docs/Caboose_Door_Preview.jpg)

## Download and install

Download `Groundwork_Railway_Shuttle_v0.2.10_r1.zip` from [Releases](https://github.com/Set5dot0/Groundwork-Sim-Train/releases/tag/v0.2.10-r1). The current train, map, sound and caboose features were built for **Groundwork Simulator 0.1.4.8 on Windows x64**.

1. Close the game and extract the ZIP to a folder.
2. Run `Install_Railway_Shuttle.cmd` from the extracted folder.
3. For the MAIN MAP v2 route, run `Install_Main_Railway_Map.cmd` from the same folder. Launch the game and start a single-player save on **MAIN MAP v2 - Perimeter Railway (Loading Stops)**. If your previous Railway Shuttle save is already on a railway map, reopen that save after updating.
4. To enable steam train audio, run `Start_Railway_Sound.cmd` and leave its window open while you play.

Press **E** or **F7** near the locomotive cab to board. Drive with the usual vehicle controls. While parked, press **E** or **F7** near the caboose's rear side steps to board, then walk through the open door. See [START_HERE.txt](START_HERE.txt) for controls, legacy builds and how to restore the original executable.

In v0.2.10, the cab keeps the driver seated when train rendering pauses. Rails, decks, and supports have collision geometry. West Road, South Meadows, West Highline, and West Slope have wider road clearances and hitboxes that follow the updated bridge structures. Existing railway saves on 0.1.4.8 can use the update. The installer also retains support for 0.1.4.7. Road clearance and the native hooks were checked offline. Live Steam gameplay remains unverified.

## Source code

| Path | Contents |
| --- | --- |
| [source/0.1.4.8/](source/0.1.4.8/) | 0.1.4.8 runtime, native mappings and test tools |
| [source/0.1.4.7/](source/0.1.4.7/) | 0.1.4.7 runtime and tests |
| [source/main-map-installer/](source/main-map-installer/) | Go map installer and map-delta build tools |
| [source/main-perimeter-stops/](source/main-perimeter-stops/) | Loading-stop route, animation data and generators |
| [source/sound/](source/sound/) and [RailwaySound.cs](RailwaySound.cs) | Sound synthesis, player and audio tests |
| [Railway_Shuttle.ps1](Railway_Shuttle.ps1), [RailwayPayload.ps1](RailwayPayload.ps1) and the root `.cmd` files | Windows launchers, installer and patch assembly |

The release ZIP includes the models, sound effects, map files and compiled map installer. The mod uses your local game installation. The [build notes](source/0.1.4.8/BUILD_NOTES.txt) describe the inputs and offline checks. [SHA256SUMS](SHA256SUMS) contains the installer ZIP checksum.

## Asset use

You may install and play using SetAName’s original mod assets. Get written permission before reuploading or reusing them. Third-party material follows its existing licenses. [Asset license](ASSET_LICENSE.txt)
