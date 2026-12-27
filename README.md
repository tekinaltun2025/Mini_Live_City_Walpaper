# Mini Live City Wallpaper

**English** | [Türkçe](README.tr.md)

Version 2.0.3

A live, isometric 3D mini-city wallpaper for GNOME Shell 50 on Wayland. The city is rendered once with Blender (Cycles) as still images, and a small GNOME Shell extension animates only the moving parts on top of it: cars, pedestrians, rain, snow, swaying trees. Lighting follows the real sunrise and sunset times, and the weather comes from the internet.

![Hero](docs/img/hero.jpg)

## Features

- **Realistic 3D look.** Pre-rendered with Blender Cycles as a realistic city in the style of Barcelona and Istanbul: varied skyscrapers, mid-rise blocks, villa districts, parks, a lake park, a fun fair with a turning Ferris wheel, a mall, a market, a school, three differently styled mosques and a futuristic stadium.
- **Live traffic.** Vehicles (sedan, hatchback, SUV, taxi, van, minibus, bus, truck, motorcycle) and people are small pre-rendered 3D sprites that drive and walk along the street graph, hide behind buildings and darken in building shade. People carry umbrellas in the rain and dress warmly in snow. People also stroll along the paths inside parks.
- **Real-time lighting.** Six lighting phases (sunrise, morning, noon, afternoon, sunset, night) cross-fade by the clock. Sunrise and sunset times are computed locally for your latitude and longitude, no internet needed.
- **Live weather.** Clear, partly cloudy, cloudy, rain, snow and wind. The weather is fetched from [Open-Meteo](https://open-meteo.com/) (no API key). Each weather has its own set of renders (partly cloudy reuses the clear ones). Rain and snow are animated particles, and trees sway in the wind. On partly cloudy days, soft cloud shadows drift over the city.
- **Seasons.** Spring, summer, autumn and winter palettes (bare trees in winter).
- **Lock screen.** The lock screen shows the current wallpaper, animated, with less blur.
- **Mini City Studio.** A local web app to change the city (greenery, houses, buildings, skyscraper height, landmarks, season, seed), set cars and people, toggle weather and time of day, describe what you want in plain words, preview, and render.
- **Light on resources.** Motion pauses on battery and during fullscreen apps and the overview.

| Phases of the day | Weather |
|---|---|
| ![Phases](docs/img/phases.jpg) | ![Weather](docs/img/weather.jpg) |

Landmarks (stadium, three mosques, fun fair, school):

![Landmarks](docs/img/landmarks.jpg)

Cars and pedestrians (pre-rendered sprites, enlarged 4x, day and night variants):

![Sprites](docs/img/sprites.png)

Mini City Studio:

![Studio](docs/img/studio.jpg)

## How it works

1. `tools/gen.js` (GJS) generates a deterministic city layout from a seed and parameters: a road grid, blocks, buildings, trees, landmarks, and the street graph for the cars. It writes `scene.json` (for Blender) and `city.json` (for the extension).
2. `tools/render.py` (Blender) renders `scene.json` with an orthographic camera that matches the extension's 2:1 projection exactly. It renders each of the six lighting phases for each weather. A second pass renders a mask of buildings, which becomes the occluder layer (`occ_*.png`) so cars pass behind buildings. For wind, the trees are rendered separately in three sway frames.
3. The vehicle and pedestrian sprites in `sprites/` are built in two steps: `tools/sprites.py` (Blender) renders large raw grids into `raw/`, then `tools/paket.py` cuts and shrinks them into `sprites/`. `tools/golge.py` turns each rendered daytime image into a building-shade mask (`golge_*.png`).

```bash
~/.local/opt/blender-5.0.1-linux-x64/blender -b -P tools/sprites.py -- raw sunrise,morning,noon,afternoon,sunset,sunrises,mornings,noons,afternoons,sunsets,ov,night,rov,rnight,sov,snight
python3 tools/paket.py raw sprites
```
4. The extension (`extension.js` loader and `logic.js`) draws the layers inside GNOME Shell's background group: city image, sprites, occluder, particles. A single low-frequency timer (default 200 ms) moves the actors.
5. `studio/` is a standard-library Python web server and a single-page UI that wraps the steps above.

`extension.js` is a tiny loader that re-imports `logic.js` on every enable. After editing `logic.js` you can reload with `gnome-extensions disable minicity@tekinaltun && gnome-extensions enable minicity@tekinaltun`, no logout needed. A logout is only needed after changing `metadata.json`.

## Requirements

- Ubuntu 26.04 with GNOME Shell 50 on Wayland
- [Blender 5.0.1](https://www.blender.org/download/) extracted to `~/.local/opt/blender-5.0.1-linux-x64/`
- ImageMagick 7 (`magick`)
- GJS, Python 3 with NumPy and Pillow
- Optional: the `claude` CLI, used by the "describe what you want" box in Studio (it falls back to simple keyword matching without it)

**Tested only on the author's machine:** one 5120x1440 monitor at scale 1.0 on a 32-core desktop. The extension hides its layer if the monitor aspect ratio does not match the rendered city. To target another monitor, generate and render with its size (`gjs -m tools/gen.js WIDTH HEIGHT SEED`, then the render scripts use `scene.json`'s size). Other setups are untested.

## Install

```bash
git clone https://github.com/tekinaltun2025/Mini_Live_City_Walpaper \
  ~/.local/share/gnome-shell/extensions/minicity@tekinaltun
cd ~/.local/share/gnome-shell/extensions/minicity@tekinaltun
```

The rendered images are not in the repository (about 1 GB in total). Render them locally first. All sets take about 3 hours on a 32-core machine:

```bash
bash tools/render_all.sh clear          # sunny set only
bash tools/render_all.sh                # all weathers
```

Set the wallpaper to the rendered image, then log out and in once so GNOME loads the extension, and enable it:

```bash
D=~/.local/share/gnome-shell/extensions/minicity@tekinaltun
dconf write /org/gnome/desktop/background/picture-uri "'file://$D/city.png'"
dconf write /org/gnome/desktop/background/picture-uri-dark "'file://$D/city.png'"
gnome-extensions enable minicity@tekinaltun
```

The extension only animates while the current wallpaper path ends with `/minicity@tekinaltun/city.png`.

## Mini City Studio

```bash
studio/run.sh        # starts the local server and opens http://127.0.0.1:8765
```

- Faders for greenery, houses, buildings and skyscraper height, plus season, seed and landmark toggles. These need a render.
- Cars, people, speed, motion smoothness, parks, battery pause, lock screen, sun-follow, fixed time, weather mode and location. These apply instantly without rendering.
- A text box that turns a sentence like "calm, very green neighbourhood, few cars, autumn" into settings.
- Quick preview (about 30 seconds), render scope (which weathers), quality (draft, normal, high), time estimate, progress and cancel.
- Presets and named profiles.

The server listens on 127.0.0.1 only and rejects requests from other hosts.

## Configuration (`config.json`)

| Key | Meaning |
|---|---|
| `tickMs` | Animation step in ms. Lower is smoother and uses more CPU (default 200) |
| `cars`, `people` | Number of moving cars and pedestrians |
| `speed`, `pedSpeed` | Speed ranges |
| `parkPeople` | People walking inside parks |
| `pauseOnBattery` | Stop animating on battery |
| `weather` | `auto` (Open-Meteo), `off`, or a fixed `clear`, `partly`, `cloudy`, `rain`, `snow`, `wind` |
| `timeOfDay` | `true` follows the sun, `false` uses `fixedPhase` |
| `fixedPhase` | `sunrise`, `morning`, `noon`, `afternoon`, `sunset`, `night` |
| `lockScreen` | Show the wallpaper, animated and less blurred, on the lock screen |
| `lockBlur` | Remaining fraction of the lock screen blur (default 0.25) |
| `lat`, `lon` | Location for sunrise, sunset and weather (default: Istanbul, change it) |

Weather data by [Open-Meteo.com](https://open-meteo.com/). Only the latitude and longitude from `config.json` are sent.

## Performance (measured on the author's machine)

- Full render of 30 image sets plus 18 tree frames: about 2 h 55 min wall time (with other jobs running at the same time).
- Animation at the default 200 ms (measured with the 1.0 sprites and logic): roughly 5 percentage points of one CPU core more than with the extension off (about 8 at 100 ms, 2.5 at 500 ms). Measurements were noisy, treat them as rough.
- GPU memory was not measured.

## Known limitations

- Only tested on one machine and one monitor setup (see above).
- The lock screen animation relies on GNOME Shell internals and may break on other GNOME versions.
- The extension declares the `unlock-dialog` session mode, so it also runs on the lock screen.
- If two dock extensions are enabled (for example Ubuntu Dock and Dash to Dock), GNOME logs errors when locking. They are not from this project.
- Wind sway is a three-frame cross-fade of a separately rendered tree layer, so it is a subtle effect.
- Rendered images are not shipped. You need Blender and about three hours to produce them.

## Repository layout

```
extension.js, logic.js, metadata.json, config.json   GNOME Shell extension
city.json, scene.json                                 generated layout (sample: seed 7)
sprites/                                              vehicle, pedestrian and precipitation sprites
tools/                                                generator, Blender scripts, render and benchmark scripts
studio/                                               Mini City Studio (server.py, index.html, run.sh)
docs/img/                                             screenshots
```

## ⭐ Support the project

If this project saved you time, a **star** helps other people find it. It takes one click, and it is the clearest signal I get that this is worth maintaining.

[![GitHub stars](https://img.shields.io/github/stars/tekinaltun2025/Mini_Live_City_Walpaper?style=social)](https://github.com/tekinaltun2025/Mini_Live_City_Walpaper/stargazers)

## License

No license has been chosen yet. Until one is added, all rights are reserved by the author.
